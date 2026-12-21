# Wildlife, exploration, survival, learning, and civilization coverage

Date: 2026-09-12.  This is a bounded **source-only** inventory, not a live
playtest, design approval, or release claim.  It follows the public character
surface through its provider, persisted owner, and safe player projection.  An
entry must not be read as proof that an authored campaign has the necessary
records.

## Reading key

- **SOURCE_ONLY** — the source path is identifiable, but this review did not
  execute it.
- **PARTIAL** — a bounded public path exists, but it does not supply the full
  player activity named in the row.
- **NOT_EXPOSED** — an internal/persistence capability exists without a public
  player action or safe player projection.
- **UNRESOLVED** — this bounded source pass found no authoritative path to
  substantiate the activity.

`Contract -> provider -> persistence -> projection` names the actual boundary,
not a promise to create missing data.  “NPC” is the only individual non-player
actor representation found here; it is not evidence that every NPC is an animal
or that a wildlife population has been materialized.

## Numbered activity inventory

| # | Player-facing activity / question | Status | Contract -> provider -> persistence -> safe projection | Source evidence and boundary |
|---:|---|---|---|---|
| 1 | Inspect current local environment (weather/effects/material state) | PARTIAL | `environment.interact:inspect` -> `EnvironmentKernel.interact` -> `environment_targets`/`environment_effects` -> `public_summary_db` | `world_engine/action_contracts.py:_EnvironmentInspect:269`; `world_engine/environment.py:EnvironmentKernel.interact:534`, `public_summary_db:1279`. It is local physical-state inspection, not wildlife observation. |
| 2 | Observe a visible individual creature | UNRESOLVED | No creature-specific public contract/provider/projection found -> NPC persistence is insufficient -> none | Public contracts enumerate character/NPC actor references, but no `creature` actor kind: `world_engine/action_contracts.py:ActorKind:34`, `_ActorReference:104`, `_CONTRACT_TYPES:538`. Local NPC presentation is generic (`world_engine/turn_router.py:TurnRouter.compile_context:2761`), not a creature-observation affordance. |
| 3 | Survey aggregate wildlife abundance, species, migration, or habitat | UNRESOLVED | No aggregate-wildlife contract/provider/table/projection found -> none | `PopulationKernel` persists *settlement people* cohorts (`world_engine/population.py:POPULATION_SCHEMA:15`, `_snapshot_location_db:4067`); the public snapshot’s “demographics” are those cohorts (`_public_location_snapshot:4184`). No wildlife-patch table or public ecology survey was found. |
| 4 | Learn animal tracks or signs through a survival check | NOT_EXPOSED | `rules.check` accepts `survival` -> generic Rules check -> rules/event persistence -> result only | `world_engine/action_contracts.py:_DerivedSkillCheck:72`, `turn_router.py:TurnRouter._execute_capability:3182`. The check has no target/track/observation model, so it cannot safely identify an animal, route, or habitat. |
| 5 | Use Animal Handling on an observed creature | NOT_EXPOSED | `rules.check` accepts `animal_handling` -> generic Rules check -> rules/event persistence -> result only | `world_engine/action_contracts.py:_DerivedSkillCheck:72`; `world_engine/player_checks.py:SKILL_ABILITIES:20`. There is no public creature target, behavior state, or action resolver. |
| 6 | Discover authored clues/caches/traps while exploring a tactical map | NOT_EXPOSED | internal `passive_scan` -> `WorldSystemsKernel.passive_scan` -> `discoverables` -> returned IDs, no public action | `world_engine/world_systems.py:discoverables schema:79`, `save_discoverable:356`, `passive_scan:361`. It writes revealed state and is not in `PUBLIC_ACTION_CAPABILITIES` (`action_contracts.py:_CONTRACT_TYPES:538`). |
| 7 | Navigate between known authored locations | SOURCE_ONLY | `actor.move` -> `TurnRouter._execute_capability`/`WorldEngine.move_actor` -> actor location + movement event -> visited-location belief/discovery | `world_engine/action_contracts.py:_ActorMove:47`; `world_engine/turn_router.py:TurnRouter._execute_capability:3145`; `world_engine/engine.py:WorldEngine._move_actor_db:2062`; `world_engine/observations.py:record_arrival_db:12`. Reference resolution allows current discovery or a projected local exit only (`action_references.py:_resolve_location:75`). |
| 8 | See local exits and travel distance before travelling | SOURCE_ONLY | context-only packet -> `_player_scene_projection_db` -> `location_links` -> bounded `player_scene.exits` | `world_engine/engine.py:WorldEngine._player_scene_projection_db:4972` projects max 24 exits and stored `distance_miles`; `turn_router.py:TurnRouter.compile_context:2721` places the selected actor scene in HOT context. This is a route option, not terrain-by-terrain exploration. |
| 9 | Route over a discovered spatial map | PARTIAL | `space.route` -> `WorldSystemsKernel.find_path` -> `spatial_maps`/tiles/portals -> actor-safe `route_maps` projection | `world_engine/action_contracts.py:_SpaceRoute:59`; `action_references.py:_resolve_route:51`; `world_engine/world_systems.py:WorldSystemsKernel._viewer_route_maps_db:249`, `find_path:269`; `scene_details.py:_route_maps_for_actor_db:41`. Only visible, location-scoped spatial maps qualify. |
| 10 | Treat scene-layout coordinates as a route or combat coordinate system | NOT_EXPOSED | no valid contract conversion -> none -> layout explicitly projects non-interchangeability | `world_engine/scene_details.py:extend_scene_db:79` projects `routable=False`, `route_map_id=None`, and `coordinates_interchangeable_with_combat=False`; HOT repeats this boundary (`turn_router.py:TurnRouter.compile_context:2748`). Do not submit a `local:` layout ID to `space.route`. |
| 11 | Gain durable knowledge merely by arriving somewhere | PARTIAL | `actor.move` -> `_move_actor_db` -> `spatial_discoveries`, fact, belief -> actor-scoped future location visibility | `world_engine/engine.py:WorldEngine._move_actor_db:2062`; `observations.py:record_arrival_db:12`. The writer explicitly says arrival proves a visit, not knowledge of everyone, secrets, or routes. |
| 12 | Observe authored public streets, gates, landmarks, and services | SOURCE_ONLY | context -> `extend_scene_db` -> `spatial_local_maps`/location state/service registry -> bounded WARM detail and HOT candidates | `world_engine/scene_details.py:extend_scene_db:79`. Its own header says geometry is not an eyewitness report and descriptive features grant no authority (`scene_details.py:1-6`). |
| 13 | Explore unmodeled interiors | NOT_EXPOSED | no public action -> no provider/persistence/projection | `world_engine/scene_details.py:extend_scene_db:122` explicitly says unmodeled interiors are not invented. A visible building/service record is not an interior navigation model. |
| 14 | Start a player wilderness journey that consumes provisions, fatigue, or exposure | NOT_EXPOSED | move/time path exists -> no character survival provider/table -> no survival projection | Movement is atomic/arrival-oriented (`world_engine/engine.py:WorldEngine._move_actor_db:2062`); public move contract has only destination/reason (`action_contracts.py:_ActorMove:47`). No character hunger, thirst, fatigue, or player provision-consumption contract was found. |
| 15 | Receive environmental damage from active hazards/weather | PARTIAL | `environment.interact`/simulation step -> `EnvironmentKernel._actor_exposure_db` -> effects/actor rules state -> environment snapshot/rules state | `world_engine/environment.py:EnvironmentKernel._actor_exposure_db:821`, `_weather_targets_db:1143`, `step_db:1225`. This models damage from configured active effects, not a complete hunger/fatigue/weather-survival loop. |
| 16 | Find shelter from weather | PARTIAL | environment simulation -> `_location_is_sheltered_db` -> location/service state -> no dedicated public shelter affordance | `world_engine/environment.py:EnvironmentKernel._location_is_sheltered_db:990`, `_weather_targets_db:1143`. Public lodging is a different authored service path; no wilderness shelter construction/occupation action is exposed. |
| 17 | Consume player-owned food/water to address survival needs | NOT_EXPOSED | no public generic-consume contract -> none for player needs -> no player needs projection | Equipment public `use` is profile/rule-action scoped (`action_contracts.py:_UseItem:489`; `turn_router.py:TurnRouter._execute_capability:3372`), not generic food consumption. The internal consumption slice explicitly requires NPC goals (`world_engine/item_management.py:ItemManagementKernel.request_consumption:329`, NPC gate `:263`). |
| 18 | Model settlement food reserve, famine pressure, and demographic effects | SOURCE_ONLY | simulation/civilization owner -> `PopulationKernel` -> location inventory + `population_state`/cohorts -> qualitative local `population.inspect` | `world_engine/population.py:PopulationKernel.controlled_food_reserve_db:2396`, `consume_controlled_food_db:2451`, `_process_vitals_db:3321`, `public_snapshot_db:4350`. This is aggregate settlement survival, not an individual player or animal metabolic system. |
| 19 | Inspect qualitative local settlement needs/capacity | PARTIAL | `population.inspect` -> `PopulationKernel.public_snapshot_db` -> population/cohort/service tables -> qualitative actor-local projection | `action_contracts.py:_PopulationInspect:328`; `turn_router.py:TurnRouter._execute_capability:3396`; `population.py:PopulationKernel.public_snapshot_db:4350`, `_public_location_snapshot:4184`. It is limited to the actor’s current location and deliberately hides raw headcount. |
| 20 | Meet or dialogue with an individual local NPC | SOURCE_ONLY | `npc.dialogue.context` -> router/narrative provider -> NPC + event persistence -> bounded public NPC payload/dialogue plan | `turn_router.py:TurnRouter._execute_capability:3242`; it requires a living same-location NPC. This is the only individual actor interaction seam found, and has no species/ecology specialization. |
| 21 | Give a named individual creature a physiology/diet/manipulation profile | NOT_EXPOSED | internal item-profile authoring -> `ItemPolicyKernel`/equipment -> actor/inventory/profile tables -> no public player animal-management surface | Compatibility supports only `character`/`npc` actor kinds (`world_engine/equipment.py:EquipmentKernel._actor_profile_db:529`; schema constraint `:79`). The source has no creature actor table; a creature would be an authored NPC, not an aggregate animal population. |
| 22 | Let an autonomous NPC consume suitable owned items for a configured need | NOT_EXPOSED | internal registration -> `ItemManagementKernel`/Agency/MOP -> `npc_needs`, inventory, goal/plan/receipt records -> no public command | `world_engine/item_management.py:ItemManagementKernel.request_consumption:329`, NPC-only guard `:263`, need validation `:389`; Agency persistence begins at `world_engine/agency.py:AGENCY_SCHEMA:89`. It must not be represented as player-controllable creature feeding. |
| 23 | Inspect or control an NPC’s private needs, thoughts, motives, or plan | NOT_EXPOSED | internal NPC life/Agency -> `npc_needs`, thoughts, plans -> private cognition context only | `world_engine/npc_life.py:NpcLifeKernel.cognition:324`; `agency.py:AgencyKernel.step_db:3590`; `turn_router.py:TurnRouter.compile_context:2763` marks cognition PRIVATE. Public dialogue does not grant plan control. |
| 24 | Complete a local authored survey/investigation affordance | PARTIAL | `agency.affordance.execute` -> `AgencyKernel.execute_public_affordance` -> Agency affordance/receipt -> actor-scoped action candidate | `action_contracts.py:_AffordanceExecute:470`; `turn_router.py:TurnRouter._execute_capability:3385`; `agency.py:AgencyKernel.execute_public_affordance:1923`; `scene_details.py:extend_scene_db:164`. It only accepts an already-returned affordance ID and is not a general wildlife-search action. |
| 25 | Learn an existing authored rule/power from a local teacher | PARTIAL | `institutions.interact:start_teaching` -> `TrainingKernel.start_teaching_db` -> offerings/enrollments/session receipts -> closed offering/enrollment projections | `action_contracts.py:_StartTeaching:438`, `_InstitutionsInteract:464`; `training.py:TrainingKernel.available_offerings_db:517`, `start_teaching_db:737`, `project_offering:501`. Availability requires an authored eligible local offering; it does not create XP/proficiency or invent powers. |
| 26 | Discover a new natural power by observation, practice, or wildlife encounter | UNRESOLVED | no public learning/discovery contract -> no provider/persistence/projection found | The public progression owner has XP/milestone methods (`world_engine/world_systems.py:WorldSystemsKernel.award_xp:396`, `award_milestone:405`), but no public observation-to-power/ability discovery action appears in `_CONTRACT_TYPES` (`action_contracts.py:538`). |
| 27 | Use an already authored equipment/rule-backed power | PARTIAL | `equipment.interact:use` -> `EquipmentKernel.dispatch`/Rules -> units/profile/rules effects -> actor-private equipment snapshot and rules state | `action_contracts.py:_UseItem:489`; `turn_router.py:TurnRouter._execute_capability:3372`; `world_engine/equipment.py:EquipmentKernel.use_item:1276`. Preconditions are owned compatible unit, authored use action, and rule object; not creature ecology or freeform power invention. |
| 28 | Observe an autonomous civilization’s population/economy/society state | PARTIAL | `population.inspect` and public scene/services -> Population/Civilization simulation -> scopes, cohorts, services -> qualitative local projections | `world_engine/civilization.py:CivilizationKernel.configure_scope_db:112`, `step_db:316`; `population.py:PopulationKernel.public_snapshot_db:4350`; `engine.py:WorldEngine._player_scene_projection_db:4972`. Civilization decisions are internal scheduled policy, while player output is local and qualitative. |
| 29 | Direct a civilization to found, migrate, research, trade, or wage war | NOT_EXPOSED | author/internal civilization scope -> adapters -> `civilization_scopes`/decisions and domain records -> no public character action | `world_engine/civilization.py:CivilizationKernel._configure_scope_db:126`, `_adapter:263`, `step_db:316`; public capabilities do not include a civilization-control action (`action_contracts.py:_CONTRACT_TYPES:538`). |
| 30 | Turn public settlement observation into a named resident or full civilization fact | NOT_EXPOSED | aggregate-to-named embedding is internal -> Population owner -> cohorts/NPC provenance -> projection deliberately keeps them separate | `world_engine/population.py:PopulationKernel._embed_newly_authored_npc_from_cohort_db:2148`, `_public_location_snapshot:4184`. The authority note says named residents are materialized separately and not fabricated by the public projection. |

## What is actually reusable

- **Exploration/navigation:** `actor.move` + arrival-memory writer,
  `spatial_discoveries`, actor-scoped `space.route`, and the route-map projection
  are the safe reusable chain.  Preserve the split between local layout and
  routable/tactical maps (`world_engine/observations.py:record_arrival_db:12`,
  `world_engine/world_systems.py:WorldSystemsKernel._viewer_route_maps_db:249`,
  `world_engine/scene_details.py:extend_scene_db:79`).
- **Physical ecology (not wildlife):** environment target/effect persistence,
  weather stepping, and public local summaries already provide a bounded,
  locality-checked physical substrate (`world_engine/environment.py:EnvironmentKernel.interact:534`,
  `step_db:1225`, `public_summary_db:1279`).
- **Individual agents:** an authored NPC can reuse existing NPC needs, Agency,
  equipment profiles, dialogue, and Rules.  Keep its goals/cognition private
  and do not reinterpret that as a separate creature model
  (`world_engine/npc_life.py:NpcLifeKernel.cognition:324`,
  `world_engine/agency.py:AgencyKernel.step_db:3590`).
- **Aggregate civilization:** Population cohorts, food-reserve accounting, and
  Civilization scheduled scopes are reusable for people/settlements, with
  qualitative actor-local inspection (`world_engine/population.py:PopulationKernel._process_vitals_db:3321`,
  `world_engine/civilization.py:CivilizationKernel.step_db:316`).

## Missing public seams (do not paper over with IDs or free text)

1. A provenance-bearing, actor-local **wildlife observation** projection is
   absent: it would need to distinguish aggregate habitat evidence from a
   particular observed NPC creature, redact hidden location/behavior, and avoid
   creating creatures on read.
2. A player **survival** contract is absent: character hunger/thirst/fatigue,
   provision consumption, exposure mitigation, and rollback-safe timed travel
   would need one authoritative owner.  Reusing settlement food or NPC needs
   would violate their aggregation/agency scopes.
3. **Track/sign discovery** has no discoverable kind, target binding, or safe
   `survival`/`animal_handling` result mapping.  A generic check result cannot
   prove an unseen animal or leak one.
4. **Learning from exploration** has no authored offering/rule reference and
   no public outcome contract.  Teaching is the reusable constrained pattern;
   it should not be bypassed by an arbitrary “learn power” text command.
5. **Autonomous civilization control** is intentionally not a character
   capability.  Public context can present bounded effects, but it must not
   expose scope policies, candidate decisions, private agency plans, or an
   authoring endpoint as player controls.

No engine files, test files, database, deployment, or browser state were
modified for this inventory.
