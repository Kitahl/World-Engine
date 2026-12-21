# Civilization Scope Evidence (V5.7.0 worktree)

## Purpose and snapshot boundary

This is a bounded source-and-history audit of the claim that broad civilization features are missing. It distinguishes:

1. a domain primitive that can be called explicitly;
2. scheduled autonomous decision integration; and
3. functionality that is still absent.

The distinction between committed `HEAD` and the current worktree is material. At audit time, `world_engine/agency.py`, `politics.py`, `population.py`, and `simulation.py` were modified, while the dedicated civilization modules below were untracked:

- `world_engine/civilization.py`
- `world_engine/civilization_culture.py`
- `world_engine/civilization_defaults.py`
- `world_engine/civilization_development.py`
- `world_engine/civilization_economy.py`
- `world_engine/civilization_society.py`
- `world_engine/construction.py`
- `world_engine/organizations.py`
- `world_engine/settlement_planning.py`

`git ls-tree -r --name-only HEAD` and `git log --all -- <those paths>` returned no entries for those dedicated modules. Therefore, their capabilities are current-worktree capabilities, not capabilities of committed `HEAD`.

## Evidence table

| Capability | Domain primitives | Scheduled autonomous integration | What remains absent / verdict |
|---|---|---|---|
| Nation founding | Current `OrganizationKernel.form_faction_organization_db()` creates a new `factions` row, organization profile, roles, memberships, leader, objectives, and founder contributions (`world_engine/organizations.py:178-350`, especially insertion at 291-300). | A society policy can propose formation from a measured service gap (`world_engine/civilization_society.py:509-686`) and execute it through the civilization coordinator (`world_engine/civilization_society.py:1080-1122`; coordinator loop at `world_engine/civilization.py:316-459`). | Actual nation/polity founding remains absent. The primitive explicitly says it is “not a second polity,” grants no territory, and does not rewrite primary faction (`world_engine/organizations.py:187-191`). The test confirms no territorial control and unchanged NPC primary factions (`tests/test_civilization_society.py:442-503`). This is a new faction-backed organization identity, not sovereign nation formation. |
| War and military resolution | Already present in committed `HEAD`: `mobilize_db`, `apply_force_losses_db`, `deploy_force_db`, `plan_raid_db`, `resolve_raid_db`, `declare_war_db`, `occupy_db`, and `make_peace_db` (`HEAD:world_engine/politics.py:1999`, `2136`, `2244`, `2342`, `2461`, `2514`, `2620`, `2663`; the current file retains the same function locations). Tests exercise resource-backed raid resolution and war → occupation → peace (`tests/test_v500_politics.py:581-628`, `731-795`). | `PoliticsKernel.step_db()` schedules commitment/proposal expiry, obligation violations, project progress/completion, and treaty completion (`world_engine/politics.py:2901-3119`). Current civilization strategy can create projects, diplomatic/peace proposals, and proposal responses (`world_engine/civilization_society.py:28-40`, `358-507`, `890-1078`). | Primitive-level military and war resolution exists, so “war/military is missing” is false at the primitive level. No scheduled candidate autonomously declares war, mobilizes/deploys forces, chooses battles, or resolves raids. Autonomous peace outreach exists; autonomous warfighting does not. |
| Road/tunnel construction | Transport topology can be authored or generated: `WorldEngine.save_location_link()` writes `location_links` (`world_engine/engine.py:1754-1775`), `EconomyKernel.save_route()` writes `economy_routes` (`world_engine/economy.py:1551-1605`), and spatial generation derives road cells/bridge/ferry quality (`world_engine/spatial.py:1152-1203`). | Current settlement construction autonomously creates ward-local construction projects and, on completion, adds a local-map lot, physical tile, and `town_services` row (`world_engine/construction.py:914-1044`). | Road/tunnel construction over elapsed time is absent. A source search found `location_links` writes only in explicit engine/authoring paths and `economy_routes` writes only in `EconomyKernel.save_route`; construction/civilization code does not write either topology. No gameplay `tunnel` occurrence exists under `world_engine`. Do not conflate road representation or generation with road construction. |
| Research and invention | Current `CivilizationDevelopmentKernel` defines closed `research.start` and `research.adopt` candidates (`world_engine/civilization_development.py:28-30`, `452-681`). It creates and starts funded Politics projects, then applies a completed adoption to real producer rates (`world_engine/civilization_development.py:683-830`). | Research is an adapter of `CivilizationKernel` (`world_engine/civilization.py:263-275`), and civilization boundaries are inserted and drained by the simulation timeline (`world_engine/simulation.py:1940-1948`, `2086-2106`, `2330-2336`). The `advance_world` test verifies project completion, two civilization executions, a producer-rate increase, and one adoption (`tests/test_civilization_development.py:188-236`). New generated worlds install an explicit research scope when local producers exist (`world_engine/civilization_defaults.py:178-195`). | “Research is missing” is false for the current worktree, but dedicated research was absent from committed `HEAD`. This is setting-authored, costed research and local adoption, not emergent invention: the module explicitly has no universal technology tree or automatic diffusion (`world_engine/civilization_development.py:1-6`). |
| Guild formation | Current organization formation creates a distinct faction-backed guild with explicit local living founders, roles, leadership, objectives, and conserved contributions (`world_engine/organizations.py:178-350`). | Society scopes propose and execute formation (`world_engine/civilization_society.py:509-686`, `890-966`, `1080-1122`). New-game defaults install a concrete provisioning-guild policy when at least two candidate founders exist (`world_engine/civilization_defaults.py:134-153`). | “Guild formation is missing” is false for the current worktree but true for committed `HEAD`. Formation is conditioned on explicit policy, a measured service gap, eligible local living NPCs, and real founder funds; it is not unconditional. |
| City growth | Committed code already performs births/deaths, linked migration, and population-derived settlement rank changes (`world_engine/population.py:3750-3856`, daily step at `3858-4028`). A test proves migrants can populate and auto-rank an already-authored empty destination (`tests/test_v470_population.py:430-435`). Current construction additionally materializes physical local-map lots/tiles/services (`world_engine/construction.py:941-1044`) and real housing/water capacity contributions (`tests/test_civilization_settlement_planning.py:500-565`). | Population integration was already scheduled in committed code. Current service/capacity construction is scheduled through `CivilizationKernel` candidate selection and subsequent daily Politics project progression (`world_engine/civilization.py:316-459`; `world_engine/politics.py:2996-3078`). | Blanket “city growth is missing” is false. Demographic/rank growth existed in committed code; physical local service/capacity growth exists in the current worktree. New world locations, geographic/ward annexation, and road-network expansion remain absent. Migration can found an aggregate settlement at an already-authored destination; it does not create a new map location. |
| Generic autonomous planning | Committed `HEAD` already had generic goals/plans, explicit `create_plan()` / `execute_next_step()`, and daily execution/replanning in `AgencyKernel.step_db()` (`HEAD:world_engine/agency.py:1353`, `1536`, `2046-2195`). The simulation event loop invoked that step (`HEAD:world_engine/simulation.py:1930-1939`). | Committed `HEAD` executed or replanned an already-created active plan but did not create one inside `step_db`. Current worktree discovers affordances and automatically creates a bounded plan from active NPC goals (`world_engine/agency.py:3683-3851`), then executes the next step (`world_engine/agency.py:3852-3898`). The live simulation schedules daily agency boundaries (`world_engine/simulation.py:1986-1988`) and invokes `agency.step_db()` (`world_engine/simulation.py:2208-2222`). | “Generic autonomous planning is missing” is false for the current worktree. In committed `HEAD`, generic planning primitives plus scheduled execution/replanning existed, but plan creation remained caller-driven. Current autonomous planning is bounded by authored goals, operators, and affordance providers and excludes player-character goals; it is not open-ended goal invention. |

## Corrections to the blanket claim

- Retain as missing: sovereign nation founding, autonomous war initiation/fighting/resolution, road/tunnel construction, emergent invention or a universal technology tree, and geographic/new-location expansion.
- Correct for committed history: war/military primitives were already present in v5.0-era committed code. Demographic settlement growth/ranking and generic scheduled execution/replanning of existing plans were also already present.
- Correct for the current worktree: dedicated scheduled research/adoption, guild formation, physical settlement service/capacity construction, and automatic NPC plan creation now exist.
- Qualify all current civilization claims: civilization behavior is scope- and policy-driven. `CivilizationKernel.has_activity_db()` only activates when an enabled scope exists (`world_engine/civilization.py:215-219`). Generated-new-game defaults install explicit scopes, while the defaults module states that old saves are never silently retrofitted (`world_engine/civilization_defaults.py:1-5`, `59-195`).

## Focused verification

Seven narrowly selected tests passed. No broad or long suite was run.

First focused invocation: `5 passed in 3.93s`

- `tests/test_civilization_society.py::test_causal_guild_formation_conserves_money_without_territory_or_primary_rewrite`
- `tests/test_civilization_development.py::test_coordinator_receipts_drive_start_completion_and_once_only_adoption`
- `tests/test_civilization_settlement_planning.py::test_propose_execute_daily_completion_reduces_real_service_pressure`
- `tests/test_v500_agency.py::AgencyKernelTests::test_daily_step_uses_canonical_boundary_and_native_mop_executor`
- `tests/test_v500_politics.py::PoliticsV500Tests::test_war_occupation_and_peace_are_linked`

Generated-world integration invocation: `1 passed in 9.09s`

- `tests/test_civilization_generation.py::test_real_generated_week_selects_funds_completes_and_records_consequences[7]`

Automatic-plan integration invocation: `1 passed in 2.88s`

- `tests/test_emergent_agency_integration.py::test_generated_npc_goal_autoplans_and_executes_but_player_goal_does_not`

The raw pytest output was emitted only to the Codex task terminal and was not redirected to a repository artifact. No raw-result file path exists for these invocations.

## Method note

The existing Graphify graph was queried first to locate candidate symbols. Every conclusion above was then checked against the live source, committed `HEAD` where relevant, Git path history, and the focused tests listed above. Documentation summaries were not used as proof of feature presence or absence.
