"""Offline function ancestry check on frozen, previously unused Git histories."""

import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from git import Repo

from run import ROOT, checkout, run


FIXTURES = json.loads(Path(__file__).with_name("lineage-cases.json").read_bytes())
CACHE = ROOT / "outputs/benchmark/repos"
BASE = "9fe7a85b649f6bf1637f04acd27d44f8216ef61e"
CANDIDATE = "ae6becf884b0e7b52fc28981b78d659c1421db04"
BOUNDARY = "8ffc2bb7f6f644a49414c6ae3c1848335df061ce"
DEV9 = "9286fcb83909715793134151451b1fb339d22365"


def cases(dev9):
    if not dev9:
        return FIXTURES["cases"]
    controls = json.loads(Path(__file__).with_name("lineage-controls.json").read_bytes())
    return FIXTURES["cases"] + controls


def definition(commit, path, name):
    node = ast.parse((commit.tree / path).data_stream.read())
    for part in name.split("."):
        matches = [child for child in node.body if getattr(child, "name", None) == part
                   and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        if not matches:
            raise KeyError(f"Missing {name} in {path}")
        node, = matches
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError(f"Not a function: {name}")
    return node


def score(case, revision, rows, coverage):
    event = next((r for r in rows if r["commit_id"] == revision), None)
    earlier = next((r for r in rows if r["commit_id"] != revision), None)
    explicit = event and ("previous_path" in event or "previous_name" in event)
    result = dict(status=coverage["status"], changes=len(rows), earlier=bool(earlier))
    if coverage.get("detail"):
        result["detail"] = coverage["detail"]
    if coverage["status"] == "unavailable":
        return dict(result, outcome="unavailable")
    if case["kind"] == "new":
        correct = event and event["change"] == "added" and not explicit and len(rows) == 1
        return dict(result, outcome="control" if correct else "wrong")
    if explicit:
        path = event.get("previous_path", case["path"])
        name = event.get("previous_name", case["name"])
        link = event.get("lineage", "exact_move")
        if "similarity" in event:
            result["similarity"] = event["similarity"]
    elif earlier:
        path, name = earlier["path"], earlier.get("name", case["name"])
        link = "git_continuation"
    else:
        return dict(result, outcome="miss")
    if earlier:
        result["earlier_commit"] = earlier["commit_id"]
    correct = (path, name) == (case["old_path"], case["old_name"])
    return dict(result, outcome="hit" if correct else "wrong", link=link,
                observed_path=path, observed_name=name)


def worker(source, dev9):
    sys.path.insert(0, source)
    from repolens_brain import __version__
    from repolens_brain.core.history_evidence import trace_python_function

    results = []
    for name, project in FIXTURES["projects"].items():
        if not (CACHE / name).is_dir():
            raise FileNotFoundError(f"Prepare {name} before replay")
        original = checkout(project, CACHE)
        with tempfile.TemporaryDirectory(prefix="repolens-lineage-") as tmp:
            run(["git", "clone", "--quiet", "--no-checkout", "--shared", str(original), tmp])
            with Repo(tmp) as repo:
                for case in cases(dev9):
                    if case["repo"] != name:
                        continue
                    commit = repo.commit(case["revision"])
                    repo.git.merge_base("--is-ancestor", commit.hexsha, project["commit"])
                    repo.git.update_ref("--no-deref", "HEAD", commit.hexsha)
                    if repo.head.commit.hexsha != commit.hexsha:
                        raise ValueError("Fixture revision mismatch")
                    node = definition(commit, case["path"], case["name"])
                    if dev9 and case["kind"] == "new":
                        try:
                            definition(commit.parents[0], case["path"], case["name"])
                        except KeyError:
                            pass
                        else:
                            raise ValueError(f"Control already existed: {case['name']}")
                    if "old_name" in case:
                        definition(commit.parents[0], case["old_path"], case["old_name"])
                    role = "getter" if any(isinstance(d, ast.Name) and d.id == "property"
                                           for d in node.decorator_list) else None
                    symbol = case["path"][:-3].replace("/", ".") + "." + case["name"]
                    rows, history = trace_python_function(tmp, case["path"], symbol, role, limit=20)
                    result = score(case, commit.hexsha, rows, history)
                    if result.get("earlier_commit"):
                        repo.git.merge_base("--is-ancestor", result["earlier_commit"], commit.parents[0].hexsha)
                    results.append(dict(repo=name, event=commit.hexsha, name=case["name"],
                                        kind=case["kind"], **result))
        checkout(project, CACHE)
    print(json.dumps(dict(version=__version__, counts=Counter(r["outcome"] for r in results), cases=results)))


def main(dev9):
    results = {}
    versions = ([("before", CANDIDATE, 8), ("boundary", BOUNDARY, 8), ("after", DEV9, 9)]
                if dev9 else [("before", BASE, 7), ("after", CANDIDATE, 8)])
    count = 30 if dev9 else 18
    with tempfile.TemporaryDirectory(prefix="repolens-versions-") as tmp:
        for label, sha, version in versions:
            archive = Path(tmp) / f"{label}.zip"
            run(["git", "archive", "--format=zip", "-o", str(archive), sha, "repolens_brain"])
            raw = subprocess.check_output([sys.executable, "-B", "-W", "ignore::SyntaxWarning",
                                           str(Path(__file__).resolve()), "--worker", str(archive),
                                           *(["--dev9"] if dev9 else [])],
                                          cwd=ROOT, timeout=300)
            result = json.loads(raw)
            keys = {(r["repo"], r["event"], r["name"]) for r in result["cases"]}
            if len(keys) != count or len(result["cases"]) != count or result["version"] != f"0.3.0rc2.dev{version}":
                raise ValueError("Missing cases or unexpected version")
            results[label] = dict(commit=sha, **result)
            print(label, result["counts"], flush=True)
    output = ROOT / "outputs/benchmark" / ("lineage-dev9.json" if dev9 else "lineage-results.json")
    output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--dev9", action="store_true", help="Compare dev8, the coverage fix and dev9 on 30 events")
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.dev9)
    else:
        main(args.dev9)
