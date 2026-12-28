"""Time 40 deep previews against frozen Git versions or the local checkout."""

import argparse
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter

from run import ROOT, CASES_PATH, checkout, git
from transfer_cases import CACHE, PROJECTS


BASE = "a88f7f973da20d1da652f6d09061e6349c4cdf95"
SAMPLE = Path(__file__).with_name("commit-replay-dev5-deep.json")


def worker(source, project):
    sys.path.insert(0, source)
    from repolens_brain import __version__
    from repolens_brain.edit_hook import inspect_edit
    from replay_commits import replay

    rows = json.loads(SAMPLE.read_bytes())["samples"][project]
    times = []

    def timed(*args, **kwargs):
        start = perf_counter()
        report = inspect_edit(*args, **kwargs)
        times.append(round((perf_counter() - start) * 1000, 2))
        return report

    replay(CACHE / project, rows, deep=True, inspect=timed)
    print(json.dumps(dict(version=__version__, rows=rows, ms=times)))


def measure(snapshots=False, final=False):
    projects = json.loads(CASES_PATH.read_bytes())["projects"] + list(PROJECTS.values())
    versions, results = {}, {}
    with tempfile.TemporaryDirectory(prefix="repolens-timing-") as tmp:
        sources = {"current": ROOT}
        revisions = {"baseline": BASE}
        if snapshots:
            revisions = {"baseline": "363d310536ee871a574748bab0bdaf7cec9502bc",
                         "current": "17e40af3e1f4864f520c8db3cbc465a394343272"}
            if final:
                revisions["current"] = "713cfafe3fdec9d0a8b1d675f3a08d83977260d0"
        for variant, revision in revisions.items():
            sources[variant] = Path(tmp) / f"{variant}.zip"
            subprocess.run(["git", "archive", "--format=zip", "-o", str(sources[variant]), revision,
                            "repolens_brain"], cwd=ROOT, check=True)
        for index, project in enumerate(projects):
            name = project["name"]
            if not (CACHE / name).is_dir():
                raise FileNotFoundError(f"Prepare {name} first. See benchmarks/README.md")
            checkout(project, CACHE)
            order = ["baseline", "current"]
            if index % 2:
                order.reverse()
            results[name] = {}
            for variant in order:
                source = sources[variant]
                raw = subprocess.check_output([
                    sys.executable, "-B", "-W", "ignore::SyntaxWarning", str(Path(__file__).resolve()),
                    "--worker", str(source), name,
                ], cwd=ROOT, timeout=300)
                run = json.loads(raw)
                versions[variant] = run["version"]
                expected = SAMPLE if variant == "baseline" else ROOT / "outputs/benchmark/commit-replay-deep.json"
                if snapshots:
                    expected = SAMPLE.with_name("commit-replay-dev9-deep.json")
                if run["rows"] != json.loads(expected.read_bytes())["samples"][name]:
                    raise ValueError(f"{variant} inspection mismatch in {name}. Run replay_commits.py --deep first.")
                results[name][variant] = run["ms"]
                print(name, variant, statistics.median(run["ms"]), flush=True)
            checkout(project, CACHE)
    expected_version = "0.3.0rc2.dev9" if snapshots else "0.3.0rc2.dev5"
    if versions["baseline"] != expected_version or versions["current"] == versions["baseline"]:
        raise ValueError("Expected two distinct versions")
    summary = {}
    for variant in ("baseline", "current"):
        times = [ms for group in results.values() for ms in group[variant]]
        summary[variant] = dict(median_ms=round(statistics.median(times), 2),
                                total_ms=round(sum(times), 2), count=len(times))
    data = dict(python=platform.python_version(), system=platform.system(), git=git(ROOT, "--version"),
                baseline=git(ROOT, "rev-parse", revisions["baseline"]), versions=versions, summary=summary, milliseconds=results)
    if snapshots:
        data["candidate"] = revisions["current"]
    output = ROOT / "outputs/benchmark" / ("edit-timings-dev10.json" if snapshots else "edit-timings.json")
    if final:
        output = output.with_name("edit-timings-dev10-final.json")
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshots", action="store_true", help="Compare dev9 to the isolated performance change")
    mode.add_argument("--final", action="store_true", help="Compare dev9 to the full dev10 code")
    args = parser.parse_args()
    if args.worker:
        worker(*args.worker)
    else:
        measure(args.snapshots or args.final, args.final)
