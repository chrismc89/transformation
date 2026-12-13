"""
Rule: contract ending soon.

A purchase order whose contract ends within the warning window, or has already ended while
the PO is still open. Negotiated prices stop at contract end, so the savings stop with them
unless the contract is renewed or rebid.

Two cases, both reported:
  - ending_soon: contract_end is today or within `window_days`. Priority P3.
  - expired:     contract_end is in the past and the PO is not closed. Priority P2.

The reference date `as_of` is passed in. The rule never reads the clock.
A row with an unreadable contract_end is reported in `skipped` with a reason.
Every finding carries source_event_ids.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

RULE_ID = "contract-ending"
PRIORITY_ENDING_SOON = 3
PRIORITY_EXPIRED = 2

DEFAULT_WINDOW_DAYS = 30
DEFAULT_CLOSED_STATUSES = frozenset({"closed", "cancelled", "canceled"})


def _dec(value):
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        return None
    return out if out.is_finite() and out >= 0 else None


def _remaining_value(row):
    """Negotiated value of what is still to be bought, or None if it cannot be worked out."""
    planned, invoiced = _dec(row.get("planned_quantity")), _dec(row.get("invoiced_quantity"))
    price = _dec(row.get("negotiated_price"))
    if planned is None or invoiced is None or price is None:
        return None
    return max(planned - invoiced, Decimal(0)) * price


def evaluate(
    purchase_orders,
    as_of,
    window_days=DEFAULT_WINDOW_DAYS,
    closed_statuses=DEFAULT_CLOSED_STATUSES,
):
    """Return (findings, skipped).

    as_of: a datetime.date. Required.
    findings: expired first, then soonest end date first.
    skipped:  rows with no po_number or an unreadable contract_end.
    """
    if not isinstance(as_of, date):
        raise TypeError("as_of must be a datetime.date")
    closed = {s.strip().lower() for s in closed_statuses}
    findings, skipped = [], []

    for row in purchase_orders:
        po = (row.get("po_number") or "").strip()
        if not po:
            skipped.append({"po_number": "", "reason": "missing po_number"})
            continue
        if (row.get("status") or "").strip().lower() in closed:
            continue
        try:
            end = date.fromisoformat((row.get("contract_end") or "").strip())
        except ValueError:
            skipped.append({"po_number": po, "reason": "contract_end is not a valid YYYY-MM-DD date"})
            continue

        days_left = (end - as_of).days
        if days_left > window_days:
            continue

        vendor = (row.get("vendor") or "the vendor").strip()
        jira_key = (row.get("jira_key") or "").strip()
        remaining = _remaining_value(row)
        remaining_text = (
            f" About ${remaining:,.0f} of negotiated spend is still to be bought." if remaining else ""
        )

        def days(n):
            return f"{n} day" if n == 1 else f"{n} days"

        if days_left < 0:
            reason, priority = "expired", PRIORITY_EXPIRED
            when = f"ended {days(-days_left)} ago on {end.isoformat()}"
            action = f"Confirm whether {vendor} is still billing at the old price, then renew, rebid or close PO {po}."
        else:
            reason, priority = "ending_soon", PRIORITY_ENDING_SOON
            when = "ends today" if days_left == 0 else f"ends in {days(days_left)} on {end.isoformat()}"
            action = f"Decide now: renew, rebid or let the {vendor} contract lapse, before the negotiated price ends."

        findings.append({
            "priority": priority,
            "id": RULE_ID,
            "initiativeId": jira_key or None,
            "reason": reason,
            "po_number": po,
            "days_left": days_left,
            "contract_end": end.isoformat(),
            "title": f"Contract {'expired' if reason == 'expired' else 'ending soon'} - PO {po} ({vendor})",
            "consequence": f"The {vendor} contract on PO {po} {when}.{remaining_text}",
            "action": action,
            "remaining_value": None if remaining is None else float(remaining.quantize(Decimal("0.01"))),
            "source_event_ids": [f"erp:po:{po}"],
        })

    findings.sort(key=lambda f: (f["reason"] != "expired", f["days_left"]))
    return findings, skipped
