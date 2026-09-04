# World Engine 5.5.2 — Scheduler and Qualification Bugfix Report

## Fixed: bounded scheduler starvation

The agency and environment kernels imposed deliberate per-boundary work caps, but selected a fixed alphabetic prefix every time. In a 270-NPC campaign, 14 actors never received an agency step and 70 never received an environment target after two simulated days. This was permanent starvation, not load shedding.

Agency selection now prioritizes actors with no previous step and then the oldest `last_step_world_time`. Environment selection and ambient-weather processing use a deterministic circular actor window at each hourly or daily boundary. The original agency cap and 200-actor per-location/per-kind environment cap remain, avoid wall-clock cursors, and converge under whole-horizon and chunked advancement. Previously materialized actor targets outside the current window are not reprocessed.

Regression coverage first materializes all 270 actor targets and then proves that later hourly weather boundaries process exactly 200, while consecutive windows cover all actors. It also proves bounded work, eventual environment damage coverage, pre-Unix calendar support, durable state equivalence, and clean SQLite integrity/foreign keys.

## Fixed: false-negative generated-quest qualification

A guard-seed headless test failed three identical runs because the qualification driver independently selected the first local NPC and the first outgoing road. With two quests, those belonged to different quests. The runtime correctly completed the contact objective and correctly left the unrelated arrival objective active.

The driver now selects a coherent contact and destination from one quest, checks the display objectives against executable runtime bindings, routes with the engine's authoritative pathfinder, and requires that exact quest to complete. The product quest runtime did not need a bypass or weakened assertion.

## Fixed: false-negative weather-worker qualification

The package seed refreshed persisted weather during a long rest but retained the same weather condition. The qualification incorrectly treated the `environment_weather` tally as an execution counter; it is a count of condition changes and may correctly be zero. The gate now compares persisted `generated_world_time` values before and after the eight-hour rest, proving that a canonical six-hour weather refresh occurred without requiring a random condition transition.

## Not misclassified as fixed

One generated starter quest required about 426 travel hours (17.76 days). It was reachable and executed correctly, but it is a design-quality risk for starter-quest locality. This patch records that risk; it does not falsify route scale or silently shorten travel.

The final packaged handoff is authoritative for complete source-tree and clean-extraction gate counts. Live Windows double-click, service/tunnel connectivity, private GPT Builder configuration, physical audio, and complete graphical `pywebview` behavior remain external boundaries.
