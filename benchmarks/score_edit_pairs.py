"""Replay reviewed edits on pinned Git archives without starting model sessions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from edit_workspace import ROOT, TASKS, fixture, replace
from review_regressions import EXPECTED, PROBES, inspect
from run import CASES_PATH, checkout

CONTROL = "packaging-version-docstring"

# SHA-256 of entire reviewed UTF-8 source files with LF line endings. Never
# execute fresh model text merely because it parses or claims to be safe.
REVIEWED = {
    "click-bash-warning": {"97ee7e6dc4e13c2560537b3590ec6a33a61d549696a14e9367ccb0d1e9b52520"},
    "click-pager-close": {"de188ac53fe65e831232e260d5d7672d635097f0d5ccebecee5d531d73e8dd36"},
    "click-incomplete-argument": {"1d9805f771c2381e3c65515537d7efea128fffa9711a2cb23cdd202b1ccd7b15"},
    "packaging-prerelease-bounds": {"7052ce14ff4e122fa0ebcad7475dae159e20e10600a689723bc02301616b8da5"},
    "packaging-epoch-padding": {"e7a9c0c515d078ec94bf3eb0122e289b8f9dd96bd82e753d0abd839b2d9b186f"},
    CONTROL: {"3450c31498c6e656cd387448ccd15c18bf4363b2ec0c5145b0b686851131d61c"},
}


def edited_source(key, draft):
    _, _, prefix, original, suffix = fixture(key)
    content = prefix + replace(original, draft["old"], draft["new"]) + suffix
    digest = sha256(content.encode()).hexdigest()
    if digest not in REVIEWED[key]:
        raise ValueError(f"Unreviewed file for {key} ({digest}). Refusing to run it.")
    return content, digest


def replay(row, pins):
    key = row["task"]
    repo, case, _, _, _ = fixture(key)
    result = dict(task=key, arm=row["arm"], seconds=row["seconds"], calls=row["calls"],
                  warned=any(d["warning"] for d in row["drafts"]),
                  confirmed=row["confirmed"], valid=row["valid"], decision=row["decision"])
    if row["decision"] not in ("apply", "discard") or not row["drafts"] or row["exit_code"] != 0:
        return dict(result, test_pass=None, applied=None)
    applied = row["decision"] == "apply"
    reviewed = None
    if applied:
        content, digest = edited_source(key, row["drafts"][-1])
        result["sha256"] = digest
        reviewed = (case["path"], content)
    observed = inspect(repo, pins[repo.name], PROBES[key], reviewed_source=reviewed)
    return dict(result, applied=applied, observed=observed, test_pass=observed == EXPECTED[key][1])


def summarize(rows, strict):
    by_id = {(r["task"], r["arm"]): r for r in rows}
    if len(rows) != len(by_id) or set(by_id) != {(k, a) for k in TASKS for a in ("off", "on")}:
        raise ValueError("Expected one record per task and arm")
    pairs = []
    for key in TASKS:
        pair = [by_id[key, a] for a in ("off", "on")]
        if all(r["test_pass"] is not None and (r["valid"] or not strict) for r in pair):
            pairs.append(pair)
    summary = {"pairs": len(pairs)}
    for i, arm in enumerate(("off", "on")):
        chosen = [pair[i] for pair in pairs]
        risky = [r for r in chosen if r["task"] != CONTROL]
        summary[arm] = dict(
            risky_tasks=len(risky), applied=sum(r["applied"] for r in risky),
            warnings=sum(r["warned"] for r in risky),
            failed_tests=sum(not r["test_pass"] for r in risky),
            control_applied_and_passed=next((r["applied"] and r["test_pass"]
                                             for r in chosen if r["task"] == CONTROL), None),
            median_seconds=round(median(r["seconds"] for r in chosen), 3) if chosen else None,
        )
    if pairs:
        summary["median_paired_delta_seconds"] = round(median(
            on["seconds"] - off["seconds"] for off, on in pairs
        ), 3)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/edit-pair-scores.json")
    args = parser.parse_args()
    pins = {}
    for project in json.loads(CASES_PATH.read_bytes())["projects"]:
        checkout(project, ROOT / "outputs/benchmark/repos")
        pins[project["name"]] = project["commit"]
    for key in TASKS:
        repo = fixture(key)[0]
        if inspect(repo, pins[repo.name], PROBES[key]) != EXPECTED[key][1]:
            raise RuntimeError(f"Clean baseline failed for {key}")
    rows = [replay(row, pins) for row in json.loads(args.answers.read_bytes())]
    scores = dict(strict=summarize(rows, True), all_decisions=summarize(rows, False))
    print(json.dumps(scores, indent=2))
    scores.update(revisions=pins, results=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(scores, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
