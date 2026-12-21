# PBEM ten-loop reconciliation

This is a bounded reconciliation of `world_engine_qa_loop_3_ten_loops_pbem_redesign.md` against the current source. The report exercised World Engine 5.6 / schema 27; this tree identifies itself as 5.7.0 / schema 29 with action contract `WE-ACTION-CONTRACT-1.1` ([app.py](../app.py), [engine.py](../world_engine/engine.py), [action_contracts.py](../world_engine/action_contracts.py#L26)). “Pass” below means the reported defect has direct current-source and focused-test evidence; it is not a release qualification or a claim about the entire suite.

| Loop | Status | Current 5.7 evidence and disposition |
|---|---|---|
| 1. Empty capability schemas | **Pass** | All 16 public capabilities, including `equipment.interact`, have strict executable models in one registry ([action_contracts.py](../world_engine/action_contracts.py#L479)); validation and generated JSON Schema share those adapters ([action_contracts.py](../world_engine/action_contracts.py#L533), [action_contracts.py](../world_engine/action_contracts.py#L557)). The canonical contract matrix pins the 1.1 version, catalog/schema identity, unknown-field rejection, and a valid payload for every advertised capability ([test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L90)). |
| 2. Reference-resolution inconsistency | **Pass** | The common preflight resolver dispatches player-visible equipment, movement, route, dialogue, economy, population, institutions, affordances, rules activities/targets/combats, combat lifecycle, and visual references through one safe unavailability envelope ([action_references.py](../world_engine/action_references.py#L586)). Rules, combat, and image scope have explicit missing/foreign/non-local controls ([test_public_target_references.py](../tests/test_public_target_references.py#L95), [test_public_target_references.py](../tests/test_public_target_references.py#L193), [test_public_target_references.py](../tests/test_public_target_references.py#L225)); route/economy/population distinctions are exercised together in `tests/test_pbem_contract_review.py`. |
| 3. Economy quantity semantics and feasibility | **Pass — per-item domain feasibility design** | The public schema accepts positive bounded numeric quantities because some goods are divisible. Item definitions may author `metadata.unit_increment`; every economy inventory write calls `validate_inventory_quantity_db()` in the existing transaction, which normalizes on-step floating-point quantities and rejects off-step discrete quantities ([economy.py](../world_engine/economy.py#L500), [item_constraints.py](../world_engine/item_constraints.py#L82)). Legacy items with no authored increment remain divisible rather than receiving an invented integer policy. Fractional and discrete boundary canaries are in [test_item_constraints.py](../tests/test_item_constraints.py#L31). Stock, funds, owner, locality, and idempotency remain provider feasibility/commit checks. |
| 4. Fabricated institution identifiers | **Pass — current-state authorization design** | Acceptance/teaching references are checked for campaign identity, current public/active status, locality, and enrollment ownership before execution ([action_references.py](../world_engine/action_references.py)). This closes the reported fabricated/foreign-ID bypass. Revision-bound opaque offer tokens were a broader recommendation; current-state database authorization plus commit-time recheck is the chosen safe contract. |
| 5. Contradictory `world.advance` maximum | **Pass for observable boundary; architectural cleanup remains** | The public explicit-wait limit is one shared constant, 1,440 minutes, used by schema, policy metadata, time planning, and PBEM enforcement ([action_time.py](../world_engine/action_time.py), [action_contracts.py](../world_engine/action_contracts.py), [pbem.py](../world_engine/pbem.py)). The old 43,200-versus-1,440 contradiction is obsolete; 1,440 inclusive is the current contract. PBEM still repeats type/range enforcement after canonical validation, so the report's stricter responsibility-separation target is not complete. |
| 6. Stale-revision diagnostics | **Pass** | A public mismatch raises typed `ACTION_REVISION_CONFLICT` at stage `revision` with field `expected_revision` ([turn_router.py:3230](../world_engine/turn_router.py#L3230)); focused tests assert the public envelope ([test_canonical_action_contracts.py:361](../tests/test_canonical_action_contracts.py#L361)). The response intentionally does not disclose server revision values; recovery is to re-observe. |
| 7. Dependency validation | **Pass — intentionally coarse public taxonomy** | Unknown/malformed dependency references use `DEPENDENCY_INVALID`; cycles use `DEPENDENCY_CYCLE`, both at the dependency stage. Execution distinguishes failed/missing-success prerequisites. This closes the report's generic `REQUEST_REJECTED` defect; the more granular proposed names are a vocabulary preference, not a correctness requirement. The shared envelope is covered by [test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L463). |
| 8. Caller-owned combat mechanics | **Pass** | The public activity schema accepts an authored activity ID, targets, optional combat/slot/center—but no caller-supplied advantage mode ([action_contracts.py:127](../world_engine/action_contracts.py#L127)). Legacy direct-mechanics capabilities are denied in favor of `rules.generic:resolve_activity` ([pbem.py:577](../world_engine/pbem.py#L577)); activity ownership, actor/target locality, and combat participation are resolved ([action_references.py:368](../world_engine/action_references.py#L368)). Public combat commits recheck save binding, locality, participants, lifecycle identity, and start-ID collisions in the write transaction ([engine.py:2260](../world_engine/engine.py#L2260), [engine.py:2302](../world_engine/engine.py#L2302), [test_public_combat_commit.py:54](../tests/test_public_combat_commit.py#L54)). Caller-chosen combat IDs remain, but no longer authorize overwrite or disclosure. |
| 9. Lifecycle/context inconsistencies | **Partial** | Several concrete defects are closed: committed play alone updates the bound save timestamp ([save_slots.py:459](../world_engine/save_slots.py#L459), [test_public_play_timestamp.py:9](../tests/test_public_play_timestamp.py#L9)); authoritative movement closes prior physical `located_in` periods while retaining coarse authored relations/history ([turn_router.py:1223](../world_engine/turn_router.py#L1223), [test_player_scene_cascades_review.py:140](../tests/test_player_scene_cascades_review.py#L140)); ordinary arrival prerequisites settle before projection ([test_player_scene_cascades_review.py:296](../tests/test_player_scene_cascades_review.py#L296)); local scene affordances, exits, visible services, and constructed buildings are projected without private metadata ([test_player_presentation_contract.py:126](../tests/test_player_presentation_contract.py#L126)); exact NPC HP/AC and internal affiliation are withheld ([test_player_epistemic_review.py:172](../tests/test_player_epistemic_review.py#L172)). Remaining gaps are listed below. |
| 10. Image weather and invented gear | **Pass** | Image weather is taken from the authoritative local environment projection rather than a global label, and inventory/equipment is read-only authoritative prompt context with an explicit no-invention instruction ([engine.py:5391](../world_engine/engine.py#L5391), [engine.py:5614](../world_engine/engine.py#L5614)). Focused tests verify gearless/equipped prompts and no mechanics/revision mutation ([test_player_presentation_contract.py:62](../tests/test_player_presentation_contract.py#L62)); public image requests are separately bound to the active save character and local scene ([test_public_image_scope.py:9](../tests/test_public_image_scope.py#L9)). |

## Ten-loop closure ledger

| Disposition | Loops | Count |
|---|---|---:|
| Closed reported defect | 1–8, 10 | 9 |
| Partly verified: archived-save case unverified; broader scope remains | 9 | 1 |

The one partial loop is not an undifferentiated PBEM-redesign blocker. Loop 9
groups several lifecycle/context observations: the concrete
timestamp, current-location, quest-freshness, scene, NPC-stat, population, and
arrival-observation defects have bounded repairs, while broader automatic
observation memory and the report's archived-save quest mismatch remain outside
the reproduced evidence.

## Functional closure versus PBEM responsibility purity

The **9/10 closure count is about the report's observable failures**, not a
claim that `PBEMPolicy` has become a literally authorization-only class. Current
PBEM deliberately calls the shared `validate_action()` and
`resolve_action_references()` so direct PBEM callers fail closed. The final
responsibility cleanup removes duplicate `world.advance` syntax/range checks
and delegates actor-derived modifiers/FPC preparation to `player_checks.py`,
which reads the existing RulesKernel profile. The existing check provider still
owns rolls and events; no second mechanics ledger or clock was introduced.

The internal legacy numeric preparation branch is retained in that adapter as a
behavior-preserving relocation. Public schema 1.1 rejects caller `modifier`
before the adapter can run. PBEM retains actor binding, target/locality access,
combat restrictions and anti-forgery; its wrapper invokes shared validators,
not an independent parameter schema. The focused final adapter/PBEM/time gate
passed 141 tests in 112.46 seconds. Source and extracted-package qualification
remain the final integration gate for this snapshot.

## Route-goal resolution finding

No remaining missing-reference bypass was found for `space.route`. The opaque references are `start.map_id` and `goal.map_id`; both must resolve to actor-visible maps during preflight ([action_references.py:51](../world_engine/action_references.py#L51)). A coordinate is a value inside that map, not an entity reference. Spatial maps are deliberately sparse: when no tile row is materialized, traversal uses the map's `default_walkable` value ([world_systems.py:278](../world_engine/world_systems.py#L278)). Therefore an in-bounds unmaterialized goal is valid. Out-of-bounds endpoints are rejected by the route provider before graph expansion ([world_systems.py:284](../world_engine/world_systems.py#L284)); the focused contract test distinguishes missing/wrong-campaign map IDs (preflight denial), valid sparse/budget/unreachable routes, and out-of-bounds provider rejection ([test_pbem_contract_review.py:442](../tests/test_pbem_contract_review.py#L442), [test_pbem_contract_review.py:476](../tests/test_pbem_contract_review.py#L476)).

## Remaining partial or unverified items

Revision-bound opaque institution tokens are explicitly unnecessary where
current-state authorization plus commit-time recheck is sufficient; their
absence is a deliberate design choice, not an open release defect. Dependency
execution likewise uses a deliberately coarse safe public taxonomy. Fractional
quantities remain supported for items without an authored increment; per-item
`unit_increment` is enforced transactionally where present. The bounded scene
detail projection now has a dedicated persisted-street/visible-feature/private-
canary regression.

- **Pass — economy units:** optional authored `unit_increment` distinguishes divisible and stepped items at domain feasibility/commit without globally forcing integer quantities.
- **Pass — quest backlog UX:** processing remains bounded to four batches. A separate actor-safe `quest_projection_freshness` object reports fresh/stale, backlog remaining, and bounded processing in context and public transport, including narrative enforce mode. Existing quest-list shapes are preserved. Recovery and future-event controls are in `test_player_scene_cascades_review.py`; `test_v430_confidentiality.py` checks the closed transport fields.
- **Pass — population observability defect:** public population is now qualitative under `WE-POPULATION-PUBLIC-2.0`; exact coefficients remain internal. `tests/test_qa_loop_2_repairs.py` carries numeric-key canaries.
- **Partial — observation-to-knowledge persistence:** actual arrivals transactionally record actor-private visited-location knowledge and discovery, with read/plan/replay/rollback canaries in `tests/test_arrival_observations.py`. Automatic facts for every visible entity, service, or landmark are not inferred merely from a context read.
- **Unverified — report-specific archived quest mismatch:** the report's particular old campaign relation/objective mismatch was not replayed. Current focused fixtures cover normal and bounded-backlog arrival behavior, not that archived save.
- **Pass for bounded place detail:** `tests/test_player_presentation_contract.py` now persists real generated local-map streets, projects only explicitly authored visible features, rejects private/hidden canaries, marks street rows non-authoritative for movement, and proves the read path does not mutate the database. Arbitrary interiors and local-path execution remain feature expansion.

## Focused reconciliation checks

The assigned contract/reference/router selection passed **149 tests, 1 warning
in 92.76 seconds** in the
repository's disposable-state harness after correcting schema-29/action-contract-
1.1 additive fixtures. It covers canonical schemas, the stale-catalog canary,
the shared error envelope, common references, PBEM boundaries, image provenance,
public PBEM HTTP routing, affordances, and generated-starter combat. The broader
report-specific scene/epistemic/quest/image/proposal/headless selection passed
**67 tests, 1 warning in 106.57 seconds** on the pre-cleanup snapshot. The
subsequently added persisted-street/feature projection test passed with its file
(**3 passed in 2.67 seconds**), and the per-item quantity boundary file passed
**2 tests in 1.08 seconds**. These runs imported `world_engine` before invoking
pytest and used `scripts.package_v570._run_isolated`; none used the ambient user
database or live services. The exact two larger pytest selectors passed to the
helper were:

```text
pytest -q tests/test_canonical_action_contracts.py tests/test_action_error_envelope.py tests/test_action_references.py tests/test_public_target_references.py tests/test_pbem_contract_review.py tests/test_qa_loop_2_repairs.py tests/test_v450_pbem.py tests/test_v560_affordance_review.py tests/test_generated_starter_combat.py
```

```text
pytest -q tests/test_action_proposals.py tests/test_public_capability_catalog.py tests/test_player_epistemic_review.py tests/test_player_scene_cascades_review.py tests/test_public_route_visibility_review.py tests/test_arrival_observations.py tests/test_public_owned_quests.py tests/test_generated_starter_baseline.py tests/test_player_presentation_contract.py tests/test_public_play_timestamp.py tests/test_public_movement_commit.py tests/test_public_rule_authority.py tests/test_public_combat_commit.py tests/test_public_image_scope.py tests/test_v560_headless_affordance.py
```

The outer command used `.venv\Scripts\python.exe`, imported `world_engine`, and
then called `_run_isolated([sys.executable, "-c", PYTEST_BOOTSTRAP_CODE,
json.dumps(args)], cwd=Path.cwd(), timeout=...)`.
