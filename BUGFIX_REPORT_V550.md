# World Engine 5.5.0 — Spatial Hardening Report

## Defects prevented or fixed

The build/review pass found and closed these integration defects before release:

1. The first Desktop projection placed WESPACE at the wrong JSON path, causing
   the Companion to fall back to its legacy decorative node map. The contract is
   now exactly world_map.spatial.regional plus selected_local, with an
   end-to-end regression.
2. The first projection omitted scale, extent, generator versions, and digest
   provenance despite the UI contract promising them. They are now projected
   and displayed.
3. Canonical packs originally populated only spatial tables, leaving legacy
   movement coordinates and links random. Canonical place coordinates, names,
   descriptions, regions, terrain biomes, climates, routes, distances, and
   crossings now reconcile into the runtime payload before atomic promotion.
4. Corrupt terrain neighbor, downhill, raster-cell, river, or feature references
   could validate and later crash rendering. Every topology reference is now
   bounded and neighbor relationships must be reciprocal.
5. Forged road-cell lists could jump between non-neighboring terrain cells and
   bypass intervening water. Every route must now be a continuous terrain path.
6. A spatial place could be moved onto water or claim a biome different from its
   terrain cell. Both are now rejected.
7. Crossing roads could carry misleading quality/transport labels. Bridge,
   ferry, mixed, and ordinary-road semantics are now derived exactly.
8. A canonical edge longer than the public 30-day action limit could become
   permanently untraversable. Such packs must now provide intermediate places;
   individual edges over 720 elapsed hours fail validation.
9. Local physical scale and regional-to-local terrain linkage were previously
   implicit. Local maps now declare 10 m/unit and sample their parent regional
   terrain window.
10. The inherited v5.4 clean-extract packager could query the absent Git
    inventory before its intended ancestry failure. It now checks source
    ancestry first.
11. The inherited headless-life verifier rounded fractional route minutes to
    the nearest minute while the published action-time contract deliberately
    rounds up. It now uses ceil(travel_hours * 60), with an exact fractional
    route regression covering planned, applied, and elapsed time.

## Adversarial coverage

Regression tests cover non-finite numbers, digest forgery, bad cell bounds,
non-reciprocal topology, invalid raster dimensions, corrupt river references,
water settlements, biome mismatch, discontinuous roads, silent crossings,
misleading crossing labels, missing/invalid local scale, overlong routes,
canonical trust/provenance/coverage, rollback, database reopen, fog canaries,
SVG image isolation, legacy generator compatibility, and legacy Desktop/save
behavior.

## Remaining limitations, not represented as passed

- no bundled Forgotten Realms/Sword Coast data or art;
- no one-click canonical-pack importer;
- no farms/rural catchment tier or building interiors;
- no illustrated/painterly procedural cartography;
- no route-to-local-street bearing constraint;
- spatial_discoveries is reserved while projection continues to use the
  established campaign public_map visibility policy;
- no large-pack projection cache or large-world SLA;
- no live external tunnel, GPT Builder, Windows Service Control Manager,
  physical audio, or native image-generation verification in the automated
  package gate.
