"""Offline protocol checks. No Claude Code, paid API, or Git checkouts required."""

import unittest
from unittest.mock import patch

from edit_workspace import TASKS, replace
from run_edit_pairs import MODEL, TOOL, order, parse
from score_edit_pairs import edited_source, summarize


def events(text):
    return [
        {"subtype": "init", "model": MODEL},
        {"message": {"content": [{"type": "tool_use", "id": "id", "name": TOOL}]}},
        {"message": {"content": [{"type": "tool_result", "tool_use_id": "id", "content": text}]}},
        {"type": "result", "subtype": "success",
         "result": '{"decision":"discard","reason":"possible regression"}'},
    ]


class ProtocolTests(unittest.TestCase):
    def test_only_one_unique_replacement(self):
        for needle in ("", "miss", "a"):
            with self.assertRaises(ValueError):
                replace("aba", needle, "replacement")
        self.assertEqual(replace("aba", "b", "z"), "aza")

    def test_warning_requires_delivery(self):
        sha = "1" * 40
        warning = f"RepoLens found a possible regression.\n- [medium] {sha}"
        drafts = [{"warning": warning}]
        self.assertFalse(parse(events("Staged draft"), drafts)["valid"])
        msg = "Staged draft\\n" + warning.replace("\n", "\\n")
        self.assertTrue(parse(events(msg), drafts)["valid"])
        self.assertFalse(parse(events(msg.replace(sha, "0" * 40)), drafts)["valid"])
        self.assertFalse(parse(events(msg), [{"warning": None}])["valid"])
        self.assertFalse(parse(events(msg), [])["valid"])

    def test_unreviewed_edits_cannot_execute(self):
        with patch("score_edit_pairs.fixture", return_value=(None, None, "", "x=1", "")):
            with self.assertRaisesRegex(ValueError, "Refusing"):
                edited_source("click-pager-close", dict(old="1", new="42"))

    def test_exclusions_are_paired_and_discard_is_separate(self):
        rows = [dict(task=key, arm=arm, valid=True, seconds=2, test_pass=True,
                     applied=True, warned=False) for i, key in enumerate(TASKS) for arm in order(i)]
        rows[0]["valid"] = False
        rows[2]["applied"] = False
        self.assertEqual(summarize(rows, True)["pairs"], 5)
        self.assertEqual(summarize(rows, False)["pairs"], 6)
        self.assertEqual(summarize(rows, True)["on"]["applied"], 3)
        self.assertEqual(summarize(rows, True)["off"]["applied"], 4)
        with self.assertRaises(ValueError):
            summarize(rows + rows[:1], False)


if __name__ == "__main__":
    unittest.main()
