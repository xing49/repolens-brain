"""Recheck disputed claims from the blind answers on the two pinned releases."""

import json

from review_regressions import inspect
from run import CASES_PATH, ROOT, checkout


PROBES = {
    "click": """
from contextlib import redirect_stderr
import io
from types import SimpleNamespace
from unittest.mock import patch
from click import Command
import click._termui_impl as pager
from click.shell_completion import BashComplete

complete = BashComplete(Command('demo'), {}, 'demo', '_DEMO_COMPLETE')
result = {}
for name, output in [('old', b'3.2.57'), ('unknown', b'')]:
    with patch('subprocess.run', return_value=SimpleNamespace(stdout=output)), redirect_stderr(io.StringIO()) as err:
        result[name] = [bool(complete.source()), bool(err.getvalue())]
with patch('subprocess.run', side_effect=FileNotFoundError):
    try:
        complete.source()
    except FileNotFoundError:
        result['missing'] = 'FileNotFoundError'

with (
    patch.object(pager, 'WIN', False),
    patch('sys.platform', 'linux'),
    patch.object(pager, 'isatty', return_value=True),
    patch.dict('os.environ', PAGER='more'),
    patch.object(pager, '_pipepager') as pipe,
    patch.object(pager, '_tempfilepager') as temp,
):
    pager.pager(['text'])
    result['linux_with_pager'] = [pipe.called, temp.called]
""",
    "packaging": """
from unittest.mock import patch
import packaging.specifiers as s
from packaging.version import Version

bound = s.Specifier('<3.0.0a8', prereleases=False)
result = {
    'contains': bound.contains('3.0.0a7'),
    'only_prerelease': list(bound.filter(['3.0.0a7'])),
    'with_final': list(bound.filter(['2.0', '3.0.0a7'])),
    'repr': repr(Version('1.0a5')),
    'exact': s.Specifier('==1!2.3.4').contains('1!2.3'),
}
split = s._version_split
def combined(value):
    epoch, first, *rest = split(value)
    return [epoch + '!' + first if '!' in value else first, *rest]

def comparisons():
    return [s.Specifier(spec).contains(item) for spec, item in [
        ('==1!2.*', '1!2.0'), ('==1!2.3.*', '1!2.3'),
        ('==2!1.0.0.0.*', '2!1.0.0'), ('~=1!1.0', '1!1.1'),
    ]]

result['current'] = comparisons()
with patch.object(s, '_version_split', combined):
    result['merged_tokens'] = comparisons()
""",
}

EXPECTED = {
    "click": {"old": [True, True], "unknown": [True, True], "missing": "FileNotFoundError",
              "linux_with_pager": [True, False]},
    "packaging": {"contains": False, "only_prerelease": ["3.0.0a7"], "with_final": ["2.0"],
                  "repr": "<Version('1.0a5')>", "exact": False, "current": [True] * 4,
                  "merged_tokens": [True, True, False, False]},
}


def main():
    for project in json.loads(CASES_PATH.read_text(encoding="utf-8"))["projects"]:
        name = project["name"]
        repo = checkout(project, ROOT / "outputs/benchmark/repos")
        result = inspect(repo, project["commit"], PROBES[name])
        if result != EXPECTED[name]:
            raise ValueError(f"{name} differs from the recorded observations: {result}")
        print(name, result)


if __name__ == "__main__":
    main()
