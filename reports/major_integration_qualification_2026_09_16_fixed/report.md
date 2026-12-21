# Checklist automation evidence report

- Mode: `run`
- Overall status: `PASS`
- Selected groups: major-integration
- Unmapped master rows: 39
- Source changed during run: `False`

> Automated tests provide partial evidence only. This report does not certify feature completeness and never changes checklist checkboxes.

## Group evidence

| Group | Status | Rows | Tests |
|---|---:|---:|---:|
| `major-integration` | `PASS` | 19 | 12 |

## Checklist rows (original markers preserved)

1. [x] Create an original or adapted setting with consistent starting state. — evidence: `PASS`; mapping: major-integration, setup
2. [ ] Create/select a character with background, abilities and possessions. — evidence: `NOT_SELECTED`; mapping: setup
3. [ ] Start poor, wealthy, indebted, employed, imprisoned or politically connected. — evidence: `UNMAPPED`; mapping: unmapped
4. [x] Create independent slots and switch without crossing world/character state. Public — evidence: `PASS`; mapping: major-integration, setup
5. [x] Save/reopen after meaningful world changes. Public lifecycle scenario: — evidence: `PASS`; mapping: major-integration, setup
6. [x] Recover a disconnected/interrupted session without duplicate effects. Public — evidence: `NOT_SELECTED`; mapping: contracts, setup
7. [ ] Retire, die, inherit or continue through a successor. — evidence: `UNMAPPED`; mapping: unmapped
8. [x] Inspect people, objects, buildings and terrain. Public canonical inspection — evidence: `NOT_SELECTED`; mapping: knowledge
9. [ ] Listen, search, examine clues and detect hidden features. — evidence: `NOT_SELECTED`; mapping: knowledge
10. [ ] Read signs, books, letters and records. — evidence: `NOT_SELECTED`; mapping: knowledge
11. [ ] Track facts, beliefs, rumors, lies and uncertainty separately. — evidence: `NOT_SELECTED`; mapping: knowledge
12. [ ] Discover a secret without leaking other actors' private knowledge. — evidence: `NOT_SELECTED`; mapping: knowledge
13. [x] Open/close, push/pull, carry/place and activate ordinary objects. — evidence: `NOT_SELECTED`; mapping: knowledge
14. [ ] Attempt free-form actions through supported mechanics rather than guessed verbs. — evidence: `NOT_SELECTED`; mapping: contracts
15. [ ] Walk/run and vary pace, load and fatigue. — evidence: `NOT_SELECTED`; mapping: buildings-travel
16. [ ] Sneak, crawl, climb, jump, swim and dive where supported. — evidence: `UNMAPPED`; mapping: unmapped
17. [ ] Enter/leave rooms, houses, caves, tunnels and other interiors. — evidence: `NOT_SELECTED`; mapping: buildings-travel
18. [ ] Follow roads/trails/rivers or navigate cross-country. — evidence: `PASS`; mapping: buildings-travel, major-integration
19. [ ] Become lost, scout, find a shortcut and retreat. — evidence: `UNMAPPED`; mapping: unmapped
20. [ ] Use mounts, vehicles, ships or public transport. — evidence: `UNMAPPED`; mapping: unmapped
21. [ ] Encounter borders, tolls, barriers and access restrictions. — evidence: `UNMAPPED`; mapping: unmapped
22. [ ] Keep map distance, terrain, travel duration and arrival state consistent. — evidence: `NOT_SELECTED`; mapping: buildings-travel
23. [x] Wait briefly or spend days in downtime with bounded world catch-up. — evidence: `NOT_SELECTED`; mapping: survival-wildlife
24. [x] Sleep, rest and recover only eligible resources. Public HTTP scenario: — evidence: `NOT_SELECTED`; mapping: survival-wildlife
25. [x] Eat/drink actual supplies and experience hunger/thirst. Public new-game — evidence: `NOT_SELECTED`; mapping: survival-wildlife
26. [ ] Camp, shelter, light a fire and maintain it. — evidence: `NOT_SELECTED`; mapping: survival-wildlife
27. [x] Experience cold/heat, fatigue and environmental exposure. Public real-weather — evidence: `NOT_SELECTED`; mapping: survival-wildlife
28. [ ] Treat wounds, poison and disease with actual resources. — evidence: `UNMAPPED`; mapping: unmapped
29. [ ] Sustain lasting injury, age or disability where enabled. — evidence: `NOT_SELECTED`; mapping: survival-wildlife
30. [x] Interrupt/resume long work with correct remaining time. Public job and — evidence: `NOT_SELECTED`; mapping: livelihood
31. [ ] Introduce yourself, ask directions and request help. — evidence: `NOT_SELECTED`; mapping: social-crime
32. [ ] Persuade, negotiate, deceive, intimidate and reassure. — evidence: `NOT_SELECTED`; mapping: social-crime
33. [ ] Joke, insult, apologize and reconcile. — evidence: `NOT_SELECTED`; mapping: social-crime
34. [ ] Make promises, favors, agreements and social debts. — evidence: `NOT_SELECTED`; mapping: missions
35. [ ] Share secrets, spread rumors and contradict false claims. — evidence: `NOT_SELECTED`; mapping: knowledge
36. [ ] Exchange gifts, letters and messages. — evidence: `NOT_SELECTED`; mapping: knowledge, social-crime
37. [ ] Build/lose trust, affection, respect and reputation. — evidence: `NOT_SELECTED`; mapping: social-crime
38. [ ] Form friendships, rivalries and enmities. — evidence: `UNMAPPED`; mapping: unmapped
39. [ ] Court consenting adults, marry or separate. — evidence: `UNMAPPED`; mapping: unmapped
40. [ ] Establish households, dependents and families where supported. — evidence: `UNMAPPED`; mapping: unmapped
41. [ ] Mentor, learn from, betray or reconcile with another person. — evidence: `NOT_SELECTED`; mapping: social-crime
42. [ ] NPCs remember, initiate, refuse and pursue independent interests. — evidence: `NOT_SELECTED`; mapping: knowledge
43. [x] Acquire, equip, use, consume and unequip actual items. Public lifecycle: — evidence: `NOT_SELECTED`; mapping: equipment
44. [x] Store possessions in containers, homes, caches and warehouses. E044 — evidence: `NOT_SELECTED`; mapping: storage
45. [ ] Lend/borrow, rent, gift and transfer ownership. — evidence: `NOT_SELECTED`; mapping: storage
46. [ ] Distinguish owned, stolen, shared, lost and abandoned property. — evidence: `NOT_SELECTED`; mapping: storage
47. [ ] Enforce weight, bulk, reachability and transport limits. — evidence: `NOT_SELECTED`; mapping: equipment, storage
48. [x] Spend ammunition/charges; repair, recharge and maintain equipment. — evidence: `NOT_SELECTED`; mapping: equipment
49. [ ] Experience spoilage, wear, breakage and loss. — evidence: `NOT_SELECTED`; mapping: equipment, storage
50. [ ] NPCs and organizations use their actual inventories. — evidence: `UNMAPPED`; mapping: unmapped
51. [ ] Discover jobs and negotiate or accept terms. — evidence: `NOT_SELECTED`; mapping: livelihood
52. [ ] Work shifts, contracts and piecework; receive payment once. — evidence: `NOT_SELECTED`; mapping: livelihood
53. [ ] Apprentice, practice professions and gain qualifications. — evidence: `NOT_SELECTED`; mapping: crafting, livelihood
54. [ ] Quit, fail, be dismissed or interrupt/resume a job. — evidence: `NOT_SELECTED`; mapping: livelihood
55. [ ] Hire/supervise/pay workers. — evidence: `UNMAPPED`; mapping: unmapped
56. [x] Browse, quote, buy, sell and barter, including fractional goods. E056 — evidence: `PASS`; mapping: major-integration, trade
57. [ ] Operate a shop, inn, workshop or service business. — evidence: `NOT_SELECTED`; mapping: livelihood
58. [ ] Obtain inputs, produce output, pay overhead and earn revenue. — evidence: `PASS`; mapping: livelihood, major-integration, trade
59. [ ] Borrow/lend, repay debts, pay taxes/rent and face insolvency. — evidence: `NOT_SELECTED`; mapping: storage
60. [ ] Transport goods and establish supply agreements or trade routes. — evidence: `NOT_SELECTED`; mapping: storage
61. [ ] Experience shortages, competition, changing demand and prices. — evidence: `NOT_SELECTED`; mapping: livelihood, trade
62. [x] Forage, gather herbs/fuel and discover resource deposits. E062 — evidence: `NOT_SELECTED`; mapping: survival-wildlife
63. [ ] Hunt, fish and trap actual supported resources/creatures. PARTIAL: — evidence: `NOT_SELECTED`; mapping: survival-wildlife
64. [x] Log, mine, quarry and excavate with permission/tools/labor. E064 — evidence: `NOT_SELECTED`; mapping: survival-wildlife
65. [x] Deplete resources and observe recovery or lasting damage. E065 — evidence: `NOT_SELECTED`; mapping: survival-wildlife
66. [ ] Process, transport and store raw materials. — evidence: `NOT_SELECTED`; mapping: storage
67. [x] Learn crafting recipes and use real workshops/tools. E067 — evidence: `NOT_SELECTED`; mapping: crafting
68. [x] Make food, medicine, clothing, tools, furniture and weapons. — evidence: `NOT_SELECTED`; mapping: crafting
69. [ ] Produce quality variation, failed work and recoverable waste. — evidence: `UNMAPPED`; mapping: unmapped
70. [ ] Repair, modify, salvage, dismantle and recycle. — evidence: `NOT_SELECTED`; mapping: equipment
71. [ ] Commission work and manage multi-stage production. — evidence: `UNMAPPED`; mapping: unmapped
72. [ ] Buy/rent/inherit/claim land and establish legal access. — evidence: `NOT_SELECTED`; mapping: buildings-travel
73. [ ] Check terrain, space and environmental suitability. — evidence: `NOT_SELECTED`; mapping: buildings-travel
74. [x] Build a shelter or house with actual materials, labor and time. MyGPT — evidence: `NOT_SELECTED`; mapping: buildings-travel
75. [x] Build workshops, shops, storage and public facilities. — evidence: `NOT_SELECTED`; mapping: buildings-travel
76. [ ] Construct roads, bridges, wells, walls, irrigation and tunnels. — evidence: `UNMAPPED`; mapping: unmapped
77. [ ] Pause/resume, renovate, expand and repair construction. — evidence: `NOT_SELECTED`; mapping: buildings-travel
78. [ ] Enter, furnish, occupy and use completed rooms/buildings. — evidence: `NOT_SELECTED`; mapping: buildings-travel, storage
79. [ ] Sell/lease, abandon, demolish or inherit property. — evidence: `UNMAPPED`; mapping: unmapped
80. [ ] Prepare soil, plant, irrigate and harvest seasonally. — evidence: `PASS`; mapping: livelihood, major-integration
81. [ ] Experience pests, crop disease, weather damage and spoilage. — evidence: `UNMAPPED`; mapping: unmapped
82. [ ] Feed, house, breed and train domestic animals. — evidence: `UNMAPPED`; mapping: unmapped
83. [ ] Produce animal products and maintain pastures. — evidence: `UNMAPPED`; mapping: unmapped
84. [ ] Observe wildlife grounded in stored or deterministically derived state. — evidence: `NOT_SELECTED`; mapping: survival-wildlife
85. [ ] Track feeding, territorial behavior, nesting and migration. — evidence: `UNMAPPED`; mapping: unmapped
86. [ ] Observe predator/prey and competition dynamics. — evidence: `UNMAPPED`; mapping: unmapped
87. [ ] Approach, frighten, evade or be attacked by wildlife. — evidence: `UNMAPPED`; mapping: unmapped
88. [ ] Tame/train only eligible creatures using supported mechanics. — evidence: `UNMAPPED`; mapping: unmapped
89. [ ] Observe vegetation growth, reproduction and succession. — evidence: `UNMAPPED`; mapping: unmapped
90. [ ] Protect, exploit or damage habitat with downstream consequences. — evidence: `UNMAPPED`; mapping: unmapped
91. [ ] Distinguish aggregate ecology from simulated individual animals. — evidence: `UNMAPPED`; mapping: unmapped
92. [ ] Watch changes occur while the player does nothing. — evidence: `UNMAPPED`; mapping: unmapped
93. [ ] Hide, trespass, disguise and evade detection. — evidence: `NOT_SELECTED`; mapping: social-crime
94. [ ] Pickpocket, steal, burgle and recover stolen property. — evidence: `NOT_SELECTED`; mapping: social-crime
95. [ ] Pick locks and bypass actual security. — evidence: `UNMAPPED`; mapping: unmapped
96. [ ] Smuggle, defraud, forge or sabotage where supported. — evidence: `UNMAPPED`; mapping: unmapped
97. [ ] Commit assault/homicide and persist the victim's outcome. — evidence: `PASS`; mapping: major-integration, social-crime
98. [x] Leave evidence, acquire witnesses and trigger reports. E098 — evidence: `PASS`; mapping: major-integration, social-crime
99. [x] Investigate crimes, identify suspects and collect bounties. E099 — evidence: `NOT_SELECTED`; mapping: social-crime
100. [ ] Face arrest, trial, restitution, imprisonment or exile. — evidence: `NOT_SELECTED`; mapping: social-crime
101. [ ] Escape, surrender, conceal involvement or negotiate resolution. — evidence: `NOT_SELECTED`; mapping: social-crime
102. [ ] Start, join, avoid and escape combat. — evidence: `NOT_SELECTED`; mapping: social-crime
103. [x] Use owned attacks and abilities with authoritative rolls/costs. Public — evidence: `PASS`; mapping: combat, major-integration
104. [ ] Move, pursue, use cover and exploit terrain. — evidence: `NOT_SELECTED`; mapping: combat, social-crime
105. [ ] Grapple, restrain, shove, disarm and incapacitate where rules allow. — evidence: `NOT_SELECTED`; mapping: combat, social-crime
106. [ ] Fight with allies and multiple opponents. — evidence: `UNMAPPED`; mapping: unmapped
107. [ ] Handle morale, surrender, retreat and pursuit. — evidence: `NOT_SELECTED`; mapping: combat, social-crime
108. [ ] Stabilize, rescue, heal, die and resolve aftermath/possessions. — evidence: `NOT_SELECTED`; mapping: combat, social-crime
109. [ ] Recruit companions, guards, guides and specialists. — evidence: `PASS`; mapping: major-integration, social-crime
110. [ ] Negotiate shares, wages, duties and boundaries. — evidence: `NOT_SELECTED`; mapping: social-crime
111. [ ] Travel as a party, share supplies and assign tasks. — evidence: `NOT_SELECTED`; mapping: social-crime
112. [ ] Handle refusal, loyalty, desertion and betrayal. — evidence: `PASS`; mapping: major-integration, social-crime
113. [x] Join/leave/found/dissolve a guild, company, cult or movement. MyGPT — evidence: `NOT_SELECTED`; mapping: organizations
114. [ ] Recruit members with consent, incentives and independent motives. — evidence: `NOT_SELECTED`; mapping: organizations
115. [x] Establish ranks, leadership, rules and succession. Verified explicit — evidence: `NOT_SELECTED`; mapping: organizations
116. [ ] Collect dues/donations, own premises and manage shared funds/items. — evidence: `NOT_SELECTED`; mapping: organizations
117. [ ] Hold meetings, ceremonies, performances and festivals. — evidence: `UNMAPPED`; mapping: unmapped
118. [x] Delegate organizational work and pursue collective goals. Verified — evidence: `NOT_SELECTED`; mapping: organizations
119. [ ] Experience schisms, rivalries and autonomous organizational activity. — evidence: `NOT_SELECTED`; mapping: organizations
120. [ ] Gain citizenship, office, patronage or political influence. — evidence: `PASS`; mapping: major-integration, organizations
121. [ ] Petition, campaign, legislate, administer and fund public works. — evidence: `NOT_SELECTED`; mapping: organizations
122. [ ] Negotiate treaties, borders, access, alliances and peace. — evidence: `UNMAPPED`; mapping: unmapped
123. [ ] Rebel, defect, establish independence or support a government. — evidence: `NOT_SELECTED`; mapping: organizations
124. [ ] Found settlements with land, population and resource costs. — evidence: `NOT_SELECTED`; mapping: civic
125. [ ] Expand housing, services, production and infrastructure. — evidence: `NOT_SELECTED`; mapping: civic
126. [ ] Attract migrants and face overcrowding/depopulation. — evidence: `NOT_SELECTED`; mapping: civic
127. [ ] Develop institutions, technology and economic specialization. — evidence: `NOT_SELECTED`; mapping: civic
128. [ ] Form states, dependencies and rival powers. — evidence: `NOT_SELECTED`; mapping: civic
129. [ ] Recruit/equip/pay/supply armies and crews. — evidence: `PASS`; mapping: civic, major-integration
130. [ ] Raid, defend, besiege and conduct campaigns. — evidence: `NOT_SELECTED`; mapping: civic
131. [ ] Disrupt supply, suffer desertion and manage occupation. — evidence: `NOT_SELECTED`; mapping: civic
132. [ ] Reconstruct after conflict and observe autonomous rise/decline. — evidence: `NOT_SELECTED`; mapping: civic
133. [ ] Learn through practice, teachers, books and experience. — evidence: `NOT_SELECTED`; mapping: crafting
134. [ ] Gain advancement, qualifications and server-owned abilities. — evidence: `PASS`; mapping: crafting, major-integration
135. [ ] Research technology or techniques and teach others. — evidence: `PASS`; mapping: major-integration
136. [ ] Use setting-specific magic/chakra/technology with prerequisites/costs. — evidence: `PASS`; mapping: major-integration
137. [ ] Counter, resist and investigate special powers. — evidence: `UNMAPPED`; mapping: unmapped
138. [ ] Accept/refuse/negotiate/abandon missions or create personal goals. — evidence: `NOT_SELECTED`; mapping: missions
139. [ ] Explore ruins, solve mysteries, rescue, escort and deliver. — evidence: `NOT_SELECTED`; mapping: missions
140. [ ] Meet or miss deadlines; objectives change as the world changes. — evidence: `PASS`; mapping: major-integration, missions
141. [ ] Resolve goals through multiple approaches and persist rewards/consequences. — evidence: `NOT_SELECTED`; mapping: missions
142. [ ] Live as a farmer, artisan, merchant, scholar, healer or innkeeper. — evidence: `NOT_SELECTED`; mapping: missions
143. [ ] Live as an outlaw, fugitive, hermit, performer or explorer. — evidence: `NOT_SELECTED`; mapping: missions
144. [ ] Lead a guild, religion, revolution, army or state. — evidence: `NOT_SELECTED`; mapping: missions
145. [ ] Become a D&D villain without receiving unearned powers/resources. — evidence: `NOT_SELECTED`; mapping: missions
146. [ ] Build/occupy a lair through the same property/construction mechanics. — evidence: `UNMAPPED`; mapping: unmapped
147. [ ] Recruit/pay/supply followers or minions with independent agency. — evidence: `NOT_SELECTED`; mapping: missions
148. [ ] Plan an evil objective with costs, stages, interruptions and failure. — evidence: `UNMAPPED`; mapping: unmapped
149. [ ] Face witnesses, authorities, rivals and adventuring opposition. — evidence: `NOT_SELECTED`; mapping: missions
150. [ ] Betray, defect, surrender, seek redemption or negotiate peace. — evidence: `NOT_SELECTED`; mapping: missions
151. [ ] Sail/navigate, maintain ships and manage crews where applicable. — evidence: `UNMAPPED`; mapping: unmapped
152. [ ] Operate vehicles, machines, communications and hacking where applicable. — evidence: `UNMAPPED`; mapping: unmapped
153. [ ] Explore space and manage life support only in supported settings. — evidence: `UNMAPPED`; mapping: unmapped
154. [ ] Apply unusual species/environment rules consistently. — evidence: `UNMAPPED`; mapping: unmapped
155. [ ] Receive state-grounded novel prose plus actionable location/options list. — evidence: `PASS`; mapping: major-integration, presentation
156. [ ] Receive images/maps consistent with actual gear, weather and geography. — evidence: `NOT_SELECTED`; mapping: presentation
157. [ ] Return to places and learn changes through plausible news/observation. — evidence: `NOT_SELECTED`; mapping: presentation
158. [x] Continue free-form play with no active quest or prescribed storyline. MyGPT — evidence: `NOT_SELECTED`; mapping: free-play

## Reproduction commands

- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-001.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-001-zd1sxr8k\pytest tests/test_bootstrap_failure_classification.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-002.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-002-py637v5_\pytest tests/test_civic_levy_namespace.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-003.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-003-iasglp_9\pytest tests/test_companion_autonomy_integration.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-004.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-004-inkcmasm\pytest tests/test_custom_setting_bootstrap.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-005.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-005-tsqmkxs1\pytest tests/test_major_02_06_completion.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-006.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-006-v9x2qsur\pytest tests/test_major_system_base_connections.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-007.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-007-9v005m59\pytest tests/test_major_system_route_projection.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-008.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-008-mod72pn8\pytest tests/test_major_warfare_connection.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-009.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-009-c6a37sm5\pytest tests/test_organization_office_consent.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-010.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-010-q0gs4b4v\pytest tests/test_setting_rules_setup_integration.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-011.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-011-c2gc7dxg\pytest tests/test_v430_confidentiality.py`
- `C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\.venv\Scripts\python.exe -m pytest -q --junitxml C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine\reports\major_integration_qualification_2026_09_16_fixed\unit-012.junit.xml --basetemp C:\Users\tombl\AppData\Local\Temp\checklist-unit-012-q_17a94_\pytest tests/test_v540_save_slots.py`
