# Emergent-life next slice: employment, travel, and payment

**Status:** design contract only; no production behavior is introduced by this document.
This is a deliberately small adapter slice, not an organisation/civilisation migration.

## Source-of-truth seams (implemented now)

| Concern | Existing authority | Contract consequence |
| --- | --- | --- |
| Job and capacity | `npc_life.py:40-72`, `NpcLifeKernel.create_job/reserve_job/release_job` at `:208-253` | Keep `npc_jobs` and `npc_job_reservations`; do not add a second employment table. |
| Route graph | `WorldEngine._route_locations_db` `engine.py:1679`; links at `:1648` | One route lookup decides a commute. Do not maintain a parallel distance graph. |
| Actor location | public wrapper `move_actor` `engine.py:1763`; MOP `actor.move` `:3642-3663` | Movement is a durable actor-location change, not time advancement. |
| Time / boundary | `SimulationKernel.advance_db` `simulation.py:1716`; daily Agency boundary `:1810-1812` | The caller advances world time once. Per-NPC work never calls `advance_world`. |
| Money | `owner_balances` `world_systems.py:92-95`; atomic internal transfer `EconomyKernel._transfer_balance_db` `economy.py:550-571` | Payment transfers existing balances only; no shadow wallet. |
| Receipt / replay | `MechanismKernel.execute_operator_db` `mechanisms.py:1510-1658` | All work/payment mutations execute through MOP, one receipt per deterministic boundary. |
| Death | `_mark_npc_dead_db` `engine.py:1533-1542` | It currently marks life/death but does **not** release job reservations. Add that hook. |
| Save / privacy | slots are campaign-unique `save_slots.py:22-50`; Agency public projection `agency.py:2356` | Every new row/key is campaign-scoped; employer balances and private assignments stay out of public projection. |

`npc_jobs` is already the sole job authority. Its generic `metadata_json` must carry
the validated employment terms below; `settlement_labor` remains an aggregate labour
projection (`population.py:1946-1971`) and is not an individual-job ledger.

## Proposed, minimal adapter (not implemented)

### Validated job terms

Add `NpcLifeKernel.save_employment_terms(campaign_id, job_id, *, employer_kind,
employer_id, wage_amount, currency_key="gp", shift_minutes=480,
max_commute_hours=2.0, wage_mode) -> dict`; `wage_mode` is required:
`completed_shift` or `pro_rata`.

- Permit only existing economy owner kinds (`character`, `npc`, `faction`,
  `location`) and verify the employer with `EconomyKernel._validate_owner_db`.
- Persist one `metadata_json["employment_terms"]` object on the existing job.
  A job without it remains the legacy, unpaid reservation behavior.
- `wage_amount >= 0`, `0 < shift_minutes <= 720`, and commute is finite. The first
  acceptance fixture uses a funded **faction** employer and one NPC worker.
- `completed_shift` pays fixed `wage_amount` only after accumulated work reaches a
  full shift; partial work carries unpaid. `pro_rata` pays the exact earned fraction.
  Neither pays at reservation time or a full shift after ten elapsed minutes.
- No escrow table in this slice: a reservation is a capacity hold, not money held.
  Pay is due only for elapsed scheduled work under the selected wage mode. Validate
  funds against the current amount due, not an unconditional full wage. A blocked
  settlement produces no additional earned work, movement, or transfer. A future
  true escrow feature must be explicit rather than reusing a player's balance.

### One canonical daily operation

Add (proposed) `NpcLifeKernel.step_jobs_db(db, campaign_id, revision, when, emit)`
and schedule it once at the existing daily timeline, after population and before
Agency private-plan execution. It returns counters only. It must not open a nested
write transaction or call `advance_world`/`SimulationKernel.advance_db`.

For each active, unexpired reservation with an alive NPC, it invokes one persisted
system MOP operator, `employment.work.v1`, with `execution_scope="employment"` and
the deterministic identity `job:{job_id}:npc:{npc_id}:at:{ISO-boundary}`. Pass the
outer scheduler revision and `when`; therefore all domain effects share the one
world-advance revision. The MOP receipt is the replay authority, not a new work log.

Start earned time at `reserved_world_time`. At a boundary consume persisted commute
from elapsed time first, then cap work by both the remaining elapsed interval and
the remaining scheduled work allowance. Do not cap the entire commute-plus-work
interval to `shift_minutes`, which would incorrectly shorten a reachable full shift.
Do not move an NPC until elapsed time covers the commute. `completed_shift` pays only
whole accumulated shifts; `pro_rata` pays deterministic rounded proportional wages.
Persist settlement even if no work was possible: there is no retroactive pay.

Add a narrow `employment.work` branch to `WorldEngine._mechanism_apply_effect_db`
(`engine.py:3417`). Preflight validates structural authorization, actor/job identity,
terms, and binding types. Eligibility and resource outcomes are evaluated inside
the authorized settlement: job/reservation active, NPC alive, reachable route within
max commute, and balance sufficient for the amount currently due (zero for an
incomplete fixed shift, full wage at completion, or the earned pro-rata fraction).

An authorized but unfunded/unreachable interval returns a successful no-op settlement
with a private `blocked_code`, an MOP receipt, and an advanced checked-through cursor;
it changes no location, balance, or earned-work amount. This is not a bypass of a
failed authorization preflight. Bad identities/authority still fail without effects.
Previously earned partial work is preserved; intervals that were blocked earn none.
For an eligible interval, atomically:

1. Refactor the shared body of `move_actor`/`actor.move` into proposed internal
   `_move_actor_db(db, campaign_id, kind, actor_id, location_id, *, reason,
   revision, world_time)`. Use it only after the route check; it emits the normal
   movement event and does not advance campaign time.
2. Call existing `EconomyKernel._transfer_balance_db` for employer -> NPC. Do not
   write `owner_balances` directly. Emit one employment-payment event through the
   MOP callback with the execution ID.
3. Store the settlement marker on the reservation (proposed additive columns
   `last_settled_world_time`, `last_work_minutes`, `remaining_commute_minutes`,
   `unpaid_work_minutes`, `occupied_through_world_time`,
   `last_payment_execution_id`). Commute consumes the interval. The first bounded
   adapter conservatively defers a time-bearing Agency step when
   `occupied_through_world_time >= boundary`; release/advance the marker
   deterministically. It does not pretend to allocate the rest of a worker's day.
   Finer-grained reuse of free time needs the shared activity interval ledger.
   Neither accounting path advances world time per NPC.

The operation is all-or-nothing. A repeated boundary/key is an MOP replay and cannot
pay twice. A different request with the same key is rejected by existing request-
digest validation. Unreachable work or insufficient funds leaves actor location and
balances unchanged; the active reservation awaits its explicit expiry/release policy.

### Lifecycle, integration, and exclusions

- Add proposed `_release_active_jobs_for_npc_db(db, campaign_id, npc_id, *, reason,
  world_time)` to `NpcLifeKernel`; call it inside `_mark_npc_dead_db` before the
  death event returns. It marks reservations `released` and reopens noncompleted
  jobs using the same active-count rule as `release_job`. A daily defensive sweep
  handles old data whose NPC is no longer alive.
- Do not synthesize Agency goals from jobs within this adapter-only sub-slice.
  Baseline 5.5.2 executes existing plans; the current activation patch connects
  existing goals to initial planning. Goal synthesis is separately gated. Defer rather than fail/replan a
  time-bearing Agency step that overlaps an employed NPC's occupied boundary.
- Do not expose `employment.work`, raw reservations, balances, or MOP receipts in
  public packets. Any future UI exposes a redacted public job availability summary
  only. Save/fork behavior is inherited through campaign-scoped rows and save slots.

## Acceptance fixtures / invariants

1. **Funded employer:** faction `guild` has 10 gp; one co-located NPC reserved for
   a 1 gp, 480-minute job with `wage_mode="completed_shift"`. A 1440-minute advance
   from the start of its scheduled workday yields exactly one receipt, guild
   9 gp, NPC 1 gp, one payment event, and one campaign time advance.
2. **Replay:** execute the same scheduled boundary twice with the exact same key:
   same execution ID/receipt, no second movement/event/transfer. A changed binding
   with that key fails before mutation.
3. **Failure atomicity:** unfunded employer and unreachable route each leave balances,
   NPC location, earned work, and payment count unchanged. Persist the checked-through
   time and a blocked diagnostic separately from earned work so later funding cannot
   retroactively pay for an interval that was never worked. Replay uses the same
   boundary settlement identity, including blocked outcomes; no metadata-only bypass.
4. **Death:** kill a reserved NPC in the death transaction; reservation is released,
   job capacity reopens, and subsequent boundaries cannot pay the dead worker.
5. **Isolation:** identical IDs in two save-slot campaigns cannot read or mutate one
   another. Public Agency/context projections omit employer balance, private job
   reservation, busy interval, and receipt data.
6. **No retroactive wage:** reserve ten minutes before a boundary: completed-shift
   mode pays zero and pro-rata no more than `10/480` of a 480-minute wage. A partial
   commute cannot move or pay the worker; the next boundary settles only elapsed time.
7. **No double occupation:** an active job defers a same-boundary time-bearing Agency
   step, so the NPC cannot receive scheduled work and a plan action in one interval.

## Related open gap: interrupted player time / observed events

**Source finding, not implemented:** the router executes an action then calls one
full `advance_world(planned_minutes)` (`turn_router.py:3036-3079`). Pending-turn
tests cover process recovery, not in-world interruption. Agency perception
(`agency.py:1705-1738`) creates private appraisal/memory, not player WETP beliefs;
`transfer_information` (`turn_router.py:1524-1620`) is explicit and public turns
reject `knowledge.transfer` (`tests/test_api.py:126-144`).

Future acceptance: a deterministic local/public event before a long action ends
stops exactly at its timestamp, persists residual time, and appears in believer-scoped
context through observed-event provenance. Private/irrelevant events do neither;
resume/replay settles residual time once and duplicates no event, belief, transfer, or pay.

## Ownership / implementation order

1. **Engine/MOP owner:** shared `_move_actor_db` and `employment.work` preflight/
   apply provider; use only existing route and economy primitives.
2. **NPC-life owner:** terms validator, scheduler operation bootstrap, settlement
   fields, expiry/death release helper.
3. **Simulation owner:** one daily `step_jobs_db` call and counters; no per-NPC clock.
4. **QA owner:** the seven fixtures above, including explicit idempotency key and
   a same-campaign revision assertion. Defer organisations, hiring markets, wage
   formation, construction, and individual multi-day travel until this adapter passes.
