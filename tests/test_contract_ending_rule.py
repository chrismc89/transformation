"""
Tests for rules/contract_ending.py. Run from the repo root:
  python -m unittest tests/test_contract_ending_rule.py
"""

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rules"))
sys.path.insert(0, str(ROOT / "tools"))
import contract_ending as rule  # noqa: E402
import synthetic_erp as gen  # noqa: E402

TODAY = date(2026, 12, 1)


def po(days=10, **kw):
    base = {
        "po_number": "4500000001", "jira_key": "PROC-1", "vendor": "Acme", "status": "Received",
        "contract_end": (TODAY + timedelta(days=days)).isoformat(),
        "planned_quantity": "1000", "invoiced_quantity": "400", "negotiated_price": "10",
    }
    base.update(kw)
    return base


class ContractEndingRule(unittest.TestCase):
    def test_far_future_end_is_clean(self):
        self.assertEqual(rule.evaluate([po(days=120)], TODAY), ([], []))

    def test_ending_inside_window_is_flagged(self):
        findings, skipped = rule.evaluate([po(days=10)], TODAY)
        self.assertEqual(skipped, [])
        f = findings[0]
        self.assertEqual(f["id"], "contract-ending")
        self.assertEqual(f["reason"], "ending_soon")
        self.assertEqual(f["priority"], 3)
        self.assertEqual(f["days_left"], 10)
        self.assertEqual(f["initiativeId"], "PROC-1")
        self.assertEqual(f["remaining_value"], 6000.0)
        self.assertEqual(f["source_event_ids"], ["erp:po:4500000001"])

    def test_window_edges(self):
        self.assertEqual(len(rule.evaluate([po(days=30)], TODAY)[0]), 1)   # last day inside
        self.assertEqual(len(rule.evaluate([po(days=31)], TODAY)[0]), 0)   # first day outside
        self.assertEqual(len(rule.evaluate([po(days=0)], TODAY)[0]), 1)    # ends today
        self.assertIn("ends today", rule.evaluate([po(days=0)], TODAY)[0][0]["consequence"])

    def test_window_is_configurable(self):
        self.assertEqual(len(rule.evaluate([po(days=45)], TODAY, window_days=60)[0]), 1)
        self.assertEqual(len(rule.evaluate([po(days=10)], TODAY, window_days=5)[0]), 0)

    def test_already_ended_open_po_is_expired_and_higher_priority(self):
        findings, _ = rule.evaluate([po(days=-3)], TODAY)
        self.assertEqual(findings[0]["reason"], "expired")
        self.assertEqual(findings[0]["priority"], 2)
        self.assertIn("3 days ago", findings[0]["consequence"])

    def test_closed_and_cancelled_pos_are_ignored(self):
        for status in ("Closed", "CANCELLED", "canceled"):
            self.assertEqual(rule.evaluate([po(days=-3, status=status)], TODAY), ([], []), status)

    def test_invoiced_po_still_counts(self):
        self.assertEqual(len(rule.evaluate([po(days=10, status="Invoiced")], TODAY)[0]), 1)

    def test_bad_date_is_skipped_with_reason(self):
        for bad in ("", "soon", "2026-13-40", "12/01/2026"):
            findings, skipped = rule.evaluate([po(contract_end=bad)], TODAY)
            self.assertEqual(findings, [], bad)
            self.assertEqual(len(skipped), 1, bad)
            self.assertTrue(skipped[0]["reason"])

    def test_missing_po_number_is_skipped(self):
        findings, skipped = rule.evaluate([po(po_number="")], TODAY)
        self.assertEqual((findings, len(skipped)), ([], 1))

    def test_unreadable_quantities_still_report_with_unknown_value(self):
        findings, _ = rule.evaluate([po(planned_quantity="x")], TODAY)
        self.assertEqual(len(findings), 1)
        self.assertIsNone(findings[0]["remaining_value"])
        self.assertNotIn("still to be bought", findings[0]["consequence"])

    def test_over_invoiced_po_has_no_negative_remaining_value(self):
        findings, _ = rule.evaluate([po(invoiced_quantity="2000")], TODAY)
        self.assertEqual(findings[0]["remaining_value"], 0.0)

    def test_order_expired_first_then_soonest(self):
        findings, _ = rule.evaluate([
            po(po_number="late", days=20), po(po_number="soon", days=5), po(po_number="gone", days=-9),
        ], TODAY)
        self.assertEqual([f["po_number"] for f in findings], ["gone", "soon", "late"])

    def test_as_of_must_be_a_date_and_the_clock_is_never_read(self):
        with self.assertRaises(TypeError):
            rule.evaluate([po()], "2026-12-01")

    def test_finds_exactly_the_planted_contracts_in_synthetic_data(self):
        for seed in (1, 42, 99):
            erp, _, manifest = gen.generate(seed)
            planted = {m["po_number"] for m in manifest if m["problem"] == "contract_ending"}
            rows = [{k: str(v) for k, v in r.items()} for r in erp]
            findings, skipped = rule.evaluate(rows, gen.AS_OF)
            self.assertEqual({f["po_number"] for f in findings}, planted, f"seed={seed}")
            self.assertEqual({f["reason"] for f in findings}, {"ending_soon"}, f"seed={seed}")
            self.assertEqual(skipped, [], f"seed={seed}")


if __name__ == "__main__":
    unittest.main()
