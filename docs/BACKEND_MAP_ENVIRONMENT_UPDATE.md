# Backend, map, and environment improvements (post-5.7.0 source update)

## Scope and authority

This is an incremental, non-graphics update to the existing Python engine.
The qualified 5.7.0 ZIP is retained. STARTUP HOTFIX1 is a separate narrow full
archive containing only the bootstrap import repair, not these performance and
map changes. This document does not certify a new complete release artifact.

Keep existing saved worlds, named people, authoritative inventories, canonical
map coordinates, API schemas, logical time, and provider transaction boundaries.
No Blender, voxels, renderer, new public endpoints, native dependencies, seed-only
save rewrite, or camera-driven suspension of the simulation is introduced.

## Implemented seams

| Consumer | Reused producer | Delta and invariant |
| --- | --- | --- |
| LOD location context | Existing ordered location links and Dijkstra routing | One request-local single-source traversal replaces a traversal/query per destination. Existing tie order, distance, hops, and list order are retained. Single-route public calls remain unchanged. |
| Environment boundary | Existing keyed RNG and climate rows | Reuse campaign seed within a step, decoded climate state, resolved season, and prior weather. No cross-request cache. Preserve keyed inputs, chronological boundaries, and effect re-fetches that allow same-boundary cascades. |
| Spatial promotion | Existing WESPACE validation and authoritative locations | Reject inconsistent place/local-map identity before replacing an atlas; normalize the producer's final original-world regions into its spatial package and recompute its digest. Canonical geography is not regenerated. |
| Developer profiling | Python stdlib timing, SQLite tracing, tracemalloc; existing backend operations | Disposable route, environment-boundary, and map-validation fixtures. No player data, network, or gameplay API changes. |

SQLite's authoritative state remains the source of truth. Request-local route
and weather reuse cannot survive into a later transaction or another campaign.
Old saved maps are not rewritten merely by opening a save.

## Profiling and performance budgets

Run from the package's private Python environment:

```powershell
.\.venv\Scripts\python.exe scripts/profile_backend.py --scenario all --scales 8 32 --samples 7 --output backend-profile.json
```

Use a new output name for every run; receipts are not silently overwritten.
The tool records source hashes and rejects measurements spanning source edits.
`--max-p95-ms`, `--max-peak-bytes`, and `--max-sql` optionally enforce explicit
budgets with a nonzero exit status on failure. No supplied budget means
`unconfigured`, not an automatic performance certification.

Latency percentiles are nearest-rank, warm microbenchmark observations, excluding
fixture creation and SQL/memory instrumentation. The instrumented repeat starts
from the same database savepoint and records Python-traced peak allocations and
SQL trace callback counts separately. SQL values are not retained. Python heap
measurements exclude native SQLite/NumPy allocations; they are not process RSS.
Small sample p95/p99 figures are descriptive, not production-tail guarantees.
These are not whole-turn latency, network, LLM-writing-quality, or million-NPC
benchmarks. Environment measurements cover one boundary, not all simulation
systems or long-horizon throughput.

## Verification required for these changes

- Differential route results against the pre-existing single-route implementation:
  directed edges, zero costs, ties, disconnected nodes, repeated updates, and
  campaign isolation. Query-count bounds plus measured baseline/new latency.
- Differential environment state/events and keyed randomness, custom seasons,
  prior weather, active hazards, seed changes, and split-vs-whole logical time.
- Map identity mismatch rejection, existing-atlas preservation, canonical and
  original worlds, legacy schemas, and original producer/digest consistency.
- Profiler rollback, no retained private SQL values, non-finite input rejection,
  honest unconfigured budgets, failure exit codes, and no receipt overwrite.
- Cold bootstrap under `python -I -S`, with runtime imports explicitly blocked,
  plus ordinary engine export and private SQLite compatibility.

The final qualification receipt/report should state selected tests, failures,
skips, and measurement scope. A focused source pass must not be described as a
fresh full-suite or clean-extracted release pass.

## Deferred proposals and why

General dirty-set scheduling needs subsystem-specific causal dependencies and
proof that skipped work cannot affect economy, hazards, or quests. Existing
hourly/daily scheduling is retained; this update removes redundant lookups, not
authoritative evolution. Generic cross-request caches need explicit invalidation
and visibility keys; request-local reuse avoids that new failure surface.

Population cohorts and bounded materialization already exist. Reversible
individual-to-cohort transitions are not called lossless without retaining the
individual state necessary to reconstruct them. This update does not add such
transitions or change population semantics.

Reference-driven setting reconstruction continues to use the existing canonical
pack/import boundary: research provenance, coordinates, scales, and routes must
be explicit and validated. Original procedural generation cannot establish
canonical Sword Coast facts, and no network research or untrusted code runs
automatically when a player opens a world. Future research tooling must produce
reviewable data packages before they become authoritative state.
