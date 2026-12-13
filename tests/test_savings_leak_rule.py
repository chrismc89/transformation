"""
Tests for rules/savings_leak.py. Run from the repo root:
  python -m unittest tests/test_savings_leak_rule.py
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rules"))
sys.path.insert(0, str(ROOT / "tools"))
import savings_leak as rule  # noqa: E402
import synthetic_erp as gen  # noqa: E402


def po(**kw):
    base = {
        "po_number": "4500000001", "jira_key": "PROC-1", "vendor": "Acme",
        "negotiated_price": "100", "invoiced_quantity": "10", "invoiced_amount": "1000",
    }
    base.update(kw)
    return base


class SavingsLeakRule(unittest.TestCase):
    def test_billed_at_negotiated_price_is_clean(self):
        findings, skipped = rule.evaluate([po()])
        self.assertEqual((findings, skipped), ([], []))

    def test_billed_above_negotiated_is_a_leak(self):
        findings, _ = rule.evaluate([po(invoiced_amount="1100")])
        self.assertEqual(len(findings), 1)
        f = findings[0]
        self.assertEqual(f["id"], "savings-leak")
        self.assertEqual(f["priority"], 2)
        self.assertEqual(f["initiativeId"], "PROC-1")
        self.assertEqual(f["overbilled_amount"], 100.0)
        self.assertEqual(f["pct_over"], 0.1)
        self.assertEqual(f["source_event_ids"], ["erp:po:4500000001"])

    def test_every_finding_has_evidence(self):
        findings, _ = rule.evaluate([po(invoiced_amount="1100")])
        for f in findings:
            self.assertTrue(f["source_event_ids"])

    def test_within_tolerance_is_not_a_leak(self):
        findings, _ = rule.evaluate([po(invoiced_amount="1005")])  # 0.5% over
        self.assertEqual(findings, [])

    def test_tolerance_can_be_tightened(self):
        findings, _ = rule.evaluate([po(invoiced_amount="1005")], tolerance_pct="0.001")
        self.assertEqual(len(findings), 1)

    def test_billed_below_negotiated_is_not_a_leak(self):
        findings, _ = rule.evaluate([po(invoiced_amount="900")])
        self.assertEqual(findings, [])

    def test_nothing_invoiced_is_not_a_leak_and_not_skipped(self):
        findings, skipped = rule.evaluate([po(invoiced_quantity="0", invoiced_amount="0")])
        self.assertEqual((findings, skipped), ([], []))

    def test_unreadable_rows_are_skipped_with_a_reason_not_ignored(self):
        rows = [
            po(po_number="A", invoiced_amount="abc"),
            po(po_number="B", negotiated_price=""),
            po(po_number="C", negotiated_price="0"),
            po(po_number="D", invoiced_quantity="-5"),
            po(po_number="E", invoiced_amount="nan"),
            po(po_number=""),
        ]
        findings, skipped = rule.evaluate(rows)
        self.assertEqual(findings, [])
        self.assertEqual(len(skipped), 6)
        for s in skipped:
            self.assertTrue(s["reason"])

    def test_missing_jira_key_still_reports_with_no_initiative(self):
        findings, _ = rule.evaluate([po(jira_key="", invoiced_amount="1100")])
        self.assertIsNone(findings[0]["initiativeId"])

    def test_worst_money_first(self):
        findings, _ = rule.evaluate([
            po(po_number="small", invoiced_amount="1100"),
            po(po_number="big", invoiced_amount="2000"),
        ])
        self.assertEqual([f["po_number"] for f in findings], ["big", "small"])

    def test_finds_exactly_the_planted_leaks_in_synthetic_data(self):
        for seed in (1, 42, 99):
            erp, _, manifest = gen.generate(seed)
            planted = {m["po_number"] for m in manifest if m["problem"] == "savings_leak"}
            findings, skipped = rule.evaluate([{k: str(v) for k, v in r.items()} for r in erp])
            self.assertEqual({f["po_number"] for f in findings}, planted, f"seed={seed}")
            self.assertEqual(skipped, [], f"seed={seed}")


if __name__ == "__main__":
    unittest.main()
