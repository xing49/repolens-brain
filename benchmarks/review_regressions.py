"""Run small behavioral probes on each cited change and its first parent."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from run import ROOT


PROBES = {
    "click-bash-warning": """
import io
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch
from click import Command
from click.shell_completion import BashComplete
complete = BashComplete(Command('demo'), {}, 'demo', '_DEMO_COMPLETE')
with patch('subprocess.run', return_value=SimpleNamespace(stdout=b'3.2.57\\n')):
    warnings = io.StringIO()
    try:
        with redirect_stderr(warnings):
            script = complete.source()
        result = {'generated': bool(script), 'warned': 'versions older than 4.4' in warnings.getvalue()}
    except RuntimeError:
        result = {'generated': False, 'warned': False}
""",
    "click-pager-close": """
import io
from unittest.mock import patch
import click._termui_impl as pager
with patch.object(pager, 'WIN', False, create=True), \\
     patch('tempfile.mkstemp', return_value=(123, 'virtual-file')), \\
     patch.object(pager, 'open_stream', return_value=(io.BytesIO(), True)), \\
     patch('os.system'), patch('os.unlink'), patch('os.close') as close:
    pager._tempfilepager(['text'], 'pager', None)
    result = {'closed_on_non_windows': close.called}
""",
    "click-incomplete-argument": """
from click import Argument
from click.shell_completion import _is_incomplete_argument
class DefaultArgument(dict):
    @property
    def params(self):
        return self
    def get_parameter_source(self, name):
        return 'default'
param = Argument(['name'])
result = {'still_incomplete_with_default': _is_incomplete_argument(DefaultArgument(name='default'), param)}
""",
    "packaging-prerelease-bounds": """
from packaging.specifiers import Specifier
result = {'includes_earlier_prerelease': Specifier('<3.0.0a8').contains('3.0.0a7')}
""",
    "packaging-epoch-padding": """
from packaging.specifiers import Specifier
result = {'matches_epoch_prefix': Specifier('==2!1.0.0.0.*').contains('2!1.0.0')}
""",
    "packaging-version-docstring": """
from packaging.version import Version
result = {'string': str(Version('1.0a5')), 'uses_correct_spelling': 'can be round-tripped' in Version.__str__.__doc__}
""",
}
EXPECTED = {
    "click-bash-warning": ({"generated": False, "warned": False}, {"generated": True, "warned": True}),
    "click-pager-close": ({"closed_on_non_windows": False}, {"closed_on_non_windows": True}),
    "click-incomplete-argument": ({"still_incomplete_with_default": False}, {"still_incomplete_with_default": True}),
    "packaging-prerelease-bounds": ({"includes_earlier_prerelease": False}, {"includes_earlier_prerelease": True}),
    "packaging-epoch-padding": ({"matches_epoch_prefix": False}, {"matches_epoch_prefix": True}),
    "packaging-version-docstring": (
        {"string": "1.0a5", "uses_correct_spelling": False},
        {"string": "1.0a5", "uses_correct_spelling": True},
    ),
}


def inspect(repo, revision, probe, *, reviewed_source=None):
    with tempfile.TemporaryDirectory(prefix="repolens-review-") as work:
        path = Path(work)
        archive = path / "src.zip"
        subprocess.run(
            ["git", "-C", str(repo), "archive", "--format=zip", f"--output={archive}", revision, "src"],
            check=True, timeout=30,
        )
        with zipfile.ZipFile(archive) as source:
            source.extractall(path)
        if reviewed_source is not None:
            relative, content = reviewed_source
            target = (path / relative).resolve()
            if not target.is_relative_to(path.resolve() / "src") or not target.is_file():
                raise ValueError("Expected a tracked source file")
            target.write_text(content, encoding="utf-8", newline="\n")
        response = subprocess.run(
            [sys.executable, "-c", "import json\n" + probe + "\nprint(json.dumps(result))\n"],
            cwd=path, env={**os.environ, "PYTHONPATH": str(path / "src"), "PYTHONUTF8": "1"},
            text=True, encoding="utf-8", capture_output=True, timeout=20, check=True,
        )
        return json.loads(response.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "outputs" / "benchmark")
    parser.add_argument("--output", type=Path, help="Write observed behavior to this JSON file")
    args = parser.parse_args()
    fixtures = Path(__file__).with_name("change-review-results.json")
    verified = json.loads(fixtures.read_text(encoding="utf-8"))["results"]
    rows = []
    for case in verified:
        name = case["id"]
        repo = args.cache.resolve() / "repos" / case["repo"].split("/")[-1]
        sha = case["commit"]
        before = inspect(repo, f"{sha}^", PROBES[name])
        after = inspect(repo, sha, PROBES[name])
        if (before, after) != EXPECTED[name]:
            raise ValueError(f"{name}: unexpected behavior ({before}, {after}).")
        rows.append({"id": name, "commit": sha, "before": before, "after": after})
        print(f"{name}: parent {before}, commit {after}", flush=True)
    if len(rows) != len(PROBES):
        raise ValueError("A recorded case is missing.")
    output = args.output or args.cache / "change-review-regressions.json"
    output.write_text(json.dumps({"cases": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
