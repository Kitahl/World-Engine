# Major 01: living-world simulation integration

Date: 2026-09-15. Status: the bounded environment activation seam is implemented
and qualified with disposable databases; broader living-world completion is not
claimed.

## Implemented bounded seam

The existing `SimulationKernel.advance_db()` remains the only world-time scheduler. No parallel engine, clock, resource ledger, or wildlife model was added.

A simulation reaction can already apply an `environment_effect`. Previously, `advance_db()` decided whether to create hourly environment boundaries only once, before processing the catch-up timeline. If the campaign had no environmental work at call start, a chance event or reaction could create a hazard during a long advance but the new effect would not evolve until a later, separate advance. Its spread, actor/terrain damage, resource depletion, societal pressure, and downstream population observation were therefore delayed across an API-call boundary.

`world_engine/simulation.py` now rechecks the existing `EnvironmentKernel.has_activity_db()` after every fully settled timestamp and reaction cascade. On first mid-advance activation it enqueues the next canonical hour, never the already-processed hour. Each dynamically reached boundary can enqueue only its next hour. The existing heap, processed-boundary set, duplicate-kind guard, one-year advance limit, transaction, environment writer, event queue, economy-before-population ordering, and reaction caps remain authoritative.

Two non-sensitive counters are added to the existing simulation tally:

- `environment_dynamic_activations`: inactive-at-start environment schedules activated during this advance.
- `environment_dynamic_boundaries`: canonical hourly environment boundaries added to the current catch-up timeline.

No environment payload, actor secret, hidden target, or private cognition is added to telemetry.

## Conservation, determinism, and replay boundaries

- The patch schedules existing `EnvironmentKernel.step_db()` work; it does not directly mutate effects, resources, population, actors, or terrain.
- A new effect created exactly on an hour begins evolution at the next hour because the current timestamp has already settled.
- A boundary beyond the requested end is not enqueued and is handled by a later normal advance.
- Static environment schedules are not duplicated. Dynamically added timestamps are guarded against both prior processing and an existing environment entry.
- All consequences remain in the caller's serialized SQLite transaction and roll back with the enclosing action.
- Existing event/reaction depth and count caps, item/equipment drain caps, and maximum one-year advance bound are unchanged.

## Qualification evidence (2026-09-16)

`tests/test_major_system_base_connections.py` now proves the base scheduler seam:

- an environment effect created by a deterministic chance/reaction at 01:00 in
  an initially inactive campaign first evolves at the next canonical hour, 02:00;
- an effect created at the request horizon adds no out-of-horizon step and is
  processed by the next normal advance;
- an already-active environment keeps its static schedule and reports zero
  dynamic activations/boundaries.

The focused file passed `7 passed in 12.96s`. Existing simulation timeline and
scheduler-fairness coverage passed `30 passed in 85.43s` for
`tests/test_simulation.py tests/test_v552_scheduler_fairness.py`.

## Remaining verification cases

Do not treat these as passed until the implementation phase ends and they are run against frozen source:

1. Whole-interval and equivalent chunked advances converge on effect, resource,
   actor/terrain consequence, population-pressure, event, and telemetry state,
   excluding legitimate revision/host-time identity differences.
2. Replay through the existing public receipt boundary does not add a second
   environment activation or resource consequence.
3. A capped reaction cascade remains capped and cannot expand the scheduler
   beyond the one-year horizon.

## Exact remaining boundary

Root subsequently applied the same activation repair to initially dormant economy,
population, politics, employment, Agency, incidents and quests. Each activates
once and schedules only remaining canonical hourly/daily boundaries, preserving
existing priorities and initial dependency conditions. A newly formed civilization
also activates its existing exact-time owner. Counters `domain_dynamic_activations`
and `domain_dynamic_boundaries` record this work. Companion consent contracts now
participate in the existing employment-owner activity predicate.

The generalized repair needs deferred first-job/first-market/first-quest and
mid-advance polity regressions, including chunk equivalence and timing cost.
Polling dormant owners adds database reads whose performance is not measured.

This does not add ecology, autonomous wildlife, predator/prey behavior, migration
of animals, universal environment authoring, or claim that every living-world
subsystem can activate every other subsystem dynamically. Lifecycle initialization
and other exact-time owners retain their existing adapters and activation rules.

## Root wiring

None required. `SimulationKernel` already owns world-time advancement and already imports `EnvironmentKernel`; engine, registry, contracts, schemas, and public actions are unchanged.
