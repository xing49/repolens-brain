"""Remove caller evidence in disposable copies of real Git transitions."""

import argparse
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
    if case["repo"] in ("pluggy", "trio"):
        if case["repo"] == "pluggy":
            path = "testing/test_pluginmanager.py"
            edits = [
                ("different_object", "pm.hook.he_method1", "other.hook.he_method1"),
                ("different_key", "pm.hook.he_method1", "pm.hook.he_method2"),
            ]
        else:
            path = "trio/_tests/test_signals.py"
            edits = [
                ("different_object", "get_pending_signal_count(receiver)", "get_pending_signal_count(other)"),
                ("wrong_import", "from .._signals import", "from ..unrelated import"),
            ]
        source = (event.tree / path).data_stream.read().decode("utf-8")
        for label, original, replacement in edits:
            if original not in source:
                raise ValueError(f"Missing call evidence in {path}")
            yield label, path, source.replace(original, replacement).encode()
        yield "unchanged_caller", path, (event.parents[0].tree / path).data_stream.read()
        yield "second_destination", "second.py", (event.tree / case["path"]).data_stream.read()
        return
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
        method = case["repo"] in ("pluggy", "trio")
        expected = "inferred_method_move" if method else "inferred_move_rename"
        ok = result.get("link") == expected and result["outcome"] == "hit" and result["earlier"]
        if method:
            ok = ok and result["lineage_score"]["components"]["caller"] == 3
    else:
        ok = result["outcome"] == "miss" and len(rows) == 1 and rows[0]["change"] == "added"
    if not ok or history["status"] != "partial":
        raise ValueError(f"{symbol} {label} failed: {result}")
    return dict(repo=case["repo"], original=case["revision"], variant=label,
                status=history["status"], linked=result["earlier"], detail=history["detail"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--methods", action="store_true", help="Also test method migrations in Pluggy and Trio")
    methods = parser.parse_args().methods
    projects, cases = fixtures(12 if methods else 11)
    results = []
    revisions = ["f4b644b", "7349c60"]
    if methods:
        revisions.extend(["163ff50", "c16003f0"])
    for key in revisions:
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
    if methods:
        output = output.with_name(f"lineage-callers-{__version__.rsplit('.', 1)[-1]}.json")
    output.write_text(json.dumps(dict(version=__version__, cases=results), indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    print(f"Verified {len(results)} caller checks in {output}")


if __name__ == "__main__":
    main()
