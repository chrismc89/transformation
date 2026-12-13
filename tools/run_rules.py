"""
Run all four procurement rules on an ERP export and a Jira export, and print one ranked report.

Rules: claimed-not-invoiced (P1), savings-leak (P2), contract-ending (P2/P3), off-contract-spend (P3).

The reference date is never taken from the clock. Pass --as-of, or keep a manifest.json beside the
files (the generator writes one) and its "as_of" is used.

Usage:
  python tools/run_rules.py fixtures/synthetic-erp
  python tools/run_rules.py --erp erp.csv --jira jira.csv --as-of 2026-12-01 --format json

Exit codes: 0 ran (with or without findings), 1 bad input (missing file, column or date).
"""

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rules"))

import claimed_not_invoiced  # noqa: E402
import contract_ending  # noqa: E402
import off_contract  # noqa: E402
import savings_leak  # noqa: E402

ERP_REQUIRED = [
    "po_number", "jira_key", "vendor", "negotiated_price", "planned_quantity",
    "invoiced_quantity", "invoiced_amount", "contract_end", "status",
]
JIRA_REQUIRED = ["Issue key", "Status"]


class InputError(Exception):
    """The input cannot be used. The message says what is wrong, never what the data holds."""


def load_csv(path: Path, required):
    if not path.is_file():
        raise InputError(f"file not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in required if c not in header]
        if missing:
            raise InputError(f"{path.name} is missing column(s): {', '.join(missing)}")
        return [{(k or "").strip(): (v or "") for k, v in row.items()} for row in reader]


def _money_at_stake(finding):
    """The dollar figure a finding carries, whichever rule made it. None when it has none."""
    for field in ("overbilled_amount", "spend", "remaining_value"):
        if finding.get(field) is not None:
            return finding[field]
    return None


def _sort_key(finding):
    """Priority first, then rule (so dollar figures of one kind sit together), then money
    at stake (largest first, none last), then the PO or initiative id for a stable order."""
    money = _money_at_stake(finding)
    return (
        finding["priority"],
        finding["id"],
        money is None,
        -(money or 0),
        finding.get("po_number") or finding.get("initiativeId") or "",
    )


def run_all(erp, jira, as_of: date):
    """Run every rule. Returns {"findings": [...], "skipped": [...], "counts": {...}}."""
    jira_keys = {j["Issue key"].strip() for j in jira if j.get("Issue key", "").strip()}

    runs = [
        ("claimed-not-invoiced", claimed_not_invoiced.evaluate(erp, jira)),
        ("savings-leak", savings_leak.evaluate(erp)),
        ("contract-ending", contract_ending.evaluate(erp, as_of)),
        ("off-contract-spend", off_contract.evaluate(erp, known_jira_keys=jira_keys)),
    ]

    findings, skipped, counts = [], [], {}
    for rule_id, (found, skip) in runs:
        findings.extend(found)
        skipped.extend({"rule": rule_id, **s} for s in skip)
        counts[rule_id] = len(found)

    # Same PO can trip several rules. Keep each finding.
    findings.sort(key=_sort_key)
    return {"findings": findings, "skipped": skipped, "counts": counts}


def render_markdown(result, as_of: date) -> str:
    lines = [f"# Procurement signals - as of {as_of.isoformat()}", ""]
    counts = result["counts"]
    lines.append("| Rule | Findings |")
    lines.append("|---|---|")
    for rule_id, n in counts.items():
        lines.append(f"| {rule_id} | {n} |")
    lines.append("")

    if not result["findings"]:
        lines += ["No findings.", ""]
    for f in result["findings"]:
        lines.append(f"## P{f['priority']} - {f['title']}")
        lines.append(f"- {f['consequence']}")
        lines.append(f"- Action: {f['action']}")
        lines.append(f"- Evidence: {', '.join(f['source_event_ids'])}")
        lines.append("")

    if result["skipped"]:
        lines.append("## Could not judge")
        for s in result["skipped"]:
            ref = s.get("po_number") or s.get("jira_key") or "(no id)"
            lines.append(f"- {s['rule']}: {ref} - {s['reason']}")
        lines.append("")
    return "\n".join(lines)


def _as_of(args, folder):
    if args.as_of:
        text = args.as_of
    elif folder and (folder / "manifest.json").is_file():
        text = json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("as_of", "")
    else:
        raise InputError("no reference date: pass --as-of YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise InputError("reference date must be YYYY-MM-DD")


def main(argv=None, out=None):
    out = out or sys.stdout
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", nargs="?", help="folder with erp_purchase_orders.csv and jira_items.csv")
    p.add_argument("--erp")
    p.add_argument("--jira")
    p.add_argument("--as-of")
    p.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = p.parse_args(argv)

    try:
        folder = Path(args.folder) if args.folder else None
        erp_path = Path(args.erp) if args.erp else (folder / "erp_purchase_orders.csv" if folder else None)
        jira_path = Path(args.jira) if args.jira else (folder / "jira_items.csv" if folder else None)
        if erp_path is None or jira_path is None:
            raise InputError("give a folder, or both --erp and --jira")
        as_of = _as_of(args, folder)
        result = run_all(load_csv(erp_path, ERP_REQUIRED), load_csv(jira_path, JIRA_REQUIRED), as_of)
    except InputError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    if args.format == "json":
        out.write(json.dumps({"as_of": as_of.isoformat(), **result}, indent=2) + "\n")
    else:
        out.write(render_markdown(result, as_of) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
