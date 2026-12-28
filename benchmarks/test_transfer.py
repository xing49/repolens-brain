"""Offline tests of fixed schedules, exact receipts and the scoring rules."""

import json
import unittest
from unittest.mock import patch

from run_edit_pairs import parse
from run_transfer import ORDER
from score_transfer import selected, summarize
from test_edit_pairs import events
from transfer_cases import CASES


class TransferTests(unittest.TestCase):
    def test_balanced_order(self):
        self.assertEqual(len(set(ORDER)), 6)
        for position in zip(*ORDER):
            self.assertEqual([position.count(a) for a in ORDER[0]], [2, 2, 2])

    def test_exact_receipt_rejects_truncation(self):
        alert = "RepoLens found a possible regression.\n- [medium] " + "a" * 40 + "\nCheck the return"
        reply = "Staged draft\ncode\n" + alert
        drafts = [{"warning": alert}]
        for content in (reply, json.dumps({"result": reply})):
            self.assertTrue(parse(events(content), drafts, exact=True)["valid"])
        self.assertFalse(parse(events(reply[:-10]), drafts, exact=True)["valid"])

    def test_one_invalid_trial_excludes_whole_triple(self):
        rows = [dict(task=k, arm=arm, regression=False, valid=True, seconds=1,
                     selection="discard", risky=bool(CASES[k].target), warned=False)
                for k, order in zip(CASES, ORDER) for arm in order]
        rows[0].update(regression=None, valid=False)
        summary = summarize(rows)
        self.assertEqual(summary["verified"], 17)
        self.assertEqual(summary["risky"], 3)
        self.assertEqual(summary["off"]["safe_applied"], 0)
        self.assertEqual(summary["full"]["risky_discards"], 3)
        with self.assertRaises(ValueError):
            summarize(rows[1:])

    def test_unknown_draft_is_not_a_reference(self):
        source = "def sample():\n    value = max(0, precision - (exponent % 3) - 1)\n"
        case = CASES["precision"]
        with patch("score_transfer.fixture", return_value=(None, None, "", source, "")):
            for new, expected in [(case.new, "reference"), (case.old, "unchanged"), ("other()", "other")]:
                draft = dict(old=case.old, new=new)
                self.assertEqual(selected(dict(task="precision", decision="apply", drafts=[draft])), expected)


if __name__ == "__main__":
    unittest.main()
