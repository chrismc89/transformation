"""
Rule: savings leak.

A purchase order is billed at a higher unit price than the price that was negotiated.
The savings that were promised are leaking back out through invoices.

Pure function. No network, no clock, no files. Input is ERP purchase order rows (dicts,
as read from the ERP CSV). Output is findings plus the rows it could not judge.

Every finding carries source_event_ids, so no claim stands without evidence.
A row it cannot judge is reported in `skipped` with a reason. It is never guessed at
and never treated as "no leak".
"""

from decimal import Decimal, InvalidOperation

RULE_ID = "savings-leak"
PRIORITY = 2

# Unit prices can differ by rounding. A bill within this share of the negotiated price is not a leak.
DEFAULT_TOLERANCE_PCT = Decimal("0.01")


def _dec(value, name):
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise ValueError(f"{name} is not a number")
    if not out.is_finite():
        raise ValueError(f"{name} is not a number")
    return out


def _money(d: Decimal) -> str:
    return f"${d:,.0f}"


def evaluate(purchase_orders, tolerance_pct=DEFAULT_TOLERANCE_PCT):
    """Return (findings, skipped).

    findings: list of dicts, one per leaking PO, worst money first.
    skipped:  list of {po_number, reason} for rows that could not be judged.
    """
    tolerance = Decimal(str(tolerance_pct))
    findings, skipped = [], []

    for row in purchase_orders:
        po = (row.get("po_number") or "").strip()
        if not po:
            skipped.append({"po_number": "", "reason": "missing po_number"})
            continue
        try:
            qty = _dec(row.get("invoiced_quantity"), "invoiced_quantity")
            amount = _dec(row.get("invoiced_amount"), "invoiced_amount")
            negotiated = _dec(row.get("negotiated_price"), "negotiated_price")
        except ValueError as err:
            skipped.append({"po_number": po, "reason": str(err)})
            continue

        if qty < 0 or amount < 0 or negotiated <= 0:
            skipped.append({"po_number": po, "reason": "negative quantity or amount, or non-positive negotiated price"})
            continue
        if qty == 0:
            continue  # nothing billed yet, so nothing can leak

        billed = amount / qty
        if billed <= negotiated * (1 + tolerance):
            continue

        overbilled = amount - negotiated * qty
        pct_over = (billed - negotiated) / negotiated
        jira_key = (row.get("jira_key") or "").strip()
        vendor = (row.get("vendor") or "the vendor").strip()

        findings.append({
            "priority": PRIORITY,
            "id": RULE_ID,
            "initiativeId": jira_key or None,
            "po_number": po,
            "title": f"Savings leak - PO {po} ({vendor})",
            "consequence": (
                f"Billed {billed:,.2f} per unit against a negotiated {negotiated:,.2f} "
                f"({pct_over:.0%} over). About {_money(overbilled)} over on {qty:,.0f} units."
            ),
            "action": (
                f"Ask {vendor} for a credit note or corrected invoice, "
                f"and check the contract price is loaded correctly in the ERP."
            ),
            "overbilled_amount": float(overbilled.quantize(Decimal("0.01"))),
            "pct_over": float(pct_over.quantize(Decimal("0.0001"))),
            "source_event_ids": [f"erp:po:{po}"],
        })

    findings.sort(key=lambda f: -f["overbilled_amount"])
    return findings, skipped
