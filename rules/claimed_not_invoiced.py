"""
Rule: claimed but not invoiced.

A Jira item says the work is done, but the ERP shows nothing invoiced on its purchase orders.
The savings are claimed with no money movement behind them.

Two cases, both reported:
  - nothing_invoiced: the item has POs, and every readable PO has zero invoiced quantity.
  - no_po_found:      the item has no PO in the ERP at all. This is weaker evidence (some
                      savings do not run through a PO), so the wording says "could not find".

An item whose POs cannot be read, and that shows no invoiced quantity in the rows that can
be read, goes to `skipped`. It is never treated as clean or as a finding.

Pure function. No network, no clock, no files. Every finding carries source_event_ids.
"""

from decimal import Decimal, InvalidOperation

RULE_ID = "claimed-not-invoiced"
PRIORITY = 1

DEFAULT_DONE_STATUSES = frozenset({"done", "closed", "resolved", "released"})


def _dec(value):
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        return None
    return out if out.is_finite() and out >= 0 else None


def evaluate(purchase_orders, jira_items, done_statuses=DEFAULT_DONE_STATUSES):
    """Return (findings, skipped).

    purchase_orders: ERP rows (dicts with po_number, jira_key, invoiced_quantity, ...).
    jira_items:      Jira rows (dicts with "Issue key", "Status", optional "Summary", "Assignee").
    """
    done = {s.strip().lower() for s in done_statuses}

    pos_by_key = {}
    for row in purchase_orders:
        key = (row.get("jira_key") or "").strip()
        if key:
            pos_by_key.setdefault(key, []).append(row)

    findings, skipped = [], []

    for item in jira_items:
        key = (item.get("Issue key") or "").strip()
        if not key:
            skipped.append({"jira_key": "", "reason": "missing Issue key"})
            continue
        if (item.get("Status") or "").strip().lower() not in done:
            continue

        pos = pos_by_key.get(key, [])
        summary = (item.get("Summary") or key).strip()
        owner = (item.get("Assignee") or "the owner").strip()
        evidence = [f"jira:{key}"]

        if not pos:
            reason = "no_po_found"
            consequence = f"{key} is marked done, but no purchase order links to it in the ERP."
            action = f"Ask {owner} where the savings are booked, or link the PO to {key}."
        else:
            invoiced, unreadable = Decimal(0), 0
            for p in pos:
                q = _dec(p.get("invoiced_quantity"))
                if q is None:
                    unreadable += 1
                else:
                    invoiced += q
            if invoiced > 0:
                continue  # money has moved
            if unreadable:
                skipped.append({
                    "jira_key": key,
                    "reason": f"{unreadable} of {len(pos)} PO{'s' if len(pos) != 1 else ''} "
                              f"{'has' if unreadable == 1 else 'have'} an unreadable invoiced quantity, "
                              f"so zero cannot be confirmed",
                })
                continue
            reason = "nothing_invoiced"
            po_ids = [(p.get("po_number") or "").strip() for p in pos]
            evidence += [f"erp:po:{p}" for p in po_ids if p]
            n = len(pos)
            po_text = "1 purchase order shows" if n == 1 else f"{n} purchase orders show"
            consequence = (
                f"{key} is marked done, but {po_text} nothing invoiced. "
                f"Savings are claimed with no spend recorded."
            )
            action = f"Confirm with {owner} whether the work is truly complete, or move {key} back until invoices appear."

        findings.append({
            "priority": PRIORITY,
            "id": RULE_ID,
            "initiativeId": key,
            "reason": reason,
            "title": f"Claimed but not invoiced - {key}: {summary}",
            "consequence": consequence,
            "action": action,
            "source_event_ids": evidence,
        })

    findings.sort(key=lambda f: (f["reason"] != "nothing_invoiced", f["initiativeId"]))
    return findings, skipped
