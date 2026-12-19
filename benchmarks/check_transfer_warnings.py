"""Replay the six predefined edits on two frozen selectors and the working tree."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from transfer_cases import CASES, ROOT, fixture, verify


def collect(source):
    sys.path.insert(0, str(source))
    import repolens_brain
    if Path(repolens_brain.__file__).resolve().parent.parent != source.resolve():
        raise RuntimeError("Unexpected source import")
    from repolens_brain.edit_hook import historical_fixes
    result = {}
    for key, case in CASES.items():
        repo, _, prefix, original, suffix = fixture(key)
        if original.count(case.old) != 1:
            raise ValueError("Expected one replacement")
        content = prefix + original.replace(case.old, case.new, 1) + suffix
        event = {"cwd": str(repo), "tool_name": "Write",
                 "tool_input": {"file_path": case.path, "content": content}}
        result[key] = historical_fixes(event)
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/transfer-warnings.json")
    parser.add_argument("--collect", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.collect:
        collect(args.collect)
        return
    from run_transfer import snapshots
    verify()
    report = {}
    with tempfile.TemporaryDirectory(prefix="warning-replay-") as directory:
        roots = snapshots(Path(directory))
        for arm, source in (("brief", roots["brief"]), ("full", roots["full"]), ("local", ROOT)):
            findings = json.loads(subprocess.check_output(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--collect", str(source)], timeout=120,
            ))
            hits = examples = controls = 0
            for key, rows in findings.items():
                if CASES[key].target:
                    hits += any(row["commit_id"] == CASES[key].target for row in rows)
                    examples += any(row.get("evidence", {}).get("test_example") for row in rows)
                else:
                    controls += bool(rows)
            report[arm] = dict(hits=hits, examples=examples, controls_alerted=controls, findings=findings)
            print(arm, hits, examples, controls, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
