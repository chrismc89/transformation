"""
Tests for rules/claimed_not_invoiced.py. Run from the repo root:
  python -m unittest tests/test_claimed_not_invoiced_rule.py
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rules"))
sys.path.insert(0, str(ROOT / "tools"))
import claimed_not_invoiced as rule  # noqa: E402
import synthetic_erp as gen  # noqa: E402


def item(key="PROC-1", status="Done", **kw):
    base = {"Issue key": key, "Status": status, "Summary": "Renegotiate Acme", "Assignee": "A. Rivera"}
    base.update(kw)
    return base


def po(n="1", key="PROC-1", qty="0"):
    return {"po_number": n, "jira_key": key, "invoiced_quantity": qty}


class ClaimedNotInvoicedRule(unittest.TestCase):
    def test_done_with_invoices_is_clean(self):
        self.assertEqual(rule.evaluate([po(qty="50")], [item()]), ([], []))

    def test_not_done_is_never_flagged(self):
        for status in ("In Progress", "Negotiating", "To Do"):
            self.assertEqual(rule.evaluate([po()], [item(status=status)]), ([], []), status)

    def test_done_with_zero_invoiced_is_flagged(self):
        findings, skipped = rule.evaluate([po("1"), po("2")], [item()])
        self.assertEqual(skipped, [])
        self.assertEqual(len(findings), 1)
        f = findings[0]
        self.assertEqual(f["id"], "claimed-not-invoiced")
        self.assertEqual(f["priority"], 1)
        self.assertEqual(f["reason"], "nothing_invoiced")
        self.assertEqual(f["initiativeId"], "PROC-1")
        self.assertEqual(f["source_event_ids"], ["jira:PROC-1", "erp:po:1", "erp:po:2"])

    def test_one_invoiced_po_among_several_is_clean(self):
        self.assertEqual(rule.evaluate([po("1"), po("2", qty="5")], [item()]), ([], []))

    def test_done_status_names_are_case_insensitive_and_configurable(self):
        self.assertEqual(len(rule.evaluate([po()], [item(status="DONE")])[0]), 1)
        self.assertEqual(len(rule.evaluate([po()], [item(status="Shipped")])[0]), 0)
        self.assertEqual(len(rule.evaluate([po()], [item(status="Shipped")], done_statuses={"shipped"})[0]), 1)

    def test_no_po_at_all_is_flagged_as_weaker_case(self):
        findings, _ = rule.evaluate([], [item()])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["reason"], "no_po_found")
        self.assertEqual(findings[0]["source_event_ids"], ["jira:PROC-1"])

    def test_unreadable_quantity_with_no_other_invoices_is_skipped_not_flagged(self):
        findings, skipped = rule.evaluate([po("1", qty="abc"), po("2", qty="0")], [item()])
        self.assertEqual(findings, [])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["jira_key"], "PROC-1")

    def test_unreadable_quantity_is_fine_when_another_po_shows_invoices(self):
        self.assertEqual(rule.evaluate([po("1", qty="abc"), po("2", qty="9")], [item()]), ([], []))

    def test_negative_or_nan_quantity_counts_as_unreadable(self):
        for bad in ("-1", "nan", ""):
            findings, skipped = rule.evaluate([po(qty=bad)], [item()])
            self.assertEqual(findings, [], bad)
            self.assertEqual(len(skipped), 1, bad)

    def test_missing_issue_key_is_skipped_with_reason(self):
        findings, skipped = rule.evaluate([], [item(key="")])
        self.assertEqual(findings, [])
        self.assertTrue(skipped[0]["reason"])

    def test_po_without_key_is_not_matched_to_anything(self):
        findings, _ = rule.evaluate([po(key="", qty="9")], [item()])
        self.assertEqual(findings[0]["reason"], "no_po_found")

    def test_nothing_invoiced_sorts_before_no_po(self):
        findings, _ = rule.evaluate([po(key="B")], [item(key="A"), item(key="B")])
        self.assertEqual([f["initiativeId"] for f in findings], ["B", "A"])

    def test_finds_exactly_the_planted_items_in_synthetic_data(self):
        for seed in (1, 42, 99):
            erp, jira, manifest = gen.generate(seed)
            planted = {m["jira_key"] for m in manifest if m["problem"] == "claimed_not_invoiced"}
            rows = [{k: str(v) for k, v in r.items()} for r in erp]
            findings, skipped = rule.evaluate(rows, jira)
            self.assertEqual({f["initiativeId"] for f in findings}, planted, f"seed={seed}")
            self.assertEqual({f["reason"] for f in findings}, {"nothing_invoiced"}, f"seed={seed}")
            self.assertEqual(skipped, [], f"seed={seed}")


if __name__ == "__main__":
    unittest.main()
