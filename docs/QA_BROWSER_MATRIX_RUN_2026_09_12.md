# Browser action matrix QA — 2026-09-12

Status: IN PROGRESS. This is not release qualification or a claim that all actions work.

Latest checkpoint: deployment 08 live regressions passed for NPC pursuit,
institution-action parity, weather authority, route-map discovery, ordinary
post-update context refresh, and historical execute replay. See cases 46–55.
55 numbered cases include failures, blocked prerequisites and diagnostics—not
55 passing gameplay operations. Image/story presentation and remaining operation
coverage below remain open. Saves and credentials were preserved.

## Execution rules

- Parent coordinates three Terra-low workers (four total concurrency slots).
- Separate QA campaigns and explicit actor/campaign IDs; never reset or overwrite existing saves.
- Serialize lifecycle setup until campaign binding is confirmed. Gameplay must not rely on the global active slot.
- Each numbered case records expected outcome, actual engine receipt, state/time changes and PASS/FAIL/BLOCKED/UNSUPPORTED/UNTESTED.
- A sensible in-world failure can pass its mechanics test; an unsupported feature is not a pass.
- Existing historical results are not counted as newly executed tests.

## Initial live observations

1. [x] Read-only capability discovery in the existing QA browser conversation. Engine reported contract `WE-ACTION-CONTRACT-1.3`, schema 30, engine 5.7.0, PBEM 2.2 enforced; campaign `codex_qa_2026_09_12`, character `codex_qa_frontier__character_start`, revision 115 unchanged. Browser evidence: conversation `6aa60d39-5cb4-83e8-9767-f3b4bd86e931`.
2. [x] New isolated social QA save setup succeeded in browser: `slot:codex_social_qa_2026_09_12_b`, campaign `codex_social_qa_2026_09_12_b`, actor `codex_social_qa_b__character_start` (Mara Venn, human level 1), revision 1, time `1492-01-01T08:00:00+00:00`. Five locations, two factions, nine NPCs, five resource nodes, two quests reported. Local market/lodging present; specific work/training offers not yet checked. Conversation `6aa61e46-9fd8-83e8-b5b3-ed2e22ee57c2`.
3. [x] Campaign isolation source check completed: explicit campaign/actor gameplay bypasses active-slot selection. Lifecycle selection is singleton; bootstrap has a process-wide lock. Serial setup used; live parallel isolation still under test.
4. [x] Second fresh combat QA setup succeeded: `slot:codex_combat_qa_2026_09_12_c`, campaign `codex_combat_qa_2026_09_12_c`, actor `codex_combat_qa_c__character_start` (Tarin Holt, human level 1, 12/12 HP), revision 1, same initial time. Owned attack `codex_combat_qa_c__basic_strike`; local Elian Quill and Dara Quill. Equipment units/options empty. No gameplay yet at setup checkpoint.

## Browser delegation limitation and fallback

Both Terra browser workers received an empty browser inventory and `Browser is
not available: 1` even using the correct exact ID. They executed no gameplay.
The parent retains browser access and is now driving three independent GPT
conversations centrally while workers inspect contracts and review evidence.
This is concurrent GPT-session testing, not five independently browser-driving
Terra bots. Worker report statuses must distinguish this precisely.

Current centrally submitted batches: S1-S5 social context/dialogue/gift/quote/buy;
W1-W6 world/equipment/environment/population/rules/institutions discovery;
C1-C5 duel discovery/start/attack/NPC response/tactical move. Results pending.

## Completed browser cases (parent-observed GPT receipts)

1. [x] S1 actor context/options: revision 1/time 08:00 unchanged, correct Mara binding.
2. [x] S2 living provider dialogue: real lodging terms; five minutes.
3. [x] S3 gift: provisions actor 3 to 2, Hesta 1 to 2; one minute. Separate verification dialogue cost another five minutes, not a read-only check.
4. [x] S4 browse/quote: zero time, grain 1.498063 gp, no money change.
5. [x] S5 buy one grain: money 75 to 73.501937; stock 16.56 to 15.56; ten minutes.
6. [x] S6 sell fractional 0.5 grain: reciprocal inventory/stock, money 73.501937 to 73.9521635; ten minutes. Receipt display rounds more than canonical balance; no conservation failure demonstrated.
7. [x] S7 over-stock purchase: feasibility rejection, no state/time change.
8. [x] S8 sneak: server roll 5 versus DC 10, failed/detected, one minute.
9. [x] S9 pickpocket: server roll 6 versus DC 10, failed/undetected, no transfer; one minute. No crime inferred.
10. [x] S10 lodging: 1.07 gp, 480 minutes, capacity restored to six at expiry.
11. [x] W1 stored layout/exits read: seven streets, three gates, two actual roads.
12. [x] W2 equipment snapshot read: empty units/options. This does NOT pass item-use tests.
13. [x] W3 environment inspection: local earth target, weather context present.
14. [x] W4 population inspection: qualitative local settlement projection.
15. [x] W5 rules/effects read: owned Basic Strike, no active effects/resources.
16. [x] W6 institutions/affordances discovery: one work offer, no mission/training offers, existing survey. W1-W6 retained revision 115 and all baseline state.
17. [x] W7 survey: 120 minutes; existing services observed, no invented discoveries.
18. [x] W8 work: 480 minutes, one gp paid once; completed shift retrieved.
19. [x] W9 completed-shift resume: feasibility rejection, zero duplicate pay/time/revision.
20. [x] W10 long rest: 480 minutes, six HP healed to 12/12. Final Nyra revision 122, time 1492-02-24 18:16, balance 58.036413, unchanged inventory/location.
21. [x] C1 live duel schema/actor/local target discovery.
22. [x] C2 duel start: server stages 20x20 grid, own initiative/turn.
23. [x] C3 authored attack: roll 8 versus AC 12 misses, action consumed.
24. [x] C4 NPC response: attack 14 hits for one, Tarin 11/12; returns round-two turn.
25. [x] C5 tactical move: (10,10) to (11,10), one movement cell consumed.
26. [x] C6 wait during combat: authorization rejection, full state unchanged.
27. [x] C7 end unresolved fight: feasibility rejection, full state unchanged.
28. [ ] C8 route query: FAILED/UNEXPECTED LIMITATION — local layout map ID combined with combat coordinates rejected at availability. Root cause under investigation; no pathfinding success claimed.
29. [x] C9 NPC response at diagonal adjacency: supported attack misses, round 3, revision 10, HP 11/12 unchanged.

These are 28 expected-behavior cases plus one unresolved route case, not complete
operation coverage of all 17 capabilities. Positive and expected-negative cases
are both checked above, with the kind explicitly stated. Source/DB independent
verification is not implied for every GPT receipt.

Source-confirmed gap: ordinary grain/provisions are not equipment units. NPC
consumption policies exist, but player consumption/need state is not connected.
Empty equipment options must not be reported as a successful eat/use operation.

Institutions discovery metadata fix exists in source with a focused regression;
it is NOT deployed to the running backend yet. Follow-up browser batches remain
in progress. No ZIP or release qualification claimed.

## Follow-up cases and blockers

30. [x] C10 move another cell to (12,10): cost one, revision 10 to 11, HP 11/12 unchanged.
31. [ ] C11 NPC pursuit: FAIL — `PUBLIC_NPC_RESPONSE_UNSUPPORTED` after hero leaves melee range. Full rollback to post-movement revision 11/round 3/hero turn/HP 11 verified in browser. Sol-high assigned bounded authoritative pursuit repair; no silent turn skip.
32. [x] S11 institutional discovery: work offer present, missions/training empty; zero-time.
33. [ ] S12 buy/equip/use compatible item: BLOCKED — market exposes only commodities and equipment options empty. No speculative purchase or fabricated item made.
34. [x] S13 perception check: server Wisdom modifier zero, roll 19 versus default DC 10, success; five minutes, revision 17 to 19. No new discovery authorized.
35. [ ] S14 route to exit: BLOCKED — public exit has location ID but `space.route` requires canonical map points; no supported mapping supplied.
36. [ ] S15 combined story/list/image: FAIL. First `buildImageCue` rejected `scene_start.summary` with `ACTION_SCHEMA_INVALID`; corrected cue proceeded. Three native image attempts produced visible images, but did not satisfy weather/no-gear constraints. Completed response lacked story/options. No `recordImageGeneration` success. Parent visually observed first sunny/green scene with foreground adventurer and gear; later images were not independently visually qualified.

Text-only recovery restored story and actual options after a zero-time context
refresh. It does not retroactively pass S15. Social final state: revision 19,
1492-01-01 16:38, HP 12/12, money 72.8821635, two provisions and half a grain,
same location. Source GPT instructions already explicitly require story/list
before image generation; simply repeating that rule is not a demonstrated fix.

C8 diagnosis: `local:...` is a descriptive `spatial_local_maps` layout ID, not
an eligible `spatial_maps` route ID. Safe availability rejection is correct;
the usability defect is missing/ambiguous route discovery. Preserve validation.

Additional observed inconsistency: top-level campaign weather says clear while
actor-local environment says snow (-19.9 C, precipitation .65, visibility .58).
Weather authority/projection diagnosis assigned; do not overwrite global world
state with one location's weather.

## Independent persisted-state cross-check

`inspect_matrix_qa.py` opened the live database with SQLite `mode=ro` and queried
only the three named QA campaigns. Observed values match the browser checkpoints:
Nyra revision 122/time Feb 24 18:16/HP 12/ended old combat; Mara revision 19/time
Jan 1 16:38/HP 12/no combat; Tarin revision 11/time Jan 1 08:00/HP 11/active round
3 combat. This checks persisted campaign/character/combat endpoints of the
batches; it does not independently verify every intermediate inventory receipt.

Focused parent regression for institutions metadata: `python -m pytest
tests/test_institutions_discovery_work_metadata.py -q` — 1 passed in 2.79s.
Still source-only pending controlled deployment and live discovery retry.

## Remaining operation coverage

- Equipment equip/unequip/use/repair/recharge/cancel/resume: no eligible units,
  services or maintenance jobs in these fresh public worlds; BLOCKED prerequisites.
- Mission acceptance and teaching start/get/cancel: no offered missions or
  lessons; BLOCKED prerequisites. Discovery returning empty is not their pass.
- Environmental ignite/douse/extinguish: no discovered authorized source;
  BLOCKED prerequisites. Aggregate water availability is not an action locator.
- Successful canonical `space.route`: missing eligible map-point discovery;
  BLOCKED, no substitution of layout IDs or invented map entities.
- `visual.cue` variants, profile/record/presentation rejection matrix: incomplete;
  one combined native-image attempt demonstrably failed (S15).
- Death saves, equipment action economy, interrupted job cancellation/resume,
  every numeric boundary and every capability error branch: not newly covered.
- User-save reset/delete operations are deliberately not exercised against
  existing real saves. New-slot/bootstrap succeeded twice; reopen qualification
  must be serialized after ongoing gameplay stops.

37. [ ] W11 environmental mutation prerequisite probe: BLOCKED. Direct location inspection works but no authorized ignition/water/item source exists. No speculative mutation attempted.
38. [x] W12 plan road travel: 132.48122991 miles, 7,949 minutes, zero applied time/resources, revision 122 unchanged.
39. [x] W13 execute road travel: exactly 7,949 minutes, revision 122 to 124, arrival The Thornwake (`location_06`), Feb 24 18:16 to Mar 1 06:45. HP/money/inventory unchanged. `QUEST_RUNTIME_BACKLOG_REMAINS` was explicitly reported after the atomic journey.
40. [x] W14 explicit wait: one minute, revision 124 to 125, 06:45 to 06:46. Quest projection reported fresh/backlog_remaining false afterward.
41. [x] W15 short rest: 60 minutes, zero hit dice/healing/resources; revision 125 to 127, final Mar 1 07:46, Nyra 12/12, same grain/provisions, 58.036413 gp.

Source repair consolidation: 11 focused tests passed in 26.02s across work
metadata, public weather authority, route discovery, presentation and route
visibility. NPC pursuit repair is separate and still pending at this checkpoint.

42. [x] S16 nonexistent NPC: `ACTION_REFERENCE_NOT_AVAILABLE`, availability stage, zero time/revision/state change and no NPC information.
43. [x] S17 foreign QA-campaign NPC: same safe error class and unchanged state, no foreign information disclosed.
44. [ ] S18 quantity zero: NOT SENT. GPT honored `exclusiveMinimum: 0` and declined the invalid candidate; this is a model/client decision, not proof of an executed backend rejection or browser validator.

45. [x] S19 explicit save-slot resume returned the same Mara campaign/character and exact read-only next_request. Revision 19, time 16:38, HP 12/12, money 72.8821635, two provisions/half grain and location all matched. No bootstrap/new save/reset occurred.

No user save was reset or overwritten. The native-image presentation remains
failed, regardless of the successful text-only recovery and save resume.

Live catalog hash: `313c4ea529d45f4e9e430016cc35f682cc5b3b923e2d1aa929c1e11967914ef4`.

The GPT enumerated 17 capabilities: npc.dialogue.context, environment.interact,
economy.interact, player.interact, equipment.interact, population.inspect,
agency.affordance.execute, institutions.interact, combat.next, combat.start,
world.advance, combat.end, rules.check, actor.move, space.route, rules.generic,
visual.cue. Operation-level coverage is being reconciled against source.

Potential discovery defect: GPT reports institution work operations present in
the executable schema but absent from the shorter metadata action list. Source
confirmation pending; not yet marked fixed.

## Scope limitations

Finite advertised capabilities and meaningful boundary/state combinations can
be enumerated. Every possible natural-language request cannot be exhaustively
tested. Unsupported construction, corpse loot and other previously documented
gaps remain gaps until implemented and retested, not successful QA checkmarks.

## Deployment 06 and actual browser retest

Code-only deployment backed up installation files and the database, verified copy
hashes, and restarted only the identified backend. Authentication returned 200;
database quick_check was ok, foreign-key violations 0, campaign time unchanged.
No campaign repair/reset or credential/tunnel change was performed.

46. [x] C12 pursuit regression: retained revision-11 failure state was confirmed.
    Exactly one combat.next moved Elian (10,9) to (11,9), cost 1, remaining 5;
    attack total 16 hit for 1 damage. Tarin stayed (12,10), HP 11 to 10;
    round 3 to 4, control returned to Tarin, revision 11 to 15, clock unchanged.
    Read-only database cross-check confirmed HP, revision, round and ordered
    combat_turn/combat_move/rule_activity/combat_turn events.
47. [x] S20 institutional action parity: browser refreshed schema and short
    metadata both expose all 11 operations, including five work operations.
    Mara's revision 19, time 16:38, HP, money and inventory remained unchanged.
48. [ ] S20 weather projection regression FAILED: actual model-facing context
    still exposes campaign.weather=clear alongside local snow and lacks
    weather_authority. Internal get_world_context fix was insufficient; reopened
    against the final public projection. Do not count source tests as live pass.
49. [ ] S20 route-layout projection regression FAILED: actual model-facing layout
    lacks routable, route_map_id and coordinates_interchangeable_with_combat.
    route_maps absent (which alone may legitimately indicate no eligible maps).
    Reopened against the public projection; no invented IDs used.

Focused pursuit verification: final new tests 9 passed; earlier combined existing
and new regressions 25 passed before final receipt/search-cap additions. These
overlap and must not be summed. No complete source or clean-ZIP qualification.

50. [x] C13 duplicate execute: GPT replayed the C12 request with its original
    idempotency key, revision, catalog hash and intent. Returned
    idempotent_replay=true, same turn ID and original result; invocation receipt
    revision 15 to 15/delta 0. Follow-up context kept HP 10, round 4/Tarin,
    hero (12,10), Elian (11,9), and unchanged clock. No second NPC attack.

51. [ ] S21 repeated projection read after deployment 07 still returned old
    fields. Localhost HTTP independently reproduced compilation
    ctx_8d76a90f8d66c7c7a7fffbfc, proving this was not merely GPT narration error.
    Source cause: deterministic unchanged-revision context turn IDs replayed a
    persisted planned result before the updated compiler ran. Compiler itself
    had no read cache. Reopened as read-only response-cache invalidation defect;
    gameplay execute idempotency must remain unchanged. Deployment 07 database
    integrity/authentication passed, no save reset or time advance.

52. [ ] S22 diagnostic request NOT SENT: parent mistakenly named internal
    raw_player_text instead of public player_text. GPT correctly refused an
    undeclared field. No backend test or state change; corrected in S23.
53. [x] S23 unique public player_text diagnostic bypassed the old read-only
    replay: idempotent_replay=false, compilation ctx_abea6deed494d13277731ee1,
    revision 19 unchanged. HOT campaign.weather absent, weather_authority is
    environment.weather. HOT layout_route_contract is routable=false,
    route_map_id=null, coordinates_interchangeable_with_combat=false.
    route_maps exposes one authorized surface:fc74b8a58718c150a208b5ea map,
    bounds x0..79/y0..59/z0. This verifies deployed compiler corrections,
    NOT the still-pending cache invalidation fix or successful route execution.

Cache repair source gate: WECC-1.1 versions context_only/plan turn identity and
compile receipts. Parent review caught an initial implementation that appended
None to execute hash bases; it was corrected BEFORE deployment. Exact legacy
keyed/unkeyed execute digest guards now pass. Worker focused run: 9 passed in
17.24s, overlapping prior weather tests (not an additive suite count).

Additional unqualified cache scope: varying max_context_chars/location options
are not currently inputs to the outer turn ID. Version invalidation addresses
updates, not every possible same-revision option variation; separate follow-up
needed before claiming comprehensive cache correctness.

54. [x] S24 ordinary empty-text context refresh after deployment 08 returned
    ctx_079318b7ad98cde83bd079a3 and the corrected weather/layout/route fields.
    idempotent_replay=true because the identical local probe had already created
    the new-version result. Browser and localhost agreed. Mara revision 19,
    time 16:38, HP 12, money 72.8821635 and inventory unchanged.
55. [x] C14 historical C12 execute request replay after cache upgrade returned
    the original turn_pbem22_a711afc8a6aa0884778eec09, idempotent_replay=true,
    invocation revision 15 to 15/delta 0, HP 10, round 4/Tarin, positions and
    clock unchanged. No duplicate NPC action. This exercises an actual record
    created before the cache fix, not just a new test-record hash.

Deployment 08: code-only backup/hash-verified update, unchanged campaign time,
database quick_check ok, zero foreign-key violations, backend authentication 200.
Backend and QA browser tabs remain open. No full release artifact qualified.
