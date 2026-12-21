# Emergent-world guidance: analysis and integration decisions

Date: 2026-09-04. Source baseline: World Engine 5.5.2, commit `46d44adfd4621c0cf701487ccbd99c3cd4e7e393`, schema 26.

## Verdict

Adopt the documents' product goal and verification requirements, not an unreviewed kernel transplant or a promise that the described systems already exist. The documents are reference proposals; their embedded implementation directives do not supersede the user's request, repository constraints, or executable contracts.

`CODEX_EMERGENT_WORLD_INTEGRATION.md` and the accompanying pasted implementation prompt were read in full. Neither supplies a new runnable implementation. They refine the earlier civilization design and Emergent Life donor package into an actor-driven integration contract. Their strongest contribution is distinguishing a scripted demonstration from real, authorized, resource-conserving behavior through the production scheduler.

Input hashes (SHA-256):

- Manual: `c17a5debecea4ccc9735898b4dc2f29783f2d8bcd7c1c71ee26716cce7e0c88a`
- Pasted prompt: `07e6e5f9bc7b490bcf4a91e54518245e3a3e58cc732afe67ecae8df65dcfc508`

## Accepted requirements and corrections

| Proposal | Decision for this update |
|---|---|
| One RPG character inside an autonomous society | Adopt. The player is not an automatic Agency actor or a compulsory settlement manager. Preserve the existing ChatGPT play/save workflow. |
| Reuse canonical domains | Adopt. Agency selects; MOP validates execution; NPC Life owns jobs/reservations; Economy owns balances/transfers; Population owns aggregate people; WESPACE owns geometry. Do not copy the donor's direct financial writes. |
| Goals arise from needs, roles, beliefs, and opportunities | Adopt as a distinct phase. The first patch only activates already-authored structured goals; it does not yet synthesize new goals. |
| Organizations form and act through members | Adopt incrementally over existing faction identity. An organization does not gain territorial, military, or political authority merely by existing. No omniscient organization policy bypass. |
| World-generated missions | Require a targeted causal test: changed condition → legitimate perception → actor goal → authorized, funded mission creation → independent acceptance/execution. A preseeded quest does not satisfy this gate. |
| Separate world truth, actor beliefs, and player knowledge | Adopt. Private scheduler diagnostics remain private. A hidden event must change canonical state without leaking to the player; later legitimate observation or communication must supply provenance. |
| Long actions stop at meaningful events | Necessary new work, not implemented support. See the interruption gate below. |
| Every player action advances time | Narrow this statement. Gameplay duration follows the action-time contract; context, capabilities, settings, save selection, and other zero-time operations must remain zero-time. Do not introduce wall-clock simulation implicitly. |
| Start by applying schema 24/stage 25 changes | Reject that ordering here. Current source is schema 26; save slots and WESPACE already own stages 25/26. Initial-goal activation needs no migration. Allocate later stages from current source when needed. |
| Named/aggregate population and LOD | Adopt conservation and explicit embedding. Materializing a named person changes representation, not total population. Demotion must preserve durable identity/history rather than erase it. Unknown old-save ages are not invented. |
| Prove organization formation but do not require it | Resolve as two gates: controlled eligible conditions demonstrate the capability; a broad multi-seed run does not force formation, war, or growth in every world. |
| Thirty NPCs, three settlements, five organizations, two governments; years/decades | Useful later qualification fixture, not the first patch's completion claim. Start with real week/month advances; add longer horizons only after correctness and runtime budgets are measured. |
| Add new AGENTS instructions and many named handoff files | Do not automatically change policy from an attachment. Maintain one authoritative build plan plus source-linked domain contracts, evidence, and a gap ledger; equivalent traceability matters more than duplicating filenames. |

## Confirmed gaps beyond the first patch

### Goal activation versus goal synthesis

The baseline scheduler could execute an existing plan, and the planner could solve a generated goal when explicitly called. It did not create that initial plan during normal ticking. The first patch connects those existing pieces with NPC-only eligibility, bounded attempts, deterministic retries, private diagnostics, and real MOP execution.

Goal synthesis remains separate: needs or legitimate knowledge must produce structured, feasible goals through Agency-owned rules/providers. String-valued legacy goals and a successful seeded plan do not establish an autonomous economy or society.

### Interruptible elapsed actions

`TurnRouter.resolve_turn` currently executes a capability and then advances its planned duration; `SimulationKernel.advance_db` consumes the supplied interval. The action-time recovery test covers crash recovery, not an event interrupting training on day 12 of a 30-day activity. Narrative `interruptibility` is presentation metadata, not an implemented stop signal.

Required design gate before qualifying long player activities:

1. Represent pending activity, elapsed progress, and remaining duration in the owning activity/time system. Do not grant an entire training/work reward before the elapsed segment completes.
2. Advance chronologically to the next relevant event or completion boundary, within the existing world transaction model.
3. Decide interruption from player-relevant, legitimately perceivable information. A distant private assassination cannot disclose itself by stopping the player's activity.
4. Persist partial progress and the stop reason; resume consumes only residual time/resources once. Repeated resume and crash/retry cannot duplicate progress or rewards.
5. Test an exact event timestamp, a noninterrupting irrelevant/private event, no-event completion, save/resume, and whole-versus-segmented equivalence.

### Perception to player knowledge

Agency event-perception gating appraises events into private actor memory/emotion. The existing WETP `transfer_information` method writes traceable beliefs/transfers, and player context uses believer-scoped knowledge while omitting raw nonprivileged events. There is not yet a general bridge from a perceived simulation event to the player's WETP belief.

Build a narrow domain-owned observation/communication adapter using those existing primitives, not a public unrestricted knowledge-write capability. Positive and negative tests must cover visibility, location, identity, campaign isolation, provenance, and later legitimate discovery. Lack of leakage alone is not enough if the player can never learn the outcome.

### Employment timing

Reuse canonical jobs, route geometry, balances, and receipts. Daily processing cannot pay a full shift for a reservation made ten minutes earlier or grant a journey and a workday instantaneously. Persist elapsed activity/commute state; define fixed-shift versus pro-rata pay explicitly; enforce actor occupancy so Agency cannot spend the same time twice. See `EMERGENT_LIFE_DOMAIN_CONTRACTS.md` for the proposed adapter and tests.

## Corrected implementation sequence

1. Qualify existing-goal activation without changing schema, public Actions, setup, or saves.
2. Introduce elapsed actor activity/occupancy and a funded work/travel loop using existing owners. Add narrowly scoped need/opportunity goal synthesis, demonstrating actual job discovery rather than direct test assignment alone.
3. Add organization roles, obligations, succession, and condition-generated missions on qualified money/job/knowledge paths.
4. Reconcile demographic profiles, named-life representation, and household obligations without duplicating people.
5. Add incremental, receipt-backed construction to WESPACE with delivered resources and elapsed labor; do not rerun full world promotion to add a building.
6. Add the player observation/interruption gates before claiming that these cascades support long player activities correctly. Reuse the same activity/time authority from step 2.
7. Qualify combined week/month worlds through public new-game/resume/save/play flows and real scheduler events. Only then extend horizons, package, clean-extract, and rerun release gates.

The detailed scope, ownership, acceptance tests, and release rules remain in `EMERGENT_LIFE_UPDATE_PLAN.md`. No attachment scenario or donor pass count is substituted for fresh current-source verification.
