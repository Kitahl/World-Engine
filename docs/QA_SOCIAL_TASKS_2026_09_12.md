# Social, economy and work browser QA tasks

Status: planning only.  These are fifteen bounded browser tasks for the isolated
Codex QA campaign after its active-save/character binding has been independently
confirmed.  Every task is **UNTESTED**.  Historical browser observations and
focused test results in `LIVE_QA_REPAIR_LOOP_2026_09_12.md` are context, not
completion evidence for any row below.

## Preconditions and evidence protocol

- Parent assigns the browser session and confirms the intended existing QA
  campaign, selected save slot, active character, current revision/world time,
  and a before-state capture.  Do not create, reset, clone, or repair a save.
- Use only IDs, quantities, prices, terms, job IDs and service IDs returned by
  current public discovery/read calls.  Do not guess IDs, DCs, outcomes, prices,
  time, stock, balances, or job terms.
- For a mutating task, capture the browser request/response and before/after
  revision, world time, controlled-character inventory and balance.  Where
  permitted, the authoritative corroboration is a read-only inspection of the
  corresponding persisted receipt/event/row; it is never a source-test result.
- Stop at the first failed integration.  Record the response and state delta,
  then return it for repair/retry; do not substitute a different target or
  operation to obtain a pass.  A legitimate refusal, no stock, no capacity,
  unaffordability, failed check, or absent offer is an observed outcome, not
  automatically a defect.
- Tasks that need a suitable discovered target are conditional.  If discovery
  provides none, record `NOT-APPLICABLE: no current public target` with the
  read-only response and unchanged-state proof; do not manufacture one.

## Task list

| # | Bounded browser task | Expected authoritative evidence | Status |
| --- | --- | --- | --- |
| 1 | Use current local discovery/options and identify one living, local named NPC. Submit one canonical `npc.dialogue.context` request using its returned `npc_id`; ask a neutral factual question only. | Browser request/response names the same returned NPC; world time/revision delta follows server result; read-only dialogue/event record if available. | **UNTESTED** |
| 2 | Negative dialogue control: submit one dialogue request for a non-current/invalidated returned target only when a safely unavailable reference is already exposed by the UI. | Safe availability/error envelope; before/after revision, time, balance and inventory unchanged. No existence inference beyond the public error. | **UNTESTED** |
| 3 | Gift exactly one available player-owned unit to one currently local living NPC, with both `npc_id` and `item_id` from discovery/inventory. | Browser success/result; item decreases once for player and increases once for recipient in read-only inventory evidence; exact server time/revision/event. | **UNTESTED** |
| 4 | Gift feasibility control: attempt a clearly unavailable quantity/item only if the UI can form the request without guessing identifiers. | Refusal/error and unchanged inventory, balance, time and revision; no partial transfer/event. | **UNTESTED** |
| 5 | Submit one `sneak` attempt against a returned local living NPC. Accept either detected or successful result without retrying. | Browser result with server-owned outcome/duration; single action event and time/revision delta; no claim of universal invisibility. | **UNTESTED** |
| 6 | Submit exactly one `pickpocket` attempt against a returned local living NPC after task 5 is resolved. Do not repeat for a favorable roll. | Browser outcome and one theft/interaction record; before/after inventories prove either no transfer on failure or one identified transferred asset after success; time/revision. | **UNTESTED** |
| 7 | Browse one current local market without buying; request an item-specific `economy.quote` using a returned in-stock item. | Browser catalog/quote shows item identity, quote and public market stock; read-only query leaves time, revision, inventory and balance unchanged. | **UNTESTED** |
| 8 | Purchase one quoted whole-unit quantity of that same item, only if affordability and stock are currently reported. | Quote-to-buy item/price consistency; browser receipt; one transactional stock decrement, player inventory increment and balance debit; server-authored time/revision. | **UNTESTED** |
| 9 | Fractional-quantity boundary: for an item whose current public definition/quote supports a positive fractional increment, buy one on-step fractional quantity once. | Browser receipt and inventory quantity normalized to the authored increment; exact money/stock deltas; no inferred global fractional policy. | **UNTESTED** |
| 10 | Off-step quantity control: for the same item, attempt one positive quantity that violates its returned/authored increment, only if the increment is publicly knowable. | Validation/feasibility refusal before commit; unchanged balance, stock, inventory, time and revision. | **UNTESTED** |
| 11 | Funds/stock control: attempt to buy a currently quoted item at a quantity that exceeds current public stock or player funds, choosing one deterministically from displayed values. | Refusal preserves all balances, stock and inventory; no partial fill, fabricated smaller order, time advance or revision. | **UNTESTED** |
| 12 | Discover a current local lodging service via `player.interact` `options`, then rent it once using the exact returned `service_id` only when capacity and funds are offered. | Browser rental result matches advertised price/currency/duration; balance debit credits authorized provider; reservation/check-in and time/revision are corroborated read-only. | **UNTESTED** |
| 13 | Lodging lifecycle check: inspect the same service while the reservation is active, then inspect after its server-authored checkout boundary without creating another reservation. | Public available-capacity changes while active and restores after expiry; one rental/payment only; browser plus read-only reservation/service state. | **UNTESTED** |
| 14 | Work offer and start: call `institutions.interact` `work_offers`, choose one returned funded local offer, and start exactly one `work_shift` using its exact `job_id`. | Browser offer terms then start result; active shift receipt ties current active save character to job; server-owned applied minutes/time/revision and no NPC-identity substitute. | **UNTESTED** |
| 15 | Work lifecycle: for the shift from task 14, use the returned `shift_id` to inspect, then resume only if residual work remains; otherwise inspect final state. Verify completion/payment exactly once; separately cancel only if an active, cancellable shift still exists. | Browser responses plus read-only `player_job_shifts`/command receipt show owned shift state, exact residual duration, one completion and one payment at most; before/after balance/time/revision. Cancellation, if applicable, has zero invented pay and releases the active state. | **UNTESTED** |

## Contract anchors

The browser should follow the executable public shapes in
`world_engine/action_contracts.py`: dialogue uses canonical `npc_id`;
`player.interact` accepts `options`, `gift` (`npc_id`, `item_id`, positive
`qty`), `sneak`/`pickpocket` (`npc_id`), and `rent_lodging` (`service_id`).
`turn_router.py` explicitly describes `options` as the read-only source of
current local people and lodging terms.  Economy quantities remain item-specific:
an authored `unit_increment` controls valid stepping, rather than a universal
integer or fractional rule.  Work uses `institutions.interact` actions
`work_offers`, `work_shift`, `get_work_shift`, `resume_work_shift`, and
`cancel_work_shift`, with server execution/idempotency and active-save binding.

## Source-only expectations for the assigned generated-world probe

This section is a source reading, added while browser execution was unavailable
to this QA worker.  It is not live evidence and does not change any task status.

- A visible player-work offer is narrower than an `npc_jobs` row.  At the
  actor's current location it must be `open`/`active`, explicitly advertised
  public, have `completed_shift` employment terms, empty legacy
  requirements/effects, a valid economy owner, a free slot after both NPC and
  player reservations, and employer funds at least equal to the wage.  A
  capable living actor, no active combat, and no active/interrupted player shift
  are also required before offers are returned or a shift starts.
- The public work-offer projection is exactly a local `job_id`, title, kind,
  location, `shift_minutes`, payment currency/amount, and available slots.  Do
  not infer that a generated provider, dialogue mention, or training provider
  necessarily supplies a player work offer.
- A generated employment profile may author public postings with location-owner
  terms; its configured `shift_minutes` is 1–720 (default 480) and its wage is
  profile-defined.  The forthcoming browser assertion must use the displayed
  offer's actual minutes, currency and amount rather than assuming 480 minutes
  or 1 gp.
- `work_shift` creates an actor-owned shift/receipt and advances the full
  server-owned shift duration.  Completion pays the recorded wage once; an
  underfunded employer yields `payment_due` rather than invented payment.
  `resume_work_shift` advances only a genuinely interrupted activity's
  remaining minutes, or retries a `payment_due` settlement with zero work
  minutes.  A completed shift is not resumable.  Cancellation is permitted only
  while active/interrupted and must not be treated as paid completion.
- `training_offerings` is a separate, read-only discovery action.  The public
  code requires a current authorized/available offering and educator; starting
  teaching uses an offering ID returned by discovery and either `paid` or
  `waived` mode.  Provider or generation presence alone is not proof an
  offering exists, so an empty training list is an observed absence, not a
  browser failure.

Source anchors: `world_engine/player_jobs.py` (`_offer_db`,
`quote_offers_db`, `quote_duration`, `execute_shift_db`, `resume_shift_db`,
`cancel_shift_db`); `world_engine/procedural.py`
(`normalize_employment_profile` and generated public advertisement/terms);
`world_engine/public_institutions.py`; and `world_engine/training.py`.

## Parent-observed browser evidence (handoff; not direct execution by this worker)

These are incoming intermediate observations from the parent operating the
assigned tab.  They are intentionally numbered by the parent batch (`S1`–`S5`),
not remapped silently to the planned task IDs above.  `S5` remains pending.

| Parent case | Reported browser observation | Assessment |
| --- | --- | --- |
| S1 | Baseline: revision 1, 1492-01-01 08:00Z, Mara Venn HP 12/12, 75 gp, three provisions. | **PASS** as the supplied before-state capture; no independent recheck by this worker. |
| S2 | Local dialogue with Hesta Everly completed; five minutes, revision 1 → 3. Her lodging terms were 1.07 gp for 480 minutes with six beds. | **PASS** for the dialogue/lodging discovery observation, subject to final receipt capture. |
| S3 | Gift of one provision: actor 3 → 2; Hesta 1 → 2; one minute, revision 3 → 5. A separate verification dialogue then consumed five minutes, revision 5 → 7. | **PASS** for the gift transfer. The later dialogue is **not** a pure post-read verification: it legitimately advanced time and revision, so it must not be used as unchanged-state evidence. |
| S4 | Market browse/item quote: grain 1.498063 gp, stock 16.56; reported read-only at revision 7/time 08:11/money 75. | **PASS** for quote/browse read-only behavior, subject to final receipt capture. |
| S5 | Bought one grain for 1.498063 gp: money 75 → 73.501937, grain 0 → 1, market stock 16.56 → 15.56, time 08:11 → 08:21, revision 7 → 9. | **PASS**: parent reports matching transactional item, money, stock, time and revision deltas. |

Parent reports S1–S5 as five positive passes and zero failures in this batch.
The next parent cases S6–S10 (fractional grain sale, excess-stock negative,
sneak, pickpocket and lodging) are pending.  Current public discovery reportedly
includes a World-QA work offer but no training or mission offers; that is a
discovery observation, not a claim that training/missions are broken or that the
work lifecycle has passed.

| Parent case | Reported browser observation | Assessment |
| --- | --- | --- |
| S6 | Sold 0.5 grain at quoted 0.900453 gp/unit: grain 1 → 0.5, market stock 15.56 → 16.06, money 73.501937 → 73.9521635, time 08:21 → 08:31, revision 9 → 11. The receipt displayed amount 0.450226 and balance 73.952163. | **PASS** for an on-step fractional sale. The receipt/display truncation differs from the canonical supplied balance (73.9521635); record it as a presentation-precision mismatch, **not** a conservation failure. |
| S7 | Attempted buy quantity 17.06 with displayed stock 16.06; `ACTION_REJECTED` at feasibility. | **PASS** negative control: parent reports funds, grain, stock, time and revision 11/08:31 unchanged. |
| S8 | Sneak: d20 4 + 1 = 5 versus 10; failed/detected true; one minute, revision 11 → 13. | **PASS**: one server-owned failed stealth result, no retry reported. |
| S9 | Pickpocket: d20 5 + 1 = 6 versus 10; failed/detected false; no transfer or crime field; funds unchanged; one minute, revision 13 → 15. | **PASS** for the reported no-transfer failed attempt. `detected: false` should remain distinguished from the overall failed result; absence of a crime field here is an observation, not a claim about all theft consequences. |
| S10 | Lodging at 1.07 gp for 480 minutes: money 73.9521635 → 72.8821635, time 08:33 → 16:33, revision 15 → 17; rental ended and availability was 6/6. | **PASS** for one priced, time-bounded rental and restored availability. The supplied 08:33 pre-time is preserved as observed; no interpolation is made from adjacent cases. |

Parent reports S6–S10 all behaved as expected.  S11–S15 (new discovery,
available equipment, perception check, route, and an actual image) remain
pending; they are parent browser work and not direct execution by this worker.
