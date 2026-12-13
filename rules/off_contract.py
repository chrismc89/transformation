"""
Rule: off-contract spend.

A purchase order that is not tied to any tracked procurement initiative. Money is being
spent with no savings plan, owner or Jira item behind it.

Two cases, both reported:
  - no_jira_key:       the PO has no Jira key.
  - unknown_jira_key:  the PO names a Jira key that is not in the known set (only checked
                       when `known_jira_keys` is given).

Pure function. No network, no clock, no files. Every finding carries source_event_ids.
A PO whose spend cannot be read is still reported, with spend marked unknown. The missing
link is a fact on its own, and hiding the PO would hide the problem.
"""

from decimal import Decimal, InvalidOperation

RULE_ID = "off-contract-spend"
PRIORITY = 3


def _spend(row):
    """Invoiced amount as a Decimal, or None when it cannot be read."""
    try:
        out = Decimal(str(row.get("invoiced_amount")).strip())
    except (InvalidOperation, AttributeError):
        return None
    if not out.is_finite() or out < 0:
        return None
    return out


def evaluate(purchase_orders, known_jira_keys=None):
    """Return (findings, skipped).

    findings: one per off-contract PO, largest known spend first, unknown spend last.
    skipped:  rows with no po_number (nothing to cite as evidence).
    """
    known = None if known_jira_keys is None else {k.strip() for k in known_jira_keys}
    findings, skipped = [], []

    for row in purchase_orders:
        po = (row.get("po_number") or "").strip()
        if not po:
            skipped.append({"po_number": "", "reason": "missing po_number"})
            continue

        key = (row.get("jira_key") or "").strip()
        if not key:
            reason = "no_jira_key"
        elif known is not None and key not in known:
            reason = "unknown_jira_key"
        else:
            continue

        vendor = (row.get("vendor") or "an unnamed vendor").strip()
        category = (row.get("category") or "").strip()
        spend = _spend(row)

        if spend is None:
            spend_text = "Spend could not be read."
        elif spend == 0:
            spend_text = "Nothing invoiced yet, so it can still be stopped or linked."
        else:
            spend_text = f"${spend:,.0f} invoiced so far."

        if reason == "no_jira_key":
            link_text = "has no Jira item"
        else:
            link_text = f"points to Jira item {key}, which is not tracked"
        where = f" ({category})" if category else ""

        findings.append({
            "priority": PRIORITY,
            "id": RULE_ID,
            "initiativeId": None,
            "reason": reason,
            "po_number": po,
            "title": f"Off-contract spend - PO {po} ({vendor})",
            "consequence": f"PO {po} with {vendor}{where} {link_text}. {spend_text}",
            "action": "Link the PO to a procurement initiative with an owner, or confirm it is approved spend outside the program.",
            "spend": None if spend is None else float(spend.quantize(Decimal("0.01"))),
            "source_event_ids": [f"erp:po:{po}"],
        })

    findings.sort(key=lambda f: (f["spend"] is None, -(f["spend"] or 0)))
    return findings, skipped
