"""
Tests for rules/off_contract.py. Run from the repo root:
  python -m unittest tests/test_off_contract_rule.py
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rules"))
sys.path.insert(0, str(ROOT / "tools"))
import off_contract as rule  # noqa: E402
import synthetic_erp as gen  # noqa: E402


def po(**kw):
    base = {
        "po_number": "4500000001", "jira_key": "PROC-1", "vendor": "Acme",
        "category": "Packaging", "invoiced_amount": "5000",
    }
    base.update(kw)
    return base


class OffContractRule(unittest.TestCase):
    def test_linked_po_is_clean(self):
        self.assertEqual(rule.evaluate([po()]), ([], []))

    def test_missing_key_is_off_contract(self):
        findings, _ = rule.evaluate([po(jira_key="")])
        self.assertEqual(len(findings), 1)
        f = findings[0]
        self.assertEqual(f["id"], "off-contract-spend")
        self.assertEqual(f["priority"], 3)
        self.assertEqual(f["reason"], "no_jira_key")
        self.assertEqual(f["spend"], 5000.0)
        self.assertEqual(f["source_event_ids"], ["erp:po:4500000001"])
        self.assertIn("$5,000", f["consequence"])

    def test_blank_spaces_count_as_missing(self):
        findings, _ = rule.evaluate([po(jira_key="   ")])
        self.assertEqual(len(findings), 1)

    def test_unknown_key_flagged_only_when_known_set_given(self):
        row = po(jira_key="PROC-99")
        self.assertEqual(rule.evaluate([row])[0], [])
        findings, _ = rule.evaluate([row], known_jira_keys={"PROC-1"})
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["reason"], "unknown_jira_key")
        self.assertIn("PROC-99", findings[0]["consequence"])

    def test_known_key_is_clean_with_known_set(self):
        self.assertEqual(rule.evaluate([po()], known_jira_keys={"PROC-1"}), ([], []))

    def test_unreadable_spend_is_still_reported(self):
        for bad in ("abc", "", "nan", "-5"):
            findings, skipped = rule.evaluate([po(jira_key="", invoiced_amount=bad)])
            self.assertEqual(len(findings), 1, bad)
            self.assertIsNone(findings[0]["spend"], bad)
            self.assertIn("could not be read", findings[0]["consequence"])
            self.assertEqual(skipped, [])

    def test_zero_spend_says_it_can_still_be_stopped(self):
        findings, _ = rule.evaluate([po(jira_key="", invoiced_amount="0")])
        self.assertIn("still be stopped", findings[0]["consequence"])

    def test_missing_po_number_is_skipped_with_reason(self):
        findings, skipped = rule.evaluate([po(po_number="", jira_key="")])
        self.assertEqual(findings, [])
        self.assertEqual(len(skipped), 1)
        self.assertTrue(skipped[0]["reason"])

    def test_order_largest_first_unknown_last(self):
        findings, _ = rule.evaluate([
            po(po_number="unk", jira_key="", invoiced_amount="x"),
            po(po_number="small", jira_key="", invoiced_amount="10"),
            po(po_number="big", jira_key="", invoiced_amount="9000"),
        ])
        self.assertEqual([f["po_number"] for f in findings], ["big", "small", "unk"])

    def test_every_finding_has_evidence(self):
        findings, _ = rule.evaluate([po(jira_key=""), po(po_number="2", jira_key="Z")], known_jira_keys=set())
        self.assertEqual(len(findings), 2)
        for f in findings:
            self.assertTrue(f["source_event_ids"])

    def test_finds_exactly_the_planted_off_contract_pos_in_synthetic_data(self):
        for seed in (1, 42, 99):
            erp, jira, manifest = gen.generate(seed)
            planted = {m["po_number"] for m in manifest if m["problem"] == "off_contract"}
            rows = [{k: str(v) for k, v in r.items()} for r in erp]
            keys = {j["Issue key"] for j in jira}
            for known in (None, keys):
                findings, skipped = rule.evaluate(rows, known_jira_keys=known)
                self.assertEqual({f["po_number"] for f in findings}, planted, f"seed={seed}")
                self.assertEqual(skipped, [])


if __name__ == "__main__":
    unittest.main()
