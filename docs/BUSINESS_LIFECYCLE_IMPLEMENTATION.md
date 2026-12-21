# Owned Business Operating Lifecycle

Source checkpoint: 2026-09-15. This document records implemented source
connections only. No test, compile, lint, simulation, browser, or live-save
qualification was run for this checkpoint.

## Implemented base connection

- `EconomyKernel` remains the production, inventory, and money authority.
  Opt-in operating costs run immediately before an active producer at the
  existing canonical UTC-hour economy boundary. There is no second production
  scheduler and no second balance ledger.
- A producer may carry an inert `business_operating_cost_v1` object in
  `economy_producers.state_json`. Existing producers without that key gain no
  charges, and a template does nothing until an authorized owner uses
  `player.business.interact` action `enable_lifecycle`.
- Enabling initializes the settlement clock at current campaign world time.
  It never charges earlier world time. Each boundary settles at most the
  authored `max_catch_up_periods` (hard bounded to 1..24) and each template is
  bounded to 16 overhead lines.
- Every overhead line names an existing canonical character, NPC, faction, or
  location payee. Settlement uses `EconomyKernel._transfer_balance_db`; money
  leaves the producer owner and reaches that real counterparty in the same
  owner-scoped world transaction. Self-payment and missing counterparties are
  rejected. There is no fictional sink and no free-fund path.
- Settlement receipts are durable and uniquely keyed by producer and due world
  time. Catch-up is deterministic and bounded. A boundary either preflights
  and settles the bounded group in the enclosing transaction or moves the
  policy to insolvency without a partial committed charge.
- If more complete periods are due than one bounded batch may settle, that
  batch advances only the operating-cost clock. Recipe output remains deferred
  while the policy stays active; public status reports a bounded pending-period
  count and truncation flag. A producer never receives output while older
  complete overhead periods remain unpaid.
- Unaffordable overhead, invalidated counterparties, payer changes, and linked
  canonical payroll `insufficient_funds` state pause the producer before its
  recipe can run. The operating policy records a stable failure code. Ordinary
  `resume` is rejected while insolvent.
- `recover` rechecks current owner authority, counterparties, canonical payroll
  state, and affordability. Each call pays at most one configured bounded batch
  of the pre-pause overhead backlog and preserves the exact next due timestamp;
  the business remains insolvent and paused until all such periods are paid.
  Only then does it shift the operating clock by the paused interval, preserving
  partial active time without charging for closed time, and resume through Economy's
  existing pause clock. Payroll-only recovery never invents or duplicates a
  wage payment.
- Manual `pause` and `resume` shift both production and operating-cost clocks.
  Paused time produces neither work credit nor retroactive overhead.
- A solvent owner may opt out only when no complete period is unpaid. Disable
  uses current campaign time while active and the exact pause timestamp while
  paused, without changing the due clock or receipts. Disable/re-enable cannot
  reset away an already-due period.
- An enabled lifecycle is bound to its current payer. A producer cannot be sold
  through the public acquisition adapter until that lifecycle is solvent and
  disabled.

## Payroll ownership and linking

NPC life remains the sole payroll writer. This implementation does not compute,
transfer, accrue, forgive, or replay wages. A paid `npc_jobs` document opts into
business aggregation by setting top-level metadata
`business_producer_id: <producer id>` alongside its existing
`employment_terms`. The terms' `employer_kind` and `employer_id` must exactly
match the producer owner.

Business status returns only bounded aggregates: linked/active job counts,
reservation/active-worker counts, cumulative canonical paid amount, and the
number currently blocked for insufficient funds. It does not expose employee
IDs. Because the existing simulation orders the hourly Economy boundary before
the daily employment boundary at an equal timestamp, a newly written payroll
block pauses production at the next Economy hour, not retroactively at the
earlier hour. This is an explicit scheduler-order seam, not a second payroll
preflight.

## Public player contract

The existing registered provider `player.business.interact` is extended in
place; no new provider or router registration exists. These zero-duration
mutations use the existing server execution key and economy transaction receipt:

- `{ "action": "enable_lifecycle", "producer_id": "..." }`
- `{ "action": "disable_lifecycle", "producer_id": "..." }`
- `{ "action": "recover", "producer_id": "..." }`

`options` and `status` include `operating_lifecycle`, authored overhead labels
and amounts (but not hidden counterparty or employee IDs), owner balance,
next-period affordability, aggregate payroll state, failure code, and only the
currently valid lifecycle actions. Existing locality, active-save-character,
ownership/faction-resource-leader, and combat checks are re-run in the write
transaction.

## Authoring shape

`business_setup.normalize_authored_business_operating_costs` and the canonical
producer save path validate this exact state value:

```json
{
  "cadence_hours": 24,
  "currency_key": "gp",
  "max_catch_up_periods": 3,
  "overhead": [
    {
      "line_id": "workshop-rent",
      "label": "Workshop rent",
      "payee_kind": "location",
      "payee_id": "town",
      "amount": 2.5
    }
  ]
}
```

Store it under producer state key `business_operating_cost_v1`. Amounts retain
fractional precision through canonical REAL balances; projections round only
receipt/status summaries to nine decimal places.

## Exact remaining seams and boundaries

- Shared schema/manifest artifacts may need regeneration by the release owner;
  runtime table definitions are already in `ECONOMY_SCHEMA`.
- Shared setting-authoring preflight does not yet provide a dedicated path-level
  diagnostic for this optional state key. The canonical producer save boundary
  still validates it before persistence. Adding a friendlier preflight message
  is a shared authoring enhancement, not required runtime registration.
- No default setting or starter workshop is assigned fictional operating terms.
  Settings must name their real payees and employment owner. This intentionally
  avoids silently charging existing saves or inventing setting-specific rent.
- Revenue still comes only from real market sales; this adapter does not promise
  customers, liquidity, or automatic output sale.
- Canonical employment's own blocked-wage/backpay semantics are unchanged.
  This layer observes its authoritative result and must not be described as a
  replacement employment, accounting, taxation, or bankruptcy system.
- The lifecycle is an optional authored production condition, not an
  enforceable lease, tax, debt, creditor-remedy, or comprehensive commercial
  obligation model. It does not claim that every business liability exists.
- Source integration is implemented but unqualified in this checkpoint because
  the controlling instruction prohibited tests and all runtime QA.
