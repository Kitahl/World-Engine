# World Engine 5.5.0

## Spatial cartography

- Added additive schema stage 26 and the `WESPACE-1.0` geography contract.
- Adapted the pinned MIT-licensed Mapwright 0.27.1 engine for deterministic
  terrain, coast, lakes, rivers, climate-derived biomes, relief, regional roads,
  and local settlement plans.
- New public ChatGPT bootstraps create an original spatial world by default.
  Direct legacy generator calls remain unchanged unless spatial generation is
  explicitly requested.
- Public New Game now permits up to 20 simulation-backed settlement anchors
  instead of the prior 8-anchor ceiling; the established safe default remains 6.
- Generated settlement positions now come from viable terrain cells rather than
  a straight artificial line.
- Generated links now preserve routed polylines and derive distance and elapsed
  travel time from a declared map scale and daily pace.
- River crossings are recorded as bridges. Water/lake crossings are recorded as
  ferries instead of being silently presented as normal roads.
- Regional terrain and each generated settlement plan are persisted with seed,
  configuration, generator/library versions, semantic hashes, and scale.
- Named seas, lakes, islands, mountain ranges, and forests are generated through
  Mapwright's feature generator and persisted with the atlas.
- Local settlement land/water shape is sampled from its parent regional terrain
  window rather than using an unrelated synthetic coast.
- The Companion displays authoritative regional and local maps through image-safe
  SVG data URLs and keeps the old decorative node view only for legacy campaigns.
- Player projection includes only known locations and routes whose endpoints are
  both known; the current settlement's local map is the only local plan exposed.

## Canonical-world safety

- Added a distinct canonical-import authority mode that fails closed without a
  complete, versioned, hash-pinned, rights-attested pack.
- Canonical packs reconcile names, descriptions, regions, coordinates, biomes,
  climates, routes, distances, and crossings into the legacy runtime.
- Hardened topology, land/biome anchors, route continuity, crossing labels,
  local scale, and the 720-hour public travel boundary against forged packs.
- No Sword Coast/Forgotten Realms artwork or community coordinate dataset is
  bundled. Original-world generation is never labelled as canonical accuracy.

## Packaging

- Pinned `mapwright==0.27.1` and `numpy==2.3.3` for replay provenance.
- Corrected the inherited v5.4 packager's gate order so extracted-package tests
  can verify a failed ancestry gate without requiring `.git` to exist.
- The v5.5 packager runs the complete tracked test and runtime gate in both the
  source checkout and clean extraction, recording both scopes in the handoff.
