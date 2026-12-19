"""Replay archived draft text locally, without executing it or calling a model."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from edit_workspace import ROOT, TASKS, fixture, replace
from repolens_brain.edit_hook import historical_fixes, review_hook_message
from run import CASES_PATH, checkout, git


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/draft-warnings.json")
    args = parser.parse_args()
    pins = json.loads(CASES_PATH.read_bytes())["projects"]
    repos = [checkout(p, ROOT / "outputs/benchmark/repos") for p in pins]
    answers = json.loads(CASES_PATH.with_name("edit-pair-answers.json").read_bytes())
    groups = {}
    for row in answers:
        key = row["task"]
        repo, case, prefix, original, suffix = fixture(key)
        for i, draft in enumerate(row["drafts"], 1):
            content = prefix + replace(original, draft["old"], draft["new"]) + suffix
            digest = sha256(content.encode()).hexdigest()
            group = groups.setdefault((key, digest), {
                "task": key, "source_sha256": digest, "drafts": [],
                "target": case["commit"], "expected": key != "packaging-version-docstring",
            })
            group["drafts"].append(f"{row['arm']}-{i}")
            if row["arm"] != "on":
                continue
            group["prior_warning"] = draft["warning"]
            event = {"cwd": str(repo), "tool_name": "Write",
                     "tool_input": {"file_path": case["path"], "content": content}}
            findings = historical_fixes(event)
            group["current_warning"] = review_hook_message(event)
            group["findings"] = findings
            if findings:
                finding, = findings
                if (finding["commit_id"] != case["commit"] or not finding["evidence"]["suggested_check"]
                        or not all(finding["evidence"]["diff"][k] for k in ("before", "after"))):
                    raise RuntimeError(f"Unexpected or incomplete historical evidence for {key}")
            if bool(findings) != group["expected"] or bool(group["current_warning"]) != bool(findings):
                raise RuntimeError(f"Unexpected warning selection for {key}")

    cases = list(groups.values())
    if (len(cases) != len(TASKS) or {g["task"] for g in cases} != set(TASKS)
            or any("prior_warning" not in g or "off-1" not in g["drafts"] for g in cases)):
        raise RuntimeError("Expected one distinct file per task with both arms represented")
    for project, repo in zip(pins, repos):
        if git(repo, "status", "--porcelain") or git(repo, "rev-parse", "HEAD") != project["commit"]:
            raise RuntimeError("Fixture changed")
    risky = [g for g in cases if g["expected"]]
    counts = dict(drafts=sum(len(g["drafts"]) for g in cases), unique_files=len(cases),
                  risky=len(risky),
                  previous_hits=sum(g["target"] in (g["prior_warning"] or "") for g in risky),
                  current_hits=sum(g["target"] in (g["current_warning"] or "") for g in risky),
                  historical_test_examples=sum(bool(g["findings"][0]["evidence"]["test_example"])
                                               for g in risky))
    print(counts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"counts": counts, "cases": cases}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
