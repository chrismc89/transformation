"""
Tests for tools/run_rules.py. Run from the repo root:
  python -m unittest tests/test_run_rules.py
"""

import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import run_rules  # noqa: E402
import synthetic_erp as gen  # noqa: E402


def make_folder(tmp: Path, seed=42):
    erp, jira, manifest = gen.generate(seed)
    gen._write_csv(tmp / "erp_purchase_orders.csv", gen.ERP_COLUMNS, erp)
    gen._write_csv(tmp / "jira_items.csv", gen.JIRA_COLUMNS, jira)
    (tmp / "manifest.json").write_text(
        json.dumps({"as_of": gen.AS_OF.isoformat(), "planted": manifest}), encoding="utf-8"
    )
    return manifest


def run(argv):
    out = io.StringIO()
    code = run_rules.main(argv, out=out)
    return code, out.getvalue()


class RunRules(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.manifest = make_folder(self.dir)

    def test_json_finds_every_planted_problem_and_nothing_else(self):
        code, text = run([str(self.dir), "--format", "json"])
        self.assertEqual(code, 0)
        data = json.loads(text)
        self.assertEqual(data["as_of"], "2026-12-01")
        self.assertEqual(
            data["counts"],
            {"claimed-not-invoiced": 2, "savings-leak": 2, "contract-ending": 2, "off-contract-spend": 2},
        )
        self.assertEqual(data["skipped"], [])
        self.assertEqual(len(data["findings"]), 8)

    def test_findings_match_manifest_ids(self):
        _, text = run([str(self.dir), "--format", "json"])
        findings = json.loads(text)["findings"]
        for problem, rule_id, field_f, field_m in [
            ("savings_leak", "savings-leak", "po_number", "po_number"),
            ("off_contract", "off-contract-spend", "po_number", "po_number"),
            ("contract_ending", "contract-ending", "po_number", "po_number"),
            ("claimed_not_invoiced", "claimed-not-invoiced", "initiativeId", "jira_key"),
        ]:
            got = {f[field_f] for f in findings if f["id"] == rule_id}
            want = {m[field_m] for m in self.manifest if m["problem"] == problem}
            self.assertEqual(got, want, rule_id)

    def test_every_finding_has_evidence(self):
        _, text = run([str(self.dir), "--format", "json"])
        for f in json.loads(text)["findings"]:
            self.assertTrue(f["source_event_ids"])

    def test_sorted_by_priority(self):
        _, text = run([str(self.dir), "--format", "json"])
        pri = [f["priority"] for f in json.loads(text)["findings"]]
        self.assertEqual(pri, sorted(pri))
        self.assertEqual(pri[0], 1)

    def test_within_a_priority_largest_money_first(self):
        _, text = run([str(self.dir), "--format", "json"])
        leaks = [f["overbilled_amount"] for f in json.loads(text)["findings"] if f["id"] == "savings-leak"]
        self.assertEqual(leaks, sorted(leaks, reverse=True))

    def test_findings_without_money_sort_after_those_with_money(self):
        findings = [
            {"priority": 1, "id": "a", "initiativeId": "X"},
            {"priority": 1, "id": "b", "po_number": "P", "spend": 5.0},
        ]
        findings.sort(key=run_rules._sort_key)
        self.assertEqual([f["id"] for f in findings], ["a", "b"])  # same priority: rule first

        same_rule = [
            {"priority": 1, "id": "r", "initiativeId": "X"},
            {"priority": 1, "id": "r", "po_number": "P", "spend": 5.0},
        ]
        same_rule.sort(key=run_rules._sort_key)
        self.assertEqual([f.get("spend") for f in same_rule], [5.0, None])

    def test_p3_groups_by_rule_then_largest_money(self):
        _, text = run([str(self.dir), "--format", "json"])
        p3 = [f for f in json.loads(text)["findings"] if f["priority"] == 3]
        self.assertEqual([f["id"] for f in p3], ["contract-ending"] * 2 + ["off-contract-spend"] * 2)
        for rule_id, field in (("contract-ending", "remaining_value"), ("off-contract-spend", "spend")):
            amounts = [f[field] for f in p3 if f["id"] == rule_id]
            self.assertEqual(amounts, sorted(amounts, reverse=True))

    def test_plural_wording(self):
        _, text = run([str(self.dir)])
        self.assertIn("1 purchase order shows", text)
        self.assertIn("2 purchase orders show", text)
        self.assertNotIn("(s)", text)

    def test_markdown_report(self):
        code, text = run([str(self.dir)])
        self.assertEqual(code, 0)
        self.assertIn("# Procurement signals - as of 2026-12-01", text)
        self.assertIn("| claimed-not-invoiced | 2 |", text)
        self.assertIn("## P1 - Claimed but not invoiced", text)
        self.assertIn("Evidence: erp:po:", text)
        self.assertNotIn("Could not judge", text)

    def test_as_of_flag_overrides_manifest(self):
        _, text = run([str(self.dir), "--as-of", "2027-06-01", "--format", "json"])
        self.assertEqual(json.loads(text)["as_of"], "2027-06-01")

    def test_no_date_anywhere_is_an_error_not_a_clock_read(self):
        (self.dir / "manifest.json").unlink()
        code, text = run([str(self.dir)])
        self.assertEqual((code, text), (1, ""))

    def test_bad_date_is_an_error(self):
        self.assertEqual(run([str(self.dir), "--as-of", "yesterday"])[0], 1)

    def test_missing_file_is_an_error(self):
        (self.dir / "jira_items.csv").unlink()
        self.assertEqual(run([str(self.dir)])[0], 1)

    def test_missing_column_is_an_error_naming_the_column(self):
        path = self.dir / "erp_purchase_orders.csv"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0].replace("invoiced_amount", "invoiced_amt")
        path.write_text("\n".join(lines), encoding="utf-8")
        err = io.StringIO()
        old, sys.stderr = sys.stderr, err
        try:
            code, _ = run([str(self.dir)])
        finally:
            sys.stderr = old
        self.assertEqual(code, 1)
        self.assertIn("invoiced_amount", err.getvalue())

    def test_no_arguments_is_an_error(self):
        self.assertEqual(run([])[0], 1)

    def test_unreadable_rows_show_under_could_not_judge(self):
        path = self.dir / "erp_purchase_orders.csv"
        lines = path.read_text(encoding="utf-8").splitlines()
        # Break the contract_end of the first data row.
        cells = lines[1].split(",")
        cells[gen.ERP_COLUMNS.index("contract_end")] = "not-a-date"
        lines[1] = ",".join(cells)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, out = run([str(self.dir)])
        self.assertEqual(code, 0)
        self.assertIn("## Could not judge", out)
        self.assertIn("contract-ending", out.split("## Could not judge")[1])

    def test_run_all_is_pure_on_plain_lists(self):
        result = run_rules.run_all([], [], date(2026, 12, 1))
        self.assertEqual(result["findings"], [])
        self.assertEqual(sum(result["counts"].values()), 0)


if __name__ == "__main__":
    unittest.main()
