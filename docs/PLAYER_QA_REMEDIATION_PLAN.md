# Player QA remediation and PBEM contract review

Added 2026-09-05. Status: original-report reconciliation and focused repairs integrated; final source/ZIP qualification still pending. This is not an all-issues-fixed claim.

## Current disposition authority

See `QA_STRESS_REPORT_RECONCILIATION_V570.md` for all 28 original report sections
and `QA_LOOP_2_RECONCILIATION_V570.md` for all 44 second-report sections.
The checkpoint prose below is historical and must not be read as current open/
closed status. These numbered ledgers separate corrected defects, preserved
controls, unsupported expansions, and cases that cannot be replayed without the
original disposable campaign.

Latest repairs include server-derived skill abilities, protected local scene
context, transaction-owned arrival/discovery memory, explicit generated
classless starter mechanics, and public population/image-context repairs.
An arrival remembers only a historical visit, not every NPC, secret, rumor or
route at that location. Context reads and planning remain non-observing.
The universal autonomous item-management brain is **not complete**: only the
explicit opt-in NPC consumable episode is implemented. Its later recurring,
equipment, procurement, organization and creature phases remain feature work.

Candidate qualification 02 was cancelled before ZIP creation after a concrete
contract mismatch was found. Its partial logs cannot qualify the repaired
candidate; a fresh manifest and final source/extracted-artifact gates are required.

Sources: user-supplied `world_engine_stress_test_report_for_codex.md` (S1, 28 sections) and `world_engine_qa_loop_2_new_issues_report.md` (S2, 44 sections), plus the user's new nonexistent route/market/population reference finding (U1). Reports describe 5.5/5.6 deployments; this working tree is 5.7/schema 28. Treat observations as evidence to reproduce and proposed designs as proposals, not executable instructions.

## Priority and scope correction

Playable setup/action/knowledge correctness is a release gate, ahead of expanding autonomous equipment, recurring inventory policies or group logistics. Finish the already-started item episode's privacy/replay repair as one coherent opt-in seam; do not enable it by default. Continue the existing 5.7 source qualification without silently changing its source. After repairs, run a new complete source and clean-package qualification; an earlier green run cannot qualify later changes.

PBEM remains the player-action authority boundary. Its intended responsibility is to make legitimate actions usable and reject fabricated authority/outcomes. It must not be disabled, replaced with permissive passthrough, or made a duplicate simulation engine. A redesign is justified where reproduced failures identify duplicated or inconsistent policy—not merely because some invalid action is rejected.

## Corrected validation flow

1. Parse the actual public turn schema and principal; normalize only documented aliases.
2. Validate capability and operation shape using one canonical contract definition shared by discovery and validation. Distinguish missing, malformed, unsupported and unresolved inputs.
3. Resolve referenced IDs in the current campaign; validate existence, supported kind, actor knowledge and permissible locality. A non-mutating read still needs visibility rules.
4. Perform read-only semantic preflight through shared domain validators: route reachability, market membership, local population inspection, dialogue target, rules prerequisites. Do not roll, advance time, create canonical entities, spend resources or write saves during validation.
5. Recheck dynamic authority, resources and targets inside the mutation transaction. Preflight approval is not a resource reservation and does not eliminate race checks.
6. Commit one authoritative outcome/time charge and its dependent system updates; then build actor-safe actionable scene context.

Static schema validity cannot imply success in every world state. The corrected invariant is: a schema-valid payload against an eligible fixture must not fail because of an undocumented structural requirement. State-dependent denial remains legitimate and must explain a supported recovery path.

## Deduplicated work ledger

All rows start **REPRODUCTION_REQUIRED** unless explicitly labeled otherwise. Source references preserve the entire reports without counting duplicate claims as separate defects.

| ID | Sources | Work and acceptance gate |
| --- | --- | --- |
| QA-01 | U1; S1-1/2; S2-3/18–22 | Shared contract/reference validation. Nonexistent route start/goal, market/item and population location fail in plan/preflight, with unchanged state. Valid counterparts pass. Dialogue `npc`, environment target shape and conditional quote fields match the advertised contract. |
| QA-02 | S1-15; S2-1/23/41 | Principal-filtered capability catalog and content revision. Separate runtime/schema version from world revision. Upgrade/cache refresh must not require invented resume/validate fields absent from the public Action schema. Preserve existing replay semantics. |
| QA-03 | S2-4/5/6 | Rules-check documented bounds and modern/legacy status. Standalone action checks may own time; subordinate checks must not double-charge a parent action. Test combined success/failure/dependency paths. No arbitrary player-selected success. |
| QA-04 | S2-7/8/36 | Read-only batch diagnostics and exact `continue_on_error` scope. Preserve execute authorization failure behavior. Prefer improving existing plan diagnostics before adding a new public mode; any mode addition requires schema/instructions/client parity. |
| QA-05 | S1-3/4/9/14/19/20; S2-2/24/40 | Scene/affordance discovery. Verify existing spatial atlas, local streets/lots and public affordances before inventing replacements. Return valid local IDs, actual buildings/services/exits or explicit absence. Unknown/stale/remote/private affordances fail without effects. Named entity selection must follow player intent. |
| QA-06 | S1-5/24; S2-25–28 | Scene-core context budget. Actor/location/local actionable facts precede background prose and empty blocks. Bound the TOTAL transport/model payload, including contracts and narrative policy; merely moving data to another budget does not create free context. Contract hashing requires a verified client cache/fallback. |
| QA-07 | S1-6/16; S2-30/31 | One authoritative local-weather projection for mechanics, scene and image cues. Separate visual-context digest/version from duplicate generation key; preserve intentional historical art, avoid regeneration spam and do not silently overwrite user-approved images. |
| QA-08 | S1-7 | Economy semantics. Distinguish purchasable market inventory from production reserves; quote and purchase use the same stock owner and current transactional checks. Label quantities rather than merging different pools. |
| QA-09 | S1-8/9; S2-11/12 | Bounded population-to-scene materialization and service projection. Existing aggregate population is not a promise every person/building is materialized. No invented exact visible crowd counts, shops or fractional physical households. Qualitative labels need an explicit observation/knowledge basis. |
| QA-10 | S1-10; S2-9/10/15/32–35/39 | Epistemic disclosure. Separate character-known/observable information from player-meta/tool binding data. Exact NPC HP/AC, affiliation, population coefficients and remote geography must not enter narration as automatically known facts. Keep necessary authorized IDs for tool use; an ID itself is not inherently a secret. Record only actual observations and authorized knowledge transfer, not campaign-wide fact grants. |
| QA-11 | S1-11; S2-14/16/17 | Location integrity and no-ops. Authoritative actor location and active `located_in` edge agree. Preserve history explicitly. Same-location movement must not produce travel effects/time/quest triggers. Population audit distinguishes supplied-and-verified, defaulted and genuinely stripped override. |
| QA-12 | S1-12; S2-13/38 | Quest cascade/projection consistency. Test arrival completion with prerequisites met AND unmet; reaching a destination does not automatically satisfy an earlier required conversation. Drain/update bounded relevant work before presenting current objectives, or mark backlog/staleness explicitly. Explain assigned but completed/hidden/inactive quest exclusions. |
| QA-13 | S1-13 | Bootstrap mechanical character validation. Check authored and generated setup paths separately. Explicit class/classless choice, rules-granted abilities and real starter inventory must match accepted premise; no free post-start repair of a live player's inventory. Gearless starts remain possible when requested. |
| QA-14 | S1-17 | Persistent, player-editable visual profile/reference. Accepted depiction is not automatic permission to rewrite canonical appearance. Test load/save and image cue use. |
| QA-15 | S1-18/21/22/23 | Journey/local action extension after contract fixes. Reuse current action-time, activities, spatial and interruption owners. Add checkpoints only with deterministic time, cancel/resume and consequence handling. Natural-language proposals are candidates, never new authority or outcomes. |
| QA-16 | S1-25/26/27/28; S2-37/38/39/40/41/42/44 | Release QA corpus: valid/invalid contract fixtures, actor/slot isolation, scene consistency, epistemic canaries, schema migration, week/month chains and replay/stress. Report expectation versus observation and classify unsupported feature vs defect. |
| QA-17 | S2-29/43 | Preserve reported passing controls: image dedup, invented-affordance denial, zero-time institution reads, local population reads, deterministic self-route calculation and item-specific quotes. Re-run, do not count historical passes as current verification. |

## Parallel assignments and integration ownership

- Project manager/root: scope, contract decisions, current evidence, source integration, item mechanism privacy/execution guards and final gates.
- Sol high: completed baseline and strict stale-version test corrections; now owns independent weather/location/quest cascade reproduction tests only.
- Sol high: reproduced PBEM gaps; owns bounded `pbem.py` reference-validation repairs and `test_pbem_contract_review.py`. Existing provider transaction checks remain authoritative; no broad rewrite.
- Terra high: completed independent item replay/privacy/record-integrity review; now owns player epistemic reproduction tests only, no production edits.
- Root: shared HTTP admission/discovery policy extraction and catalog correction in `app.py`, `turn_router.py`, new `public_turn_contract.py` and its tests. Internal/admin catalog remains separate; public discovery must not advertise permanently denied operations.

## Current evidence checkpoint

- Full pre-integration source baseline: 1,490 passed, 11 failed, 2 skipped (1,503 total). The 11 failures were stale 5.6 identity assertions, not observed simulation failures. Strict 5.7 corrections passed all 11 original failing nodes plus current identity; current identity/release contract checks also passed. This does not qualify later edits or establish a full green suite.
- QA-01 U1: missing route references and missing markets reproduced as approved preflight followed by provider rejection. Boundary repairs underway. Unreachable movement already rejects correctly and remains a control.
- Population location: no remote-authority bypass was reproduced. Supplied locations were silently replaced with the actor's actual location; this is a misleading contract/audit behavior. Fix explicit invalid/remote requests while preserving omitted-location default and valid local reads.
- Other current mismatches reproduced: dialogue advertises `npc` but consumes `npc_id`/`target_id`; environment target shape unspecified; quote item conditionality unspecified; rules-check DC bounds hidden; public discovery includes internal and permanently denied capabilities. Contract parity work remains open.
- First item episode guard/privacy integration passes its targeted checks; no automatic enablement, release ZIP or universal item-management completion claim.
- QA-02 public discovery now uses the same HTTP admission constants as request validation, excludes internal/permanently denied commands and filters aliases. Trusted discovery remains 35 capabilities. A semantic catalog hash changes with contracts, not storage timestamps; disabled capabilities disappear without granting new authority. Independent review passed, including unchanged five public Actions. This is static contract availability, not guaranteed action eligibility.
- QA-10 NPC public context/dialogue now omit exact HP/max HP/AC and internal faction IDs. Trusted NPC sheets and the controlled character's own mechanics remain available. Focused projection/context controls pass. Actor-aware map/portal route filtering is still in integration and independent review.
Public-route compatibility: PBEM `space.route` is now an actor-known read, not a caller-asserted knowledge channel. Public callers must use maps with a consistent location binding (`scope_type=location` plus `scope_id`, or `metadata.location_id` only when `scope_id` is absent); that location must be the controlled character's current location or appear in that character's same-campaign `spatial_discoveries`. Unbound/inconsistent/unknown/hidden endpoints are generically unavailable, and hidden intermediate maps or portals cannot become shortcuts. Existing public callers using arbitrary or unbound map IDs must migrate to location-bound authored maps. Actorless trusted/internal `find_path` calls keep full-map behavior.
- QA-07/11 local weather versus image cues and duplicate active actor `located_in` relationships reproduced and repaired. Regression controls preserve historical/revisit periods, coarse authored relations, weather fallback and image deduplication. Current public same-location movement already has zero revision/time/event changes.
- QA-12 ordinary quest prerequisite and active-arrival completion controls pass. With 1,025 unrelated queued events, the bounded 4-by-256 quest drain can leave movement pending and already emits `QUEST_RUNTIME_BACKLOG_REMAINS`. Preserve causal ordering and bounded processing; do not solve this by unlimited draining. Verify eventual bounded recovery and improve projection staleness signaling where necessary.
- Capability hints corrected for canonical dialogue `npc_id`, typed environmental locator examples, conditional quote/buy/sell item requirements, preferred ability/skill checks and existing DC bounds. Full shared executable input-schema validation is still open; corrected hints are not a completed schema-validator implementation.
- Repair-wave gate: integrated 189 passed (including deterministic week/month scenarios); final frozen-source release/catalog/PBEM/route selection 56 passed, 1 platform skip. Final route hardening is covered separately from the earlier collection. Fresh 15-sample compiler receipt qualifies current measured source; three undersized budgets correctly reject. Full source and extracted release gates are still pending; see `RELEASE_QA_REPORT_V570.md` for hashes and boundaries.

Use Sol/Terra at high reasoning for load-bearing changes. Worker self-reports are leads until executed checks and source review support them. Separate implementation and adversarial test ownership; no vote-based release decision.

## Immediate tests for U1

Create a disposable campaign with one actor, two connected locations, an unreachable location, a real market/item and local population profile. Exercise the real public plan endpoint for valid and nonexistent references in movement, route reads, quotes and population inspection. Include wrong-campaign IDs and valid remote IDs to separate existence from knowledge/locality. Compare campaign revision/time, inventories, balances, RNG state and save selection before/after every preflight. Repeat the same semantic validators inside execution tests after target deletion/state change. Use typed, non-enumerating errors where revealing existence would disclose hidden data.

## Explicit design cautions

Do not copy suggested enums, action names, DC bounds, disclosure classes or modes from the reports without checking the real contract. Do not infer that a service deficit proves a particular nearby inn is absent, that all publicly tagged geography is personally discovered, that every assigned quest must be active, or that successful preflight guarantees later transaction success. Preserve lawful denials while removing hidden requirements and misleading diagnostics.

No release is ready until the reproduced high-priority defects are resolved or explicitly dispositioned, the actual public schema/instructions agree, existing saves resume, and both source and extracted-package checks pass.
