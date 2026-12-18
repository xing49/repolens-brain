"""Compare path previews with isolated line traces on pinned Click and Packaging."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

from review_regressions import inspect, PROBES
from run import ROOT, CASES_PATH, checkout, run

sys.path.insert(0, str(ROOT))
from repolens_brain.core.review_context import build_review_context


# Only these executable statements are measured. Lines outside the set stay unknown.
WATCH = {
    "click-bash-warning": [308, 313, 317, 325, 331, 332],
    "click-pager-close": [374, 375, 379, 451, 462, 463],
    "packaging-prerelease-bounds": [253, 259, 268, 548, 558, 612, 617, 624],
    "packaging-zip-sdist": [141, 143, 157, 159, 163],
}

MISSING = """
from click import Command
from click.shell_completion import BashComplete
from unittest.mock import patch
with patch('subprocess.run', side_effect=FileNotFoundError):
    try:
        BashComplete(Command('demo'), {}, 'demo', '_DEMO_COMPLETE').source()
    except FileNotFoundError:
        result = 'FileNotFoundError'
"""

LINUX = """
from unittest.mock import patch
import click._termui_impl as pager
with (
    patch.object(pager, 'WIN', False),
    patch('sys.platform', 'linux'),
    patch.object(pager, 'isatty', return_value=True),
    patch.dict('os.environ', PAGER='cat'),
    patch.object(pager, '_pipepager') as pipe,
    patch.object(pager, '_tempfilepager', wraps=pager._tempfilepager) as temp,
    patch('os.system'),
):
    pager.pager(['hello'])
    result = {'pipe': pipe.called, 'temp': temp.called}
"""

FILTER = """
from packaging.specifiers import Specifier
bound = Specifier('<3.0.0a8', prereleases=False)
result = list(bound.filter(CANDIDATES))
"""

SDIST = """
from packaging.utils import InvalidSdistFilename, parse_sdist_filename
try:
    parse_sdist_filename(FILENAME)
except InvalidSdistFilename as exc:
    result = type(exc.__cause__).__name__ if exc.__cause__ else 'no cause'
"""

# name, isolated probe, expected output, selected target line, expected line hits
CASES = {
    "click-bash-warning": [
        ("old Bash", PROBES["click-bash-warning"], {"generated": True, "warned": True},
         317, [308, 313, 317, 331, 332]),
        ("missing Bash", MISSING, "FileNotFoundError", 317, [308, 331]),
    ],
    "click-pager-close": [
        ("Linux with PAGER", LINUX, {"pipe": True, "temp": False}, 462, [375]),
        ("direct helper", PROBES["click-pager-close"], {"closed_on_non_windows": True},
         462, [451, 462, 463]),
    ],
    "packaging-prerelease-bounds": [
        ("automatic", PROBES["packaging-prerelease-bounds"], {"includes_earlier_prerelease": True},
         268, [259, 268, 548]),
        ("disabled contains",
         "from packaging.specifiers import Specifier\nresult = Specifier('<3.0.0a8', prereleases=False).contains('3.0.0a7')",
         False, 268, [253, 548, 558]),
        ("only prerelease", FILTER.replace("CANDIDATES", "['3.0.0a7']"),
         ["3.0.0a7"], 268, [253, 612, 624]),
        ("with final", FILTER.replace("CANDIDATES", "['2.0', '3.0.0a7']"),
         ["2.0"], 268, [253, 612, 617]),
    ],
    "packaging-zip-sdist": [
        ("invalid extension", SDIST.replace("FILENAME", "'demo-1.bad'"), "no cause", 159, [143]),
        ("invalid ZIP version", SDIST.replace("FILENAME", "'demo-xyz.zip'"),
         "InvalidVersion", 159, [141, 157, 159]),
    ],
}


def trace(repo, sha, case, code):
    watch = WATCH[case["id"]]
    prefix = f"""
import sys
from pathlib import Path
target = str(Path({case["path"]!r}).resolve())
watch = set({watch})
hits = set()
def record(frame, event, arg):
    if frame.f_code.co_filename != target:
        return None
    if event == "line" and frame.f_lineno in watch:
        hits.add(frame.f_lineno)
    return record
sys.settrace(record)
"""
    suffix = """
sys.settrace(None)
result = dict(observed=result, executed_lines=sorted(hits), missing_lines=sorted(watch - hits))
"""
    return inspect(repo, sha, prefix + code + suffix)


def verify_case(repo, sha, index, case):
    symbol = ".".join((*Path(case["path"]).with_suffix("").parts, case["symbol"]))
    rows = []
    for label, code, expected, line, expected_hits in CASES[case["id"]]:
        observation = trace(repo, sha, case, code)
        observed = observation.pop("observed")
        if observed != expected or observation["executed_lines"] != expected_hits:
            raise ValueError(f"{label}: {observed!r}, {observation!r}")
        coverage = {"revision": sha, "files": {case["path"]: observation}}
        packet = build_review_context(repo, symbol, data_dir=index, check_line=line, coverage=coverage)
        paths = packet["paths"]
        if paths.get("revision") != sha:
            raise ValueError(f"{label}: wrong source revision")
        display = {item["line"]: item["coverage"] for row in [paths["target"], *paths["uses"]]
                   if row["file"] == case["path"] for item in row["lines"]}
        for n in WATCH[case["id"]]:
            if display.get(n) != ("executed" if n in expected_hits else "missed"):
                raise ValueError(f"{label}: missing or inaccurate preview at line {n}")
        check = paths["target"]["check"]
        if check["line"] != line or check["coverage"] != display[line]:
            raise ValueError(f"{label}: wrong highlighted line")
        if case["id"] == "click-pager-close":
            sites = paths["uses"][0]["sites"]
            if [[g["line"] for g in site["guards"]] for site in sites] != [[369, 372, 373], [369, 372, 376, 378]]:
                raise ValueError("Pager branch conditions changed")
        if case["id"] == "click-bash-warning":
            op = paths["target"]["operations"][0]
            guards = [g["line"] for g in check["guards"]]
            if op["operation"] != "subprocess.run" or op["handlers"] or guards != [313, 316]:
                raise ValueError("Bash subprocess evidence changed")
        if case["id"] == "packaging-zip-sdist":
            ops = paths["target"]["operations"]
            if not any(op["operation"] == "Version" and op["handlers"] == [158] for op in ops):
                raise ValueError("ZIP version exception evidence changed")
        print(label, line, check["coverage"], observed, flush=True)
        rows.append({"scenario": label, "result": observed, "check": check, **observation})
    return {"id": case["id"], "revision": sha, "symbol": symbol, "file": case["path"], "trials": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/review-paths.json")
    args = parser.parse_args()
    results = []
    for project in json.loads(CASES_PATH.read_text(encoding="utf-8"))["projects"]:
        repo = checkout(project, ROOT / "outputs/benchmark/repos")
        with tempfile.TemporaryDirectory(prefix="review-paths-") as directory:
            run([sys.executable, "-c", "from repolens_brain.cli.main import app; app()",
                 "scan", str(repo), "--lang", "python", "--output", directory])
            for case in project["cases"]:
                if case["id"] in CASES:
                    results.append(verify_case(repo, project["commit"], Path(directory), case))
    if {r["id"] for r in results} != set(CASES):
        raise ValueError("Missing path cases")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
