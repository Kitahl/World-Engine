# World Engine 5.5.0 — Spatial Cartography Contract

## Outcome

World Engine 5.5.0 replaces the procedural world's decorative location graph
with an optional authoritative, persisted, multiscale geography layer. New
ChatGPT-created original worlds opt into it by default. Existing campaigns and
direct callers of the legacy generator keep their existing behavior.

The v5.5 layer is responsible for:

- regional terrain, coast, lakes, rivers, climate-derived biomes, and relief;
- settlement placement on actual land cells;
- terrain-routed roads whose geometry determines distance and elapsed travel;
- explicit bridge or ferry metadata where routes cross river or water cells;
- a generated local plan for each generated settlement, regionally shaped by
  its parent terrain window and including streets,
  wards, lots, walls, gates, coastline, and landmarks where applicable;
- lossless database persistence, deterministic replay, provenance, and a
  player-safe map projection rendered from server-authoritative geometry.

## Reused engine

The implementation adapts the MIT-licensed `mapwright==0.27.1` project rather
than reimplementing its terrain and settlement algorithms. The package is
pinned because it is a pre-1.0 API. NumPy is pinned with it so a saved world's
generator provenance is explicit.

The adopted public surfaces are:

- `RegionalTerrainGenerator` and `WorldMapConfig` for seeded terrain;
- `RegionalRoadGenerator` for terrain-aware A* roads over a connected MST;
- `TerrainResult` and `Settlement` JSON contracts for lossless persistence;
- `SettlementGenerator` for nested local settlement plans;
- `RegionalSVGRenderer` and `SettlementSVGRenderer` for headless maps.

World Engine remains authoritative. Mapwright proposes deterministic geometry;
World Engine validates it, derives travel time, records crossings and source
versions, promotes everything inside the existing authoring transaction, and
filters the result before it reaches a player.

## Coordinate and time contract

Every generated atlas declares:

- width and height in generator units;
- the real-world width in miles;
- miles per generator unit;
- north-up axes and World Engine's declared 10-metres-per-local-unit scale;
- the exact Mapwright, NumPy, World Engine, seed, and configuration versions.

Route distance is the sum of its stored polyline segments multiplied by the
atlas scale. It is never inferred from the straight-line separation of its
endpoints. Elapsed travel time is derived from a declared daily travel pace:

`travel_hours = route_miles / pace_miles_per_day * 24`

This includes the normal overnight/rest portion of overland travel and avoids
the old "random hours unrelated to map distance" defect. The exact derived
value is written to both the spatial route and its legacy `location_links` row
in the same transaction, so existing movement and action-time code uses the
new authoritative result without a parallel travel system.

## World and local maps

The regional atlas and each settlement plan are linked scales of the same
saved world. Local land/water shape is sampled from an eight-unit parent
terrain window, preserving the regional coast orientation; road approaches
remain schematic rather than survey-grade street continuations:

```text
regional atlas
  ├─ terrain / coast / lakes / rivers / biomes
  ├─ settlement anchors
  └─ routed links
       └─ settlement local plan
            ├─ parent-shaped footprint / water edge / wall / gates
            ├─ wards / streets / lots
            └─ landmark
```

The Companion receives image-safe SVG data URLs rendered from the persisted
geometry. It never uses `innerHTML`, never invents missing geography, and keeps
the old node view only as a compatibility fallback for campaigns without a
v5.5 atlas.

## Confidentiality

Physical terrain may be public, but locations, routes, labels, and local plans
are projected only for locations already visible under World Engine's existing
current-location / `public_map` rules. A route is included only when both of its
endpoints are visible. A local plan is returned only for the current visible
settlement. Hidden identifiers and endpoint counts are not sent as placeholders.

## Canonical settings and Sword Coast

World Engine deliberately does **not** bundle an unofficial Sword Coast map,
scraped Forgotten Realms coordinates, or the user's reference artwork. No
permissively licensed, redistribution-safe canonical geography pack was found,
and the D&D SRD does not grant Forgotten Realms setting rights.

The spatial contract distinguishes:

- `original`: generated geography owned by the campaign; and
- `canonical_import`: a bounded, versioned, hash-pinned pack supplied by an
  authorized user or publisher.

Canonical mode fails closed when a complete trusted pack and its declared
source/rights metadata are absent. A raster picture or an elevation hint may be
used to inspire or shape a new original world, but must not be labelled a
faithful canonical import.

## Compatibility invariants

1. Schema stage 26 is additive; old locations, links, scenes, maps, saves, and
   campaigns are not rewritten.
2. Legacy `ProceduralWorldGenerator.generate(...)` output remains unchanged
   unless the explicit spatial build option is supplied.
3. Existing `world_map.locations`, `world_map.links`, and
   `current_location_id` remain available to old clients.
4. Spatial rows are installed and removed with their campaign through foreign
   keys and participate in authoring dry-run and promotion transactions.
5. A missing Mapwright dependency fails setup clearly; it does not silently
   invent a decorative map while claiming authoritative geography.
6. Generator package versions and semantic hashes are saved with every atlas.

## Truthful release boundary

Version 5.5.0 can claim deterministic, persisted, original-world regional
cartography and settlement plans after its executable gates pass. It must not
claim official Sword Coast accuracy, generic GIS import, cross-version
Mapwright identity, or complete physical simulation of every bridge, pass,
farm, building interior, and ecosystem. Those are later data packs and
simulation layers built on the stage-26 coordinate contract.
