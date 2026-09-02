# World Engine 5.2.0 action-time and Session-shell report

## Scope

This release closes two product-level gaps: player actions previously lacked one standardized elapsed-time policy across capabilities, and the Companion exposed gameplay as a collection of modes rather than one coherent Session.

## Corrections and boundaries

| Finding | Correction | Boundary |
| --- | --- | --- |
| Models could not express reasonable duration while the server retained authority. | An optional integer `estimated_minutes` is accepted only within the published server range; omission uses the baseline. | The model cannot forge policy, simulation flags, route facts, rest duration, or aggregate limits. |
| Travel duration could diverge from world geography. | Route time is derived from canonical `location_links.travel_hours`, including one-intent multi-hop paths and replanning from actual state after skipped branches. | Unreachable routes and out-of-band estimates reject before mutation. |
| Separate action and time commits create a crash window. | Pending checkpoints and a public recovery receipt preserve partial/unknown state and block automatic replay. | Operator reconciliation is required; the engine never guesses whether an interrupted charge should be repeated. |
| Timing could be double-counted across capability kernels and the router. | Automatic actions are router-charged; explicit waits and rest are kernel-owned; a ledger mismatch fails closed. | Combat keeps its own round clock; read-only actions take zero world time. |
| Mode navigation fragmented the play experience. | `session-feed` is the central default; Map, Character, Journal, Settings, and Forge are overlays. | Dialogue and Combat are contextual Session content, not navigation. Projection schema remains `WE-DESKTOP-5.1.0`. |
| A UI redesign could accidentally widen trusted capabilities. | Release checks pin the `connection_setup` bridge method and the existing bridge/security test files. | The bridge remains explicit and allowlisted; no arbitrary dispatch, hidden state, credentials, or direct mutation are exposed. |
| Character, dialogue, and combat were presented as persistent navigation rather than play context. | Session is the default center, the character sheet is on demand, and combat is rendered inline from authoritative state. | The Companion mirrors accepted presentations; it does not pretend to be a local LLM chat client. |
| The old map exposed projected places as bare nodes. | A seeded local canvas adds original decorative terrain beneath the known-only SVG labels and links. | Decorative contours never become rivers, roads, borders, biomes, or other canonical facts. |
| Ambience was a weak always-visible control and weather objects were misread. | Settings now owns a gesture-gated procedural score with adaptive profiles and object/array weather handling. | Software can verify the Web Audio graph, not the user’s speaker, mixer, driver, or mute state. |
| The Action-schema copy button silently inherited a 12,000-character choice limit while the real schema exceeds 25 KB. | Setup copy now uses a closed one-megabyte canonical-schema path; a >20 KB executable canary prevents regression. | The broad arbitrary `copy_text(value)` Python bridge and any API-key copy surface were removed. |
| Settings and Forge controls could clip or misalign. | Shared dialog headers, viewport bounds, internal scrolling, responsive grids, and a sticky Forge gate footer were applied. | Complete assistive-technology coverage remains a separate manual boundary. |
| The Companion HTTP header still identified 5.1.1. | `WorldEngineCompanion/5.2.0`, FastAPI metadata, engine receipts, OpenAPI metadata, and visible product identity are aligned. | Stable protocol/schema versions retain their own prior identifiers where their contracts did not change. |

## Package acceptance

`scripts/release_verify_v520.py` reports exact missing and forbidden shell markers, validates the action-time contract and benchmark qualification keys, and checks required release evidence files. It intentionally does not claim that the full test suite ran. `scripts/package_v520.py` is the only final package path: it requires a clean worktree, performs source gates, builds the tracked full Windows ZIP, verifies archive membership, and repeats the gates from a clean extraction.

All final pass counts, commit identities, critical-file hashes, and ZIP hashes are **PENDING** that coordinated source/clean-extract run.
