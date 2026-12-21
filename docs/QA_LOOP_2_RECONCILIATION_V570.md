# QA Loop 2 Reconciliation — World Engine 5.7.0

This ledger reconciles all 44 numbered sections of
`world_engine_qa_loop_2_new_issues_report.md` against the current 5.7 source.
The report was produced against 5.6/schema 27; current source is schema 29 with
action contract `WE-ACTION-CONTRACT-1.1` and 16 public capabilities.
`PASS` means the reported behavior is covered by current source and focused
regressions. `REPAIRED` means this review added the cited repair. `PARTIAL`
means a bounded capability exists but the report's broader recommendation is
not fully implemented. `INTENTIONAL` means the observed behavior is a current
fail-closed contract, not a defect. This document is an issue ledger, not a
release-qualification claim.

## Disposition summary

Of the 44 numbered report sections, **31 are closed/retained behaviors** (24
`PASS`, 5 `REPAIRED`, 2 `INTENTIONAL`), **10 remain partial**, and **3 are
roll-up/administrative sections** (42–44). The partial set is exactly 1, 6, 9,
26, 27, 28, 34, 35, 36, and 39. Several are broader design or presentation
recommendations rather than reproduced authority defects.

## 2026-09-05 current-source feature follow-up

This follow-up records implementation visible in current source after the
historical receipts below. The current pass behavior-qualified catalog-hash
rejection, bounded action proposals, the 1.1 equipment action-contract addition,
actor-scene action candidates, persisted street/visible-feature projection, and
current context capacity with mandatory equipment context. It is not a
full-suite or package qualification result.

- `ResolveTurnRequest.expected_catalog_hash` is now forwarded to the router,
  which compares it with the current public capabilities hash before schema,
  reference, PBEM, or provider work and raises typed
  `ACTION_CONTRACT_STALE` on mismatch
  ([app.py](../app.py#L664-L668),
  [turn_router.py](../world_engine/turn_router.py#L3473-L3481)). A focused
  canary proves mismatch rejection precedes action normalization and preserves
  database/RNG state ([test_canonical_action_contracts.py](../tests/test_canonical_action_contracts.py#L493)).
- The player scene has a bounded `WE-LOCAL-SCENE-1.0` detail projection over
  persisted local-map streets and explicitly authored visible location
  features. Its basis metadata distinguishes map/registry/authored description
  from observation or action authority
  ([scene_details.py](../world_engine/scene_details.py#L37-L106)).
- Action suggestions are returned through the existing public empty-intent
  `mode="plan"` flow as `action_proposals`; no new capability or
  `action.propose` endpoint exists. They cause no gameplay mutation, although
  the normal plan audit/turn record may persist. Candidate actions pass the
  canonical schema and reference resolver but are not authorization or execution
  ([turn_router.py](../world_engine/turn_router.py#L3653-L3694),
  [action_proposals.py](../world_engine/action_proposals.py#L129-L160));
  `tests/test_action_proposals.py` passed in the current isolated selection.
- The context compiler adds bounded controlled-character equipment
  operations/options and maintenance context, HOT only when requested and WARM
  otherwise ([turn_router.py](../world_engine/turn_router.py#L2606-L2639)). The
  sixteenth public contract, `equipment.interact`, now participates in the same
  1.1 canonical valid/invalid/actor-binding matrix. The capacity benchmark was
  regenerated against current router/action-time hashes; all five qualification
  booleans passed in 12.28 seconds
  ([receipt](../../deliverables/v570_qualification_06/context_capacity_current/receipt.json)).

| # | Reported issue | 5.7 disposition | Current evidence / remaining boundary |
|---:|---|---|---|
| 1 | Engine/schema hot-upgrade drift | PARTIAL — server negotiation qualified | Capability responses retain the semantic `catalog_hash`, schema version, and action-contract version. Caller-supplied `expected_catalog_hash` mismatch raises typed `ACTION_CONTRACT_STALE` before normalization/reference/PBEM/provider work and without database/RNG mutation; the current canary is in `tests/test_canonical_action_contracts.py`. The field remains optional and cannot force an already-running client to refresh its cached OpenAPI schema, so end-to-end client adoption remains outside the server-side closure. |
| 2 | Affordance execution without discovery | PASS | `AgencyKernel.public_snapshot_db` publishes local `available_affordances`; player-scene and desktop projections include the allowlisted rows. Covered by `tests/test_v560_affordance_review.py`, `tests/test_v560_headless_affordance.py`, and `tests/test_canonical_action_contracts.py`. |
| 3 | Inconsistent capability contract quality | PASS | All public capabilities use the canonical closed schemas in `world_engine/action_contracts.py`; schema/metadata parity and invalid-field rejection are covered by `tests/test_canonical_action_contracts.py` and `tests/test_pbem_contract_review.py`. |
| 4 | Hidden `rules.check` validation range | PASS | The public schema explicitly publishes the bounded DC and rejects out-of-range values with `ACTION_SCHEMA_INVALID`; covered by `tests/test_public_rule_authority.py`. |
| 5 | Legacy numeric check path public | PASS | Public aliases normalize through the canonical rules capability; caller-owned mechanical modifiers/advantage are schema-rejected and conditions are server-derived. Covered by `tests/test_public_rule_authority.py` and `tests/test_public_target_references.py`. |
| 6 | Standalone checks receive time costs | PARTIAL | `world_engine/action_time.py` makes the standalone check charge explicit and bounded. There is no parent-action time-ownership/inheritance model, so compound narration must avoid issuing a redundant standalone check. |
| 7 | Mixed plan aborts when one capability is forbidden | INTENTIONAL | Request admission is atomic and fail-closed: a forbidden capability prevents the mixed request from becoming an executable plan. No partial authorization is implied. |
| 8 | `continue_on_error` does not cover pre-router rejection | INTENTIONAL | `continue_on_error` applies to admitted execution steps, not to an invalid/forbidden request envelope. This preserves request-scope authorization. |
| 9 | Public conflated with observable | PARTIAL | Concrete NPC, route, population, institution, service, and event leaks now have actor-safe projections or reference gates. A universal epistemic type system for every public domain is not claimed. |
| 10 | Exact NPC combat stats public | PASS | `_public_npc_payload` removes HP, max HP, AC, and internal faction identity while a controlled character retains their own mechanics. Covered by `tests/test_player_epistemic_review.py`. |
| 11 | Raw population metrics public | REPAIRED | `PopulationKernel._public_location_snapshot` now emits explicit qualitative player-meta (`WE-POPULATION-PUBLIC-2.0`) for scale, capacity pressure, coefficients, labor, demographics, and services. Exact state remains available only through internal `snapshot_db`. Covered by `tests/test_qa_loop_2_repairs.py` and migrated `tests/test_v470_population.py`. |
| 12 | Fractional household counts public | REPAIRED | Public households now contain only qualitative model/scale labels; exact fractional household/person/unit aggregates remain internal. Numeric-key canaries are in `tests/test_qa_loop_2_repairs.py` and `tests/test_v470_population.py`. |
| 13 | Assigned quest missing from active projection | REPAIRED | A disposable public fixture reproduced active hero-owned quests disappearing when their region differed from the actor's region. `_public_actor_quest_context` now selects public active owned quests across regions, then local unowned quests, in a stable window capped at 50. Hidden/other-owned/completed/remote-unowned quests and their counts are excluded. Owned quests rank HOT; oversized journals remain subject to disclosed compiler omissions. `tests/test_public_owned_quests.py` covers the real public path, bounds, privacy and read-only gameplay state. |
| 14 | Stale actor location relation | PASS | Actor movement closes the prior physical `located_in` period, retains bounded history, and keeps the actor table authoritative. Covered by `tests/test_player_scene_cascades_review.py`. |
| 15 | Remote routes without knowledge gate | PASS | `world_engine/action_references.py` and `WorldSystemsKernel._viewer_route_maps_db` require actor-known/discovered maps and hide secret portals with generic availability errors. Covered by `tests/test_action_references.py`, `tests/test_player_epistemic_review.py`, and `tests/test_public_route_visibility_review.py`. |
| 16 | Canonical self-movement accepted | PASS | Same-location movement is a no-op with no time, event, or revision churn. Covered by `tests/test_player_scene_cascades_review.py` and public movement tests. |
| 17 | Population audit location metadata misleading | PASS | The public reference resolver supplies the controlled actor's local location and PBEM does not audit a stripped caller override as if it were accepted. Covered by the population public-turn assertions in `tests/test_v470_population.py`. |
| 18 | Apparently valid environment target rejected | PASS | The current discriminated target schema and reference resolver agree on supported target kinds; malformed or unavailable references receive typed safe errors. Covered by `tests/test_canonical_action_contracts.py` and `tests/test_public_target_references.py`. |
| 19 | Dialogue error code misleading | PASS | Dialogue has its own canonical `npc_id` schema and schema-stage errors identify the rejected field; unavailable/foreign NPCs collapse to the shared reference error. Covered by `tests/test_pbem_contract_review.py` and `tests/test_public_target_references.py`. |
| 20 | Market-wide quote advertised but rejected | PASS | `economy.quote` requires an item in both catalog and runtime schema; contract parity is covered by `tests/test_canonical_action_contracts.py`. |
| 21 | Capability action names under-specified | PASS | Action payloads are discriminated closed schemas with explicit required fields in `world_engine/action_contracts.py`; every advertised schema is exercised by canonical contract tests. |
| 22 | Institution metadata highlights drift | PASS | Institutions use the same canonical capability schema source as other domains; the catalog no longer has a separate richer contract tier. |
| 23 | Internal/write operations in public catalog | PASS | `TurnRouter.list_capabilities(public_only=True)` filters to the public-turn allowlist; public/internal catalog separation is covered by `tests/test_public_capability_catalog.py`. |
| 24 | Scene lacks affordances | PASS for bounded scene discovery | The mandatory actor-safe player scene contains local exits, buildings, visible services, available affordances, read-only/action-safe candidates, bounded persisted streets, and explicitly authored visible features with basis metadata. The current fixture proves private/hidden feature filtering, non-authoritative street movement flags, and a non-mutating read ([test_player_presentation_contract.py](../tests/test_player_presentation_contract.py)). It does not invent arbitrary doors, interiors, local path authority, or universal observation facts. |
| 25 | Context budget worsens with many capabilities | PASS (bounded measurement) | The current compiler is measured across three profiles and five budgets in `benchmarks/WORLD_ENGINE_V570_CONTEXT_CAPACITY.json`. This establishes bounded fit for the tested profiles, not unlimited context capacity or LLM quality. |
| 26 | Capability contracts repeated verbosely | PARTIAL | Contracts remain self-contained in context for stateless safety. The bounded compiler limits their cost; no new opaque token/reference protocol was introduced. |
| 27 | Narrative configuration displaces gameplay state | PARTIAL | Priority and budget controls are explicit and capacity-tested, but extreme multi-capability requests can still omit lower-priority material. Current source adds bounded actor-owned equipment operations/options and maintenance context as HOT when requested and WARM otherwise ([turn_router.py](../world_engine/turn_router.py#L2606-L2639)); the regenerated current benchmark passed all five capacity/determinism/accounting/confidentiality/canary gates. Omission metadata remains the supported boundary. |
| 28 | Empty rules state receives high priority | PARTIAL | Rules state is mandatory only when relevant rules/combat capabilities are requested, but its HOT priority can still reserve space when the projected payload is small. No independent defect was reproduced in the focused scope. |
| 29 | Image deduplication works | PASS | Unchanged completed scene/context pairs still return `already_generated_for_scene_key`; retained in `tests/test_engine.py` and `tests/test_qa_loop_2_repairs.py`. |
| 30 | Image deduplication preserves stale context | REPAIRED | `WorldEngine.build_image_cue` fingerprints presentation-critical context (local weather, qualitative time of day, visible actors, scene/visual state, equipment, references, and cue provenance). A changed digest returns `authoritative_visual_context_changed` and a deterministic derivative key, retaining the accepted old artifact. Covered by `tests/test_qa_loop_2_repairs.py`. |
| 31 | Stored images lack runtime provenance | REPAIRED | Image visual context now records engine version, schema version, visual-cue version, completeness, and digest. Nonempty legacy contexts are re-fingerprinted; contextless legacy accepted art remains preserved rather than guessed or overwritten. Caller-supplied provenance is overwritten by the engine. |
| 32 | NPC faction ID exposed | PASS | Public NPC payloads omit the internal faction identifier; no affiliation is asserted without an actor-safe knowledge basis. Covered by `tests/test_player_epistemic_review.py`. |
| 33 | Direct observation absent from player knowledge | PASS for arrivals | `world_engine/observations.py` transactionally records an arriving character's private `visited_location` fact/belief and no fact for other actors. Reads, plans, no-ops, and replays do not create observations. Covered by `tests/test_arrival_observations.py`. Broader automatic inference from merely reading context is intentionally absent. |
| 34 | No explicit map discovery state | PARTIAL | Actual arrivals now persist `spatial_discoveries` with `basis=visited`, and route authorization consumes that table. Current public map rows do not expose a per-location `known_to_player/rumored` label, so explicit presentation provenance remains narrower than the report recommendation. |
| 35 | Public data contains internal IDs | PARTIAL / BY DESIGN | Capability-bound IDs remain in tool context so callers can make exact authorized requests; known confidentiality-sensitive IDs are stripped. A separate ID-free narration packet is not implemented. |
| 36 | Dedicated QA/developer mode needed | PARTIAL | Plan/context-only modes already support no-gameplay-mutation inspection (ordinary audit/turn records may persist), and current source returns bounded `action_proposals` for empty-intent public plan requests ([turn_router.py](../world_engine/turn_router.py#L3653-L3694)); `tests/test_action_proposals.py` passed in the current isolated run. No unrestricted NLP, public developer endpoint, or separate opaque validation subsystem was added. |
| 37 | Automated contract-diff test | PASS | `tests/test_canonical_action_contracts.py`, `tests/test_public_capability_catalog.py`, and release-package tests enforce catalog/schema parity and detect drift. |
| 38 | Context consistency test | PASS (distributed) | Focused consistency regressions cover weather, actor location/history, quest freshness, market/population locality, scene presentation, and reference visibility. They are distributed by domain rather than one monolithic test. |
| 39 | Epistemic consistency test | PARTIAL | NPC mechanics, routes, population coefficients, services, events, observations, and reference targets have concrete negative-canary tests. A universal epistemic-class matrix for every domain is not claimed. |
| 40 | Affordance regression suite | PASS | Discovery, schema, locality, execution, replay, confidentiality, and headless behavior are covered by `tests/test_v560_affordance_review.py`, `tests/test_v560_headless_affordance.py`, and agency integration tests. |
| 41 | Version-migration regression suite | PASS | Old-save resume and release identity/schema migration are exercised by `scripts/qualify_v570_old_save.py` and v5.6/v5.7 release-package tests. This ledger does not itself claim the final archive gate. |
| 42 | Priority recommendations | TRACKED | Contract normalization, local reference resolution, actor-safe scene discovery, population translation, route gating, location history, image invalidation/provenance, arrival observations, expected-catalog negotiation, descriptive persisted scene details, plan-mode proposals, and equipment context are present in current source as bounded above. Compound time ownership, compact contract references, arbitrary NLP/local traversal, and universal epistemic typing remain explicit boundaries. Each dated addition has current focused evidence above; final whole-suite and extracted-package qualification remain separate gates. |
| 43 | What passed in the original loop | RETAINED / UPDATED | Image exact-match dedup, unknown-affordance rejection, institutions reads, local population inspection, self-route handling, and item quote behavior remain covered. Remote route reads are now knowledge-gated rather than broadly accepted. |
| 44 | Final diagnosis | UPDATED | The 5.6 schema-drift diagnosis no longer describes the canonical 5.7 public contract, and current source now includes explicit expected-hash negotiation. Remaining risks are narrower: behavior/package qualification of the dated additions, compound time ownership, context compactness, arbitrary NLP/interior traversal, and incomplete universal epistemic labeling. |

## Focused evidence from this reconciliation

- Before repair, a disposable local database reproduced exact population,
  capacity, coefficient, cohort, household, labor, and service values in the
  public projection.
- Before repair, changing authoritative local weather from clear to rain while
  retaining a scene key still returned `already_generated_for_scene_key` and
  the stored clear-weather context.
- After repair, the focused image/presentation selection passed 53 tests in
  26.45 seconds. The new repair file passed 3 tests in 1.56 seconds.
- After correcting one qualitative-band fixture, the final exact selection of
  all 11 changed public-population nodes passed in 6.11 seconds.
- Desktop/headless consumers only serialize or allowlist the top-level
  population projection; no UI arithmetic or field-specific rendering depends
  on the retired exact coefficients.

No full-suite or package result is asserted here.

Current isolated evidence adds two reproducible selections: **149 passed, 1
warning in 92.76 seconds** for
the assigned canonical-contract/shared-error/reference/PBEM/router/affordance/
starter matrix, and **67 passed, 1 warning in 106.57 seconds** for the broader
proposal/catalog/scene/epistemic/route/arrival/quest/image/movement/combat/
headless matrix on the pre-cleanup snapshot. The subsequently added
persisted-street/feature projection test passed with its file (**3 passed in
2.67 seconds**), and `tests/test_item_constraints.py` passed **2 tests in 1.08
seconds** for on-step normalization, off-step rejection, and divisible legacy
items. All were run through `scripts.package_v570._run_isolated` with an
explicit `import world_engine` before pytest; ambient user databases and live
services were not used. These focused counts do not constitute a full
source-suite or extracted-package result.
