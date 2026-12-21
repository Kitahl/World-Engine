# World Engine system plan and implementation review

**Current status and work queue** · [Unified master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md)

Use this before assigning work. Basis is Git 542963cb10494e1694af03861b35594365df84a4 plus the local 2.23 source manifest. Librarian identified runtime-action-routing on that commit. The uncommitted source takes precedence for runtime details. The catalog alone cannot confirm recent wiring.

## How to decide what to build

1. Find the original requirement below. Open the implementation note, current provider, caller and tests.
2. Identify where the chain stops. Separate an existing owner needing a public choice, a missing consequence, a missing example world and a missing test. Check live files when a plan says open.
3. For an autonomous feature, prove that the scheduler makes the decision without a player issuing the order. For a player feature, trace the visible choice through authorization, cost, consequence and save reload. For generated worlds, check the bootstrap defaults separately.
4. Check [Dot's player index](DOT_CHECKLIST_INDEX.md) for exact rows and automation groups. Run `scripts/plan_index.py --write` after reviewing the three evidence files. The command without --write detects drift. A passing scenario supports its stated scope only.

## Original eight implementation areas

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

## Expansion plans beyond the 158 actions

[Living-world expansion A–G](LIVING_WORLD_EXPANSION_CONTINUATION.md#L38), [civilization stages 1–8](AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md#L36) and [item stages 1–8](AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md#L40) overlap.

| Scope | Evidence in current source | Remaining boundary |
|---|---|---|
| A and D, civilization 1–2 | civilization_infrastructure.py, civilization_expansion.py and tests/test_civilization_expansion.py include roads and founding with physical and resource constraints. | Tunnel topology, broad terrain and annexation cases. |
| B, civilization 4 | civilization_polities.py and tests/test_civilization_warfare.py include policy-driven wars and occupation. The older future-work list predates these. | Existing territory and government prerequisites constrain formation. A player-led rebuild does not prove autonomous reconstruction. |
| C, civilization 3, items 1–6 | item_defaults.py enables bounded policies. item_management.py, item_policies.py, item_strategy.py and item_logistics.py use real stores and a scheduler. tests/test_inventory_223.py observes a market change. | Faction procurement can deliver to location stock. Do not assume an NPC or a faction inventory received it. General storage strategy, exclusive workforce allocation and arbitrary crafting remain open. |
| E, civilization 5 | civilization_culture.py and civilization_development.py support configured research and culture. | Open-ended invention and cross-setting diffusion. |
| F, items 7 | tests/test_base_creature_connections.py covers constrained creature behavior. | General caching, locomotion and species-specific planning. |
| G, civilization 6–8, items 8 | [CPU review](CPU_SCALABLE_WORLD_RESEARCH_REVIEW.md), [scheduler note](CPU_SCHEDULER_HARDENING_VERIFICATION.md), existing test_civilization_long_horizon.py and test_emergent_month_integration.py. | Current extreme-load, old-save upgrade and chunk equivalence checks, adaptive scale, graphical installation and real desktop ChatGPT approval. |

## Original emergent-life gaps

[EL-001 through EL-016](EMERGENT_LIFE_GAP_LEDGER.md) are historical findings. EL-001–003 and 014 have agency scheduler, provider isolation, incapacity and prefetch fixtures. EL-004 still needs an independently derived goal rather than only a preloaded goal. EL-005–008 now have employment, organization, demography and construction implementations. Inspect tests/test_emergent_employment_integration.py, test_emergent_organization_agency.py, test_emergent_demographic_generation.py and test_emergent_construction.py before extending. EL-009–011 have mission, knowledge transfer and interruption fixtures. Universal condition-to-mission, event-to-belief and interruption coverage remains unproven. EL-012–013 and 015–016 require fresh combined-world stress, delivery and runtime evidence.

This review covers the repository plans above. It does not certify every historical attachment or the full roadmap. Preserve the original notes as dated records. The 2.23 milestone records the specific cases run on this source.
