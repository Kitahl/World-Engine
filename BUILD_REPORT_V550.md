# World Engine 5.5.0 — Build Report

## Result

World Engine 5.5.0 adds the WESPACE-1.0 authoritative spatial foundation to
the existing game/save/ChatGPT workflow. A new original game now generates,
validates, promotes, saves, reloads, and displays one deterministic regional
atlas plus a linked local settlement plan for every generated settlement.

The implementation reuses the public API of the MIT-licensed
mapwright==0.27.1 package. World Engine supplies the persistence, validation,
canonical-authority boundary, visibility projection, travel integration, and
Companion contract.

## Built

- additive SQLite schema stage 26 for atlases, places, routes, local plans, and
  discovery records;
- regional terrain with coast, lakes, rivers, relief, biomes, named forests,
  ranges, islands, lakes, and seas;
- up to 20 generated simulation-backed settlement anchors in public New Game;
- terrain-routed road polylines, measured miles, 24-mile elapsed-day travel,
  and explicit bridge/ferry crossings;
- terrain-shaped 80×60 local settlement plans with a declared 10 m/unit scale,
  streets, wards, lots, gates, walls, coastline, and landmarks where generated;
- exact regional/local SVG projection under world_map.spatial, rendered by
  the Companion through an isolated image boundary;
- hash-pinned, provenance-complete canonical-pack import at the internal
  authoring seam; public arbitrary canonical bootstrap remains closed;
- exact dependency pins for Mapwright and NumPy;
- v5.5 GPT instructions, OpenAPI export, release verifier, packager, third-party
  notice, adversarial tests, and this report.

## Verification design

The release gate executes:

1. Python compilation and local-import provenance;
2. the complete tracked pytest suite in an isolated data root;
3. exact five-operation GPT Action allowlist and OpenAPI reference audit;
4. v5.5 identity, schema, dependency, spatial generation/promotion/reopen, and
   regional/local projection audits;
5. narrative release audit;
6. isolated 30-day headless life qualification;
7. byte/member/hash verification of the ZIP;
8. the same complete gate again from a clean extraction.

Final counts, archive size, SHA-256, commit, and any unverified boundaries are
recorded in the external WORLD_ENGINE_V550_HANDOFF.json, avoiding unverifiable
self-referential claims inside the ZIP.

## Honest boundary

This release is a deterministic cartographic and simulation-coordinate
foundation, not an included Sword Coast atlas. Canonical setting fidelity still
requires a separately authorized data pack. Local plans inherit parent
land/water shape, but regional road approaches are not survey-grade street
continuations. Farms, building interiors, arbitrary user GIS import, painterly
procedural art, and per-character discovery policies remain future layers.
