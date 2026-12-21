# Checklist 113–158 evidence

Audit basis: public `resolveTurn` contracts and actor-bound providers only. The
Librarian catalog at commit `542963cb10494e1694af03861b35594365df84a4` places
runtime routing upstream of save lifecycle, presentation, and Companion UI; it
does not make internal civilization kernels player-visible evidence. PBEM stays
off in the cited public scenarios.

| Items | Status | Public evidence / exact limit |
|---|---|---|
| 113 | VERIFIED | `player.organizations.interact` now exposes bounded `join`, `form`, `leave`, and `disband`; `test_public_join_leave_form_and_disband_are_actor_bound_and_persist` exercises all four through public turns and reopening. Join is limited to a local, public player-founded association; it is not administrative organization editing. |
| 114 | PARTIAL | `test_public_resolve_turn_forms_and_invites_with_kernel_owned_time` proves voluntary NPC recruitment and relationship-based refusal, but no incentives/compensation contract exists. |
| 115 | VERIFIED | Public create_role/assign_role/set_rules/step_down establish ranks, rules and explicit leadership succession. Independently rerun `test_public_leader_roles_rules_replay_and_reopen_are_bounded` and `test_public_role_rules_and_step_down_preserve_members_and_authority` passed on 2026-09-15: replay/reopen preserve membership/rules, and the former leader loses authority. This verifies explicit handoff, not automatic death-triggered succession or elections. |
| 116 | PARTIAL | Public shared-money/item contributions and civic donations are demonstrated with exact conservation, plan purity, replay and reopen. The prior no-donations/shared-funds finding was stale. Periodic dues and organization premises remain incomplete. |
| 117 | VERIFIED | 2.24 tests/test_gatherings_223.py. Four desktop choices through public turns spend 225 minutes and transfer 11 gp in total. Reopen confirms consenting member memories. Requires configured willing local members and leadership. |
| 118 | VERIFIED | Public objective_options/delegate_objective/status connects an eligible NPC role-holder's server-listed seek_paid_work objective to the real daily agency planner and employment reservation. Independently rerun `test_public_pbem_off_turn_reaches_real_agency_reservation` passed on 2026-09-15: the public one-day advance completes the objective and persists its organization-sourced agency goal and reservation. This is bounded delegation, not arbitrary goals or coordinated group production. |
| 119 | PARTIAL | Succession/agency internals exist; no public organization schism/rivalry/activity experience path. |
| 120 | VERIFIED (E120) | tests/test_standalone_civilization.py accepts an incumbent's private offer through a public turn, reopens the database, replays without another appointment, then exercises command and mobilization. A different selected actor has no command. This verifies office acquisition only. |
| 121 | VERIFIED (E121) | test_civic_projects.py and test_desktop_civic_and_hiring.py verify public officeholder approval of a settlement project. test_checklist_civic_cascades.py proves civic funding. test_civic_policy.py confirms enacted restitution limits affect Justice. test_campaign_endorsements.py adds a petition, a timed campaign and actual enactment. |
| 122 | VERIFIED (E122) | test_civic_policy.py confirms incoming payment agreements, overdue violations and bilateral peace. test_civic_expansion.py verifies a deadline counteroffer, alliance, border access and expiry. test_frontier_transfer verifies negotiated control of a vacant opt-in post and replay. |
| 123 | PARTIAL | Polity internals can model state outcomes; no public rebellion/defection/independence action. |
| 124 | VERIFIED (E124) | test_civic_founding.py exercised a public officeholder order for an eligible atlas site, rejected stale terms and prevented double charges. The simulation completed the project with 20 settlers and reconciled population, currency and supplies. |
| 125 | VERIFIED | test_settlement_growth.py confirms paid housing, road and freight links, plus adopted production gains. The contract 2.16 Watch Post scenario covers service expansion. |
| 126 | VERIFIED | test_settlement_growth.py measures origin overcrowding and loss of residents to expanded linked housing. Migration conserves total population. This covers depopulation by departure. |
| 127 | VERIFIED | test_settlement_growth.py exercises research, adoption, workshop specialization with doubled output, and guild formation funded by two founders with governed roles. |
| 128 | VERIFIED | `test_state_formation.py` checks an authorized public charter, government installation, a dependency treaty with real tribute and recognition of a rival. Reopening preserves those relationships. Replays do not repeat charges. |
| 129 | VERIFIED | test_warfare_logistics.py and test_crew_222.py cover levies and consenting paid crew with equipment and real supplies. Ship wages paid at agreement. |
| 130 | VERIFIED | `test_sovereign_support_siege_defense_and_occupation` plans and resolves a mountain-pass raid while a second front in the same war awaits deployment and siege. The defender can resolve the due battle. Early, foreign and duplicate commands fail. |
| 131 | VERIFIED | `test_warfare_logistics.py` checks actual supply disruption, occupation and garrison control. Daily shortages and unpaid wages lower morale and cause recorded desertions. Cohort and commitment totals track the loss. Unconfigured forces retain prior behavior. |
| 132 | VERIFIED | `test_postwar_reconstruction_after_autonomous_decline` shows local population growth and migration during an authored occupation. After peace, the player approves rebuilding a damaged service. World time completes the funded replacement without duplicating capacity. Reconstruction starts by player choice. |
| 133 | PARTIAL | `institutions.interact` publicly starts/completes teaching, but practice/books/experience are not all one path. |
| 134 | PARTIAL | test_setting_rules_setup_integration.py confirms a qualified actor sees a desktop level choice, receives a level 2 grant and loses the used choice. Fixture XP and a configured track do not establish natural progression in all worlds. |
| 135 | PARTIAL | Teaching is public and research exists internally; players cannot publicly research a technique and teach it. |
| 136 | VERIFIED | 2.24 tests/test_player_powers_223.py. Granted setting ward spends two chakra once via rules.generic. Ownership, replay, reopen and exhaustion checked. Scope is configured self-target powers. |
| 137 | PARTIAL | Same scenario inspects an active curse on self, replaces it with a matched ward and reduces eight fire damage to four. General opposition, other-target investigation and reaction selection remain unverified. |
| 138 | VERIFIED | test_mission_lifecycle.py exercises the mission branch through acceptance, actor-specific refusal, offered negotiations and abandonment with refund. Free-form personal goals are separate. |
| 139 | PARTIAL | Public alternate routes now support a branching return mission. Other adventure forms lack a combined public scenario. |
| 140 | VERIFIED | test_mission_lifecycle.py observes active, skipped and completed objectives after movement, meeting a negotiated deadline and missing an original deadline with one escrow refund. |
| 141 | VERIFIED | test_mission_lifecycle.py completes the ford and ridge alternatives through movement. Both award 25 currency and 10 XP exactly once, including replay and reopening. |
| 142–143 | PARTIAL | Jobs, trade, crime, and travel components exist, but no full public alternative-life qualification. |
| 144 | PARTIAL | Bounded association leadership, private incumbent-office acceptance and explicit sovereign-command adapters now exist. They do not prove every guild/religion/revolution/army/state leadership experience. Current source supersedes the earlier association-only statement; no new runtime pass is inferred. |
| 145 | PARTIAL | No special villain grant exists, but a resource-constrained D&D-villain campaign is not qualified. |
| 146 | PARTIAL | Housing uses common construction/occupancy, but no lair category or scenario is public. |
| 147 | VERIFIED | test_party_logistics.py and test_crew_222.py cover voluntary paid followers, entrusted gear, withdrawal, refusal and disrupted travel. |
| 148 | MISSING | No public evil-objective planner with stages, costs, interruption, and failure. |
| 149–150 | PARTIAL | Crime/justice and organization leave exist, but no complete public authorities/rivals/redemption/peace scenario. |
| 151 | VERIFIED | test_crew_222.py covers crew selection, approved sailing on an existing sea link, per-leg upkeep, rollback and arrival after reopen. Preventive maintenance only. |
| 152–153 | MISSING | Additional vehicle operations and space rules remain open. |
| 154 | PARTIAL | [C4 decisions](C4_DECISION_MATRIX.md) and [desktop profiles](../tests/test_c4_player.py) cover individual creature play, observation, authority and costs. The separate generated lifetime and migration checks in C7 remain open. |
| 155 | PARTIAL | Turn directives require story and actionable location/action lists, but generated state-grounded prose is not automated public evidence. |
| 156 | PARTIAL | Gear-authoritative image cues, weather-aware scenes, spatial maps, and public cue scope each exist; no single qualified public scenario proves their complete combined promise. |
| 157 | PARTIAL | Persistent locations/events and local observation exist; no qualified return-and-news scenario. |
| 158 | VERIFIED | `test_dialogue_move_trade_wait_and_context_reopen_work_with_policy_off` executes dialogue, movement, trade, waiting, and reopen in a fixture with no quest, preserving the public boundary while PBEM policy is off. |

The 46 rows include **21 VERIFIED, 18 PARTIAL and 7 MISSING**. “PARTIAL” and
“MISSING” remain unchecked deliberately; internal providers are not parity
claims.
