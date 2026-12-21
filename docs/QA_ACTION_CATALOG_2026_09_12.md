# QA action catalog and campaign-isolation preparation — 2026-09-12

Status: **UNTESTED**. This is a source-grounded preparation catalog, not a report that any endpoint or action succeeded. It deliberately does not inspect or mutate live campaign data.

## Scope and catalog boundary

`/api/turn` is the public action surface (`resolveTurn`; `app.py:1910-1970`). Source has two related but different lists:

- The admission allow-list contains **23** canonical names (`world_engine/public_turn_contract.py:3-27`).
- The executable, schema-contracted public catalog contains **17** names (`world_engine/action_contracts.py:543-564`). Discovery filters the allow-list by this contracted set (`world_engine/turn_router.py:3447-3454`). The 17 are the safe exhaustive QA checklist below.
- Six allow-listed names are not in the executable public contract: `actor.condition`, `actor.resources`, `social.relationship.adjust`, `quest.update`, `progression.manage`, and `rules.attack`. Treat them as unavailable to public QA despite appearing in the broader list. `rules.attack` is additionally explicitly legacy-unsafe for public turns (`world_engine/pbem.py:63-64`).

Discovery drift to capture in QA: source contract/discovery should expose the 17 contract-backed capabilities, not the 23-name admission list. In particular, `institutions.interact` metadata had advertised six teaching/mission actions while its executable contract contains five work operations; this catalog update aligns that discovery metadata (`action_contracts.py:425-467`).

## Executable public capabilities — numbered QA checklist

All entries are **UNTESTED**. “Operation” means an action/operation discriminator when the contract has one; otherwise it is `n/a`.

1. **UNTESTED — `player.interact`**: `options`, `gift`, `sneak`, `pickpocket`, `rent_lodging` (`action_contracts.py:516-541`).
2. **UNTESTED — `equipment.interact`**: `snapshot`, `equip`, `unequip`, `use`, `repair`, `recharge`, `cancel_maintenance`, `resume_maintenance` (`action_contracts.py:474-514`).
3. **UNTESTED — `agency.affordance.execute`**: no action discriminator; requires an `affordance_id` returned by discovery (`action_contracts.py:470-472`; `turn_router.py:653-674`).
4. **UNTESTED — `actor.move`**: no operation discriminator; destination-bound movement (`action_contracts.py:47-49`).
5. **UNTESTED — `space.route`**: no operation discriminator; origin/destination route lookup (`action_contracts.py:52-63`).
6. **UNTESTED — `rules.check`**: derived ability check, derived skill check, constrained/FPC ability check, constrained/FPC skill check; the generic rules operation checklist is item 7 (`action_contracts.py:66-103`).
7. **UNTESTED — `rules.generic`**: `resolve_activity`, `move`, `rest` (short or long), `death_save`, `list_effects`, `get_actor_rules` (`action_contracts.py:125-206`; `pbem.py:48-55`).
8. **UNTESTED — `npc.dialogue.context`**: no action discriminator; local NPC plus optional topic (`action_contracts.py:208-210`).
9. **UNTESTED — `environment.interact`**: `inspect`, `ignite`, `extinguish`, `douse` (`action_contracts.py:269-300`).
10. **UNTESTED — `economy.interact`**: `inspect`, `browse`, `market`, `quote`, `buy`, `sell` (`action_contracts.py:302-326`).
11. **UNTESTED — `population.inspect`**: no action discriminator; actor-local aggregate read (`action_contracts.py:328-331`).
12. **UNTESTED — `world.advance`**: no action discriminator; minutes-based simulated advance (`action_contracts.py:333-336`).
13. **UNTESTED — `combat.start`**: no operation discriminator (`action_contracts.py:339-365`).
14. **UNTESTED — `combat.next`**: no operation discriminator (`action_contracts.py:367-368`).
15. **UNTESTED — `combat.end`**: disposition `resolved` or `withdraw` (`action_contracts.py:371-377`).
16. **UNTESTED — `institutions.interact`**: `mission_offers`, `accept_mission`, `training_offerings`, `start_teaching`, `cancel_teaching`, `get_teaching`, `work_offers`, `work_shift`, `resume_work_shift`, `get_work_shift`, `cancel_work_shift` (`action_contracts.py:425-467`).
17. **UNTESTED — `visual.cue`**: `scene_start`, `new_location`, `battle_start`, `event_choice`, `character_reference`, `npc_reference` (`action_contracts.py:380-423`). This is presentation-directed, not gameplay authority (`turn_router.py:575-580`).

The numbered checklist has **17 rows / 17 canonical capabilities**.

## Campaign and actor binding findings

### Determination

Three separate QA campaigns can run public gameplay **in parallel only after serial save creation and bootstrap**, and only if every non-lifecycle request carries its own explicit `campaign_id`, `actor_kind="character"`, and the character `actor_id` bound to that campaign. This is a source conclusion; it remains **UNTESTED live**.

### Why save lifecycle is not parallel-safe

- Active-save selection is globally singleton state: `save_slot_selection.singleton_id` is constrained to `1` (`save_slots.py:38-43`). `new_game` creates with `activate=True` (`app.py:1399-1425`), and create/select writes that singleton (`save_slots.py:246-252`, `288-294`, `397-414`). Concurrent lifecycle calls race over which slot is “active.”
- `resume` without `save_slot_id` reads that singleton; with a supplied slot it selects that slot (`save_slots.py:473-504`; `app.py:1427-1460`). It must therefore never be used implicitly by parallel QA workers.
- Bootstrap is process-serialized by `_BOOTSTRAP_LOCK`; a simultaneous call receives `WORLD_BOOTSTRAP_BUSY` (`app.py:74`, `1831-1839`). A bootstrap with `save_slot_id` selects the slot, rewrites request `campaign_id` to the slot’s campaign, and rejects a contradictory explicit non-legacy campaign ID with `SAVE_SLOT_CAMPAIGN_MISMATCH` (`app.py:1491-1511`).

### Safe execution pattern

1. **UNTESTED — serial setup:** create each new save, record returned `campaign_id` and `save_slot_id`, then bootstrap each selected slot one at a time. Do not assume the active slot remains yours after another worker’s lifecycle call.
2. **UNTESTED — explicit actor binding:** use the bootstrap result’s `actor_id`; it is bound by `bind_character`, which verifies that the character belongs to that slot’s campaign (`save_slots.py:420-445`).
3. **UNTESTED — parallel gameplay/read calls:** send explicit `campaign_id` and bound character actor fields on every `context_only`, `capabilities`, `plan`, or `execute` request. The standard path passes those fields directly into `engine.resolve_turn` (`app.py:1943-1961`) and does not consult active-save selection.
4. **UNTESTED — avoid save selection during parallel work:** no `campaigns`/`new_game`/implicit `resume` calls, and no bootstrap calls, from concurrently running workers. Explicit `resume(save_slot_id)` is also unsafe during parallel work because it changes the singleton selection.
5. **UNTESTED — post-action bookkeeping is campaign-scoped:** after a non-replayed completed execute with revision change, `record_public_play(campaign_id, actor_id)` touches only the matching active campaign+character slot; it neither selects nor rebinds a slot (`app.py:1963-1969`; `save_slots.py:459-471`).

## Source references consulted

- Public lifecycle and request routing: `app.py:1399-1511`, `1831-1970`.
- Contracted public action schemas: `world_engine/action_contracts.py:47-564`.
- Admission aliases/allow-list: `world_engine/public_turn_contract.py:3-78`.
- PBEM operation and direct-consequence restrictions: `world_engine/pbem.py:48-70`.
- Save-slot singleton and campaign-character binding: `world_engine/save_slots.py:17-43`, `198-294`, `350-504`.
