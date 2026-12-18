"""Replay six parent definitions and unrelated edits without modifying the checkouts."""

import argparse
import json
from pathlib import Path
import sys

from run import CASES_PATH, ROOT, checkout, git


def proposals(repo, case, definitions):
    path = case["path"]
    source = (repo / path).read_text(encoding="utf-8")
    previous = git(repo, "show", case["commit"] + "^:" + path) + "\n"
    key = (case["symbol"], "getter" if case.get("property_getter") else None)
    current = definitions(source)[key]
    prior = definitions(previous)[key]
    lines = source.splitlines(keepends=True)
    restored = lines.copy()
    restored[current.first_line - 1:current.last_line] = (
        previous.splitlines(keepends=True)[prior.first_line - 1:prior.last_line]
    )
    yield "restore", "".join(restored)
    header = lines[current.line - 1]
    indent = " " * (len(header) - len(header.lstrip()) + 4)
    for kind, statement in (("pass", "pass"), ("unrelated", "_probe_value = 1")):
        control = lines.copy()
        control[current.last_line - 1] = control[current.last_line - 1].rstrip("\n") + "\n"
        control.insert(current.last_line, indent + statement + "\n")
        yield kind, "".join(control)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/edit-warnings.json")
    args = parser.parse_args()
    source = args.source.resolve()
    if not (source / "repolens_brain/edit_hook.py").is_file():
        parser.error("Missing RepoLens source checkout")
    sys.path.insert(0, str(source))
    from repolens_brain.core.history_evidence import python_definitions
    from repolens_brain.edit_hook import historical_fixes

    targets = json.loads(CASES_PATH.with_name("change-review-results.json").read_bytes())["results"]
    cases = {target["id"]: target for target in targets}
    rows = []
    for project in json.loads(CASES_PATH.read_bytes())["projects"]:
        repo = checkout(project, ROOT / "outputs/benchmark/repos")
        for case in project["cases"]:
            if case["id"] not in cases:
                continue
            target = cases.pop(case["id"])
            if (case["commit"], project["commit"]) != (target["commit"], target["revision"]):
                raise ValueError("Inconsistent commit pins")
            for kind, content in proposals(repo, case, python_definitions):
                compile(content, case["path"], "exec")
                expected = kind == "restore" and case["id"] != "packaging-version-docstring"
                event = {"cwd": str(repo), "tool_name": "Write",
                         "tool_input": {"file_path": case["path"], "content": content}}
                findings = historical_fixes(event)
                hit = any(item["commit_id"] == case["commit"] and item.get("before_commit_id")
                          for item in findings)
                rows.append({"id": case["id"], "edit": kind, "expected_rollback": expected,
                             "target": case["commit"], "exact_target": hit, "alerts": findings})
        if git(repo, "status", "--porcelain"):
            raise RuntimeError("Checkout changed")
    if cases:
        raise ValueError(f"Missing cases: {list(cases)}")
    positives = [r for r in rows if r["expected_rollback"]]
    controls = [r for r in rows if not r["expected_rollback"]]
    counts = {"rollbacks": len(positives), "exact_targets": sum(r["exact_target"] for r in positives),
              "controls": len(controls), "controls_alerted": sum(bool(r["alerts"]) for r in controls)}
    print(counts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"counts": counts, "cases": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
