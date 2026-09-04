# World Engine 5.5.2 — 4X Civilization Research Package Review

## Verdict

`WORLD_ENGINE_4X_CIVILIZATION_RESEARCH_PACKAGE_2026-09-04.zip` is a useful design and test brief, not code to merge. Its own manifest states that it did not inspect the World Engine 5.5 source tree, so its release-specific claims were treated as hypotheses and checked against this repository.

All seven declared research deliverables and the dependency smoke receipt were present. The strongest contribution is its test plan: conservation, replay, rollback, idempotency, save isolation, confidentiality, causal receipts, and long-horizon/chunk invariance are appropriate release gates.

## What the current engine already has

- WESPACE-1.0 authoritative regional atlases, terrain, routes, local settlement plans, discovery filtering, canonical serialization, and semantic hashes.
- Sparse population cohorts, households, labor, services, births, deaths, and migration.
- Economy markets, resources, extraction/production/logistics primitives.
- Politics projects, commitments, territorial control, claims, and treaties.
- Persistent actors, relationships, goals, incidents, quests, environment, saves, and player-safe projection.

The package's assumption that source was unavailable is obsolete for this checkout. It also omitted the already pinned `mapwright==0.27.1`; therefore “no dependency in the first slice” can only mean no additional dependency.

## What is not present

There are no persistent parcel, building-instance, road-lifecycle, organization, polity, faith, or technology tables. Culture is currently a population label, not an autonomous diffusion system. World Engine therefore does not yet simulate settlements expanding building-by-building or civilizations progressing like a complete 4X game.

Two spatial representations already exist: WESPACE regional/local geography and legacy mutable tactical grids. Adding a third spatial authority would be a design error. `promote_spatial_package_db()` atomically replaces an authored spatial package and must not be reused for incremental live construction because it deletes and recreates the campaign's atlas/local-map records.

## Correct integration path

1. Add an incremental WESPACE mutation contract with idempotency key, local-map delta, before/after semantic hashes, and immutable causal receipt.
2. Keep the canonical atlas immutable; allow constrained local overlays for generated/original worlds. Treat legacy grids as tactical L0 overlays, not competing geography.
3. Build one vertical housing slice: service pressure → political project → existing labor/material commitment → economy delivery → construction → building binding → local-map mutation → public event.
4. Gate it with insufficient-resource pause/resume, fault rollback, retry idempotency, save isolation, environment-damage cascade, visibility, unrelated-map preservation, and whole-vs-chunked equivalence.
5. Only then add autonomous parcels/roads/farms, organizations, polities, culture/faith/technology diffusion, and formal level-of-detail/history scheduling.

No new package was adopted in 5.5.2. Shapely requires explicit review of its GEOS LGPL boundary; NetworkX, SimPy, and Mesa would risk competing route or scheduler authorities; heavier GIS tools are better confined to offline import/analysis. The research smoke tests prove only that one Shapely operation and one NetworkX path executed in the research environment, not that either integrates safely here.

## Comparison boundary

RimWorld specializes in storyteller-driven colony simulation; Crusader Kings III in dynasties, succession, titles, culture, religion, and schemes; Dwarf Fortress in deep generated history, ecology, geology, bodies, and fortress production; Anno in city construction and production-chain logistics; Civilization in eras, technologies/civics, strategic expansion, and victory conditions. World Engine's present advantage is persistent tabletop narrative orchestration across rules, knowledge, characters, quests, economy, population, politics, environment, and maps. It is broader across those domains but materially shallower than each specialist at that game's defining simulation.

Primary references: [RimWorld](https://rimworldgame.com/), [Crusader Kings III](https://www.paradoxinteractive.com/games/crusader-kings-iii/about), [Dwarf Fortress](https://bay12games.com/dwarves/features.html), [Anno 1800](https://www.ubisoft.com/en-us/game/anno/1800), [Civilization VII changes](https://support.civilization.com/hc/en-us/articles/37373635171347-Civilization-VII-Changes-from-Civilization-VI).
