# Desktop review and effect examples

[Integrated replay](desktop_replay_final_226.json) reproduced every row below after the four fixes. [Stale approval results](desktop_revision_226.json) and the [combined developer lookup](desktop_evidence_226.json) use that same source snapshot.

[Evidence guide](DESKTOP_ACCESS_226.md) · [All six preview fields and test names](desktop_operation_trace_226.json) · [Controller evidence](C12_RUNTIME_ACTIONS.md) · [Input schemas](ACTION_CONTROLLER_INDEX.md)

Each row follows one offered choice through the bridge to a completed public step. A different preset means that the original scripted parameters were not offered verbatim. Selecting an action can result in an in-game refusal or interruption. For example a bell stopped the 120-minute shift after 60 minutes. Its receipt reports the time actually worked.

This replay used synthetic save copies captured earlier. It predates the follow-up fixes for mission menus, civic visibility, survival and long freight links. The input hash for the replay was `39804fe8d5336d2fd351834a522490b0d9361d5f7228e5da9b338d4e9a535a75`. It excludes the earlier capture process. A generated troop candidate identifier was removed from the example.

**How to read changes.** The [state observer](../tests/c1_turn_probe.py) compares campaign clock and revision together, the random seed and counter, inventories, balances, economic transactions, resource nodes, equipment material and rule reservations, player activities, work shifts, events, characters and NPCs where present. A clock change can be a revision only. A dash means no difference in those fields. Domain tables outside the sample can still change. Event types include concurrent scheduled effects. These are developer observations, never player-facing knowledge.

Time was unquoted in 31 reviews. All 31 recorded zero applied minutes in this sample. Cost was unquoted in 217 reviews. The label or another detail may supply extra terms. Do not infer that an unquoted action is free.


## actor.move · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `actor.move` | Exact | Road | 60 min | 60 | characters, clock, events, random | movement, world_advance | [test_public_map_leg_preview_and_committed_arrival](../tests/test_travel_settlement.py) |

## agency.affordance.execute · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `agency.affordance.execute` | Exact | Investigate local services | 120 min | 120 | clock, events, random | mechanism_executed, world_advance, world_state_change | [test_investigate_visible_affordance_once](../tests/test_c1_legacy_paths.py) |

## combat.end · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `combat.end` | Exact | Withdraw | Not quoted | 0 | clock, events | combat_end | [test_duel_response_and_controlled_withdrawal](../tests/test_c1_legacy_paths.py) |

## combat.next · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `combat.next` | Exact | Continue your active combat | Not quoted | 0 | characters, clock, events, random | combat_turn, rule_activity | [test_duel_response_and_controlled_withdrawal](../tests/test_c1_legacy_paths.py) |

## combat.start · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `combat.start` | Other preset | Foe | Not quoted | 0 | clock, events, random | combat_start | [test_duel_response_and_controlled_withdrawal](../tests/test_c1_legacy_paths.py) |

## economy.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `economy.interact:barter` | Other preset | Barter · give 1 Apples for 1 Bread · Town Stall · Pay 2.25 gp | About 10 min outside combat | 10 | clock, economy_transactions, events, inventories, owner_balances, random | economy_barter, world_advance | [test_public_barter_reopens_replays_and_projects_no_market_private_state](../tests/test_public_market_barter.py) |
| `economy.interact:borrow` | Exact | Borrow 5 gp · town treasury | Not quoted | 0 | clock, events, owner_balances | personal_finance | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:browse` | Exact | Open Stall | Not quoted | 0 | — | — | [test_public_enforce_discovers_and_executes_direct_market_call](../tests/test_unified_player_action_discovery.py) |
| `economy.interact:buy` | Exact | 1 Bread at Market B | About 10 min outside combat | 10 | clock, economy_transactions, events, inventories, owner_balances | economy_buy, world_advance | [test_dialogue_move_trade_wait_and_context_reopen_work_with_policy_off](../tests/test_pbem_off_gameplay_chains.py) |
| `economy.interact:collect` | Exact | Collect 5 gp · town treasury | Not quoted | 0 | clock, events, owner_balances | personal_finance | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:finances` | Exact | Finances · debt 0 gp · tax 1 gp · owed to you 0 gp · cash 10 gp | Not quoted | 0 | — | — | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:inspect` | Exact | Inspect Open Stall | Not quoted | 0 | — | — | [test_local_population_environment_market_and_private_market](../tests/test_c1_legacy_paths.py) |
| `economy.interact:lend` | Exact | Lend 5 gp · town treasury | Not quoted | 0 | clock, events, owner_balances | personal_finance | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:market` | Exact | Market listings · Open Stall | Not quoted | 0 | — | — | [test_market_read_uses_the_visible_stall](../tests/test_c12_public_reads.py) |
| `economy.interact:pay_tax` | Exact | Pay Tax 1 gp · town treasury | Not quoted | 0 | clock, events, owner_balances | personal_finance | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:quote` | Exact | Quote Bread · Market B | 0 min | 0 | — | — | [test_dialogue_move_trade_wait_and_context_reopen_work_with_policy_off](../tests/test_pbem_off_gameplay_chains.py) |
| `economy.interact:repay` | Exact | Repay 5 gp · town treasury | Not quoted | 0 | clock, events, owner_balances | personal_finance | [test_tax_loans_replay_and_conservation](../tests/test_finance_223.py) |
| `economy.interact:sell` | Exact | 2 Grain at Farm Market | About 10 min outside combat | 10 | clock, economy_transactions, events, inventories, owner_balances | economy_sell, world_advance | [test_standalone_harvest_to_public_sale](../tests/test_standalone_production.py) |

## environment.interact · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `environment.interact:douse` | Exact | Douse dry hay · Camp (0, 0, 0) with water_bucket · 10 min | About 10 min outside combat | 10 | clock, events | environment_extinguished, world_advance | [test_public_environment_uses_owned_items_and_persists_the_effect](../tests/test_c12_outdoor_operations.py) |
| `environment.interact:extinguish` | Other preset | Extinguish dry hay · Camp (0, 0, 0) with blanket · 10 min | About 10 min outside combat | 10 | clock, events | environment_extinguished, world_advance | [test_public_environment_uses_owned_items_and_persists_the_effect](../tests/test_c12_outdoor_operations.py) |
| `environment.interact:ignite` | Exact | Ignite dry hay · Camp (0, 0, 0) with torch · 10 min | About 10 min outside combat | 10 | clock, events, random | environment_ignited, world_advance | [test_public_environment_uses_owned_items_and_persists_the_effect](../tests/test_c12_outdoor_operations.py) |
| `environment.interact:inspect` | Exact | Inspect the current environment | Not quoted | 0 | — | — | [test_local_population_environment_market_and_private_market](../tests/test_c1_legacy_paths.py) |

## equipment.interact · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `equipment.interact:cancel_maintenance` | Exact | Cancel recharge · Field device | Not quoted | 0 | clock, equipment_material_reservations, events | equipment_maintenance_cancelled | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:equip` | Exact | Field device | About 1 min outside combat | 1 | clock, events, random | equipment_equipped, world_advance | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:recharge` | Exact | Recharge Field device at Town smithy · ready in 5 min | Not quoted | 0 | clock, equipment_material_reservations, events | equipment_maintenance_started | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:repair` | Exact | Repair Field device at Town smithy · ready in 5 min | Not quoted | 0 | clock, equipment_material_reservations, events | equipment_maintenance_started | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:resume_maintenance` | Exact | Resume repair · Field device at Town smithy · 1 min remaining | Not quoted | 0 | clock, events | equipment_maintenance_resumed | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:snapshot` | Exact | Review your equipment | Not quoted | 0 | — | — | [test_local_inspections_and_rules_are_bound_to_hero](../tests/test_c1_legacy_paths.py) |
| `equipment.interact:unequip` | Exact | Field device | About 1 min outside combat | 1 | clock, events | equipment_unequipped, world_advance | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |
| `equipment.interact:use` | Exact | Use Field device · Activate field device · 1 min · 1 charge(s) | About 1 min outside combat | 1 | clock, events | equipment_item_used, rule_activity, world_advance | [test_public_maintenance_resume_then_cancel_preserves_material_accounting](../tests/test_c12_interruptions.py) |

## institutions.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `institutions.interact:abandon_mission` | Exact | Abandon mission · Bring the report | 0 min | 0 | clock, events, owner_balances | institution_mission_refunded | [test_refusal_is_private_and_other_actor_can_accept_then_abandon](../tests/test_mission_lifecycle.py) |
| `institutions.interact:accept_mission` | Exact | Accept mission · Bring the report · Check the ford or the ridge and return. · reward 25 gp and 10 XP | 0 min | 0 | clock, events | institution_mission_accepted | [test_refusal_is_private_and_other_actor_can_accept_then_abandon](../tests/test_mission_lifecycle.py) |
| `institutions.interact:accept_work_terms` | Exact | Local work | 120 min | 60 | clock, events, player_activities, player_job_shifts, random | player_employment_started, work_bell, world_advance | [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py) |
| `institutions.interact:cancel_mission` | Exact | Cancel mission · Help the town | 0 min | 0 | clock, events, owner_balances | institution_mission_refunded | [test_public_turn_accept_status_cancel_refunds_and_replays_after_migration](../tests/test_public_mission_lifecycle.py) |
| `institutions.interact:cancel_teaching` | Exact | Cancel lesson · Rope craft · 0/120 min studied | 0 min | 0 | clock, events, owner_balances | institution_teaching_cancelled | [test_public_teaching_cancel_refunds_once_and_prevents_late_settlement](../tests/test_c12_interruptions.py) |
| `institutions.interact:cancel_work_shift` | Exact | Cancel shift · Local work | 0 min | 0 | clock, events, player_activities, player_job_shifts | player_employment_cancelled | [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py) |
| `institutions.interact:get_teaching` | Exact | Lesson status · Local technique · 60/60 min studied · completed | 0 min | 0 | — | — | [test_generated_level_one_rules_teaching_and_earned_advancement](../tests/test_setting_rules_setup_integration.py) |
| `institutions.interact:get_work_shift` | Exact | Shift status · Local work · cancelled | 0 min | 0 | — | — | [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py) |
| `institutions.interact:mission_offers` | Exact | Institutions · mission offers | 0 min | 0 | — | — | [test_refusal_is_private_and_other_actor_can_accept_then_abandon](../tests/test_mission_lifecycle.py) |
| `institutions.interact:mission_status` | Exact | Mission status · Bring the report | 0 min | 0 | — | — | [test_negotiated_deadline_allows_both_authored_routes_and_one_payment](../tests/test_mission_lifecycle.py) |
| `institutions.interact:negotiate_mission` | Exact | Negotiate mission · Bring the report · Allow two extra hours · 120 min extension | 0 min | 0 | clock | — | [test_negotiated_deadline_allows_both_authored_routes_and_one_payment](../tests/test_mission_lifecycle.py) |
| `institutions.interact:refuse_mission` | Exact | Refuse mission · Bring the report | 0 min | 0 | clock | — | [test_refusal_is_private_and_other_actor_can_accept_then_abandon](../tests/test_mission_lifecycle.py) |
| `institutions.interact:resume_work_shift` | Exact | Local work | 60 min | 60 | clock, events, player_activities, player_job_shifts | player_employment_dismissed, work_bell, world_advance | [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py) |
| `institutions.interact:start_teaching` | Exact | Local technique | 0 min to enroll · 60 min of study in 60 min sessions | 0 | clock, events | institution_teaching_started | [test_generated_level_one_rules_teaching_and_earned_advancement](../tests/test_setting_rules_setup_integration.py) |
| `institutions.interact:training_offerings` | Exact | Browse local training | 0 min | 0 | — | — | [test_existing_public_teaching_unlocks_same_recipe_gate_without_source_overwrite](../tests/test_player_recipe_learning.py) |
| `institutions.interact:work_offers` | Exact | Browse local work offers | 0 min | 0 | — | — | [test_unfinished_contract_reopens_and_releases_capacity](../tests/test_employment_222.py) |
| `institutions.interact:work_shift` | Exact | Public labor | 60 min | 60 | clock, events, owner_balances, player_activities, player_job_shifts, random | player_employment_payment, player_employment_started, world_advance | [test_root_turn_interruption_then_resume_pays_once_for_exact_residual](../tests/test_public_job_adversarial.py) |

## npc.dialogue.context · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `npc.dialogue.context` | Other preset | Mira | About 5 min outside combat | 5 | clock, events, random | npc_interaction, world_advance | [test_cue_dialogue_and_server_owned_roll](../tests/test_c1_legacy_paths.py) |

## player.advancement.interact · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.advancement.interact:advance` | Exact | Apply earned advancement · level 2 | 0 min | 0 | characters, clock, events | advancement | [test_generated_level_one_rules_teaching_and_earned_advancement](../tests/test_setting_rules_setup_integration.py) |
| `player.advancement.interact:options` | Exact | Browse progression | 0 min | 0 | — | — | [test_character_options_status_and_local_discovery](../tests/test_c12_public_reads.py) |
| `player.advancement.interact:status` | Exact | Check advancement status | 0 min | 0 | — | — | [test_character_options_status_and_local_discovery](../tests/test_c12_public_reads.py) |

## player.business.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.business.interact:cancel_commission` | Exact | Iron hand tool | 0 min | 0 | clock, economy_transactions, events | workshop_commission | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:close_vacancy` | Exact | Close workshop vacancy · hero-mill | 0 min | 0 | clock, economy_transactions | — | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |
| `player.business.interact:collect_commission` | Exact | Iron hand tool | 0 min | 0 | clock, economy_transactions, events, inventories, owner_balances | workshop_commission | [test_public_workshop_stage_prices_and_times_match_approved_turns](../tests/test_c2_action_language.py) |
| `player.business.interact:disable_lifecycle` | Exact | Business · disable running costs · hero-mill | 0 min | 0 | clock, economy_transactions, events | player_business_lifecycle_control | [test_overhead_recovery_pays_once_before_disabling_future_costs](../tests/test_c12_business_operations.py) |
| `player.business.interact:dispatch_commission` | Exact | Iron hand tool to Frost Spire | 0 min to dispatch · 2 h freight | 0 | clock, economy_transactions, events, inventories | economy_shipment_departed, workshop_commission | [test_public_workshop_stage_prices_and_times_match_approved_turns](../tests/test_c2_action_language.py) |
| `player.business.interact:enable_lifecycle` | Exact | Recurring operating costs | 0 min | 0 | clock, economy_transactions, events | player_business_lifecycle_control | [test_overhead_recovery_pays_once_before_disabling_future_costs](../tests/test_c12_business_operations.py) |
| `player.business.interact:finish_commission` | Exact | Iron hand tool | 30 min | 30 | clock, economy_transactions, events, inventories, owner_balances, resource_nodes | economy_consumption, economy_resource_extracted, sim_growth, workshop_commission, world_advance | [test_public_workshop_stage_prices_and_times_match_approved_turns](../tests/test_c2_action_language.py) |
| `player.business.interact:operate` | Exact | Business · operate · hero-mill | 60 min | 60 | clock, economy_transactions, events, inventories, random | economy_production, world_advance | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |
| `player.business.interact:options` | Exact | Review local business and workshop offers | 0 min | 0 | — | — | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:pause` | Exact | Business · pause · hero-mill | 0 min | 0 | clock, economy_transactions, events | player_business_control | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |
| `player.business.interact:place_commission` | Exact | Commission 2 × Iron hand tool · delivery to Frost Spire | 0 min to order · 60 min work, 2 h freight | 0 | clock, economy_transactions, events | workshop_commission | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:post_vacancy` | Other preset | Post workshop vacancy · 1 gp / 60 min · guild-mill | 0 min | 0 | clock, economy_transactions | — | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |
| `player.business.interact:prepare_commission` | Exact | Iron hand tool | 30 min | 30 | clock, economy_transactions, events, inventories, owner_balances, random, resource_nodes | sim_growth, workshop_commission, world_advance | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:purchase` | Exact | Cinder Hollow | 0 min | 0 | clock, economy_transactions, events, owner_balances | player_business_acquired | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:quote` | Exact | Business · quote · Cinder Hollow · 25 gp | 0 min | 0 | — | — | [test_paid_commission_cancellation_and_workshop_acquisition_receipts](../tests/test_c12_business_operations.py) |
| `player.business.interact:recover` | Exact | Overdue operating costs | 0 min | 0 | clock, economy_transactions, events, owner_balances | player_business_lifecycle_control | [test_overhead_recovery_pays_once_before_disabling_future_costs](../tests/test_c12_business_operations.py) |
| `player.business.interact:resume` | Exact | Business · resume · hero-mill | 0 min | 0 | clock, economy_transactions, events | player_business_control | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |
| `player.business.interact:set_market_prices` | Exact | Lower prices · Mill Shop · customers pay 0.9× · shop pays 0.45× | 0 min | 0 | clock, economy_transactions | — | [test_desktop_owner_price_choice](../tests/test_desktop_world_controls.py) |
| `player.business.interact:set_service_terms` | Exact | Close reservations · Waterside Inn | 0 min | 0 | clock, economy_transactions | — | [test_desktop_inn](../tests/test_desktop_world_controls.py) |
| `player.business.interact:set_supply_agreement` | Exact | Accept Grain supply · Grain Market to Mill Shop | 0 min | 0 | clock, economy_transactions | — | [test_desktop_supply_toggle](../tests/test_desktop_supply.py) |
| `player.business.interact:status` | Exact | Business · status · hero-mill | 0 min | 0 | — | — | [test_production_and_vacancy_receipts_follow_owned_producer](../tests/test_c12_business_operations.py) |

## player.companions.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.companions.interact:accept_combat_role` | Exact | Accept combat role · Guide | 5 min | 5 | clock, events | player_companion_combat_role_accepted, world_advance | [test_combat_consent_can_end_without_dismissing_the_companion](../tests/test_c12_group_operations.py) |
| `player.companions.interact:accept_duty` | Exact | Assign Guide · Watch duty watch-square · 60 min · 2 gp | 5 min | 5 | clock, events | mechanism_executed, player_companion_duty_accepted, world_advance | [test_companion_ends_duty_then_leaves_without_a_second_payment](../tests/test_c12_group_operations.py) |
| `player.companions.interact:dismiss` | Exact | Dismiss Guide | 0 min | 0 | clock, events | player_companion_dismissed | [test_companion_ends_duty_then_leaves_without_a_second_payment](../tests/test_c12_group_operations.py) |
| `player.companions.interact:duty_options` | Exact | Check available duties · Guide | 0 min | 0 | — | — | [test_public_exact_duty_plan_accept_work_pay_once_replay_and_reopen](../tests/test_player_companion_duties.py) |
| `player.companions.interact:end_combat_role` | Exact | End combat role · Guide | 0 min | 0 | clock, events | player_companion_combat_role_ended | [test_combat_consent_can_end_without_dismissing_the_companion](../tests/test_c12_group_operations.py) |
| `player.companions.interact:end_duty` | Exact | End duty · Guide | 0 min | 0 | clock, events | player_companion_duty_ended | [test_companion_ends_duty_then_leaves_without_a_second_payment](../tests/test_c12_group_operations.py) |
| `player.companions.interact:negotiate_terms` | Exact | Discuss terms · Guide · 2 gp up front · 25% of local sales · duties none · carries up to 2 units (bread) | 5 min | 5 | clock, events, owner_balances | player_companion_logistics, world_advance | [test_custody_travels_and_return_is_bounded_by_entrusted_stock](../tests/test_party_logistics.py) |
| `player.companions.interact:options` | Exact | Browse companions | 0 min | 0 | — | — | [test_http_text_plan_discovery_and_travel_execute_without_guessed_verbs](../tests/test_public_proposal_execution.py) |
| `player.companions.interact:recruit` | Exact | Guide | 5 min | 5 | clock, events, random | player_companion_recruited, world_advance | [test_companion_ends_duty_then_leaves_without_a_second_payment](../tests/test_c12_group_operations.py) |
| `player.companions.interact:return_supply` | Exact | Retrieve 1 bread · Guide | 5 min | 5 | clock, events, inventories | player_companion_logistics, world_advance | [test_custody_travels_and_return_is_bounded_by_entrusted_stock](../tests/test_party_logistics.py) |
| `player.companions.interact:share_supply` | Exact | Share 1 bread · Guide | 5 min | 5 | clock, events, inventories | player_companion_logistics, world_advance | [test_custody_travels_and_return_is_bounded_by_entrusted_stock](../tests/test_party_logistics.py) |
| `player.companions.interact:status` | Exact | Check party status | 0 min | 0 | — | — | [test_companion_ends_duty_then_leaves_without_a_second_payment](../tests/test_c12_group_operations.py) |

## player.construction.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.construction.interact:expand` | Exact | Expand structure footprint · 25% wider and deeper · Small Shed · 5 gp, 2 wood · 30 min | 30 min | 30 | clock, events, inventories, owner_balances | player_structure_maintained, world_advance | [test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets](../tests/test_construction_management.py) |
| `player.construction.interact:options` | Exact | Browse construction | 0 min | 0 | — | — | [test_construction_status_matches_the_discovered_project](../tests/test_c12_public_reads.py) |
| `player.construction.interact:pause` | Exact | Pause construction · Small Shed | 0 min | 0 | clock | — | [test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets](../tests/test_construction_management.py) |
| `player.construction.interact:quote` | Exact | Small Shed | 0 min | 0 | — | — | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.construction.interact:renovate` | Exact | Renovate and reinforce · 20 → 25 integrity · Small Shed · 5 gp, 2 wood · 30 min | 30 min | 30 | clock, events, inventories, owner_balances | player_structure_maintained, world_advance | [test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets](../tests/test_construction_management.py) |
| `player.construction.interact:repair` | Exact | Repair structure · 14 → 20 integrity · Small Shed · 2.5 gp, 1 wood · 30 min | 30 min | 30 | clock, events, inventories, owner_balances | player_structure_maintained, world_advance | [test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets](../tests/test_construction_management.py) |
| `player.construction.interact:resume` | Exact | Resume construction · Small Shed | 0 min | 0 | clock | — | [test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets](../tests/test_construction_management.py) |
| `player.construction.interact:start` | Exact | Small Shed | 0 min | 0 | clock, events, inventories, owner_balances | player_construction_started | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.construction.interact:status` | Exact | Check Small Shed · active · 0/1 work | 0 min | 0 | — | — | [test_construction_status_matches_the_discovered_project](../tests/test_c12_public_reads.py) |
| `player.construction.interact:work` | Exact | Work on Small Shed · 60 min | 60 min | 60 | clock, events, player_activities, random | location_link, player_construction_worked, world_advance | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |

## player.crafting.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.crafting.interact:craft` | Exact | Bread | 120 min | 120 | clock, economy_transactions, events, inventories, random | player_crafting_completed, world_advance | [test_disable_after_commit_preserves_receipt_but_blocks_new_actions](../tests/test_c1_public_boundary.py) |
| `player.crafting.interact:options` | Exact | Review crafting recipes and required materials | 0 min | 0 | — | — | [test_existing_public_teaching_unlocks_same_recipe_gate_without_source_overwrite](../tests/test_player_recipe_learning.py) |

## player.discovery.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.discovery.interact:actions` | Exact | Discovery · actions | 0 min | 0 | — | — | [test_character_options_status_and_local_discovery](../tests/test_c12_public_reads.py) |
| `player.discovery.interact:inspect` | Exact | Merchant [2] | 0 min | 0 | — | — | [test_desktop_discovery_choices_execute_and_journal_is_actor_local](../tests/test_observation_choices.py) |
| `player.discovery.interact:journal` | Exact | Discovery journal | 0 min | 0 | — | — | [test_desktop_discovery_choices_execute_and_journal_is_actor_local](../tests/test_observation_choices.py) |
| `player.discovery.interact:listen` | Exact | Listen (5 min) | 5 min | 5 | clock, events, random | player_discovery, world_advance | [test_desktop_discovery_choices_execute_and_journal_is_actor_local](../tests/test_observation_choices.py) |
| `player.discovery.interact:options` | Exact | Browse local observations | 0 min | 0 | — | — | [test_character_options_status_and_local_discovery](../tests/test_c12_public_reads.py) |
| `player.discovery.interact:read` | Exact | Notice [1] | 0 min | 0 | clock, events | player_discovery | [test_discovered_fact_secret_and_rumor_stay_distinct](../tests/test_knowledge_222.py) |
| `player.discovery.interact:search` | Exact | Search the area (10 min) | 10 min | 10 | clock, events | player_discovery, world_advance | [test_desktop_discovery_choices_execute_and_journal_is_actor_local](../tests/test_observation_choices.py) |

## player.farming.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.farming.interact:harvest` | Exact | grain | 60 min | 60 | clock, events, inventories, resource_nodes | economy_resource_extracted, world_advance | [test_standalone_harvest_to_public_sale](../tests/test_standalone_production.py) |
| `player.farming.interact:irrigate` | Exact | grain | 10 min | 10 | clock, events, inventories | player_crop_lifecycle, world_advance | [test_standalone_harvest_to_public_sale](../tests/test_standalone_production.py) |
| `player.farming.interact:pause` | Exact | grain | 0 min | 0 | clock, events | player_farming_control | [test_public_farm_pause_resume_preserves_stock_and_never_backfills_paused_time](../tests/test_player_farming.py) |
| `player.farming.interact:plant` | Exact | grain | 10 min | 10 | clock, events, inventories | player_crop_lifecycle, world_advance | [test_standalone_harvest_to_public_sale](../tests/test_standalone_production.py) |
| `player.farming.interact:prepare_soil` | Exact | grain | 10 min | 10 | clock, events, random | player_crop_lifecycle, world_advance | [test_standalone_harvest_to_public_sale](../tests/test_standalone_production.py) |
| `player.farming.interact:resume` | Exact | grain | 0 min | 0 | clock, events | player_farming_control | [test_public_farm_pause_resume_preserves_stock_and_never_backfills_paused_time](../tests/test_player_farming.py) |
| `player.farming.interact:status` | Exact | Check field status | 0 min | 0 | — | — | [test_http_text_plan_discovery_and_travel_execute_without_guessed_verbs](../tests/test_public_proposal_execution.py) |
| `player.farming.interact:work` | Exact | grain | 60 min | 60 | clock, events, inventories, resource_nodes | economy_resource_extracted, world_advance | [test_public_farm_pause_resume_preserves_stock_and_never_backfills_paused_time](../tests/test_player_farming.py) |

## player.housing.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.housing.interact:occupy` | Exact | Occupy Modest Home | 0 min | 0 | clock, events | player_housing_occupy | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.housing.interact:options` | Exact | Browse housing | 0 min | 0 | — | — | [test_housing_status_matches_the_discovered_property](../tests/test_c12_public_reads.py) |
| `player.housing.interact:quote` | Exact | Modest Home | 0 min | 0 | — | — | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.housing.interact:start` | Exact | Modest Home | 0 min | 0 | clock, events, inventories, owner_balances | player_housing_started | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.housing.interact:status` | Exact | Check Modest Home · active · 0/2 work | 0 min | 0 | — | — | [test_housing_status_matches_the_discovered_property](../tests/test_c12_public_reads.py) |
| `player.housing.interact:vacate` | Exact | Vacate Modest Home | 0 min | 0 | clock, events | player_housing_vacate | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |
| `player.housing.interact:work` | Exact | Work on Modest Home · 60 min | 60 min | 60 | clock, events, player_activities, random | player_housing_worked, world_advance | [test_building_offers_use_real_quotes_and_advance_projects](../tests/test_standalone_building.py) |

## player.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.interact:activate` | Exact | Activate crate | 1 min | 1 | clock, events | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:carry` | Exact | Carry crate | 1 min | 1 | clock, events, inventories | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:claim_bounty` | Exact | Claim bounty for theft | 5 min | 5 | clock, events, owner_balances | crime_claim_bounty, world_advance | [test_witness_report_unlocks_investigation_and_a_single_bounty](../tests/test_c12_interaction_offers.py) |
| `player.interact:close` | Exact | Close crate | 1 min | 1 | clock, events | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:gift` | Exact | Give 1 Apple to Zora | 1 min | 1 | clock, events, inventories, random | gift, world_advance | [test_late_and_ambiguous_targets_and_transferable_goods](../tests/test_c12_interaction_offers.py) |
| `player.interact:inspect` | Exact | Inspect crate | 0 min | 0 | — | — | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:investigate_crime` | Exact | Investigate theft | 30 min | 30 | clock, events | crime_investigate_crime, world_advance | [test_witness_report_unlocks_investigation_and_a_single_bounty](../tests/test_c12_interaction_offers.py) |
| `player.interact:open` | Exact | Open crate | 1 min | 1 | clock, events, random | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:options` | Exact | Your current local scene | 0 min | 0 | — | — | [test_local_inspections_and_rules_are_bound_to_hero](../tests/test_c1_legacy_paths.py) |
| `player.interact:pickpocket` | Exact | Pickpocket Local | 1 min | 1 | clock, events, random | pickpocket_detected, world_advance | [test_stolen_quantity_is_not_owned_or_giftable](../tests/test_property_223.py) |
| `player.interact:place` | Exact | Place Apple on crate | 1 min | 1 | clock, events, inventories | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:pull` | Exact | Pull crate west | 1 min | 1 | clock, events | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:push` | Exact | Push crate north | 1 min | 1 | clock, events | scene_object_interaction, world_advance | [test_real_object_choices_follow_world_state_and_player_direction](../tests/test_c12_interaction_offers.py) |
| `player.interact:rent_lodging` | Exact | Waterside Inn | 60 min | 60 | clock, economy_transactions, events, inventories, owner_balances, random | economy_production, lodging_rental, world_advance | [test_desktop_inn](../tests/test_desktop_world_controls.py) |
| `player.interact:report_crime` | Exact | Report theft | 5 min | 5 | clock, events, random | crime_report, world_advance | [test_witness_report_unlocks_investigation_and_a_single_bounty](../tests/test_c12_interaction_offers.py) |
| `player.interact:sneak` | Exact | Sneak past Zora | 1 min | 1 | clock, events, random | sneak, world_advance | [test_late_and_ambiguous_targets_and_transferable_goods](../tests/test_c12_interaction_offers.py) |
| `player.interact:surrender_crime` | Exact | Surrender for trespass | 5 min | 5 | clock, events, random | crime_surrender_crime, world_advance | [test_public_surrender_persists_a_lawful_case_state_without_forging_penalty](../tests/test_public_crime_reporting.py) |

## player.justice.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.justice.interact:attempt_conceal` | Exact | Justice · attempt conceal · theft (open, case 1) | 5 min | 5 | clock, events, random | justice_action, world_advance | [test_attempt_outcomes_are_visible_without_private_rolls](../tests/test_c12_case_outcomes.py) |
| `player.justice.interact:attempt_escape` | Exact | Justice · attempt escape · theft (surrendered, case 1) | 5 min | 5 | clock, events, random | justice_action, world_advance | [test_attempt_outcomes_are_visible_without_private_rolls](../tests/test_c12_case_outcomes.py) |
| `player.justice.interact:comply` | Exact | Justice · comply · theft (adjudicated, case 1) | 5 min | 5 | clock, events | justice_action, world_advance | [test_registered_justice_public_contract_time_custody_replay_and_reopen](../tests/test_public_registered_justice.py) |
| `player.justice.interact:negotiate` | Exact | Justice · negotiate · theft (surrendered, case 1) | 10 min | 10 | clock, events, random | justice_action, world_advance | [test_public_surrender_negotiate_pay_release_and_reopen](../tests/test_public_justice_settlement.py) |
| `player.justice.interact:options` | Exact | Browse legal cases | 0 min | 0 | — | — | [test_registered_justice_public_contract_time_custody_replay_and_reopen](../tests/test_public_registered_justice.py) |
| `player.justice.interact:status` | Exact | Check legal status | 0 min | 0 | — | — | [test_registered_justice_public_contract_time_custody_replay_and_reopen](../tests/test_public_registered_justice.py) |
| `player.justice.interact:surrender` | Exact | Justice · surrender · theft (open, case 1) | 5 min | 5 | clock, events, random | justice_action, world_advance | [test_registered_justice_public_contract_time_custody_replay_and_reopen](../tests/test_public_registered_justice.py) |

## player.knowledge.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.knowledge.interact:contradict` | Exact | Correct a lie to Local [2] about belief #1 (5 min) | 5 min | 5 | clock, events | information_transfer, world_advance | [test_lie_does_not_change_sender_or_world_and_correction_is_listener_scoped](../tests/test_knowledge_222.py) |
| `player.knowledge.interact:journal` | Exact | Knowledge · journal | 0 min | 0 | — | — | [test_discovered_fact_secret_and_rumor_stay_distinct](../tests/test_knowledge_222.py) |
| `player.knowledge.interact:lie` | Exact | Lie to Local [2] about belief #1 (5 min) | 5 min | 5 | clock, events, random | information_transfer, world_advance | [test_lie_does_not_change_sender_or_world_and_correction_is_listener_scoped](../tests/test_knowledge_222.py) |
| `player.knowledge.interact:options` | Exact | Knowledge · options | 0 min | 0 | — | — | [test_journal_and_options_are_actor_scoped_belief_views](../tests/test_player_knowledge.py) |
| `player.knowledge.interact:share_secret` | Exact | Confide in Local [1] about belief #2 (5 min) | 5 min | 5 | clock, events, random | information_transfer, world_advance | [test_discovered_fact_secret_and_rumor_stay_distinct](../tests/test_knowledge_222.py) |
| `player.knowledge.interact:spread_rumor` | Exact | Spread a rumor to Local [1] about belief #1 (5 min) | 5 min | 5 | clock, events | information_transfer, world_advance | [test_discovered_fact_secret_and_rumor_stay_distinct](../tests/test_knowledge_222.py) |
| `player.knowledge.interact:tell` | Exact | Tell Zora [10] about belief #28 (5 min) | 5 min | 5 | clock, events, random | information_transfer, world_advance | [test_late_statement_and_recipient_with_bounded_bridge_response](../tests/test_c2_late_choices.py) |

## player.organization_civic.interact · [Route notes](C2_CIVIC_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.organization_civic.interact:accept_dependency` | Exact | Accept Patron as patron · Record a dependency until 1492-01-06 and pay 7 gp tribute now. | 0 min | 0 | clock, owner_balances | — | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |
| `player.organization_civic.interact:approve_project` | Exact | Start Homes · housing +10 · 5 gp (currency), 2 timber (inventory), 1 general (labor) | 0 min | 0 | clock, events, inventories, owner_balances | settlement_project_started | [test_postwar_reconstruction_after_autonomous_decline](../tests/test_state_formation.py) |
| `player.organization_civic.interact:campaign` | Exact | Canvass Supporter for the restitution bill · 100 → 25 gp · 0/1 signatures · 30 min | 30 min | 30 | clock, events, random | world_advance | [test_campaign_requires_a_willing_local_signer](../tests/test_campaign_endorsements.py) |
| `player.organization_civic.interact:donate_item` | Other preset | Donate 1 Timber from Builders Circle to the settlement | 5 min | 5 | clock, events, inventories | civic_donation, world_advance | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organization_civic.interact:donate_money` | Other preset | Donate 1 gp from Builders Circle to the settlement | 5 min | 5 | clock, events, owner_balances | civic_donation, world_advance | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organization_civic.interact:enact_law` | Exact | Set restitution limit · 100 → 25 gp | 0 min | 0 | clock, events | civic_law_enacted | [test_campaign_requires_a_willing_local_signer](../tests/test_campaign_endorsements.py) |
| `player.organization_civic.interact:establish_state` | Exact | Recognize Frontier · Establish its authored government. Your polity contributes 4 gp. | 0 min | 0 | clock, events, owner_balances | civilization_polity_founded, organization_membership_set, organization_profile_saved, organization_role_assigned, organization_role_saved | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |
| `player.organization_civic.interact:negotiate` | Exact | Accept agreement with Other · Permanent transfer of territorial control over Outpost to your polity | 0 min | 0 | clock | — | [test_frontier_transfer](../tests/test_civic_expansion.py) |
| `player.organization_civic.interact:options` | Exact | Organization civic · options | 0 min | 0 | — | — | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |
| `player.organization_civic.interact:petition` | Exact | Petition to change the restitution limit · 100 → 25 gp | 0 min | 0 | clock | — | [test_campaign_requires_a_willing_local_signer](../tests/test_campaign_endorsements.py) |
| `player.organization_civic.interact:recognize_rivalry` | Exact | Recognize rivalry with Frontier · Record rivalry in faction relations based on the existing public grievance. | 0 min | 0 | clock, events | civic_rivalry_recognized | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |

## player.organization_office.interact · [Route notes](C2_CIVIC_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.organization_office.interact:options` | Exact | Organization office · options | 0 min | 0 | — | — | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |
| `player.organization_office.interact:respond` | Exact | Accept office offer · Steward · Owner · Accept appointment as Steward. | 0 min | 0 | clock, events | organization_government_transferred, organization_membership_set, organization_office_accepted, organization_role_assigned | [test_public_state_dependency_and_rivalry_keep_real_governments_and_costs](../tests/test_state_formation.py) |

## player.organization_warfare.interact · [Route notes](C2_CIVIC_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.organization_warfare.interact:issue_order` | Exact | Mobilize an authored force · Council · home-polity · Civic Levy · [generated candidate] · home · 1 gp · 1 rations | 0 min | 0 | clock, events, inventories, owner_balances | politics_action, politics_force_mobilized | [test_generated_policy_public_sovereign_command_mobilizes_real_resources](../tests/test_major_warfare_connection.py) |
| `player.organization_warfare.interact:options` | Exact | Organization warfare · options | 0 min | 0 | — | — | [test_releasing_command_restores_autonomous_policy_without_an_order](../tests/test_c12_group_operations.py) |
| `player.organization_warfare.interact:release_command` | Exact | Release command · Council · home-polity | 0 min | 0 | clock | — | [test_releasing_command_restores_autonomous_policy_without_an_order](../tests/test_c12_group_operations.py) |
| `player.organization_warfare.interact:take_command` | Exact | Take command · Council · home-polity | 0 min | 0 | clock | — | [test_generated_policy_public_sovereign_command_mobilizes_real_resources](../tests/test_major_warfare_connection.py) |

## player.organizations.interact · [Route notes](C2_CIVIC_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.organizations.interact:assign_role` | Exact | Assign Builder as Works Steward · Builders Circle | 0 min | 0 | clock, events | organization_membership_set, organization_role_assigned | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:contribute_item` | Other preset | Contribute 1 Timber · Builders Circle | 0 min | 0 | clock, events, inventories | organization_item_contributed | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:contribute_labor` | Exact | Contribute 30 min of labor · Lantern Circle | 30 min | 30 | clock, events, random | organization_labor_contributed, world_advance | [test_member_labor_and_grants_balance_after_reopening](../tests/test_c12_group_operations.py) |
| `player.organizations.interact:contribute_money` | Other preset | Contribute 1 gp · Builders Circle | 0 min | 0 | clock, events, owner_balances | organization_money_contributed | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:create_role` | Other preset | Create a Steward role · rank 0 · succession disabled · Builders Circle | 0 min | 0 | clock, events | organization_role_saved | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:delegate_objective` | Exact | Delegate to the Mission steward · Publish one preauthorized, faction-funded public mission for a currently observed local need. · Lantern Circle | 0 min | 0 | clock, events | organization_profile_saved | [test_public_collective_goal_publishes_real_funded_mission](../tests/test_player_collective_goals.py) |
| `player.organizations.interact:disband` | Exact | Disband the association and end all memberships · Short-lived Circle | 0 min | 0 | clock, events | organization_dissolved, organization_membership_ended | [test_public_join_leave_form_and_disband_are_actor_bound_and_persist](../tests/test_player_organizations.py) |
| `player.organizations.interact:form` | Other preset | Form Mutual Aid Circle · Help local members share supplies and work. | 0 min | 0 | clock, events | organization_membership_set, organization_profile_saved, organization_role_assigned, organization_role_saved | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:grant_item` | Exact | Grant 1 Apple to Friend · Lantern Circle | 0 min | 0 | clock, events, inventories | organization_item_benefit_granted | [test_member_labor_and_grants_balance_after_reopening](../tests/test_c12_group_operations.py) |
| `player.organizations.interact:grant_money` | Other preset | Grant 1 gp to Friend · Lantern Circle | 0 min | 0 | clock, events, owner_balances | organization_money_benefit_granted | [test_member_labor_and_grants_balance_after_reopening](../tests/test_c12_group_operations.py) |
| `player.organizations.interact:hold_ceremony` | Exact | Hold a ceremony · Lantern Circle · 30 min · pay 2 gp personally | 30 min | 30 | clock, events, npcs, owner_balances | organization_gathering, world_advance | [test_gatherings_public_costs_participation_memory_replay_and_reopen](../tests/test_gatherings_223.py) |
| `player.organizations.interact:hold_festival` | Exact | Hold a festival · Lantern Circle · 120 min · pay 5 gp personally | 120 min | 120 | clock, events, npcs, owner_balances | organization_gathering, world_advance | [test_gatherings_public_costs_participation_memory_replay_and_reopen](../tests/test_gatherings_223.py) |
| `player.organizations.interact:hold_meeting` | Exact | Hold a meeting · Lantern Circle · 15 min · pay 1 gp personally | 15 min | 15 | clock, events, npcs, owner_balances | organization_gathering, world_advance | [test_gatherings_public_costs_participation_memory_replay_and_reopen](../tests/test_gatherings_223.py) |
| `player.organizations.interact:hold_performance` | Exact | Hold a performance · Lantern Circle · 60 min · pay 3 gp personally | 60 min | 60 | clock, events, npcs, owner_balances | organization_gathering, world_advance | [test_gatherings_public_costs_participation_memory_replay_and_reopen](../tests/test_gatherings_223.py) |
| `player.organizations.interact:invite` | Exact | Invite Builder to join · they may decline · Builders Circle | 5 min | 5 | clock, events, random | organization_membership_set, world_advance | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:join` | Exact | Join Open Circle | 0 min | 0 | clock, events | organization_membership_set | [test_public_join_leave_form_and_disband_are_actor_bound_and_persist](../tests/test_player_organizations.py) |
| `player.organizations.interact:leave` | Exact | Leave the association · Open Circle | 0 min | 0 | clock, events | organization_membership_ended | [test_public_join_leave_form_and_disband_are_actor_bound_and_persist](../tests/test_player_organizations.py) |
| `player.organizations.interact:members` | Exact | Count active members · Lantern Circle | 0 min | 0 | — | — | [test_members_use_the_discovered_association](../tests/test_c12_public_reads.py) |
| `player.organizations.interact:objective_options` | Exact | Review objectives available to the Mission steward · Lantern Circle | 0 min | 0 | — | — | [test_public_collective_goal_publishes_real_funded_mission](../tests/test_player_collective_goals.py) |
| `player.organizations.interact:objective_status` | Exact | Check delegated objectives · Lantern Circle | 0 min | 0 | — | — | [test_public_collective_goal_publishes_real_funded_mission](../tests/test_player_collective_goals.py) |
| `player.organizations.interact:options` | Exact | Organizations · options | 0 min | 0 | — | — | [test_gatherings_public_costs_participation_memory_replay_and_reopen](../tests/test_gatherings_223.py) |
| `player.organizations.interact:resource_status` | Exact | Review shared resources · Builders Circle | 0 min | 0 | — | — | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:set_resource_policy` | Other preset | Set limits · contributions and grants up to 1 gp or 1 item each · labor up to 30 min · Builders Circle | 0 min | 0 | clock, events | organization_resource_policy_saved | [test_public_association_donations_feed_autonomous_capacity_migration_and_development](../tests/test_checklist_civic_cascades.py) |
| `player.organizations.interact:set_rules` | Other preset | Adopt group rule · Members decide for themselves whether to contribute. · Wardens | 0 min | 0 | clock, events | organization_profile_saved | [test_public_role_rules_and_step_down_preserve_members_and_authority](../tests/test_player_organizations.py) |
| `player.organizations.interact:step_down` | Exact | Step down and transfer leadership to Willing · Wardens | 0 min | 0 | clock, events | organization_membership_set, organization_role_assigned | [test_public_role_rules_and_step_down_preserve_members_and_authority](../tests/test_player_organizations.py) |
| `player.organizations.interact:supply_pause` | Exact | Pause supply of ration at destination · every 1 hours · Lantern Circle | 0 min | 0 | clock, events | player_organization_supply_control | [test_public_status_pause_resume_drives_real_remote_procurement_and_delivery](../tests/test_player_organization_supply_controls.py) |
| `player.organizations.interact:supply_resume` | Exact | Resume supply of ration at destination · every 1 hours · Lantern Circle | 0 min | 0 | clock, events | player_organization_supply_control | [test_public_status_pause_resume_drives_real_remote_procurement_and_delivery](../tests/test_player_organization_supply_controls.py) |
| `player.organizations.interact:supply_status` | Exact | Review supply targets · Lantern Circle | 0 min | 0 | — | — | [test_public_status_pause_resume_drives_real_remote_procurement_and_delivery](../tests/test_player_organization_supply_controls.py) |
| `player.organizations.interact:withdraw_objective` | Exact | Withdraw objective for the Mission steward · publish institution mission · Lantern Circle | 0 min | 0 | clock, events | organization_profile_saved | [test_public_collective_goal_publishes_real_funded_mission](../tests/test_player_collective_goals.py) |

## player.possessions.interact · [Route notes](C2_TRADE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.possessions.interact:dispatch` | Other preset | Ship 1 Grain to Hero warehouse · Road freight · 2 gp | 1 minute to dispatch, 1 hours in transit. | 1 | clock, events, inventories, owner_balances, random | player_possessions, world_advance | [test_shipping_loss_is_terminal_idempotent_and_does_not_create_title](../tests/test_player_shipping.py) |
| `player.possessions.interact:gift` | Other preset | Transfer ownership of 1 Apple to Local | 1 minute | 1 | clock, events, inventories | player_possessions, world_advance | [test_stolen_quantity_is_not_owned_or_giftable](../tests/test_property_223.py) |
| `player.possessions.interact:lend` | Other preset | Local | 1 min | 1 | clock, events, inventories, random | player_possessions, world_advance | [test_lending_partial_recovery_conserves_title_and_stock](../tests/test_property_223.py) |
| `player.possessions.interact:mark` | Exact | Mark stored Grain as shared | 1 min | 1 | clock, events | player_possessions, world_advance | [test_shared_retrieval_keeps_remaining_title](../tests/test_property_223.py) |
| `player.possessions.interact:options` | Exact | Browse property | 0 min | 0 | — | — | [test_shared_retrieval_keeps_remaining_title](../tests/test_property_223.py) |
| `player.possessions.interact:reclaim` | Other preset | Local | 1 min | 1 | clock, events, inventories | player_possessions, world_advance | [test_lending_partial_recovery_conserves_title_and_stock](../tests/test_property_223.py) |
| `player.possessions.interact:rent` | Exact | River locker | 1 min to rent · 60 min of access | 1 | clock, events, owner_balances, random | player_possessions, world_advance | [test_storage_offer_and_approved_receipt_separate_access_from_action_time](../tests/test_c2_action_guidance.py) |
| `player.possessions.interact:restitute` | Exact | Local | 1 min | 1 | clock, events, inventories | player_possessions, world_advance | [test_stolen_quantity_is_not_owned_or_giftable](../tests/test_property_223.py) |
| `player.possessions.interact:retrieve` | Exact | Grain | 1 min | 1 | clock, events, inventories | player_possessions, world_advance | [test_shared_retrieval_keeps_remaining_title](../tests/test_property_223.py) |
| `player.possessions.interact:shipment_status` | Exact | Track shipment 0.25 · lost · 2020-01-02T01:00:00+00:00 · parcel 1 | 0 min | 0 | — | — | [test_shipping_loss_is_terminal_idempotent_and_does_not_create_title](../tests/test_player_shipping.py) |
| `player.possessions.interact:status` | Exact | Check property status | 0 min | 0 | — | — | [test_stolen_quantity_is_not_owned_or_giftable](../tests/test_property_223.py) |
| `player.possessions.interact:store` | Other preset | 1 Grain at container | 1 min | 1 | clock, events, inventories, random | player_possessions, world_advance | [test_shared_retrieval_keeps_remaining_title](../tests/test_property_223.py) |

## player.social.interact · [Route notes](C2_SOCIAL_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.social.interact:accept_dependent` | Exact | Welcome Sibling as a dependent · give 1 gp | 5 min | 5 | clock, events, owner_balances | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:attempt` | Exact | Deceive Neighbor | 5 min | 5 | clock, events, npcs, random | player_social_attempt, world_advance | [test_deception_reassurance_and_apology_change_directed_metrics](../tests/test_social_lifecycle.py) |
| `player.social.interact:continue_successor` | Exact | Continue as Other · pass on funds and transferable supplies | 0 min | 0 | clock, events, owner_balances | player_household | [test_desktop_death_continues_as_heir_and_refreshes_identity](../tests/test_households_223.py) |
| `player.social.interact:court` | Exact | Court Ada | 5 min | 5 | clock, events | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:form_household` | Exact | Establish a household with Ada | 5 min | 5 | clock, events | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:marry` | Exact | Marry Ada | 5 min | 5 | clock, events | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:options` | Exact | Browse relationships | 0 min | 0 | — | — | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:retire` | Exact | Retire and continue as Other · pass on funds and transferable supplies | 0 min | 0 | clock, events, owner_balances | player_household | [test_succession_settles_obligations_and_excludes_disputed_stock](../tests/test_households_223.py) |
| `player.social.interact:separate` | Exact | Separate from Ada | 5 min | 5 | clock, events | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |
| `player.social.interact:support_dependent` | Exact | Support Sibling as a dependent · give 1 gp | 5 min | 5 | clock, events, owner_balances | player_household, world_advance | [test_consent_age_family_support_and_separation](../tests/test_households_223.py) |

## player.survival.interact · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.survival.interact:consume` | Exact | Consume 1 Zebra fruit | 1 min | 1 | characters, clock, events, inventories, random | player_survival_consumed, world_advance | [test_late_owned_good_usable_but_private_inventory_absent](../tests/test_c2_late_choices.py) |
| `player.survival.interact:status` | Exact | Check health and survival status | 0 min | 0 | — | — | [test_character_options_status_and_local_discovery](../tests/test_c12_public_reads.py) |

## player.wilderness.interact · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `player.wilderness.interact:approach_wildlife` | Exact | hostile Boar | 10 min | 10 | characters, clock, events, random | player_wildlife_action, rule_activity, world_advance | [test_authorized_approach_runs_one_hostile_wildlife_reaction](../tests/test_wildlife_encounter.py) |
| `player.wilderness.interact:breed_animals` | Exact | Breed Doe and Buck | 10 min | 10 | clock, events | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:collect_animal_product` | Exact | Collect products · Doe | 10 min | 10 | clock, events, inventories | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:damage_habitat` | Exact | Damage habitat · Trout stock | 10 min | 10 | clock, events, random, resource_nodes | player_wildlife_action, sim_growth, world_advance | [test_habitat_damage_stops_regrowth_and_protection_restores_it](../tests/test_wildlife_behavior.py) |
| `player.wilderness.interact:feed_animal` | Exact | Feed Doe | 10 min | 10 | clock, events, inventories | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:fish` | Exact | Fish river_stock · 1 · 60 min | 60 min | 60 | clock, events, inventories, random, resource_nodes | player_harvest, world_advance | [test_public_wilderness_receipt_keeps_one_hour_and_one_transfer_after_reopen](../tests/test_c12_outdoor_operations.py) |
| `player.wilderness.interact:forage` | Other preset | 1 | 60 min | 60 | clock, events, inventories, random, resource_nodes | player_harvest, world_advance | [test_lone_patch_has_one_winner_and_stable_failure_after_reopen](../tests/test_c1_engine_safety.py) |
| `player.wilderness.interact:harvest` | Exact | 1 Timber | 60 min | 60 | clock, events, inventories, random, resource_nodes | player_harvest, world_advance | [test_public_harvest_requires_authorized_tool_and_labor_then_persists](../tests/test_player_wilderness.py) |
| `player.wilderness.interact:house_animal` | Exact | House Doe · Fodder | 10 min | 10 | clock, events | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:hunt` | Exact | Hunt game_stock · 1 · 60 min | 60 min | 60 | clock, events, inventories, random, resource_nodes | player_harvest, world_advance | [test_public_wilderness_receipt_keeps_one_hour_and_one_transfer_after_reopen](../tests/test_c12_outdoor_operations.py) |
| `player.wilderness.interact:maintain_pasture` | Exact | Maintain pasture · Fodder | 10 min | 10 | clock, events, inventories, resource_nodes | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:observe` | Exact | Scout routes and look for wild resources | 0 min | 0 | clock, events | wilderness_observation | [test_public_wilderness_receipt_keeps_one_hour_and_one_transfer_after_reopen](../tests/test_c12_outdoor_operations.py) |
| `player.wilderness.interact:observe_wildlife` | Exact | Watch for wildlife and plants | 0 min | 0 | — | — | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:options` | Exact | Browse wildlife | 0 min | 0 | — | — | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:protect_habitat` | Exact | Protect habitat · Trout stock | 10 min | 10 | clock, events, resource_nodes | player_wildlife_action, sim_growth, world_advance | [test_habitat_damage_stops_regrowth_and_protection_restores_it](../tests/test_wildlife_behavior.py) |
| `player.wilderness.interact:tame_animal` | Exact | Tame Doe | 10 min | 10 | clock, events, inventories, npcs, random | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:train_animal` | Exact | Train Doe | 10 min | 10 | clock, events, random | player_wildlife_action, world_advance | [test_domestic_husbandry_uses_finite_feed_space_and_products](../tests/test_animal_husbandry.py) |
| `player.wilderness.interact:trap` | Exact | Trap snare_stock · 1 · 60 min | 60 min | 60 | clock, events, inventories, random, resource_nodes | player_harvest, world_advance | [test_public_wilderness_receipt_keeps_one_hour_and_one_transfer_after_reopen](../tests/test_c12_outdoor_operations.py) |

## population.inspect · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `population.inspect` | Exact | Check local food, work and safety | Not quoted | 0 | — | — | [test_local_population_environment_market_and_private_market](../tests/test_c1_legacy_paths.py) |

## rules.check · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `rules.check:ability` | Exact | Roll a wisdom check · difficulty 12 | About 5 min outside combat | 5 | clock, events, random | check, world_advance | [test_cue_dialogue_and_server_owned_roll](../tests/test_c1_legacy_paths.py) |
| `rules.check:pbem_fpc (skill or ability)` | Exact | Roll a severe challenge · athletics · difficulty 22 | About 5 min outside combat | 5 | clock, events, random | check, world_advance | [test_skill_and_fpc_derive_modifier_and_difficulty_on_the_public_turn](../tests/test_c12_rules_operations.py) |
| `rules.check:skill` | Other preset | Make a perception check | About 5 min outside combat | 5 | clock, events, random | check, world_advance | [test_skill_and_fpc_derive_modifier_and_difficulty_on_the_public_turn](../tests/test_c12_rules_operations.py) |

## rules.generic · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `rules.generic:death_save` | Exact | Roll a death save | Not quoted | 0 | clock, events, random | death_save | [test_death_save_roll_persists_for_the_bound_character](../tests/test_c12_rules_operations.py) |
| `rules.generic:get_actor_rules` | Exact | Review your active rules | Not quoted | 0 | — | — | [test_local_inspections_and_rules_are_bound_to_hero](../tests/test_c1_legacy_paths.py) |
| `rules.generic:list_effects` | Exact | Review your active effects | Not quoted | 0 | — | — | [test_investigate_counter_and_resist](../tests/test_player_powers_223.py) |
| `rules.generic:move` | Other preset | Move on combat grid to (1, 0) · 2 movement · 6 available | Not quoted | 0 | clock, events | combat_move | [test_tactical_move_spends_the_controlled_actors_saved_movement_once](../tests/test_c12_rules_operations.py) |
| `rules.generic:resolve_activity` | Exact | Use Focus the setting spark on yourself | About 1 min outside combat | 1 | clock, events, random, resource_nodes | rule_activity, sim_growth, world_advance | [test_generated_level_one_rules_teaching_and_earned_advancement](../tests/test_setting_rules_setup_integration.py) |
| `rules.generic:rest / long` | Exact | Your character | 480 min | 480 | characters, clock, events | rule_rest, world_advance | [test_rest_selects_the_same_offer_by_menu_text_and_bridge_and_recovers_once](../tests/test_c2_rest_choices.py) |
| `rules.generic:rest / short` | Exact | Your character | 60 min | 60 | clock, events, random | rule_rest, world_advance | [test_rest_selects_the_same_offer_by_menu_text_and_bridge_and_recovers_once](../tests/test_c2_rest_choices.py) |

## space.route · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `space.route:map` | Exact | Preview path across public_map · (0, 0, 0) to (2, 0, 0) | Not quoted | 0 | — | — | [test_map_route_is_read_only_and_cannot_include_a_hidden_map](../tests/test_c12_rules_operations.py) |
| `space.route:travel` | Exact | Preview travel to Road | Not quoted | 0 | — | — | [test_public_map_leg_preview_and_committed_arrival](../tests/test_travel_settlement.py) |

## visual.cue · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `visual.cue:battle_start` | Exact | Prepare battle illustration | Not quoted | 0 | — | — | [test_visual_triggers_hide_scene_features_and_stacks](../tests/test_c12_visual_routes.py) |
| `visual.cue:character_reference` | Exact | Prepare your character illustration | Not quoted | 0 | — | — | [test_visual_triggers_hide_scene_features_and_stacks](../tests/test_c12_visual_routes.py) |
| `visual.cue:event_choice` | Other preset | Prepare an illustration of your current choices | Not quoted | 0 | — | — | [test_visual_triggers_hide_scene_features_and_stacks](../tests/test_c12_visual_routes.py) |
| `visual.cue:new_location` | Exact | Prepare an arrival view of this location | Not quoted | 0 | — | — | [test_visual_triggers_hide_scene_features_and_stacks](../tests/test_c12_visual_routes.py) |
| `visual.cue:npc_reference` | Exact | Prepare an illustration of Visitor | Not quoted | 0 | — | — | [test_visual_triggers_hide_scene_features_and_stacks](../tests/test_c12_visual_routes.py) |
| `visual.cue:scene_start` | Exact | Prepare scene illustration · Town Square | Not quoted | 0 | — | — | [test_cue_dialogue_and_server_owned_roll](../tests/test_c1_legacy_paths.py) |

## world.advance · [Route notes](C2_ADVENTURE_ROUTE_NOTES.md)

| Operation | Parameters | Target in review | Quoted time | Minutes applied | Changes | Events | Scenario |
|---|---|---|---|---:|---|---|---|
| `world.advance` | Exact | Your character | 60 min requested | 60 | clock, events, inventories, player_activities, resource_nodes | economy_consumption, economy_resource_extracted, institution_teaching_completed, sim_growth, world_advance | [test_generated_level_one_rules_teaching_and_earned_advancement](../tests/test_setting_rules_setup_integration.py) |
