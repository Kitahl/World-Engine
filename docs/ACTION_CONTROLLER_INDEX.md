# Action and controller index

Generated from the current contracts and providers for the [C2 checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c2--make-the-same-choices-usable-by-the-llm-and-desktop). Run `python -B scripts/action_controller_index.py` to check both files. Run `python -B scripts/action_controller_index.py --write` to regenerate them.

**35 capability families** and **258 operation entries**. 19 families have registered provider hooks. 16 families use older dispatch routes and require runtime witnesses.

The [developer JSON](action_controller_index.json) links each exact input branch to working source. It records 190 registered-hook operations and 68 legacy-router operations. 0 have an unresolved static route. 155 entries link to exact selector checks. 62 link to a literal desktop offer constructor.

29 entries have scoped test references. 229 need an operation-specific runtime scenario. A source link shows a declaration, possible call, selector check or offer constructor. A test reference identifies the checked scenario. See the test result for the revision under review.

## Open operation evidence

The developer JSON lists unknown and partially traced fields under `open_evidence`. Each operation's source facts identify the precise guard, possible write or event and its location. Replay an admitted operation with visible prerequisites, then check its refusal case, receipt and state effect. Capture desktop and autonomous handoffs separately where the operation is eligible.

| Trace field | Unknown | Partial static evidence |
|---|---:|---:|
| consent and authority | 151 | 87 |
| cost owner | 147 | 95 |
| events | 87 | 157 |
| knowledge | 199 | 40 |
| physical requirements | 41 | 197 |
| state changes | 22 | 185 |
| time owner | 0 | 65 |
| time terms | 27 | 0 |
| visible target | 52 | 178 |

## Controllers

| Controller | Read | Suggest | Stage | Approve | Execute | Model use |
|---|---|---|---|---|---|---|
| [Local desktop](../standalone_window.py) | Read the selected save's scene, options and receipts. | Find actions ranks choices in the published scene. | Select a choice to preview its terms in Play without creating a pending request. | Select Take action to confirm the current Play choice. Use Approve action in Proposals to confirm a reviewed request. | Approval revalidates the save binding and calls the public turn handler. The engine owns the result. | All local stages run offline. |
| [Desktop LLM](../plugins/world-engine-desktop/stdio_server.py) | get_state can select a published capability schema. get_receipt reads the proposal result. | ChatGPT may suggest an available choice in conversation. | stage_turn creates a proposal for local review in Proposals. | The player reviews the proposal and selects Approve action locally. | The local controller calls the engine after approval. The bridge has no execution tool. | Conversation uses a model. Bridge validation, recording and engine execution run locally without one. Turning ChatGPT access off blocks all three bridge tools. |
| [Watch](../standalone_window.py) | Show the current save's clock and local changes after each wait. | The player selects 1, 6 or 24 game hours. | Create a fresh bound `world.advance` intent with 60 minutes for each wait. | Start Watch is explicit and requires ChatGPT access off. Pending proposals require separate review. | Wait advances this save and can affect the character. Stop between waits on request, changed binding, combat, interrupted work, unavailable wait, error or the selected limit. | All Watch stages run offline. Turning ChatGPT access off leaves the clock idle until the player starts Watch or chooses another timed action. |
| [HTTP](../app.py) | POST /api/turn with mode=capabilities returns a compact catalog. capability_ids selects schemas. | Where plan mode is allowed, mode=plan with a character, text and no intents can return bounded candidates. In narrative enforcement use the advertised discovery actions. | The desktop proposal inbox belongs to the local controller. HTTP has separate planning and execution modes. | The HTTP caller submits its intended action subject to public guards and any applicable confirmation policy. | mode=execute routes the requested intent through server validation and the engine. | Catalog, proposals and engine execution are server operations. A client may use a model to interpret or narrate them. |
| [Autonomous operator](../world_engine/agency.py) | Use actor-scoped knowledge plus the state permitted by the operator's domain policy. | Existing planners and domain policies choose eligible goals at simulation boundaries. | Domain-specific commitment state applies where implemented. The desktop inbox serves player proposals. | Domain rules determine actor and asset authority, eligibility and consent. | The domain scheduler dispatches eligible internal operations. Equivalence to each public action needs a runtime witness. | The existing scheduler and domain policies run without a model. |

## Capabilities

| Capability | Operations | Dispatch | Checklist rows |
|---|---:|---|---|
| [`actor.move`](#capability-actor-move) | 1 | legacy | [15](#checklist-row-15), [16](#checklist-row-16), [17](#checklist-row-17), [18](#checklist-row-18), [19](#checklist-row-19), [20](#checklist-row-20), [21](#checklist-row-21), [22](#checklist-row-22), [111](#checklist-row-111) |
| [`agency.affordance.execute`](#capability-agency-affordance-execute) | 1 | legacy | [14](#checklist-row-14), [158](#checklist-row-158) |
| [`combat.end`](#capability-combat-end) | 1 | legacy | [102](#checklist-row-102), [107](#checklist-row-107), [108](#checklist-row-108) |
| [`combat.next`](#capability-combat-next) | 1 | legacy | [103](#checklist-row-103), [106](#checklist-row-106), [108](#checklist-row-108) |
| [`combat.start`](#capability-combat-start) | 1 | legacy | [102](#checklist-row-102), [106](#checklist-row-106) |
| [`economy.interact`](#capability-economy-interact) | 13 | legacy | [43](#checklist-row-43), [45](#checklist-row-45), [56](#checklist-row-56), [59](#checklist-row-59), [61](#checklist-row-61) |
| [`environment.interact`](#capability-environment-interact) | 4 | legacy | [26](#checklist-row-26), [27](#checklist-row-27) |
| [`equipment.interact`](#capability-equipment-interact) | 8 | legacy | [43](#checklist-row-43), [47](#checklist-row-47), [48](#checklist-row-48), [49](#checklist-row-49), [70](#checklist-row-70), [103](#checklist-row-103), [136](#checklist-row-136) |
| [`institutions.interact`](#capability-institutions-interact) | 17 | registered | [30](#checklist-row-30), [41](#checklist-row-41), [51](#checklist-row-51), [52](#checklist-row-52), [53](#checklist-row-53), [54](#checklist-row-54), [133](#checklist-row-133), [135](#checklist-row-135), [138](#checklist-row-138), [139](#checklist-row-139), [140](#checklist-row-140), [141](#checklist-row-141) |
| [`npc.dialogue.context`](#capability-npc-dialogue-context) | 1 | legacy | [31](#checklist-row-31), [37](#checklist-row-37), [42](#checklist-row-42), [157](#checklist-row-157) |
| [`player.advancement.interact`](#capability-player-advancement-interact) | 3 | registered | [134](#checklist-row-134), [136](#checklist-row-136) |
| [`player.business.interact`](#capability-player-business-interact) | 21 | registered | [55](#checklist-row-55), [57](#checklist-row-57), [58](#checklist-row-58), [60](#checklist-row-60), [61](#checklist-row-61), [71](#checklist-row-71), [142](#checklist-row-142) |
| [`player.companions.interact`](#capability-player-companions-interact) | 12 | registered | [106](#checklist-row-106), [109](#checklist-row-109), [110](#checklist-row-110), [111](#checklist-row-111), [112](#checklist-row-112), [147](#checklist-row-147) |
| [`player.construction.interact`](#capability-player-construction-interact) | 10 | registered | [17](#checklist-row-17), [72](#checklist-row-72), [73](#checklist-row-73), [74](#checklist-row-74), [75](#checklist-row-75), [77](#checklist-row-77), [78](#checklist-row-78), [146](#checklist-row-146) |
| [`player.crafting.interact`](#capability-player-crafting-interact) | 2 | registered | [66](#checklist-row-66), [67](#checklist-row-67), [68](#checklist-row-68), [69](#checklist-row-69) |
| [`player.discovery.interact`](#capability-player-discovery-interact) | 7 | registered | [8](#checklist-row-8), [9](#checklist-row-9), [10](#checklist-row-10), [11](#checklist-row-11), [12](#checklist-row-12), [14](#checklist-row-14), [155](#checklist-row-155) |
| [`player.farming.interact`](#capability-player-farming-interact) | 8 | registered | [80](#checklist-row-80), [81](#checklist-row-81), [142](#checklist-row-142) |
| [`player.housing.interact`](#capability-player-housing-interact) | 7 | registered | [72](#checklist-row-72), [74](#checklist-row-74), [78](#checklist-row-78), [146](#checklist-row-146) |
| [`player.interact`](#capability-player-interact) | 17 | legacy | [8](#checklist-row-8), [13](#checklist-row-13), [36](#checklist-row-36), [37](#checklist-row-37), [46](#checklist-row-46), [93](#checklist-row-93), [94](#checklist-row-94), [98](#checklist-row-98), [99](#checklist-row-99), [101](#checklist-row-101) |
| [`player.justice.interact`](#capability-player-justice-interact) | 7 | registered | [98](#checklist-row-98), [99](#checklist-row-99), [100](#checklist-row-100), [101](#checklist-row-101), [149](#checklist-row-149) |
| [`player.knowledge.interact`](#capability-player-knowledge-interact) | 7 | registered | [11](#checklist-row-11), [12](#checklist-row-12), [35](#checklist-row-35), [157](#checklist-row-157) |
| [`player.organization_civic.interact`](#capability-player-organization-civic-interact) | 11 | registered | [116](#checklist-row-116), [121](#checklist-row-121), [122](#checklist-row-122), [127](#checklist-row-127), [128](#checklist-row-128), [144](#checklist-row-144) |
| [`player.organization_office.interact`](#capability-player-organization-office-interact) | 2 | registered | [114](#checklist-row-114), [115](#checklist-row-115), [120](#checklist-row-120) |
| [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact) | 4 | registered | [129](#checklist-row-129), [130](#checklist-row-130), [131](#checklist-row-131), [132](#checklist-row-132), [144](#checklist-row-144), [147](#checklist-row-147) |
| [`player.organizations.interact`](#capability-player-organizations-interact) | 29 | registered | [50](#checklist-row-50), [113](#checklist-row-113), [114](#checklist-row-114), [115](#checklist-row-115), [116](#checklist-row-116), [117](#checklist-row-117), [118](#checklist-row-118), [119](#checklist-row-119), [144](#checklist-row-144) |
| [`player.possessions.interact`](#capability-player-possessions-interact) | 12 | registered | [44](#checklist-row-44), [45](#checklist-row-45), [46](#checklist-row-46), [47](#checklist-row-47), [60](#checklist-row-60), [66](#checklist-row-66) |
| [`player.social.interact`](#capability-player-social-interact) | 10 | registered | [7](#checklist-row-7), [31](#checklist-row-31), [32](#checklist-row-32), [33](#checklist-row-33), [34](#checklist-row-34), [37](#checklist-row-37), [38](#checklist-row-38), [39](#checklist-row-39), [40](#checklist-row-40), [41](#checklist-row-41), [150](#checklist-row-150) |
| [`player.survival.interact`](#capability-player-survival-interact) | 2 | registered | [25](#checklist-row-25) |
| [`player.wilderness.interact`](#capability-player-wilderness-interact) | 19 | registered | [62](#checklist-row-62), [63](#checklist-row-63), [64](#checklist-row-64), [65](#checklist-row-65), [66](#checklist-row-66), [82](#checklist-row-82), [83](#checklist-row-83), [84](#checklist-row-84), [85](#checklist-row-85), [86](#checklist-row-86), [87](#checklist-row-87), [88](#checklist-row-88), [89](#checklist-row-89), [90](#checklist-row-90), [91](#checklist-row-91) |
| [`population.inspect`](#capability-population-inspect) | 1 | legacy | [125](#checklist-row-125), [126](#checklist-row-126) |
| [`rules.check`](#capability-rules-check) | 3 | legacy | [9](#checklist-row-9), [14](#checklist-row-14), [32](#checklist-row-32) |
| [`rules.generic`](#capability-rules-generic) | 7 | legacy | [24](#checklist-row-24), [28](#checklist-row-28), [103](#checklist-row-103), [104](#checklist-row-104), [108](#checklist-row-108), [136](#checklist-row-136) |
| [`space.route`](#capability-space-route) | 2 | legacy | [18](#checklist-row-18), [19](#checklist-row-19), [20](#checklist-row-20), [21](#checklist-row-21), [22](#checklist-row-22), [156](#checklist-row-156) |
| [`visual.cue`](#capability-visual-cue) | 6 | legacy | [156](#checklist-row-156) |
| [`world.advance`](#capability-world-advance) | 1 | legacy | [23](#checklist-row-23), [27](#checklist-row-27), [30](#checklist-row-30), [61](#checklist-row-61), [65](#checklist-row-65), [81](#checklist-row-81), [89](#checklist-row-89), [92](#checklist-row-92), [126](#checklist-row-126), [132](#checklist-row-132), [140](#checklist-row-140), [157](#checklist-row-157) |

<a id="capability-actor-move"></a>
### `actor.move`

Travel to a known location using the character's current travel and access rules.

Executor [`engine.move_actor`](../world_engine/turn_router.py). Domain `space_geography`. [Local menu source](../world_engine/travel_offers.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `actor.location`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `destination` | `accepted_toll_gp`, `pace`, `reason` | `pace` (walk, run, cautious, sneak, crawl, climb, jump, swim, dive, mount, vehicle, ship, transit, shortcut, retreat); `accepted_toll_gp` schema alternatives | provider resolves outcome | `destination` | [legacy router arm](../world_engine/turn_router.py#L3298) | scoped scenario |

- `actor.move`. The character reached North Gate in 45 minutes at a cost of 2 gp. Repeating approval did not charge again. Desktop toll scenario, scripted bridge and in-process HTTP. Generated work trip tested separately. [test_typing_a_faster_pace_quotes_then_charges_once](../tests/test_c2_travel_language.py#L62) · [test_http_text_plan_discovery_and_travel_execute_without_guessed_verbs](../tests/test_public_proposal_execution.py#L101) · [test_reach_nearby_employer_and_keep_earned_pay](../tests/test_c3_nearby_work.py#L8)

<a id="capability-agency-affordance-execute"></a>
### `agency.affordance.execute`

Actor-bound activation of a local authored investigation affordance.

Executor [`agency.public_affordance`](../world_engine/turn_router.py). Domain `agent_planning_knowledge`. Local menu route requires a runtime witness.
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `world_state`, `events`, `world_time`. exact ceil(stored operator cost_hours * 60); caller estimates are forbidden

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `affordance_id` | — | — | provider resolves outcome | `affordance_id` | [legacy router arm](../world_engine/turn_router.py#L3554) | unknown |

<a id="capability-combat-end"></a>
### `combat.end`

Resolve or withdraw from the active encounter when allowed.

Executor [`engine.end_combat`](../world_engine/turn_router.py). Domain `rules`. Local menu route requires a runtime witness.
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `combat`, `scene`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `combat_id` | `disposition`, `reason` | `disposition` (resolved, withdraw) | provider resolves outcome | `combat_id` | [legacy router arm](../world_engine/turn_router.py#L3620) | unknown |

<a id="capability-combat-next"></a>
### `combat.next`

Advance an active combat turn and apply bounded server-owned NPC responses.

Executor [`engine.next_turn`](../world_engine/turn_router.py). Domain `rules`. [Local menu source](../standalone_player.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `combat`, `effects`, `death_saves`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `combat_id` | — | — | provider resolves outcome | `combat_id` | [legacy router arm](../world_engine/turn_router.py#L3618) | scoped scenario |

- `combat.next`. Advance the encounter round or turn position and apply any bounded NPC response. In-process HTTP resume, discovery and execution using the returned public combat reference. [test_public_resume_exposes_a_combat_choice_that_executes](../tests/test_c2_combat_discovery.py#L42)

<a id="capability-combat-start"></a>
### `combat.start`

Start a permitted encounter with local participants.

Executor [`engine.start_combat`](../world_engine/turn_router.py). Domain `rules`. Local menu route requires a runtime witness.
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `combat`, `rng_ledger`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `combat_id`, `location`, `participants` | — | `participants[].kind` (character, npc); `participants` schema alternatives | provider resolves outcome | `combat_id`, `location` | [legacy router arm](../world_engine/turn_router.py#L3611) | unknown |

<a id="capability-economy-interact"></a>
### `economy.interact`

Actor-bound finite-stock market interaction with server-derived idempotency.

Executor [`economy.interact`](../world_engine/turn_router.py). Domain `economy_production_logistics`. [Local menu source](../standalone_options.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `inventories?`, `owner_balances?`, `economy_transactions?`, `events?`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `inspect` | `action`, `market_id` | — | — | read | `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `browse` | `action`, `market_id` | — | — | read | `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `market` | `action`, `market_id` | — | — | read | `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `quote` | `action`, `item_id`, `market_id` | `qty` | — | read | `item_id`, `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `buy` | `action`, `item_id`, `market_id` | `qty`, `reason` | — | provider resolves outcome | `item_id`, `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `sell` | `action`, `item_id`, `market_id` | `qty`, `reason` | — | provider resolves outcome | `item_id`, `market_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `barter` | `action`, `item_id`, `market_id`, `offer_item_id` | `offer_qty`, `qty`, `reason` | — | provider resolves outcome | `item_id`, `market_id`, `offer_item_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `finances` | `action` | — | — | read | — | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `borrow` | `action`, `obligation_id` | — | — | provider resolves outcome | `obligation_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `lend` | `action`, `obligation_id` | — | — | provider resolves outcome | `obligation_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `repay` | `action`, `obligation_id` | — | — | provider resolves outcome | `obligation_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `collect` | `action`, `obligation_id` | — | — | provider resolves outcome | `obligation_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |
| `pay_tax` | `action`, `obligation_id` | — | — | provider resolves outcome | `obligation_id` | [legacy router arm](../world_engine/turn_router.py#L3518) | unknown |

<a id="capability-environment-interact"></a>
### `environment.interact`

Actor-local, server-derived physical interaction with sparse authoritative environmental state.

Executor [`environment.interact`](../world_engine/turn_router.py). Domain `ecology_environment`. [Local menu source](../standalone_adventure_offers.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `environment_targets`, `environment_effects`, `world_state`, `terrain?`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `inspect` | `action`, `target` | — | `target.type` (location, tile, scene_feature, actor); `target.actor_kind` (character, npc); `target` schema alternatives | read | `target`, `target.actor_id`, `target.map_id`, `target.scene_id` | [legacy router arm](../world_engine/turn_router.py#L3506) | unknown |
| `ignite` | `action`, `source`, `target` | `reason` | `target.type` (location, tile, scene_feature, actor); `target.actor_kind` (character, npc); `source.type` (item, environment, event); `source` schema alternatives; `target` schema alternatives | provider resolves outcome | `source.event_id`, `source.item_id`, `source.target_key`, `target`, `target.actor_id`, `target.map_id`, `target.scene_id` | [legacy router arm](../world_engine/turn_router.py#L3506) | unknown |
| `extinguish` | `action`, `source`, `target` | `method`, `reason` | `target.type` (location, tile, scene_feature, actor); `target.actor_kind` (character, npc); `source.type` (item, environment); `method` (water, smother); `source` schema alternatives; `target` schema alternatives | provider resolves outcome | `source.item_id`, `source.target_key`, `target`, `target.actor_id`, `target.map_id`, `target.scene_id` | [legacy router arm](../world_engine/turn_router.py#L3506) | unknown |
| `douse` | `action`, `source`, `target` | `reason` | `target.type` (location, tile, scene_feature, actor); `target.actor_kind` (character, npc); `source.type` (item, environment); `source` schema alternatives; `target` schema alternatives | provider resolves outcome | `source.item_id`, `source.target_key`, `target`, `target.actor_id`, `target.map_id`, `target.scene_id` | [legacy router arm](../world_engine/turn_router.py#L3506) | unknown |

<a id="capability-equipment-interact"></a>
### `equipment.interact`

Inspect owned item options, equip, unequip or execute an authored physical-item action. The server owns compatibility, quantities and effects.

Executor [`equipment.interact`](../world_engine/turn_router.py). Domain `rules_inventory`. [Local menu source](../standalone_adventure_offers.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `inventories`, `equipment_units`, `equipment_maintenance_jobs`, `rules`, `events`. snapshot is read-only; out-of-combat changes/use follow bounded activity time; combat use follows Rules action economy

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `snapshot` | `action` | — | — | read | — | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `equip` | `action`, `item_id` | `unit_id` | `unit_id` schema alternatives | provider resolves outcome | `item_id`, `unit_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `unequip` | `action`, `unit_id` | — | — | provider resolves outcome | `unit_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `use` | `action`, `item_id`, `use_action` | `center`, `combat_id`, `targets`, `unit_id` | `targets[].kind` (character, npc); `center` schema alternatives; `center.x` schema alternatives; `center.y` schema alternatives; `combat_id` schema alternatives; `unit_id` schema alternatives | provider resolves outcome | `center`, `center.location_id`, `combat_id`, `item_id`, `unit_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `repair` | `action`, `service_id`, `unit_id` | — | — | provider resolves outcome | `service_id`, `unit_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `recharge` | `action`, `service_id`, `unit_id` | — | — | provider resolves outcome | `service_id`, `unit_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `cancel_maintenance` | `action`, `job_id` | — | — | provider resolves outcome | `job_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |
| `resume_maintenance` | `action`, `job_id` | — | — | provider resolves outcome | `job_id` | [legacy router arm](../world_engine/turn_router.py#L3541) | unknown |

<a id="capability-institutions-interact"></a>
### `institutions.interact`

Accept or refuse mission offers, select patron-authored deadline terms, inspect objectives, or abandon an active mission. Also discover teaching and local work.

Executor [`institutions.execute`](../world_engine/legacy_life_action_providers.py). Domain `institutions_missions_training`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `activities?`, `character_progression?`, `economy_transactions?`, `events?`, `institution_mission_choices?`, `institution_mission_progression_receipts?`, `institution_mission_progression_snapshots?`, `institution_mission_proposals?`, `institution_mission_settlement_receipts?`, `npc_jobs?`, `player_job_shifts?`, `politics_commitments?`, `quest_nodes?`, `quests?`, `training_enrollments?`, `world_time?`. Time owner `provider`. mission/teaching commands and work discovery, inspection, or cancellation are zero time; work_shift uses server-owned authored duration and resume_work_shift uses server-owned remaining duration

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `mission_offers` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `accept_mission` | `action`, `mission_id` | — | — | provider resolves outcome | `mission_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `refuse_mission` | `action`, `mission_id` | — | — | provider resolves outcome | `mission_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `negotiate_mission` | `action`, `mission_id`, `term_id` | — | — | provider resolves outcome | `mission_id`, `term_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `mission_status` | `action`, `mission_id` | — | — | read | `mission_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `cancel_mission` | `action`, `mission_id` | — | — | provider resolves outcome | `mission_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `abandon_mission` | `action`, `mission_id` | — | — | provider resolves outcome | `mission_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `training_offerings` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `start_teaching` | `action`, `offering_id` | `payment_mode` | `payment_mode` (paid, waived) | provider resolves outcome | `offering_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `cancel_teaching` | `action`, `enrollment_id` | — | — | provider resolves outcome | `enrollment_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `get_teaching` | `action`, `enrollment_id` | — | — | read | `enrollment_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `work_offers` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `work_shift` | `action`, `job_id` | — | — | provider resolves outcome | `job_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `accept_work_terms` | `action`, `job_id`, `term_id` | — | — | provider resolves outcome | `job_id`, `term_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `resume_work_shift` | `action`, `shift_id` | — | — | provider resolves outcome | `shift_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `get_work_shift` | `action`, `shift_id` | — | — | read | `shift_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `cancel_work_shift` | `action`, `shift_id` | — | — | provider resolves outcome | `shift_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |

- `institutions.interact:work_offers`. List local public vacancies. No labor, payment or reservation. Public character employment. NPCs share the available capacity and use separate reservations. [test_public_offer_then_shift_pays_once_with_exact_time](../tests/test_public_player_jobs_loop.py#L33) · [test_reach_nearby_employer_and_keep_earned_pay](../tests/test_c3_nearby_work.py#L8)
- `institutions.interact:work_shift`. Start the posted shift. A completed hour transferred 2 gp from the town to the worker once. Public character employment. NPCs share the available capacity and use separate reservations. [test_public_offer_then_shift_pays_once_with_exact_time](../tests/test_public_player_jobs_loop.py#L33) · [test_reach_nearby_employer_and_keep_earned_pay](../tests/test_c3_nearby_work.py#L8)
- `institutions.interact:accept_work_terms`. Accept the current term. In the piecework case four wood became four pegs. The employer paid 2 gp. Public character employment. NPCs share the available capacity and use separate reservations. [test_piecework_terms_stale_denial_real_output_and_once_only_pay](../tests/test_employment_222.py#L52) · [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py#L97)
- `institutions.interact:resume_work_shift`. Work the remaining minutes or collect outstanding pay. A payment retry cannot repeat the work. Public character employment. NPCs share the available capacity and use separate reservations. [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py#L97) · [test_collect_after_reopening_without_working_a_second_time](../tests/test_c1_earned_pay.py#L12)
- `institutions.interact:get_work_shift`. Read the owned shift, payment status and any recorded interruption. Public character employment. NPCs share the available capacity and use separate reservations. [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py#L97) · [test_collect_after_reopening_without_working_a_second_time](../tests/test_c1_earned_pay.py#L12)
- `institutions.interact:cancel_work_shift`. End an unfinished shift and release its place without pay. Public character employment. NPCs share the available capacity and use separate reservations. [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py#L97)

<a id="capability-npc-dialogue-context"></a>
### `npc.dialogue.context`

Facts for model-authored natural dialogue; no hidden chain of thought.

Executor [`context_compiler`](../world_engine/turn_router.py). Domain `agent_planning_knowledge`. Local menu route requires a runtime witness.
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `npc_id` | `topic` | — | provider resolves outcome | `npc_id`, `topic` | [legacy router arm](../world_engine/turn_router.py#L3409) | unknown |

<a id="capability-player-advancement-interact"></a>
### `player.advancement.interact`

Inspect or apply the selected character's next earned, fully authored class advancement.

Executor [`player.advancement.execute`](../world_engine/player_advancement.py). Domain `rules`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `character_progression`, `characters`, `events`, `player_advancement_commands`, `rule_actor_objects`, `rule_resources`, `rules_config`. Time owner `provider`. Reading and applying an already earned advancement consumes no world time.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `advance` | `action` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-business-interact"></a>
### `player.business.interact`

Commission workshop goods for delivery and local pickup. Manage local producers, funded vacancies, owned markets, lodging and offered supply agreements, or purchase a fixed local producer offer.

Executor [`player.business.execute`](../world_engine/player_business.py). Domain `economy_business`. [Local menu source](../standalone_production.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `economy_business_cost_receipts`, `economy_business_operations`, `economy_markets`, `economy_producers`, `economy_shipments`, `economy_supply_links`, `economy_transactions`, `events`, `inventories`, `mechanism_operators`, `npc_jobs`, `owner_balances`, `sim_agent_state`, `town_services`, `world_time`. Time owner `provider`. Commission preparation and finishing advance the quoted minutes. Other order choices take zero time. Inspection, purchase, producer controls and vacancy changes take zero minutes. The NPC Life scheduler settles wages as employees work. operate advances one recipe interval through the normal scheduler.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `status` | `action`, `producer_id` | — | — | read | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `operate` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `pause` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `resume` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `enable_lifecycle` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `disable_lifecycle` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `recover` | `action`, `producer_id` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `quote` | `action`, `offer_id`, `producer_id` | — | — | read | `offer_id`, `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `purchase` | `action`, `offer_id`, `producer_id` | — | — | provider resolves outcome | `offer_id`, `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `post_vacancy` | `action`, `producer_id`, `shift_minutes`, `wage_amount` | — | — | provider resolves outcome | `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `close_vacancy` | `action`, `job_id`, `producer_id` | — | — | provider resolves outcome | `job_id`, `producer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `set_market_prices` | `action`, `buy_markup`, `market_id`, `sell_discount` | — | — | provider resolves outcome | `market_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `set_service_terms` | `action`, `open`, `price`, `service_id` | — | — | provider resolves outcome | `service_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `set_supply_agreement` | `action`, `agreement_id`, `enabled` | — | — | provider resolves outcome | `agreement_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `place_commission` | `action`, `market_id`, `offer_id`, `quantity` | — | — | provider resolves outcome | `market_id`, `offer_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `prepare_commission` | `action`, `order_id` | — | — | provider resolves outcome | `order_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `finish_commission` | `action`, `order_id` | — | — | provider resolves outcome | `order_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `dispatch_commission` | `action`, `order_id` | — | — | provider resolves outcome | `order_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `collect_commission` | `action`, `order_id` | — | — | provider resolves outcome | `order_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `cancel_commission` | `action`, `order_id` | — | — | provider resolves outcome | `order_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |

- `player.business.interact:place_commission`. Bind the authored local offer and record an order. Customer and workshop goods and balances remain unchanged at placement. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_generated_commission_public_stages_dispatch_travel_and_local_pickup](../tests/test_commission_delivery.py#L106) · [test_commission_menu_and_bridge_preserve_offer_authority_and_receipts](../tests/test_commission_controller_parity.py#L72) · [test_workshop_choice_through_desktop_stdio](../tests/test_c2_desktop_bridge.py#L27) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)
- `player.business.interact:prepare_commission`. Run the first supervised recipe stage. Revalidate the worker and local workshop, consume inputs, settle labor and record prepared status. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_generated_commission_public_stages_dispatch_travel_and_local_pickup](../tests/test_commission_delivery.py#L106) · [test_commission_menu_and_bridge_preserve_offer_authority_and_receipts](../tests/test_commission_controller_parity.py#L72) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)
- `player.business.interact:finish_commission`. Run the second supervised recipe stage. Revalidate the worker and local workshop, settle labor and record finished status. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_generated_commission_public_stages_dispatch_travel_and_local_pickup](../tests/test_commission_delivery.py#L106) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)
- `player.business.interact:dispatch_commission`. Revalidate the route, create freight and record in-transit status. The player collects only after delivery. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_generated_commission_public_stages_dispatch_travel_and_local_pickup](../tests/test_commission_delivery.py#L106) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)
- `player.business.interact:collect_commission`. At the destination, transfer the delivery to the customer and settle the remaining fee. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_generated_commission_public_stages_dispatch_travel_and_local_pickup](../tests/test_commission_delivery.py#L106) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)
- `player.business.interact:cancel_commission`. Record cancellation at an allowed stage. The provider retains payment already made for completed work. Workshop scenario. Later stages have narrower controller coverage than placement and preparation. [test_worker_withdrawal_cancel_reorder_and_keep_earned_wages](../tests/test_commission_blockers.py#L99) · [Checklist evidence](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics)

<a id="capability-player-companions-interact"></a>
### `player.companions.interact`

Manage voluntary following, paid duties, authorized combat roles, negotiated sale shares, and carried supplies.

Executor [`player.companions.execute`](../world_engine/player_companions.py). Domain `voluntary_companions`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `events`, `inventories`, `mechanism_execution_receipts`, `npc_job_reservations`, `npc_jobs`, `npcs`, `owner_balances`, `party_carried_supplies`, `party_logistics_breaches`, `party_logistics_terms`, `player_companion_commands`, `player_companion_contracts`, `world_time`. Time owner `provider`. Reads, dismiss, end_duty, and end_combat_role take zero minutes. Recruitment, accepting a duty or combat role, and logistics actions take five minutes.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `recruit` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `dismiss` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `end_duty` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `accept_combat_role` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `end_combat_role` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `duty_options` | `action`, `npc_id` | — | — | read | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `accept_duty` | `action`, `job_id`, `npc_id` | — | — | provider resolves outcome | `job_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `negotiate_terms` | `action`, `npc_id`, `term_id` | — | — | provider resolves outcome | `npc_id`, `term_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `share_supply` | `action`, `item_id`, `npc_id`, `qty` | — | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `return_supply` | `action`, `item_id`, `npc_id`, `qty` | — | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-construction-interact"></a>
### `player.construction.interact`

Build and maintain a character-owned physical structure using server-quoted costs.

Executor [`player.construction.execute`](../world_engine/public_action_providers.py). Domain `construction`. [Local menu source](../standalone_building.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `activities`, `characters`, `events`, `inventories`, `owner_balances`, `ownership`, `player_construction_management_commands`, `politics_commitments`, `politics_projects`, `spatial`, `town_services`, `world_time`. Time owner `provider`. Starting, pausing and resuming take zero minutes. Work uses one bounded interruptible session. Maintenance uses its quoted duration.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `quote` | `action`, `blueprint_id`, `right_id` | — | — | read | `blueprint_id`, `right_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `start` | `action`, `blueprint_id`, `quote_id`, `right_id` | — | — | provider resolves outcome | `blueprint_id`, `quote_id`, `right_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `status` | `action`, `structure_id` | — | — | read | `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `work` | `action`, `structure_id` | — | — | provider resolves outcome | `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `pause` | `action`, `structure_id` | — | — | provider resolves outcome | `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `resume` | `action`, `structure_id` | — | — | provider resolves outcome | `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `repair` | `action`, `quote_id`, `structure_id` | — | — | provider resolves outcome | `quote_id`, `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `renovate` | `action`, `quote_id`, `structure_id` | — | — | provider resolves outcome | `quote_id`, `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `expand` | `action`, `quote_id`, `structure_id` | — | — | provider resolves outcome | `quote_id`, `structure_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

- `player.construction.interact:options`. Read the right and blueprint references used by the next quote. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_registered_public_path_is_strict_and_provider_owns_exact_work_time](../tests/test_public_player_construction.py#L210)
- `player.construction.interact:quote`. Return the quote ID used by the start request. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_registered_public_path_is_strict_and_provider_owns_exact_work_time](../tests/test_public_player_construction.py#L210)
- `player.construction.interact:start`. Return the new structure and its bound structure ID. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_registered_public_path_is_strict_and_provider_owns_exact_work_time](../tests/test_public_player_construction.py#L210)
- `player.construction.interact:work`. Finish the structure in the tested work interval. Replay returned the same result. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_registered_public_path_is_strict_and_provider_owns_exact_work_time](../tests/test_public_player_construction.py#L210)

<a id="capability-player-crafting-interact"></a>
### `player.crafting.interact`

Inspect player-craftable recipes or craft exactly one authored batch.

Executor [`player.crafting.execute`](../world_engine/public_action_providers.py). Domain `economy_crafting`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `economy_transactions`, `events`, `inventories`, `world_time`. Time owner `router`. options takes zero minutes; craft advances the recipe's exact router-owned duration, from one to 1,440 minutes

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `craft` | `action`, `recipe_id` | — | — | provider resolves outcome | `recipe_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |

- `player.crafting.interact:options`. Read recipe choices. The tested request advances zero minutes and leaves campaign state unchanged. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_public_crafting_options_conservation_time_replay_and_actor_boundaries](../tests/test_public_player_crafting.py#L92)
- `player.crafting.interact:craft`. The craft consumed one flour and two grain, produced one bread, and survived a replay and reopen. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_public_crafting_options_conservation_time_replay_and_actor_boundaries](../tests/test_public_player_crafting.py#L92)

<a id="capability-player-discovery-interact"></a>
### `player.discovery.interact`

Discover player-safe actions and local details.

Executor [`player.discovery.execute`](../world_engine/public_action_providers.py). Domain `actor_scoped_discovery`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `events`, `knowledge_claims`, `player_discovery_executions`, `player_discovery_records`, `we4_beliefs`, `world_time`. Time owner `provider`. actions, options, journal, inspect, and read take zero minutes; search takes 10 provider-owned minutes and listen takes 5.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `journal` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `search` | `action` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `listen` | `action` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `actions` | `action` | `capability_id`, `limit`, `query` | `capability_id` schema alternatives | read | `capability_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `inspect` | `action`, `target_id` | — | — | provider resolves outcome | `target_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `read` | `action`, `target_id` | — | — | provider resolves outcome | `target_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

- `player.discovery.interact:actions`. Read actor-scoped choices. HTTP target filtering, ambiguity and former option bounds in a crowded market. [test_crowded_market_discovery_filter_and_ambiguity](../tests/test_c2_http_discovery.py#L118)

<a id="capability-player-farming-interact"></a>
### `player.farming.interact`

Inspect and run local character-owned finite extractors, including explicitly authored crop cycles.

Executor [`player.farming.execute`](../world_engine/player_farming.py). Domain `economy_finite_resource_production`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `economy_crop_cycles`, `economy_crop_damage`, `economy_extractors`, `economy_producers`, `events`, `inventories`, `resource_nodes`, `world_time`. Time owner `provider`. status and pause/resume take zero minutes; work/harvest take 60 minutes; authored crop preparation, planting, and irrigation durations are bounded server values.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `work` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `pause` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `resume` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `prepare_soil` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `plant` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `irrigate` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `harvest` | `action`, `extractor_id` | — | — | provider resolves outcome | `extractor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-housing-interact"></a>
### `player.housing.interact`

Build and occupy an owned home from a granted development right, using canonical land, material and payment records.

Executor [`player.housing.execute`](../world_engine/legacy_life_action_providers.py). Domain `construction`. [Local menu source](../standalone_building.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `ownership`, `politics_commitments`, `politics_projects`, `town_services`, `world_time`. Time owner `provider`. work uses exact server-owned remaining session time and can be interrupted; other housing commands cost zero minutes

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `quote` | `action`, `blueprint_id`, `right_id` | — | — | provider resolves outcome | `blueprint_id`, `right_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `start` | `action`, `blueprint_id`, `quote_id`, `right_id` | — | — | provider resolves outcome | `blueprint_id`, `quote_id`, `right_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `status` | `action`, `property_id` | — | — | read | `property_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `work` | `action`, `property_id` | — | — | provider resolves outcome | `property_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `occupy` | `action`, `property_id` | — | — | provider resolves outcome | `property_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `vacate` | `action`, `property_id` | — | — | provider resolves outcome | `property_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-interact"></a>
### `player.interact`

Local social interactions, authored lodging, and explicitly public reachable scene objects. Server owns outcomes, inventory, state and costs.

Executor [`player.interact`](../world_engine/turn_router.py). Domain `local_interactions`. [Local menu source](../world_engine/interaction_offers.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `inventories`, `balances`, `events`, `world_time`. server-authored exact duration; caller estimates forbidden

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [legacy router arm](../world_engine/turn_router.py#L3535) | scoped scenario |
| `gift` | `action`, `item_id`, `npc_id` | `qty` | — | provider resolves outcome | `item_id`, `npc_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | scoped scenario |
| `sneak` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `pickpocket` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `report_crime` | `action`, `crime_id` | — | — | provider resolves outcome | `crime_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `investigate_crime` | `action`, `crime_id` | — | — | provider resolves outcome | `crime_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `claim_bounty` | `action`, `crime_id` | — | — | provider resolves outcome | `crime_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `surrender_crime` | `action`, `crime_id` | — | — | provider resolves outcome | `crime_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `rent_lodging` | `action`, `service_id` | — | — | provider resolves outcome | `service_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `inspect` | `action`, `object_id` | — | — | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `open` | `action`, `object_id` | — | — | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `close` | `action`, `object_id` | — | — | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `carry` | `action`, `object_id` | — | — | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `activate` | `action`, `object_id` | — | — | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `push` | `action`, `direction`, `object_id` | — | `direction` (north, south, east, west) | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `pull` | `action`, `direction`, `object_id` | — | `direction` (north, south, east, west) | provider resolves outcome | `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |
| `place` | `action`, `item_id`, `object_id` | — | — | provider resolves outcome | `item_id`, `object_id` | [legacy router arm](../world_engine/turn_router.py#L3535) | unknown |

- `player.interact:options`. The public options request completed without advancing the world clock. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_options_read_and_rejected_gift_preserve_state](../tests/test_public_player_interaction_loop.py#L82)
- `player.interact:gift`. Transfer one item to the recipient. Replay preserved both inventories and the clock. Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence. [test_public_gift_is_real_conserved_once_and_one_minute](../tests/test_public_player_interaction_loop.py#L37) · [test_options_read_and_rejected_gift_preserve_state](../tests/test_public_player_interaction_loop.py#L82)

<a id="capability-player-justice-interact"></a>
### `player.justice.interact`

Inspect and respond to the controlled character's authoritative justice cases.

Executor [`player.justice.execute`](../world_engine/public_action_providers.py). Domain `crime_justice`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `events`, `justice_cases`, `justice_custody`, `owner_balances`, `world_time`. Time owner `router`. status and options take zero minutes; surrender, comply, escape and conceal take 5 minutes; negotiation takes 10

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `surrender` | `action`, `case_id` | — | — | provider resolves outcome | `case_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `comply` | `action`, `case_id` | — | — | provider resolves outcome | `case_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `negotiate` | `action`, `case_id` | — | — | provider resolves outcome | `case_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `attempt_escape` | `action`, `case_id` | — | — | provider resolves outcome | `case_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `attempt_conceal` | `action`, `case_id` | — | — | provider resolves outcome | `case_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-knowledge-interact"></a>
### `player.knowledge.interact`

Review beliefs and your statements. Share secrets, spread rumors, lie or correct your own lie.

Executor [`player.knowledge.execute`](../world_engine/player_knowledge.py). Domain `actor_scoped_knowledge`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `events`, `we4_beliefs`, `we4_information_transfers`, `world_time`. Time owner `provider`. Options and journal take zero minutes. Each statement takes five minutes including the belief transfer.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `journal` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `tell` | `action`, `fact_id`, `npc_id` | — | — | provider resolves outcome | `fact_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `share_secret` | `action`, `fact_id`, `npc_id` | — | — | provider resolves outcome | `fact_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `spread_rumor` | `action`, `fact_id`, `npc_id` | — | — | provider resolves outcome | `fact_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `lie` | `action`, `fact_id`, `npc_id` | — | — | provider resolves outcome | `fact_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `contradict` | `action`, `fact_id`, `npc_id` | — | — | provider resolves outcome | `fact_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-organization-civic-interact"></a>
### `player.organization_civic.interact`

Donate association resources, file a local petition, or use the local polity office to approve projects, laws and treaty responses.

Executor [`player.organization_civic.execute`](../world_engine/player_organization_civics.py). Domain `organizations`. [Local menu source](../standalone_civilization.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `civilization_adoptions`, `economy_producers`, `events`, `faction_relations`, `factions`, `inventories`, `justice_jurisdiction_policies`, `organization_memberships`, `organization_profiles`, `organization_roles`, `owner_balances`, `player_civic_endorsements`, `player_civic_petitions`, `player_civic_policy_commands`, `player_civic_project_commands`, `player_organization_civic_commands`, `politics_action_receipts`, `politics_commitments`, `politics_obligations`, `politics_projects`, `politics_proposals`, `politics_territorial_control`, `politics_treaties`, `politics_treaty_clauses`, `politics_treaty_parties`, `politics_wars`, `world_time`. Time owner `provider`. Campaigning takes 30 minutes. Options and office decisions take zero minutes. Each accepted donation advances five minutes and revalidates authority before transfer.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `donate_money` | `action`, `amount`, `currency_key`, `faction_id` | — | — | provider resolves outcome | `currency_key`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `donate_item` | `action`, `faction_id`, `item_id`, `qty` | — | — | provider resolves outcome | `faction_id`, `item_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `approve_project` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `enact_law` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `negotiate` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `petition` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `campaign` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `establish_state` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `accept_dependency` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `recognize_rivalry` | `action`, `candidate_id`, `faction_id` | — | — | provider resolves outcome | `candidate_id`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-organization-office-interact"></a>
### `player.organization_office.interact`

Inspect and answer a private targeted polity appointment or authored vacancy offer.

Executor [`player.organization_office.execute`](../world_engine/organization_offices.py). Domain `organizations`. [Local menu source](../standalone_civilization.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `agency_goals`, `agency_plans`, `events`, `factions`, `organization_memberships`, `organization_office_offers`, `organization_office_response_receipts`, `organization_office_vacancy_offers`, `organization_office_vacancy_response_receipts`, `organization_roles`, `political_vacancies`. Time owner `provider`. Reading or answering an already-local office offer takes no artificial world time.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `respond` | `action`, `offer_id`, `response` | — | `response` (accept, refuse) | provider resolves outcome | `offer_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-organization-warfare-interact"></a>
### `player.organization_warfare.interact`

A controlled sovereign may issue one currently eligible military order from an explicitly player-commanded polity policy.

Executor [`player.organization_warfare.execute`](../world_engine/player_organization_warfare.py). Domain `organizations`. [Local menu source](../standalone_civilization.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `civilization_scopes`, `events`, `inventories`, `owner_balances`, `player_organization_warfare_commands`, `politics_action_receipts`, `politics_commitments`, `politics_control_events`, `politics_force_losses`, `politics_forces`, `politics_raids`, `politics_territorial_control`, `politics_war_participants`, `politics_wars`, `population_cohorts`. Time owner `provider`. Issuing an order adds no artificial command time. Existing route travel and scheduled eligibility govern later battle resolution.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `take_command` | `action`, `scope_id` | — | — | provider resolves outcome | `scope_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `release_command` | `action`, `scope_id` | — | — | provider resolves outcome | `scope_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `issue_order` | `action`, `candidate_id`, `scope_id` | — | — | provider resolves outcome | `candidate_id`, `scope_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-organizations-interact"></a>
### `player.organizations.interact`

Form and manage an informal association, its bounded shared resources, eligible NPC work, and existing faction supply targets. Formation grants no money, territory, or sovereign powers.

Executor [`player.organizations.execute`](../world_engine/legacy_life_action_providers.py). Domain `organizations`. [Local menu source](../standalone_organization_offers.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `events`, `factions`, `inventories`, `item_logistics_targets`, `npcs`, `organization_memberships`, `organization_profiles`, `organization_resource_labor`, `organization_resource_policies`, `organization_roles`, `owner_balances`, `player_organization_commands`, `world_time`. Time owner `provider`. Meetings, ceremonies, performances and festivals take 15, 30, 60 and 120 minutes respectively. Eligible invitation attempts take 5 minutes; contribute_labor advances exactly its provider-owned minutes; supply status, pause, and resume are zero time; all other organization resource mutations are zero time; administrative and objective reads, delegation, and withdrawal are zero time.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `form` | `action`, `name`, `purpose` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `invite` | `action`, `faction_id`, `npc_id` | — | — | provider resolves outcome | `faction_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `join` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `create_role` | `action`, `faction_id`, `role_id`, `title` | `rank`, `succession_enabled` | — | provider resolves outcome | `faction_id`, `role_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `assign_role` | `action`, `faction_id`, `npc_id`, `role_id` | — | — | provider resolves outcome | `faction_id`, `npc_id`, `role_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `set_rules` | `action`, `faction_id`, `rules` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `step_down` | `action`, `faction_id`, `npc_id` | — | — | provider resolves outcome | `faction_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `objective_options` | `action`, `faction_id`, `role_id` | — | — | read | `faction_id`, `role_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `objective_status` | `action`, `faction_id` | — | — | read | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `delegate_objective` | `action`, `faction_id`, `objective_option_id`, `role_id` | — | — | provider resolves outcome | `faction_id`, `objective_option_id`, `role_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `withdraw_objective` | `action`, `faction_id`, `objective_id` | — | — | provider resolves outcome | `faction_id`, `objective_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `members` | `action`, `faction_id` | — | — | read | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `leave` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `disband` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `hold_meeting` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `hold_ceremony` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `hold_performance` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `hold_festival` | `action`, `faction_id` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `resource_status` | `action`, `faction_id` | — | — | read | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `set_resource_policy` | `action`, `currency_key`, `faction_id`, `max_item_benefit_qty`, `max_item_contribution_qty`, `max_labor_minutes`, `max_money_benefit`, `max_money_contribution` | — | — | provider resolves outcome | `currency_key`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `contribute_money` | `action`, `amount`, `currency_key`, `faction_id` | — | — | provider resolves outcome | `currency_key`, `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `contribute_item` | `action`, `faction_id`, `item_id`, `qty` | — | — | provider resolves outcome | `faction_id`, `item_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `contribute_labor` | `action`, `faction_id`, `minutes` | — | — | provider resolves outcome | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `grant_money` | `action`, `amount`, `currency_key`, `faction_id`, `member_id` | — | — | provider resolves outcome | `currency_key`, `faction_id`, `member_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `grant_item` | `action`, `faction_id`, `item_id`, `member_id`, `qty` | — | — | provider resolves outcome | `faction_id`, `item_id`, `member_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `supply_status` | `action`, `faction_id` | — | — | read | `faction_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `supply_pause` | `action`, `faction_id`, `target_id` | — | — | provider resolves outcome | `faction_id`, `target_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `supply_resume` | `action`, `faction_id`, `target_id` | — | — | provider resolves outcome | `faction_id`, `target_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-possessions-interact"></a>
### `player.possessions.interact`

Use reachable storage through the canonical inventory ledger and dispatch owned goods through authored public freight offers. Server-owned terms govern rentals, routes, price, capacity, risk and delivery time.

Executor [`player.possessions.execute`](../world_engine/legacy_life_action_providers.py). Domain `rules_inventory`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `balances`, `economy_shipments`, `events`, `inventories`, `ownership`, `player_property_expiry`, `player_property_holds`, `world_time`. Time owner `provider`. options/status/shipment_status are read-only; every accepted transfer, storage mutation, rental or dispatch takes one server-owned minute.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `store` | `action`, `item_id`, `storage_id` | `qty` | — | provider resolves outcome | `item_id`, `storage_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `retrieve` | `action`, `item_id`, `storage_id` | `qty` | — | provider resolves outcome | `item_id`, `storage_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `rent` | `action`, `storage_id` | — | — | provider resolves outcome | `storage_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `gift` | `action`, `item_id`, `npc_id` | `qty` | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `lend` | `action`, `item_id`, `npc_id` | `qty` | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `reclaim` | `action`, `item_id`, `npc_id` | `qty` | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `restitute` | `action`, `item_id`, `npc_id` | `qty` | — | provider resolves outcome | `item_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `mark` | `action`, `item_id`, `state`, `storage_id` | — | `state` (shared, lost, abandoned) | provider resolves outcome | `item_id`, `storage_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `dispatch` | `action`, `item_id`, `qty`, `service_id` | — | — | provider resolves outcome | `item_id`, `service_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `shipment_status` | `action`, `shipment_id` | — | — | read | `shipment_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

<a id="capability-player-social-interact"></a>
### `player.social.interact`

Speak with local NPCs, build relationships and consenting households, or continue as an agreed successor.

Executor [`player.social.execute`](../world_engine/public_action_providers.py). Domain `social_relationships`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `events`, `inventories`, `owner_balances`, `personal_accounts`, `player_household_members`, `player_possession_claims`, `player_possession_provenance`, `player_social_operations`, `player_social_reputation`, `player_successions`, `relationship_events`, `relationships`, `save_slots`, `world_time`. Time owner `router`. Options and succession take zero minutes. Each social or family interaction takes five minutes.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `attempt` | `action`, `approach`, `npc_id` | `offer_id`, `topic` | `approach` (introduce, persuade, deceive, intimidate, reassure, apologize, insult, ask_directions, request_help, negotiate, joke, reconcile); `offer_id` schema alternatives; `topic` schema alternatives | provider resolves outcome | `npc_id`, `offer_id`, `topic` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `court` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `marry` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `separate` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `form_household` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `accept_dependent` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `support_dependent` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `retire` | `action`, `successor_id` | — | — | provider resolves outcome | `successor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `continue_successor` | `action`, `successor_id` | — | — | provider resolves outcome | `successor_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

- `player.social.interact:options`. Read local NPC options with zero duration. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_public_social_contract_boundaries_time_reactions_and_reopen](../tests/test_public_player_social.py#L121)
- `player.social.interact:attempt`. Controlled success and failure rolls changed the NPC's trust. Replay was idempotent and reopening retained the result. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_public_social_contract_boundaries_time_reactions_and_reopen](../tests/test_public_player_social.py#L121)

<a id="capability-player-survival-interact"></a>
### `player.survival.interact`

Inspect survival and health or consume owned food, drink or a treatment supply.

Executor [`player.survival.execute`](../world_engine/public_action_providers.py). Domain `survival_environment`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `characters`, `events`, `inventories`, `player_survival`, `world_time`. Time owner `router`. status takes zero minutes; consume advances exactly one router-owned minute

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `status` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `consume` | `action`, `item_id` | `quantity` | — | provider resolves outcome | `item_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |

- `player.survival.interact:status`. Read survival metrics. The tested request advances zero minutes and leaves campaign state unchanged. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_registered_survival_public_contract_status_consume_replay_and_reopen](../tests/test_public_registered_survival.py#L75)
- `player.survival.interact:consume`. The provider debited one ration and changed hunger and thirst. Replay preserved the resulting inventory and clock. In-process HTTP fixture, including actor-bound validation and recorded save effects. [test_registered_survival_public_contract_status_consume_replay_and_reopen](../tests/test_public_registered_survival.py#L75)

<a id="capability-player-wilderness-interact"></a>
### `player.wilderness.interact`

Observe local resources and wildlife, care for owned domestic animals, and maintain owned pastures.

Executor [`player.wilderness.execute`](../world_engine/legacy_life_action_providers.py). Domain `local_resources`. [Local menu source](../standalone_options.py)
Controlled character. Campaign, life state and operation eligibility are checked at runtime.
Declared writes `animal_husbandry_animals`, `characters`, `creature_cache`, `creature_decisions`, `creature_signs`, `creature_state`, `events`, `inventories`, `knowledge_claims`, `npcs`, `ownership`, `player_wilderness_discoveries`, `player_wilderness_executions`, `relationships`, `resource_nodes`, `we4_beliefs`, `we4_facts`, `world_time`. Time owner `provider`. Harvest or one creature decision takes 60 minutes. Approach, habitat work, and animal care take 10 minutes. Options and observation take zero minutes.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `options` | `action` | — | — | read | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `observe` | `action` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `observe_wildlife` | `action` | — | — | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `forage` | `action`, `discovery_id` | `qty` | — | provider resolves outcome | `discovery_id` | [registered hook](../world_engine/turn_router.py#L3569) | scoped scenario |
| `harvest` | `action`, `discovery_id`, `method` | `qty` | `method` (forage, log, mine, quarry, excavate, hunt, fish, trap) | provider resolves outcome | `discovery_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `hunt` | `action`, `discovery_id` | `qty` | — | provider resolves outcome | `discovery_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `fish` | `action`, `discovery_id` | `qty` | — | provider resolves outcome | `discovery_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `trap` | `action`, `discovery_id` | `qty` | — | provider resolves outcome | `discovery_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `approach_wildlife` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `protect_habitat` | `action`, `resource_id` | — | — | provider resolves outcome | `resource_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `damage_habitat` | `action`, `resource_id` | — | — | provider resolves outcome | `resource_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `tame_animal` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `feed_animal` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `train_animal` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `collect_animal_product` | `action`, `npc_id` | — | — | provider resolves outcome | `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `house_animal` | `action`, `npc_id`, `resource_id` | — | — | provider resolves outcome | `npc_id`, `resource_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `breed_animals` | `action`, `mate_id`, `npc_id` | — | — | provider resolves outcome | `mate_id`, `npc_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `maintain_pasture` | `action`, `resource_id` | — | — | provider resolves outcome | `resource_id` | [registered hook](../world_engine/turn_router.py#L3569) | unknown |
| `creature` | `action`, `behavior` | — | `behavior` (drink, eat, forage, carry, cache, recover, rest, shelter, flee, defend, mark, follow_scent, explore, bond, withdraw, join_pack, leave_pack, mate, nurse, seek_care, stop_travel) | provider resolves outcome | — | [registered hook](../world_engine/turn_router.py#L3569) | unknown |

- `player.wilderness.interact:forage`. Transfer gathered stock to the character. A replay leaves quantities unchanged. In-process HTTP forage, replay and exhausted-stock refresh for the same visible resource. [test_public_wilderness_choice_refreshes_after_exhaustion](../tests/test_c2_exhaustion.py#L9)

<a id="capability-population-inspect"></a>
### `population.inspect`

Read-only aggregate population and settlement inspection, restricted to the actor-local location.

Executor [`population.public_snapshot`](../world_engine/turn_router.py). Domain `population_lifecycle_settlement`. [Local menu source](../standalone_player.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes —. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | — | `limit`, `location_id` | `location_id` schema alternatives | read | `location_id` | [legacy router arm](../world_engine/turn_router.py#L3572) | unknown |

<a id="capability-rules-check"></a>
### `rules.check`

rules.check

Executor [`engine.resolve_check`](../world_engine/turn_router.py). Domain `rules`. [Local menu source](../standalone_player.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `rng_ledger`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `skill` | `skill` | `dc`, `mode` | `skill` (acrobatics, animal_handling, arcana, athletics, deception, history, insight, intimidation, investigation, medicine, nature, perception, performance, persuasion, religion, sleight_of_hand, stealth, survival) | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3349) | unknown |
| `ability` | `ability` | `dc`, `mode` | `ability` (str, dex, con, int, wis, cha) | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3349) | unknown |
| `pbem_fpc (skill or ability)` | `pbem_fpc` | — | `pbem_fpc.severity` (mild, severe, world_break); `pbem_fpc.skill` (acrobatics, animal_handling, arcana, athletics, deception, history, insight, intimidation, investigation, medicine, nature, perception, performance, persuasion, religion, sleight_of_hand, stealth, survival); `pbem_fpc.ability` (str, dex, con, int, wis, cha); `pbem_fpc` schema alternatives | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3349) | unknown |

<a id="capability-rules-generic"></a>
### `rules.generic`

Dispatch the public subset of rule operations such as rest and tactical movement.

Executor [`engine.rules_dispatch`](../world_engine/turn_router.py). Domain `rules`. [Local menu source](../standalone_options.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `rules_state`, `events`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `resolve_activity` | `operation`, `payload` | — | `payload.targets[].kind` (character, npc); `payload.center` schema alternatives; `payload.center.x` schema alternatives; `payload.center.y` schema alternatives; `payload.combat_id` schema alternatives; `payload.slot_level` schema alternatives | provider resolves outcome | `payload.activity_id`, `payload.center`, `payload.center.location_id`, `payload.combat_id` | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `move` | `operation`, `payload` | — | — | provider resolves outcome | `payload.combat_id`, `payload.path` | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `rest / short` | `operation`, `payload` | — | `payload.hit_dice_count` (0) | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `rest / long` | `operation`, `payload` | — | — | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `death_save` | `operation` | `payload` | — | provider resolves outcome | — | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `list_effects` | `operation` | `payload` | — | read | — | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |
| `get_actor_rules` | `operation` | `payload` | — | read | — | [legacy router arm](../world_engine/turn_router.py#L3363) | unknown |

<a id="capability-space-route"></a>
### `space.route`

Read-only routing: mode=map uses start/goal map points; mode=travel previews the actual character's canonical route to a known destination. Conditional fields are defined by input_schema.

Executor [`world_systems.find_path`](../world_engine/turn_router.py). Domain `space_geography`. [Local menu source](../standalone_adventure_offers.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes —. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `map` | `goal`, `start` | `allow_diagonal`, `max_expanded`, `mode` | — | read | `goal`, `goal.map_id`, `start`, `start.map_id` | [legacy router arm](../world_engine/turn_router.py#L3323) | unknown |
| `travel` | `destination`, `mode` | — | — | read | `destination` | [legacy router arm](../world_engine/turn_router.py#L3323) | unknown |

<a id="capability-visual-cue"></a>
### `visual.cue`

Presentation directive only; never mechanical authority.

Executor [`engine.build_image_cue`](../world_engine/turn_router.py). Domain `presentation`. [Local menu source](../standalone_player.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `image_generation_record?`. Use the action time policy and confirm the outcome in a runtime receipt.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `scene_start` | `location_id`, `trigger_type` | `aspect_ratio`, `decision_phase`, `force`, `scene_key`, `summary` | `decision_phase` (before, after); `aspect_ratio` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |
| `new_location` | `location_id`, `trigger_type` | `aspect_ratio`, `decision_phase`, `force`, `scene_key`, `summary` | `decision_phase` (before, after); `aspect_ratio` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |
| `battle_start` | `combat_id`, `trigger_type` | `aspect_ratio`, `decision_phase`, `force`, `location_id`, `scene_key`, `summary` | `decision_phase` (before, after); `aspect_ratio` schema alternatives; `location_id` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `combat_id`, `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |
| `event_choice` | `choice_options`, `trigger_type` | `aspect_ratio`, `decision_phase`, `force`, `location_id`, `scene_key`, `summary` | `decision_phase` (before, after); `aspect_ratio` schema alternatives; `location_id` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |
| `character_reference` | `entity_id`, `trigger_type` | `aspect_ratio`, `decision_phase`, `entity_kind`, `force`, `location_id`, `scene_key`, `summary` | `decision_phase` (before, after); `entity_kind` (character); `aspect_ratio` schema alternatives; `location_id` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `entity_id`, `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |
| `npc_reference` | `entity_id`, `trigger_type` | `aspect_ratio`, `decision_phase`, `entity_kind`, `force`, `location_id`, `scene_key`, `summary` | `decision_phase` (before, after); `entity_kind` (npc); `aspect_ratio` schema alternatives; `location_id` schema alternatives; `scene_key` schema alternatives; `summary` schema alternatives | provider resolves outcome | `entity_id`, `location_id`, `scene_key` | [legacy router arm](../world_engine/turn_router.py#L3640) | unknown |

<a id="capability-world-advance"></a>
### `world.advance`

Advance saved world time through the existing bounded scheduler.

Executor [`engine.advance_world`](../world_engine/turn_router.py). Domain `population_economy_politics_ecology`. [Local menu source](../standalone_player.py)
Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.
Declared writes `world_time`, `simulation_state`, `events`. Time owner `simulation`. The player requests a bounded interval. The scheduler owns actual advancement and consequences.

| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |
|---|---|---|---|---|---|---|---|
| `(whole capability)` | `minutes` | `activity_id`, `reason` | `activity_id` schema alternatives | provider resolves outcome | `activity_id` | [legacy router arm](../world_engine/turn_router.py#L3595) | scoped scenario |

- `world.advance`. Advance time and apply scheduled changes. The witnessed scene includes resource regrowth and an alarm. Copied-save Watch comparison and direct Play from the local window. Both cover a wait without an activity ID. [test_offline_watch_matches_local_wait_and_play_resumes](../tests/test_watch_offline.py#L73) · [test_workshop_review_and_read_only_help](../tests/test_c2_presentation.py#L58)

## Checklist backlinks

Each row links back to its related capability sections. The historical status and C0 trace describe the recorded row scope. Each operation and controller still needs evidence for its own scenario.

| Row | Related capabilities | Historical ledger | C0 source and scope |
|---:|---|---|---|
| <a id="checklist-row-7"></a>[7](PLAYER_LIFE_MASTER_CHECKLIST.md#L111) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L35) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [households](../world_engine/households.py) · [test](../tests/test_households_223.py) · retire or continue_successor -> _inherit_db and selected character switch · covered eligible named heir and undisputed assets |
| <a id="checklist-row-8"></a>[8](PLAYER_LIFE_MASTER_CHECKLIST.md#L115) | [`player.discovery.interact`](#capability-player-discovery-interact), [`player.interact`](#capability-player-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L36) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_discovery](../world_engine/player_discovery.py) · [test](../tests/test_player_discovery.py) · inspect -> _canonical_targets_db and safe local target projection · covered nearby visible people, terrain, structures and items |
| <a id="checklist-row-9"></a>[9](PLAYER_LIFE_MASTER_CHECKLIST.md#L117) | [`player.discovery.interact`](#capability-player-discovery-interact), [`rules.check`](#capability-rules-check) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L37) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_discovery](../world_engine/player_discovery.py) · [test](../tests/test_observation_choices.py) · listen or search -> _record_discovery_db saves actor findings · content hidden clues need authored targets and conditions |
| <a id="checklist-row-10"></a>[10](PLAYER_LIFE_MASTER_CHECKLIST.md#L118) | [`player.discovery.interact`](#capability-player-discovery-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L38) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_discovery](../world_engine/player_discovery.py) · [test](../tests/test_observation_choices.py) · read -> discovery journal and desktop document receipt · covered four configured document kinds, repeat reading and reopen |
| <a id="checklist-row-11"></a>[11](PLAYER_LIFE_MASTER_CHECKLIST.md#L119) | [`player.discovery.interact`](#capability-player-discovery-interact), [`player.knowledge.interact`](#capability-player-knowledge-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L39) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_knowledge](../world_engine/player_knowledge.py) · [test](../tests/test_knowledge_222.py) · journal -> _journal_db combines scoped beliefs and speech history · covered authored claims and recorded Boolean lies |
| <a id="checklist-row-12"></a>[12](PLAYER_LIFE_MASTER_CHECKLIST.md#L120) | [`player.discovery.interact`](#capability-player-discovery-interact), [`player.knowledge.interact`](#capability-player-knowledge-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L40) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_discovery](../world_engine/player_discovery.py) · [test](../tests/test_observation_choices.py) · search -> private finding and linked belief in actor journals · covered second selected actor cannot read first actor findings |
| <a id="checklist-row-13"></a>[13](PLAYER_LIFE_MASTER_CHECKLIST.md#L129) | [`player.interact`](#capability-player-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L41) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_public_player_object_interactions.py) · player.interact object actions -> _object_interaction_db changes scene and stock · covered reachable public features with configured actions |
| <a id="checklist-row-14"></a>[14](PLAYER_LIFE_MASTER_CHECKLIST.md#L133) | [`agency.affordance.execute`](#capability-agency-affordance-execute), [`player.discovery.interact`](#capability-player-discovery-interact), [`rules.check`](#capability-rules-check) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L42) | [design](../docs/ACTION_PROPOSALS.md) · [choice_discovery](../world_engine/choice_discovery.py) · [test](../tests/test_choice_discovery.py) · PlayerSession.suggest -> rank_choices then selected proposal approval · discovery only current choices and recognized wording reach approval |
| <a id="checklist-row-15"></a>[15](PLAYER_LIFE_MASTER_CHECKLIST.md#L137) | [`actor.move`](#capability-actor-move) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L43) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [travel_terms](../world_engine/travel_terms.py) · [test](../tests/test_travel_settlement.py) · actor.move -> journey_db prices pace and load before settle_db · covered linked walking and running with fatigue enabled |
| <a id="checklist-row-16"></a>[16](PLAYER_LIFE_MASTER_CHECKLIST.md#L138) | [`actor.move`](#capability-actor-move) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L44) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [travel_modes](../world_engine/travel_modes.py) · [test](../tests/test_advanced_travel.py) · actor.move pace -> mode_offers filters each leg before movement · content special movement needs matching link permissions |
| <a id="checklist-row-17"></a>[17](PLAYER_LIFE_MASTER_CHECKLIST.md#L139) | [`actor.move`](#capability-actor-move), [`player.construction.interact`](#capability-player-construction-interact) | [PARTIAL](CHECKLIST_001_055_EVIDENCE.md#L45) | [design](../docs/PLAYER_HOUSING_INTEGRATION_SPEC.md) · [construction](../world_engine/construction.py) · [test](../tests/test_constructed_interior_access.py) · structure completion -> _materialize_interior_db creates actor.move destinations · content owner entrances exist, general cave and tunnel networks unconfirmed |
| <a id="checklist-row-18"></a>[18](PLAYER_LIFE_MASTER_CHECKLIST.md#L140) | [`actor.move`](#capability-actor-move), [`space.route`](#capability-space-route) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L46) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [travel_terms](../world_engine/travel_terms.py) · [test](../tests/test_travel_settlement.py) · actor.move -> journey_db sums road, trail, river and off-road legs · covered authored connections, arbitrary cross-country steering outside scope |
| <a id="checklist-row-19"></a>[19](PLAYER_LIFE_MASTER_CHECKLIST.md#L141) | [`actor.move`](#capability-actor-move), [`space.route`](#capability-space-route) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L47) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [navigation](../world_engine/navigation.py) · [test](../tests/test_advanced_travel.py) · observe -> scout_db, actor.move -> arrive_db updates orientation · covered configured loss, shortcut, retreat and recovery |
| <a id="checklist-row-20"></a>[20](PLAYER_LIFE_MASTER_CHECKLIST.md#L142) | [`actor.move`](#capability-actor-move), [`space.route`](#capability-space-route) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L48) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [travel_selection](../world_engine/travel_selection.py) · [test](../tests/test_advanced_travel.py) · actor.move -> select_pace and movement settlement recheck fare and conveyance · covered configured mount, vehicle, ship and transit links |
| <a id="checklist-row-21"></a>[21](PLAYER_LIFE_MASTER_CHECKLIST.md#L143) | [`actor.move`](#capability-actor-move), [`space.route`](#capability-space-route) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L49) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [travel_terms](../world_engine/travel_terms.py) · [test](../tests/test_travel_settlement.py) · actor.move accepted_toll_gp -> journey_db access check then settle_db payment · covered authored border closure, permit and exact toll |
| <a id="checklist-row-22"></a>[22](PLAYER_LIFE_MASTER_CHECKLIST.md#L144) | [`actor.move`](#capability-actor-move), [`space.route`](#capability-space-route) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L50) | [design](../docs/MAJOR_06_EXPLORATION_IMPLEMENTATION.md) · [engine](../world_engine/engine.py) · [test](../tests/test_advanced_travel.py) · actor.move -> journey_db refresh before arrival and navigation update · covered generated two-leg geometry and atomic arrival |
| <a id="checklist-row-23"></a>[23](PLAYER_LIFE_MASTER_CHECKLIST.md#L151) | [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L51) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [activities](../world_engine/activities.py) · [test](../tests/test_public_player_survival_rest.py) · world.advance -> advance_wait_db invokes simulation boundaries · covered two one-day waits, longer timing equivalence unmeasured |
| <a id="checklist-row-24"></a>[24](PLAYER_LIFE_MASTER_CHECKLIST.md#L154) | [`rules.generic`](#capability-rules-generic) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L52) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [rules](../world_engine/rules.py) · [test](../tests/test_public_player_survival_rest.py) · rules.generic rest -> _recover_resources_db applies matching recovery policies · covered eligible short and long rests with replay |
| <a id="checklist-row-25"></a>[25](PLAYER_LIFE_MASTER_CHECKLIST.md#L157) | [`player.survival.interact`](#capability-player-survival-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L53) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [player_survival](../world_engine/player_survival.py) · [test](../tests/test_bootstrap_survival_integration.py) · elapsed time -> advance_db raises needs, consume spends provisions · covered enabled survival with real food and water effects |
| <a id="checklist-row-26"></a>[26](PLAYER_LIFE_MASTER_CHECKLIST.md#L161) | [`environment.interact`](#capability-environment-interact) | [PARTIAL](CHECKLIST_001_055_EVIDENCE.md#L54) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [environment](../world_engine/environment.py) · [test](../tests/test_v450_environment.py) · environment.interact ignite -> environment fire and smoke evolution · execution ignition exists, no connected camp setup and fuel upkeep shown |
| <a id="checklist-row-27"></a>[27](PLAYER_LIFE_MASTER_CHECKLIST.md#L162) | [`environment.interact`](#capability-environment-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L55) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [player_survival](../world_engine/player_survival.py) · [test](../tests/test_public_registered_survival.py) · world.advance -> _weather_stress_db and shelter checks affect exposure · covered cold, heat and shelter, gear variations unmeasured |
| <a id="checklist-row-28"></a>[28](PLAYER_LIFE_MASTER_CHECKLIST.md#L164) | [`rules.generic`](#capability-rules-generic) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L56) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [player_health](../world_engine/player_health.py) · [test](../tests/test_health_223.py) · survival consume -> treat_db matches medicine to condition · covered configured wound, poison and disease treatments |
| <a id="checklist-row-30"></a>[30](PLAYER_LIFE_MASTER_CHECKLIST.md#L166) | [`institutions.interact`](#capability-institutions-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L58) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [activities](../world_engine/activities.py) · [test](../tests/test_player_activity_lifecycle.py) · work_shift -> _interrupt_at_boundary_db then resume_shift_db settles remainder · covered paid work and construction across interruption and reopen |
| <a id="checklist-row-31"></a>[31](PLAYER_LIFE_MASTER_CHECKLIST.md#L171) | [`npc.dialogue.context`](#capability-npc-dialogue-context), [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L59) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [social_lifecycle](../world_engine/social_lifecycle.py) · [test](../tests/test_social_lifecycle.py) · social attempt -> introduction_db and deliver_social_offer_db for directions or help · covered visible destinations and eligible finite offers |
| <a id="checklist-row-32"></a>[32](PLAYER_LIFE_MASTER_CHECKLIST.md#L172) | [`player.social.interact`](#capability-player-social-interact), [`rules.check`](#capability-rules-check) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L60) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_social](../world_engine/player_social.py) · [test](../tests/test_public_player_social.py) · attempt -> _challenge and _deltas, negotiate settles voluntary barter · covered social attempts, barter needs a separate voluntary offer |
| <a id="checklist-row-33"></a>[33](PLAYER_LIFE_MASTER_CHECKLIST.md#L173) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L61) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_social](../world_engine/player_social.py) · [test](../tests/test_social_lifecycle.py) · attempt joke, insult, apologize or reconcile -> directed disposition update · covered local relationship repair and replay |
| <a id="checklist-row-34"></a>[34](PLAYER_LIFE_MASTER_CHECKLIST.md#L174) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L62) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [social_debts](../world_engine/social_debts.py) · [test](../tests/test_social_debts_222.py) · request_help with promise -> outstanding debt then settle on return · content promises need specific return terms and a willing lender |
| <a id="checklist-row-35"></a>[35](PLAYER_LIFE_MASTER_CHECKLIST.md#L175) | [`player.knowledge.interact`](#capability-player-knowledge-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L63) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_knowledge](../world_engine/player_knowledge.py) · [test](../tests/test_knowledge_222.py) · share_secret, spread_rumor or contradict -> knowledge_transfer updates listener belief · covered known claims and correction to original listener |
| <a id="checklist-row-36"></a>[36](PLAYER_LIFE_MASTER_CHECKLIST.md#L176) | [`player.interact`](#capability-player-interact) | [PARTIAL](CHECKLIST_001_055_EVIDENCE.md#L64) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_public_player_interaction_loop.py) · gift -> _gift_db transfers inventory and updates gratitude · execution reading configured letters does not provide message delivery |
| <a id="checklist-row-37"></a>[37](PLAYER_LIFE_MASTER_CHECKLIST.md#L177) | [`npc.dialogue.context`](#capability-npc-dialogue-context), [`player.interact`](#capability-player-interact), [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L65) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [social_lifecycle](../world_engine/social_lifecycle.py) · [test](../tests/test_social_lifecycle.py) · social attempt -> relationship changes and witness_reputation_db · covered directed metrics and witnessed local reputation |
| <a id="checklist-row-38"></a>[38](PLAYER_LIFE_MASTER_CHECKLIST.md#L178) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L66) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [social_lifecycle](../world_engine/social_lifecycle.py) · [test](../tests/test_social_lifecycle.py) · social attempt -> bond_for classifies changed disposition · covered friendship, rivalry, enmity and repair with local NPC |
| <a id="checklist-row-39"></a>[39](PLAYER_LIFE_MASTER_CHECKLIST.md#L179) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L67) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [households](../world_engine/households.py) · [test](../tests/test_households_223.py) · court, marry or separate -> apply_db checks age, stage and current consent · covered consenting configured adults and refusal |
| <a id="checklist-row-40"></a>[40](PLAYER_LIFE_MASTER_CHECKLIST.md#L180) | [`player.social.interact`](#capability-player-social-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L68) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [households](../world_engine/households.py) · [test](../tests/test_households_223.py) · form_household and support_dependent -> apply_db records membership and funding · covered adult household support, child-rearing outside evidence |
| <a id="checklist-row-41"></a>[41](PLAYER_LIFE_MASTER_CHECKLIST.md#L181) | [`institutions.interact`](#capability-institutions-interact), [`player.social.interact`](#capability-player-social-interact) | [PARTIAL](CHECKLIST_001_055_EVIDENCE.md#L69) | [design](../docs/EMERGENT_INSTITUTION_ADAPTER_CONTRACTS.md) · [training](../world_engine/training.py) · [test](../tests/test_emergent_public_institutions.py) · institutions.interact start_teaching -> lesson progress and Rules grant · consequence training and reconciliation lack a shared mentor and betrayal history |
| <a id="checklist-row-42"></a>[42](PLAYER_LIFE_MASTER_CHECKLIST.md#L182) | [`npc.dialogue.context`](#capability-npc-dialogue-context) | [PARTIAL](CHECKLIST_001_055_EVIDENCE.md#L70) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_companions](../world_engine/player_companions.py) · [test](../tests/test_companion_autonomy_integration.py) · public recruitment and elapsed time -> review_autonomy_db reads social memory · evidence voluntary withdrawal is narrower than independent NPC initiation and follow-through |
| <a id="checklist-row-43"></a>[43](PLAYER_LIFE_MASTER_CHECKLIST.md#L193) | [`economy.interact`](#capability-economy-interact), [`equipment.interact`](#capability-equipment-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L71) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [equipment](../world_engine/equipment.py) · [test](../tests/test_player_equipment_lifecycle.py) · market buy -> equipment.interact equip, use and unequip mutate real units · covered owned units, consumable use and charge depletion |
| <a id="checklist-row-44"></a>[44](PLAYER_LIFE_MASTER_CHECKLIST.md#L195) | [`player.possessions.interact`](#capability-player-possessions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L72) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [player_possessions](../world_engine/player_possessions.py) · [test](../tests/test_player_storage_ownership.py) · store or retrieve -> _transfer_db moves titled location inventory · covered four configured storage classes with actor isolation |
| <a id="checklist-row-45"></a>[45](PLAYER_LIFE_MASTER_CHECKLIST.md#L198) | [`economy.interact`](#capability-economy-interact), [`player.possessions.interact`](#capability-player-possessions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L73) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [property_lifecycle](../world_engine/property_lifecycle.py) · [test](../tests/test_property_223.py) · possessions lend and reclaim -> handover_db updates possession and title · covered accepted loans and recovery, borrowing, rent and gifts have separate witnesses |
| <a id="checklist-row-46"></a>[46](PLAYER_LIFE_MASTER_CHECKLIST.md#L199) | [`player.interact`](#capability-player-interact), [`player.possessions.interact`](#capability-player-possessions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L74) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [player_possessions](../world_engine/player_possessions.py) · [test](../tests/test_property_223.py) · mark, retrieve or restitute -> title checks and property holds · covered shared and stolen stock, abandonment and loss need storage witness too |
| <a id="checklist-row-47"></a>[47](PLAYER_LIFE_MASTER_CHECKLIST.md#L200) | [`equipment.interact`](#capability-equipment-interact), [`player.possessions.interact`](#capability-player-possessions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L75) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [travel_modes](../world_engine/travel_modes.py) · [test](../tests/test_advanced_travel.py) · actor.move -> mode_offers checks cargo limits on each selected leg · covered stricter carrier leg and public unload, reachability tested separately |
| <a id="checklist-row-48"></a>[48](PLAYER_LIFE_MASTER_CHECKLIST.md#L201) | [`equipment.interact`](#capability-equipment-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L76) | [design](../docs/ITEM_MAINTENANCE_POLICIES.md) · [equipment_maintenance](../world_engine/equipment_maintenance.py) · [test](../tests/test_player_equipment_lifecycle.py) · repair or recharge -> start_db reserves supplies and _settle_db restores unit · covered charge alternative only, ammunition-specific spending unconfirmed |
| <a id="checklist-row-49"></a>[49](PLAYER_LIFE_MASTER_CHECKLIST.md#L203) | [`equipment.interact`](#capability-equipment-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L77) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [property_lifecycle](../world_engine/property_lifecycle.py) · [test](../tests/test_property_223.py) · store then elapsed time -> expire_storage_db removes spoiled stock · covered configured storage expiry and separate equipment wear and breakage |
| <a id="checklist-row-50"></a>[50](PLAYER_LIFE_MASTER_CHECKLIST.md#L204) | [`player.organizations.interact`](#capability-player-organizations-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L78) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [item_logistics](../world_engine/item_logistics.py) · [test](../tests/test_inventory_223.py) · world.advance -> _process_target_db procures, market quote exposes reduced stock · covered NPC inventory and authorized guild procurement to location stock |
| <a id="checklist-row-51"></a>[51](PLAYER_LIFE_MASTER_CHECKLIST.md#L208) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L79) | [design](../docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md) · [player_jobs](../world_engine/player_jobs.py) · [test](../tests/test_employment_222.py) · work_offers -> accept_work_terms rechecks exact term and funding · covered acceptance option, counteroffers outside this path |
| <a id="checklist-row-52"></a>[52](PLAYER_LIFE_MASTER_CHECKLIST.md#L209) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L80) | [design](../docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md) · [player_jobs](../world_engine/player_jobs.py) · [test](../tests/test_employment_222.py) · accept_work_terms -> _settle_completed_activity_db pays for actual output · covered funded shift and piecework replay, worker and employer stock remain separate |
| <a id="checklist-row-53"></a>[53](PLAYER_LIFE_MASTER_CHECKLIST.md#L210) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L81) | [design](../docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md) · [work_contracts](../world_engine/work_contracts.py) · [test](../tests/test_employment_222.py) · accepted apprenticeship -> finish_db counts shifts and grants qualification · covered configured practice threshold with eligible local mentor |
| <a id="checklist-row-54"></a>[54](PLAYER_LIFE_MASTER_CHECKLIST.md#L211) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L82) | [design](../docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md) · [player_jobs](../world_engine/player_jobs.py) · [test](../tests/test_employment_222.py) · cancel_work_shift or resume_work_shift -> interrupted activity and settlement · covered cancellation, input failure and dismissal at settlement |
| <a id="checklist-row-55"></a>[55](PLAYER_LIFE_MASTER_CHECKLIST.md#L212) | [`player.business.interact`](#capability-player-business-interact) | [VERIFIED](CHECKLIST_001_055_EVIDENCE.md#L83) | [design](../docs/BUSINESS_LIFECYCLE_IMPLEMENTATION.md) · [player_business](../world_engine/player_business.py) · [test](../tests/test_business_staffing.py) · post_vacancy -> agency accepts, operate crosses npc_life.step_jobs_db payroll · covered E055 one funded vacancy, direct test added to automation in C0 |
| <a id="checklist-row-56"></a>[56](PLAYER_LIFE_MASTER_CHECKLIST.md#L213) | [`economy.interact`](#capability-economy-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L28) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [economy](../world_engine/economy.py) · [test](../tests/test_public_market_barter.py) · economy.interact quote/buy/sell/barter -> trade and barter settle stock and price differences · covered public local listings and fractional barter |
| <a id="checklist-row-57"></a>[57](PLAYER_LIFE_MASTER_CHECKLIST.md#L214) | [`player.business.interact`](#capability-player-business-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L29) | [design](../docs/BUSINESS_LIFECYCLE_IMPLEMENTATION.md) · [player_business](../world_engine/player_business.py) · [test](../tests/test_business_management.py) · set_market_prices -> EconomyKernel._quote_db prices later trades · covered owner pricing, workshop operation and separately configured inn terms |
| <a id="checklist-row-58"></a>[58](PLAYER_LIFE_MASTER_CHECKLIST.md#L215) | [`player.business.interact`](#capability-player-business-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L30) | [design](../docs/BUSINESS_LIFECYCLE_IMPLEMENTATION.md) · [player_business](../world_engine/player_business.py) · [test](../tests/test_starter_workshop_loop.py) · purchase/resume/operate -> producer consumes grain, upkeep debits owner, market sale credits proceeds · covered one generated workshop with opt-in operating costs |
| <a id="checklist-row-59"></a>[59](PLAYER_LIFE_MASTER_CHECKLIST.md#L216) | [`economy.interact`](#capability-economy-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L31) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [personal_finance](../world_engine/personal_finance.py) · [test](../tests/test_finance_223.py) · finances/borrow/repay/lend/pay_tax -> finance updates treasury, account and solvency · covered fixed local credit and tax, storage rent has a separate possession path |
| <a id="checklist-row-60"></a>[60](PLAYER_LIFE_MASTER_CHECKLIST.md#L217) | [`player.business.interact`](#capability-player-business-interact), [`player.possessions.interact`](#capability-player-possessions-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L32) | [design](../docs/BASE_MECHANISMS_PLAN_AND_REUSE.md) · [business_routes](../world_engine/business_routes.py) · [test](../tests/test_business_routes.py) · set_supply_agreement -> resolve_player_supply_db and EconomyKernel._supply_step_db dispatch paid stock · covered offered pinned routes with a character-owned destination |
| <a id="checklist-row-61"></a>[61](PLAYER_LIFE_MASTER_CHECKLIST.md#L218) | [`economy.interact`](#capability-economy-interact), [`player.business.interact`](#capability-player-business-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L33) | [design](../docs/PLAYER_LIFE_MASTER_CHECKLIST.md) · [commission_supply](../world_engine/commission_supply.py) · [test](../tests/test_commission_restock.py) · market buy and world.advance -> resolve_restock_db and economy supply dispatch restore workshop inputs · covered live shortage and funded restock, price pressure varies within a fixed base demand rate |
| <a id="checklist-row-62"></a>[62](PLAYER_LIFE_MASTER_CHECKLIST.md#L223) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L34) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_player_wilderness.py) · observe -> forage checks a local discovery and transfers finite node stock · covered eligible resource nodes, herbs and fuel depend on local content |
| <a id="checklist-row-63"></a>[63](PLAYER_LIFE_MASTER_CHECKLIST.md#L224) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L35) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_player_wilderness.py) · observe -> harvest with hunt/fish/trap consumes advertised resource nodes · execution a seen animal is not a harvest target and its body yields no linked drops |
| <a id="checklist-row-64"></a>[64](PLAYER_LIFE_MASTER_CHECKLIST.md#L230) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L36) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_player_wilderness.py) · harvest log/mine/quarry/excavate -> recheck permission and tool then debit node · covered opted-in methods with a bounded labor turn |
| <a id="checklist-row-65"></a>[65](PLAYER_LIFE_MASTER_CHECKLIST.md#L231) | [`player.wilderness.interact`](#capability-player-wilderness-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L37) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [simulation](../world_engine/simulation.py) · [test](../tests/test_wildlife_behavior.py) · harvest reduces resource_nodes.qty -> _stock restores eligible nodes on elapsed boundaries · covered finite depletion and configured regrowth or suppression |
| <a id="checklist-row-66"></a>[66](PLAYER_LIFE_MASTER_CHECKLIST.md#L232) | [`player.crafting.interact`](#capability-player-crafting-interact), [`player.possessions.interact`](#capability-player-possessions-interact), [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L38) | [design](../docs/PLAYER_LIFE_MASTER_CHECKLIST.md) · [player_crafting](../world_engine/player_crafting.py) · [test](../tests/test_material_chain.py) · log -> actor.move -> store/retrieve -> craft consumes the same two timbers at the mill · covered authorized warehouse and personal sawmill recipe in a configured scene |
| <a id="checklist-row-67"></a>[67](PLAYER_LIFE_MASTER_CHECKLIST.md#L233) | [`player.crafting.interact`](#capability-player-crafting-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L39) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [player_crafting](../world_engine/player_crafting.py) · [test](../tests/test_player_recipe_learning.py) · read or teaching -> Rules knowledge gates craft alongside station and tool checks · covered actor-specific learning and usable equipment for marked recipes |
| <a id="checklist-row-68"></a>[68](PLAYER_LIFE_MASTER_CHECKLIST.md#L237) | [`player.crafting.interact`](#capability-player-crafting-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L40) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [player_crafting](../world_engine/player_crafting.py) · [test](../tests/test_player_crafting_prerequisites.py) · craft -> recipe_once_for_owner_db debits ingredients and credits the character · covered six authored product categories with station, tool and qualification gates |
| <a id="checklist-row-69"></a>[69](PLAYER_LIFE_MASTER_CHECKLIST.md#L241) | [`player.crafting.interact`](#capability-player-crafting-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L41) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [player_crafting](../world_engine/player_crafting.py) · [test](../tests/test_craft_grades_224.py) · craft -> server grade selects standard, fine or scrap output in the inventory transaction · covered configured grades with controlled roll samples, no universal quality rule |
| <a id="checklist-row-70"></a>[70](PLAYER_LIFE_MASTER_CHECKLIST.md#L242) | [`equipment.interact`](#capability-equipment-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L42) | [design](../docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md) · [equipment_maintenance](../world_engine/equipment_maintenance.py) · [test](../tests/test_player_equipment_lifecycle.py) · repair -> timed maintenance consumes reserved materials and restores the equipment unit · discovery no matching player choices confirmed for modification, dismantling, salvage or recycling |
| <a id="checklist-row-71"></a>[71](PLAYER_LIFE_MASTER_CHECKLIST.md#L243) | [`player.business.interact`](#capability-player-business-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L43) | [design](../docs/PLAYER_LIFE_MASTER_CHECKLIST.md) · [commissions](../world_engine/commissions.py) · [test](../tests/test_commission_delivery.py) · place_commission -> prepare/finish -> dispatch_commission -> local pickup settles the balance · covered one supervised two-stage order per customer with shared inputs and direct freight |
| <a id="checklist-row-72"></a>[72](PLAYER_LIFE_MASTER_CHECKLIST.md#L248) | [`player.construction.interact`](#capability-player-construction-interact), [`player.housing.interact`](#capability-player-housing-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L44) | [design](../docs/PLAYER_HOUSING_INTEGRATION_SPEC.md) · [player_housing](../world_engine/player_housing.py) · [test](../tests/test_player_housing.py) · options/quote -> _validate_active_right_db checks a preissued character right · permission no established public purchase, lease, inheritance or claim grants the right |
| <a id="checklist-row-73"></a>[73](PLAYER_LIFE_MASTER_CHECKLIST.md#L249) | [`player.construction.interact`](#capability-player-construction-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L45) | [design](../docs/PLAYER_HOUSING_INTEGRATION_SPEC.md) · [player_housing](../world_engine/player_housing.py) · [test](../tests/test_player_housing.py) · quote/start -> _quote_db uses the issued lot and blueprint for placement · discovery scoped lot checks do not offer an independent terrain and environmental survey |
| <a id="checklist-row-74"></a>[74](PLAYER_LIFE_MASTER_CHECKLIST.md#L250) | [`player.construction.interact`](#capability-player-construction-interact), [`player.housing.interact`](#capability-player-housing-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L46) | [design](../docs/PLAYER_HOUSING_INTEGRATION_SPEC.md) · [player_housing](../world_engine/player_housing.py) · [test](../tests/test_player_housing.py) · quote/start/work -> _complete_property_db creates the home for occupancy · covered granted lot, escrowed materials, fee and timed labor |
| <a id="checklist-row-75"></a>[75](PLAYER_LIFE_MASTER_CHECKLIST.md#L253) | [`player.construction.interact`](#capability-player-construction-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L47) | [design](../docs/CONSTRUCTED_INTERIORS_STORAGE_INTEGRATION.md) · [player_construction](../world_engine/player_construction.py) · [test](../tests/test_public_workshop_crafting_chain.py) · start/work -> _complete_structure_db creates service and opted-in interior · covered four authored facility types, operation is a separate requirement |
| <a id="checklist-row-77"></a>[77](PLAYER_LIFE_MASTER_CHECKLIST.md#L259) | [`player.construction.interact`](#capability-player-construction-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L49) | [design](../docs/CONSTRUCTED_INTERIORS_STORAGE_INTEGRATION.md) · [construction_management](../world_engine/construction_management.py) · [test](../tests/test_construction_management.py) · pause/resume and repair/renovate/expand -> plan_db and apply_db enforce costed owner controls · covered eligible owner projects and completed structures |
| <a id="checklist-row-78"></a>[78](PLAYER_LIFE_MASTER_CHECKLIST.md#L260) | [`player.construction.interact`](#capability-player-construction-interact), [`player.housing.interact`](#capability-player-housing-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L50) | [design](../docs/CONSTRUCTED_INTERIORS_STORAGE_INTEGRATION.md) · [construction](../world_engine/construction.py) · [test](../tests/test_public_workshop_crafting_chain.py) · completed interior -> actor.move enters and craft checks the local workshop · discovery entry, housing occupancy and storage exist but no furnishing action confirmed |
| <a id="checklist-row-80"></a>[80](PLAYER_LIFE_MASTER_CHECKLIST.md#L262) | [`player.farming.interact`](#capability-player-farming-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L52) | [design](../docs/MAJOR_02_ECONOMY_IMPLEMENTATION.md) · [crop_lifecycle](../world_engine/crop_lifecycle.py) · [test](../tests/test_seasonal_crop.py) · prepare_soil/plant/irrigate -> seasonal maturity gates extraction at harvest · covered configured crop seasons and delayed maturity |
| <a id="checklist-row-81"></a>[81](PLAYER_LIFE_MASTER_CHECKLIST.md#L263) | [`player.farming.interact`](#capability-player-farming-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L53) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [crop_lifecycle](../world_engine/crop_lifecycle.py) · [test](../tests/test_farming_hazards.py) · world.advance -> apply_hazards_db records field damage, crop status and harvest reflect loss · covered configured blight, humid pests, storm and overripe field loss |
| <a id="checklist-row-82"></a>[82](PLAYER_LIFE_MASTER_CHECKLIST.md#L264) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L54) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [animal_husbandry](../world_engine/animal_husbandry.py) · [test](../tests/test_animal_husbandry.py) · house_animal/feed_animal/train_animal/breed_animals -> step_animal_husbandry_db resolves birth · covered eligible owned animals with finite fodder and pasture space |
| <a id="checklist-row-83"></a>[83](PLAYER_LIFE_MASTER_CHECKLIST.md#L265) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L55) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [animal_husbandry](../world_engine/animal_husbandry.py) · [test](../tests/test_animal_husbandry.py) · maintain_pasture -> grazing consumes fodder and collect_animal_product credits inventory · covered pasture replenishment and milk from eligible animals |
| <a id="checklist-row-84"></a>[84](PLAYER_LIFE_MASTER_CHECKLIST.md#L269) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L56) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_player_wilderness.py) · observe_wildlife -> local visible creatures become actor-private knowledge journal sightings · covered explicit living creature records and historical sightings |
| <a id="checklist-row-85"></a>[85](PLAYER_LIFE_MASTER_CHECKLIST.md#L274) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L57) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [wildlife_ecology](../world_engine/wildlife_ecology.py) · [test](../tests/test_wildlife_ecology.py) · world.advance -> step_wildlife_ecology_db updates behavior read by observe_wildlife · covered configured feeding, nesting, patrol and seasonal linked movement |
| <a id="checklist-row-86"></a>[86](PLAYER_LIFE_MASTER_CHECKLIST.md#L275) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L58) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [wildlife_ecology](../world_engine/wildlife_ecology.py) · [test](../tests/test_wildlife_ecology.py) · daily ecology -> _stock_db identifies shared prey and observe_wildlife reports finite feeding · covered competition for aggregate prey, no individual prey combat implied |
| <a id="checklist-row-87"></a>[87](PLAYER_LIFE_MASTER_CHECKLIST.md#L276) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L59) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_wildlife_encounter.py) · approach_wildlife -> _apply_wildlife_action resolves retreat or a configured hostile response · covered approach, retreat and attack outcomes, no independent evasion action established |
| <a id="checklist-row-88"></a>[88](PLAYER_LIFE_MASTER_CHECKLIST.md#L277) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L60) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [animal_husbandry](../world_engine/animal_husbandry.py) · [test](../tests/test_animal_husbandry.py) · tame_animal/train_animal -> handling and ownership checks gate changes in apply_db · covered eligible visible animals, unmarked and hidden targets excluded |
| <a id="checklist-row-89"></a>[89](PLAYER_LIFE_MASTER_CHECKLIST.md#L278) | [`player.wilderness.interact`](#capability-player-wilderness-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L61) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [wildlife_ecology](../world_engine/wildlife_ecology.py) · [test](../tests/test_succession_flora_223.py) · daily _grow_vegetation_db -> public_vegetation_db reports patch stages and canopy · covered local seedling, sapling and adult transitions without cross-patch dispersal |
| <a id="checklist-row-90"></a>[90](PLAYER_LIFE_MASTER_CHECKLIST.md#L279) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L62) | [design](../docs/LIVING_WORLD_EXPANSION_CONTINUATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_wildlife_behavior.py) · damage_habitat/protect_habitat -> stock recovery stops or resumes on subsequent days · covered configured habitat and stock rule with visible recovery |
| <a id="checklist-row-91"></a>[91](PLAYER_LIFE_MASTER_CHECKLIST.md#L280) | [`player.wilderness.interact`](#capability-player-wilderness-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L63) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [player_wilderness](../world_engine/player_wilderness.py) · [test](../tests/test_ecology_observation.py) · observe_wildlife -> _aggregate_wildlife_db projects stock separately from individual sightings · covered local visible otter and fractional trout stock, including replay after a day |
| <a id="checklist-row-92"></a>[92](PLAYER_LIFE_MASTER_CHECKLIST.md#L281) | [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L64) | [design](../docs/MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) · [simulation](../world_engine/simulation.py) · [test](../tests/test_standalone_wait.py) · desktop world.advance -> _stock regrows discovered wild mint shown after waiting · covered one approved day with local regrowth and reopened character isolation |
| <a id="checklist-row-93"></a>[93](PLAYER_LIFE_MASTER_CHECKLIST.md#L285) | [`player.interact`](#capability-player-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L65) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_player_interaction_adversarial.py) · sneak -> _opposed_stealth_db resolves a local attempt against one person · discovery single attempt only, no connected hiding, disguise or trespass choices confirmed |
| <a id="checklist-row-94"></a>[94](PLAYER_LIFE_MASTER_CHECKLIST.md#L286) | [`player.interact`](#capability-player-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L66) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_property_223.py) · pickpocket -> disputed item hold blocks gifting and restitute returns stock · discovery theft and direct restitution have a witness, no burglary or victim-led recovery flow confirmed |
| <a id="checklist-row-98"></a>[98](PLAYER_LIFE_MASTER_CHECKLIST.md#L290) | [`player.interact`](#capability-player-interact), [`player.justice.interact`](#capability-player-justice-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L70) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_public_crime_reporting.py) · detected pickpocket -> recorded local witness can report_crime and persist the report · covered recorded evidence and lawful witness reporting for theft |
| <a id="checklist-row-99"></a>[99](PLAYER_LIFE_MASTER_CHECKLIST.md#L291) | [`player.interact`](#capability-player-interact), [`player.justice.interact`](#capability-player-justice-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L71) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_public_crime_reporting.py) · investigate_crime -> claim_bounty checks the investigator and pays from jurisdiction funds · covered recorded suspect and funded local bounty |
| <a id="checklist-row-100"></a>[100](PLAYER_LIFE_MASTER_CHECKLIST.md#L292) | [`player.justice.interact`](#capability-player-justice-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L72) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [justice](../world_engine/justice.py) · [test](../tests/test_public_justice_settlement.py) · surrender/negotiate/comply -> case disposition settles restitution and releases matching custody · consequence case settlement exists, autonomous arrest through trial and sentencing remains unconfirmed |
| <a id="checklist-row-101"></a>[101](PLAYER_LIFE_MASTER_CHECKLIST.md#L293) | [`player.interact`](#capability-player-interact), [`player.justice.interact`](#capability-player-justice-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L73) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_justice](../world_engine/player_justice.py) · [test](../tests/test_public_justice_settlement.py) · case options -> surrender and negotiate reach Justice, custody gates attempt_escape · evidence concealment and escape attempts are registered but their full public outcomes need verification |
| <a id="checklist-row-102"></a>[102](PLAYER_LIFE_MASTER_CHECKLIST.md#L297) | [`combat.end`](#capability-combat-end), [`combat.start`](#capability-combat-start) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L74) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [engine](../world_engine/engine.py) · [test](../tests/test_public_npc_combat.py) · combat.start -> combat.end with withdraw checks turn, boundary and adjacent foes · discovery no general join-in-progress or precombat avoidance choice confirmed |
| <a id="checklist-row-103"></a>[103](PLAYER_LIFE_MASTER_CHECKLIST.md#L298) | [`combat.next`](#capability-combat-next), [`equipment.interact`](#capability-equipment-interact), [`rules.generic`](#capability-rules-generic) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L75) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [rules](../world_engine/rules.py) · [test](../tests/test_live_qa_combat_boundaries.py) · rules.generic resolve_activity -> owned strike resolves rolls, costs and target damage · covered attacker-owned authored activity with server resolution |
| <a id="checklist-row-104"></a>[104](PLAYER_LIFE_MASTER_CHECKLIST.md#L300) | [`rules.generic`](#capability-rules-generic) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L76) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [npc_combat](../world_engine/npc_combat.py) · [test](../tests/test_public_npc_pursuit.py) · combat.next -> _pursuit_path_db moves an NPC around blocked cells before attacking · evidence NPC pursuit exists, deliberate player use of cover and terrain together remains unconfirmed |
| <a id="checklist-row-106"></a>[106](PLAYER_LIFE_MASTER_CHECKLIST.md#L302) | [`combat.next`](#capability-combat-next), [`combat.start`](#capability-combat-start), [`player.companions.interact`](#capability-player-companions-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L78) | [design](../docs/COMPANION_COMBAT_IMPLEMENTATION.md) · [player_companions](../world_engine/player_companions.py) · [test](../tests/test_party_encounter.py) · accept_combat_role -> augment_public_combat_participants_db adds eligible allies to combat.start · covered one consenting companion and two opponents with persisted damaging turns |
| <a id="checklist-row-107"></a>[107](PLAYER_LIFE_MASTER_CHECKLIST.md#L308) | [`combat.end`](#capability-combat-end) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L79) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [npc_combat](../world_engine/npc_combat.py) · [test](../tests/test_public_npc_combat.py) · combat.next resolves pursuit and combat.end checks withdrawal from the edge · consequence no demonstrated morale-driven surrender or pursuit after withdrawal |
| <a id="checklist-row-108"></a>[108](PLAYER_LIFE_MASTER_CHECKLIST.md#L309) | [`combat.end`](#capability-combat-end), [`combat.next`](#capability-combat-next), [`rules.generic`](#capability-rules-generic) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L80) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [rules](../world_engine/rules.py) · [test](../tests/test_rules_kernel.py) · death saves -> stabilization or death, succession separately transfers eligible assets · evidence rules-level recovery and death do not establish a public rescue through possession settlement |
| <a id="checklist-row-109"></a>[109](PLAYER_LIFE_MASTER_CHECKLIST.md#L310) | [`player.companions.interact`](#capability-player-companions-interact) | [PARTIAL](CHECKLIST_056_112_EVIDENCE.md#L81) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_companions](../world_engine/player_companions.py) · [test](../tests/test_player_companions.py) · recruit -> _set_contract_db records consent and fee, follow_actor_move_db handles travel · content named guide and duty offers exist, distinct guard and specialist capabilities need qualification |
| <a id="checklist-row-110"></a>[110](PLAYER_LIFE_MASTER_CHECKLIST.md#L311) | [`player.companions.interact`](#capability-player-companions-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L82) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [party_logistics](../world_engine/party_logistics.py) · [test](../tests/test_party_logistics.py) · negotiate_terms -> apply_db pays agreed wages and distribute_party_sale_db splits later proceeds · covered bounded offers, share ceilings, refusal and duty restrictions |
| <a id="checklist-row-111"></a>[111](PLAYER_LIFE_MASTER_CHECKLIST.md#L312) | [`actor.move`](#capability-actor-move), [`player.companions.interact`](#capability-player-companions-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L83) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_companions](../world_engine/player_companions.py) · [test](../tests/test_party_logistics.py) · share_supply -> follow_actor_move_db carries entrusted items, accept_duty can pause following · covered custody across travel, paid work assignment has a separate companion duty check |
| <a id="checklist-row-112"></a>[112](PLAYER_LIFE_MASTER_CHECKLIST.md#L315) | [`player.companions.interact`](#capability-player-companions-interact) | [VERIFIED](CHECKLIST_056_112_EVIDENCE.md#L84) | [design](../docs/MAJOR_04_SOCIAL_IMPLEMENTATION.md) · [player_companions](../world_engine/player_companions.py) · [test](../tests/test_party_logistics.py) · social insult -> review_autonomy_db ends strained contracts and record_party_breach_db resolves custody · covered refusal, withdrawal and opted-in betrayal with distinct supply outcomes |
| <a id="checklist-row-113"></a>[113](PLAYER_LIFE_MASTER_CHECKLIST.md#L319) | [`player.organizations.interact`](#capability-player-organizations-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L11) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_organizations.py) · form/join/leave/disband -> organization memberships and collateral checks · covered local public player-founded associations only |
| <a id="checklist-row-114"></a>[114](PLAYER_LIFE_MASTER_CHECKLIST.md#L322) | [`player.organization_office.interact`](#capability-player-organization-office-interact), [`player.organizations.interact`](#capability-player-organizations-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L12) | [design](../docs/QA_SOCIAL_VILLAIN_COVERAGE.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_organizations.py) · invite -> _npc_willingness_db -> membership or refusal cooldown · execution invitations have no compensation or incentive terms |
| <a id="checklist-row-115"></a>[115](PLAYER_LIFE_MASTER_CHECKLIST.md#L323) | [`player.organization_office.interact`](#capability-player-organization-office-interact), [`player.organizations.interact`](#capability-player-organizations-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L13) | [design](../docs/POLITICAL_SUCCESSION_IMPLEMENTATION.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_organizations.py) · create_role/assign_role/set_rules/step_down -> role and leadership writers · covered explicit handoff only, government succession on death has separate evidence requirements |
| <a id="checklist-row-116"></a>[116](PLAYER_LIFE_MASTER_CHECKLIST.md#L326) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact), [`player.organizations.interact`](#capability-player-organizations-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L14) | [design](../docs/PLAYER_ORGANIZATION_CIVIC_CONNECTION.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_organization_resources_public_domain.py) · contribute_money/contribute_item -> _resource_mutation_db -> shared balances and inventory · execution voluntary contributions lack recurring dues and premises management |
| <a id="checklist-row-117"></a>[117](PLAYER_LIFE_MASTER_CHECKLIST.md#L327) | [`player.organizations.interact`](#capability-player-organizations-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L15) | [design](../docs/PLAYER_LIFE_MASTER_CHECKLIST.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_gatherings_223.py) · hold_meeting and other gatherings -> _hold_gathering_db -> payment and member memories · covered four event types with willing local members and leader authority |
| <a id="checklist-row-118"></a>[118](PLAYER_LIFE_MASTER_CHECKLIST.md#L328) | [`player.organizations.interact`](#capability-player-organizations-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L16) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_organization_objectives.py) · delegate_objective -> role objective -> daily agency employment reservation · covered eligible role holder and listed seek_paid_work objective |
| <a id="checklist-row-119"></a>[119](PLAYER_LIFE_MASTER_CHECKLIST.md#L330) | [`player.organizations.interact`](#capability-player-organizations-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L17) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [player_organizations](../world_engine/player_organizations.py) · [test](../tests/test_player_collective_goals.py) · delegate_objective -> agency publishes an authorized funded mission · consequence delegated work requires player initiation and does not establish autonomous schism or rivalry |
| <a id="checklist-row-120"></a>[120](PLAYER_LIFE_MASTER_CHECKLIST.md#L331) | [`player.organization_office.interact`](#capability-player-organization-office-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L18) | [design](../docs/MAJOR_03_CIVILIZATION_IMPLEMENTATION.md) · [organization_offices](../world_engine/organization_offices.py) · [test](../tests/test_standalone_civilization.py) · respond accept -> revalidate incumbent -> government role and faction leader · covered private appointment offer only, command requires separate eligibility |
| <a id="checklist-row-121"></a>[121](PLAYER_LIFE_MASTER_CHECKLIST.md#L338) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L19) | [design](../docs/LIVING_WORLD_218.md) · [civic_policy](../world_engine/civic_policy.py) · [test](../tests/test_campaign_endorsements.py) · petition/campaign/enact_law -> endorsement check -> enacted restitution limit · covered authored bill with willing signer, project funding has separate civic checks |
| <a id="checklist-row-122"></a>[122](PLAYER_LIFE_MASTER_CHECKLIST.md#L340) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L20) | [design](../docs/LIVING_WORLD_218.md) · [civic_policy](../world_engine/civic_policy.py) · [test](../tests/test_civic_expansion.py) · negotiate -> proposal response -> treaty, border_access_db and travel · covered configured bilateral terms and eligible vacant frontier transfers |
| <a id="checklist-row-125"></a>[125](PLAYER_LIFE_MASTER_CHECKLIST.md#L347) | [`population.inspect`](#capability-population-inspect) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L23) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [player_organization_civics](../world_engine/player_organization_civics.py) · [test](../tests/test_settlement_growth.py) · approve_project -> project completion -> housing, road and freight capacity · covered funded configured expansions, service project tested separately |
| <a id="checklist-row-126"></a>[126](PLAYER_LIFE_MASTER_CHECKLIST.md#L348) | [`population.inspect`](#capability-population-inspect), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L24) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [population](../world_engine/population.py) · [test](../tests/test_settlement_growth.py) · housing approval -> capacity contribution -> _plan_migration_db and _apply_migration_db · covered linked settlements with overcrowding and loss by departure |
| <a id="checklist-row-127"></a>[127](PLAYER_LIFE_MASTER_CHECKLIST.md#L349) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L25) | [design](../docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md) · [civilization_development](../world_engine/civilization_development.py) · [test](../tests/test_settlement_growth.py) · approve_project -> research completion -> adoption changes producer rate · covered configured specialization and separately funded institution formation |
| <a id="checklist-row-128"></a>[128](PLAYER_LIFE_MASTER_CHECKLIST.md#L350) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L26) | [design](../docs/LIVING_WORLD_221.md) · [state_formation](../world_engine/state_formation.py) · [test](../tests/test_state_formation.py) · establish_state/accept_dependency/recognize_rivalry -> government, tribute and faction relations · covered authorized charter and offered relationships |
| <a id="checklist-row-129"></a>[129](PLAYER_LIFE_MASTER_CHECKLIST.md#L351) | [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L27) | [design](../docs/LIVING_WORLD_221.md) · [warfare_logistics](../world_engine/warfare_logistics.py) · [test](../tests/test_warfare_logistics.py) · issue_order -> mobilization and apply_order_db -> treasury, gear and rations · covered authorized forces, ship crew wages and provisions have separate crew checks |
| <a id="checklist-row-130"></a>[130](PLAYER_LIFE_MASTER_CHECKLIST.md#L352) | [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L28) | [design](../docs/MAJOR_03_CIVILIZATION_IMPLEMENTATION.md) · [player_organization_warfare](../world_engine/player_organization_warfare.py) · [test](../tests/test_warfare_logistics.py) · issue_order -> strategy candidates -> Politics raid, deployment and siege resolution · covered two configured fronts, sovereign command and due defense |
| <a id="checklist-row-131"></a>[131](PLAYER_LIFE_MASTER_CHECKLIST.md#L355) | [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L29) | [design](../docs/LIVING_WORLD_221.md) · [warfare_logistics](../world_engine/warfare_logistics.py) · [test](../tests/test_warfare_logistics.py) · issue_order and daily step_db -> occupation, supply depletion and desertion · covered configured force logistics and recorded cohort losses |
| <a id="checklist-row-132"></a>[132](PLAYER_LIFE_MASTER_CHECKLIST.md#L356) | [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L30) | [design](../docs/LIVING_WORLD_221.md) · [player_organization_civics](../world_engine/player_organization_civics.py) · [test](../tests/test_state_formation.py) · approve_project after peace -> funded service replacement and restored capacity · covered observed occupation decline and player-initiated reconstruction |
| <a id="checklist-row-133"></a>[133](PLAYER_LIFE_MASTER_CHECKLIST.md#L360) | [`institutions.interact`](#capability-institutions-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L31) | [design](../docs/MAJOR_07_SETTING_RULES_IMPLEMENTATION.md) · [public_institutions](../world_engine/public_institutions.py) · [test](../tests/test_player_recipe_learning.py) · start_teaching -> training completion -> recipe knowledge gate also used by reading · evidence book and teacher checks leave practice and experience progression unjoined |
| <a id="checklist-row-134"></a>[134](PLAYER_LIFE_MASTER_CHECKLIST.md#L361) | [`player.advancement.interact`](#capability-player-advancement-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L32) | [design](../docs/SETTING_RULES_SETUP_BRIDGE_2026_09_15.md) · [player_advancement](../world_engine/player_advancement.py) · [test](../tests/test_setting_rules_setup_integration.py) · advance -> earned level check -> Rules grants and consumed choice · content qualification needs an authored track and sufficient XP, absent in classless starts |
| <a id="checklist-row-135"></a>[135](PLAYER_LIFE_MASTER_CHECKLIST.md#L367) | [`institutions.interact`](#capability-institutions-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L33) | [design](../docs/BASE_MECHANISMS_PLAN_AND_REUSE.md) · [civilization_development](../world_engine/civilization_development.py) · [test](../tests/test_settlement_growth.py) · approve_project -> research adoption -> local producer productivity · consequence adoption does not create a teachable technique or learner grant |
| <a id="checklist-row-136"></a>[136](PLAYER_LIFE_MASTER_CHECKLIST.md#L368) | [`equipment.interact`](#capability-equipment-interact), [`player.advancement.interact`](#capability-player-advancement-interact), [`rules.generic`](#capability-rules-generic) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L34) | [design](../docs/MAJOR_07_SETTING_RULES_IMPLEMENTATION.md) · [player_powers](../world_engine/player_powers.py) · [test](../tests/test_player_powers_223.py) · power_options -> rules.generic resolve_activity -> resource debit and ward · covered granted self-targeted activity with finite chakra |
| <a id="checklist-row-138"></a>[138](PLAYER_LIFE_MASTER_CHECKLIST.md#L370) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L36) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [public_institutions](../world_engine/public_institutions.py) · [test](../tests/test_mission_lifecycle.py) · accept_mission/refuse_mission/negotiate_mission/abandon_mission -> institution and escrow state · covered offered mission branch only, personal goal authorship is separate |
| <a id="checklist-row-139"></a>[139](PLAYER_LIFE_MASTER_CHECKLIST.md#L371) | [`institutions.interact`](#capability-institutions-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L37) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [quests](../world_engine/quests.py) · [test](../tests/test_mission_lifecycle.py) · actor.move -> movement conditions -> ford or ridge return objective · content route alternatives lack a combined ruin, mystery, rescue, escort and delivery scenario |
| <a id="checklist-row-140"></a>[140](PLAYER_LIFE_MASTER_CHECKLIST.md#L372) | [`institutions.interact`](#capability-institutions-interact), [`world.advance`](#capability-world-advance) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L38) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [quests](../world_engine/quests.py) · [test](../tests/test_mission_lifecycle.py) · movement and world.advance -> due node evaluation -> branch changes or deadline failure · covered original and negotiated deadlines with one escrow refund on failure |
| <a id="checklist-row-141"></a>[141](PLAYER_LIFE_MASTER_CHECKLIST.md#L373) | [`institutions.interact`](#capability-institutions-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L39) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [institutions](../world_engine/institutions.py) · [test](../tests/test_mission_lifecycle.py) · branch completion -> settle_mission_terminal_db -> currency and XP settlement · covered two authored return routes and replay-safe rewards |
| <a id="checklist-row-142"></a>[142](PLAYER_LIFE_MASTER_CHECKLIST.md#L377) | [`player.business.interact`](#capability-player-business-interact), [`player.farming.interact`](#capability-player-farming-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L40) | [design](../docs/QA_HOUSING_LIVELIHOOD_COVERAGE.md) · [player_farming](../world_engine/player_farming.py) · [test](../tests/test_player_farming.py) · work/pause/resume -> authorized extractor and timed harvesting · evidence farm controls cover individual tasks, sustained alternative livelihoods remain unqualified |
| <a id="checklist-row-144"></a>[144](PLAYER_LIFE_MASTER_CHECKLIST.md#L379) | [`player.organization_civic.interact`](#capability-player-organization-civic-interact), [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact), [`player.organizations.interact`](#capability-player-organizations-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L41) | [design](../docs/MAJOR_03_CIVILIZATION_IMPLEMENTATION.md) · [player_organization_warfare](../world_engine/player_organization_warfare.py) · [test](../tests/test_standalone_civilization.py) · take_command/issue_order -> sovereign scope and mobilization · permission incumbent appointment and strategy authority do not establish religious or revolutionary command |
| <a id="checklist-row-146"></a>[146](PLAYER_LIFE_MASTER_CHECKLIST.md#L381) | [`player.construction.interact`](#capability-player-construction-interact), [`player.housing.interact`](#capability-player-housing-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L43) | [design](../docs/PLAYER_HOUSING_INTEGRATION_SPEC.md) · [player_housing](../world_engine/player_housing.py) · [test](../tests/test_player_housing.py) · quote/start/work/occupy -> construction completion, ownership and occupancy · content housing scenario covers ordinary property only, no qualified lair use or operations |
| <a id="checklist-row-147"></a>[147](PLAYER_LIFE_MASTER_CHECKLIST.md#L382) | [`player.companions.interact`](#capability-player-companions-interact), [`player.organization_warfare.interact`](#capability-player-organization-warfare-interact) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L44) | [design](../docs/LIVING_WORLD_222.md) · [party_logistics](../world_engine/party_logistics.py) · [test](../tests/test_party_logistics.py) · recruit/negotiate_terms/share_supply -> paid agreements, custody and breach response · covered voluntary configured followers with refusal and withdrawal |
| <a id="checklist-row-149"></a>[149](PLAYER_LIFE_MASTER_CHECKLIST.md#L384) | [`player.justice.interact`](#capability-player-justice-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L46) | [design](../docs/MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) · [player_interactions](../world_engine/player_interactions.py) · [test](../tests/test_public_crime_reporting.py) · report_crime/investigate_crime -> suspect identification and bounty claim · consequence recorded witness and authority responses lack a linked rival or adventurer pursuit |
| <a id="checklist-row-150"></a>[150](PLAYER_LIFE_MASTER_CHECKLIST.md#L385) | [`player.social.interact`](#capability-player-social-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L46) | [design](../docs/QA_SOCIAL_VILLAIN_COVERAGE.md) · [justice](../world_engine/justice.py) · [test](../tests/test_public_justice_settlement.py) · surrender/negotiate -> case custody, restitution and release · consequence lawful release does not establish redemption, betrayal or defection |
| <a id="checklist-row-155"></a>[155](PLAYER_LIFE_MASTER_CHECKLIST.md#L398) | [`player.discovery.interact`](#capability-player-discovery-interact) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L50) | [design](../docs/REMAINING_SOCIAL_PRESENTATION_DELTA.md) · [turn_policy](../world_engine/turn_policy.py) · [test](../tests/test_v570_player_presentation.py) · turn_directives -> attach_turn_directives -> story and action-list instructions · presentation instructions alone cannot establish grounded prose in the delivered scene |
| <a id="checklist-row-156"></a>[156](PLAYER_LIFE_MASTER_CHECKLIST.md#L399) | [`space.route`](#capability-space-route), [`visual.cue`](#capability-visual-cue) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L51) | [design](../docs/REMAINING_SOCIAL_PRESENTATION_DELTA.md) · [engine](../world_engine/engine.py) · [test](../tests/test_player_presentation_contract.py) · build_image_cue -> equipped gear and local scene facts in the visual prompt · evidence cue checks do not compare rendered imagery with gear, weather and geography together |
| <a id="checklist-row-157"></a>[157](PLAYER_LIFE_MASTER_CHECKLIST.md#L400) | [`npc.dialogue.context`](#capability-npc-dialogue-context), [`player.knowledge.interact`](#capability-player-knowledge-interact), [`world.advance`](#capability-world-advance) | [PARTIAL](CHECKLIST_113_158_EVIDENCE.md#L52) | [design](../docs/EMERGENT_LIFE_GAP_LEDGER.md) · [standalone_living](../standalone_living.py) · [test](../tests/test_standalone_wait.py) · record_local -> per-actor local differences -> desktop scene on refresh · evidence observed local regrowth while waiting leaves travel away, return and plausible news untested |
| <a id="checklist-row-158"></a>[158](PLAYER_LIFE_MASTER_CHECKLIST.md#L401) | [`agency.affordance.execute`](#capability-agency-affordance-execute) | [VERIFIED](CHECKLIST_113_158_EVIDENCE.md#L53) | [design](../docs/MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) · [turn_router](../world_engine/turn_router.py) · [test](../tests/test_pbem_off_gameplay_chains.py) · resolve_turn -> dialogue, actor.move, economy.interact and world.advance -> reopened context · covered quest-free public play with PBEM policy disabled |
