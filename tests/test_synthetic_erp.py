"""
Checks the synthetic ERP generator: the manifest must match what the CSV files really contain.

Each detector below reads only the CSV files, never the manifest. The test then compares
what the detectors find with what the manifest says was planted. Run with:
  python -m unittest tests/test_synthetic_erp.py
"""

import csv
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import synthetic_erp as gen  # noqa: E402

AS_OF = gen.AS_OF


def write_all(out: Path, seed=42, initiatives=12):
    erp, jira, manifest = gen.generate(seed, initiatives)
    gen._write_csv(out / "erp.csv", gen.ERP_COLUMNS, erp)
    gen._write_csv(out / "jira.csv", gen.JIRA_COLUMNS, jira)
    return out / "erp.csv", out / "jira.csv", manifest


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# Detectors: read the files only.

def find_savings_leaks(erp):
    found = set()
    for r in erp:
        qty = float(r["invoiced_quantity"])
        if qty > 0 and float(r["invoiced_amount"]) / qty > float(r["negotiated_price"]) * 1.001:
            found.add(r["po_number"])
    return found


def find_off_contract(erp):
    return {r["po_number"] for r in erp if not r["jira_key"].strip()}


def find_contract_ending(erp):
    soon = AS_OF + timedelta(days=30)
    return {
        r["po_number"] for r in erp
        if AS_OF <= date.fromisoformat(r["contract_end"]) <= soon and r["status"] != "Closed"
    }


def find_claimed_not_invoiced(erp, jira):
    done = {j["Issue key"] for j in jira if j["Status"] == "Done"}
    invoiced = {}
    for r in erp:
        invoiced[r["jira_key"]] = invoiced.get(r["jira_key"], 0) + float(r["invoiced_quantity"])
    return {k for k in done if invoiced.get(k, 0) == 0}


class SyntheticErpManifest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        erp_path, jira_path, self.manifest = write_all(Path(self._tmp.name))
        self.erp, self.jira = read(erp_path), read(jira_path)

    def planted(self, problem):
        return [m for m in self.manifest if m["problem"] == problem]

    def test_savings_leak(self):
        expected = {m["po_number"] for m in self.planted("savings_leak")}
        self.assertEqual(len(expected), 2)
        self.assertEqual(find_savings_leaks(self.erp), expected)

    def test_off_contract(self):
        expected = {m["po_number"] for m in self.planted("off_contract")}
        self.assertEqual(len(expected), 2)
        self.assertEqual(find_off_contract(self.erp), expected)

    def test_contract_ending(self):
        expected = {m["po_number"] for m in self.planted("contract_ending")}
        self.assertEqual(len(expected), 2)
        self.assertEqual(find_contract_ending(self.erp), expected)

    def test_claimed_not_invoiced(self):
        expected = {m["jira_key"] for m in self.planted("claimed_not_invoiced")}
        self.assertEqual(len(expected), 2)
        self.assertEqual(find_claimed_not_invoiced(self.erp, self.jira), expected)

    def test_manifest_has_only_known_problems(self):
        self.assertEqual({m["problem"] for m in self.manifest}, set(gen.PLANTS) | {"off_contract"})

    def test_every_planted_po_exists(self):
        pos = {r["po_number"] for r in self.erp}
        for m in self.manifest:
            for po in [m.get("po_number")] + m.get("po_numbers", []):
                if po:
                    self.assertIn(po, pos)

    def test_every_jira_key_in_erp_exists_in_jira(self):
        keys = {j["Issue key"] for j in self.jira}
        for r in self.erp:
            if r["jira_key"]:
                self.assertIn(r["jira_key"], keys)

    def test_po_numbers_are_unique(self):
        pos = [r["po_number"] for r in self.erp]
        self.assertEqual(len(pos), len(set(pos)))

    def test_clean_rows_do_not_trigger_money_rule(self):
        # Every PO that is not a planted leak is billed at the negotiated price.
        leaks = {m["po_number"] for m in self.planted("savings_leak")}
        for r in self.erp:
            if r["po_number"] not in leaks and float(r["invoiced_quantity"]) > 0:
                unit = float(r["invoiced_amount"]) / float(r["invoiced_quantity"])
                self.assertAlmostEqual(unit, float(r["negotiated_price"]), delta=0.01)

    def test_same_seed_same_output(self):
        a = gen.generate(7)
        b = gen.generate(7)
        self.assertEqual(a, b)

    def test_different_seed_different_output(self):
        self.assertNotEqual(gen.generate(1)[0], gen.generate(2)[0])

    def test_small_initiative_counts_still_plant_everything(self):
        for n in (6, 8, 20):
            _, _, manifest = gen.generate(3, n)
            self.assertEqual(
                {m["problem"] for m in manifest}, set(gen.PLANTS) | {"off_contract"}, f"initiatives={n}"
            )

    def test_manifest_file_is_valid_json(self):
        out = Path(self._tmp.name) / "m"
        import subprocess
        subprocess.run(
            [sys.executable, str(Path(gen.__file__)), "--out", str(out)], check=True, capture_output=True
        )
        data = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(data["synthetic"])
        self.assertEqual(data["as_of"], AS_OF.isoformat())


if __name__ == "__main__":
    unittest.main()
