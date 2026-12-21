# Autonomous item management — integration plan

Status: bounded item capabilities and maintenance integrated; behavioral qualification paused, 2026-09-05. This is not a release or a claim that every actor can manage every item.

## Product contract

An autonomous actor should choose useful, permitted item actions from its actual possessions, needs, knowledge, body capabilities and commitments. Organizations should manage shared supply through budgets, authorized members and physical logistics. A wolf must not obtain a humanoid equipment interface merely because it is an NPC. The player's character remains player-controlled unless the player explicitly delegates an operation.

Preserve all existing saves. Do not seed policies into old games, change public GPT Actions, move items during planning, invent goods or money, or introduce another clock.

## Reuse and import findings

The current repository already has bounded GOAP in `AgencyKernel`, persistent plans, stored/dynamic affordances, execution receipts and simulation scheduling. `MechanismKernel` owns actor-bound preconditions, inventory costs and effects inside the simulation transaction. `EconomyKernel` owns trade, wallets and shipment transactions. These are the primary implementation anchors.

External sources inspected:

| Candidate | Verified surface | Decision |
| --- | --- | --- |
| [ReGoap](https://github.com/luxkun/ReGoap), [planner source](https://raw.githubusercontent.com/luxkun/ReGoap/master/ReGoap/Planner/ReGoapPlanner.cs) | C# action/goal planning, bounded planner settings and runtime execution separation | Design reference; not imported. Adds another language/runtime and duplicates existing planning. |
| [py_trees](https://github.com/splintered-reality/py_trees), [blackboard source](https://raw.githubusercontent.com/splintered-reality/py_trees/devel/py_trees/blackboard.py) | Python behavior lifecycle and shared in-memory blackboard; BSD-3-Clause project metadata | Design reference; not imported. A blackboard does not supply World Engine's persistence, ownership or transactional execution. |
| [FreddyWordingham/goap](https://github.com/FreddyWordingham/goap) | Repository discovered and opened | Not selected; license path probe failed and no executable compatibility test was performed. |

No external code or dependency has been imported. This is deliberate reuse of the existing engine, not a claim that the external candidates are defective. Any later import requires an immutable revision, complete license review, dependency/side-effect review, isolated install/run, compatibility fixture, provenance record and an advantage over the existing owner.

## Ownership and compatibility map

| Concern | Existing owner | New layer responsibility / missing seam |
| --- | --- | --- |
| Item definitions and quantities | `item_defs`, `inventories`, existing engine/domain APIs | Read actual stocks; never create a parallel inventory. |
| Autonomous choices and plans | `AgencyKernel` | Compile bounded item options into existing affordances/goals. |
| Costs, preconditions, replay receipts | `MechanismKernel` | Use actor-bound inventory costs, recheck at execution; never treat predicted effects as committed facts. |
| Money, buying, selling, shipment | `EconomyKernel` | Later adapters must call canonical transactions; an inventory delta is not a purchase. |
| Timed labor and reservations | Existing Activity/employment/construction owners | Reuse reservations, completion and cancellation; no instantaneous hauling/crafting. |
| Rules effects and combat | `RulesKernel` | Later use/equip adapters must respect granted activities, action economy and effects. No raw HP/stat edits. |
| Organization authority | Faction-backed `OrganizationKernel` and institutions | Supply targets belong to the organization; member execution requires current authorization. |
| Creatures | Existing NPC actor representation, no separate creature actor table | Require explicit physiology/capability profiles; reject unsupported operations rather than inventing a new actor kind. |
| Time | `SimulationKernel` | Existing due boundaries and transaction. No wall-clock thread or second tick loop. |
| Information | Existing actor-scoped discovery/projection | Private inventory/goals stay private. Never infer knowledge from global existence. |

## Build order and gates

1. **Finish the 5.7 checkpoint.** Genuine 5.6 slot migration/resume, culture contact budget and release-tool regressions, then full source suite. Preserve the qualified 5.6 archive. New item code remains opt-in while this baseline runs.
2. **First vertical slice: bounded NPC consumable episode.** New module compiles an explicitly configured, finite set of item/need options into existing MOP operators and stored Agency affordances plus one private goal. Existing Agency chooses and executes during normal simulation. Registration is atomic and idempotent; no automatically renewed goals yet. It consumes only the actor's own item and reduces only an existing configured need. No magical item effects, purchases, transfers, equipping or player automation in this slice.
3. **Recurring need-driven decisions.** Add persisted opt-in policies, hysteresis/cooldowns and per-boundary work budgets. Refresh from current need/stock; invalidate on death, incapacity, cancellation, stock change or role loss. Avoid duplicate goals and competing autonomous legacy behaviors. Migration and scheduler tests required before enabling defaults.
4. **Equipment/use.** Inventory-instance and Rules ownership audit first. Support authored compatibility, body slots/manipulation, charges, durability and combat costs only where canonical owners enforce them. Unknown compatibility means unavailable, not universally usable.
5. **Acquisition and logistics.** Market quotes, affordability, treasury limits, reservations, hauling capacity, travel and delivery. Separate reservation, departure, arrival and transfer. Handle route loss, theft/destruction, expired authorization and partial failure without double payment or duplication.
6. **Organizations and factions.** Stock targets and reserve budgets; procurement/assignment through active roles; actual workers/shipments fulfill orders. No shared wallet with members and no remote instantaneous stock access. Coordinate with civilization economy/construction reservations.
7. **Creature profiles.** Diet, manipulation, locomotion, carrying and caching profiles. Only verified actions exposed. Aggregated wildlife remains aggregated; don't spawn an individual planner for every animal.
8. **Release integration.** Explicit new-game opt-in, existing-save upgrade choice, setup/documentation parity, private/public canaries, week/month cascades, deterministic chunk/reopen comparison, stress limits and clean-extraction qualification. Final version/package only after these gates.

## First-slice acceptance tests

- Normal simulation consumes an owned eligible item and lowers the intended need; no other inventory, wallet or actor changes.
- Competing options allow existing utility/planner selection; unavailable options do not conjure stock.
- Registration replay does not revive a completed goal or consume twice; changed terms under the same request ID fail closed.
- Preflight includes current need threshold and inventory. Planning makes no inventory changes. Stock removed after planning prevents the action.
- Missing actor/item/need, malformed finite quantities and excessive options are rejected atomically.
- Foreign actor bindings, player actor and unsupported creature/faction actor kinds are rejected.
- Incapacity prevents execution; reopening a save preserves the episode and completion.
- Injected failure rolls back registration/execution; goal/operator/affordance namespaces cannot overwrite unrelated authored records.
- Full source suite result is reported separately from new targeted tests and final packaging. Passing tests does not establish universal gameplay completeness.

## Performance policy

Use bounded options and the existing bounded planner; no exhaustive item permutations or unbounded world scans. Add recurring evaluation only for due eligible actors, with explicit overflow diagnostics and starvation tests. Measure named NPCs separately from aggregated population. Preserve deterministic one-long-advance versus chunked-advance outcomes for load-bearing state.

## Current implementation status

The staged order above remains the intended architecture. The following records
what exists in the current source; it is deliberately narrower than the
long-term product contract.

| Capability | Status | Current boundary |
| --- | --- | --- |
| NPC consumable episode | Implemented | `ItemManagementKernel` registers an idempotent, private NPC goal through Agency/MOP. It consumes only owned canonical inventory at execution and adjusts an existing need. Players are not autonomous. |
| Recurring NPC need policies | Implemented, bounded | `ItemPolicyKernel` persists one NPC/need policy, hysteresis, cooldown, episode identity and due work. Scheduler integration must drain the bounded pre-Agency and post-Agency reconciliation phases at the same world timestamp. |
| Explicit physiology/diet/capacity profiles | Implemented | Profiles cover `character` and `npc` actors (creatures remain NPCs). Body, slots, manipulators, diet and optional carrying capacity are authored; absent capacity preserves legacy behavior. |
| Current generated-human defaults | Implemented for new current bootstrap | `WE-ITEM-HUMAN-1.0` is digest-bound and opt-in at generation. The public new-game setting defaults it on; low-level legacy generation and existing saves receive no retrofit. |
| NPC/faction procurement and shipments | Implemented, policy configured | `ItemLogisticsKernel` and `EconomyKernel` use canonical wallets, inventories, public markets, member/role authorization, route/shipment state and idempotency. They do not mint stock or money. |
| Equipment profiles, equipped units, authored use and loadout policy | Implemented, explicit only | Equipment needs an item profile, compatible actor profile, real inventory and Rules-backed activities. NPC loadout policy only chooses from compatible, currently owned stock; it does not procure equipment. |
| Unit increments and carrying constraints | Implemented in current canonical writers | `item_constraints.validate_inventory_quantity_db` checks explicit item metadata against the same `inventories` ledger before Economy, Simulation and mechanism inventory writes. Unweighted legacy items do not acquire a made-up mass. |
| Maintenance reservations/repair/recharge | Implemented, unqualified | `EquipmentMaintenanceKernel` persists actor-bound repair/recharge jobs, material/rule-resource reservations, interruption, cancel/resume and scheduled settlement through active public town services. |
| Automatic NPC maintenance requests | Implemented, opt-in and unqualified | `ItemMaintenancePolicyKernel` selects existing eligible unequipped units and actual local services. It does not strip equipped gear, invent supplies or control characters; active/interrupted jobs prevent repeated orders. |
| Broad behavioral, long-advance and clean-package QA | Deferred | Focused implementation tests exist, but whole-source, clean-package, UI/GPT and long-horizon qualification are separate gates. |

Generic autonomy for arbitrary creatures, faction combat loadouts, crafting,
storage strategy, player delegation, and universal item semantics remain outside
this implemented scope. A profile or metadata record is not a claim that a
domain action is available.

Review found and repaired a confidentiality seam: generic MOP inventory/need effect events and the final execution event now support a closed, validated actor-private policy. This opt-in policy is restricted to inventory/need effects; it does not promise privacy for arbitrary delegated domain effects. Legacy operators retain their previous policy. Cross-actor public-context canaries pass.

## First-slice implementation checkpoint

Implemented `ItemManagementKernel.request_consumption`: bounded, opt-in NPC consumable episodes compiled into the existing Agency/MOP scheduler. Registration does not consume stock or advance time; normal simulation executes the selected eligible option. This is an internal integration API, not a new public GPT Action or a recurring policy.

Execution requires the actual persisted active Agency plan, current pending step, goal, operator, bound actor and exact scheduler receipt key. A caller-supplied `agency` label alone is insufficient. Receipt replay does not consume again. Registration retries compare canonical static operator/affordance/goal content, rejecting policy stripping, cost changes and ownership tampering without reviving completed goals.

Post-baseline verification: 76 tests passed in 24.58 seconds across item registration/execution/review, event-policy validation, retained mechanisms, audit budgets and incapacity. A later independent focused run passed 49 tests in 17.13 seconds, including added forged scope/step/key denial and completed-receipt replay. These overlapping runs are not additive test totals. Full source and clean-package requalification remain pending; equipment, recurring decisions, acquisition, group logistics and creature profiles are not completed by this slice.

The universal long-term goal spans equipment, consumables, storage, trade, crafting, repair, logistics and group policies. The first slice deliberately establishes one executed integration seam; it does not imply those later operations are implemented. Whole-source, clean-package and live UI/GPT qualification remain separate gates.
