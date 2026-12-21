# CPU research follow-through — scheduler hardening verification

Date: 2026-09-04. Source qualification only, not a release/package approval.

## Scope and frozen source

Baseline HEAD: `46d44adfd4621c0cf701487ccbd99c3cd4e7e393`, product 5.5.2, schema 26. Existing uncommitted Emergent Life Phase 1 work was preserved. This slice changes Agency only; Simulation's six telemetry lines belong to the preceding Phase 1 patch.

Frozen production SHA-256:

- `world_engine/agency.py`: `0adcb833dce42d00c2964b7fdbde2dc550f1a8fb97b946e878cc70500b4f3590`
- `world_engine/simulation.py`: `ece612ce646b9123b8de8a5ed968ca35e682e142aedfe7b6f6d556c6fea78cd7`

## Correctness repair: EL-003

A real `advance_world → Simulation → Agency` regression reproduced an explicitly created plan executing while its NPC was alive but at zero HP. The pre-fix test recorded a completed step and domain effects. An existing plan is now deferred before discovery/execution while that NPC is incapacitated. Its pending step, attempt count, plan identity and resources remain unchanged. Recovery executes the remaining step once.

New coverage includes incapacity midway through a two-step plan, database reopen, repeated incapacitated days, same-boundary replay, a healthy peer, receipt/inventory/world-state checks, and exact requested world-time increments. Empty-plan completion, dead-NPC failure behavior, and existing explicit-character behavior remain compatible. This is **not** a claim that every character capability, job or death cleanup path now has universal incapacity handling.

## Measured optimization: EL-014

The diagnostic 256-blocked-NPC, 30-day synthetic profile took 31.955 seconds with `cProfile` enabled. It recorded 550,144 appraisal calls (21.600 seconds cumulative) and 1,458,313 SQLite `execute` calls. Planning-input signature computation and affordance discovery were much smaller costs. This identified redundant actor/event point lookups, not future-event queue maintenance, as the immediate hotspot in that workload.

`_appraise_event_db` remains the validating direct/public lookup path. Its unchanged appraisal body is shared through `_appraise_event_row_db`, which accepts already-loaded transaction-local rows from the scheduler. After a caller-supplied emitter runs, the remainder of that actor's batch returns to fresh lookups; a callback can change an actor's location or a later event's privacy. No cache survives the batch, actor, callback or time boundary.

Unchanged: permission/perception rules, event query bounds and cursor ordering, 100-event actor window, actor fairness, initial planning, early opportunity-driven retries, emotional/memory rules, MOP execution, world clock, public Actions and save schema. No new dependency, event queue or persistent cache was introduced.

An independent AST comparison against HEAD confirmed that the public actor/event lookup-validation prefix and the extracted appraisal body are structurally unchanged (ignoring line locations). That check supports the refactor's scope; behavior and callback tests remain necessary.

This removes duplicate reads, not the underlying actor-by-event inspection complexity. Dense events, many active appraisals, dynamic providers, organizations and aggregate LOD remain separate scale work.

## Qualification evidence

The outer workspace contains raw test and profiling receipts under `reviews/cpu_scalable_world_v1/`.

- Intermediate existing Agency/activation/fairness gate: 36 passed in 50.73 seconds (`agency_intermediate.xml`).
- Broader cascade/save/contract gate: 51 passed plus 8 subtests in 123.67 seconds (`cascade_save_contract_suite.xml`). Modules: existing stress, persistence, playtest, release lifecycle, ChatGPT handoff and Simulation suites. Includes configured week/month chunk-invariance, concurrency, multiple saves/characters and generated-campaign reopen tests.
- Final Agency gate independently rerun by the primary agent: **55 passed in 69.68 seconds** (`agency_final.xml`). Includes 15 new appraisal-prefetch tests and 4 new incapacity tests, plus existing Agency/activation/fairness coverage.
- Final distinct total across the Agency and broader gates: **106 tests plus 8 subtests passed**, zero failures/errors/skips. The intermediate gate is superseded, not added. Python compilation and `git diff --check` passed.

Final JUnit SHA-256: `agency_final.xml` = `22f96de13afea6c819d6f4d4205dc6639780d389b178e1fc4163ffb841ed3304`; `cascade_save_contract_suite.xml` = `4e4a6f2396d3b02c6710812d3e4ab25542b4e7cbc7afb2babef4f5d8a0717154`.

### Matched frozen-source experiment

The test-only profiler can restore the redundant point reads through a legacy lookup adapter without reverting production source. Both variants use the same fixture, current source, interpreter and profiler hash. Profiling is enabled in both; these are single-run diagnostic timings, not latency guarantees or an unprofiled speed benchmark.

| Measurement | Legacy lookup adapter | Prefetched production path |
|---|---:|---:|
| Synthetic blocked-goal NPCs / elapsed game days | 256 / 30 | 256 / 30 |
| Profiled elapsed seconds | 31.2355 | 16.2734 |
| SQLite execute calls | 1,458,313 | 358,025 |
| Actor-boundary visits | 7,680 | 7,680 |
| Plan attempts / deferred attempts | 1,792 / 5,888 | 1,792 / 5,888 |
| Blocked diagnostic events | 1,792 | 1,792 |
| Integrity / foreign-key errors | ok / 0 | ok / 0 |

Elapsed reduction: **47.90%** for this fixture. Exactly **1,100,288** duplicate point queries were removed (`2 × 550,144` candidates). Both normalized canonical-state hashes are `61165808ba4515a4c5bf46a2014fdfe50e168e41d2025819ce9c532571ce05ed`; all simulation tallies agree. The fingerprint covers campaign time/revision/weather, actor cursors/state, goals/plans, emotions/memories and event payload/visibility/causality fields; it excludes host timestamps and is not an all-database byte identity claim. Non-Agency domain activity is zero in this synthetic profile. Positive appraisal/memory effects are separately covered by savepoint-based parity tests and the existing full-stack fixtures.

Receipts: `scheduler_profile/matched_legacy_256x30.json` and `scheduler_profile/matched_prefetched_256x30.json`; reproducible harness: `scheduler_profile/profile_agency_scheduler.py`. Runtime: Windows 11, Python 3.13.15, SQLite 3.50.4. Exact runtime/source/profiler hashes are embedded in both receipts. No broader throughput or population-capacity claim follows from this comparison.

These are deterministic disposable test scenarios, not a free-form LLM playthrough. Week/month configured cascades are not proof that autonomous organizations, funded employment and all civilization layers have been implemented.

## Process assurance and limits

Sol implemented the incapacity repair; the primary agent inspected it. The primary agent implemented row reuse; an independent Sol reviewer authored the privacy, mutation and query-count gates. Terra reviewed reusable project sources, with its inability to inspect local source explicitly corrected by primary-agent source checks. Existing graph metadata was navigation only, not authority for newly edited lines.

Gauntlet process operations applied: refresh current source/tool paths; derive costs from raw profiles; boundary file ownership and semantic invariants; self preregister privacy/cursor/callback refuters; out-of-band retain runtime and live-release gaps. The external Bastion Hermes/FOIL attempt did **not** complete: `task-92edc56a1bea46a4`, `WORKER_NOT_COMPLETED`, `WORKER_PROTOCOL_VIOLATION`. No canonical approval/release was claimed.

Not performed: a new full 1,011-test source run for this later slice, packaged clean-extraction tests, live ChatGPT/ngrok, Windows GUI interaction, player-save migration, LOD implementation, ten-million-person stress qualification or a new distributable. The prior Phase 1 full suite remains evidence for that earlier source only.

SQLite 3.50.4 remains installed. Its upstream WAL-reset advisory is a release runtime qualification item (see the research review); no database corruption was reproduced and no system binary was changed.
