# Major 06 — Exploration, Geography, Interiors, and Travel

Source implementation note, 2026-09-15. This is not a claim that the complete
exploration system or every related checklist row is finished.

## Implemented in this slice

- 'spatial.preview_actor_travel' continues to use the canonical actor-scoped
  route selected by the movement engine. Its total travel time, turn-time
  eligibility, hop count, and arrival estimate therefore describe the same
  journey that movement would attempt.
- Itinerary detail is now actor-safe. A location is known only when it is the
  actor's current location or has an explicit 'spatial_discoveries' row, which
  is the same knowledge relation used by action references and spatial-map
  projection. If either endpoint of a selected leg is unknown, the complete
  identifying leg is omitted, including route ids, road metadata, and crossing
  data. The projection reports only that route detail is partially
  undiscovered; it does not create placeholder identities or report hidden-leg
  counts.
- Travel distance is reported only when every selected canonical leg has a
  finite non-negative stored 'distance_miles', or is a validated zero-time
  constructed-interior connection. If any leg is unmeasured, 'distance_miles'
  is 'null' with an explicit reason. No distance is inferred from travel time,
  coordinates, road quality, or setting assumptions.
- Returned itinerary work is bounded to 64 legs and crossing detail remains
  bounded. Longer canonical journeys retain their canonical aggregate
  time/hops, but detailed path and distance are marked incomplete.
- Existing constructed interiors are reused. This slice does not create
  locations, rooms, layouts, links, or a second navigation model. Existing
  actor access checks still decide whether a route may enter private space.
- The public caller chain is '/api/turn' -> 'TurnRouter.resolve_turn' ->
  '_execute_capability(space.route)' -> 'spatial.preview_actor_travel'.
  Ordinary public turn modes preserve the preview at 'steps[].result'.
  Narrative enforce mode intentionally omits raw top-level steps and exposes
  only its bounded authoritative-result projection rather than rebuilding a
  different itinerary.
- The adjacent public context projection now applies the same actor-knowledge
  rule to 'world_graph.neighbors', 'route_to_destination', and 'lod_tiers'.
  Current and explicitly discovered locations remain known, and the bounded
  exits already permitted by the player-scene projection remain directly
  usable. Access-only hidden roads, raw intermediate route ids, and
  undiscovered LOD location identities are no longer reintroduced beside the
  redacted preview. Privileged/GM context retains its existing full graph.

## Checklist effect

- Rows 17 and 78: existing persistent constructed interiors remain the
  authority. This slice only recognizes their canonical zero-distance
  connection during preview; it does not broaden furnishing or room-editing
  operations.
- Row 22: preview distance/time/arrival consistency is stronger where authored
  route measurements exist. The row remains partial because legacy/unmeasured
  links and broader terrain movement are not synthesized.
- Rows 15, 16, and 18–21 are not completed here. Pace/load/fatigue, movement
  modes, road/trail/cross-country rules, lost/scout/shortcut/retreat,
  mounts/vehicles/boats, and border/toll/barrier mechanics remain separate
  work.
- Row 84 wildlife observation is existing work and was not replaced.
- Rows 155–157 remain broader presentation/story/image/return-news
  qualification work; this backend seam does not claim them.

## Deliberately outside scope

- No panorama, graphics, map rendering, generic cave/tunnel generator, or new
  multi-room interior engine.
- No setting-specific geography, distances, travel cosmetics, or content.
- No changes to central action registration, routing, authoring, or rules
  contracts.
- No claim that an undiscovered/private location becomes known merely because
  it lies on the canonical graph route.

## Root integration and verification seams

The preview fields are additive, so this slice requires no central router or
registry writer. The shared 'engine.get_world_context' graph projection was
updated only at its actor-scoped boundary; its privileged projection and
central dispatch contract are unchanged. Central contract/version
documentation can advertise the additive fields when the owning integration
chooses to do so.

Deferred projection seam: 'space.route' is a legacy capability rather than a
registered public-action provider, so narrative enforce mode currently applies
the legacy 2,600-character result bound. Its sorted bounded projection keeps
the distance fields that precede a large 'legs' value, but a long disclosed
itinerary can truncate before the later 'route_detail' field. Ordinary public
turn modes retain the complete step result, and the truncation cannot restore
redacted hidden legs. A future narrative/public-projection owner may add a
compact travel-summary projection; this slice does not change that contract.

## Focused qualification

`tests/test_major_02_06_completion.py` exercises `space.route` through the real
public turn resolver on a fresh temporary SQLite database. Its measured route
has an explicitly discovered destination but an undiscovered intermediate. The
regression proves canonical aggregate time, hop count, and authored distance
remain intact; the public path and legs omit the hidden identity; the safe
partial-detail marker survives; actor-scoped `world_graph` and LOD do not
reintroduce hidden or over-bound exit identities; a scene-visible direct exit
remains usable; and a selected route containing an unmeasured leg returns null
distance with the explicit unavailable reason.

Commands run on 2026-09-15:

- `python -m pytest -q tests/test_major_02_06_completion.py` -> `3 passed in 23.82s`.
- `python -m pytest -q tests/test_player_business.py tests/test_player_farming.py tests/test_public_route_visibility_review.py tests/test_action_references.py tests/test_major_02_06_completion.py` -> `27 passed in 129.86s`.

The first attempt produced `2 passed, 1 failed` because the disposable fixture's
default 14,000-character context budget legitimately omitted the entire
`world_graph` item. The test now requests the existing 60,000-character public
context allowance only for the graph-projection assertion; no production source
was changed in response to that harness failure.

Still unqualified here: private-interior access, constructed-interior exact-zero
distance, routes beyond the 64-leg detail bound, changed-route/time rollback,
companion exact-path following, narrative-enforce truncation, the full suite,
compile/lint, browser transport, live saves, and real MyGPT. Those omissions keep
checklist row 22 partial and do not broaden the feature claims above.
