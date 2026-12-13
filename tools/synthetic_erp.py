"""
Synthetic ERP export generator (SAP/Oracle style purchase orders) for procurement tests.

Writes three files to the output folder:
  erp_purchase_orders.csv  the fake ERP export
  jira_items.csv           matching fake Jira items (linked by Jira key)
  manifest.json            the planted problems, so a test can check each one is found

Synthetic data only. Same seed gives the same files. Standard library only.

Usage:
  python tools/synthetic_erp.py --out fixtures/synthetic-erp --seed 42
"""

import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

AS_OF = date(2026, 12, 1)

ERP_COLUMNS = [
    "po_number", "jira_key", "vendor", "category",
    "baseline_price", "negotiated_price", "planned_quantity",
    "invoiced_quantity", "invoiced_amount",
    "contract_start", "contract_end", "status", "last_changed",
]
JIRA_COLUMNS = ["Issue key", "Summary", "Status", "Assignee", "Updated"]

VENDORS = {
    "Packaging": ["Northfield Pack Co", "Brightbox Supply"],
    "Logistics": ["Harbor Freight Partners", "Redline Carriers"],
    "IT Hardware": ["Lumen Devices", "Corebyte Systems"],
    "Facilities": ["Evergreen Services", "Summit Maintenance"],
    "Raw Materials": ["Ironvale Metals", "Clearwater Plastics"],
    "Software": ["Cloudwick Labs", "Datamill Inc"],
}
OWNERS = ["A. Rivera", "J. Chen", "M. Okafor", "S. Patel", "L. Novak"]

# Planted problems: (code, how many). Each is recorded in the manifest.
PLANTS = ["savings_leak", "off_contract", "contract_ending", "claimed_not_invoiced"]


def _iso(d: date) -> str:
    return d.isoformat()


def _clean_po(rng, n, key, category, status):
    """A normal PO: invoiced at the negotiated price, dates consistent."""
    vendor = rng.choice(VENDORS[category])
    baseline = round(rng.uniform(8, 400), 2)
    negotiated = round(baseline * rng.uniform(0.82, 0.95), 2)
    planned = rng.randint(500, 20000)
    start = AS_OF - timedelta(days=rng.randint(120, 300))
    end = AS_OF + timedelta(days=rng.randint(120, 500))
    if status in ("Open",):
        invoiced_qty = 0
    elif status == "Received":
        invoiced_qty = int(planned * rng.uniform(0.1, 0.4))
    else:
        invoiced_qty = int(planned * rng.uniform(0.5, 1.0))
    return {
        "po_number": f"45{n:08d}",
        "jira_key": key,
        "vendor": vendor,
        "category": category,
        "baseline_price": baseline,
        "negotiated_price": negotiated,
        "planned_quantity": planned,
        "invoiced_quantity": invoiced_qty,
        "invoiced_amount": round(invoiced_qty * negotiated, 2),
        "contract_start": _iso(start),
        "contract_end": _iso(end),
        "status": status,
        "last_changed": _iso(AS_OF - timedelta(days=rng.randint(1, 12))),
    }


def generate(seed: int = 42, initiatives: int = 12):
    rng = random.Random(seed)
    categories = list(VENDORS)
    jira, erp, manifest = [], [], []
    po_n = 1000

    keys = [f"PROC-{i}" for i in range(1, initiatives + 1)]
    # Pick distinct initiatives for each planted problem. Keep the rest clean.
    pool = keys[:]
    rng.shuffle(pool)
    planted = {
        "savings_leak": pool[0:2],
        "contract_ending": pool[2:4],
        "claimed_not_invoiced": pool[4:6],
    }

    for key in keys:
        category = rng.choice(categories)
        owner = rng.choice(OWNERS)
        jira_status = rng.choice(["In Progress", "In Progress", "Negotiating", "Done"])
        pos = []
        for _ in range(rng.randint(1, 2)):
            po_n += 1
            status = rng.choice(["Open", "Received", "Invoiced", "Invoiced"])
            pos.append(_clean_po(rng, po_n, key, category, status))

        # A normal item that is Done must show some invoiced money. Only the planted
        # claimed_not_invoiced items may be Done with nothing invoiced.
        if jira_status == "Done" and key not in planted["claimed_not_invoiced"]:
            if not any(p["invoiced_quantity"] > 0 for p in pos):
                po = pos[0]
                po["status"] = "Invoiced"
                po["invoiced_quantity"] = po["planned_quantity"] // 2
                po["invoiced_amount"] = round(po["invoiced_quantity"] * po["negotiated_price"], 2)

        if key in planted["savings_leak"]:
            po = pos[0]
            po["status"] = "Invoiced"
            qty = max(po["invoiced_quantity"], 1000)
            po["invoiced_quantity"] = qty
            # Billed 8-15% above the negotiated price.
            leak_price = round(po["negotiated_price"] * rng.uniform(1.08, 1.15), 2)
            po["invoiced_amount"] = round(qty * leak_price, 2)
            manifest.append({
                "problem": "savings_leak", "jira_key": key, "po_number": po["po_number"],
                "negotiated_price": po["negotiated_price"], "billed_unit_price": leak_price,
            })

        if key in planted["contract_ending"]:
            po = pos[0]
            po["contract_end"] = _iso(AS_OF + timedelta(days=rng.randint(7, 25)))
            po["status"] = "Received"
            manifest.append({
                "problem": "contract_ending", "jira_key": key, "po_number": po["po_number"],
                "contract_end": po["contract_end"],
            })

        if key in planted["claimed_not_invoiced"]:
            jira_status = "Done"
            for po in pos:
                po["status"] = "Open"
                po["invoiced_quantity"] = 0
                po["invoiced_amount"] = 0.0
            manifest.append({
                "problem": "claimed_not_invoiced", "jira_key": key,
                "po_numbers": [p["po_number"] for p in pos], "jira_status": "Done",
            })

        jira.append({
            "Issue key": key,
            "Summary": f"{category} savings: renegotiate {pos[0]['vendor']}",
            "Status": jira_status,
            "Assignee": owner,
            "Updated": _iso(AS_OF - timedelta(days=rng.randint(1, 10))),
        })
        erp.extend(pos)

    # Off-contract spend: POs with no Jira key.
    for _ in range(2):
        po_n += 1
        category = rng.choice(categories)
        po = _clean_po(rng, po_n, "", category, "Invoiced")
        erp.append(po)
        manifest.append({"problem": "off_contract", "jira_key": "", "po_number": po["po_number"]})

    rng.shuffle(erp)
    return erp, jira, manifest


def _write_csv(path: Path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="fixtures/synthetic-erp")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--initiatives", type=int, default=12)
    args = parser.parse_args()

    if args.initiatives < 6:
        parser.error("--initiatives must be at least 6 (planted problems need distinct items)")

    erp, jira, manifest = generate(args.seed, args.initiatives)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / "erp_purchase_orders.csv", ERP_COLUMNS, erp)
    _write_csv(out / "jira_items.csv", JIRA_COLUMNS, jira)
    (out / "manifest.json").write_text(
        json.dumps({"as_of": _iso(AS_OF), "seed": args.seed, "synthetic": True, "planted": manifest}, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {len(erp)} POs, {len(jira)} Jira items, {len(manifest)} planted problems to {out}")


if __name__ == "__main__":
    main()
