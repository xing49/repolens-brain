"""Replay consecutive eligible source changes against only their parent history."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import tempfile

from git import Repo

from run import CASES_PATH, ROOT, checkout, git, run
from transfer_cases import CACHE, PROJECTS

sys.path.insert(0, str(ROOT))
from repolens_brain import __version__
from repolens_brain.core.history_evidence import python_definitions
from repolens_brain.edit_hook import inspect_edit


PER_PROJECT = 10


def sample(repo, head, package):
    """Measure each integration against its first parent, including merged PRs."""
    revisions = git(repo, "log", "--first-parent", "--format=%H", head, "--", package)
    rows = []
    with Repo(repo) as source:
        for sha in revisions.splitlines():
            commit = source.commit(sha)
            if not commit.parents:
                continue
            parent = commit.parents[0]
            files = git(repo, "diff", "--no-renames", "--diff-filter=M", "--name-only",
                        parent.hexsha, sha, "--", package)
            for path in sorted(files.splitlines()):
                if not re.fullmatch(re.escape(package) + r"(?:\w+/)*\w+\.py", path):
                    continue
                old, new = parent.tree / path, commit.tree / path
                if any(blob.mode not in (0o100644, 0o100755) for blob in (old, new)):
                    continue
                before = python_definitions(old.data_stream.read())
                after = python_definitions(new.data_stream.read())
                changed = sorted(name for name, role in before.keys() & after.keys()
                                 if before[name, role].syntax != after[name, role].syntax)
                if changed:
                    rows.append(dict(commit=sha, parent=parent.hexsha, merge=len(commit.parents) > 1,
                                     path=path, changed=changed))
                    break
            if len(rows) == PER_PROJECT:
                return rows
    raise ValueError(f"Not enough eligible commits in {repo}")


def replay(repo, rows, *, deep=False, inspect=inspect_edit):
    with tempfile.TemporaryDirectory(prefix="repolens-parent-") as tmp:
        # All ref and source writes happen in a disposable, checkout-free local clone.
        run(["git", "clone", "--shared", "--no-checkout", "--quiet", str(repo), tmp])
        with Repo(tmp) as sandbox:
            for row in rows:
                parent, path = row["parent"], row["path"]
                sandbox.git.update_ref("--no-deref", "HEAD", parent)
                if sandbox.head.commit.hexsha != parent:
                    raise ValueError("Preview base revision changed")
                blob = sandbox.commit(row["commit"]).tree / path
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob.data_stream.read())
                report = inspect({"cwd": tmp, "tool_name": "Edit", "tool_input": {"file_path": path}},
                                 from_head=True, deep=deep)
                findings = report.pop("historical_fixes")
                for item in findings:
                    sandbox.git.merge_base("--is-ancestor", item["commit_id"], parent)
                row.update(report, alerts=[
                    {k: item[k] for k in ("node_id", "commit_id", "match", "risk", "enclosing_functions")
                     if k in item} for item in findings
                ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deep", action="store_true", help="Use the expanded Git inspection limits")
    args = parser.parse_args()
    projects = json.loads(CASES_PATH.read_bytes())["projects"] + list(PROJECTS.values())
    samples = {}
    for project in projects:
        name = project["name"]
        if not (CACHE / name).is_dir():
            raise FileNotFoundError(f"Prepare {name} first. See benchmarks/README.md")
        repo = checkout(project, CACHE)
        package = "more_itertools/" if name == "more-itertools" else f"src/{name}/"
        samples[name] = sample(repo, project["commit"], package)
    for project in projects:
        name = project["name"]
        replay(CACHE / name, samples[name], deep=args.deep)
        checkout(project, CACHE)
    rows = [r for group in samples.values() for r in group]
    report = dict(version=__version__, per_project=PER_PROJECT, deep=args.deep,
                  status=Counter(row["status"] for row in rows),
                  alerted=sum(bool(row["alerts"]) for row in rows),
                  reasons=Counter(a["match"] for row in rows for a in row["alerts"]),
                  samples=samples)
    filename = "commit-replay-deep.json" if args.deep else "commit-replay.json"
    output = ROOT / "outputs/benchmark" / filename
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(output)
    print(report["status"], report["alerted"], report["reasons"])


if __name__ == "__main__":
    main()
