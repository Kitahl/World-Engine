# CPU-scalable living-world research — integration review

Date: 2026-09-04. Current source: `46d44adfd4621c0cf701487ccbd99c3cd4e7e393` plus the preserved, uncommitted Emergent Life Phase 1 patch. Product baseline: 5.5.2; schema 26.

## Verdict

Adopt the report's hybrid-model direction and ownership constraints. Do **not** treat it as proof of CPU capacity, an instruction to replace the scheduler, or a reason to restart completed work. The next changes must preserve play/setup/save contracts and improve the existing implementation in measured, independently tested slices.

The supplied DOCX was fully text-extracted (384 blocks, 6,418 words), rendered to 21 pages, and visually spot-checked on pages 1, 14, and 17. Its SHA-256 is `ae861d0d07a5ef1311cec271e5702a2587e2cc45e1f7bce752ecc05e6e6bd68a`. The original was not modified. Extraction/render artifacts are under `reviews/cpu_scalable_world_v1/` in the outer workspace. This is a content/engineering review, not a page-by-page layout certification.

The attachment is design evidence, not execution authority. The current checkout and executable contracts take precedence over its older source snapshot. Selected load-bearing references were checked, not all 32 bibliography entries independently reproduced.

## Corrections to carry into implementation

| Report topic | Finding | Integration decision |
|---|---|---|
| Existing architecture | Correct direction: retain Python/SQLite, Simulation, Agency, MOP, and current domain owners. | Extend these owners. No parallel job ledger, wallet, world clock, population authority, or simulation framework. |
| Source currency | Report inspects `e226bdd...`; current HEAD is `46d44ad...` with additional Phase 1 work. | Rebase recommendations to current source. Schema stages 25/26 are already allocated. |
| NPC goal activation | Initial activation is already implemented and source-qualified; goal synthesis is not. | Keep the patch. The report's future auto-plan phase is partly complete, not a new rewrite task. |
| 256 active actors | `MAX_ACTIVE_ACTORS` limits the fair actor-service window at each daily Agency boundary. More actors can persist and rotate through later boundaries. | Report eligible count, serviced count, overdue age, and latency separately. Never equate this number with population, OS threads, or simultaneous high-fidelity simulation. |
| Current scheduler | It skips to configured cadence/discontinuity boundaries and integrates between them. It does not have the proposed durable per-entity future-event queue. | Preserve useful existing skipping. Measure domain scans/planning/appraisal before choosing queue replacement. |
| Sleeping goals | Retry backoff limits plan attempts, but discovery/signatures may still cost reads before a deferral. | Investigate measured cost. An unconditional early return would break relevant-opportunity recovery; a cache needs a complete invalidation contract. |
| Ten-million-person world | Plausible as a *represented aggregate* design target, not demonstrated capacity here. Population magnitude alone does not define computational work. | No scale promise until workload, fidelity mix, event rate, memory, backlog and latency are measured. Ten million cohort members are not ten million individually acting NPCs. |
| Exactness across levels | Money, people, ownership, identity and causal receipts need exact reconciliation. Stochastic individual versus aggregate histories need an explicitly defined comparison model. | Do not demand identical microhistories from different stochastic models or claim deterministic promotion proves statistical equivalence. |
| Population materialization | Named people may already be included inside cohort totals. | First declare embedded versus exclusive accounting in the existing Population owner. Materializing identity must not create a person or debit an embedded person twice. |
| Emergent outcomes | Correct not to require every seed to produce a war, guild, heir or growth. | Also require controlled positive tests that cause each supported feature through real decisions; “if it happens, it is valid” alone is vacuous. |
| Implementation order | Queue-first is a proposal, not a measured dependency of all remaining features. | Add profiling and scheduler correctness gates now; retain elapsed activity/funded work as the next gameplay slice. Introduce durable wakeups narrowly when justified. |

## Historical benchmark: reproduced numbers, limited conclusion

The checked-in `benchmarks/WORLD_ENGINE_V511_PATCH1_HEADLESS_HORIZON_10Y.json` records commit `84478a7...`, three locations, two factions, and one NPC per faction. Its elapsed time is 549.836 seconds; year 1 is 36.649 seconds and year 10 is 72.676 seconds. Database size grows from 3,379,200 to 60,841,984 bytes, and the final event count is 48,753. These are historical file contents, **not a fresh run of this source**.

The report correctly rejects using that fixture as evidence of autonomous civilization throughput. Its zero Agency plan steps, migrations, shipments and political-project advances do not exercise the proposed coupled living-world workload. The increasing time/storage suggests investigation, but does not by itself identify the bottleneck. No new ten-year playthrough was launched for this review.

## Reuse decisions

1. **Use the current engine and Python standard library first.** `heapq` supports a min-priority queue and explicit tie-breakers. If a new due queue is needed, use stable ordering and a deliberate cancellation/rebuild policy, not a custom calendar queue justified only by asymptotic claims. Current Simulation constructs a sorted boundary timeline; the existing `heapq` use in its travel search is not a durable event queue. [Python documentation](https://docs.python.org/3/library/heapq.html)
2. **Keep SQLite's existing transaction ownership.** Match indexes to actual predicates/order and inspect query plans on representative data; adding indexes or caches is not automatically a speedup. [SQLite query planning](https://www.sqlite.org/queryplanner.html)
3. **SimPy is a reference/prototype option, not a production replacement.** Its generator-based discrete-event model can help build a small independent oracle if needed. Do not wrap every World Engine entity in a second framework. No SimPy dependency was added. [SimPy overview](https://simpy.readthedocs.io/en/latest/)
4. **Mesa/Mesa-Frames are potential isolated comparison tools.** Their Apache-2.0 projects do not establish a matched speedup for this engine's transactions, permissions and workload. A dependency requires an installed, representative benchmark and license/version review first. [Mesa](https://github.com/mesa/mesa), [Mesa-Frames](https://github.com/mesa/mesa-frames)
5. **Reuse architectural concepts without overstating equivalence.** Influence–Reaction distinguishes attempted actions from environment-determined outcomes. That supports the separation of Agency proposals from authorized domain mutation, but World Engine's ordered MOP commits are not automatically an implementation of simultaneous influence resolution. [Ferber and Müller, 1996](https://cdn.aaai.org/ICMAS/1996/ICMAS96-009.pdf)
6. MATSim/GAMA are research references here, not imported runtimes. Any later code reuse needs exact artifact/version/license compatibility review; conceptual similarity is not permission to paste an unrelated project's implementation.

No new framework, binary, service, or external model provider was installed. The user's requested Sol/Terra models were used for independent review; no OpenRouter route was used.

## Additional runtime finding: SQLite qualification

The current project interpreter reports Python 3.13.15 and SQLite 3.50.4. `WorldEngine._db()` enables WAL; writes use `BEGIN IMMEDIATE` in `_write_db()`. Serialization of writes does not establish that every possible checkpoint on every connection is serialized.

SQLite documents a rare WAL-reset race affecting older builds when separate connections attempt write/checkpoint activity at the same instant; fixes include 3.50.7 and 3.51.3 or later. This is an upstream runtime exposure, **not a reproduced World Engine corruption incident**. Qualify a patched runtime before expanding concurrent readers/checkpointing or publishing the next release. Do not silently replace system SQLite/Python or copy a random DLL. Preserve one deliberate write owner and test backup/reopen/concurrent access with the packaged runtime. [SQLite WAL documentation, section 11](https://www.sqlite.org/wal.html#walresetbug)

## Corrected delivery sequence

### A. Current source qualification and measurements

- Preserve the completed initial-goal activation patch and existing save/Action surface.
- Reproduce/fix the inherited zero-HP existing-plan case (EL-003), including later recovery. Correctness comes before servicing more actors faster.
- Profile deterministic disposable week/month workloads: idle actors, blocked goals, active plans, unrelated event volume, and changing relevant opportunities.
- Record source hashes, Python/SQLite versions, exact fixture counts, elapsed time, SQL/operation counts, actor service backlog, durable state checks and domain-action counts. Separate profiling overhead from ordinary timing. A passing tiny profile is not a full-world performance claim.

### B. Elapsed activity and funded paid work

Continue the existing domain contract: jobs/reservations in NPC Life; balances/transfers in Economy; authorization/receipts in MOP; route distance and arrival in movement; one campaign clock. Reserve real actor time, prevent simultaneous full-time activities, and settle only elapsed eligible work. Handle death/release/insolvency idempotently. Do not invent a full organization subsystem just to pay one worker.

### C. Narrow durable wakeups if measurements justify them

Start with an actual pending activity or a demonstrated expensive sleeper. Persist due time and identity under its owning domain. Integrate it with the existing Simulation chronology before replacing unrelated schedules. Required gates: campaign isolation; stable equal-time order; cancellation/stale generation handling; no duplicate wakeups after reopen; bounded catch-up; urgent-event fairness; exact whole-versus-chunked outcomes where the model promises them. Never skip relevant new opportunities merely because a retry date lies in the future.

### D. Organizations, population/LOD, spatial projects and institutions

Retain the main plan's owners and prerequisites. Organization formation needs real authority/resources/members; property and jobs stay in existing domains. Reconcile named/cohort people and migration exactly before adding promotion/demotion. Existing meaningful identities and history survive demotion. Physical growth needs incremental WESPACE updates backed by materials/labor/authorization, not regenerated maps.

Implement each domain's invalidation contract before caching its derived data. Player-facing interruptions and context remain perception-scoped; a private threat cannot leak just because an otherwise unexplained interruption occurs. Aggregate ecology and cultural diffusion require explicit assumptions and sensitivity tests, not labels borrowed from research.

### E. Scale and release gates

Use increasing *workloads*, not only population totals: actor/goal counts, active fraction, settlement/cohort/wildlife-patch counts, routes, event fan-out and retained history. Include dense/local contention and same-time event bursts. Measure p50/p95 time, memory, database/WAL growth, overdue work and correctness, with hardware/runtime recorded. No fixed speed target becomes a claimed result until measured.

Preserve the release gates for clean extraction, real startup, multiple worlds/characters, save/resume, exact GPT schema/instruction compatibility and safe player projections. A new ZIP is not implied by this research review or one source patch.

## Bastion Hermes / FOIL evidence boundary

The installed helper's diagnostic passed for `The-Gauntlet-Bastion` at `e338a2d...`, with the pinned Hermes vendor matched. The configured route was `openai-codex` / `gpt-5.6-sol`. A bounded explicit `/foil` ADAPTATION review was started through the governed helper as `task-92edc56a1bea46a4`.

The host returned `WORKER_NOT_COMPLETED`, error `WORKER_PROTOCOL_VIOLATION` (zero JSONL records), `release_eligible=false`. No `CLEARED` finalization or successful adaptation receipt exists for this attempt; the task was not released. This failure is not an approval and does not block local code/source testing. FOIL's evidence-gap method informed the review's separation of measured facts, conditional design claims and missing verifiers; no personal profile conclusions were inferred.

## Implemented follow-through

The selected Phase 1B slice is now source-qualified: zero-HP existing NPC plans defer and recover correctly, and transaction-local appraisal row reuse removes measured duplicate reads. Final independent gates passed **106 tests plus 8 subtests**, including 19 new cases and existing configured week/month, save, concurrency and GPT-contract coverage. No public Actions, schema or dependencies changed.

The matched synthetic 256-blocked-NPC month reduced profiled time from 31.235 to 16.273 seconds (47.9%), removed 1,100,288 point queries, and preserved checked canonical state, all simulation counters and database integrity. This is not a full-world capacity result. Exact hashes, receipts, test scope and remaining limits are in `docs/CPU_SCHEDULER_HARDENING_VERIFICATION.md`.

Continue with the existing elapsed-activity/funded-work contract next, gated by the corrected profiling, authority and conservation requirements. The full civilization roadmap, patched-runtime qualification and next release packaging remain open. Previous Phase 1 full-suite counts are not relabeled as fresh results for this later slice.
