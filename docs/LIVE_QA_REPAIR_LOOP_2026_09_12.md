# Live gameplay repair loop

Status: repaired interaction contract deployed for live browser retry; not
release-qualified. Existing QA campaign retained; no replacement test world.

Source baseline is the live 12-request report in
`LIVE_INTERACTION_STRESS_QA_2026_09_12.md`. Failures are not automatically bugs:
unaffordable purchases, unavailable targets and losing a fair check must remain
possible. No user save may be reset to make a test pass.

## Implementation seams

1. Public directory surveys incorrectly reported already-public services as
   discoveries. Correct result to `discovered_count=0`, report observed count,
   and label the advertised action as a survey with no promised discoveries.
2. Local route options omitted stored physical distance. Project finite
   authoritative distance in miles, without deriving it from elapsed time or
   exposing raw/private metadata. Visual-map delivery remains separate.
3. Generated settlement services and people: seed and explicitly repair missing
   local providers and real lodging records without moving market wealth or
   overwriting authored records. No read-path world generation.
4. Add `player.interact` through canonical contract, resolver, PBEM, provider,
   exact server time and public discovery. Gift, observer-scoped sneak,
   pickpocket, authored lodging and read-only options. No caller DC, outcome,
   damage or prices. A successful stealth check is not universal invisibility.
5. Bridge funded public local employment to player-controlled characters using
   existing employment/payment/activity machinery where compatible. NPC-only
   reservation foreign keys must not be circumvented by fake NPC identities.
6. Exercise existing authored combat activities and receipt-backed construction;
   distinguish missing player initiation/access from absent internal simulation.

## Validation order

- Focused module tests and public-turn tests: actor/target/reference forgery,
  conditional failure, idempotency, rollback, resource conservation and timing.
- Independently inspect money, items and persisted outcomes for new mechanics.
- Deploy only complete tested seams. Refresh the GPT contract with source.
- Browser QA in the isolated Codex QA save: talk, job terms/start/work/pay,
  lodging, gift, stealth, theft, combat, map, building access/construction.
  Stop at failed integration, fix it, retry the same case.
- Preserve raw observed failures and report unsupported surfaces honestly.

## Known boundaries

Native image generation previously displaced story text even with text-first
instructions. No platform-level fix has yet been demonstrated. Graph CLI fails
with a uv trampoline error, and its September 6 graph is stale; current source
is the integration authority. Complete source/ZIP qualification remains pending.

## Evidence so far

Parent run: `pytest -q tests/test_live_qa_discovery_routes.py
tests/test_generated_market_dialogue_grounding.py`: 5 passed, 5.50 seconds.
This covers only survey semantics, distance projection and existing infrastructure
confidentiality; it is not a qualification claim for new interactions.

Further parent-run gates (overlapping coverage, not cumulative totals):

- Public interactions, presentation and error envelopes: 18 passed, 24.39s.
- Direct interactions/jobs plus public interaction loop: 19 passed, 28.02s.
- Public paid-work loop: 4 passed, 6.13s. An initial test-fixture call to a
  nonexistent convenience balance API was corrected; not an engine defect.
- Combined generated services, public interactions/jobs, presentation and
  starter combat: 22 passed, 55.21s.
- Adversarial interaction/payroll, jobs, canonical contracts and generated
  services: 126 passed, 78.89s.
- Final role-preserving generation changes: 5 passed, 6.74s.

The independent review also removed an empty-pocket information leak/skipped
roll, tightened lodging credit authority, tested exact residual work time and
pay-once behavior, and tested unavailable-reference/actor isolation. Successful
theft now identifies the transferred asset only after it belongs to the actor.

## Live deployment

September 12: replaced a bounded list of 20 source/contract files in the installed
app. Backups and SHA-256 receipt are under
`deliverables/live_qa_interactions_applied_01` and `_02` in the workspace.
The first helper run hit a SQLite journal-change lock because it imported system
SQLite before the app's private runtime. Fixed the helper import order and closed
backup handles, then completed deployment. This was an operator-helper failure,
not a successful gameplay result.

Explicit repair changed only `codex_qa_2026_09_12`: four missing generic providers,
six market provider links and one lodging service, revision 31 to 32. Named NPC
roles, market owners and wallets were not repurposed. Repeat repair changed
nothing; time stayed 1492-02-09 08:58 UTC; SQLite quick_check=ok, foreign keys=0.
Backend restarted quietly with existing credentials, protected auth HTTP 200.
No installer or tunnel was started/stopped.

The private GPT was updated with 7,944-character instructions and imported live
WE-ACTION-CONTRACT-1.2 (schema hash
`8f27c062f481953478ac60ea9aa96abedde4ecd4ed7c52186977f5abc265c7c3`).
ChatGPT explicitly warned an existing conversation retains its old GPT version,
so the retry uses a fresh conversation resuming the SAME QA save, not a new game.
Browser outcomes are recorded below as observed, not inferred from unit tests.

## Browser retry outcomes (ongoing)

| Request | Actual result | Verification |
| --- | --- | --- |
| Resume existing QA + current capabilities + local options/work | Same Nyra, revision 32, no time change; no vacancy or lodging in Brackenwatch | Browser; QA database clock |
| Gift one provision to Harl, ask about stock/work/inn | Transfer completed; Nyra 5 to 4, Harl 0 to 1; gift 1 minute + dialogue 5 minutes; market stock stays separate | Browser and inventory rows; world 09:04 |
| Sneak past Harl, then pickpocket once | Both detected failures; no loot, two minutes; persisted theft record with Harl witness and zero invented bounty | Browser and crimes row; world 09:06 |
| Road to Skyroot and inspect work | 158.56019105 stored miles, 9,514 minutes; local provider Mara; actual one-slot 480-minute/1-gp offer | Browser; world Feb 15 23:40 |
| Work the offered shift | Completed 480 minutes once, paid 1 gp; player balance 60.418156; inspection zero time | Browser plus completed player_job_shifts receipt and balance; Feb 16 07:40 |
| Inspect star-fort entry/shelter construction | No registered building entrance, player construction or land-access action; no fake build or payment | Actual refreshed public catalog + source trace, unsupported rather than passed construction |
| Travel to Saint Orra's Roadhouse | Stored 175.08682743-mile route, 10,506 minutes; Galen is real operator, Sable preserved as separate NPC; lodging quote 1.49 gp/480 minutes, seven beds | Browser; Feb 23 14:46 |
| Speak to Galen, rent/stay once, then speak to Sable | First dialogue request guessed wrong NPC ID and was safely rejected; GPT refreshed/retried correct ID. Two successful five-minute conversations + one 480-minute stay; balance 58.928156; no invented healing | Browser; Feb 23 22:56 |
| Refresh bed availability after checkout | Incorrectly still six of seven beds at 22:56 despite checkout 22:51 | Reproduced browser defect; projection fix and regression tests pass, live retry pending |
| Lethal attack attempt on Sable | Combat starts (Nyra initiative18, Sable11), owned Basic Strike rejected feasibility before roll/damage; active round1 retained | Browser + public-path test reproduced missing combat positions; repair in progress |
| Retry after second deployment | Fresh projection seven of seven beds; same fight Basic Strike total17 vsAC11, hit4, Sable16 to12HP; next turn reaches Sable | Browser; missing-placement and stale-bed defects closed for this live case |
| NPC response | GPT cannot execute NPC combat AI through current player action catalog; refuses to skip Sable or invent response | Live blocker confirmed, combat remains active on Sable's turn |

Source-traced missing surfaces remain open: building-interior transitions,
character-funded construction/land permission, and jurisdiction-aware homicide
consequences. Internal faction/civic construction and NPC death persistence
exist; they do not establish those player workflows. A separate bounded probe
is checking NPC combat-turn resolution and public combat-end authority.

Player survival is also incomplete: current travel/work paths do not consume
player provisions, add player fatigue, or apply in-transit weather exposure.
Generated NPC hunger/item policies exist, but they are not player-needs policies.
Generated climate defaults disable actor exposure and shelter generated locations.
This explains unchanged player HP/provisions across the two long journeys; it is
not evidence of working survival. No player-survival mechanic was added in this
repair pass.

Lodging follow-up gate: initially 1 failed/8 passed because a newly added rental
test expected an occupied bed after the entire stay had elapsed. Replaced that
stale expectation with explicit check-in occupancy, exact checkout time, and
restored availability; payment checks retained. Independent review confirmed
coverage. Rerun: 9 passed, 10.76s; Ruff passed. Separate future-guest regression
ensures an unexpired reservation is still counted.

Second deployment backed up the database/code under
`live_qa_interactions_applied_03`, retained keys/tunnel, and repaired exactly two
missing tactical positions in the existing QA combat. No time or HP changed by
the repair. Placement fallback is explicitly abstract tactical staging, not
canonical world geometry; existing authored positions are not overwritten.
Integrity=ok, foreign keys=0, protected auth=200. Parent focused combat/lodging
run: 20 tests passed in 42.91s, **including two diagnostic witnesses of still-open
NPC-skip/unilateral-end behavior**; this is not a 20-test release qualification.

Deployment read-only audit: 27 other campaigns across 220 campaign-scoped tables
(5,940 comparisons) unchanged. Added only empty player-job tables at the audit
snapshot; existing common schemas unchanged. Evidence is
`live_qa_interactions_applied_02/deployment_db_audit.json`.

## Combat response repair (contract 1.3; deployment pending)

The public seam now explicitly advertises a two-participant character/NPC duel.
The existing rules kernel resolves one bounded NPC-owned offensive activity;
it does not borrow the player's abilities or accept model-authored damage.
Failed candidates roll back action economy, resources and RNG before another
owned candidate is considered. Unsupported responses must preserve the original
turn, not grant a free turn to the player. Resolved combat-end requires a terminal
state; withdrawal requires the player's turn at the grid edge without an adjacent
opponent. This is not general multi-party tactical AI or NPC pathfinding.

Generated eligible humanoids receive a server-authored unarmed baseline only
when they lack offensive activities. Existing authored attacks remain untouched.
Rehearsal 05 repaired four legacy QA service-provider profiles using consistent
existing generated-humanoid evidence and installed ten owned baseline grants.
Exact replay changed nothing; time unchanged; integrity OK; foreign keys zero.
Nested namespace capture and altered baseline-object level are rejected.

The response review also exposed damage-at-zero-HP bookkeeping. That correction
uses the existing death-save model and the [official 2014 combat rules](https://www.dndbeyond.com/sources/dnd/basic-rules-2014/combat#Droppingto0HitPoints):
damage can end stability and add failures, critical damage adds two, and massive
damage can cause instant death. This does not certify full D&D rules parity.

Parent interim runs: 97 canonical/duel contract tests passed in 31.56s; 33 combat
integration tests passed in 55.99s before the final unsupported-turn hardening;
16 duel/error-envelope tests passed in 4.81s with one existing Starlette/httpx
deprecation warning. Counts overlap and are not a release qualification total.
Final repaired combat rerun and the same live paused fight remain required.

Final provider/lodging rerun: 14 passed in 39.48s. Independent rehearsal-05
comparison found all 222 campaign-scoped tables unchanged outside the QA
campaign, identical schema/user_version, and no foreign-key violations. The QA
delta was exactly four provider provenance/profile repairs, ten objects,
activities and grants, plus two repair events/revisions; no rows deleted.

Combat consolidation initially reported 41 passed/1 failed in 118.64s. The
failure was a stale test-helper call to nonexistent `set_profile`; the actual
API is `set_actor_profile`. The frozen public-NPC file is rerun independently
after correcting that fixture. This failed run is retained, not counted green.

Frozen public-NPC rerun: 9 passed in 31.61s. The damage-at-zero suite's nine cases
passed in the parent consolidation; worker also ran them isolated. Remaining
rules limitation: adjacent attacks against unconscious targets do not yet derive
automatic critical hits. Combat still uses a separate round clock, as advertised,
and does not accrue six-second rounds into campaign world time.

Deployment 04 applied the repaired files and the rehearsed QA-only baseline
repair. Database/code backups and hash manifest are retained under
`deliverables/live_qa_interactions_applied_04`. Integrity OK, foreign keys zero,
no repair time advance; backend restart reported authenticated status 200 with
the existing credentials.

Private GPT saved successfully with 7,970-character instructions and imported
live contract 1.3, schema SHA-256
`ce2399d1056248a9b3e6e01824c19a1274a2089ec27d2ad92048f2c92f32a7e6`.
The existing QA conversation refreshed discovery, recognized 1.3 and invoked
the repaired NPC action without changing saves. Actual browser result: Sable
attack total 2, miss, zero damage; control returned to Nyra in round 2. Nyra
12/12, Sable 12/16; world time unchanged as the current round policy specifies.
A bounded four-player-turn continuation exercised lethal combat:

| Nyra turn | Nyra result | NPC response |
| --- | --- | --- |
| Round 2 | Total 7, miss | Total 17, hit for 1 |
| Round 3 | Total 10, miss | Total 1, miss |
| Round 4 | Total 5, miss | Total 14, hit for 1 |
| Round 5 | Total 17, hit for 2 | Total 6, miss |

Final round 6: Nyra 10/12, Sable 10/16, Nyra's turn. Direct read-only SQLite
inspection agrees (revision 77), including one existing theft record and no
new assault crime. The GPT correctly did not turn local innkeeper presence into
a fabricated witness record. A subsequent bounded continuation targets death
and resume persistence.

A separate disposable public-path probe rejected mid-combat gift, sneak,
pickpocket, lodging, paid work, world travel, rest and world-time advancement at
authorization. World time, actor location, HP and current turn remained unchanged.
That result establishes those tested combat boundaries, not arbitrary-action
or complete rules coverage.

The eight-turn follow-up completed with no action errors. Nyra's final strike
totaled 22 vs AC 11 and dealt 4 bludgeoning damage; Sable dropped from 2 to 0 HP
and died. The GPT stopped NPC responses immediately and successfully ended the
terminal fight. Read-only resume showed no active combat. Independent database
read confirmed revision 107, ended combat round 13, Nyra alive at 6/12, Sable
dead at 0/16 with a persisted death timestamp. Death and combat-end events exist.
The crimes table still contained only the earlier theft: assault/homicide
classification and witness/law response are not implemented by this combat seam.
The post-combat probe now checks dead-target dialogue, loot availability, living
service-provider dialogue, trade, short rest and current local exits.

Post-combat browser results: corpse dialogue incorrectly completed with no speech
and charged five minutes (new reproduced defect; repair pending). Living Galen
dialogue correctly returned his real market/lodging and charged five minutes.
Travel Provisions were out of stock. One in-stock Field Grain cost 1.891743 gp,
was added to inventory, and reduced money from 58.928156 to 57.036413 gp. The
purchase took ten minutes; short rest took sixty minutes, spent zero hit dice,
and healed zero HP. Final time was 1492-02-24 00:16, HP 6/12, four Travel
Provisions plus one Field Grain. No active combat; seven beds available.

The GPT read seven persisted street segments and three gate coordinates, plus
the actual Thornwake (132.48122991-mile) and Skyroot (175.08682743-mile) routes.
This verifies available layout data and textual navigation, not a rendered map
or playable building interiors. No image was requested in these mechanics probes.
Corpse search/loot has no public capability and was correctly reported absent.

## Dead-dialogue follow-up repair

The reference resolver and provider read/commit checks now require the target
NPC to be local, alive and above zero HP. The canonical field description and
discovery target text expose that requirement. Public dead, zero-HP, foreign
and race-invalidated targets receive the same safe availability error; trusted
historical inspection remains distinct from attempting public dialogue.

Parent reruns: 98 reference/dialogue-grounding/canonical tests passed in 27.31s;
five new living/dead/zero-HP/foreign/post-preflight-death cases passed in 12.69s.
Deployment 05 preserved QA state without further generated repairs, passed
integrity/foreign-key checks and restarted with authenticated status 200. The
same browser save retried dead Sable; no old time charge was silently refunded.
The actual GPT request returned `ACTION_REFERENCE_NOT_AVAILABLE` at availability
with zero applied minutes. Before/after both showed revision 115, time
1492-02-24 00:16, Nyra 6/12 alive, four Travel Provisions, one Field Grain,
57.036413 gp, and no active combat. Sable's death and ended fight persisted across
the backend restart. This closes the reproduced dead-dialogue charge defect.

## Remaining release blockers and feature gaps

- Player-funded construction/land access and building-interior transitions.
- Public corpse search/loot.
- General multi-party combat and NPC tactical movement/pathfinding; the new
  response seam is an explicit duel with bounded simple owned attacks.
- Automatic assault/homicide classification, witness propagation and law
  response. NPC death itself persists correctly.
- Player food/fatigue and in-transit environmental exposure; NPC item policies
  do not establish player survival.
- Adjacent-unconscious automatic criticals and campaign-time accrual from rounds
  are not implemented. Lodging is separate from restorative rest.
- Rendered map/image delivery was not qualified by the image-disabled mechanics
  probes. Stored layout/textual route retrieval did work.
- Complete final source-suite and clean extracted-artifact qualification remain
  required. No release ZIP is produced or certified by this report.
