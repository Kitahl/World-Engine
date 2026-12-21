# World Engine 5.7 desktop • contract 2.23

**Current status and work queue** · [Unified master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md)

[System plan review](SYSTEM_PLAN_CROSSWALK.md) · [Player evidence index](DOT_CHECKLIST_INDEX.md)

## What players can use

1. Choose an optional origin in New Game. Pick a circumstance, a background, three strengths and one equipment pack. Standard leaves the prior setup unchanged. The artisan, scholar and scout receive ore, herbs or grain. Provisions add grain and supplies add timber. A political start raises standing with the first faction and records an introduction to its available leader with trust and respect. It grants no office. An employed start has a reserved clerk posting. An imprisoned start uses a one-day justice disposition.
2. Origin characters get a local account. These starts add 30 gp to the initial town reserve. Poor starts have 1 gp, wealthy 80, imprisoned 0, indebted 2 with 8 outstanding, others 10. There is one 1 gp tax. Local credit is a fixed 5 gp in either direction. Insolvency means cash is below debt plus tax. Work can restore solvency. Existing storage rent stays separate.
3. Family choices need a known adult age, an eligible local NPC and consent to each stage. The NPC's household_consent specifies character_id and the allowed actions. The household can support a consenting adult dependent. Succession requires an existing character identified by successor_id and a reciprocal accepts_succession_from in the heir's notes. Both age and availability are checked. Available assets pass after account settlement. Unfunded obligations and disputed items stay with the predecessor. No automatic family generation.
4. Enabled survival uses dated character notes (birth_date), the world clock and character conditions. At age 65 add 2 fatigue per day. Poison adds 8, disease 6 and lasting injury 4. Lasting injury adds 25% to on-foot travel minutes. These are adjustable game design choices in player_health.py. They do not model medical outcomes. Supply item metadata survival.treatment accepts wounded, poisoned, diseased or lasting_injury. Each matching use consumes one unit. Wound care restores up to 3 HP. The scenarios seed conditions explicitly. There is no claim of a general infection or injury generator.
5. An eligible NPC can borrow an approved item. Disputed quantities are protected. Return stolen stock through restitution. Shared, abandoned and lost storage use the existing claim ledger. Storage spoilage requires storage_life_minutes. Durability still comes from real equipment use.
6. Existing autonomous supply targets handle NPC purchases and faction procurement. The player can observe market stock through a quote after waiting. Goods go to the NPC or designated settlement stock. A member's own inventory stays separate.

## Scope

Check the automated receipts for origins-223, family-223, health-223, property-223, inventory-223 and finance-223. These use disposable generated or configured saves. Automated player sessions and extracted bridge checks are distinct from a graphical ChatGPT Desktop session. Historical stress runs do not qualify this build.
