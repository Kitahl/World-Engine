# Checklist items 001–055: public-boundary evidence

Audit date: 2026-09-13. Scope is the public player `/api/turn` contract and
its `enforce_pbem=True` resolver path, not trusted setup APIs, SQLite tables,
or capability registrations alone. Catalog health: Repository Librarian
`doctor` was `OK` for commit `542963cb10494e1694af03861b35594365df84a4`
(catalog digest `sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`).

Focused observed runs:

- `tests/test_v540_save_slots.py` — **5 passed**.
- `tests/test_public_player_interaction_loop.py` — **7 passed**.
- `tests/test_public_player_jobs_loop.py` — **4 passed**.
- `tests/test_public_movement_commit.py tests/test_arrival_observations.py` —
  **9 passed**.
- `tests/test_public_player_survival_rest.py` — **2 passed**.
- `tests/test_public_player_object_interactions.py` — **3 passed**.
- `tests/test_player_epistemic_review.py`, targeted rest/action-time and public
  rule-contract regressions — **19 passed**.

The current totals are **50 VERIFIED, 5 PARTIAL and 0 MISSING**. A VERIFIED row is fully
exercised through the player-facing lifecycle/action boundary. PARTIAL means a
real public base mechanism exists but does not cover every verb/consequence in
the row. MISSING means no admitted player mechanism was found for the stated
feature. No unchecked row is promoted from a direct provider/unit test.

| Item | Status | Public evidence and precise limit |
|---:|---|---|
| 1 | VERIFIED | `test_custom_setting_bootstrap.py::test_naruto_http_new_game_bootstrap_scene_replay_and_reopen` independently passed on 2026-09-15 (13.05s). Public new_game/bootstrap creates the named setting, matching character/start/terrain/faction brief and scene; replay is idempotent, changed setup cannot overwrite, and reopening resumes the same actor. This replaces the stale incomplete-run note; it does not certify canonical-setting fidelity or every possible creative brief. |
| 2 | VERIFIED | test_origins_223.py selects specialty abilities, background and inventory through new-game setup and reopens the selected character. |
| 3 | VERIFIED | test_origins_223.py reopens six starts including custody and paid work. WE57_223_origins_03 checks a real introduction, trust and respect with an existing leader plus faction reputation. |
| 4 | VERIFIED | Public new-game/bootstrap/resume test proves isolated campaign IDs and no cross-campaign character access. |
| 5 | VERIFIED | Save lifecycle test reopens the durable SQLite store and resumes the bound character/revision after world/character writes. |
| 6 | VERIFIED | Public gift/replay path proves same idempotency key does not duplicate transfer or world time. |
| 7 | VERIFIED | test_households_223.py covers retirement, death continuation, asset settlement, blocked disputed property and desktop identity change across reopen with preconfigured heirs. |
| 8 | VERIFIED | `test_player_discovery.py` actively inspects terrain, a local person, constructed interior, registered service, scene object and owned item through `resolve_turn(enforce_pbem=True, pbem_policy_enabled=False)`. No new world facts, journal entries or revision changes are created; private/hidden references remain unavailable. |
| 9 | VERIFIED | In `test_observation_choices.py`, public desktop choices inspect a local target and use Listen and Search to reveal separate authored clues. The two attempts cost 15 minutes in total. The discoveries persist in the reopened journal. No automatic clue generation is assumed. |
| 10 | VERIFIED | `test_desktop_sign_book_letter_record_and_reopened_journal` approves four Read actions through a real desktop session. Each receipt contains the expected text. A reopened journal retains all four documents and excludes the private target. |
| 11 | VERIFIED | test_knowledge_222.py separates authored facts, rumors and secrets from uncertain beliefs and the speaker's history of lies. No global truth read. |
| 12 | VERIFIED | `test_desktop_discovery_choices_execute_and_journal_is_actor_local` hides search-only targets until discovery. New findings and a linked belief survive reopening. A second selected character sees empty discovery and knowledge journals. The private target stays out of public turns. |
| 13 | VERIFIED | `player.interact` has a closed public schema for inspect/open/close/push/pull/carry/place/activate (including unknown-field rejection). `test_public_player_object_interactions.py` proves HTTP discovery of only an explicitly public, reachable scene feature; exact planned/applied one-minute server time for every mutation; idempotent replay; canonical location-to-character carry and character-to-location placement; persisted object position/properties after reopen; and one collapsed `ACTION_REFERENCE_NOT_AVAILABLE` response for hidden, distant and absent targets. Arbitrary feature author notes are absent from the player response/context. |
| 14 | VERIFIED | `test_choice_discovery.py` preserves two matching purchases until player selection and rejects an unsupported quantity. Only approval spends resources. `test_public_proposal_execution.py` uses HTTP text plans to discover providers and move to a named exit, with replay after reopening. This covers supported phrases and current options only. |
| 15 | VERIFIED | test_travel_settlement.py and test_travel_terms.py exercise walking, running and cautious pace, real carried mass, server time, enabled survival fatigue, replay and reopen. |
| 16 | VERIFIED | `test_advanced_travel.py::test_authored_transport` previews and commits sneak, crawl, climb, jump, swim and dive over configured links. Desktop durations match actual elapsed time. Unavailable alternatives and stale prices fail without movement. Reopen and replay preserve the result. |
| 17 | PARTIAL | Completed player homes and explicitly authored player structures now create persistent child locations with owner-scoped entrances, actor-scoped routes and safe evacuation on destruction. Generic caves, tunnels, doors and multi-room interiors remain outside this slice. |
| 18 | VERIFIED | test_travel_settlement.py follows public road, river, trail and off_road links. The route follows authored connections. Free steering across arbitrary terrain is outside this check. |
| 19 | VERIFIED | `test_advanced_travel.py` scouts an actor-specific shortcut, becomes lost, reopens and retreats. A separate route without retreat blocks onward travel until observation restores orientation. |
| 20 | VERIFIED | `test_advanced_travel.py` uses a required inventory item for a mount, vehicle and ship. Public transit charges a separate fare. Each timed journey pays the agreed total once, including after replay and reopen. |
| 21 | VERIFIED | test_travel_settlement.py proves a closed border, item-permit gate, exact toll agreement, insufficient funds, paid crossing, rollback and single payment across replay. |
| 22 | VERIFIED | `test_generated_geometry_indirect_public_travel` independently measures two generated road polylines and checks road-cell terrain, route distance, rounded minutes and reopened arrival against a public route preview. `test_travel_settlement.py` covers authored legs. Travel remains atomic. |
| 23 | VERIFIED | `test_public_player_survival_rest.py` submits two public 1,440-minute `world.advance` turns and observes exactly 2,880 persisted minutes. The standard contract bounds each downtime turn to one day. |
| 24 | VERIFIED | The same HTTP test proves server-bound short/long rest, only matching resource-recovery policies, long-rest HP/condition recovery, exact 60/480-minute time, idempotent replay and save/reopen. `rules.py` now also rejects rest inside its own write transaction if the actor is in active combat. |
| 25 | VERIFIED | `tests/test_bootstrap_survival_integration.py` proves a generated character accumulates hunger/thirst, consumes real authored provisions through the public actor-bound action, charges one minute, conserves inventory and persists the updated needs after reopen. |
| 26 | PARTIAL | Public environment ignition/extinguishing and lodging exist; no camp/shelter/fire-maintenance loop. |
| 27 | VERIFIED | `test_public_registered_survival.py::test_public_weather_exposure_fatigue_and_shelter_reopen` covers actual cold_snap/heatwave generation, public elapsed time, fatigue/exposure conditions, public movement into shelter, replay and reopen. Root 2/2 and independent Terra 2/2 passed on 2026-09-15. Fixed survival meter ignoring indoors by reusing the environment's shelter predicate; fatigue continues while sheltered. This verifies weather exposure and location shelter, not every gear/hazard variation. |
| 28 | VERIFIED | test_health_223.py consumes matching wound, poison and disease supplies. Replays and invalid half units cannot spend extra stock. |
| 29 | VERIFIED | test_health_223.py reopens an injured character, checks the 65th birthday, fatigue and 75 versus 60 minute walking quote after treatment. Conditions are configured. |
| 30 | VERIFIED | `test_player_activity_lifecycle.py` exercises real scheduler interruptions through public turns: a 120-minute paid job resumes its exact 60-minute remainder after reopen and pays once; construction cancellation/restart/resume retains prior labor and completes 2 units in 240 minutes with one receipt/interior. |
| 31 | VERIFIED | test_social_lifecycle.py introduces a trader, requests public adjacent directions and receives finite help debited from the trader. Hidden offers stay private. |
| 32 | VERIFIED | test_public_player_social.py and test_social_lifecycle.py resolve persuasion, voluntary barter, deception, intimidation and reassurance. No compelled agreement. |
| 33 | VERIFIED | test_social_lifecycle.py checks jokes, insults, apology and reconciliation, including reopened effects and idempotent replay. |
| 34 | VERIFIED | test_social_debts_222.py checks a promised item return, late and on-time outcomes, stale terms, isolation and replay. test_institution_favor_bootstrap.py covers a funded favor. Limited to authored offers. |
| 35 | VERIFIED | test_knowledge_222.py covers local secret and rumor transfer, a Boolean lie and correction to its original listener. No arbitrary claims. |
| 36 | PARTIAL | Public item gift conserves inventory, advances one minute, applies bounded gratitude, and replays once (`test_public_player_interaction_loop.py`); letters/messages absent. |
| 37 | VERIFIED | test_social_lifecycle.py checks directed trust, affection and respect changes, plus witnessed local reputation gain and loss, with reverse and unrelated actor isolation. |
| 38 | VERIFIED | test_social_lifecycle.py proves friendship, rivalry, enmity and repair through changing NPC-to-character dispositions. |
| 39 | VERIFIED | test_households_223.py exercises staged courtship, marriage and separation, including refusal, withdrawn consent and age denial. |
| 40 | VERIFIED | test_households_223.py forms a household and funds a consenting adult dependent. No simulated child-rearing claim. |
| 41 | PARTIAL | Public paid teaching has progress/cancellation/refund and durable rule-object grants (`test_emergent_public_institutions.py`); no mentor/betray/reconcile relationship loop. |
| 42 | PARTIAL | NPC agency/memory systems exist, but no observed public scenario proves NPC initiation/refusal/independent-interest consequences together. |
| 43 | VERIFIED | `test_player_equipment_lifecycle.py` executes public purchase -> equipment discovery -> equip -> authored use -> consume -> unequip, with actual inventory/charge/durability changes and reopen/replay. Existing mechanics reused without a replacement backend. |
| 44 | VERIFIED (E044) | `test_player_storage_ownership.py::test_four_storage_kinds_preserve_ownership_reopen_and_retrieval` verifies public store/retrieve for container, home, cache and warehouse, exact one-minute commits, ownership isolation, replay and reopen. Uses canonical location inventories. Storage creation remains trusted configuration or existing housing completion; this row requires storing possessions, not a new container-construction system. Root final possession batch: 15 passed on 2026-09-14. |
| 45 | VERIFIED | test_property_223.py covers lending and partial recovery. test_social_debts_222.py and test_player_possessions_public.py cover borrowing, rent and gift title. |
| 46 | VERIFIED | test_property_223.py covers disputed theft, restitution and shared stock. test_player_storage_ownership.py separates abandoned recovery from retained title. |
| 47 | VERIFIED | `test_carrier_rechecks_stricter_leg_after_public_unload` enforces mass and bulk limits on the stricter vehicle leg. A public storage transfer makes the trip possible, with reopen and replay. `test_player_possessions_public.py` checks remote private storage denial. `test_public_scene_object_hidden_and_remote_references_fail_closed` separately rejects a distant crate. `test_item_bulk.py` covers malformed dimensions. |
| 48 | VERIFIED | The same public lifecycle exercises the row's charges alternative: depletion/wear, repair/recharge jobs, reserved material settlement through public time, restored charge/durability and replay after reopen. Ammunition-specific behavior is not claimed. |
| 49 | VERIFIED | test_property_223.py observes configured stored stock spoilage and worn then broken equipment with use denied after reopening. |
| 50 | VERIFIED | test_inventory_223.py checks a market quote falling from 10 to 5 after a public wait. NPC purchases 2 and guild procures 3 into settlement storage. test_item_management.py and test_warfare_logistics.py cover consumption and force supplies. No new parallel inventory owner. |
| 51 | VERIFIED | test_employment_222.py discovers and accepts exact work terms. Stale and forged offers fail before spending time. |
| 52 | VERIFIED | test_employment_222.py and test_public_player_jobs_loop.py cover batch piecework with employer stock, exact time and wages once across reopen. |
| 53 | VERIFIED | test_employment_222.py requires an eligible local mentor and two practice shifts for a rule qualification. |
| 54 | VERIFIED | test_employment_222.py covers interrupted work, quit, employer withdrawal, missing input failure and resumption through reopen and replay. Dismissal occurs at settlement. |
| 55 | VERIFIED (E055) | tests/test_business_staffing.py posts a funded vacancy. A local NPC accepts autonomously. Supervision crosses payroll, debits the owner from 7 to 5 gp and pays the NPC 2 gp. Reopening and replay add no payment. One vacancy per producer, no forced hires. |

## Reusable mechanisms and next gap

The existing reusable rest mechanism was qualified and hardened rather than
duplicated: `rules.generic:rest` injects the controlled actor, uses canonical
60/480-minute server time, persists recovery markers and reports only
actor-owned state. The post-rest public context formerly exposed nearby
actors' rule-resource pools; `turn_router.py` filters rules actors and turn
state to the controlled character.

Ordinary object actions now reuse the active `scene_features` property store
and canonical inventory rather than adding an item ledger. The object must be
explicitly authored as public, listed in `player.interact:options`, colocated
with the actor's active scene entity, and within three metres. The generic
player context now emits only player-safe scene geometry; object discovery
remains provider-owned. The next missing base remains an actor-bound food/water
need and consumption loop; it must not be inferred from generic inventory tags.
