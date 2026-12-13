# Plan: bring procurement signals into Agentic PMO

Status: draft. Owner: Chris. Written 2026-12-12.
Source repos read: `transformation` (Signal Engine) and `agentic-pmo`. Not read: `vesalta-delivery` (PM Agent).

## 1. Goal

Support program and project procurement inside Agentic PMO. Reuse the Signal Engine rules and the savings view of risk. Keep Agentic PMO's rules: data only through the PM Agent API, no writes to source systems, every claim cited.

## 2. What each system is

| | Signal Engine (`transformation`) | Agentic PMO (`agentic-pmo`) |
|---|---|---|
| Language | Plain JavaScript, runs in the browser | Python 3.11 |
| Source | Asana, or demo fixtures | Jira (REST or CSV) |
| Data shape | Initiative with savings target, validated, realized, stage | Staging record: blocker, risk_signal, deliverable, status_update |
| Rules | 6 per-initiative + 1 portfolio, priority P1-P5 | Fixed ranking in `agents/analyst/rank.py` |
| Output | 4 browser views | Daily brief (JSON, Markdown, check file) and Slack summary |
| Host | Amplify + Lambda + S3 | Lightsail box, systemd timer, 06:00 America/Chicago |
| Evidence | None on signals | Every claim needs `source_event_ids` |

## 3. Fit

Both systems do the same job: read project data, apply rules, rank risk. The gap is the data. Agentic PMO records carry no money fields.

### What `vesalta-delivery` already has (review of 2026-12-12)

- No financial tools. About 38 tools, none for prices, invoices, POs, contracts or savings.
- One budget number, `budget_variance_pct`, read by `BudgetVarianceRule` (yellow at 10% or more, red at 25% or more). Nothing sets it from real data, so it starts at 0.0 and stays there.
- A staging record already carries free-form `raw_metadata` (plain JSON, up to 8,192 bytes). The gate reads only `status`, `labels`, `story_points` and `opened_on`. So PO facts can travel through Sensing without a change to the record shape.
- The gap is on the way out. The `analyst_agent` role has 10 read tools and none returns staged items or `raw_metadata`. A new read tool, or new brief fields, is the real `vesalta-delivery` work.
- Seven fixed event types, none for procurement. ERP rows would use `status_update` with PO keys in `raw_metadata`.
- Money values are not gated today. A negative or non-numeric price would pass.
- Not read: route code, and the shape of the `morning_brief` output.

## 4. Constraints from Agentic PMO (must hold)

1. Data only through the Core Agent API. No database access.
2. No writes to source systems (HLR-X4).
3. Synthetic or owner-owned data only in development and tests (HLR-X8).
4. No agent runs without an approved charter and a named owner (HLR-X1).
5. A change that needs a new PM Agent tool starts in `vesalta-delivery`.
6. No claim without `source_event_ids` (evidence-rules).
7. Status reports use status-taxonomy labels.
8. Merging to `main` is a deploy. Avoid 11:55-12:15 UTC.
9. Decision 0011 sets four entry conditions before stage C. Decision 0012 (Analyst calls `investigate_risk`) is a draft and should go first, one change at a time.

## 5. Approach: phases 0, 1, 1b, 2 and 3

### Phase 0: decide (no code)

| # | Task | Output |
|---|---|---|
| 0.1 | Confirm where procurement initiatives are tracked: Jira or Asana | A named source |
| 0.2 | Confirm an owner and a charter for procurement signals | Charter draft in `charters/` |
| 0.3 | Write decision record 0013 for this plan | `docs/decisions/0013-...md` |
| 0.4 | Confirm 0011 entry conditions and 0012 are done or sequenced | Ordering note |

### Phase 1: Jira-only procurement section (no PM Agent change)

Track procurement initiatives as Jira items with a `procurement` label. Jira carries no money, so this phase uses only dates, status and owners. The money rules are in Phase 1b and Phase 2.

| # | Task | File |
|---|---|---|
| 1.1 | Map the label to a `procurement` tag in staging records | `agents/sensing/mapping.py` |
| 1.2 | Add three rules: overdue and not done, stale update, owner concentration. Cite item ids. Use the Jira updated date, not a sync time. Thresholds in config. | `agents/analyst/rank.py`, `config.py` |
| 1.3 | Render a "Procurement" section. Escape all ticket text, which is untrusted. | `agents/analyst/render.py` |
| 1.4 | Add planted cases (synthetic only) and an optional section in the expected-result file | `evals/analyst/`, `agents/analyst/check.py` |

Gate: planted cases pass in CI. One scheduled run shows the section (`agentic-pmo-ctl brief check`).

Phase 1 and Phase 1b are independent. Phase 1b is already built. Phase 1 can be skipped if the team goes straight to Phase 2.

### Phase 1b: simulated ERP prototype (built, in `transformation`)

Procurement money normally lives in an ERP such as SAP or Oracle, with Jira holding the work. Agentic PMO has no ERP source and no money fields, so the ERP side is simulated first. This proves the rules and the data shape before any change to `agentic-pmo` or `vesalta-delivery`.

Decision (2026-12-12): procurement initiatives live in Jira. Money facts come from an ERP export, linked to Jira by the Jira key stored on each purchase order.

What exists now, all read-only and synthetic (HLR-X8):

| Piece | File | What it does |
|---|---|---|
| Data generator | `tools/synthetic_erp.py` | Writes a fake ERP purchase-order CSV, a matching Jira CSV and a `manifest.json` of planted problems. Same seed, same files. |
| Sample files | `fixtures/synthetic-erp/` | One run with seed 42. |
| Rule: claimed not invoiced | `rules/claimed_not_invoiced.py` | Jira item Done, every readable PO has zero invoiced quantity. P1. |
| Rule: savings leak | `rules/savings_leak.py` | A PO is billed above its negotiated unit price (1% tolerance). P2. |
| Rule: contract ending | `rules/contract_ending.py` | Contract ends within 30 days (P3) or has ended while the PO is open (P2). |
| Rule: off-contract spend | `rules/off_contract.py` | PO has no Jira key, or a key not in the known set. P3. |
| Runner | `tools/run_rules.py` | Runs all four rules and prints one ranked report (Markdown or JSON). |
| Tests | `tests/test_*.py` | 79 tests. Each rule must find exactly the planted problems on three seeds. |

Run it from the `transformation` folder:

```
python tools/run_rules.py fixtures/synthetic-erp
python -m unittest tests/test_run_rules.py
```

Design points that carry over to `agentic-pmo`:

1. **Pure functions.** No network, clock or files inside a rule. The reference date is passed in.
2. **Evidence on every finding.** Each finding lists `source_event_ids` such as `erp:po:4500001007` and `jira:PROC-7`.
3. **Honest skipping.** A row a rule cannot judge goes to a `skipped` list with a reason. It is never treated as clean.
4. **Exact money.** Decimal arithmetic, not floating point.
5. **Sort order.** Priority, then rule, then money at stake (largest first, none last).

Known limits:
- Priorities (P1 to P3), the 1% tolerance and the 30-day window are my choices. Confirm them with the owner.
- The off-contract rule cannot tell approved spend outside the program from true leakage.
- A Done item with no PO is reported as a weaker case (`no_po_found`), because some savings do not run through a PO.
- Column names are my design. Agree them with `vesalta-delivery` before Phase 2.
- Real SAP or Oracle exports will differ (field names, units, currency, partial invoices, credit notes). Keep the mapping in one file so a real source swaps in.

Gate to leave Phase 1b: all tests pass, and the owner agrees the four rules and their priorities.

### Phase 2: add savings numbers and the ERP source

This needs a change in `vesalta-delivery` first.

| # | Task | Repo |
|---|---|---|
| 2.1 | Define the PO keys that ride in `raw_metadata` (PO number, Jira key, negotiated price, planned and invoiced quantity, invoiced amount, contract end, PO status), plus the Signal Engine fields (target, validated, realized, stage). No change to the record shape or event types. Keep a record under 8,192 bytes. | `vesalta-delivery` |
| 2.2 | Add gate checks for those keys: hold back a negative or non-numeric value, or a missing PO number, with a reason. The gate reads none of them today. | `vesalta-delivery` |
| 2.2b | Give the Analyst a way to read them: one new read tool (preferred) or new `morning_brief` fields. Add the tool to the `analyst_agent` list in `agent_api/personas.py`, or the Analyst gets a 403. | `vesalta-delivery` |
| 2.3 | Add an `erp_csv` source beside `jira_csv`. Read-only. Link to Jira by key. Column mapping in one file. | `agentic-pmo` Sensing (`sources.py`, `mapping.py`) |
| 2.4 | Map Jira custom fields (or Asana fields) to the savings fields | `agentic-pmo` Sensing |
| 2.5 | Port the four ERP rules from `rules/` into the Analyst. Keep the same ids, priorities and evidence ids. | `agentic-pmo` Analyst (`rank.py`) |
| 2.6 | Add rules: validation gap, behind pace, forecast delta | `agentic-pmo` Analyst |
| 2.7 | Move the generator and manifest tests into `evals/` as planted cases | `agentic-pmo` |
| 2.8 | Add a savings line to the brief and the Slack summary | `agentic-pmo` Analyst |

Order: 2.1 and 2.2 deploy first, with a setting that is off by default. Then 2.3, 2.5 and 2.7 together in `agentic-pmo`.

Port the Signal Engine thresholds as config values, not constants: validation gap 75%, pacing tolerance 10%, forecast delta 8%, stale 14 days, stalled 21 days.

Gate: the gate in the PM Agent accepts and holds back bad money values with a reason. Planted cases cover both.

### Phase 3: optional views and Asana

| # | Task | Notes |
|---|---|---|
| 3.1 | Add an Asana source in `agents/sensing/sources.py` | Only if procurement lives in Asana. Read-only. Handle Asana paging. |
| 3.2 | Procurement page in `console/` | Console is planned, not built. Reuse the Signal Engine views as a design reference. |

## 6. Rule mapping

| Signal Engine rule | Priority | Phase | Data needed |
|---|---|---|---|
| critical-initiative-overdue | P1 | 1 | Due date, status |
| validation-gap-at-risk | P1 | 2 | Target, validated, stage |
| pipeline-stalled | P2 | 1 | Last change date |
| stale-asana-update | P2 | 1 | Last change date |
| behind-pace | P3 | 2 | Target, realized, dates |
| forecast-delta | P5 | 2 | Prior validated, validated |
| owner-concentration | P4 | 1 | Owner, other signals |
| claimed-not-invoiced (new) | P1 | 1b built, 2 port | Jira status, PO invoiced quantity |
| savings-leak (new) | P2 | 1b built, 2 port | Negotiated price, invoiced amount and quantity |
| contract-ending (new) | P3 / P2 expired | 1b built, 2 port | Contract end date, PO status |
| off-contract-spend (new) | P3 | 1b built, 2 port | PO Jira key, invoiced amount |

## 7. Fixes before porting code

Do not copy these problems from the Signal Engine.

| Problem | Fix |
|---|---|
| Dedup code is copied in two functions | Write it once |
| `lastSyncedAt` measures the sync, not task activity | Use the source system's updated date |
| Signals have no evidence | Attach `source_event_ids` to every finding |
| No sign-in check in the Lambda code | Not needed here. Agentic PMO uses scoped agent tokens. Fix it in the Signal Engine on its own. |
| Dedup compares all pairs | Fine for small sets. Add a cap or index if findings grow. |

## 8. Risks

| Risk | Effect | Reduce by |
|---|---|---|
| Rules fire on wrong dates | False red items | Use source updated dates. Planted cases for stale and overdue. |
| New section confuses the brief | Reader loses trust | Show it only when `procurement` items exist. |
| Narratives come back UNVERIFIED | Weak claims | Keep claims to cited facts. Do not add narratives for procurement in Phase 1. |
| A deploy lands near the daily run | A run fails | Merge outside 11:55-12:15 UTC. One change per deploy. |
| Cross-repo order | Broken Analyst | Deploy `vesalta-delivery` first. Add a feature flag, default off. |

## 9. Rollout and undo

1. One PR per task group. One deploy at a time.
2. Every new setting defaults to off, as in decision 0012.
3. Undo: set the setting to off, or revert the PR. A revert on `main` is a deploy.

## 10. Open questions

Answered:
1. Where procurement is tracked: Jira (decided 2026-12-12). Asana is optional, Phase 3.
5. Synthetic data: yes, `tools/synthetic_erp.py` (Phase 1b).

Still open:
2. Who owns the procurement charter?
3. Are there Jira custom fields for savings, or must they be created?
4. Should procurement sit in the same brief or a separate one?
6. Which real ERP (SAP or Oracle), and can it export purchase orders, invoices and contracts read-only? What are its field names, currency and credit-note handling?
7. Are the rule priorities (P1 to P3), the 1% price tolerance and the 30-day contract window right for the owner?
8. How should the off-contract rule treat approved spend outside the program?

## 11. Effort (rough)

| Phase | Size |
|---|---|
| 0 | Half a day |
| 1 | 2-3 days (optional, Jira-only) |
| 1b | Done (generator, 4 rules, runner, 79 tests) |
| 2 | 2-3 weeks, split across two repos (adds the ERP source and the rule port) |
| 3 | 1-2 weeks, optional |
