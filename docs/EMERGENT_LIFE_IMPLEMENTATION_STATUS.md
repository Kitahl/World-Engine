# Emergent Life implementation — current development status

This is the current-status companion to the historical design and Phase 1 reports.
Base: World Engine 5.5.2, commit `46d44adfd4621c0cf701487ccbd99c3cd4e7e393`.
The implementation uses additive schema stage 27 for feature release 5.6.0.
Distribution status is determined by the successful hash-bound
`WORLD_ENGINE_V560_HANDOFF.json`, not these prequalification snapshots.

## What is connected in the working source

| Area | Actual integration | Important boundary |
| --- | --- | --- |
| NPC agency | Existing planner and MOP executor activate eligible NPC goals; funded employment opportunities and organization role objectives can synthesize goals. Provider isolation, fair bounded scans, incapacity recovery and private retry diagnostics are covered. | No automatic player-character decisions. This is not an unrestricted human-behavior model. |
| Employment | Existing NPC Life jobs/reservations own capacity, commute and elapsed work; finite employer balances pay through Economy, with explicit completed-shift/pro-rata policy. Death and release reconcile obligations. | No second wallet, global time advance per NPC, remote work or unlimited wages. Generated public bootstrap and headless new games enable the same funded-work profile. |
| Organizations | Existing faction identity supports additional memberships, roles, role objectives and eligible NPC succession. Primary affiliation is preserved. Organization objectives can drive actual Agency work or a mission policy. | Authored organizations and policies are supported. General spontaneous guild/nation formation is not implemented by these adapters. |
| Population and named life | Generated child/adult/elder cohorts have explicit transition/mortality assumptions. Named people use a known birth date when supplied. Explicit aggregate-to-named materialization conserves headcount and records provenance. | Cohorts are approximate age bands, not exact birthdays. Old unknown ages remain unknown; old saves are not silently regenerated. Rates are setting/game assumptions, not empirical forecasts. |
| Construction | Existing Politics commitments/projects, Population labor, Mapwright geometry and physical tiles jointly validate and complete a funded structure. Completion changes its exact local map/service; destruction disables that service while leaving a ruin. | Project initiation and geometry remain explicitly authored. This does not yet autonomously plan settlements, national infrastructure or city layouts. |
| Missions | A public observed condition can produce an authorized NPC role goal, actual Agency/MOP execution, funded inactive Quest offer, explicit player acceptance and a canonical Quest-terminal payment. | No reward minting, automatic player acceptance, hidden-condition disclosure or generic public quest editing. Broader campaign-policy authoring is not exposed as a player command. |
| Teaching | An explicitly enrolled character studies an authored rule object already owned by a local eligible NPC. Durable sessions advance at exact world-time boundaries. Completion atomically resolves escrow, pays and grants once; bounded failures refund. | No new XP/proficiency ledger or invented prerequisites. Waivers require an authored all-or-none policy. Non-wait time-bearing player actions cannot overlap an active lesson. |
| Knowledge | An opt-in strict transfer path requires a real sender belief and passes that belief, not hidden canonical truth. Stable receipts prevent changed-payload replays and preserve provenance. | Legacy administrative transfer behavior remains; this is not a blanket claim that every historical transfer call uses the strict path. |
| Interruptions | Explicit public waits stop after the complete relevant simulation-boundary reaction batch. Remaining time is persisted; resume/cancel is actor-bound and replay-safe. Private/irrelevant events must not signal an interruption. | Only waits are interruptible in this slice. Travel still uses the existing atomic route contract. Save `mode="resume"` is separate from resuming a wait. |

The institutions player surface uses **the existing `resolveTurn` operation**.
It adds `institutions.interact`, with alias `institutions`. A separate narrow
`agency.affordance.execute` capability repairs the advertised local investigation
path; its `affordance` alias accepts only a returned ID and server-owned cost.
Neither adds a sixth public Action or exposes generic MOP/authoring/admin
operations. The actor is always the request's authorized character.

| Action | Parameters supplied by player | Result |
| --- | --- | --- |
| `mission_offers` | `action` | Local, public, currently funded offers |
| `accept_mission` | `action`, `mission_id` from an offer | Explicitly accept that mission |
| `training_offerings` | `action` | Available local teaching offers |
| `start_teaching` | `action`, `offering_id`, optional `payment_mode` (`paid` or `waived`) | Enroll and reserve actual funds or apply the authored waiver |
| `get_teaching` | `action`, `enrollment_id` | Only the current character's enrollment |
| `cancel_teaching` | `action`, `enrollment_id` | Cancel/refund the current character's enrollment once |

These commands are zero-time enrollment/catalogue operations. Lessons make
progress when world time actually advances, including an explicit player wait.
Clients cannot supply a student, educator override, reward amount, provenance,
private policy ID, or server execution key. The catalogue and results use closed
projections; escrow IDs, private metadata and waiver provenance are excluded.

## Defects found while integrating these slices

- A missing persisted NPC binding made an institution Agency plan look feasible
  but prevented actual MOP execution. The binding now reaches the executor.
- A mission settlement initially trusted parts of a supplied terminal receipt.
  It now reloads the canonical receipt and exact quest/escrow identity.
- An unconscious reward recipient could abort the whole world advance. Passive
  reward credit now requires the existing recipient account, not the ability to
  act. This never heals, resurrects or autonomously acts for the recipient.
- Existing public/headless allowlists needed the same new capability; one timing
  regression caught the missing headless alias. Both paths now agree.
- A historical spatial-release check incorrectly required the entire current
  database to remain stage 26. It now checks the current schema while the
  spatial feature's own stage-26 regression remains unchanged.
- An advertised local investigation was wrongly routed to NPC dialogue. A narrow
  actor-bound command now has dedicated implementation and adversarial review
  gates; arbitrary mechanism effects are not part of that player contract.
- An omitted region on an institution mission's terminal event allowed an
  unrelated remote event to complete it. Omitted terminal locality now defaults
  to the resolved offer region; an explicit remote target stays explicitly bound.
- The direct release verifier imported the application before isolating its
  database. Its public lifecycle probe now runs in an isolated child process;
  a sentinel regression checks the ambient data directory stays untouched.
- A real disposable-venv probe found startup could accept four existing imports
  while required Mapwright was absent. The readiness probe now covers every
  declared runtime import plus Pydantic, with exact Mapwright/NumPy pin checks
  before and after the existing install/repair path. Failed rechecks fail closed.
- New test expectations initially used the wrong successful-step label and
  employment metadata key. They were corrected to the existing `completed` and
  `employment_terms` contracts; production semantics were not changed to match
  those mistaken expectations.

## Runtime and performance evidence

Windows x64 can preload the hash-pinned, application-private SQLite 3.53.4 DLL
before Python imports SQLite. It neither replaces the host Python library nor
downloads an executable at runtime. If another SQLite is already loaded, the
engine does not hot-swap it; versions lacking the upstream WAL-reset fix use
rollback journaling with FULL synchronization instead. Other architectures use
the same safe fallback policy. The official upstream advisory and binary
provenance are recorded in `world_engine/vendor/sqlite/README.md`.

The transaction audit caches a verified MOP schema only inside the protected
transaction and invalidates it on schema/transaction changes. An event index on
`(campaign_id,id)` supports the existing ordered, bounded appraisal cursor.

A matched 256-NPC/30-day **employment-focused diagnostic**, not a complete-world
capacity test, improved from 34.811 s to 16.098 s after the event-index change.
Reported semantic counters and money totals were unchanged. The associated hot
SQL execution time was 21.590 s versus 0.412 s. These results do not prove a
maximum population or unchanged whole-database hash, and they do not measure
LLM context size, writing quality, graphical interaction or network latency.

A later independent current-source rerun of that bounded 256-NPC/30-day
employment fixture took 16.8284 s under concurrent pytest load. It recorded 5,504
payments, 2,641,920 work minutes, 256 paid workers, 12,295 events, conserved
8,960 gp, SQLite 3.53.4, integrity OK and no foreign-key errors. The external raw
receipt pins its actual source hashes. Different runtime/instrumentation/host
load means this is not another matched speedup claim.

## Verification ledger (not additive totals)

Focused reruns overlap. Do not sum them into a fabricated total suite count.

| Gate | Recorded result | Evidence |
| --- | --- | --- |
| Strict knowledge + existing router | 34 passed | `reviews/emergent_life_v1/knowledge_router_resumed.xml` outside the repo |
| Private runtime + spatial integration | 19 passed | `reviews/emergent_life_v1/runtime_spatial.xml` |
| New-game defaults + action time | 28 passed, one upstream deprecation warning | `reviews/emergent_life_v1/new_game_action_time.xml` |
| Mission adversarial + public interface | 25 passed after the reproduced unconscious-recipient fix | `reviews/emergent_life_v1/mission_public_fixed.xml` |
| Teaching + public interface | Worker reports 25 passed | Must be covered again by frozen root qualification |
| Teaching + interruptions + public interface | Worker reports 36 passed | Must be covered again by frozen root qualification |
| Combined 30-day world | Ten actual paid NPC workers, a paid 120-minute/two-session lesson, Agency/MOP mission issue and explicit acceptance/payment, population and physical fire/service destruction | Live per-run tallies emitted by the test; source qualification reruns the scenario |
| Review boundary rerun | 37 passed | `reviews/emergent_life_v1/review_boundaries_r4.xml`: remote-event fairness, earthquake revision/time, construction and SQLite policy |
| Setup/metadata preflight | 60 passed, 1 platform-dependent skip | `reviews/emergent_life_v1/metadata_contracts_r3.xml`; predates final investigation contract |
| Authenticated headless month preflight | 78 checks passed; 30-day phase 4.9074 s | `reviews/emergent_life_v1/headless_v560_preflight_r1`; reuses the historical v540 harness, not a complete LLM story |
| Terra player-only playtest | 12 successful choices and 1 rejected investigation; 2,215 in-game minutes | `reviews/headless_v560_player`; exposed the routing defect and did not fabricate absent teaching/mission offers |
| Final public investigation review | Root rerun: 22 passed, including authenticated HTTP and independent adversarial tests | `reviews/emergent_life_v1/affordance_final_root_r6.xml`; actual CLI retest succeeded once with 120 minutes and replayed without extra charge |
| Actual old-save upgrade | Schema 26 to 27; actual slot resume; 196 common non-feature tables row-identical; integrity OK/FK zero | `reviews/emergent_life_v1/migration_v552_to_v560`; new empty tables and feature-receipt metadata delta disclosed |
| Current context-capacity receipt | Three profiles/five budgets; deterministic, confidential, exact accounting; selected authorized candidates fit at 60,000 characters | `benchmarks/WORLD_ENGINE_V560_CONTEXT_CAPACITY.json`; not model recall or narrative quality |
| Complete source suite before final startup repair | Second attempt: 1,320 passed, 1 skipped, 52 subtests passed; every separate source audit passed | `deliverables/v560_qualification_02/WORLD_ENGINE_V560_AUDITS/source`; a separate real missing-dependency probe held release; refreshed full qualification required |
| Startup dependency repair | Root: 90 passed, 1 skipped, 2 subtests; independent review accepted; real missing-Mapwright repair and resume passed | `reviews/emergent_life_v1/startup_dependency_root_r9.xml` and `fresh_runtime_v560/run_20260905_0620/UPDATED_STARTUP_REPAIR_REPORT.md` |
| Clean-extracted next-release package | Second attempt interrupted after the real startup defect was discovered | Candidate explicitly UNQUALIFIED; no release claim |

The interrupted earlier broad run did not finish. The first complete release
attempt retained its JUnit receipt and failures; it is not a full-suite pass.

## Remaining release work

1. Investigation and locality reviews are complete. Rerun the combined
   week/month scenario as part of frozen-source and clean-extracted qualification.
2. Resolve every full-suite regression; rerun against a stable source manifest.
3. Verify the aligned release metadata, instructions, schemas, startup labels and
   handoff artifacts; preserve all five public operation IDs and save lifecycle modes.
4. Package only reviewed source/assets, including new modules and the pinned
   private SQLite DLL. Exclude credentials, databases, test worlds and caches.
5. Clean-extract and rerun the full release gates; publish exact hashes and
   limitations only after those gates finish successfully.

General autonomous construction planning, spontaneous civilizations/culture/
technology diffusion, and multiscale population promotion/demotion remain later
gated work. Live ChatGPT Builder configuration, ngrok/connectivity, Windows
double-click behavior, pywebview graphics and physical audio remain separate
unverified boundaries for this source update. No player save was reset or seeded
and no running deployment was changed by these tests.

## Assurance tools

Sol/Terra high workers have separate ownership; their passing reports are claims
until root verification. Graphify is used for navigation, current source for
authority, and FOIL/Gauntlet review for missing verifiers, replay, conservation
and boundary checks. Bastion Hermes is currently unavailable: the installed
plugin's doctor fails to import `resolve_governed_config` from its local checkout.
No Hermes approval or canonical release clearance is claimed.
