"""Controlled history lookup with many unchanged neighboring definitions."""

import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter

from git import Actor, Repo

from time_edits import BASE, ROOT


NEIGHBORS = 1000
CHANGES = 16


def query(source, folder):
    sys.path.insert(0, source)
    from repolens_brain import __version__
    from repolens_brain.core.history_evidence import trace_python_function

    start = perf_counter()
    rows, status = trace_python_function(folder, "module.py", "module.target", None, limit=50)
    elapsed = (perf_counter() - start) * 1000
    print(json.dumps(dict(version=__version__, status=status["status"], ms=round(elapsed, 2),
                          commits=[row["commit_id"] for row in rows])))


def measure(root):
    archive = root / "baseline.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), BASE, "repolens_brain"],
                   cwd=ROOT, check=True)
    sources = {"baseline": archive, "current": ROOT}
    folder = root / "fixture"
    actor = Actor("Fixture", "test@example.invalid")
    neighbors = "".join(
        f"def neighbor_{i}(x):\n    if x is None:\n        return {i}\n    return x + {i}\n\n"
        for i in range(NEIGHBORS)
    )
    commits = []
    with Repo.init(folder) as repo:
        for i in range(CHANGES):
            code = neighbors + f"def target():\n    return {i}\n"
            (folder / "module.py").write_text(code, encoding="utf-8")
            repo.index.add(["module.py"])
            commits.append(repo.index.commit(f"step {i}", author=actor, committer=actor).hexsha)

    times = {k: [] for k in sources}
    versions = {}
    for trial in range(4):
        order = list(sources)
        if trial % 2:
            order.reverse()
        for key in order:
            result = json.loads(subprocess.check_output([
                sys.executable, "-B", str(Path(__file__).resolve()), "--query", str(sources[key]), str(folder),
            ], cwd=ROOT, timeout=120))
            if result["status"] != "complete" or result["commits"] != commits[::-1]:
                raise ValueError("Incomplete or mismatched function history")
            versions[key] = result["version"]
            times[key].append(result["ms"])
    if versions["baseline"] != "0.3.0rc2.dev5" or versions["current"] == versions["baseline"]:
        raise ValueError("Expected distinct versions")
    return dict(system=platform.system(), python=platform.python_version(), versions=versions,
                neighbors=NEIGHBORS, commits=CHANGES, ms=times,
                median_ms={k: round(statistics.median(v), 2) for k, v in times.items()})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--query"]:
        query(*sys.argv[2:])
    else:
        with tempfile.TemporaryDirectory(prefix="repolens-large-module-") as temp:
            result = measure(Path(temp))
        output = ROOT / "outputs/benchmark/large-module-timings.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(result)
