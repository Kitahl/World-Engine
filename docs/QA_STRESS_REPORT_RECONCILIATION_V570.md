# Stress report reconciliation — 5.7

This document reconciles the 28 numbered sections in
`world_engine_stress_test_report_for_codex.md` against the current 5.7 / schema 29
/ `WE-ACTION-CONTRACT-1.1` source.
It does **not** certify the complete source suite, the extracted package, or the
second supplied QA report.  A status of `FIXED` has a current implementation and
a focused regression anchor. `PARTIAL` identifies the remaining boundary;
`EXPANSION` is a proposed product surface that is not silently treated as a
defect repair.

## Disposition summary

The ledger contains **7 fixed**, **18 partial**, **1 expansion**, **1
dispositioned roadmap**, and **1 design principle** row. `PARTIAL` is not a
synonym for a confirmed unfixed bug: several rows ask for broader product
surfaces (arbitrary natural-language decomposition, crowds, interiors, journey
travel, or universal epistemic typing) beyond the reproduced defect. The exact
remaining boundary is stated per row.

## Numbered dispositions

Final concrete corrections: section 7's legacy resource-reserve price candidate
was still present in large public context packets. It is now GM-only; the real
Economy market-stock/quote projection remains public. The regression is in
`tests/test_qa_loop_2_repairs.py`. For section 12, a new fixture reproduced an
active owned quest disappearing across region boundaries; the actor-owned
public quest window now fixes that case (`tests/test_public_owned_quests.py`).
The historical-campaign limitation in row 12 does not negate this reproduced
and repaired cause. Bounded cascade processing and budget omissions remain.

Starter provisioning is scoped to the current public new-game profile. The bare
low-level WEGEN-2 generator retains its exact historical golden; the new baseline
does not silently change callers using that legacy generator contract.

### 2026-09-05 current-source feature follow-up

The following source changes landed after the historical receipts cited below.
The current pass behavior-qualified catalog-hash rejection, action proposals,
the additive equipment action contract, actor-scene action candidates, bounded
persisted street/visible-feature projection, and current context capacity with
equipment context. No full-suite or package result is asserted here.

- Public `resolveTurn` accepts an optional `expected_catalog_hash` and compares
  it with the current public capabilities hash before action-schema admission;
  a mismatch raises typed `ACTION_CONTRACT_STALE`
  ([app.py](../app.py#L664-L668),
  [turn_router.py](../world_engine/turn_router.py#L3473-L3481)). The current
  regression proves rejection precedes action normalization and preserves the
  database and RNG ([test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L493)).
- The actor-scoped scene now has `WE-LOCAL-SCENE-1.0`: persisted local-map
  geometry projects bounded streets in metres, and explicitly authored visible
  location features project landmark-style descriptions with an epistemic
  basis/provenance label. These descriptions do not grant movement or action
  authority ([scene_details.py](../world_engine/scene_details.py#L37-L106),
  [turn_router.py](../world_engine/turn_router.py#L2696-L2706)).
- An empty-intent public `mode="plan"` request can return bounded,
  actor-scoped `action_proposals`. Candidates are canonical schema/reference
  validated and cause no gameplay mutation; the normal plan audit/turn record
  may still persist. This reuses `resolveTurn` and does **not** add an
  `action.propose` endpoint ([turn_router.py](../world_engine/turn_router.py#L3653-L3694),
  [action_proposals.py](../world_engine/action_proposals.py#L1-L26)); the bounded
  proposal tests passed in the current isolated selection.
- The context compiler now includes bounded controlled-character equipment
  operations/options (HOT when requested, WARM otherwise), including its
  maintenance subprojection. It does not expose unowned item profiles or grant
  player automation ([turn_router.py](../world_engine/turn_router.py#L2606-L2639)).
  `equipment.interact` is now the sixteenth public executable action contract;
  its minimum valid `snapshot` payload, strict unknown-field rejection, actor
  binding, and 1.1 catalog identity are in the current canonical matrix. The
  capacity benchmark was regenerated against current router/action-time hashes;
  all five qualification booleans passed in 12.28 seconds
  ([receipt](../../deliverables/v570_qualification_06/context_capacity_current/receipt.json)).

| Section | Status | Current evidence and exact boundary |
| --- | --- | --- |
| 1. Advertised schema vs PBEM | **FIXED** | The 16 public capabilities share executable Pydantic adapters and generated schemas in [action_contracts.py](../world_engine/action_contracts.py#L479-L561); the 1.1 catalog-schema identity, valid-fixture, actor-binding, and invalid-field cases are covered by [test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L90). Dialogue is canonical `npc_id`, not the former undisclosed `npc`/target shape. |
| 2. Empty/insufficient schemas | **FIXED** | `validate_action()` and `action_input_schema()` derive from the same adapters ([action_contracts.py](../world_engine/action_contracts.py#L472-L508)). Environment target unions and conditional economy fields are explicit ([action_contracts.py](../world_engine/action_contracts.py#L209-L325)). |
| 3. General local affordances | **PARTIAL** | A player may execute an actor-bound, returned `agency.affordance.execute` ID; controlled-scene discovery/execution is covered by [test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L506-L515). This is not a general arbitrary-action/affordance compiler. |
| 4. Local spatial detail | **PARTIAL — bounded detail qualified** | In addition to exits/services/buildings/affordances, `WE-LOCAL-SCENE-1.0` projects bounded persisted streets and explicitly authored visible features with basis metadata ([scene_details.py](../world_engine/scene_details.py#L37-L106)). The current fixture proves metre paths, `movement_target: false`, explicit-visible-only projection, hidden/private canaries, and no read mutation ([test_player_presentation_contract.py](../tests/test_player_presentation_contract.py)). Arbitrary doors, traversable local paths, interiors, and universal observation provenance remain absent expansion. |
| 5. Context ranking | **PARTIAL** | The controlled `player_scene` is now HOT and mandatory ([turn_router.py](../world_engine/turn_router.py#L2545-L2576)), closing displacement of the core scene. Environment, economy, population, factions, and history still have independent activation/budget rules; there is no proof that every suggested priority order always fits a small budget. |
| 6. Weather inconsistency | **FIXED** | Image cue weather reads the local environment before campaign fallback ([engine.py](../world_engine/engine.py#L5391-L5405)); [test_player_scene_cascades_review.py](../tests/test_player_scene_cascades_review.py#L120-L152) proves local rain overrides a clear campaign label. |
| 7. Economy projections | **FIXED for player buying** | Public quotes expose one `stock` value from the market owner ([economy.py](../world_engine/economy.py#L589-L645), [economy.py](../world_engine/economy.py#L1647-L1651)); buy rechecks that same owner/stock transactionally ([economy.py](../world_engine/economy.py#L908-L970)). Separate location/production values remain internal domain state, not a competing player-buyable quantity. Optional item `unit_increment` metadata enforces divisible/stepped quantities in provider feasibility rather than imposing a false global integer schema ([test_item_constraints.py](../tests/test_item_constraints.py#L31)). |
| 8. Population materialization | **PARTIAL** | Named local entities remain real records; aggregate population is not fabricated into a crowd. The population projection explicitly says named residents are materialized separately ([population.py](../world_engine/population.py#L4203-L4214)). Deterministic player-facing crowd descriptors/candidates are unimplemented expansion. |
| 9. Player-readable service gaps | **PARTIAL** | The scene returns actual public services and constructed buildings, and intentionally does not turn aggregate gaps into invented buildings ([engine.py](../world_engine/engine.py#L4465-L4469), [engine.py](../world_engine/engine.py#L4537-L4576)). A qualitative, observation-grounded “lodging is scarce/no obvious inn” projection is not implemented. |
| 10. Knowledge persistence | **PARTIAL** | A committed character arrival now writes only that actor's private `visited_location` fact/belief and `spatial_discoveries` row in the movement transaction ([engine.py](../world_engine/engine.py#L1872-L1883), [observations.py](../world_engine/observations.py#L41-L85)). [test_arrival_observations.py](../tests/test_arrival_observations.py#L22-L88) covers no secret/other-actor grant, no plan/context/replay write, and rollback. Route, market, landmark, and NPC-identity observation contracts remain unimplemented. |
| 11. Duplicate location relations | **FIXED** | Movement closes prior physical `located_in` periods while retaining authored coarse/history edges; same-location public movement is a zero-time/revision/event no-op ([test_player_scene_cascades_review.py](../tests/test_player_scene_cascades_review.py#L155-L284)). |
| 12. Quest backlog/progression | **PARTIAL** | Normal prerequisite and active-arrival ordering are covered in [test_player_scene_cascades_review.py](../tests/test_player_scene_cascades_review.py#L287-L330). Bounded draining and freshness signaling are deliberate; the report's archived campaign-specific mismatch was not replayed, so it must not be claimed repaired. |
| 13. Starting character mechanics | **PARTIAL, concrete repair landed** | Generated starts now state `mechanical_baseline: classless` and seed three existing generated `Travel Provisions` rows through the canonical inventory ledger ([procedural.py](../world_engine/procedural.py#L436-L444), [procedural.py](../world_engine/procedural.py#L786-L802)); [test_generated_starter_baseline.py](../tests/test_generated_starter_baseline.py#L7-L60) exercises staging through promotion. That qualified starter repair does not invent a class, concept-derived weapon/armor, or skills. Current source subsequently adds explicit actor profiles, carrying constraints, and authored equipment context, but those additions are implementation-only in this ledger and do not imply a generated class/loadout. |
| 14. Natural-language dialogue targeting | **PARTIAL** | Exact local canonical `npc_id` is validated and rechecked, including the planning/commit locality race. There is no resolver for “anyone nearby”, “nearest merchant”, or ambiguous descriptive targeting; that needs an intent-selection contract. |
| 15. Public catalog exposure | **FIXED** | Public discovery filters direct-consequence and legacy-unsafe capabilities ([turn_router.py](../world_engine/turn_router.py#L3234-L3248)); [test_public_capability_catalog.py](../tests/test_public_capability_catalog.py#L26) asserts exact public policy and exact identity with the current 36-entry trusted registry, including the additive equipment action. |
| 16. Image inputs | **FIXED** | Local weather is authoritative for cues (section 6), and image inventory/equipment is read-only authoritative context with a no-invention instruction ([test_player_presentation_contract.py](../tests/test_player_presentation_contract.py#L62-L123)). |
| 17. Visual continuity | **PARTIAL** | Player-editable persistent profiles exist through `saveVisualProfile` ([app.py](../app.py#L1700-L1720)) and cue construction consumes them. Automatic derivation from an accepted image is intentionally absent: acceptance alone must not overwrite canonical appearance. |
| 18. Atomic travel | **EXPANSION** | Canonical atomic/reachable travel remains supported and deterministic. Journey checkpoints, camps, interruptions, and travel modes are not implemented and are not represented as a defect in the atomic contract. |
| 19. Read-only inspection routing | **PARTIAL** | `context_only` is a supported public scene refresh mode ([app.py](../app.py#L591-L675)); it is not a free-text classifier that automatically turns “look around” into observation versus a timed search. |
| 20. Dedicated player scene | **PARTIAL — bounded scene qualified** | `WE-PLAYER-SCENE-1.0` retains controlled affordances, exits, public services, constructed buildings, read-only/action-safe candidates, persisted street geometry, and visible authored features ([scene_details.py](../world_engine/scene_details.py#L37-L106), [test_player_presentation_contract.py](../tests/test_player_presentation_contract.py)). Arbitrary hazards, doors, traversable interiors/local paths, crowd summaries, and universal player-known-fact typing remain outside this contract. |
| 21. Dynamic natural-language action architecture | **PARTIAL** | Canonical schema → references → PBEM authorization → provider feasibility/transaction recheck is implemented, but generic scene-entity/natural-language normalization is not. |
| 22. `action.propose` | **PARTIAL — equivalent bounded plan surface qualified** | There is still no public `action.propose` capability or endpoint. Current source instead returns `action_proposals` for an empty-intent public `mode="plan"` request without gameplay mutation (the ordinary plan audit/turn record may persist); candidates pass the canonical schema and reference resolvers and still require normal PBEM/provider rechecks if later submitted ([turn_router.py](../world_engine/turn_router.py#L3653-L3694), [action_proposals.py](../world_engine/action_proposals.py#L129-L160)). `tests/test_action_proposals.py` passed in the current isolated selection. This is a closed lexical-family helper, not arbitrary natural-language decomposition. |
| 23. Suggested action metadata | **PARTIAL** | Executable input schema, mode, requirements, writes, and context tiers are catalogued. The report's full proposed target/time/check metadata vocabulary is not adopted wholesale. |
| 24. Context priority policy | **PARTIAL** | The mandatory player-scene core now implements the highest-value local action surface (section 5). The complete report ordering remains a product policy, not a proven universal transport guarantee. |
| 25. Suggested work plan | **DISPOSITIONED** | This is a roadmap, not an independently reproducible defect. Its concrete items are tracked by sections 1–24 above. |
| 26. Suggested automated tests | **PARTIAL** | Focused tests now cover contracts, references, scene privacy, local weather, arrival observation, location integrity, and bootstrap resources. The full proposed matrix and fresh release/package qualification are still required. |
| 27. Product principle | **DESIGN PRINCIPLE** | The current engine reduces API leakage through public contracts, context-only scene refresh, and player-safe projection; unrestricted natural-language decomposition remains unimplemented. |
| 28. Final diagnosis | **PARTIAL** | The authoritative-to-playable bridge now includes a bounded and tested scene, persisted descriptive streets/visible authored landmarks, canonical equipment context, and read-only plan proposals. Catalog negotiation, proposals, action candidates, scene-detail privacy, and current capacity are covered by focused evidence. The engine still lacks arbitrary natural-language decomposition, universal local traversal/door/interior authority, and universal epistemic typing. |

## Autonomous item-management status

The earlier first-slice description is no longer the whole current source.
Current source now has canonical actor profiles, bounded equipment context,
authored equip/unequip/use, persistent per-item unit increments, maintenance
reservations, and explicit NPC item-policy/logistics owners. The historical
receipts do not qualify this whole later lane, but current focused tests do
qualify the per-item quantity boundary: on-step floating-point quantities are
normalized, off-step discrete quantities are rejected, and legacy divisible
items remain valid (`tests/test_item_constraints.py`: **2 passed in 1.08
seconds**).

The boundary remains important: this is not a universal “item brain,” does not
automate player decisions, does not infer arbitrary stats/effects or creature
compatibility, and does not make every legacy item an authored physical unit.
See
[AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md](AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md#first-slice-implementation-checkpoint)
for the historical first-slice checkpoint rather than treating it as the
current complete feature inventory.

## Verification boundary

Focused source tests are evidence for their named behavior only. A fresh full
source suite and clean extracted-package qualification are still required before
any release or “all defects fixed” statement. The second original report is
tracked separately in `QA_LOOP_2_RECONCILIATION_V570.md`; neither ledger turns
the other ledger's historical receipts into current feature qualification.

Current isolated evidence: the assigned contract/reference/router selection
passed **149 tests, 1 warning in 92.76 seconds**; a second report-focused
scene/epistemic/quest/image/proposal/headless selection passed **67 tests, 1
warning in 106.57 seconds** on the pre-cleanup snapshot. The current
persisted-street/feature projection test passed with its file (**3 passed in
2.67 seconds**), and the per-item quantity file passed **2 tests in 1.08
seconds**. All used `scripts.package_v570._run_isolated` and imported
`world_engine` before pytest. They did not touch ambient user data or live
services. These counts do not imply a full suite or package pass.
