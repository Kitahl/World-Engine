# Emergent institution adapter contracts — original design audit

Historical design record: the missing APIs described below were assessed before implementation. They are now substantially implemented in working source; this document preserves the original requirements, not current completion status. Consult `EMERGENT_LIFE_IMPLEMENTATION_STATUS.md` for connected modules, qualification and remaining gaps. No second wallet, quest runtime or progression system was introduced.

## Outcome

The current engine has enough *owned primitives* to support both requested
outcomes, but not enough connected authority to truthfully say either is live:

1. A funded condition-generated mission can use a public `QuestRuntimeKernel`
   quest, an existing Politics currency commitment, and an existing Economy
   balance transfer.  It needs a narrow terminal-settlement bridge and a
   durable proposal/attempt record.
2. A paid or explicitly waived teaching action can reuse rule objects and
   Economy/Politics funds, but it needs a durable elapsed-session ledger and
   transaction-aware Rules grant primitive.  `RulesKernel.grant_object()` is
   currently a standalone write transaction, not an outer-transaction helper.

Neither outcome should use `WorldSystems.grant_reward()`: it mints balances
directly rather than paying from a funded owner
([world_systems.py](../world_engine/world_systems.py:351)).  Neither requires a
new wallet or a second quest/progression system.

## Verified owner map

| Need | Existing authority | Verified seam | Consequence |
| --- | --- | --- | --- |
| Quest graph, conditions, transition receipts | `QuestRuntimeKernel` | `evaluate_condition_db` ([quests.py](../world_engine/quests.py:448)), `_transition_db`, `step_db` ([quests.py](../world_engine/quests.py:1135)), `bind_template` ([quests.py](../world_engine/quests.py:1465)) | Reuse the graph and its idempotent transition receipts.  There is no terminal effect/settlement callback. |
| Actual NPC eligibility and choice | `AgencyKernel` | `_evaluate_candidate_db` ([agency.py](../world_engine/agency.py:1115)), `_discover_affordances_db` ([agency.py](../world_engine/agency.py:1336)), `_execute_next_step_db` ([agency.py](../world_engine/agency.py:2052)), `step_db` ([agency.py](../world_engine/agency.py:3025)) | An institution NPC can decide only through Agency's existing candidate/provider, belief, travel, permission, and MOP checks.  Do not auto-decide for a character. |
| Belief and information transfer | `TurnRouter` | `transfer_information` ([turn_router.py](../world_engine/turn_router.py:1524)) | It records a transfer and recipient belief, but falls back to the canonical fact when sender has no belief.  An adapter must not label that fallback legitimate. |
| Funding reservation | `PoliticsKernel` | `reserve_db` ([politics.py](../world_engine/politics.py:897)) | Currency escrow physically removes the payer balance and records a commitment with purpose and revision. |
| Physical payment | `EconomyKernel` | `_transfer_balance_db` ([economy.py](../world_engine/economy.py:550)) | This is the existing same-campaign balance transfer; it must run after releasing escrow, in the same outer transaction. |
| Escrow resolution | `PoliticsKernel` | `consume_commitment_db` / `release_commitment_db` ([politics.py](../world_engine/politics.py:1499)) | Consume discards escrowed funds; release returns them to the original owner.  Neither pays a third party. |
| Rule object outcome | `RulesKernel` | starter training object data ([rules.py](../world_engine/rules.py:233)); `grant_object` ([rules.py](../world_engine/rules.py:515)) | Reuse an authored rule object only.  There is no course/session/proficiency progression surface and no `_db` grant helper. |
| XP/reward convenience API | `WorldSystems` | `award_xp` ([world_systems.py](../world_engine/world_systems.py:330)); `grant_reward` ([world_systems.py](../world_engine/world_systems.py:351)) | Both allocate their own transaction/revision.  They are not atomic settlement hooks, and `grant_reward` is a minting API. |

## Contract A: one genuinely condition-generated, funded public mission

### Generation and actor decision

An institution scheduler proposes a mission only after a *current, authoritative
condition* is present, for example a persisted service shortage or incident.  A
proposal identity must be deterministic from:

`campaign_id, institution/faction id, condition source kind/id, condition version or source-event id, mission template id`.

The proposal record stores the source identity/digest, patron owner, currency,
amount, commitment id, public quest id, status, attempt count, maximum attempts,
next retry world time, and terminal settlement receipt id.  It is the missing
place to prove that a periodic scheduler did not manufacture repeated missions
from the same condition.

The proposing NPC is not selected by a shortcut.  Its public mission affordance
must go through `AgencyKernel._discover_affordances_db()` and
`_evaluate_candidate_db()`; the Agency scheduler may then choose and execute it
through its normal bounded plan path.  Required beliefs remain Agency belief
requirements.  A character is never auto-selected by Agency: the character sees
the public mission and accepts/acts via an explicit public player action.

`QuestRuntimeKernel.bind_template()` may create the public graph, but it opens
its own write transaction today.  The future adapter needs an outer-transaction
binding primitive (or a deliberately bounded orchestration transaction) before
funding and publication can be atomic.

### Information provenance

Mission knowledge can arise only from one of these sources:

1. a public observation event, constrained in the quest condition to the exact
   public event type, `PUBLIC` sensitivity, `WORLD` scope, authoritative source
   entity, and source-event id; or
2. a sender who has an active `we4_beliefs` row for the exact fact, status
   `believes`, a stated minimum confidence, and provenance acceptable to the
   institution policy.

This restriction is necessary.  `QuestRuntimeKernel.step_db()` scans campaign
events before processing active quests ([quests.py](../world_engine/quests.py:1135));
a public quest must not use an unconstrained event predicate as a disclosure
mechanism.  `TurnRouter.transfer_information()` also transfers the canonical
fact if the sender has no belief ([turn_router.py](../world_engine/turn_router.py:1524)).
Therefore a generic transfer call alone is insufficient proof of legitimate
knowledge.

Required missing lower-level API:

```text
TurnRouter.transfer_information_db(
    db, campaign_id, fact_id, receiver, *, sender, transfer_id,
    channel, credibility, distortion, parent_transfer_id, payload,
    require_sender_belief=True, minimum_sender_confidence, revision, world_time
) -> transfer
```

It must reject absent/stale/non-believing senders when `require_sender_belief` is
true, write the transfer/belief/event within the caller transaction, and retain
the existing idempotency identity.  A separate public-observation path must
verify the event row rather than asserting a fact from raw hidden world state.

### Funding, completion, and retry protocol

At proposal publication, reserve the patron's existing balance with
`PoliticsKernel.reserve_db(... resource_kind="currency", purpose_kind=
"institution_mission", purpose_id=proposal_id, revision, when)`.  This is not
a new wallet: Politics owns the reservation and `owner_balances` remains the
balance authority.

At a newly-created `quest_completed` transition, in the **same outer database
transaction**:

1. reload the proposal and active public quest; verify exact campaign, source
   condition, participant/recipient, currency, amount, and reserved commitment;
2. insert a unique adapter settlement receipt keyed by
   `(campaign_id, proposal_id, quest_terminal_transition_receipt_id)`;
3. release the escrowed commitment back to its original patron;
4. immediately call `EconomyKernel._transfer_balance_db()` from that patron to
   the explicit recipient; and
5. mark proposal paid and emit the public payment event/receipt.

All steps roll back together.  A replay sees the settlement receipt and changes
nothing.  Failed/cancelled/expired missions release escrow to the patron,
without a recipient transfer.  Do **not** consume an escrowed currency
commitment for a reward: Politics consumption removes the commitment without
crediting a payee ([politics.py](../world_engine/politics.py:1400)).

Retries are bounded by persisted `attempt_count < max_attempts` and
`next_retry_world_time`; each retry is keyed to the same condition identity and
must re-evaluate source condition, patron solvency, and eligible provider.  No
unbounded scheduler retry or duplicate quest issuance is acceptable.

### Required hook

Quest transitions are receipt-backed, but `_process_node_db()` only changes node
and quest state ([quests.py](../world_engine/quests.py:973)); it exposes no
post-terminal domain hook.  The correct integration point is a root-owned
engine callback invoked only after `_transition_db(... transition_kind=
"quest_completed")` reports `created=True`, and before its outer transaction
commits:

```text
WorldEngine._apply_quest_terminal_obligations_db(
    db, campaign_id, quest_transition_receipt, revision, when, emit
) -> list[receipt]
```

It must dispatch only registered, narrowly identified institution proposals;
it must not be a generic quest effect interpreter.  No current method provides
this callback, so mission payment is not implementation-ready without root
ownership of this hook and a schema allocation for proposal/settlement state.

## Contract B: one paid or explicitly waived teaching action with elapsed progress

### Public action and enrollment

The character initiates a public `start_teaching` action.  It validates:

- character student is alive, present, and explicitly controls the action;
- educator is an alive, available NPC/faction-backed provider at the same
  authorized location and has an existing authored teaching offering;
- offering points only to an existing rule object/activity, never a new skill
  tree or invented proficiency;
- the required knowledge was obtained through Contract A's guarded transfer or
  public observation path;
- price is funded, or waiver is an explicit policy decision with a reason and
  authorization source id.

`0` price alone is not a waiver.  `waived=True` must store the waiver policy,
authorizer/source id, and no commitment id.  A paid enrollment reserves the
student's actual currency balance via `PoliticsKernel.reserve_db` with
`purpose_kind="institution_teaching"`.

There is no existing durable owner for course time.  A narrow enrollment table
is justified, not as a new character ledger but as a receipt-bearing schedule:

```text
institution_teaching_enrollments(
  campaign_id, id, student_kind/id, educator_kind/id, provider_faction_id,
  location_id, offering_rule_object_id, status,
  required_hours, completed_hours, next_due_world_time,
  payment_mode paid|waived, commitment_id nullable, currency_key, amount,
  waiver_policy_id nullable, waiver_source_id nullable,
  attempt_count, max_attempts, terminal_receipt_id nullable,
  created_world_time, updated_world_time, revision, metadata_json
)
```

The associated per-session receipt is unique on `(campaign_id, enrollment_id,
scheduled_world_time)`.  It is necessary to make an elapsed scheduler replay
safe; it does not duplicate `character_progression` or Rules ownership.

### Elapsed progress and settlement

At each due boundary, process at most a fixed bounded number of sessions.  For
each session, revalidate both participants, location, authorized offering, and
funding/waiver state; write one session receipt; then add a capped duration to
`completed_hours`.  NPC educator availability may use Agency's existing busy
and MOP checks, but Agency must not choose a character's participation.  A
character's explicit action authorizes only the enrollment; the elapsed scheduler
must stop/block when participant prerequisites fail.

On exactly reaching required hours, in one transaction and behind a unique
terminal receipt:

- paid: release the student escrow and transfer the same amount from student to
  educator using `_transfer_balance_db`;
- waived: no funds move and no synthetic payment is recorded; and
- grant only the pre-authored rule object/outcome.

Current `RulesKernel.grant_object()` opens `_write_db()` itself
([rules.py](../world_engine/rules.py:515)), so completion cannot be atomic until
Rules provides:

```text
RulesKernel.grant_object_db(
    db, campaign_id, actor_kind, actor_id, object_id, *, source,
    metadata, revision, when
) -> grant_receipt
```

Its receipt must make repeat completion a no-op.  Do not substitute
`WorldSystems.award_xp()` or `grant_reward()`; both are independent convenience
writes, and the latter mints currency.

The same persisted `attempt_count`, `max_attempts`, and `next_retry_world_time`
bound unavailable educator/student, failed preconditions, and settlement
retries.  After the cap, status becomes `blocked` or `cancelled`; paid funds are
released back to the student once through its terminal receipt.

## Smallest safe implementation slice (proposal only)

Do not implement an institution kernel before root assigns schema and the two
cross-owner hooks.  The smallest coherent future module is an internal
`InstitutionSettlementKernel`, not a public wallet or quest replacement:

```text
install_schema_db(db)
propose_mission_db(db, campaign_id, *, condition_ref, patron, quest_template,
                   recipient_policy, currency_key, amount, revision, when, emit)
settle_mission_terminal_db(db, campaign_id, *, proposal_id,
                           terminal_transition_receipt, revision, when, emit)
start_teaching_db(db, campaign_id, *, student, educator, offering_id,
                  payment, waiver, revision, when, emit)
advance_teaching_db(db, campaign_id, *, revision, when, emit,
                    limit) -> report
```

The module must call, rather than reproduce, Quest, Agency, TurnRouter,
Politics, Economy, and Rules validation.  It is **not** independently ready:
the schema, outer-transaction quest binding, guarded transfer lower-level API,
terminal callback, and `grant_object_db` must be allocated/coordinated first.

## Acceptance checks before any implementation claim

1. Same condition cannot create two funded public missions across scheduler
   replays or retry boundaries.
2. A private/secret event or an uninformed sender cannot disclose mission fact
   to a player.
3. An ineligible NPC cannot become patron/provider; an NPC decision is visible
   in Agency receipts; a character is never auto-enrolled or auto-accepted.
4. Completion transfers funded currency once, preserves total balances, and
   rolls back both quest/enrollment terminal state and money if a later step
   fails.
5. Failure/cancellation releases escrow once; no payout after expiry.
6. Waiver has an explicit policy source and makes no money movement.
7. Session progress advances only on elapsed due boundaries, is bounded per
   tick, cannot exceed required hours, and survives restart/replay without a
   second rule-object grant.
