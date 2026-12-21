# Emergent Life update — corrected build plan

Date: 2026-09-04. Baseline: World Engine 5.5.2, commit `46d44adfd4621c0cf701487ccbd99c3cd4e7e393`, schema 26.

Current status: the working source now integrates bounded employment, organizations, demographics, construction, institution missions, teaching, strict knowledge transfers and interruptible waits at additive schema stage 27. Combined and full-source qualification are in progress; no next-release package is qualified. See `docs/EMERGENT_LIFE_IMPLEMENTATION_STATUS.md` for the current implementation, exact verification receipts and remaining boundaries. The detailed Phase 1/1B counts below and in their reports apply to their earlier source snapshots, not the current full update. The intended next feature release remains 5.6.0, subject to stable-source and clean-extracted release gates.

## Product outcome

The player can create/select a world and character, play through the existing ChatGPT connection, save, and return. Around the player, NPCs pursue feasible goals through real domain actions. Work, travel, institutions, households, construction, and political changes affect the same persistent world. Narration explains those outcomes; it does not manufacture them.

The original activation and appraisal slices are implemented, and the subsequent owned-domain adapters are now connected in working source. The five public Action operation IDs remain unchanged; the existing resolveTurn capability catalogue adds one actor-bound institutions interface. Schema stage 27 is additive. Earlier full-suite counts qualify their historical snapshots, not subsequent edits. General autonomous settlement planning, polity/culture/technology evolution and multiscale LOD remain separately gated work rather than implied outcomes of the adapters.

## Evidence and source reconciliation

The integration design and Emergent Life package were inspected against current code in [the detailed review](C:/Users/tombl/Documents/Codex/2026-08-30/we-a/reviews/emergent_life_v1/EMERGENT_CIVILIZATION_AND_LIFE_REVIEW.md). The donor targets schema 24 and proposes stage 25. Current stage 25 belongs to save slots; stage 26 belongs to WESPACE. Future migrations must use the next unallocated stage, discovered at implementation time.

The donor's 19 scenario checks reproduce, but its 70-year span consists of scripted date jumps. Seven defect scenarios reproduce: duplicate payouts, wrong actor-kind authorization, employment capacity drift, uncharged tuition, repeated work effects, and repeated daily costs. Its Windows suite also has a connection-cleanup error. Treat its fixtures and behavior descriptions as reusable requirements; do not copy its kernel, dispatcher, or financial writes wholesale.

Current-source diagnostics confirmed:

- Two generated active NPC goals in a disposable fixture remained unplanned after one day.
- Explicit creation of a plan succeeded through the existing planner and MOP executor.
- Generated aggregate cohorts have no aging links; generated children inherit zero mortality and no aging link unless configured.

Historical full-suite counts in the 5.5.2 handoff are baseline evidence, not fresh verification of this update. Every changed slice gets new test evidence.

The later `CODEX_EMERGENT_WORLD_INTEGRATION.md` and its accompanying pasted implementation prompt were read in full and reconciled in `docs/EMERGENT_WORLD_GUIDANCE_RECONCILIATION.md`. They strengthen this roadmap without replacing current repository authority. In particular, initial activation is not goal synthesis, seeded quests are not condition-generated missions, and crash-safe turn recovery is not an in-world interruption system.

The supplied CPU-scalable living-world DOCX is reconciled in `docs/CPU_SCALABLE_WORLD_RESEARCH_REVIEW.md`. Adopt hybrid exact/aggregate modeling and existing-owner reuse, but treat large-population/latency targets as unmeasured. Current Simulation already skips to cadence boundaries; 256 is a fair per-boundary actor service budget, not a maximum world population. A fresh 256-blocked-NPC/30-day profile identified redundant event/actor appraisal reads as the dominant cost, so eliminate those before a speculative queue rewrite. Do not skip retry input checks without preserving early recovery when relevant opportunities change.

## Invariants for every phase

1. One domain owns each durable truth. Agency chooses; the owning domain validates and mutates.
2. The existing campaign world clock is authoritative. Concurrent NPC activity reserves individual time/resources; it must not advance the whole world once per worker.
3. Player characters do not acquire autonomous plans merely because a world tick occurs. Explicitly supplied plans retain their existing behavior.
4. Retries, duplicate deliveries, death, abandonment, and interrupted operations reconcile capacity and resources exactly once.
5. Campaign + actor kind + actor ID form identity. Never authorize by textual actor ID alone.
6. New internal state remains private unless an explicit allowlist projection makes it player-safe.
7. Preserve existing campaign/save selection, bootstrap/resume behavior, public Action surface, and installed dependencies in the first slice.
8. No automatic edits to player saves or deployment processes. Tests use disposable databases and fixtures; schema migrations are exercised on copies first.
9. No required population direction. Demographic assumptions, flows, and transfers must be explicit and conserve people; individual campaigns may grow or decline.
10. A passed staged demonstration is not evidence of autonomous long-horizon behavior. Record exactly which scheduler and kernels actually ran.

## Phase map and exit gates

| Phase | Implementation | Authority/reuse | Exit gate |
|---|---|---|---|
| 0 — source and scope | Pin source, donor hashes, schema, and ownership; preserve verified release | Existing review and release handoff | Completed; current base identified |
| 1 — NPC activation | Select an eligible unplanned NPC goal, create a bounded plan, execute one step; persist blocked diagnostics/retry | Existing Agency, bounded planner, MOP, simulation scheduler | Actual generated NPC acts; no player takeover; retries/private state/fairness/chunking tests pass |
| 1B — measured scheduler hardening | Defer existing zero-HP NPC plans without losing progress; reuse scoped appraisal rows until callback invalidation | Existing Agency/Simulation; standard-library profiling and SQL tracing | Incapacity/recovery/once-only effects; direct-vs-prefetched appraisal/privacy/cursor parity; week/month regressions; matched benchmark counters and reduced reads |
| 2 — elapsed activity, paid work, purposeful travel | Shared actor occupancy; narrow needs/opportunity goal synthesis; funded job → discovery → journey → reservation → elapsed shift → wage | NPC Life jobs/reservations, movement, Economy transfers, MOP | Real scheduler week/month; no remote work, minted earnings, retroactive wages, duplicate payment, or time multiplication |
| 3 — operational organizations | Profile, memberships, roles, objectives, succession over existing identity | Faction identity initially; jobs/money/property remain in owners | One organization hires, pays, replaces an officer, and releases obligations correctly |
| 4 — demographics and named life | Explicit setting profile; age-consistent cohorts; births/deaths/materialization/household reconciliation | Population, existing named lifecycle and Rules metadata | Correct aging times, no duplicate people, cross-save isolation, explicit mortality defaults |
| 5 — physical settlement growth | Incremental WESPACE mutation, real building binding, delivered inputs/labor and project lifecycle | WESPACE, Politics projects/commitments, Economy, Environment | One funded building changes the right local map/capacity; preserves unrelated maps/discoveries; rollback/replay/fire tests pass |
| 6 — institutions, knowledge, interruptions | Paid/waived teaching, condition-generated missions, contacts, succession, institution-led politics; player observation and interruptible long activities | Existing quest/knowledge/politics systems plus qualified organization/activity layers | Real funded causal missions; legitimate information transfer; exact partial progress and once-only residual-time resume |
| 7 — combined qualification | Diverse week/month/year scenarios; extreme cases, causal audits, packaging | Existing headless harness and public save/turn interface | Full source and clean-extracted package suites; real scheduler evidence; explicit unverified UI/network boundaries |

Generic Rules extraction, full culture/technology diffusion, large polities, and multiscale promotion/demotion are later gated work. Do not bundle those rewrites into the first activation repair.

Durable per-entity wakeups are a gated optimization/activity foundation, not an automatic replacement of this phase map. Introduce them for a real pending activity or measured sleeper, integrating with the existing clock. Require stable equal-time ordering, campaign isolation, cancel/reopen/retry correctness, overdue-work fairness and causal equivalence. Define population embedding/conservation and domain invalidation contracts before LOD transitions or long-lived caches. Qualify a patched SQLite runtime before next-release WAL/concurrency approval; the inspected runtime is 3.50.4, covered by SQLite's upstream WAL-reset advisory (no engine corruption reproduced).

## Phase 1 implementation contract

### Scheduling and authority

- Use the existing fair capped actor scheduler and existing daily Agency boundary.
- Automatically activate only living, capable NPCs with no active plan and an active goal.
- Consider at most 32 goals ordered by least-recent plan attempt (unattempted first), then priority/ID. Fairness outranks priority across attempt epochs; priority governs equally fresh goals. This prevents a permanently unseen 33rd goal behind a static cap.
- Attempt at most one initial plan and execute at most one actual plan step per actor per boundary.
- Preserve explicit plan creation/execution APIs. Do not invent a second policy engine or permit the donor's `ReferencePolicy` in production.
- A zero-step already-satisfied plan can settle its goal, but cannot count as a domain action executed.
- A failed/completed prior plan cannot silently be returned and counted as a new active plan forever.

### Blocked planning and recovery

Keep private activation metadata inside the existing Agency-owned goal metadata, preserving unrelated keys:

```text
scheduler_activation:
  attempt_count
  last_attempt_world_time
  next_retry_world_time
  goal_signature
  opportunity_signature
  blocked_reason: {code, detail}
```

An unsuccessful bounded search leaves the authored goal active; it records a private explanation. Retry intervals are 1, 2, 4, then at most 7 days when relevant inputs stay unchanged. Changed goal or planning-relevant opportunities can permit an earlier retry when that goal enters the bounded scan; this is not a global immediate-notification guarantee. Backoff and fair selection must let lower-priority feasible goals receive an attempt. Signatures must exclude host timestamps, revisions, unrelated events, and passive emotional decay so ordinary ticking does not continuously defeat backoff. Bound both planner expansion and candidate/goal scanning.

Emit a private blocked diagnostic only for an actual attempt, not each deferred tick. This explains an inactive NPC without filling public narration or fabricating world events. Tests must demonstrate recovery and prevent an impossible high-priority goal from permanently starving another goal.

### Time, replay, and telemetry

Scheduler-created/replanned plan timestamps must use the event boundary, not the final campaign time of a multi-day catch-up. Durable retry dates must behave the same under daily and contiguous advances. All writes remain inside the existing serialized transaction and MOP savepoint/receipt path.

New simulation telemetry is additive:

```text
agency_plans_created
agency_plan_attempts
agency_plan_attempts_blocked
agency_plan_attempts_deferred
```

Keep existing result fields. Count newly created plans and actually executed steps, not truthy helper returns or repeated existing records.

### Phase 1 tests

| Scenario | Required observation |
|---|---|
| Generated reachable goal | Scheduler creates a plan and a real MOP receipt without manual `create_plan` |
| Player-character goal | World tick does not auto-create its plan |
| Dead or zero-HP NPC | No new autonomous plan/action |
| Higher impossible goal + lower feasible goal | Failure gets private reason and backoff; feasible goal eventually acts |
| New eligible opportunity | Blocked NPC recovers deterministically |
| Same boundary repeated | No extra plan/action/financial effect |
| Empty already-satisfied plan | Goal settles without false `plan_steps` |
| Multi-step plan | No more than one actual step per actor per boundary |
| Seven/thirty days whole vs daily | Qualifying durable state and timestamps agree, excluding legitimate revision/host-time identity differences |
| More than 256 eligible NPCs | Work remains capped and eventual service is preserved |
| More than 32 goals for one NPC | Deferred high-priority goals cannot permanently hide another reachable goal |
| Multiple campaigns and actor kinds | No state/capability leakage or cross-save action |
| Private diagnostics | No private goals/planning details in player-safe projections |
| Existing saves/Actions/authoring | Existing regression suites still pass |

## Subsequent slice design decisions

- Start employment with an existing faction/location employer that has finite funds. Do not require a full new organization schema to demonstrate a paid work loop.
- Reuse one canonical job and reservation authority; add employer/pay/schedule metadata rather than maintaining independent filled counters.
- Economy transfers require a payer/payee or an explicit authorized source/sink, stable operation key, amount/currency validation, and a canonical receipt. Mission rewards need real funding or escrow.
- Work and training require eligibility, presence, availability, and elapsed effort. Travel needs a pending journey and arrival time if not already supplied by an existing actor-activity abstraction.
- Fixed-shift and pro-rata pay must be explicit. A reservation ten minutes before a daily boundary cannot earn a full shift or teleport through an unfinished commute. Work and Agency cannot spend the same actor interval twice.
- Institutions may use faction-backed identity initially, but profiles do not confer war/territorial authority automatically. Members may belong to multiple organizations without primary-affiliation corruption.
- Old mixed cohorts cannot be assigned fabricated precise birth dates as a silent migration. Preserve unknown-age state or use an explicit authored/profile conversion with provenance.
- Spatial promotion is a full authoring replacement, not a live construction API. Add target-scoped delta/receipt semantics first, preserving other maps and discoveries.
- Repairs to the donor's seven bugs become positive production regressions at the appropriate integration phase; passing the old staged donor tests is insufficient.
- Add a hidden-event test with both halves: canonical change without player leakage, then legitimate later discovery with belief/transfer provenance. Agency appraisal alone does not currently supply player knowledge.
- Add interruptible elapsed actions before qualifying long player activities: stop at a relevant event's timestamp, preserve partial progress, resume only the residual interval once. Context/settings/save operations remain zero-time; no implicit real-time wall-clock simulation.
- At least one controlled condition must cause a genuinely new mission through authorized actor decisions and funded rewards. Broad multi-seed tests must not force a particular story, war, population direction, or organization formation in every seed.
- Use the larger three-settlement/30-NPC/five-organization/two-government fixture for combined qualification. Years/decades are later tests, not a prerequisite for the first bounded patch.

Concrete next-slice API evidence and proposals are maintained in `docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md`. Names in that specification are proposed unless explicitly linked to an implemented method.

## Ownership and review gates

- Primary agent: build scope/plan, simulation telemetry, integration decisions, test-result verification, and handoff.
- Sol implementer: Agency activation and focused unit coverage.
- Sol independent reviewer: scheduler integration tests and adversarial review; no edits to implementation files.
- Terra researcher: existing domain API inventory and next-slice employment/time/payment contract.

Workers share the checkout with explicit file ownership. Existing user changes are preserved. Implementer reports are claims until independently checked. No merge/release label follows from a test count alone: review retries, clock boundaries, permissions, privacy, and process shutdown outside the happy path.

Process assurance for this start: `refresh` checked HEAD/schema; `boundary` fixed ownership and API contracts; `self` preregistered the reachable-goal expectation and replay/player-control refuters. Phase 1 passed independent review and the final full source suite; whole-roadmap completion and packaging remain separate gates. Optional external Gauntlet/Hermes services are not prerequisites and are not represented as having run.

## Packaging and definition of done

Do not replace the user's current ZIP while development is partial. At a coherent release boundary: update version/instruction/schema artifacts together as needed, run the exact public contract audit, run full source tests, run scenario tests on disposable saves, build from tracked source without databases/secrets/test worlds, clean-extract, rerun release gates, and publish a manifest/hash with explicit limits.

The whole roadmap is complete only when actor-driven work, institutional obligations, population changes, physical projects, and subsequent consequences are demonstrated through the real scheduler with conserved resources, explainable history, safe public projections, and reliable save/resume. The first patch does not claim that broader result.
