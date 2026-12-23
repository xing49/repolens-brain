"""Remove caller evidence in disposable copies of two real Git transitions."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile

from git import Repo

from check_lineage import CACHE, fixtures, score
from run import ROOT, checkout, git, run

sys.path.insert(0, str(ROOT))
from repolens_brain import __version__
from repolens_brain.core.history_evidence import trace_python_function


def variants(case, event):
    path, name = case["old_path"], case["name"]
    source = (event.tree / path).data_stream.read().decode("utf-8")
    module = case["path"].removeprefix("src/")[:-3].replace("/", ".")
    for label, original, replacement in [
        ("wrong_import", f"from {module} import", "from unrelated import"),
        ("extra_argument", f"{name}(", f"{name}(extra, "),
    ]:
        if source.count(original) != 1:
            raise ValueError(f"Ambiguous edit in {path}")
        yield label, path, source.replace(original, replacement).encode()
    yield "rebinding", path, (source + f"\n{name} = plugin\n").encode()
    yield "second_destination", "second.py", (event.tree / case["path"]).data_stream.read()


def synthetic(directory, event, path, source):
    # Keep the original first parent and change just one blob in the child.
    git(directory, "read-tree", event.hexsha)
    blob = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=source,
                                   cwd=directory, timeout=30).decode().strip()
    git(directory, "update-index", "--add", "--cacheinfo", "100644", blob, path)
    tree = git(directory, "write-tree")
    return git(directory, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
               "commit-tree", tree, "-p", event.parents[0].hexsha, "-m", "Synthetic evidence check")


def check(directory, case, label, revision):
    git(directory, "update-ref", "--no-deref", "HEAD", revision)
    symbol = case["path"][:-3].replace("/", ".") + "." + case["name"]
    rows, history = trace_python_function(directory, case["path"], symbol, None)
    result = score(case, revision, rows, history)
    if label == "original":
        ok = result.get("link") == "inferred_move_rename" and result["outcome"] == "hit" and result["earlier"]
    else:
        ok = result["outcome"] == "miss" and len(rows) == 1 and rows[0]["change"] == "added"
    if not ok or history["status"] != "partial":
        raise ValueError(f"{symbol} {label} failed: {result}")
    return dict(repo=case["repo"], original=case["revision"], variant=label,
                status=history["status"], linked=result["earlier"], detail=history["detail"])


def main():
    projects, cases = fixtures(11)
    results = []
    for key in ("f4b644b", "7349c60"):
        case, = (c for c in cases if c["revision"] == key)
        project = projects[case["repo"]]
        if not (CACHE / case["repo"]).is_dir():
            raise FileNotFoundError(f"Prepare {case['repo']} first")
        source = checkout(project, CACHE)
        with tempfile.TemporaryDirectory(prefix="repolens-callers-") as tmp:
            run(["git", "clone", "--quiet", "--shared", "--no-checkout", str(source), tmp])
            with Repo(tmp) as repo:
                event = repo.commit(key)
                results.append(check(tmp, case, "original", event.hexsha))
                for label, path, data in variants(case, event):
                    results.append(check(tmp, case, label, synthetic(tmp, event, path, data)))
        checkout(project, CACHE)
    output = ROOT / "outputs/benchmark/lineage-callers.json"
    output.write_text(json.dumps(dict(version=__version__, cases=results), indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    print(f"Verified {len(results)} caller checks in {output}")


if __name__ == "__main__":
    main()
