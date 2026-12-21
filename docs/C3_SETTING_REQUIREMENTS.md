# C3 setting requirements

## Returning to collect an order

The [generator](../world_engine/generated_opportunities.py) checks a walkable return route on directional roads and an available operator at the destination. It allows for the return walk, dispatch, outbound freight and hourly settlement when setting the lease. The [prerequisite tests](../tests/test_c3_prerequisites_226.py) include a long road and an older profile. The broader isolated generation selection passed 31 tests.

The [desktop comparison](../benchmarks/test_c3_desktop_fulfillment.py) followed a normal and a custom start to pickup. Each order delivered two tools for 8 gp in total. Reopening retained the tools and removed the collection choice. [Observed sites](desktop_orders_226.json) include repeated visits, not 27 distinct settlements. This seven-test run overlaps earlier start checks. The two counts must be kept separate.

This source trace supports the first [C3 checklist row](PLAYER_LIFE_MASTER_CHECKLIST.md#c3--generate-worlds-that-support-play). It describes the World Engine working tree at base commit `542963cb10494e1694af03861b35594365df84a4`. Repository Librarian matched the base commit. Its C3 search returned no catalog rows, so the trace uses local source and named test cases. The tests linked here describe existing coverage.

## What reaches the player

**Generated freight.** A return walk of 400 hours and another 400 hours in transit exceed a 30-day rental. For a direct bidirectional link within the supported walking limit the [generator](../world_engine/procedural.py) uses the larger of 43,200 minutes and twice the rounded-up one-way minutes plus 62. That covers one minute to dispatch, up to 60 minutes to settle and one minute for strict expiry. The [comparison](../tests/test_c3_prerequisites_226.py) injects a long link into the generated graph, preserves the custom names and price, and checks a normal link and a prior profile. Alternative routes, one-way links and voluntary delays need separate checks.

The [site inventory](../world_engine/generated_opportunities.py) records residents even when no jobs were requested. A job needs a unique reference and a local employer. The [handoff checks](../tests/test_c3_offer_handoff.py) cover those constraints, a gift to a generated resident after reopening, and an order whose materials become hidden. Workshop setup ignores hidden stock. Preparing an accepted order checks visibility again. If those materials disappear from view, preparation stops and the customer can still cancel. The final comparison below extends coverage to the other starter profiles.

## Bootstrap entry points

The public [bootstrap brief](../app.py#L866) supplies defaults for seed, namespace and all counts. A creative brief can name and describe locations, factions and NPCs up to those counts. The generator assigns their IDs and fills omitted entries. The first location is the start. The optional spatial brief requires all three fields: starting terrain, its compatible climate, and a nearby or regional scale. The generated map must contain a viable land cell for the requested start. The public spatial modes all generate geography. A separate lower-level canonical import requires a trusted pack that covers the exact generated location IDs. [Brief models](../app.py#L794) · [Generation](../world_engine/procedural.py#L2204) · [Custom names and recovery](../tests/test_custom_setting_bootstrap.py) · [Terrain rejection and retry](../tests/test_spatial_setup_recovery.py).

The [public bootstrap handler](../app.py#L2660) checks for an existing bootstrap result before staging. It passes the selected profiles to the generator, validates the staged payload, dry-runs seven days, promotes, then returns the starting character and save. Promotion is owned by [Authoring](../world_engine/authoring.py#L2825). The desktop [create and resume paths](../standalone_player.py#L257) use the same handler. When the desktop receives no setup object, it explicitly adds four opt-ins: wildlife, a farm, an institution favor and a business offer. An ordinary HTTP setup defaults those four flags to false.

## Data required by feature

| Feature and scope | Minimum data and conditions used by the active generator | Existing check |
| --- | --- | --- |
| Map and starting character. Universal bootstrap requirements. | Generated location IDs and reachable links, a viable start when a spatial brief is supplied, and a starting character bound to that location. The profile can preserve authored names, identity and prose. Rules effects require their own authorized records. | [Custom setting bootstrap](../tests/test_custom_setting_bootstrap.py), [spatial retry](../tests/test_spatial_setup_recovery.py) |
| Unarmed combat. Generated baseline. | The Rules installer needs the marked starting character and its generated namespace. Deterministic training object and strike activity IDs must be available. Generated NPC combat checks generation ownership and body eligibility before granting an unarmed action. [Starter installer](../world_engine/rules.py#L243) · [NPC installer](../world_engine/rules.py#L386) | [Starter combat](../tests/test_generated_starter_combat.py), [NPC eligibility, owned attack and collision rollback](../tests/test_generated_npc_combat.py) |
| Basic economy, interactions and freight. Current public new-game content. | Local item and recipe IDs, finite stock and currency, market owner and location, and local service providers with eligible roles. Public freight requires an outbound route from the start, a market provider at each end, and an exact item ID. The generated provisions freight service binds the two operators, the destination depot, rental and shipping rates, and route capacity. [Generated freight setup](../world_engine/procedural.py#L2454) | [Local provider, lodging and closure flow](../tests/test_generated_local_services.py), [rent, ship, reopen and retrieve](../tests/test_player_shipping_authoring.py) |
| Demographics and employment. Public default human profiles. | Population cohorts at generated settlements and a validated life-stage table with initial shares, labor rates and birth and death rates. Local employment requires an explicit employer location and currency, shift length, capacity and wage terms. The generator rejects a location balance below wage × capacity. Real shifts still need eligible actors, time and funds. [Default profiles](../world_engine/living_defaults.py) · [Cohort expansion](../world_engine/procedural.py#L1632) · [Funded jobs](../world_engine/procedural.py#L2066) | [Public profile installation and legacy replay](../tests/test_living_expansion_bootstrap.py), [player payroll](../tests/test_player_payroll_chain.py) |
| Civilization. Public default human profile. | The generated civilization profile requires original WESPACE geography, at least one faction, a unique timber item and matching positive territorial control already installed by Politics at each location. Food policy uses named local market and food-item pairs. Road policies require a faction with at least two controlled locations. Expansion further needs a supported land biome, a unique provisions item, and eligible source population, reserve funds, food, materials and labor. Polity treasury preparation requires an eligible faction leader, at least two local faction members, matching control and enough existing local currency. [Preparation](../world_engine/civilization_defaults.py#L225) · [Installation](../world_engine/civilization_defaults.py#L291) | [Current station, road and polity flow and legacy profile boundary](../tests/test_living_world_defaults_v11.py) |
| Housing development right. Conditional starting opportunity on the civilization path. | A generated starting character and location, an installed timber item, an uncontested controller and a vacant development site. The right expires after 90 days. Building still needs the authored budget, timber, labor and time. The installer leaves an ineligible world playable. [Housing installer](../world_engine/player_housing.py#L1377) | [Generated right, conservation, public work and controller loss](../tests/test_player_housing.py) |
| NPC item autonomy. New-game default, independently switchable. | One consumable provisions item, local stock and eligible people. The citizen archetype needs a hunger definition. A station needs a living visible local operator, public inputs for one batch and a free producer slot. The economy recipe takes precedence over player cooking recipes with the same output. Older single unmarked recipes remain eligible. The production contract requires a humanoid with a hand. [Item preparation and installation](../world_engine/item_defaults.py#L54) | [Conservation and legacy behavior](../tests/test_living_world_defaults_v11.py) · [Wildlife and NPC production](../tests/test_c3_wildlife_production.py) |
| Player survival. New-game default, independently switchable. | A unique generated starting character and unique provisions item with exact authored nutrition and hydration metadata. In the current profile, fresh water receives a separate hydration effect when the payload includes that item. Promotion installs one player profile. [Survival preparation, validation and installation](../world_engine/survival_defaults.py#L65) | [Public consume and profile off](../tests/test_bootstrap_survival_integration.py) |
| Wild game. Optional setting content. | A current bootstrap payload with room for one more resource node, the start location, finite stock with a regeneration rule, and a wild-game item. Cooking links the game item to the existing provisions item. The optional named predator also needs room in the NPC budget and is skipped when an authored setting was supplied. [Wildlife generator](../world_engine/procedural.py#L2114) | [Public ecological observation](../tests/test_wildlife_ecology.py), [habitat and regrowth](../tests/test_wildlife_behavior.py). These are ecology scenarios, with seed breadth still open. |
| Farm. Optional starting property. | A spare resource slot, exact grain and water item IDs, a zero-stock crop node at the start and an extractor bound to the starting character. The player obtains seed and water from finite market stock. [Farm node](../world_engine/procedural.py#L1296) · [Ownership](../world_engine/procedural.py#L1685) | [Opt-in bootstrap, buying inputs, crop cycle and no retrofit](../tests/test_crop_authoring_bootstrap.py) |
| Institution favor. Optional local opportunity. | An existing starting market and operator, their faction, grain, an objective to give the grain to its beneficiary, and a funded reward. Generation requires 10 gp in an existing faction purse or transfers 10 gp from the starting location if there is no faction purse. Acceptance binds the character who must perform the objective. [Favor generation](../world_engine/procedural.py#L2496) · [Promotion](../world_engine/institution_mission_setup.py#L196) | [Funding, acceptance, real gift, settlement and replay](../tests/test_institution_favor_bootstrap.py) |
| Workshop sale and commission. Optional local opportunities. | Sale needs the starting gp market, location purse, provisions recipe and separately owned inactive producer. The current commission also needs an active public location-owned market with matching currency, an eligible outgoing delivery route, at least 4 gp in the location purse and 8 gp in the player's purse, two ore and two timber, and a living, visible, local human worker whose generated role permits commission work. Missing commission prerequisites can omit the commission while leaving the sale available. Restock links need an eligible route, public markets and listed goods at both ends. [Sale generation](../world_engine/procedural.py#L1583) · [Commission prerequisites](../world_engine/commission_setup.py#L36) · [Restock](../world_engine/commission_setup.py#L187) | [Opt-in sale and operation](../tests/test_starter_workshop_loop.py), [commission stages](../tests/test_commission_delivery.py), [restock](../tests/test_commission_restock.py) |
| Rules and teaching. Optional authored setting content through promotion. | A closed `WE-SETTING-RULES-SETUP-1.0` object for rules version `2014` or `2024`, with namespaced unique IDs, at least one object and a track, and one advancement for each supported level from 2 upward. An activity must reference a declared object. A progression binding needs a live eligible level-1 character. An offering needs an explicitly granted living educator at its exact location, a teaching duration and price, and an explicit waiver when free. The public creative brief accepts prose and identities. The authoring payload supplies this separate mechanical graph. [Validation](../world_engine/setting_rules_setup.py#L116) · [Promotion preflight](../world_engine/setting_rules_setup.py#L390) · [Authoring call](../world_engine/authoring.py#L3527) | [Authored instruction and earned advancement](../tests/test_setting_rules_setup_integration.py) |

The [current profiled start](../world_engine/procedural.py#L1738) includes three provisions in the canonical player inventory and 75 gp in the player purse. The [starter baseline test](../tests/test_generated_starter_baseline.py) checks the classless start and exact provisions. Farm ownership is an additional opt-in. The sale and favor create opportunities with their own costs and terms. Authored progression, knowledge, office, consent and inventory each need the corresponding provider's authority.

### Starting conditions and opportunities

The optional [origin](../world_engine/origins.py) is installed in the promotion transaction. It needs the starting character, their town, the generated item namespace and three distinct strengths. It sets the starting purse and personal account, changes the town reserve and adds the selected background and equipment goods. Imprisonment needs a jurisdiction. Political connections use a faction leader. A poor character has 1 gp and cannot buy an 8 gp commission. Use the live character's actual purse when deciding whether to offer it.

The internal [site manifest](../world_engine/generated_opportunities.py) includes generated bootstrap worlds with or without employment. It records the directed free-road path from the starting location, funded shift capacity, stocked listings and observable gathering nodes. Payroll is checked after founding and favor transfers. The [same wilderness rule](../world_engine/player_wilderness.py) excludes managed crops, concealed nodes and ineligible terrain. These counts describe starting supply before personal or runtime restrictions. They confer no access and stay out of the public bootstrap response. Check the separate workshop report for staffing, delivery and resupply.

| Comparison | Evidence and scope |
|---|---|
| Two seeds at six nodes and one node | [Site tests](../tests/test_c3_site_report.py) repeat each generation. They distinguish remote herbs from no gatherable node. The negative control closes the roads, removes postings and stock, and marks crops managed without altering the site during inspection. |
| Founding balance | A 352 gp wage at the first site of `c3-beacon-larch` is funded until 10 gp goes to a faction. The same seed with a 342 gp wage remains valid. Generation rejects the shortfall without printing money. |
| Prior engine | [Disposable migration](../scripts/check_c3_legacy_save.py) uses the engine stored at the pinned Git commit. Two opens on schema 32 preserve the selected slot, actor, location, revision and world time from schema 26. The two current views agree on inventory, balances, options and exits. This covers one generated save. |

## What happened on the road

[Two paired journeys](../tests/test_c3_remote_start.py) start at Juniper Gate with 75 gp and an available shift. Both follow the public walking choices to Larch Crossing and Stonehaven, observe when lost and resume at the destination. The six-node start has grain and timber, the one-node start only grain.

| Seed | Travel minutes per leg | Provisions stock at destination, six nodes / one node |
|---|---|---|
| `starter-workshop-receipt` | 20,187 and 13,150 | 5.345 / 5.345 |
| `c3-beacon-larch` | 17,058 and 18,396 | 2.184 / 2.154 |

In this run each site had one funded shift and one active NPC reservation on arrival. The player could buy provisions in all four journeys. Only the six-node worlds exposed medicinal herbs for harvesting. The paired test compares travel, scouting and the employment outcome. It checks each purchase against its own current price and inventory. The first diagnostic run found that equal stock across resource budgets was an invalid expectation. The different balances above are observations. They do not identify a specific economic cause.

### Nearby employment control

The character also asked to go on foot to the generated destination by its visible name. Local search and the scripted bridge returned the same walking option as the menu. Search left the scene and pending requests unchanged. The player took that route before looking for a shift.

In the [shorter journey](../tests/test_c3_nearby_work.py) Rin started poor with 1 gp. The existing forest setup used the nearby scale. Walking to the closest offered destination took 257 minutes. A shift was still available there. Rin worked 480 minutes at the posted wage and finished with 2 gp. Reopening preserved the slot, actor, destination, balance, time and revision. This exercises employment after travel. The nearby setting differs from the regional starts in other respects, so distance alone cannot explain the vacancies.

## Generated play beyond workshop orders

- [x] **Farm and wildlife.** [Two forest starts](../tests/test_c3_land_and_wildlife.py) used seed `starter-workshop-receipt`, three locations, six resources and no business sale. Both characters began with 75 gp. With the farm and wildlife enabled, the survey reported a hunting bird and wild game. Preparing soil took time, recorded a prepared cycle for the current character and removed the prepare action. With both switches off there was no starter field and neither sighting. Money, inventory, identity, revision and time survived reopening in both cases. This comparison changes two switches together. It does not isolate the effect of one switch on the other.
- [x] **Institution favor.** [A generated courier](../tests/test_c3_favor_delivery.py) used seed `institution-favor-witness` with three locations and one resource. The player waited for a real offer, accepted it, used the objective to choose a purchase and found the matching gift in bridge search. Staging preserved cash. Local approval transferred the requested item. Repeated approval returned the same receipt and reopening showed a single 10 gp reward over the post-purchase balance. The gift and mission were no longer available. No operation supplied reward amounts or created a recipient.
- [x] **Save migration.** The [historical save check](../scripts/check_c3_legacy_save.py) created a schema 26 world from `542963cb10494e1694af03861b35594365df84a4`. Both opens on schema 32 passed the integrity and identity checks. The resumed scene had 80 choices and one exit. Neither a new starter field nor a commission was added.

The desktop now shows the requested item and person in the acceptance label and the confirmed receipt. The [favor test](../tests/test_c3_favor_delivery.py) checks both against the public objective before finding the matching purchase and gift.

## C3 evidence

### Earlier desktop site comparison

- [x] [Site and visit records](desktop_sites_226.json) from eight passing tests cover nine generated configurations, 30 site entries and 28 distinct published states across the runs. Sites can repeat across configurations. A recorded state is a visit or change of options. An available route at generation is not a guarantee of work on arrival.

| What was compared | Result after promotion or arrival |
|---|---|
| Ordinary desktop start and explicit forest start | Both offered two tools for 8 gp. Placing the order opened preparation. Neither took payment at placement. |
| Poor origin | With 1 gp the character could see work. The 8 gp commission and the property purchase were unavailable. A 257-minute walk led to a paid 480-minute shift. Reopening preserved 2 gp. |
| Disabled business and unsupported terrain | No workshop commission appeared. A failed plains request left the prior slot usable with its original state. |
| Earlier sale profile | The sale remained available after reopening. No new commission appeared. This covers an old content profile on the current engine. |
| Generated favor | Buying the requested goods left 73.375536 gp. Delivering the gift and repeating approval left 83.375536 gp after reopening. |
| Remote Stonehaven, six nodes and one node | The settlement posted one shift. An NPC occupied it by arrival in both worlds. Both players could buy provisions. Gathering herbs was possible only in the six-node world. The other site reported `no_gatherable_node`. |

The [observer](../benchmarks/desktop_sites.py) records existing generator diagnostics and the current controller's operation IDs and staffing counts. It does not populate or correct a save. Run the following in the source checkout with a fresh disposable test directory and a new output file. The recorded scenarios used separate runs of these selections. An initial observer run failed because its reporting hook did not return the pytest report. Only the corrected runs above supplied results.

```powershell
python -B -m pytest -p benchmarks.desktop_sites --site-records reports/new-sites.jsonl tests/test_c3_starts.py tests/test_c3_nearby_work.py tests/test_c3_favor_delivery.py "tests/test_c3_remote_start.py::test_remote_town_remains_playable_at_both_resource_budgets[starter-workshop-receipt]"
```

The [independent profile comparison](../tests/test_c3_profile_independence.py) passed all four combinations of NPC item management and survival with seed `living-expansion-public-01`. The desktop preserved the selected actor, starting inventory less any consumed provision and original promoted payload on reopen. The item switch controlled production policies. The survival switch controlled food consumption. The civilization profile remained present in all four. These checks establish profile installation and player access on one seed.

The [forest comparison](../tests/test_c3_land_and_wildlife.py) also passed all four independent combinations of starter field and wildlife stock. The survey is available in both settings. Sightings and wild stock follow the wildlife switch. Preparing a real field follows the farm switch. The earlier two-case comparison above records the previous experiment.

The [workshop controls](../tests/test_c3_workshop_generation.py) compare three seeds and deliberately break prerequisites. [Desktop starts](../tests/test_c3_starts.py) cover orders under normal and explicit setup, a poor origin, rejection of unsupported terrain and an older content profile. The historical database exercise separately covers an actual earlier engine.

## Housing from an unfunded start

- [x] [Builder's Crossing](../tests/test_c3_housing_journey.py) used the generated right on seed `housing-promotion-seed`. An owner with zero timber could request a quote. Construction became available after four ordinary market purchases. The player approved the reservation of 10 gp and four timber. Four 240-minute work periods completed the project and consumed the reserved resources. The owner occupied and entered the home, reopened inside with the return exit available and replayed the original approval without another charge. This covers one eligible site. It does not establish availability at contested or fully occupied locations.

## NPC food production and player cooking

- [x] **Earlier public action run.** [December 21 operation checks](c3_226_dec21_operations.json) passed 104 tests across 53 files without skips in 744.29 seconds. [Execution records](C12_RUNTIME_ACTIONS.md) identify 257 distinct published operations across the three controllers. Counts by controller overlap. See [the earlier desktop sample](c2_226_dec21/review.json) for separate C2 presentation checks.

- [x] **Reopen across the station fix.** A separate Python process loaded the December 21 C2 source ZIP with SHA-256 `777bbed58eccdf2a6914ca0b6eebac94e88ad3068c533033ecb940531cab0809` and created a disposable Riverlands start with all four desktop opportunities enabled on seed `living-expansion-public-01`. The current code opened the same slot, retried the same bootstrap and opened the slot again. The saved payload hash stayed `1b0b0b4eacb414cb7f809bc7ec0f97bc33ac2c02fa48afa57627332959057127`. Identity, location, revision, time, inventory and money matched. The pre-fix save kept zero production policies and SQLite integrity passed. New games on this seed received stations.

See the [seven starts and published visits](c3_wildlife_sites_226.json). The observer recorded 21 site observations across two seeds. Of these, 18 had configured stations and three belonged to the item opt-out. A site outside a recorded visit has no evidence of a player journey in that run.

Enabling wildlife adds a player recipe with the same output as the town grain recipe. Previously the generator skipped every NPC station when two recipes had that output. New games use the existing `economy_recipe` marker. Two conflicting designations produce a setup error. Existing saves receive no new stations.

The internal site report records `npc_provisions_station` for the current human item profile. A configured station has a worker and a first batch of materials. Other outcomes are `no_local_operator`, `insufficient_inputs`, `producer_limit` and `no_economy_recipe`. A disabled or older profile omits the field. The report grants no rights and does not change the saved content digest. A station still needs a production decision and time to complete a batch.

With wildlife and item autonomy enabled, the [Riverlands test](../tests/test_c3_wildlife_production.py) observed a policy starting on day one and an NPC production event by day two. The town used two grain for one provision. The [forest test](../tests/test_c3_land_and_wildlife.py) took one wild game in an hour, reopened, and used that game to cook a provision in another hour. Both checks use disposable desktop saves.

## Named settings and access

- [x] [Provider roles](../tests/test_c3_provider_roles.py) compare service-seed with a market guard, a marshal, an assigned role and a genuine trader. A guard described as “Not a merchant” retains that identity. The fallback receives both the market and favor when no eligible trader was supplied.
- [x] [Favor registration](../tests/test_c3_favor_visibility.py) rejects hidden, ineligible and understocked setups before publishing a request. The long-name control retained a 412-character objective and resolved the named gift. Existing registered templates survived replay.
- [x] [Training](../tests/test_c3_authored_start.py) uses the trusted authoring path for an optional course. A character with 10 gp can inspect the catalog. Earning 2 gp unlocks the paid action. Sixty minutes of study unlocks the ability. A waiver uses its own terms. An inactive course stays unavailable even with funds. The public creative brief cannot grant powers by naming them.
- [x] [Combat](../tests/test_c3_generated_encounter.py) uses a resident from the generated scene and the starter strike. The published receipt was compared with actual HP changes and saved events. The opponent took a turn and reopening retained the result.

## Final generation checks

The [action replay](c3_final_operations_226.json) passed 104 checks in 53 files in 618.45 seconds, with zero failures, errors or skips. [Execution records](C12_RUNTIME_ACTIONS.md) cover 257 of 257 operations through at least one controller. The desktop witnessed 75, HTTP witnessed five and the turn router witnessed 195. Counts overlap. The tests use disposable local saves and do not establish live ChatGPT coverage.

| Isolated selection | Passed | Scope |
| --- | ---: | --- |
| Generation gate and recovery | 48 | Final roads, staffing, supplies, demand, recovery, setup and handoff controls |
| Desktop site observer | 10 | Starts, travel, work, favor and housing |
| End-to-end comparisons | 49 | Tool delivery, named providers, paid study, waiver, origin rehearsal, favor visibility and an encounter |
| Winter farming and hazards | 7 | Full month through the public interface, plus controlled seasonal and damage cases |

These are separate selections. Their coverage overlaps the action replay. The first gate run used a test credential that setup rejected. The demand probe also used the wrong market column. The current checks assert creation success before reading a slot and join the published listing to its real market owner. The Starlette test client emitted a deprecation warning.

The [final desktop observations](c3_final_sites_226.json) contain 10 passed scenarios, 12 generated configurations and five distinct seeds. The 39 site entries count repeated sites across configurations. The observer captured 52 published states, including repeated visits. All sites had a free route from the start. There were 36 staffed markets in the current configurations. The three sites in the earlier profile reported no assigned market worker or advertised job. Existing saves did not acquire those features.

| Scenario | Expected and observed |
| --- | --- |
| Poor character | An 8 gp order stayed unavailable at 1 gp. A nearby paid shift raised the balance from 1 to 2 gp after 480 minutes of work. |
| Remote settlement | Both seeds reached all three towns with each resource budget. The local job was taken by arrival. The market remained available. The remote herb node existed only with six nodes. |
| Demand and stock | With survival disabled, each town's water stock fell by its own daily demand over 24 hours. Reopening preserved the exact remaining stock and player inventory. |
| Winter farm | Severe weather removed 4.75 of five units. The field reported the damage before harvest. The harvest, inventory and reopened day 30 balance all agreed on 0.25. The previous assertion assumed a lossless crop. [Public crop journey](../tests/test_crop_authoring_bootstrap.py) · [Controlled hazards](../tests/test_farming_hazards.py) |
| Housing | The player reached a completed home with 44.255294 gp left after buying timber and paying for the work. The test also reopened inside. |
| Historical and custom starts | Closed roads and unsupported terrain gave retry instructions. The earlier workshop sale reopened without adding the new commission. |


[Starter prerequisites](../tests/test_c3_generation_gate.py) compare three, six and twenty settlements, including the optional starter profiles. Generation derives supply routes from the final directed map. An ordinary shipment and the road it uses must have equal travel time. The earlier six-hour provisional link on seed `c3-gate` differed from its 266.33629352-hour final road. A separate one-way control checks for phantom return shipments. Closing all roads returns a bounded setup reason. The same slot and seed accept a corrected map without dropping the 41-character Japanese name.

The internal site report counts reachable public sites, local market and lodging staff, stocked listings with positive initial demand, posted shifts, gatherable nodes and visible residents. Generation checks the actual balances after transfers. A site without a gathering node can still sell goods. Optional station and commission reports carry their own blockers. A vacancy can close while the player travels. The report never grants travel rights or reserves goods. Initial demand is a generator input. Civilization may later replace a food demand rate with its own policy.

[Origin rehearsal](../tests/test_c3_origin_rehearsal.py) installs the chosen background in a disposable copy before the clock runs. Public promotion checks that the same origin was rehearsed. The control rejects changed and omitted backgrounds. Failure to install leaves the player's campaign untouched. Existing trusted authoring calls can still omit rehearsal of an origin. This does not upgrade an old save or add starter content to it.

The [historical check](../scripts/check_c3_legacy_save.py) opened a schema 26 save from `542963cb10494e1694af03861b35594365df84a4` twice on schema 32. Both reads agreed on the inventory, balances, 193 choices and one exit.

C3 covers the generator and supported starting profiles listed above. The authority for optional content stays with its existing provider. New species mechanics, long-term autonomous decisions, full client coverage and release qualification retain their own requirements in 154, C4 and C7.
