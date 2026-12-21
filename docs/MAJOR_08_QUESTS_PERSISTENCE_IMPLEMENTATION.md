# Major 08 — Quest Persistence and Due-Event Freshness

Implementation and focused qualification note, 2026-09-16. Sparse due-event and
deadline freshness are qualified with disposable databases; the whole quest
feature category is not claimed complete.

## Existing lifecycle retained

`QuestRuntimeKernel` already owns validated acyclic quest graphs, authoritative
bindings, event/entity/time conditions, activation, success/failure/deadline
ordering, branch transitions, public redaction, idempotent transition receipts,
and the existing terminal callback used by funded institution missions. This work
does not introduce another quest engine or reward ledger. Existing terminal
settlement remains keyed to a newly-created `quest_completed` receipt, so its
fund/reward conservation and replay behavior remain owner-controlled.

## Correctness gap closed

The campaign quest cursor was a single event-ID high-water mark. Event IDs are
not chronological guarantees: the core event writer permits an explicit world
time, and Quest emits new historical-time transition events while processing an
older event. A future-dated lower ID could therefore block a due higher ID. The
runtime also evaluated deadlines after each 256-event batch even when another due
event—or an event emitted by that same batch—was still pending. A qualifying
pre-deadline event could be skipped while the quest irreversibly failed and a
terminal consequence settled.

## Implemented in `world_engine/quests.py`

- Added `quest_event_consumptions`, a sparse acknowledgement ledger above the
  existing contiguous campaign cursor. Existing saves preserve their current
  `last_event_id`; no historical event at or below that cursor is replayed.
- Added an indexed, SQL-bounded due selector using SQLite `julianday` for both
  cutoff comparison and ordering, followed by event ID for deterministic ties.
  This matches Python's existing policy that naive ISO timestamps are UTC and
  honors explicit offsets.
- Each processed due event is acknowledged idempotently. Cursor compaction stops
  immediately before the first unconsumed event in that campaign (global ID gaps
  belonging to other campaigns are legal). When the blocking future gap matures,
  the cursor advances across already-consumed sparse IDs and deletes the compacted
  acknowledgement range through the composite primary-key index.
- `step_db` re-queries after every bounded event batch. If any due unconsumed
  event remains, it does not evaluate world/entity/deadline boundaries and returns
  `more_events=True`, `boundary_deferred=True`. This includes transition events
  emitted during that same step.
- Once the due set is fresh, boundary evaluation proceeds with the existing
  failure-then-in-time-success-then-deadline policy. Boundary-emitted events are
  surfaced as `more_events=True` for a later bounded batch.
- Deadline failure is now evaluated only during boundary evaluation, never while
  processing an individual event. Focused qualification reproduced the prior
  failure: an unrelated event at the deadline failed the node before a later
  same-time success in the bounded backlog. The boundary-only rule fixes that
  ordering while retaining event-authored failure and in-time success precedence.
- `step_if_active` no longer requires an unrelated pending event before it may
  evaluate active quest boundary state. It remains capped to 1–16 batches and
  returns the final batch's `boundary_deferred` state.

## Exact result fields

`step_db` now always returns:

- `campaign_id`, `world_time`, `processed_events`, `last_event_id`;
- `transitions`, `receipts`;
- `more_events` — at least one due, unconsumed event remains after this step;
- `boundary_deferred` — this step intentionally skipped boundary evaluation to
  preserve due-event freshness;
- `bounded=True`.

`step_if_active` aggregates the same fields plus `batches`; its
`boundary_deferred` value is the final batch state. The no-active-quests result
also returns both booleans as false. Root's simulation owner may report these as
`quest_updates_pending` and `quest_boundaries_deferred`; Quest requires no further
shared-file wiring.

## Install seam

Both the new table and `idx_events_quest_due` are in `QUEST_SCHEMA`. They install
through the existing `WorldEngine` database initialization call that executes
`QUEST_SCHEMA`, and through `QuestRuntimeKernel.install_schema_db` for focused
installers. No registry, engine, or migration hook is required. The table is
additive; the existing cursor is authoritative for historical progress.

## Boundedness and remaining scaling risk

At most `MAX_EVENTS_PER_STEP` events are semantically processed per `step_db`
call, and `step_if_active` remains batch-capped. This is a processing bound, not
a claim that every SQLite plan has constant scan cost. The new due-time expression
index and sparse primary key support selection and range pruning, but query-plan
and large-ledger performance qualification is deferred. Active quest/node scans
also retain their existing limits and behavior; this unit does not add a new
subscription index or claim unlimited quest-count scaling.

## Exact limitations still remaining

- Public general-purpose quest authoring, negotiated objectives, arbitrary
  multi-approach resolution, abandonment/resumption UX, and complete evil-plan
  orchestration remain absent or unqualified.
- Root nodes with non-event activation, parallel-branch failure semantics, and
  every possible entity predicate combination are not newly claimed complete.
- Institution mission rewards are the one connected terminal settlement owner;
  generic quest rewards/consequences still require an explicit owner-backed
  callback rather than minting through a convenience reward API.
- This change does not alter daily quest scheduling. Root separately made quests
  created during a long advance eligible for subsequent canonical daily ticks.

## Qualification evidence

`tests/test_major_system_base_connections.py` proves that a future lower-ID event
does not hide a later due success, the sparse acknowledgement remains above the
blocked contiguous cursor, and a backlog larger than `MAX_EVENTS_PER_STEP`
returns `more_events=True` / `boundary_deferred=True` without allowing a deadline
to beat the later same-time success. The initially failing backlog regression was
rerun alone (`1 passed in 8.59s`), then the focused file passed
`7 passed in 12.96s`.

Existing quest lifecycle and bounded pressure coverage passed `14 passed in
28.49s` for `tests/test_v500_quests.py` plus the quest-cap test in
`tests/test_v500_stress_qualification.py`.

## Remaining regression cases

Still unqualified here: explicit old-save migration fixtures; transition events
emitted behind a future gap; sparse replay after the blocking future event
matures; marker pruning; terminal callback/reward exactly once across reopen;
failure rollback; multiple-campaign ID gaps; timezone-offset equivalence;
malformed timestamps failing closed; simulation batch-cap telemetry; reopen
persistence; and cross-campaign isolation.
