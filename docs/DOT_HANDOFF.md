# World Engine | Handoff for Dot and Codex

## Resumed December 21 · 2.27

C4 checked off in the master. C5 food and project evidence now recorded there. Resume at C5 knowledge and aggregate pending work, including the individual creature budget. The 258-operation run supersedes the old runtime index. No live desktop qualification. The pause below was superseded by Tom.

## Historical PAUSE · December 21, 2026 · C4 and action contract 2.27

Tom paused work to conserve usage. Do not start workers, checks or recurring work until he asks. This section supersedes the older starting points below. Use [the single master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c4--give-eligible-actors-a-shared-way-to-decide-and-act) for scope.

**Preserve the workspace.** The live work is in `C:/Users/tombl/Documents/Codex/2026-08-30/we-a/work/World-Engine`, branch `claude/v5.1.0-pywebview-ui-adaptation`. HEAD and the checked Librarian catalog are `542963cb10494e1694af03861b35594365df84a4`, snapshot `sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`. The catalog omits the uncommitted implementation. Preserve untracked files and existing edits. A Git-only clone will lack this work. No release, deployment or live client qualification.

### Evidence from the last two days

- C1 on 2.26 covered 257 operations in 35 families. See [authority, references, replays and harvest race correction](C1_ENGINE_EVIDENCE.md). The earlier 205 were already reachable on scripted desktop fixtures.
- C2 on 2.26 recorded 257 searchable desktop actions, unchanged previews, safe retries, stale refusal and refresh, plus 23 alternate requests. [Scripted review](c2_226_dec21/review.json). Keep the live client, illustration delivery and related master checks open.
- C3 on 2.26 completed the generation checks for normal, opt-in, unsupported and earlier saves. Work included final map routing, reachable work, stock, providers, origin rehearsal, generated combat and building and occupying a home. [Generation evidence](C3_SETTING_REQUIREMENTS.md) and [104 passed, 0 skipped across 53 files](c3_final_operations_226.json). These earlier receipts do not qualify contract 2.27.
- The numbered ledger now records 110 verified, 41 partial, 7 missing. Row 154 moved to partial. Keep the full generated lifetime, migration and continuity work open under 154 and C7.

### C4 implemented locally, pending final reconciliation

- Sol worked on `agency.py`, `agency_decisions.py` and [the decision matrix](C4_DECISION_MATRIX.md). Seven focused cases covered no-order hunger and thirst, inaction, stale supply, incapacitation, interruption, review fairness and two different accepted narration outputs with the same outcome. The changed-location risk test injected arrival, so keep it distinct from actual route completion.
- Civic work in `civic_decisions.py`, `settlement_planning.py`, `politics.py` and `civilization.py` covered service demand, operator authority, realistic labor, funds, materials and release on interruption. 15 focused cases passed. Check the existing defaults fixture seed correction in `tests/test_civilization_defaults_review.py`.
- Creature work in `world_engine/creature_{setup,body,policy,habitat,social,access}.py` uses profiles for player and independent actors. See `engine.py`, `simulation.py`, `wildlife_ecology.py`, `authoring.py`, `procedural.py`, `item_defaults.py`, `generated_opportunities.py`, `political_succession.py` and `player_knowledge.py`. The policy cases include pressure controls, trails, rank, territory, care, offspring, injury, shortened life stages and death. 47 policy cases passed before subsequent route hardening. 21 targeted travel checks and four knowledge checks including NPC updates passed in separate runs. Recount on final source.
- Public entry is `player.wilderness.interact` with `action=creature` and an offered `behavior`. See `app.py`, `turn_router.py`, `action_proposals.py`, `legacy_life_action_providers.py`, `player_wilderness.py`, `standalone_player.py`, `standalone_receipts.py` and `standalone_window.py`. Four desktop session cases passed including dog forage, observer deer, custom marsh bird, explicit delegation and revocation. Four isolated HTTP preset checks passed including resume, plan, refusal and replay. Watch alone never delegates. A real ChatGPT desktop session remains deferred.
- Templates, instructions, source manifest and automation now target 2.27. `../../artifacts/c4pre.log` records an audit with no ledger errors or version drift. The live index and matrix cover 258 operations in 35 families. This is a source inventory. The previous 257-operation runtime receipt remains historical. The combined contract regression job was stopped at Tom's pause with no final result. No worker is assigned further implementation.

### Resume only on request

1. Inspect dirty files, HEAD, Librarian binding and workers first. Use disposable data only. Read the exact C4 rows and the matrix. Check the profile guard across all controllers, actor permissions, observer interactions and real movement, normal NPC and ecology exclusions, and species-specific access. Do not infer every possible creature biology from four presets and a custom profile.
2. Use the repository virtual environment with the existing local MCP dependencies under `../../artifacts/we_mcp_1217`. Run `scripts/development_workflow.py --refresh-index --audit --row 154`, then the isolated `c4-decisions` group in `docs/checklist_automation.json`. It includes the seven C4 test files. Repeat the interrupted index, coverage, witness, turn controls, provider, registry, discovery, canonical contracts and workflow regressions. Check Watch, generated starts, migration and other affected cases. Keep the Starlette test client deprecation separate.
3. Reconcile the nine C4 checks individually with final evidence. Only the prior Watch check is marked in the master at pause. Review any unmet scope before closing C4. Freeze sources and checklist for the fingerprinted operation run. The existing command is `benchmarks/checklist_flow.py --group operation-recheck-226-1 --group operation-recheck-226-2 --workers 3 --batch-size 6 --run --require-all`. Group two now includes the real desktop creature selector. Preserve the 2.26 receipts. Publish updated runtime evidence only after clean collection. Continue with C5 after C4, then C6 and C7. No live services, player saves or credentials were used for these checks.

## Historical notes through contract 2.26

**Current status and work queue** · [Unified master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md)

**Contract 2.26 desktop follow-up.** Start with the [desktop replay](DESKTOP_ACCESS_226.md), [operation examples](DESKTOP_OPERATION_TRACE_226.md), [controller evidence](C1_ENGINE_EVIDENCE.md) and [generated prerequisites](C3_SETTING_REQUIREMENTS.md). The former 205 router-only IDs are an earlier sample. Do not create 205 new providers. Existing desktop choices reached all 257 operation IDs on disposable fixtures. Check the 23 alternate presets and the incomplete authority and knowledge fields first. Test the connected client and illustration delivery separately using an isolated profile. The source checkout contains uncommitted work beyond Librarian's 542963cb catalog. Do not describe this as a verified package.

## Current starting point

Open [the system plan review](SYSTEM_PLAN_CROSSWALK.md), [the generated player index](DOT_CHECKLIST_INDEX.md) and [the 2.23 milestone](LIVING_WORLD_223.md). Check the working source and last matching automation report. The material below records the earlier migration. Its counts and version instructions apply only to that snapshot.

## Historical migration record

17 December 2026 · Development source recovery and design review · No release qualification

## Start here

Use the recovered 5.7 working files as the engine baseline. Port the December Desktop connector and retain Harbor as a small example. Keep the original archives and existing saves separate. The player should pick a save or ask ChatGPT for a new world and character, speak naturally, and see the consequences in prose with nearby places and useful actions below. The engine owns what happened. A return visit should reflect both continuity and real changes.

**Brief for Dot**

> Inspect the attached source at app.py, world_engine/action_contracts.py and world_engine/engine.py. Confirm the three markers 5.7.0, WE-ACTION-CONTRACT-2.15 and SCHEMA_VERSION = 32. Compare Desktop Candidate's desktop_session.py, stdio_server.py and console.py against this handoff. Report what the current candidate already supports and identify the first mismatch for one player choosing a save and walking to a known location. Keep get_state and stage_turn free of gameplay writes. Keep approval local. Bind each receipt to the selected character, campaign and reviewed request. Do not use the trusted operator MCP as the player interface. Read DOT_ANALYSIS.md before changing the game logic. Preserve unresolved checklist rows.

The current request covers analysis and transfer. The earlier pause on automated work and tests still applies. No test runs, compilation, simulations, browser sessions, service changes, deployment, publication or save migration were performed for this handoff. Historical documents contain earlier work orders and old launch instructions. Use them as evidence.

## Locate the real files

- Windows checkout — `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine`. Use this nested folder. Older copies exist beside it and under deliverables. In the source ZIP the root contains app.py.
- Branch `claude/v5.1.0-pywebview-ui-adaptation`, base `542963cb10494e1694af03861b35594365df84a4`. Local Git recorded 15 commits ahead of its cached upstream. Before these notes, 85 tracked files were modified and 937 files were untracked with directories expanded, including generated QA data. A checkout of HEAD alone loses work. Preserve the untracked Python modules, docs, scripts and tests. Never stage the whole directory blindly.
- The [September Git handoff](https://github.com/Kitahl/World-Engine/blob/54bafe2af4aae38fa854ca0e679d7542810ab858/docs/HANDOFF_NEXT_ACCOUNT_2026_09_17.md) is a recovery note. The local source resolves the December audit's missing-file problem. It includes the eight MAJOR implementation notes plus the last three implementation notes. Earlier 5.7 ZIPs exist in the local deliverables tree, including the September 13 interiors build. They predate the last work.
- The companion archive is a selected development source snapshot. Use the included DOT_SOURCE_FILES.txt to see the paths. It includes all 115 Python files under world_engine, root Python modules, UI source, dependency lists, tests, scripts, design notes and historical evidence. It excludes databases, local environment files, caches, the Windows SQLite DLL, machine-specific permanent endpoint schema, most generated reports and Git history. It does not contain the December Library kits. Restore the original vendor file from the checkout for Windows packaging per world_engine/sqlite_runtime.py. Do not run release tooling against this subset as if it were a complete installation.

## What Dot's December work adds

I read the two linked tasks, including build commands and reports. The links below require the owner's access. This handoff does not independently certify the Library files.

| Source | Reuse | Limit |
|---|---|---|
| [Replacement build](codex://threads/6b241a9a-b008-83e8-b9e5-45fb2fd591af?hostId=durable) · [Local Handoff 1.0.0](https://chatgpt.com/library?file_id=libfile_17b5b92d5cf481918b4fc9fdfd4f98fa&account_id=personal) · [Migration plan](https://chatgpt.com/library?file_id=libfile_c7f34d5ec4288191ae70d51e6992eab0&account_id=personal) | world_engine_local.py, manual JSON proposal, review and receipt | 4.6.0 core. Demo assumes a fixed campaign and limited verbs. |
| [Desktop Candidate 0.1.0](https://chatgpt.com/library?file_id=libfile_c0884f69e3108191883e4db127425622&account_id=personal) · [Setup](https://chatgpt.com/library?file_id=libfile_8fdfe57bef70819197a9544ee558f4d8&account_id=personal) | plugins/world-engine-desktop/stdio_server.py, desktop_session.py and local console approval. Three tools named get_state, stage_turn and get_receipt. | The recorded staging schema admits move and check with at most three parameter fields. The build reports Linux stdio success. Native Windows, recipient access and live Desktop remain open. |
| [Harbor Starter 1.1.0](https://chatgpt.com/library?file_id=libfile_9a2490e4a01c81918311833af16ebe23&account_id=personal) | harbor_play.py, guided movement, signal check, return and report. Keep this as a reproducible tutorial. | Reported Linux success at revision 8 applies to the original demo. A port can start at a different revision. Compare changes and receipts instead. |
| [Astra audit](codex://threads/6b2441dd-62e0-83ea-bdb6-ef495fd0518a?hostId=durable) · [Recovered plan](https://chatgpt.com/library?file_id=libfile_78c861485ecc8191a9c8f1bc7ae39225&account_id=personal) | Original design references, historical QA and viewpoint continuity goals | Those earlier searches could not see this local working tree. No complete October/November master plan established. |

## First integration in order

1. **Separate the client from storage.** Keep Desktop's three tool names, console and manual fallback. Retain its demo in a separate location. Introduce an injected player service shared with the HTTP controller. The existing app.py:66–72 and mcp_server.py:22–28 initialize storage on import. Avoid importing either into a read-only helper against the player's default path. Keep the native database format and existing schema owner. Do not transplant 4.6 tables or use a live save to discover compatibility.
2. **Bind the session locally.** Use world_engine/save_slots.py:350–396 to list and read the active slot. At explicit selection, follow app.py:2237–2311 and 2916–2939. For a new world, use new_game then bootstrap with the returned campaign_id and save_slot_id plus campaign_setup. Omit actor fields and intents. For an existing save use resume, honor needs_bootstrap vs ready and use the returned actor and next_request. Missing or occupied saves require a visible choice. Do not auto-create default. Keep selection, creation and approval in the local UI, outside model control.
3. **Make get_state a true read.** Build a projection from the bound player, scene, visible exits, time, revision and available actions. Reuse world_engine/public_projection.py, player_discovery.py and the existing action proposal logic. See app.py:2199 for the different opening request during combat. Calling resume on every read can select a slot and update last_played_at. Even an execute/options request can leave a turn record. Separate the safe read from both operations.
4. **Replace the demo verb list.** The public contract combines explicit capabilities in world_engine/public_turn_contract.py with 19 descriptors at public_action_providers.py:789–809. Retrieve capabilities and catalog_hash. Request only relevant schemas with capability_ids, in groups of 1–16. Intersect with actor-visible targets and current options. Adapt a known exit to actor.move with destination. For rules.check use the current allowed shape and player_checks.py. Never pass a demo bonus or assume a check commits the underlying objective. For example, a successful roll alone cannot transfer property.
5. **Stage a proposal without gameplay effects.** Save its canonical payload separately from the world. Bind proposal ID, local session, slot, campaign, actor, expected revision, contract version, catalog hash and exact intents. Preview target and costs with uncertainty. No gameplay RNG, timers, held stock or approval by model. Raw plan/context_only is forbidden in narrative enforce mode. Keep the old small demo adapter only as an explicit compatibility client.
6. **Apply once.** At local approval recheck the stored binding, active slot, actor control, revision, schema and current targets. Use the same public path as app.py:2811–2963 with enforce_pbem=True and separate opt-in policy. Use the original proposal ID as the stable idempotency key. Preserve engine time, dependencies and domain transactions. Retain partial failure and pending recovery states. Never convert an uncertain write to a fresh attempt. Follow successful-play recording at app.py:2964 onward.
7. **Retrieve the original result.** Map the proposal to its campaign, actor and turn ID durably. Restrict lookup to that session. Distinguish a committed turn from a failed presentation, an unapproved proposal, rejection and pending reconciliation. Store the safe historical receipt separately from current discovery. See turn_router.py:4390–4495. Replays can refresh discovery. A current menu is not the past receipt.
8. **Render from visible facts.** Use app.py:3024–3096, world_engine/narrative.py and public_projection.py. Give the model a strict allowlist in every mode. Show prose, reachable locations and a short options list with free text always available. Use only observed visual facts and actual image records. Leave the scene text usable if art is unavailable. Keep desktop controls in companion_ui and world_engine_companion.py. Avoid requiring a tunnel for local play.

## Where development stopped

Read [the continuation notes](CONTINUATION_RELEASE_WORK_2026_09_15.md), [work queue](MAJOR_SYSTEMS_IMPLEMENTATION_QUEUE_2026_09_16.md), [qualification scope](MAJOR_SYSTEMS_QUALIFICATION_2026_09_16.md), [numbered index](DOT_CHECKLIST_INDEX.md) and [current analysis](DOT_ANALYSIS.md). The 158 original rows still reconcile to 29 verified within scope, 91 partial and 38 missing at the September review. The reported 52 passes across 12 files apply to contract 2.14. The later code can close part of a row without moving its evidence status.

The first three documents below supersede the in-progress language in the older continuation note for source presence. All three changes need review before they can count as working.

- [Companion combat](COMPANION_COMBAT_IMPLEMENTATION.md) covers rows 102, 106, 108 and 109–112. One controlled character, one to eight opposing NPCs and up to four eligible companions. Consent, readiness and frozen sides are represented. See engine.py, npc_combat.py, player_companions.py, rules.py and action_proposals.py. Supplies and broader tactics remain open.
- [Succession](POLITICAL_SUCCESSION_IMPLEMENTATION.md) extends rows 115 and 120. See political_succession.py, organizations.py, organization_offices.py, politics.py, rules.py and world_layers.py. Explicit handoff, government death and succession of the player character are distinct. Disputed elections and inheriting a player campaign remain open.
- [Business](BUSINESS_LIFECYCLE_IMPLEMENTATION.md) extends rows 57–59. See business_setup.py, player_business.py, business_operating_costs.py, economy.py and npc_life.py. Opt-in overhead, pause, recovery and payroll observation exist. Staffing, loans, tax law and a full customer model remain open.

## Eight work areas

All module names below are relative to world_engine/. Each linked note lists a narrower implementation and its limits. Use those notes to locate existing work before adding mechanics.

| Area | Reuse | Next work after connector and defects |
|---|---|---|
| [Living world](MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) | simulation.py, environment.py, population.py, agency.py, incidents.py | Preserve one clock and bounded catch-up. Distinguish observed wildlife from autonomous ecology. Link habitat and seasonal resource changes to observation before claiming rows 84–92. |
| [Production](MAJOR_02_ECONOMY_IMPLEMENTATION.md) | economy.py, crop_lifecycle.py, player_farming.py, player_crafting.py, item_management.py, item_logistics.py | Follow one farm input through production, stock, sale, wages and overhead. Preserve fractional units, ownership and delivery. Then staffing and multi-stage orders. |
| [Civilization](MAJOR_03_CIVILIZATION_IMPLEMENTATION.md) | settlement_planning.py, civilization_expansion.py, civilization_polities.py, politics.py, player_organization_civics.py, player_organization_warfare.py | Separate automatic planning from authority to command. Trace land, population, supply and money through founding, mobilization, opposition and settlement. |
| [Social life](MAJOR_04_SOCIAL_IMPLEMENTATION.md) | agency.py, player_social.py, npc_life.py, player_companions.py, knowledge_transfer.py | Connect observed memories to later decisions, refusal and follow-through. Family, promises and shared supplies require additional state. |
| [Combat and crime](MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) | rules.py, npc_combat.py, justice.py, player_justice.py | Resolve downed actors, reporting eligibility, evidence and aftermath. Keep NPC knowledge separate from global facts. |
| [Travel](MAJOR_06_EXPLORATION_IMPLEMENTATION.md) | spatial.py, procedural.py, scene_details.py, player_housing.py, player_construction.py | Preserve measured distance through hidden legs. Link arrival to real entrances, interior services and visible exits. Never infer missing measurements from an illustration. |
| [Setting mechanics](MAJOR_07_SETTING_RULES_IMPLEMENTATION.md) | setting_rules_setup.py, authoring.py, activities.py, training.py, player_advancement.py | Reuse optional trusted content. An adapted setting name can create a world without supplying every special power or canonical map. |
| [Campaigns and quests](MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) | save_slots.py, quests.py, institutions.py, mission_progression_rewards.py | Keep same-time event order, bounded backlog disclosure and single rewards. Extend authored missions and long-term consequences through existing owners. |

For autonomous items read [the item handoff](ITEM_EXPANSION_HANDOFF_2026-09-05.md) alongside item_maintenance_policies.py and equipment_maintenance.py. That later code qualifies the older guide's claim that automatic service was pending. Explicit policies can consume, restock, equip and schedule service under constraints. They do not grant every actor unrestricted use of every object.

## Evidence for the next decision

When testing is authorized, start with two disposable saves. Choose A, obtain a visible exit, stage a move, switch to B and attempt approval. Neither world should move. Return to A, issue a new proposal, approve, disconnect before presentation, retrieve the receipt, reopen and retry. Exactly one authorized move, one time cost and one durable outcome should remain. B must be unchanged. Then apply the cases in DOT_ANALYSIS.md. Native Windows, live ChatGPT, full source, clean package, long-horizon performance and visual continuity all need separate evidence.
