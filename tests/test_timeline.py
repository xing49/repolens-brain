import json
import re

from repolens_brain.core import timeline


def test_timeline_preserves_evidence_without_executing_commit_markup(tmp_path, monkeypatch):
    message = "</script><script>throw new Error('repository text')</script>"
    monkeypatch.setattr(timeline, "get_commit_evidence", lambda path, sha: {"message": message})
    destination = tmp_path / "nested" / "timeline.html"
    timeline.write_timeline(tmp_path, {
        "node": {"id": "sample.read", "file": "sample.py"},
        "symbol_history": {"status": "complete", "accessor": None},
        "symbol_changes": [{
            "commit_id": "abcd1234",
            "message": "fix: keep the fallback",
            "date": "2026-01-01",
            "change": "modified",
            "path": "sample.py",
            "line": 3,
        }],
    }, destination)
    page = destination.read_text(encoding="utf-8")
    assert message not in page
    payload = re.search(r'id="timeline-data"[^>]*>(.*?)</script>', page).group(1)
    data = json.loads(payload)
    assert data["node"]["id"] == "sample.read"
    assert data["changes"][0]["commit_message"] == message
    assert data["changes"][0]["line"] == 3
