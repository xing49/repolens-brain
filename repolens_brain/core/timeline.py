"""Write a standalone HTML view of a verified Python function history."""

import json
from pathlib import Path

from repolens_brain.core.commit_evidence import get_commit_evidence


def write_timeline(repo: Path, trace: dict, output: Path) -> None:
    entries = []
    for change in trace["symbol_changes"]:
        evidence = get_commit_evidence(repo, change["commit_id"])
        entries.append({
            **change,
            "commit_url": evidence.get("commit_url"),
            "commit_message": evidence.get("message", change["message"]),
        })
    data = {
        "node": trace["node"],
        "history": trace["symbol_history"],
        "changes": entries,
    }
    # Prevent data from closing the script element even if it contains markup.
    payload = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("timeline.html").read_text(encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template.replace("{{TIMELINE_DATA}}", payload, 1), encoding="utf-8")
