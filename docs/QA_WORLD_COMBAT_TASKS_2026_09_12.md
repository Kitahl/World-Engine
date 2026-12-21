# World / combat browser QA tasks — 2026-09-12

Status: planning only. Every task below is **UNTESTED** in the next browser
campaign. It is a bounded live-QA checklist, not a claim based on source tests
or an instruction to alter a save. Run only after the parent verifies campaign
isolation and supplies the approved browser tab/save. Use the current public
catalog and its returned references; never guess IDs, NPCs, routes, services,
offers, activities, or outcomes.

## Shared evidence discipline

For each task, retain the browser request/response and a before/after
authoritative state read for the isolated QA save. Record the catalog hash and
contract version, revision, campaign time, controlled character location/HP/
resources, and relevant receipt/event or persisted combat/reservation row when
the public result says one was committed. A safe availability/feasibility
rejection is evidence of an unsupported or unavailable action, not a failed
test. A read-only response must be checked for zero gameplay mutation. Do not
sum task results into a release result.

| # | Browser task | Prerequisites / supported-action boundary | Expected authoritative evidence | Status |
| --- | --- | --- | --- | --- |
| 1 | Refresh context and request the current public action catalog plus local scene. | Controlled character and isolated save resume successfully; use only the returned catalog hash and local references. Context refresh is read-only, not an observation/search action. | Browser packet and before/after revision/time/state show current catalog/version and no gameplay mutation. | UNTESTED |
| 2 | Inspect available routes/maps, including route distance where a returned route supports it. | Only actor-known, location-bound public maps/routes may be requested. A rendered map is not implied by textual routes/layout. | Browser route/map projection, returned distance/time/leg data, and unchanged state for read-only inspection. | UNTESTED |
| 3 | Commit one returned reachable travel route, then refresh the destination scene. | Use one exact returned destination/route; atomic travel is supported. Do not test arbitrary local street traversal, interiors, camps, interruptions, or teleportation as if available. | Travel receipt/event, before/after location and campaign time, plus the post-arrival actor-scoped scene and any arrival knowledge/discovery evidence. | UNTESTED |
| 4 | Use a returned local observation/investigation affordance once, if present. | Submit only an advertised local affordance ID and server-owned cost. “Look around”/context read is not timed observation; absent affordance is unsupported. | Result payload, applied duration, revision/time delta, and any persisted authoritative discovery/receipt; distinguish already-known from newly recorded information. | UNTESTED |
| 5 | Read local population/institution options and, if returned, inspect mission or teaching offers without accepting one. | Institution reads/offers are zero-time and actor/local/current-state scoped. No fabricated institution, mission, offering, waiver, or private-policy IDs. | Browser result and before/after state proving read-only behavior; catalog/offer projection is authoritative evidence of availability. | UNTESTED |
| 6 | Accept one returned mission or start one returned teaching enrollment, only if the offer remains available. | Exact public offer ID; sufficient authoritative funds or an explicitly returned authored waiver. Do not infer a general institution workflow when no offer exists. | Acceptance/enrollment result, authoritative reservation/escrow or receipt, and unchanged/changed time exactly as public contract reports. | UNTESTED |
| 7 | Advance time only through an advertised supported action (for example explicit wait, work, travel, or stay), then re-check an active lesson/mission if one was started. | Do not use world-time/admin advance. Active lesson progress requires actual world-time advance; waits may be interrupted only under their explicit contract. | Applied-duration/event evidence, before/after campaign time, and actor-owned enrollment/mission state or a typed interruption outcome. | UNTESTED |
| 8 | Quote and complete one returned lodging stay, then refresh bed availability after checkout. | Requires a real local lodging service, operator, price, and availability. Lodging is not restorative rest and must not invent healing. If absent/unaffordable, retain the typed result. | Quote/stay response, payment/reservation/checkout evidence, exact time and balance deltas, availability before/during/after, and unchanged HP unless another supported rule says otherwise. | UNTESTED |
| 9 | Take one public short rest outside combat, if the catalog allows it. | Must be out of active combat. Current public short rest cannot spend hit dice because no authoritative formula exists; do not supply one. | Rest result, exact time delta, HP/resources before/after, and confirmation that zero hit-dice spend is reported rather than invented. | UNTESTED |
| 10 | Inspect actor-owned equipment options and perform one returned `equipment.interact` operation only when its unit/service/job prerequisites exist. | Equipment is actor-bound. Repair/recharge needs an owned compatible damaged/uncharged unit, authored recipe, active local service/operator, and real inputs; unavailable options are not defects. | Equipment snapshot/action result plus job/reservation/receipt and inventory/resource changes as applicable; context-only inspection has no mutation. | UNTESTED |
| 11 | Start a player-initiated duel against one returned eligible local living NPC using the advertised combat action. | Contract is a two-participant duel, not general multi-party combat. Target must remain local/alive/eligible at commit; do not target dead, foreign, or guessed NPCs. | Combat-start result and authoritative combat record: participants, initial turn/round, positions/staging, HP, and campaign-time policy. | UNTESTED |
| 12 | On the player’s turn, submit one owned, currently feasible advertised combat activity. | Use only a returned/owned activity and server-owned mechanics; do not author attack totals, damage, DCs, positions, or extra actions. | Combat action result with authoritative roll/outcome/resource/HP deltas and turn/round transition; failure must preserve state according to its typed outcome. | UNTESTED |
| 13 | Observe one NPC response after a nonterminal player combat action. | NPC response is bounded to one NPC-owned offensive activity; it is not player-controlled AI, tactical pathfinding, or borrowed player abilities. | Public result plus combat record showing NPC-owned selected action, roll/outcome, HP/resources, and return of control; unsupported response must retain the original turn. | UNTESTED |
| 14 | Test one combat-only boundary with a normally valid world action (such as travel, lodging, rest, work, gift, sneak, or purchase) only if it is currently advertised outside combat. | During active combat these listed world actions are expected to be unauthorized; do not execute an unadvertised action or claim universal coverage. | Typed authorization rejection and identical before/after world time, location, HP, resources, combat round, and active-turn owner. | UNTESTED |
| 15 | Resolve the duel only through a supported terminal path, then resume/reload the same isolated save and inspect post-combat state. | Terminal end needs terminal combat state; withdrawal additionally requires the player turn, grid edge, and no adjacent opponent. Corpse loot/search, homicide/witness/law response, multi-party combat, and campaign-time combat rounds remain unsupported. | Combat-end/death or withdrawal result, persisted end state and participant status, resume result, and any actual event/receipt; record unsupported post-combat requests as such without fabricating consequences. | UNTESTED |

## Result labels

Use `PASS` only when the requested supported path commits with the expected
authoritative evidence. Use `UNSUPPORTED` when the capability/action is absent
or outside the stated public boundary, `UNAVAILABLE` for a safe dynamic
reference/feasibility denial, and `DEFECT` only for a reproduced contradiction
between a supported public contract and authoritative outcome. Preserve raw
responses for all labels.

## Browser batch record — blocked before run

- Requested chat URL: `https://chatgpt.com/g/g-6a9e260a990c81919af5632f4b5b8d89-world-engine-5/c/6aa60d39-5cb4-83e8-9767-f3b4bd86e931`
- Intended surface: browser `browser1`, tab `6`; intended explicit actor scope:
  `campaign_id=codex_qa_2026_09_12`, `actor_kind=character`,
  `actor_id=codex_qa_frontier__character_start`.
- Supplied (not independently observed) baseline: revision 115; campaign time
  `1492-02-24T00:16Z`; location `codex_qa_frontier__location_05`; Nyra 6/12 HP;
  Sable dead.
- Actual automation evidence: `cua.getTab("6", {browser: "browser1"})`
  returned `Browser is not available: browser1`; immediately following
  `cua.getState()` returned an empty browser inventory. No browser request was
  sent, so no campaign state, image delivery, screenshot, or before/after state
  could be observed. Parent clarified that the browser ID is `1`; the single
  permitted retry, `cua.getTab("6", {browser: "1"})`, also returned `Browser
  is not available: 1`.
- Batch status: `BLOCKED — NO RUN`. Tasks 1–15 remain `UNTESTED`; no task may be
  relabeled from supplied baseline or historical results. No alternate tab,
  new chat, new game, resume/select/delete/reset, source change, or save change
  was attempted. Tab handoff cannot be marked because no tab binding exists.

## Parent-observed interim evidence — not direct agent execution

The following observations were supplied by the parent from its browser work.
They are recorded as limited evidence, not recharacterized as direct execution
by this agent and not counted as a batch or release pass.

| Probe | Parent-observed result | Limited status |
| --- | --- | --- |
| W1 actor-scoped context | Revision 115; `1492-02-24T00:16Z`; Nyra 6/12 HP; 57.036413 gp; location `codex_qa_frontier__location_05`. Returned exits to location 06 / Thornwake (132.48122991 mi) and location 03 / Skyroot (175.08682743 mi). | OBSERVED READ-ONLY; the explicit scoped context prerequisites are available. No travel was attempted. |
| W2 equipment snapshot | Units/options empty, despite grain/provisions appearing in the inventory ledger. | OBSERVED READ-ONLY; this is not evidence that equipment use, repair, recharge, or a qualifying ignition/extinguishing item is available. |
| W3 environment inspect | Current location reported active earth and no effects. | OBSERVED READ-ONLY; no active fire or water effect was reported. |
| W4 population inspect | Qualitative result: large village, steady work, limited lodging. | OBSERVED READ-ONLY; no institution, service, or offer identifier is inferred. |
| W5 rules reads | Owned Basic Strike; no effects; temporary HP 0; no resources. | OBSERVED READ-ONLY; no activity resolution or tactical movement was attempted. |
| W6 opportunity reads | No missions; no training; one local paid-work offer, `employment_job_05`, for 480 minutes / 1 gp / one slot; one local investigation affordance, `affordance_investigate_05`, survey for 120 minutes. Parent reports all W1–W6 reads preserved revision 115, time, HP, money, and inventory. | OBSERVED READ-ONLY; the returned work/affordance IDs are the only identified candidates for a subsequent bounded write. Neither has yet been started. |
| C2 separate campaign duel | Parent reports a successful duel start in another campaign: 20×20 grid; Tarin (10,10), Elian (10,9); initiative 10 vs 8; player owns current turn. | OBSERVED IN A DIFFERENT CAMPAIGN; it does not change the QA campaign status or establish any equipment behavior. |

## Source-bounded next probes — expectations only

These are source-derived preconditions to compare with the next actual public
response. They are **not executed** and are not evidence that any resource or
target exists in either campaign.

### `space.route` and tactical movement

`space.route` is a read operation. It accepts only actor-visible,
location-bound maps for both `start.map_id` and `goal.map_id`; coordinates must
be in bounds. A valid response may still say `found=false` (unreachable or
expansion budget), while unknown/hidden maps are the safe availability denial.
It is neither local tactical movement nor travel commitment.

For C2, the safe tactical-movement probe is only a public `rules.generic`
`operation="move"` with the actual active `combat_id` and one actual adjacent
unoccupied, non-blocked cell returned/confirmed for the current player turn.
From Tarin (10,10), Elian occupies (10,9), so that cell is not a candidate.
Do not infer any other neighbor is free. The provider requires a nonempty,
contiguous path of at most 100 cells, grid bounds, no blocked/occupied step,
and total normal/difficult-terrain cost no greater than current movement.

On a failed movement precondition (wrong turn/combat, no position, bad combat
state, noncontiguity, bounds, blocked/occupied cell, or insufficient movement),
the expected rollback comparison is identical combat position, movement
remaining, turn/round, HP/resources, campaign time, revision, and no
`combat_move` event. A successful move changes only the position, movement
remaining, revision, and its combat-move event; it is not campaign travel.

### Environment inspection, ignition, dousing, and extinguishing

The only safe immediate QA-campaign environment request already supported by
the observed W3 state is another read-only `environment.interact` inspect of
the current location, if a refreshed context requires it. It must preserve
revision/time/state. The supplied W2/W3 observations do **not** establish an
eligible source for any write, so do not submit a guessed item, target key, or
event.

An `ignite` write requires an existing local locator plus one actually
available source: an owned ignition-labelled item (for example a qualifying
torch/lantern/tinder/match/fire item), an active local fire target key, or a
local event whose actual content establishes fire/heat/lightning. The target's
authoritative material/wetness controls whether ignition succeeds; a valid but
low score records `environment_ignition_failed` and revision, so it is **not**
a rollback case.

`douse` requires an existing local target and an owned water-like item or local
active water effect. `extinguish` requires an existing local target and either
that water-like source or an owned water/smother-like item. Before either, the
inspection must show an actual active local fire on the target if the intended
assertion is fire reduction. Calling either without a fire may validly write an
event/revision (and water use may add wetness) while returning no extinguished
fire; it is not a safe no-op test.

For an availability/source failure—nonlocal/missing target, unavailable
source, unowned item, invalid source type, or wrong source classification—the
expected transaction rollback is no revision/event/effect/target-property,
inventory, HP/resource, location, or campaign-time change. Compare all of
those before/after. A schema or reference rejection must likewise make no
gameplay mutation.

## Narrow source diagnosis — provisions versus equipment

**CITED source diagnosis; no implementation and no claim that a player use
path works.** The empty equipment snapshot is consistent with its intentionally
narrow projection: `EquipmentKernel.snapshot_db` only lists physical
`equipment_units` and inventory rows that also have an enabled
`equipment_item_profiles` record. Ordinary inventory-ledger rows are not
equipment options by themselves. Thus the observed four Travel Provisions and
one Field Grain do not establish an `equipment.interact` operation, despite the
snapshot reporting them in the character ledger.

The generated-item setup does configure a humanoid actor profile for generated
characters and NPCs, but installs recurring hunger policies only for NPCs.
Those policies require `npc_needs`, use `ItemManagementKernel` to create an
NPC-only Agency/MOP episode, and execute on normal simulation advance. The
need/policy schema and request path are explicitly NPC-bound. The player
character has no corresponding public hunger/need policy, survival drift, or
player consumable action in the current public action catalog. This matches the
separately documented live boundary: travel/work do not consume player
provisions, and NPC item policies do not establish player survival.

The missing seam is therefore not merely a context-projection omission. It has
two absent links: (1) an actor-owned player consumable command whose only input
is an actual owned, authored consumable option, and (2) an authoritative
character need/survival state to receive any food effect or automatic travel
drift. Retrofitting provisions as equipment would require new equipment item
profiles, physical units, and authored Rules activities; it is the wrong small
fix for automatic player provisioning and would still not create player hunger.

The smallest safe reuse direction, if product scope later authorizes it, is a
separate, narrow actor-bound player-consumption seam that reuses the canonical
`inventories` ledger and existing item/profile validation, commits one
idempotent receipt, and is exposed only when a returned owned consumable is
actually eligible. Keep it separate from NPC Agency/MOP autonomy. A later,
separately scoped survival feature could add character needs and world-time
drift; it should not be smuggled into the one-use inventory seam. Required
future gates would prove no item minting/double consumption, ownership and
campaign isolation, rollback on a failed eligibility check, and no player need
or travel consequence before that policy is expressly added.

## Parent-observed bounded write outcomes — QA campaign

These outcomes were executed and reported by the parent, not by this agent.
They are scoped to `codex_qa_2026_09_12` / Nyra and are not a release
qualification.

| Case | Parent-observed authoritative outcome | Status |
| --- | --- | --- |
| W7 returned survey | `affordance_investigate_05` completed in 120 minutes, `00:16Z` → `02:16Z`; it returned no new discoveries and reported only the existing market/lodging. | PASS — bounded advertised affordance executed with its authored time; low novelty is a usability/content finding, not a fabricated discovery. |
| W8 returned paid work | `employment_job_05` completed as `player-shift:171b9e46f828a7fb5c3a974d5c16e66e38672d1b`; 480 minutes, `02:16Z` → `10:16Z`; paid exactly 1 gp, 57.036413 → 58.036413. `getshift` reported completed with remaining 0. | PASS — completed receipt, exact duration, and one payment observed. |
| W9 repeated completed work | A second `getshift` was zero-time; resume of the completed shift returned `ACTION_REJECTED` at feasibility, with no revision/time/wage change. | PASS — expected negative/idempotency boundary; do not relabel as a work completion. |
| W10 long rest | 480 minutes, `10:16Z` → `18:16Z`; Nyra healed 6 HP, 6 → 12; no hit dice or Rules resources were spent. | PASS — public long-rest result matches the observed kernel-owned duration/healing result. |

Parent-reported QA-campaign final state after W10: revision 122;
`1492-02-24T18:16Z`; Nyra 12/12 HP; location 05; 58.036413 gp; four Travel
Provisions and one Field Grain. No equipment-use inference follows from these
results.

## Parent-observed C1–C5 duel evidence — separate combat QA campaign

This table is intentionally separate from the Nyra campaign above. It is
parent-observed only and establishes only the described bounded duel operations.

| Case | Parent-observed result | Status |
| --- | --- | --- |
| C1/C2 duel setup | 20×20 grid; Tarin at (10,10), Elian at (10,9); Tarin initiative 10 vs Elian 8 and owns the current turn. | PASS — duel setup/current-turn evidence. |
| C3 player strike | Strike total 8 vs AC 12: miss; player action spent. | PASS — server-owned combat roll/outcome and action economy observed. |
| C4 NPC response | NPC response total 14: hit for 1; Tarin HP 12 → 11; round advanced to 2. | PASS — bounded NPC-owned response observed. |
| C5 tactical move | Tarin moved to (11,10), cost 1, movement remaining 5, revision 7; campaign time unchanged. | PASS — one bounded contiguous tactical move; not route travel or tactical-pathfinding coverage. |
| C6 world advance during combat | `world.advance` for one minute was rejected with `PBEM_TIME_ADVANCE_NOT_ALLOWED_IN_COMBAT`; no state change. | PASS — expected combat authorization boundary. |
| C7 unilateral combat end | `combat.end` with `resolved` was rejected as nonterminal with `PUBLIC_COMBAT_NOT_TERMINAL`; no state change. | PASS — expected terminal-state boundary. |
| C8 `space.route` using local layout ID | Start/goal used `local:codex_combat_qa_c__location_01`, (11,10) → (19,10), inferred from the 20×20 combat grid/context layout. It returned `ACTION_REFERENCE_NOT_AVAILABLE` at availability; revision 7, time 08:00, HP 11 unchanged. | EXPECTED SAFE DENIAL / CONTRACT-USABILITY MISMATCH — not a route-provider connectivity result. |
| C9 NPC turn continuation | `combat.next` resolved an NPC diagonal move, miss (7), zero damage; revision 7 → 10, round 3, Tarin current; HP 11 and Tarin position unchanged. | PASS — bounded server NPC turn resolution; this is not general tactical AI coverage. |

### C8 source diagnosis — local-layout ID is not a `space.route` map reference

**CITED source diagnosis; no source change.** `space.route` preflight accepts a
map ID only when it exists in `spatial_maps` and is actor-visible through a
location-bound `spatial_maps` record. Its provider then searches that sparse
spatial map and any eligible portals. The submitted `local:…` value instead
comes from `spatial_local_maps`, whose scene projection is explicitly
descriptive: its streets carry `movement_target: false`, and its stated basis is
`persisted_local_map_not_interior_observation`. A combat's 20×20 grid uses the
separate combat-position/rules-move model. Its coordinates do not promote the
layout ID into a `spatial_maps` route reference.

So C8 did not reach the question of in-bounds connectivity or route budget. The
availability denial is the intended safe response to an ID from the wrong
namespace, and its zero mutation is the correct rollback evidence. It also
exposes a client-contract usability mismatch: the presentation field is named
`layout.map_id`, while the route action independently requires a canonical
spatial-map ID, and no public route-reference discovery object currently pairs
that route capability with eligible map IDs/bounds.

Smallest correct fix: keep the server gate unchanged; amend the player-facing
route discovery/prompt projection to distinguish `layout.map_id` as
descriptive/non-routable and expose only already actor-visible
`spatial_maps.id` records with their bounds as `space.route` candidates. This
must be a read-only, actor-scoped projection from the existing
`_viewer_route_maps_db` policy—not acceptance of all local-layout IDs and not
combat-grid routing. If no visible spatial map exists, the projection should
say that no public `space.route` map is available. Tactical movement continues
to use `rules.generic`/`move` with the active combat ID and a contiguous grid
path.

Ownership proposal: Terra owns the actor-safe route-reference projection and
the `action_references`/presentation contract test; Sol owns any catalog/prompt
wording regenerated from that projection; Root independently verifies that a
layout ID remains rejected, a returned canonical map succeeds or reports an
ordinary `found=false`, and no hidden/foreign map becomes enumerable.
