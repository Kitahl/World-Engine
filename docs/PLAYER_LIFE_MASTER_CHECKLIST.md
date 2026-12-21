# World Engine 5.7 • Unified master checklist

**Desktop 5.7 · Action contract 2.27 · Save schema 32**  
Use this file for current priorities and status. Update it in place. Historical reports describe the builds they tested. Start with the [consolidation and integration checklist](#consolidation-and-integration-checklist).

## Player progress

**110 verified · 41 partial · 7 missing · 48 open out of 158**  
69.6% of player requirements have evidence within the recorded scope. The system and release sections have separate criteria and no overall completion percentage.

- **[x] Verified** means a recorded scenario demonstrated the stated behavior. Some scenarios use configured content or an earlier contract.
- **[ ] Partial** means part of the action works or part of its evidence is missing.
- **[ ] Missing** means the ledger has no demonstrated player path. Inspect the owner, scheduler, generated content and public choices before building anything.
- The evidence files for [1–55](CHECKLIST_001_055_EVIDENCE.md), [56–112](CHECKLIST_056_112_EVIDENCE.md) and [113–158](CHECKLIST_113_158_EVIDENCE.md) support these decisions. [Dot's index](DOT_CHECKLIST_INDEX.md) is a generated lookup. [2.23 notes](LIVING_WORLD_223.md) describe configuration and limits.

## What changed since the 2.15 continuation

- Party combat has a public multi-opponent and consenting ally scenario in row 106.
- Government vacancy handling has a [separate implementation record](POLITICAL_SUCCESSION_IMPLEMENTATION.md). Rows 115 and 120 cover specific leadership and appointment paths. Row 7 covers a player's heir. These answer different questions.
- [Payroll and operating costs](PRODUCTION_LIVING_CIVILIZATION_CHECKLIST.md) have funded payroll and separate workshop rent evidence. See rows 55–59 for business scope.
- In 2.23, rows 2, 3, 7, 28, 29, 39, 40, 45, 46, 49, 50 and 59 gained evidence. Health and family scenarios require suitable world data. Row 50 used existing procurement through the scheduler.

## Contract 2.26 implementation

- Row 61 and the first C5 shortage chain use the [hourly economy](../world_engine/economy.py) and [workshop supply policy](../world_engine/commission_supply.py). In new starter profile v4 an eligible town can buy two batches from the pickup town if a live order lacks one batch. The same generated world with sufficient stock or a cancelled order bought nothing. Profiles v1–v3 keep their previous setup. No new endpoint, ledger or save schema.
- In [the generated scenario](../tests/test_commission_restock.py) a purchase exhausted 21.56 ore. The public price rose again while stock stayed at zero. Unmet consumption increased pressure. The daily consumption rate stayed fixed. The town bought four ore at 01:00, the supplier received the same gold and the shipment arrived at 03:00. Consumption precedes the next order. Work resumed and paid one shift at 03:30. [Other controls](../tests/test_commission_competition.py) restored ore or timber by resale instead.
- [Limits](../tests/test_workshop_supply_limits.py) include one inbound shipment per input per order, a wholesale ceiling of twice base price, a supplier reserve of one batch and retained funds for two shifts. No transfer from a character on resupply. The town owns arriving materials even after cancellation. The scheduler uses the hour of departure for automatic freight. A second shortage can require local trade. Independent procurement beyond configured links, dedicated escrow and exclusive workforce allocation remain open.
- Row 66 reuses existing mechanics. [The mill scenario](../tests/test_material_chain.py) follows two logs from a finite stand through loaded travel and private storage, then reopens the save, retrieves the logs and saws four boards in 122 total minutes. This proves configured gameplay. Natural generation of equivalent sites needs separate evidence.
- [Terrain recovery](../tests/test_spatial_setup_recovery.py) gives a specific retry choice if no land cell matches the requested terrain. The same empty slot accepted a matching forest start. No substitution or change to other saves.

## Contract 2.25 implementation

- Row 71 uses [the business provider](../world_engine/player_business.py) and [commission coordinator](../world_engine/commissions.py). Enable `enable_starter_business_offer` on a suitable new game or configure a public workshop. Existing saves and earlier profiles receive no new orders. The order uses existing customer transaction receipts and shipment records.
- Ask “Can I commission two tools and have them delivered?” Review the destination and price. Approve placement once, then choose each supervised stage, dispatch, travel and collect locally. In the generated example the customer reimburses 2 gp for each 30-minute shift and pays 4 gp on collection. The worker earns 4 gp, the workshop nets 4 gp. Cancelling before dispatch keeps earned wages paid. Planning commits nothing.
- [Generated play](../tests/test_commission_delivery.py), [configured play](../tests/test_commission_authored.py), [stock and consent controls](../tests/test_commission_blockers.py) and [transport](../tests/test_commission_transport.py) cover the supervised path. One open order per customer. Inputs and delivered goods use shared stock. If another buyer depletes it, the order can wait for replenishment. No exclusive escrow or automatic resupply. The route must initially be public, direct, free and risk-free. A closure after dispatch leaves that shipment in transit under existing freight rules.
- P4 remains partial. Each shift commits atomically. Test interruption between shifts separately from a mid-shift interruption. Deadline, scrap and unattended worker decisions remain outside this pilot. Evidence covers isolated scenarios only.

## Contract 2.24 implementation

- Rows 69, 89, 117 and 136 now have focused public evidence. Row 137 covers self effects only. Use automation group `systems-224`. These are configured examples. Generated defaults and a full release run remain separate.
- Reuse the recipe inventory transaction, daily wildlife boundary, organization command ledger and Rules grants. Resource costs that resolve to the same pool are summed before checking unreserved stock.
- Final pass. Confirm actual default availability of graded recipes, plant patches, willing members and power grants before describing these as common to every setting. Keep automatic generation setting-specific.

## Release checks for 2.23

- [x] WE57_223_integrated_02 passed 42 isolated checks across six groups after correcting the compact-catalog test.
- [x] WE57_223_origins_03 passed 12 checks after the political introduction change. These overlap the previous run.
- [x] The 2.23 Windows package passed isolated extraction, player and bridge smoke checks. The published ZIP predates this documentation update.
- [ ] Run the complete suite on the final source and extracted build. Recheck current week, month, scale and migration behavior.
- [ ] Verify the graphical installation, local approval, receipt and resume in an actual ChatGPT Desktop session on a clean profile.
- [ ] Resolve or document the impact of the tzdata, lifespan and Starlette warnings. Review the runtime and backup requirements in EL-016.

## System work beyond individual player actions

See [the queue](MAJOR_SYSTEMS_IMPLEMENTATION_QUEUE_2026_09_16.md), [original 52-case report](MAJOR_SYSTEMS_QUALIFICATION_2026_09_16.md) and [desktop plan](DESKTOP_AND_SYSTEMS_PLAN.md). Each row below covers part of a wider area. No reliable full-plan percentage exists. Old reports and test names here are leads, not fresh execution receipts.

| Area and player IDs | Existing owner and connected examples | Still needs separate evidence or work |
|---|---|---|
| [Living world](MAJOR_01_LIVING_WORLD_IMPLEMENTATION.md) 23–30,84–92 | simulation.py schedules environment, population, employment and agency boundaries. Habitat and stock have separate rules. | Vegetation succession, broader ecosystem response, long-run scale and causal event parity. |
| [Economy](MAJOR_02_ECONOMY_IMPLEMENTATION.md) 43–83 | economy.py, player_jobs.py, player_possessions.py and item_logistics.py own balances, wages, title and procurement. | Quality, waste, multi-stage commissions, competing enterprise demand, generalized credit. |
| [Civilization](MAJOR_03_CIVILIZATION_IMPLEMENTATION.md) 113–132 | civilization_defaults.py, politics.py, organization_offices.py and warfare_logistics.py cover controlled sites, offices and forces. | Arbitrary sovereignty, rebellion, dues, independent strategy outside authored policies. |
| [Social life](MAJOR_04_SOCIAL_IMPLEMENTATION.md) 8–14,31–42,109–112 | Directed social history, player_knowledge.py, party_logistics.py and households.py. | General NPC-initiated relationships, off-screen correspondence and cross-generation household simulation. |
| [Combat and crime](MAJOR_05_COMBAT_CRIME_IMPLEMENTATION.md) 93–108 | npc_combat.py, justice.py and player_interactions.py handle server outcomes, reporting and consequences. | Tactical terrain, advanced maneuvers, arrest through release, pursuit and rescue chains. |
| [Exploration](MAJOR_06_EXPLORATION_IMPLEMENTATION.md) 15–22,72–83,151–157 | spatial.py, travel_selection.py, player_housing.py and ship_crew.py. | Generated interior breadth, tunnels, atlas continuity beyond supported routes, grounding images across changes. |
| [Setting rules](MAJOR_07_SETTING_RULES_IMPLEMENTATION.md) 133–137,152–154 | setting_rules_setup.py, rules.py and player_advancement.py import optional authored content. | Settings without content, resistance and counters, vehicles beyond transport, life support and species mechanics. |
| [Quests and continuity](MAJOR_08_QUESTS_PERSISTENCE_IMPLEMENTATION.md) 1–7,138–150,158 | quests.py and save slots own objectives and identity. Specific starts and succession can be configured. | Villain campaigns, opposition, lairs, staged objectives and persistent alternatives across years. |

## Expansion work

[Living-world expansion A–G](LIVING_WORLD_EXPANSION_CONTINUATION.md#L38), [civilization stages 1–8](AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md#L36) and [item stages 1–8](AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md#L40) overlap.

| Scope | Evidence in current source | Remaining boundary |
|---|---|---|
| A and D, civilization 1–2 | civilization_infrastructure.py, civilization_expansion.py and tests/test_civilization_expansion.py include roads and founding with physical and resource constraints. | Tunnel topology, broad terrain and annexation cases. |
| B, civilization 4 | civilization_polities.py and tests/test_civilization_warfare.py include policy-driven wars and occupation. The older future-work list predates these. | Existing territory and government prerequisites constrain formation. A player-led rebuild does not prove autonomous reconstruction. |
| C, civilization 3, items 1–6 | item_defaults.py enables bounded policies. item_management.py, item_policies.py, item_strategy.py and item_logistics.py use real stores and a scheduler. tests/test_inventory_223.py observes a market change. | Faction procurement can deliver to location stock. Do not assume an NPC or a faction inventory received it. General storage strategy, exclusive workforce allocation and arbitrary crafting remain open. |
| E, civilization 5 | civilization_culture.py and civilization_development.py support configured research and culture. | Open-ended invention and cross-setting diffusion. |
| F, items 7 | tests/test_base_creature_connections.py covers constrained creature behavior. | General caching, locomotion and species-specific planning. |
| G, civilization 6–8, items 8 | [CPU review](CPU_SCALABLE_WORLD_RESEARCH_REVIEW.md), [scheduler note](CPU_SCHEDULER_HARDENING_VERIFICATION.md), existing test_civilization_long_horizon.py and test_emergent_month_integration.py. | Current extreme-load, old-save upgrade and chunk equivalence checks, adaptive scale, graphical installation and real desktop ChatGPT approval. |


## Player Codex and final pass

Open **Codex** in the desktop window or press **F1**. Eight system overviews lead to 17 menus. Each article uses the requirement number below. Search by name, synonym or number. Help never issues an order. An article explains the recorded scope, and Play shows the choices for the current scene.

Maintain the three article files in world_engine (codex_life, codex_world, codex_adventure). After evidence changes run `scripts/plan_index.py --write` to refresh the menus, cautions and Dot index. The development audit checks for drift. Updating help earns no gameplay credit.

**Final pass after the remaining player work**. Treat the wider boundaries in both tables above as questions. Some paths may already exist under another name. For each, trace the owner, trigger, content prerequisites, player discovery and saved outcome before scheduling code.

- [ ] Living world and items. Recheck creature behavior, vegetation, storage, workforce, crafting and stock destinations including autonomous activity.
- [ ] Civilization and exploration. Recheck tunnels, interiors, sovereignty, reconstruction, invention and diffusion against current generated and configured worlds.
- [ ] Social, setting and adventure paths. Recheck household continuity, justice, special powers, opposition and multi-stage objectives.
- [ ] Check scale, save upgrades, timing equivalence and presentation separately. Compare the Codex with actual choices on clean and existing saves. Record evidence or defer the exact remaining gap here.

## Numbered player requirements

## Campaign and identity

1. [x] Create an original or adapted setting with consistent starting state.
   Verified named-setting HTTP bootstrap/scene/replay/reopen; canonical map
   fidelity and unrestricted content breadth are not implied.
2. [x] Create/select a character with background, abilities and possessions.
3. [x] Start poor, wealthy, indebted, employed, imprisoned or politically connected.
4. [x] Create independent slots and switch without crossing world/character state. Public
    lifecycle scenario: `tests/test_v540_save_slots.py` (5 passed, 2026-09-13).
5. [x] Save/reopen after meaningful world changes. Public lifecycle scenario:
    `tests/test_v540_save_slots.py` (5 passed, 2026-09-13).
6. [x] Recover a disconnected/interrupted session without duplicate effects. Public
    idempotent-turn scenarios: `tests/test_public_player_interaction_loop.py`
    (7 passed, 2026-09-13).
7. [x] Retire, die, inherit or continue through a successor.

## Observation and knowledge

8. [x] Inspect people, objects, buildings and terrain. Public canonical inspection
   fixtures in `tests/test_player_discovery.py` cover each class with PBEM off.
9. [x] Listen, search, examine clues and detect hidden features.
10. [x] Read signs, books, letters and records.
11. [x] Track facts, beliefs, rumors, lies and uncertainty separately.
12. [x] Discover a secret without leaking other actors' private knowledge.

    The `player.discovery.interact` provider exposes bounded, authored,
    actor-local inspect/read/search/listen targets, repeat-readable documents,
    private journals and optional beliefs linked only to pre-existing facts.
    Hidden, private, remote and missing targets collapse to one unavailable
    boundary; server-ledger checks and an eight-finding cap prevent caller-chosen
    outcomes and unbounded context. This does not yet make every world object,
    terrain feature, rumor or secret automatically discoverable.
13. [x] Open/close, push/pull, carry/place and activate ordinary objects.
    Public HTTP scenario: `tests/test_public_player_object_interactions.py`
    (3 passed, 2026-09-13) proves discovered, reachable scene-object actions,
    canonical inventory transfer, one-minute mutations, replay and save/reopen.
14. [x] Attempt free-form actions through supported mechanics rather than guessed verbs.

## Travel and physical movement

15. [x] Walk/run and vary pace, load and fatigue.
16. [x] Sneak, crawl, climb, jump, swim and dive where supported.
17. [ ] Enter/leave rooms, houses, caves, tunnels and other interiors.  **PARTIAL**
18. [x] Follow roads/trails/rivers or navigate cross-country.
19. [x] Become lost, scout, find a shortcut and retreat.
20. [x] Use mounts, vehicles, ships or public transport.
21. [x] Encounter borders, tolls, barriers and access restrictions.
22. [x] Keep map distance, terrain, travel duration and arrival state consistent.
    A generated two-leg route matches the measured road geometry, terrain
    and reopened arrival. A changed offer rolls back elapsed time and charges.
    Travel is atomic.

## Time, survival and health

23. [x] Wait briefly or spend days in downtime with bounded world catch-up.
    Public HTTP scenario: `tests/test_public_player_survival_rest.py` (2 passed,
    2026-09-13) advances exactly two bounded 1,440-minute downtime turns.
24. [x] Sleep, rest and recover only eligible resources. Public HTTP scenario:
    `tests/test_public_player_survival_rest.py` (2 passed, 2026-09-13) proves
    server-owned short/long-rest eligibility, recovery, replay and reopen.
25. [x] Eat/drink actual supplies and experience hunger/thirst. Public new-game
    scenario: `tests/test_bootstrap_survival_integration.py` advances the generated
    character into hunger/thirst, consumes authored provisions, charges one minute,
    conserves inventory and verifies the resulting state after reopen.
26. [ ] Camp, shelter, light a fire and maintain it.  **PARTIAL**
27. [x] Experience cold/heat, fatigue and environmental exposure. Public real-weather
    and shelter/reopen witnesses: `tests/test_public_registered_survival.py`.
28. [x] Treat wounds, poison and disease with actual resources.
29. [x] Sustain lasting injury, age or disability where enabled.
30. [x] Interrupt/resume long work with correct remaining time. Public job and
    construction witnesses: `tests/test_player_activity_lifecycle.py`.

## Conversation and relationships

31. [x] Introduce yourself, ask directions and request help.
32. [x] Persuade, negotiate, deceive, intimidate and reassure.
33. [x] Joke, insult, apologize and reconcile.
34. [x] Make promises, favors, agreements and social debts.
35. [x] Share secrets, spread rumors and contradict false claims.
36. [ ] Exchange gifts, letters and messages.  **PARTIAL**
37. [x] Build/lose trust, affection, respect and reputation.
38. [x] Form friendships, rivalries and enmities.
39. [x] Court consenting adults, marry or separate.
40. [x] Establish households, dependents and families where supported.
41. [ ] Mentor, learn from, betray or reconcile with another person.  **PARTIAL**
42. [ ] NPCs remember, initiate, refuse and pursue independent interests.  **PARTIAL**

    Current partial base: `tests/test_public_player_social.py` proves actor-safe
    discovery of living local NPCs and server-resolved introduce, persuade,
    deceive, intimidate, reassure, apologize and insult attempts. Only the NPC's
    directed disposition can change; no result compels consent, help, agreement,
    romance, information transfer or an NPC action. This supports parts of 31-33
    and 37 without claiming those broader conversation/life rows complete.

## Possessions and equipment

43. [x] Acquire, equip, use, consume and unequip actual items. Public lifecycle:
    `tests/test_player_equipment_lifecycle.py`.
44. [x] Store possessions in containers, homes, caches and warehouses. E044
    Public store/retrieve, ownership isolation, exact time, replay and reopen
    verified for all four configured storage kinds in `test_player_storage_ownership.py`.
45. [x] Lend/borrow, rent, gift and transfer ownership.
46. [x] Distinguish owned, stolen, shared, lost and abandoned property.
47. [x] Enforce weight, bulk, reachability and transport limits.
48. [x] Spend ammunition/charges; repair, recharge and maintain equipment.
    Charge-based lifecycle verified; ammunition-specific behavior is not claimed.
49. [x] Experience spoilage, wear, breakage and loss.
50. [x] NPCs and organizations use their actual inventories.

## Work and business

51. [x] Discover jobs and negotiate or accept terms.
52. [x] Work shifts, contracts and piecework; receive payment once.
53. [x] Apprentice, practice professions and gain qualifications.
54. [x] Quit, fail, be dismissed or interrupt/resume a job.
55. [x] Hire/supervise/pay workers. E055 verified a funded local vacancy and independent acceptance.
56. [x] Browse, quote, buy, sell and barter, including fractional goods. E056
57. [x] Operate a shop, inn, workshop or service business.
58. [x] Obtain inputs, produce output, pay overhead and earn revenue. E058
59. [x] Borrow/lend, repay debts, pay taxes/rent and face insolvency.
60. [x] Transport goods and establish supply agreements or trade routes.
61. [x] Experience shortages, competition, changing demand and prices.
    Existing demand pressure and new wholesale orders. See 2.26.

## Resources and production

62. [x] Forage, gather herbs/fuel and discover resource deposits. E062
63. [ ] Hunt, fish and trap actual supported resources/creatures. PARTIAL:  **PARTIAL**
    `tests/test_player_wilderness.py` proves actor-local, finite,
    metadata-authored `hunt`, `fish`, and `trap` resource-node methods with
    exact tools, permission, time, stock/inventory conservation, replay safety
    and no-NPC-target boundary. This does not claim an animal-population,
    prey-behaviour, tracking, or creature-combat system.
64. [x] Log, mine, quarry and excavate with permission/tools/labor. E064
65. [x] Deplete resources and observe recovery or lasting damage. E065
66. [x] Process, transport and store raw materials. Configured mill and warehouse.
67. [x] Learn crafting recipes and use real workshops/tools. E067
    Public reading/teaching persists canonical recipe knowledge; the combined
    read/reopen/craft test still rejects missing stations and real equipment
    units before allowing ingredient-consuming, timed crafting.
68. [x] Make food, medicine, clothing, tools, furniture and weapons.
    `tests/test_player_crafting_prerequisites.py` exercises all six authored
    profiles through public turns with real station/tool/qualification checks,
    conserved ingredients, exact 15-minute charges, replay and reopen.
69. [x] Produce quality variation, failed work and recoverable waste.
70. [ ] Repair, modify, salvage, dismantle and recycle.  **PARTIAL**
71. [x] Commission work and manage multi-stage production.
    One supervised order at an eligible workshop. See the 2.25 scope above.

## Land, buildings and farming

72. [ ] Buy/rent/inherit/claim land and establish legal access.  **PARTIAL**
73. [ ] Check terrain, space and environmental suitability.  **PARTIAL**
74. [x] Build a shelter or house with actual materials, labor and time. MyGPT
    `6aa651a5-4744-83e8-80f1-fba271fb69ad`: paid local timber + housing fee,
    four exact work sessions, completed and occupied; conservation reconciled.
75. [x] Build workshops, shops, storage and public facilities.
    Public four-facility build/reopen/interior-entry witness in
    `tests/test_public_workshop_crafting_chain.py`; not a claim that every
    business/service operation is available.
76. [ ] Construct roads, bridges, wells, walls, irrigation and tunnels.  **MISSING**
    The full requirement lacks a demonstration. [C0 recorded one public civic road approval and completion](C0_BASELINE_226.md#L23). Reuse that path. The other works still need their own evidence.
77. [x] Pause/resume, renovate, expand and repair construction.
78. [ ] Enter, furnish, occupy and use completed rooms/buildings.  **PARTIAL**
79. [ ] Sell/lease, abandon, demolish or inherit property.  **MISSING**
80. [x] Prepare soil, plant, irrigate and harvest seasonally. E080
81. [x] Experience pests, crop disease, weather damage and spoilage.
82. [x] Feed, house, breed and train domestic animals.
83. [x] Produce animal products and maintain pastures.

## Wildlife and ecology

84. [x] Observe wildlife grounded in stored or deterministically derived state.
    E084 `player.wilderness.interact:observe_wildlife` returns only local,
    explicitly authored, publicly visible creature NPCs. Executed observations
    now persist actor-private historical sightings in the knowledge journal;
    options/planning remain read-only. Daily movement and feeding have separate evidence below.
85. [x] Track feeding, territorial behavior, nesting and migration.
86. [x] Observe predator/prey and competition dynamics.
87. [x] Approach, frighten, evade or be attacked by wildlife.
88. [x] Tame/train only eligible creatures using supported mechanics.
89. [x] Observe vegetation growth, reproduction and succession.
90. [x] Protect, exploit or damage habitat with downstream consequences.
91. [x] Distinguish aggregate ecology from simulated individual animals. E091
92. [x] Watch changes occur while the player does nothing. E092 verified wild resource regrowth during a wait.

## Crime and justice

93. [ ] Hide, trespass, disguise and evade detection.  **PARTIAL**
94. [ ] Pickpocket, steal, burgle and recover stolen property.  **PARTIAL**
95. [ ] Pick locks and bypass actual security.  **MISSING**
96. [ ] Smuggle, defraud, forge or sabotage where supported.  **MISSING**
97. [ ] Commit assault/homicide and persist the victim's outcome.  **PARTIAL**
98. [x] Leave evidence, acquire witnesses and trigger reports. E098
99. [x] Investigate crimes, identify suspects and collect bounties. E099
100. [ ] Face arrest, trial, restitution, imprisonment or exile.  **PARTIAL**
101. [ ] Escape, surrender, conceal involvement or negotiate resolution.  **PARTIAL**

## Combat and companions

102. [ ] Start, join, avoid and escape combat.  **PARTIAL**
103. [x] Use owned attacks and abilities with authoritative rolls/costs. Public
     authoritative-combat witness: `tests/test_live_qa_combat_boundaries.py`.
104. [ ] Move, pursue, use cover and exploit terrain.  **PARTIAL**
105. [ ] Grapple, restrain, shove, disarm and incapacitate where rules allow.  **PARTIAL**
106. [x] Fight with allies and multiple opponents.
     SOURCE UPDATE, CONTRACT 2.15, UNVERIFIED: one controlled character plus
     1..8 opponents and up to four explicitly consenting companions are connected
     through canonical Rules-owned NPC turns. Server-frozen sides, readiness,
     bounded turn processing and multi-opponent withdrawal are implemented.
     See COMPANION_COMBAT_IMPLEMENTATION.md; no new test or MyGPT claim.
107. [ ] Handle morale, surrender, retreat and pursuit.  **PARTIAL**
108. [ ] Stabilize, rescue, heal, die and resolve aftermath/possessions.  **PARTIAL**
109. [ ] Recruit companions, guards, guides and specialists.  **PARTIAL**
110. [x] Negotiate shares, wages, duties and boundaries.
111. [x] Travel as a party, share supplies and assign tasks.
     A companion carries entrusted supplies across a public trip. Reopening
     preserves custody. A separate paid duty pauses following.
112. [x] Handle refusal, loyalty, desertion and betrayal.

## Organizations and political life

113. [x] Join/leave/found/dissolve a guild, company, cult or movement. MyGPT
     `test_public_join_leave_form_and_disband_are_actor_bound_and_persist`
     proves the actor-bound public lifecycle and reopen persistence.
114. [ ] Recruit members with consent, incentives and independent motives.  **PARTIAL**
115. [x] Establish ranks, leadership, rules and succession. Verified explicit
     leadership handoff only. Automatic government death-triggered succession
     is now source-connected but unverified; see POLITICAL_SUCCESSION_IMPLEMENTATION.md.
116. [ ] Collect dues/donations, own premises and manage shared funds/items.  **PARTIAL**
117. [x] Hold meetings, ceremonies, performances and festivals.
118. [x] Delegate organizational work and pursue collective goals. Verified
     server-listed paid-work delegation; arbitrary group objectives are not claimed.
119. [ ] Experience schisms, rivalries and autonomous organizational activity.  **PARTIAL**
120. [x] Gain citizenship, office, patronage or political influence. E120 verified office acquisition.
     The optional trusted office content
     connects existing polity objectives to NPC Agency proposals and a private
     player accept/refuse action. Acceptance reuses canonical membership,
     government-role and faction-leader writers. No elections, citizenship,
     general political influence, free sovereignty or automatic command grant
     is implied. Existing saves receive no unsolicited policies or appointments.
121. [x] Petition, campaign, legislate, administer and fund public works.
     Contract 2.16 verifies officeholder approval of a funded Watch Post. Contract 2.17 adds enforceable restitution limits. Contract 2.18 adds petition and endorsement requirements.
122. [x] Negotiate treaties, borders, access, alliances and peace.
     Payment counteroffers, peace, alliances and border entry are covered. Frontier transfers are restricted to eligible unoccupied posts.
123. [ ] Rebel, defect, establish independence or support a government.  **PARTIAL**

## Civilization and warfare

124. [x] Found settlements with land, population and resource costs. E124
125. [x] Expand housing, services, production and infrastructure.
126. [x] Attract migrants and face overcrowding/depopulation.
127. [x] Develop institutions, technology and economic specialization.
128. [x] Form states, dependencies and rival powers.
129. [x] Recruit/equip/pay/supply armies and crews.
130. [x] Raid, defend, besiege and conduct campaigns.
     Public commands run a raid and siege on two fronts of one war.
     Commands require an authorized office and an authored strategy.
131. [x] Disrupt supply, suffer desertion and manage occupation.
132. [x] Reconstruct after conflict and observe autonomous rise/decline.

## Learning, powers and adventures

133. [ ] Learn through practice, teachers, books and experience.  **PARTIAL**
134. [ ] Gain advancement, qualifications and server-owned abilities.  **PARTIAL**
     The level 2 setting rules test verified that `player.advancement.interact` derives
     the next authored level from earned entitlement and grants through Rules.
     Opted-in institution missions snapshot a bounded authored XP reward at
     acceptance and settle it once. Default classless worlds still require an
     authored advancement track; no free XP, levels or abilities are inferred.
135. [ ] Research technology or techniques and teach others.  **PARTIAL**
136. [x] Use setting-specific magic/chakra/technology with prerequisites/costs.
137. [ ] Counter, resist and investigate special powers.  **PARTIAL**
138. [x] Accept/refuse/negotiate/abandon missions or create personal goals.
139. [ ] Explore ruins, solve mysteries, rescue, escort and deliver.  **PARTIAL**
140. [x] Meet or miss deadlines; objectives change as the world changes.
141. [x] Resolve goals through multiple approaches and persist rewards/consequences.

## Alternative lives and villain campaign

142. [ ] Live as a farmer, artisan, merchant, scholar, healer or innkeeper.  **PARTIAL**
143. [ ] Live as an outlaw, fugitive, hermit, performer or explorer.  **PARTIAL**
144. [ ] Lead a guild, religion, revolution, army or state.  **PARTIAL**
145. [ ] Become a D&D villain without receiving unearned powers/resources.  **PARTIAL**
146. [ ] Build/occupy a lair through the same property/construction mechanics.  **PARTIAL**
147. [x] Recruit/pay/supply followers or minions with independent agency.
148. [ ] Plan an evil objective with costs, stages, interruptions and failure.  **MISSING**
149. [ ] Face witnesses, authorities, rivals and adventuring opposition.  **PARTIAL**
150. [ ] Betray, defect, surrender, seek redemption or negotiate peace.  **PARTIAL**

## Setting-specific transport and presentation

151. [x] Sail/navigate, maintain ships and manage crews where applicable.
152. [ ] Operate vehicles, machines, communications and hacking where applicable.  **MISSING**
    [C0 recorded authored vehicle travel and cargo checks](C0_BASELINE_226.md#L24). Vehicle operation beyond transport and the other setting-specific actions remain open.
153. [ ] Explore space and manage life support only in supported settings.  **MISSING**
154. [ ] Apply unusual species/environment rules consistently.  **PARTIAL**
     - [x] Use the same supported species profile for a playable character and an independent creature. Bind it at creation and keep it through selection, save, migration and reopen. An ancestry label alone does not enable a profile. Explain unsupported requests before starting. Preserve existing characters and explicitly supported exceptions.
     - [x] Derive anatomy, manipulators, equipment, carrying and caching limits, locomotion, terrain access, diet, hunger, thirst, shelter and environmental tolerances from that profile and life stage. Use valid starting resources and rights. A stray dog must not inherit human hands, a purse, a farm or permission to trade.
     - [x] Limit perception, communication, remembered knowledge and available actions to the actor's senses and abilities. Include scent trails, tracking and territorial signs where supported. Enforce the same limits at discovery, planning and execution through every controller. Reject direct attempts to bypass them without spending time or resources.
     - [ ] Model bonds with people and animals, pack membership and rank, territory, reproduction, dependent young, growth, aging and death. Verify player and autonomous cases under C4 and C7. Keep individual actors distinct from aggregate ecology.
155. [ ] Receive state-grounded novel prose plus actionable location/options list.  **PARTIAL**
156. [ ] Receive images/maps consistent with actual gear, weather and geography.  **PARTIAL**
157. [ ] Return to places and learn changes through plausible news/observation.  **PARTIAL**
158. [x] Continue free-form play with no active quest or prescribed storyline. MyGPT
     `test_dialogue_move_trade_wait_and_context_reopen_work_with_policy_off`
     proves a public no-quest dialogue/move/trade/wait chain with PBEM policy off.


## Before closing a requirement

Use [the original emergent-life register](EMERGENT_LIFE_GAP_LEDGER.md) and [source review](SYSTEM_PLAN_CROSSWALK.md) to locate EL-001 through EL-016. Keep independently generated goals, event-to-belief propagation, interruption coverage and scale qualification open until demonstrated.

For each change identify the existing owner, public action, permissions, costs, downstream effects, replay and reopen evidence. Test autonomous behavior without directing the decision. Check generated defaults separately from specially configured examples. Update the matching evidence entry and master label together. Regenerate the derived index with `scripts/plan_index.py --write` and check it with `scripts/development_workflow.py --audit`.

## Consolidation and integration checklist

**Goal.** A player can ask for an ordinary goal, discover a real path to it, act, see the world respond and return later to the same consequences. Eligible NPCs and institutions can pursue their own goals under the same physical and economic rules. Keep the player's decisions under player control.

**Baseline.** Desktop 5.7, contract 2.24, schema 32. Git `542963cb10494e1694af03861b35594365df84a4` plus local changes on `claude/v5.1.0-pywebview-ui-adaptation`. Librarian maps the committed revision only. The local [2.24 report](../reports/checklist_runs/WE57_224_systems02/report.json) covers 16 focused checks. Keep the source fingerprint with the report if transferring it. The [system crosswalk](SYSTEM_PLAN_CROSSWALK.md) and [earlier discovery design](UNIFIED_DISCOVERY_IMPLEMENTATION_2026_09_15.md) identify existing code to inspect. Their historical status labels require a fresh check.

**Work order.** Run C0 once per baseline. Apply the accounting and regression safeguards from the first change. Apply C1–C6 to one workshop order first. Repeat for each work package below. Run C7 across the integrated build. Keep engineering checks separate from the 158 player requirements.

**Next at 2.26** — The [C1 record](C1_ENGINE_EVIDENCE.md) covers the shared player boundary. Use the [C2 index](ACTION_CONTROLLER_INDEX.md) and [C3 site record](C3_SETTING_REQUIREMENTS.md) for C4 decisions. Trace unknown operations, live desktop conversation and illustration delivery separately. Keep P4 interruption work open through C5 and C6.

### How to decide what to build

Treat a player request as a scenario that can exercise several mechanics. Before adding a verb, follow the [base mechanisms plan](BASE_MECHANISMS_PLAN_AND_REUSE.md), [system crosswalk](SYSTEM_PLAN_CROSSWALK.md) and [row evidence](DOT_CHECKLIST_INDEX.md). Record four separate findings for each scenario.

| Question | Evidence to collect | First repair if it fails |
|---|---|---|
| Does the mechanic exist? | Identify the owner of persistent state and the function that can change it. | Extend the owner only if the required rule is absent. |
| Is it connected? | Trace a real request or autonomous decision to that function and its receipt. | Repair the first missing choice, permission check, adapter or consumer. |
| Does an ordinary world enable it? | Find reachable prerequisites in a fresh, supported setting. Compare a configured example. | Fix generation, placement or dependencies. Preserve legitimate scarcity and setting limits. |
| Does it change play? | Show a later decision, opportunity or cost that differs when the cause is removed. | Trace the event, observer and response. Check whether inaction is justified. |

Prefer a repair that serves several scenarios. Keep specialist rules where outcomes genuinely differ. Use the following examples as design probes within the existing packages. They carry no new completion credit.

| Player goal | Reuse first | Evidence that the parts interact |
|---|---|---|
| Start a cult | Beliefs, organizations, recruitment, influence and authority | A recruit can refuse. A member can leave and lose access to shared assets. |
| Become a blacksmith | Occupations, qualifications, vacancies and work contracts | A funded shop offers work to an eligible applicant and pays for completed labor. |
| Attempt an assassination | Access, stealth, combat, witnesses and justice | Compare what witnesses learn and how an investigation proceeds with and without a witness. |
| Build a castle | Land rights, construction, materials and labor | A competing project can delay construction. Finished defenses affect access. |
| Hunt an animal | Habitat, perception, pursuit, combat and harvesting | A successful hunt changes the correct animal or stock once and supplies usable goods. |
| Organize a rebellion | Grievances, loyalty, organization and mobilization | Supporters can defect. A leader who loses authority loses the relevant command rights. |
| Become the main antagonist | Persistent objectives, reputation, resources and opposition | A rival acts on information they acquired. The plan can fail or continue in the player's absence. |

### Ten quality questions for each major system

Use one evidence record per scenario in the existing package handoff. Mark each answer **demonstrated**, **failed**, **unknown** or **inapplicable with reason**. Cite the source, scenario and observed result. Reuse a receipt when it answers several questions. A narrow player example can pass while broader system questions remain open. Keep these answers separate from the 158 player status labels.

| # | Question | Minimum evidence | Phase |
|---:|---|---|---|
| 1 | Who owns the state? | One authoritative change, with the exact owner and before/after values. | C1 |
| 2 | Can a generated setting support it? | A reachable opportunity or an explained prerequisite in a fresh game. | C3 |
| 3 | Can a player ask for it naturally? | An ordinary request leads to the correct visible choice, clarification or reason to refresh. | C2 |
| 4 | Can an eligible actor initiate it? | An NPC or authorized organization acts without a scripted order. Record ineligible actors separately. | C4 |
| 5 | What does it cost? | Reconcile time, labor, goods and funds for all parties, including legitimate zero costs. | C6 |
| 6 | Can it fail or be opposed? | Show a refusal, interruption or contested resource and the next legal recovery step. | C1, C5, C6 |
| 7 | What changes elsewhere? | A second system reads the changed state and produces a measurable difference. | C5 |
| 8 | Who notices and responds? | Compare a witness, an uninformed actor and a later recipient of news. | C4, C5 |
| 9 | Does it survive reopening? | Compare an uninterrupted run and a reopened save, including pending work and retries. | C7 |
| 10 | Does it scale alongside other systems? | Compare combined workloads with the frozen baseline and agreed limits. Record deferred work. | C7 |

### Engineering priorities

| Priority | Fix | First proof |
|---|---|---|
| 1 · Discovery and presentation, C1–C2 | Have the desktop and model consume the same validated offers and confirmed results. Keep ranking, labels and prose in the client. | The same customer and order can be selected from a menu or a natural request. |
| 2 · Generated content, C3 | Check the prerequisites of enabled features during generation. | A fresh game offers a route to paid work without database edits. |
| 3 · Independent decisions, C4 | Connect an unmet need to an eligible goal and existing planner. | A worker chooses a funded job without an instruction. A control without the need behaves differently for a recorded reason. |
| 4 · Consequences, C5 | Connect authoritative events to scheduled reactions and permitted observations. | The shipment changes actual supply. News reaches an eligible observer without revealing private facts. |
| 5 · Accounting, C6 | Reconcile commitments through the existing stock, payment and labor owners. | Two orders cannot consume one batch or book one shift twice. |
| 6 · Maintainability and verification, C7 | Extract one family behind stable interfaces and replay the same scenarios. | The old supported behavior survives recovery, reopen and packaging. |

Use [the original reuse plan](BASE_MECHANISMS_PLAN_AND_REUSE.md), [settlement correction](SETTLEMENT_VIABILITY_CORRECTION.md) and [shared action handoff](SHARED_ACTION_INTEGRATION_2026_09_14.md) when a historical plan and current behavior disagree. One maintainer owns shared contract, scheduler and ledger edits per batch. Domain work can proceed in parallel behind agreed inputs and outputs. A separate reviewer should challenge each positive result with the nearest failure case.

### First assignment · One paid order from request to delivery

Start with rows 52, 55, 58, 60, 61, 66, 69 and 71. Read [economy integration](MAJOR_02_ECONOMY_IMPLEMENTATION.md), [starter workshop](../tests/test_starter_workshop_loop.py), [payroll](../tests/test_player_payroll_chain.py), [crafting](../tests/test_public_workshop_crafting_chain.py) and [logistics](../tests/test_item_logistics.py). These are separate starting points. A working piecework shift alone does not demonstrate a commission.

- [x] **P1 · Trace the goods.** Use one generated workshop, a named customer, a funded employer, an eligible worker and a reachable destination. Start with **zero finished stock** at source and destination. Record opening inventories, cash, wage terms, capacity, route and time. Repeat with a deliberately configured scene to isolate generation issues.
- [x] **P2 · Prove ownership.** [Work completion](../world_engine/work_contracts.py#L69) credits the employer. [Supply dispatch](../world_engine/economy.py#L2582) reads the source market owner's inventory. Match owner kind, owner ID, campaign and item across stages or require an authorized transfer. Repeat with different owners and no transfer. Dispatch must then block. Separately check faction procurement, which can deliver to location stock in [item logistics](../world_engine/item_logistics.py#L806).
- [x] **P3 · Trace one order.** Ask “Can I commission two tools and have them delivered?” Find a real offer, review terms, approve once, acquire materials, process an intermediate good, make the final batch, dispatch, receive and settle. Record every transition and the first missing link. Reuse existing job, recipe, shipment and receipt identifiers. Introduce persistent order state only if no existing record can link the stages across saves.
- [ ] **P4 · Break it deliberately.** Compete for the last input, remove a worker, block the route after departure, interrupt a shift, cancel and repeat approval. Check reservations, wages, scrap, delivery, refund rules, deadlines and the next valid player choice. No unpaid success, duplicate payout or simultaneous ownership of the same goods.
- [x] **P5 · Reopen and explain.** Stop mid-order and reopen. Compare destination stock, outstanding obligations, the customer's receipt and the player's report with an uninterrupted run. A dispatch receipt proves departure only. Keep row 71 open until the player can commission and manage multiple stages.

### C0 · Establish the baseline and locate the first gap

**Completed for 2.26.** [Baseline, measured workload and holds](C0_BASELINE_226.md) · [158 source traces](DOT_CHECKLIST_INDEX.md). 903 files matched. All six new test groups passed 19 cases. Seven rows remain unmapped. This checkpoint records the gaps and does not promote player status. Refresh the catalog when HEAD changes.

- [x] Preserve a reviewed source snapshot and its hash. Include required untracked files. Exclude real saves, credentials, local settings and caches. Compare branch, HEAD, working changes, package manifest and Librarian binding. Refresh the catalog after a reviewed commit. Use the live files for changes outside its coverage.
- [x] For each requirement trace the original design, amendments, existing owner, historical test, public entry, consumer and current result. Classify the first break as **content, discovery, permission, execution, consequence, presentation or evidence**. Record unknowns. If a supported path already works, document and verify it before adding code.
- [x] Extend [the existing automation map](checklist_automation.json) and [derived index](DOT_CHECKLIST_INDEX.md). At baseline 14 rows have no mapped group. Reconcile verified 55, 81, 91, 92 and open 71, 76, 79, 95, 96, 146, 148, 152–154. Map only tests that exercise the requirement. Mark uncovered conditions explicitly.
- [x] Closed the row 71 mapping gap in `commissions-225`. At 2.24, selecting row 71 in the workflow returns `No mapped evidence for [71]`. Record the first break with a disposable commission scenario and a mismatched-owner control. Add that test and its actual source owners to the map. Run `scripts/development_workflow.py --audit --row 71` for selection and `scripts/development_workflow.py --run --row 71` for execution. Never relabel a generic trade or recipe check to clear the error.
- [x] Capture pre-change time, memory, response size and representative saves for comparison. Freeze the input seed, rules, setting flags, workload and expected observations before changing a mechanic.

### C1 · Connect player actions to existing mechanics

- [x] **Character changes during reads.** [Plan and context](../tests/test_c1_read_claim.py) reject an intervening save character change even when the campaign revision stays fixed. Neither writes a receipt. Restoring the character permits a new attempt with the same key.
- [x] **Environment sources.** [Source controls](../tests/test_c1_environment_sources.py) check local events, effect visibility, possession, concealed stacks and changed actors at admission and application. The five-file environment selection passed 43 tests and seven subtests. These are sampled cases.

- [x] **Late writes and scene references.** [Admission controls](../tests/test_c1_integrated_guards.py) exercise an actor switch, archive and competing revision between admission and consumption. The write reservation checks the binding before mutation. Cooking and eating compete for the last grain. A public visual request cannot select unrelated cached state by key, with either PBEM setting.

- [x] **Desktop replay by operation.** [Recorded 257 operations](DESKTOP_ACCESS_226.md) including all 205 that previously had router evidence alone. Each published choice appeared in search, completed a public step and preserved the sampled state during preview and retry. Two handoffs deny the previous actor's private receipt. The replay fingerprint precedes the mission, civic, consumption and freight changes. Check their results separately.

- [x] **2.26 desktop coverage workflow.** [Capture](../tests/desktop_capture.py) successful public scenarios in disposable profiles. [Replay](../tests/run_desktop_access.py) copies through current actor and slot selection, search, staging, approval, ledger and retry. Count a menu result only if an actual published choice is searchable and completes. The operation and exact parameter match are separate observations. No inferred coverage from a typed fallback.

- [x] Trace a player sentence through [proposals](../world_engine/action_proposals.py), [contracts](../world_engine/action_contracts.py), [references](../world_engine/action_references.py), [provider registry](../world_engine/public_action_registry.py), [turn resolution](../world_engine/turn_router.py), the domain transaction and the public receipt. Include cancellation, failure and recovery.
- [x] Bind concrete, visible targets from the current actor and campaign. Keep syntax in the contract, access checks at the boundary and prices, rolls, stock, time and outcomes in the owning system. Preserve the existing PBEM setting and mandatory actor and save protections. [Operation records](c1_boundary_full_226.jsonl) cover 257 wrong actors and 283 altered references in 209 operations. [Scoped checks](C1_ENGINE_EVIDENCE.md#target-binding-and-commit-checks-on-226) cover concealment, locality and both PBEM settings.
- [x] Revalidate changing conditions at commit. Planning and discovery consume no inventory, time, money or authoritative randomness. Concurrent attempts against one resource must have one legal winner. Replaying a request must return its original outcome without a second mutation. [Transaction observations, race and replay scope](C1_ENGINE_EVIDENCE.md#target-binding-and-commit-checks-on-226) include 259 transaction rechecks, 255 result replays and two private succession acknowledgments. [Wilderness follow-up](c1_boundary_wilderness_226.jsonl) covers the final stock correction separately.
- [x] Extract one family at a time from [desktop choices](../standalone_options.py) and [receipt formatting](../standalone_player.py). Compare old and new choices and receipts before removing duplication. Keep domain-specific details where needed. Avoid adding another registry or rewriting the router.

- [x] [Actor and replay boundaries](../tests/test_c1_public_boundary.py) protect pending clock work and retained receipts. [Visibility checks](../tests/test_c1_ledger_visibility.py) cover controlled and nearby characters and owned goods. Legacy free-text fields need separate review.

- [x] **Succession retries.** [Both handoffs](../tests/test_households_223.py) can acknowledge the identical completed command after reopening. Confirm the selected heir against the succession record. Keep the prior character’s context, inventory detail and unrelated receipts private.

- [x] **Earned pay after reopening.** [Employment controls](../tests/test_c1_earned_pay.py) cover a completed ordinary shift, an unfunded claim after travel, closure, a later funded claim and a second request. The recorded employer pays once without repeating labor. Unfinished shifts still have location and capacity constraints. See [the source record](C1_ENGINE_EVIDENCE.md#employment-and-pay-recovery).

#### Workshop pilot · C1 source checkpoint, contract 2.26

- [x] **Shared path and additional families.** [Current C1 record](C1_ENGINE_EVIDENCE.md) covers planning through all 19 registered entry families, archived saves, actor changes, replay, competing requests, interrupted time recovery and a Windows process race. The sentence trace and extraction checks cover the documented examples. Apply the authority and transaction checks to each remaining path.
- [x] **Desktop extraction.** Separated 12 choice helpers and 22 receipt formatters. Compared each family's menu and the combined menu on one disposable market save. All 36 matched. All 514 before/after formatter comparisons matched on synthetic successful and failed steps for the 257 operation IDs. This checks display equivalence only. Additional choice visibility and provider terms are separate changes.

- [x] **Request and public path.** “Can I commission two tools and have them delivered?” goes through [PlayerSession.suggest](../standalone_player.py), ranked visible offers and contract validation. A request for three must not select a two-tool offer. [Public proposals](../world_engine/action_proposals.py) can instead suggest the read-only business options action. Select the exact returned offer, then stage it for local approval. The provider owns quantity, market, offered terms and subsequent order identity.
- [x] **Authority.** [BusinessContract and BUSINESS_PROVIDER](../world_engine/player_business.py) register the resolver, duration, executor and projection. [Reference resolution](../world_engine/action_references.py) uses the [provider registry](../world_engine/public_action_providers.py). [Turn resolution](../world_engine/turn_router.py) reaches the business write transaction. It checks the save, actor and location, resolves the current options again and records the result once. A changed price, missing worker, different owner or closed departure requires refresh. A cancelled order cannot be resumed using a stale option. [Failure controls](../tests/test_commission_blockers.py) also retain earned wages when a later stage is cancelled.
- [x] **Commit and recovery.** The pre-fix control completed a supervised shift after combat began inside the clock advance. The [workshop](../world_engine/commissions.py) now rechecks the customer after time advances and checks the NPC at eligibility and completion. Injecting combat for either participant aborts the atomic stage. The clock, income, stock and injected event roll back. Refresh and retry complete one 30-minute shift. Separate engine connections racing for the last batch produced one success, one rejected attempt and an unchanged ledger on replay. [Planning](../tests/test_commission_delivery.py) leaves the campaign and measured balances, goods and time unchanged.
- [x] **Presentation.** [Production display](../standalone_production.py) now handles workshop choices, guidance and receipt text. [Desktop choices](../standalone_options.py) retain the order supplied by the provider. [Receipt recovery](../standalone_player.py) uses the existing public result. The regression compares six receipt states, including dispatch versus collection. A later road closure stops new departures. An already dispatched load continues on its original schedule under the [existing freight rule](../tests/test_commission_transport.py).

**Limits.** This tests one order and supervised atomic stages. The intervention is an injected transaction fault. It does not demonstrate the separate C5 requirement to preserve a naturally occurring interruption and resume elapsed work. No partial shift, scrap rule or deadline was added. The receipt comparisons do not qualify a live ChatGPT client. Keep P4 and the general C1–C7 gates open for their remaining conditions.

Isolated run 20261220T051453Z_c830f309 passed 54 checks with zero skips, failures or errors across commissions-225 and workshop-supply-226. One Starlette test client deprecation warning. No source changed during the run.

- [x] **Public interaction boundary.** [Late-change controls](../tests/test_c1_interaction_boundary.py) cover an archived save, a disabled capability and an actor switch. Hidden, foreign, distant and missing objects share an unavailable result. Hidden stacks and restricted incidents stay private. Reopening and replay do not transfer the object twice.

### C2 · Make the same choices usable by the LLM and desktop

- [x] **Crowded context recovery.** [HTTP budget and committed receipt](../tests/test_c2_budget_recovery.py) keep the requested limit. The full response bodies measured 210 bytes on refusal, 12,032 after an explicitly larger budget and 12,064 on replay. A forced post-move overflow preserved the completed action, indicated that context needs refreshing, and did not repeat the move.
- [x] **Interaction and property terms.** [Local interaction review](../tests/test_c2_interaction_guidance.py) shows a funded bounty only while eligible. The public case pays the quoted 10 gp once. [Property review](../tests/test_desktop_property_access_226.py) distinguishes storage, loans, permanent gifts and returns. The desktop and scripted bridge showed the same gift quantity. Fractional direction checks exercise formatting separately. Live client coverage remains open.

- [x] **Choosing a named target.** [Targeted discovery](../tests/test_c2_integrated_discovery.py) distinguishes numbered names, preserves clarification for Apple and Apple Stall, and reaches a late choice through the bridge without granting approval. Full client conversation remains open.
- [x] **Automation.** [Checklist workflow](CHECKLIST_FLOW.md) selects affected groups and joins only passing source-matched reports. The recorded 257-operation sample left 116 costs unquoted. [Quote triage](../benchmarks/quote_gaps.py) keeps inferred and unknown values separate from published terms.

- [x] **Review and recovery in Play.** [Desktop controls](../tests/test_c2_presentation.py) clear a previous choice on edits, show the exact duration of an ordinary bridge wait outside the presets, retain the old receipt separately and recover from stale approval. The isolated window, Watch and visual controls passed 26 cases. This covers the local window and cue data.

- [x] **Controller examples.** [Developer lookup](DESKTOP_ACCESS_226.md) links the contract inputs to route notes and the actual review fields, elapsed minutes, observed event types and monitored state changes for each sampled operation. Preserve unknowns for alternative arguments, actor roles and downstream consumers.

- [x] **2.26 desktop menu integration.** Added [trade, work and teaching](../standalone_trade_offers.py), [organization decisions](../standalone_organization_offers.py), [equipment, travel and environmental offers](../standalone_adventure_offers.py) and [property and freight](../standalone_options.py). The `desktop-access-226` group tracks approval scenarios. See [desktop access notes](DESKTOP_ACCESS_226.md) for results, limits and outstanding cases.

- [x] **Execution evidence by controller.** Match successful steps to the exact operation ID. Keep [test receipts](C12_RUNTIME_ACTIONS.md) and [machine-readable links](c12_runtime_actions.json) separate from the static index. Empty controller lists mean unknown. A scripted execution alone cannot establish natural-language access or eligibility for autonomous actors.

**2.26 Watch update.** [Manual](PLAYER_MANUAL.md) · [Offline lookup](ACTION_LOOKUP.html) · [Action and controller index](ACTION_CONTROLLER_INDEX.md) · [Checklist links](ACTION_CONTROLLER_INDEX.md#checklist-backlinks) · [Data](action_controller_index.json). Rebuild with `python -B scripts/development_workflow.py --refresh-index --audit --row 92`. Source inventory covers 35 families and 257 operation entries, with 135 related checklist rows. Sixteen older dispatch routes need runtime evidence. These counts do not measure playable depth.

**Evidence boundary.** [Watch comparison](../tests/test_watch_offline.py) uses two copies, hourly regrowth and a scheduled alarm. The same visible stock rose from 2 to 5, hidden stock stayed private and balances matched. The alarm stopped the hour after 30 minutes. Cancelling charged no extra time and resuming used only 30 more minutes. [Window controls](../tests/test_standalone_watch_window.py) exercise pacing, stopping and close behavior. [Workshop comparison](../tests/test_commission_controller_parity.py) covers the local menu, deterministic text ranking and the bridge session on matching copies, including the same two-tool quote, an invalid three-tool request, refusal, an approval replay, reopening and withdrawn worker consent. A real ChatGPT conversation is still open. The checked items below describe source scope. Package checks belong to C7.

- [x] **Desktop switch and observation.** Let the player turn ChatGPT access off and on locally. While off, block all three bridge tools and keep local play available. Offer a separate, explicit Watch control with bounded waits, visible time and local changes, and a stop button. Explain that waiting changes the saved world and can affect the character. Never start the clock merely by disconnecting. Stop on a changed binding, combat, interrupted work, unavailable wait, error or the selected limit. Never approve a pending proposal by entering Watch.
- [x] **Manual and lookup.** Link the generated index from the README. Explain local controls, optional narration, what the scheduler does unaided, what the player still approves, data ownership, save effects, limits, recovery, and how to regenerate and check the index. Ship the manual and index with the next desktop and source packages.
- [x] **Generate an action and controller index.** Extend the [connection audit](../scripts/audit_player_action_connections.py) and [derived index](../scripts/plan_index.py). Enumerate each action or operation from the active contracts and providers, including capabilities without subcommands. The 2.26 audit admitted 35 public capability families. Recompute that inventory on every build. Flag dynamic targets and older routes for runtime evidence. Link affected player rows in both directions. Keep the registry and providers as the executable source.
- [x] For each entry, record the action ID, purpose, inputs, eligible actors, visible target, knowledge, consent and authority, physical requirements, cost and time owner, executor, state changes, events, consumers and test receipts. Distinguish **read**, **suggest**, **stage**, **approve** and **execute** for local controls, the desktop LLM, HTTP and eligible autonomous operators. Document which stages require a model, allow one or run offline. Mark a route unknown until traced. Keep internal authority and hidden targets out of player help and model responses.
  - [Developer records](desktop_evidence_226.json) join 257 ID-specific rules to shared eligibility and controller definitions, stage-level model requirements, source trace, test witnesses, menu review, sampled changes, revision refusal and the 23 typed variants. The [join](../benchmarks/desktop_evidence.py) checks input identity and keeps unresolved routes explicit. This is an inventory. An unknown field remains unknown until a new trace or execution proves it.
- [x] **First comparison.** On equivalent copies of the same save, request two tools for delivery by menu and by conversation. Compare the bound offer, quantity, price, time, destination and order status. Stage and reject once, then confirm unchanged resources. Approve a fresh proposal once and compare the receipt after reopening. Ask for three tools when only two are offered. Require clarification or refusal without substitution. Repeat after the worker becomes unavailable.
- [x] **Workshop order via the [desktop bridge](../tests/test_c2_desktop_bridge.py).** Compare the current scene, ranked text suggestions, provider choices and model-visible options for the same save and revision. Use `get_state`, then `get_state(capability=...)`, `stage_turn` for local review and `get_receipt` after approval. Staging left the order count and revision unchanged. Local approval created one order. This uses the actual stdio server with scripted input. Live conversation remains open.
- [x] **[HTTP discovery](../tests/test_c2_http_discovery.py) and [combat](../tests/test_c2_combat_discovery.py).** Check the compact catalog, selected `capability_ids` and `player.discovery.interact` with `action=actions` where allowed. The character used the returned combat choice unchanged. The tests exercise the in-process HTTP app without desktop tools. Unavailable combat IDs produced indistinguishable errors.
- [x] **Crowded targets and refresh.** [Desktop](../tests/test_c2_crowded_desktop.py) and HTTP scenarios cover named people, markets and exits beyond 24, two matching names, a stale market after movement and an empty market list. [Harvest](../tests/test_c2_exhaustion.py) emptied a patch, replay paid nothing extra and a fresh stale request returned a refresh instruction. These examples cover specific providers. They do not close the wider scene and presentation checks below.
- [x] Show the label, visible target, prerequisites, cost or estimate, time, risks and meaningful next step. Support synonyms and ambiguous requests. Ask the player to choose when two targets fit. A stale choice must permit refresh. Hidden, foreign and nonexistent targets must remain indistinguishable.
- [ ] Try crowded scenes, empty scenes, combat, changed location and an exhausted resource. A valid target beyond the first page must remain reachable through a safe filter or continuation. Measure the **whole** model-facing response including schemas, options and receipts. Check ordinary language through the real client separately from scripted tool calls.
- [ ] Render confirmed story first, then visible exits and actions. Ground any illustration in current location, weather and equipment. Keep Codex help read-only. Clearly distinguish a suggestion, an approved attempt, a failure and a completed result.

**C2 evidence for the checks above, contract 2.26.** Presentation, complete terms and the real conversational client have separate requirements.

- [x] **Final scripted review, December 21.** [Review](c2_226_dec21/review.json) and [execution summary](c2_226_dec21/summary.json) cover 104 tests across 53 files, no skips. [Joined evidence](c2_226_dec21/desktop_evidence_226.json) links 257 searchable offers, unchanged previews, completed actions and safe retries. Every stale revision was refused and refreshed, and 23 alternative typed requests completed. All six review fields were populated in each sample. This is a per-operation sample. The image actions describe cue preparation and disclose that rendering costs are unknown. The historical 116 missing costs refer to the earlier replay.
- [x] **Automated presentation.** The 163-check integrated run included the Windows widget test, ambiguity, paging, location changes, empty and crowded views, combat, exhaustion, Codex, visual grounding and receipt ordering. Follow-up checks covered corrected powers, barter, crop quantities, harvest and business batch costs. The 257-operation rerun followed the corrections.
- [x] **C2 Windows package.** The December 21 C2 build passed its extracted Windows bridge and player checks, including hunting and cooking, approval, replay, disabled access and offline Watch. Both archive hashes matched. This run predates the C3 production change.
- [ ] **Live handoff.** The December 21 inventory showed ChatGPT Classic and no World Engine trial tools in the local session. The trial was prepared but could not run in the requested host. Check the real client's ordinary-language response, receipt and reopened state on the uniquely named disposable trial. Compare any delivered illustration to the current scene, weather and equipped items. Keep this separate from scripted bridge results.

- [x] **Unambiguous costs.** A custom voucher name containing another quantity no longer changes the displayed barter debit. The signed-in character exchanged one voucher for two rope. A matching local power offer supersedes the generic suggestion. Its two-unit resource preview matched the debit. See [barter](../tests/test_c2_life_terms.py) and [power](../tests/test_c2_encounter_terms.py).
- [x] **Scripted operation sample.** The December 21 pre-correction run completed 257 of 257 operations through the desktop controller with searchable choices, review fields, unchanged preview and safe replay. The two operation groups passed 104 tests across 53 files. This records that run only. The separate stale-choice run stopped on a storage error. Later changes require their own evidence.

- [x] **Integrated review and story callbacks.** On-disk integration passed 48 civic, life, quote and scene checks. [Court terms](../tests/test_c2_public_terms.py) distinguish the five-minute action from detention or restitution. A failed batch and a cancelled power no longer display a successful heading. The [scene checks](../tests/test_c2_scene_order.py) bind outcomes to the current player and keep illustration instructions out of the story.
- [x] **Whole scripted conversation.** The isolated [stdio test](../tests/test_c2_desktop_bridge.py) measured 118,075 bytes over 12 responses including tool definitions, search, a capability schema, stage, pending, receipt and refreshed state. This measures one workshop exchange. Live conversation and rendered art remain separate.

- [x] **Direct desktop play.** Selecting a choice previews its terms in Play. Take action executes the local selection without a trip to Proposals. The [desktop test](../tests/test_c2_presentation.py) confirmed a 17-minute wait had a separate receipt from an identical pending request. The bridge could not confirm it, and the old request became stale. ChatGPT and manual requests retain local approval. The presentation and Watch window files passed 22 isolated checks together. The connected ChatGPT application remains unverified.

- [x] **Presentation controls.** [Family guidance](../tests/test_c2_presentation_families.py) checks the 35 admitted families. [Image cues](../tests/test_c2_presentation_images.py) track equipped gear, weather, location changes and hidden people. [Desktop controls](../tests/test_c2_presentation.py) exercise refreshed offers, approval and the distinction between receipt and current scene. Rendered illustrations and a real connected ChatGPT session require separate evidence.
- [x] **Operation evidence.** The index now distinguishes registered and older execution routes and literal selector evidence. The optional [workflow recorder](../scripts/action_witness.py) records completed, non-replayed public steps from passing tests. A code reference alone cannot establish player access.

- [x] [Scripted bridge search](../tests/test_c2_desktop_bridge.py) ranks published options before paging. The measured exchange used 186,175 bytes across 12 responses, including tool definitions, a 52,128-byte state with schema, a 21,866-byte natural query result, staging and receipt. A query never approves an order. The [empty scene](../tests/test_c2_empty_scene.py) covers one empty site and a stale choice. [Presentation](../tests/test_c2_presentation.py) covers selected desktop choices and outcomes. Check all remaining providers, operation-specific evidence, real conversation and delivered illustrations separately.

- [x] [Late choices](../tests/test_c2_late_choices.py) include an edible item outside the first 64 holdings, a later quote and a conversation in a crowded scene. The local executor uses the supported 60,000-character internal limit. Only the allowlisted result goes to the bridge. [Equipment](../tests/test_c2_equipment_page.py) covers named gear past the first page and ambiguous matches.

- [x] **Rest and offer terms.** [Short and long rest](../tests/test_c2_rest_choices.py) now reach the rules provider through text search, desktop play and the local bridge. Sleep preserves both options. Combat and unfinished activities block rest. [Choice guidance](../tests/test_c2_action_guidance.py) covers storage, loans, equipment, work and business costs. [Visible labels](../tests/test_c2_visible_labels.py) check exit ordering and route estimates.

- [x] **Named movement in the bridge.** Search for a visible place with “go to”, “head”, “move” or “travel”. Preserve the quoted pace choices. An explicit walk selects walking. [Bridge check](../tests/test_c2_visible_labels.py) also rejects stale locations and negative requests.

- [x] **Find outstanding wages.** “Collect pay” selects the character's unpaid shift on the local and scripted bridge search paths. The local receipt confirms payment. [The controller index](ACTION_CONTROLLER_INDEX.md) traces the six employment operations separately. Live chat remains open.

- [x] **Quoted travel and action phrases.** [Search tests](../tests/test_c2_travel_language.py) preserve place names, numbers, pace, costs and the original offer. [Local and bridge comparisons](../tests/test_c2_desktop_phrasing.py) cover named routes. [Public proposals](../tests/test_c2_proposal_phrasing.py) suppress negative commands and preserve explicit pace and tolls. The paid journey declined once, charged 2 gp once, advanced 45 minutes and reopened at the destination. No live ChatGPT or broad language coverage is inferred.

- [x] **Scene interactions.** [Published choices](../tests/test_c12_interaction_offers.py) and [previews](../tests/test_c2_interaction_guidance.py) cover the eight object operations, directions, duplicate names, a late gift recipient, stealth, a witness report, investigation and a funded bounty. Search and staging leave the player in control. The approved actions use the existing domain handlers.
- [x] **Illustration inputs.** [Six cue triggers and a desktop brief](../tests/test_c12_visual_routes.py) exercise current location, player equipment, weather and hidden feature and stack controls. A brief is an instruction to an image provider. It does not prove that an image was rendered.
- [x] **Custody outcomes.** [Concealment, surrender and escape](../tests/test_c12_case_outcomes.py) distinguish a completed turn from a failed escape. The receipt carries the public case status and outcome without private rolls.

### C3 · Generate worlds that support play

- [x] **Station eligibility and site records.** [Seven disposable starts](c3_wildlife_sites_226.json) record 21 site observations on two seeds and the choices published during play. All 18 sites with the current item profile had a station. The three opt-out sites had no station field. [Controlled blockers](../tests/test_item_defaults.py) cover missing staff, hidden or inadequate supplies, recipe ambiguity and capacity. [Settlement checks](../tests/test_living_world_defaults_v11.py) distinguish child interiors from new towns at day 30.

- [x] **Hunt, save and cook.** [Four forest starts](../tests/test_c3_land_and_wildlife.py) compare independent farm and wildlife switches. On both wildlife starts, discovery unlocked a named hunt. The hunter took one game from local stock, replayed the receipt without another debit, reopened and cooked one provision. The two opt-outs offered no hunt.
- [x] **NPC production alongside hunting.** [Three Riverlands starts](../tests/test_c3_wildlife_production.py) reproduced missing production with wildlife enabled. After the repair both wildlife settings retained the same stations. A named NPC consumed two grain and produced one provision by day two with wildlife enabled. The item opt-out had no stations. The hunting bird received no humanoid profile or starter food.

- [x] **Reachable collection.** [Walking and staffing](../tests/test_c3_prerequisites_226.py) check the actual return direction and exclude unavailable operators. [Two desktop journeys](../benchmarks/test_c3_desktop_fulfillment.py) followed the order through travel, settlement, collection, retry and reopening. [Site records](desktop_orders_226.json) cover these two starts and five other start checks. See the profile comparisons below for the other starting options.

- [x] **Freight timing on a long road.** [Generation controls](../tests/test_c3_prerequisites_226.py) compare a short link, an injected 400-hour bidirectional road and a prior profile. Cover the return walk, dispatch, transit and settlement boundary while keeping the normal minimum lease. This is a timing check. It does not prove full route playability.

- [x] Registered [generated farm and wildlife comparison](../tests/test_c3_land_and_wildlife.py) and [generated delivery and reward](../tests/test_c3_favor_delivery.py) in `site-handoff-226`. Check results separately from generation coverage.
- [x] [Independent survival and NPC item controls](../tests/test_c3_profile_independence.py) passed all four combinations on one generated Riverlands seed. Check promoted profiles, real production policies, food use and the original character after reopening. This does not measure long-term NPC behavior.

- [x] For each enabled feature, list the minimum valid setting data beside its existing generator. Check [procedural generation](../world_engine/procedural.py), [living defaults](../world_engine/living_defaults.py), [civilization](../world_engine/civilization_defaults.py), [items](../world_engine/item_defaults.py) and [setting rules](../world_engine/setting_rules_setup.py). Separate universal rules, optional setting content and starting advantages.
- [x] Build in dependency order. Place settlements and routes, then property and facilities, then owners, jobs, goods and funds, then permissions, goals and offers. Validate IDs, reachability, available inputs, actual staffing, demand and starting balances before committing. Repair the smallest broken reference with the same seed or return an actionable setup error. Preserve custom names and settings.
- [x] Compare a normal generated start, an opt-in start, an intentionally unsupported setting and an older save. For enabled features check reachable opportunities through ordinary play. A player may need training or office first. Do not grant powers, consent, offices or inventory just to make a menu appear. Do not silently populate old saves.
- [x] For each seed record eligible sites, reachable opportunities and why each blocked site failed. Include a remote settlement and a resource-poor start. If only the hand-built fixture succeeds, fix generation before claiming ordinary availability.

**C3 evidence for the checks above, contract 2.26.** See [generator prerequisites and results](C3_SETTING_REQUIREMENTS.md). The crosswalk covers public generation switches, desktop defaults and the trusted setting rules path. A campaign brief can describe an unusual species. Mechanical support and a full lifetime remain open under 154, C4 and C7.

- [x] **Check the final map and resources.** [Generation comparisons](../tests/test_c3_generation_gate.py) cover 3, 6 and 20 settlements. Trade and freight use the final road directions and times. Check staffing, demand, inputs, payroll, ownership and ten damaged prerequisites. A closed road gives recovery guidance. The original seed and Japanese player name work after correcting the route.
- [x] **Record what reached the player.** [Site and visit results](c3_final_sites_226.json) compare normal, optional and earlier starts, work, a favor and remote travel with one or six nodes on two seeds. A posted job can be occupied before arrival.
- [x] **Preserve names, roles and consent.** [Named providers](../tests/test_c3_provider_roles.py) distinguish guards from traders. [Favor registration](../tests/test_c3_favor_visibility.py) rejects unavailable participants and stock. The full 412-character objective matches its gift. [Earned training](../tests/test_c3_authored_start.py) requires sufficient funds or an eligible waiver and a completed lesson.
- [x] **Rehearse the chosen start.** [Origin comparisons](../tests/test_c3_origin_rehearsal.py) apply the chosen background before the scratch clock runs. A changed origin cannot use that receipt. The public failure case leaves revision and time untouched.
- [x] **Fight a generated resident.** [A desktop encounter](../tests/test_c3_generated_encounter.py) used an offered opponent and starter attack. Compare player and NPC hits and actual damage with persisted health. Replay and reopen preserve the result.
- [x] **Build through ordinary play.** [Housing](../tests/test_c3_housing_journey.py) starts with a right but no timber. Buy four units, reserve 10 gp and materials, complete four work periods, occupy the property and reopen inside.

- [x] [Workshop site reports](../tests/test_c3_workshop_generation.py) repeat generation for three seeds and exercise controlled blockers, including an unusable return route. The internal manifest separates a configured offer from resupply. [Desktop starts](../tests/test_c3_starts.py) cover placing and reopening an 8 gp order on normal and opt-in starts, a 1 gp character who can work but cannot order, an opt-out, an unsupported terrain request and older v1 content on the current engine. See the separate migration and site evidence below for coverage beyond this workshop.

- [x] [Older save](../scripts/check_c3_legacy_save.py) opens a disposable schema 26 game twice on schema 32 without injecting farm or workshop offers. [Site reports](../tests/test_c3_site_report.py) compare two seeds at two resource budgets, including route, stock, gathering and final payroll blockers. Posted capacity can change before the character arrives.

- [x] **Remote travel and visibility.** In the [two-seed comparison](C3_SETTING_REQUIREMENTS.md#what-happened-on-the-road) all four journeys reached a named town, found a funded shift already occupied, purchased provisions and reopened. Only the resource-rich sites allowed herb collection. [Hidden definitions](../tests/test_c3_site_report.py) invalidate old gathering discoveries.

- [x] **Work after travel.** A [poor starting character](../tests/test_c3_nearby_work.py) walked to an available job, earned the posted wage and reopened with the correct balance and time. [The comparison](C3_SETTING_REQUIREMENTS.md#nearby-employment-control) distinguishes an occupied position from a missing job.

- [x] **Generated opportunities and consent.** [Site and handoff tests](../tests/test_c3_offer_handoff.py) cover a world without employment, duplicate jobs and nonlocal employers, hidden materials before an offer and after an order, and a gift to an existing resident. A current bootstrap reports visible residents and site blockers even when it offers no jobs. No starter inventory, job or person is injected by the diagnostic.

### C4 · Give eligible actors a shared way to decide and act

See the [controller and decision matrix](C4_DECISION_MATRIX.md), [desktop creature sessions](../tests/test_c4_player.py) and [controller checks](../tests/test_c4_controllers.py). The individual decision tests use accelerated life stages. Keep the generated lifetime journey in C7 separate.

- [x] **Creature decisions for 154.** Use existing physiology, wildlife, relationships, needs and item policies. Choose between seeking water, finding food, following or losing a scent, carrying or caching food, resting in shelter, avoiding threats and defending territory. Account for sensory range, trail age, weather, available stock, mobility and competing needs. Compare a hungry actor with a fed actor and an intact trail with one that has faded.
- [x] **Social and lifetime decisions.** Let a creature form or lose trust with a person, join or leave a pack, respond to rank and territory, seek a mate and care for young when eligible. Change capabilities with development, injury and age. Persist reasons, targets, costs and consequences. Replan on interruption and release claims on death. Run without ChatGPT. Watch an independent creature or explicitly delegate and revoke control of a player. Watch alone must never take over a player.

- [x] **Watch control case.** Compare desktop Watch with the same local wait on disposable copies. Check elapsed time, local changes and balances with the bridge unavailable. Stop and resume play on the original slot. Keep character decisions with the player and distinguish autonomous world activity from character automation.
- [x] **Separate decision making from simulation.** Start with the [existing agency planner](../world_engine/agency.py), domain policies and clock. For each opportunity record who chooses, whose assets are committed, who can authorize it and who resolves it. Share the underlying rules for equivalent actions. An NPC or institution can use its permitted internal operation without acquiring a player identity or exposing that operation publicly.
- [x] Demonstrate one routine decision while the simulation advances without an LLM, then compare the same opportunity with optional narration. Hold the actor, chosen action, world state, simulation seed and time fixed. Compare authority, charges, time and outcome. Changing only the prose must leave those values unchanged. Separately allow different eligible actors to make different choices.
- [x] Treat optional model advice at selected decisions as a future extension. Specify the decision point, visible information, permitted proposals and what happens on refusal, timeout or invalid advice. Use existing policy or defer safely. Never let a model grant itself permission, invent results or take over an undelegated player. Preserve local desktop approval. A graphical client could consume the same choices later. No new client, automatic player mode or model dependency is required for this pass.
- [x] Trace [agency planning](../world_engine/agency.py#L2322), [wealth-driven employment goals](../world_engine/agency.py#L3454), [mechanisms](../world_engine/mechanisms.py), [item policies](../world_engine/item_defaults.py) and [settlement planning](../world_engine/settlement_planning.py). Reuse working goal sources. Do not infer general goal synthesis from the employment example.
- [x] Make a per-mechanic table of eligible actor kinds, senses, knowledge, physical abilities, consent, authority, available money, time and competing commitments. Keep human, creature, organization and government decisions distinct. Organizations need a permitted operator and budget. A creature may forage without being able to shop. Exclude player automation unless explicitly delegated.
- [x] Let each domain propose eligible goals from observed need or opportunity. Filter impossible choices, compare expected benefit with time, cost and risk, allow inaction, break ties reproducibly and limit candidates per boundary. Persist the chosen goal, reason and next review. Recheck on arrival, incapacity, loss of office and changed supply. Release unusable reservations and replan with a bounded retry interval.
- [x] Give player choices and autonomous operators the same underlying stock, ownership, work and travel rules. Keep privileged commands out of player discovery. Test with no prewritten goal or direct order. Run a matched control with the pressure removed. Verify the decision, real cost and changed outcome, including a refusal or blocked case.

[Human trust reversal](../tests/test_c4_trust.py) checked an otter gaining trust through contact and losing it after withdrawal. The negative value survived reopening.

[Paired travel and migration](../tests/test_c4_continuity.py) compared an independent creature, a player and an explicitly delegated player. A 2.25 hour crossing took three clock boundaries. Changing the route to 2.75 hours interrupted the trip even though both round to three. The migration fixtures are synthetic. C4 bounds candidate evaluation per actor. The aggregate creature queue belongs to the open C5 clock check.

[2.27 execution sample](c4_operations_227.json) witnessed all 258 operations on isolated fixtures. The C4 and Watch pass covered 118 tests plus eight continuity cases and one trust reversal. Live client and release qualification remain separate.

### C5 · Propagate consequences through the existing clock

- [x] **Test an independent food shortage.** Extend the workshop evidence below to two copies of one generated town. Before running, record the expected first decision, the rule that should trigger it, the observation window and what would disprove the explanation. Change only available food in one copy. Account for the starting difference. Hold season, starting funds, routes, population, policies, clock and seed fixed. Give neither town a purchase order.
- [x] Compare purchase decisions, prices, deliveries, employment, migration and government responses at the same simulated times. Trace the first divergence through the responsible actor and ledger. Repeat with an unavailable supplier to distinguish unmet need from ability to buy. Record justified inaction, unsupported links and outcomes outside the observation window separately. Do not require every indicator to move. A purchase that happens on schedule in both towns cannot establish a shortage response.
- [x] For every transition specify the initiating transaction, affected entities, event identity, visibility, consumer, due time, retry behavior and observable result. Trace [event policy](../world_engine/mechanism_event_policy.py), [simulation boundaries](../world_engine/simulation.py#L1805), [activities](../world_engine/activities.py), [information transfer](../world_engine/knowledge_transfer.py) and [player knowledge](../world_engine/player_knowledge.py).
- [x] Commit the authoritative change and its event together. Use the existing event or operation identity to prevent duplicate effects. Give each consequence one writer. Downstream systems should read the changed balance or stock before acting. Avoid chains that produce the same debit through both a direct call and a scheduled event.
- [x] First prove a shortage can alter a purchase or work decision, then a delivery or job, then local supply and the options shown to the player. Compare against an identical world without the shortage. Record competing causes. A price rise is conditional on market rules and demand.
- [ ] Separate private world facts from witnessed events, transmitted news and rumors. Check a witness, an uninformed actor and a later recipient. Only a relevant, perceptible event should interrupt travel or work. Charge elapsed time once, retain unfinished progress, and resume or cancel safely.
- [ ] Bound work per tick, preserve deferred work and expose pending status without revealing secrets. Compare one long advance with equivalent shorter advances at the same world time. Check event ordering, balances, completed projects and pending work after the same catch-up budget.

[Matched food shortage](C5_FOOD.md) and [writer and event trace](C5_TRANSITIONS.md) cover the workshop and food cases. Both shortage copies paid once and received freight once. Only the separate accessible stall enabled an additional local purchase. The first prediction of unmet daily consumption failed because local production covered the day.

[Project clock comparison](../tests/test_c5_project_clock.py) found equal event order, balances, completed service, released commitments and review times across three days and three daily advances. This does not establish a population-wide creature budget.

### C6 · Reconcile material, labor and project accounting

- [ ] Before extending an order, trace [economy](../world_engine/economy.py), [work contracts](../world_engine/work_contracts.py), [construction](../world_engine/construction.py), [civic projects](../world_engine/civic_projects.py), [population](../world_engine/population.py) and [war supply](../world_engine/warfare_logistics.py). Map who owns the land, inventory, labor hours, treasury, shipment and finished asset. Reuse existing transactions and reservations.
- [ ] Normalize commitments by campaign, owner kind and ID, item or currency, site and time window. Track a promise separately from consumption. Reserve, consume, transfer, release and refund through the owning system. A quote cannot reserve. An approval cannot complete delivery. Reconcile on interruption, cancellation, death, capture, bankruptcy and reopen.
- [ ] Check per owner and item that closing stock equals opening stock plus receipts and production minus dispatches, consumption and recorded losses. Count in-transit goods once. Check every transfer against both ledgers, distinguish explicit sources and sinks, retain fractional units and use existing rounding rules. Reserved quantities cannot exceed available holdings. Overlapping shifts cannot spend the same worker-hour twice.
- [ ] Race a workshop, a public project and an army for the last timber and crew. Change the order of requests. Require an explainable winner, no overdraft, no phantom project, a recoverable blocked state for the others and identical balances on retries. Repeat with two different owners.

### C7 · Modularize and verify complete experiences

- [ ] **Dog lifetime acceptance journey for 154.** Follow one identified dog from birth and dependency through growth, independent survival, relationships, territory, possible offspring, old age and death in a generated world. Include human care or adoption, a rival pack, scent loss, thirst, food competition and a shelter change. Keep the surrounding economy, inhabitants and ecology running. Record authentic early deaths and alternative outcomes. Demonstrate a full lifetime without scripting success or granting resources.
- [ ] Compare player-directed, independent and explicitly delegated runs, offline Watch, revoked delegation and optional narration. Test a matched human and another supported nonhuman profile. Verify impossible actions are absent and forged requests fail. Reopen at life transitions, repeat approvals, switch slots, compare time steps and check descendants, memories, possessions and world continuity after death. Record seed, actor, choices, costs, elapsed time, bounded processing, failures and performance. Separate scripted coverage from live client evidence.

- [ ] **Prove continuity beyond the player.** Start an ordinary villager in a generated settlement. Record existing obligations, relationships, stocks and conditions with their origins. Let the player work, fish or travel while another settlement faces a supported pressure without a player order. Compare staying away, intervening and an unattended advance. On return, check lasting changes, what reached the character through witnesses or news, and what stayed private. Reopen during the change and compare pending work. Where succession is supported, continue after the original character leaves or dies. Record gaps in prior history or continuity explicitly.
- [ ] For each package review the [ten quality questions](#ten-quality-questions-for-each-major-system) against its evidence. Include a second use of a shared mechanism where two scenarios depend on it. Check the action index against the active contract and recorded controller paths. Flag stale entries, undiscoverable actions and missing evidence separately. A passing schema audit alone cannot establish gameplay.
- [ ] Keep current public signatures while extracting one small responsibility per change. Start with business choice construction and receipt formatting. Then isolate one turn phase or scheduled consumer at a time. Record current inputs, outputs, errors and state changes before extraction. Compare both paths on disposable copies. Never execute two writers against one save.
- [ ] Automate checks for contract drift, duplicate ownership, orphaned choices, missing presentation, explicit unsupported cases and broken source-manifest entries. Extend [the workflow](../scripts/development_workflow.py), [connection audit](../scripts/audit_player_action_connections.py) and [runner](../scripts/checklist_runner.py). Keep manual judgment for depth, narrative quality, fairness and legitimate player agency.
- [ ] Run one week and one month on disposable saves. Include active play, an unattended world, interrupted sessions, multiple characters and slot switching. Repeat critical transitions across save/reopen, stale approval, duplicate requests and failed transactions. Test an old-save copy separately. Confirm no state crosses slots.
- [ ] Stress dense markets, event bursts, many actors, contested routes and long waits. Record hardware, versions, seeds, workload, median and p95 latency, memory, database and write-ahead log growth, pending work, response bytes and missed deadlines. Set acceptable budgets against the baseline before optimizing. Investigate divergence before interpreting speed.
- [ ] Freeze sources before the final run. Run the full source suite, build from the reviewed manifest, extract into a clean directory, repeat the suite on extracted source and exercise the packaged Windows program and bridge. In actual ChatGPT Desktop check install, start, a natural request, approval, rejection, receipt and resume with a disposable save. Record failures, skips, warnings including tzdata, migration and backup limits, hashes and untested boundaries. Never carry old release results forward.

### Reuse decisions

| Problem | Use first | When to import or extend |
|---|---|---|
| Navigation and map constraints | Existing spatial code and pinned Mapwright dependency | Verify real connections, costs and saved topology. A tunnel label alone cannot establish an underground route. |
| AI planning and coordination | Existing Agency, Mechanism and policy code | Compare against the [previous ReGoap and py_trees evaluation](AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md). Only trial a replacement for a measured deficiency. |
| Transaction sequences | Existing pytest scenarios, SQLite transactions and runner | Candidate experiment with Hypothesis state machines in development only. Generate short reserve, cancel, interrupt, retry and reopen sequences. Retain minimal failures as ordinary regressions. |
| Maintainability and speed | Existing Ruff installation, Python AST, cProfile and tracemalloc | Establish a baseline, flag new complexity in changed modules, profile the slowest reproducible turn and measure before and after. Avoid a repository-wide formatting change. |

- [ ] For outside code, compare a small integration against the existing implementation on the same scenario. Import a complete library or module when it preserves ownership and materially reduces work. Record upstream URL, exact release or commit, license and redistribution terms, notices, dependencies and local changes. Check offline installation and packaging. Prefer a pinned package behind a small adapter when feasible. Preserve attribution for copied code. Keep a rollback path. No dependency is adopted by this plan alone.

### Work packages after the pilot

Each open row has one primary assignment below. Bring in verified neighbors as dependencies. The order favors mechanisms that other packages depend on. Each line is a proposed acceptance scenario. Reconcile the existing code before deciding to implement or extend.

| Package | Primary open rows at 2.26 | Solution and acceptance scenario |
|---|---|---|
| A · Production and livelihoods | 63, 70, 142 | Extend the pilot with harvesting, storage, tools, salvage, competing buyers, alternative work and changing demand. Let an input shortage interrupt a paid contract and recover through trade. Verify the customer, worker, workshop and market separately. |
| B · Place, access and property | 17, 26, 72, 73, 76, 78, 79, 146 | Start from land rights, physical suitability, existing civic offers and construction projects. Trace an actual road approval before adding a new route type. Establish a camp, maintain fire, construct and furnish a dwelling or lair, enter it, transfer rights and verify the earlier owner's access changes. Check each public work against its actual terrain and cost. |
| C · People and institutions | 36, 41, 42, 109, 114, 116, 119, 123, 144 | Connect messages, mentoring and consent to trust, employment, membership, shared funds, premises and political authority. A member can refuse, initiate contact, change allegiance or cause a schism. Trace the effect on command rights, treasury access and subsequent independent decisions. |
| D · Crime, combat and justice | 93, 94, 95, 96, 97, 100, 101, 102, 104, 105, 107, 108 | Bind locks, access, disguises, theft and illicit trade to real targets and witnesses. Carry one contested incident through pursuit, terrain, maneuvers, morale, surrender or escape, injury, rescue or death, evidence, custody and restitution. Repeat without witnesses and check who learns what. |
| E · Progression and unusual settings | 133, 134, 135, 137, 152, 153, 154 | Use taught or researched grants, resource costs and effect rules. Teach a skill, demonstrate a defense, then try a setting-specific vehicle journey with operating requirements, environmental exposure and finite life support. Verify a setting without the content offers no invented action. |
| F · Adventures and opposition | 139, 143, 145, 148, 149, 150 | Reuse objectives, institutions, contracts and evidence. Generate a rescue or delivery from a real need. Pursue a rival objective using earned assets, face opposition based on knowledge, interrupt a stage, then negotiate, betray or abandon it. Verify consequences when the player declines to intervene. |
| G · Presentation and continuity | 155, 156, 157 | Apply from package A onward. Revisit a changed place after a delay. Compare the story, exits, choices, gear and available map or image with current state and what the character learned. Verify graceful text-only play and record image delivery separately. |

### Decision record and handoff

Use the matching evidence entry and automation group. Do not start another master list. For each package record the following before closing a row.

| Record | Required detail |
|---|---|
| Requirement and source | Row, exact subcondition, original plan, current revision plus local fingerprint, owner function, caller, consumer and previous evidence |
| Decision | Reuse, connect, extend, import or hold, with the first broken step and a competing explanation |
| Integration findings | Existing mechanic, connected path, generated prerequisites and effect on play. Include the first unsupported step and the smallest distinguishing check. |
| Quality review | For questions 1–10, record the scoped answer and receipt or reason. Identify the controller, operator, payer and observer. Keep unresolved conditions with the next owner. |
| Observation | Starting conditions, exact input, actor and rights, expected change, control case, actual result, ledger and time differences |
| Scope | Configured fixture, generated world, autonomous decision, public turn, desktop controller, real client, replay and reopened save marked separately as passed, failed, blocked or untested |
| Receipt | Report path, affected tests, unresolved conditions, next owner and rollback method |

- [ ] Keep an open row partial if any required subcondition lacks evidence. A bridge smoke test does not prove a live conversation. An authored goal does not prove initiative. An activity label does not prove consequences. Revisit earlier verified rows if their recorded scope is narrower than their wording.
- [ ] Update the three evidence tables and matching master rows together. Recompute totals, regenerate Dot and Codex, review changes and freeze the tree. Run the relevant groups, then the broader gates. If a tracked input changes during the run, discard that run for qualification and repeat against the final snapshot.
- [ ] At final review, revisit the wider system and expansion tables above and EL-001 through EL-016. Classify each remaining concern as demonstrated, implemented but unverified, a specific missing connection, a missing mechanic, deliberately excluded or unknown. Keep unknowns visible and separate from the player percentage.

### Final UX review · How players choose actions

Keep this design decision open until the system review above. These are design comparisons outside the 158 player requirements. They do not change the current desktop, bridge or approval policy.

- [ ] Compare playing primarily in the World Engine desktop window with playing through ChatGPT. Try a story-first desktop layout with a persistent text field, visible exits and relevant actions. Include optional narration, local play while disconnected and an easy way back to the current story.
- [ ] Compare a searchable branching list, a controller-friendly radial menu and typed input. Prototype **Travel → North Gate → Walk, Run or Cautious** and **Work → Available jobs → Terms**. Also try selecting the target first. Include keyboard, mouse and controller use, scaling, accessible labels, back, cancel and an overflow list for crowded scenes.
- [ ] Generate every view from the same actor-visible offers. Keep the engine responsible for feasibility and cost. Show time, fare, risk and destination before commitment. Compare direct local selection with staged ChatGPT requests. Measure the benefit and burden of each confirmation, including the current review and pending-proposal screens.
- [ ] Compare reviewed action phrases with candidate synonyms from [Open English WordNet](https://github.com/globalwordnet/english-wordnet) and the verb and object approach in the [Inform manual](https://www.inform-fiction.org/manual/html/s30.html). Check senses and licensing before importing data. Preserve proper names, numbers, refusals, pace and ambiguity. Try “run to the mill” and “run the mill” on the same save.
- [ ] Compare first-time success, wrong choices, steps, time to act, recovery from stale offers and ability to find a late target. Use identical disposable saves. Check that viewing or backing out costs nothing, that every interface reaches the same result for the same choice, and that local and remote users can tell what actually happened. Record the decision and remaining tradeoffs before replacing an interface.
