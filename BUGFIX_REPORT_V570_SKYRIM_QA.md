# World Engine 5.7.0 — Skyrim Live-QA Reconciliation

**Date:** 2026-09-07  
**Inputs:** `World Engine QA Report — Skyrim Campaign` and `World Engine 5.7.0 — Step-by-Step Live QA`  
**Scope:** Reconcile both reports against the current source, repair reproducible runtime defects, and separate defects from unimplemented setting-fidelity features.

## Outcome

The two reports substantially overlap. Five concrete runtime/integration defects were repaired: movement timestamp ordering, public market/service integration, dialogue infrastructure grounding, investigation results, and incomplete starting-character identity. Image receipt semantics were hardened so a stored generation reference can no longer imply that the backend inspected image pixels.

Two late full-suite failures were stale historical release-test expectations rather than production defects. They were corrected after direct audit: the current schema is 30, and the current public geography enum intentionally adds `custom` beyond the frozen v5.5 enum.

The reports also identify genuine product gaps that this bug-fix pass does not pretend to close: exact setting reconstruction from lore/maps, construction-backed physical buildings for every generated service, pixel-level image compliance inspection, and automatic migration of an already-created save's character identity.

## Finding disposition

| Finding | Disposition | Result |
| --- | --- | --- |
| `custom` normalizes to `original` | Compatibility behavior, not a P0 runtime defect | The current contract accepts `original`, `custom`, and `canonical`; all use procedural geography. Documentation now avoids promising exact published-map reconstruction. The naming remains a P2 clarity issue. |
| Skyrim geography/topology is generic | Confirmed capability gap | Not represented as fixed. Bootstrap setting entries do not yet carry authoritative coordinates, biomes, roads, services, or settlement layouts. |
| Solitude market not visible/usable | Fixed | Active, public, local economy markets now project into player scenes, settlement food capacity, dialogue grounding, and investigation results without exposing stock, prices, ownership, hidden services, or construction metadata. |
| No physical shop building | Confirmed expansion gap | No fake construction receipt is created. A service is not presented as a completed physical building unless the construction system proves it. |
| Character ancestry missing | Fixed for new campaigns | `player_ancestry` is accepted at bootstrap and persisted in the authoritative starting-character notes and World Bible; idempotent replay returns the same identity. Existing saves are not silently rewritten. |
| Dialogue denies a local market | Fixed | Local dialogue receives the same bounded public-infrastructure projection used by the scene. Epistemic facts remain a separate allowlist. |
| Investigation is a stub | Fixed | Investigation now returns a bounded, player-safe `discovery` derived from local public services and markets. |
| Arrival observation predates travel | Fixed | Automatic movement advances travel and source-side simulation before allocating the move revision and recording arrival observations. Failures roll clock, simulation, movement, events, and observations back atomically. |
| Weather contradicted prior snow | Not proven from supplied transcript | Current source prefers location-local environment state over campaign fallback. Existing local-weather regression checks remain enabled. Reproducing a historical contradiction requires the exact database and simulation timestamps. |
| Image status implies visual validation | Semantics fixed; pixel validation not implemented | Receipts now state `content_validation.status=not_performed`, reason `image_pixels_not_submitted_to_world_engine`, and `cue_compliance_certified=false`. |
| NPC/quest feel generic | Confirmed setting-fidelity limitation | This follows from the absent structured lore/geography import, not from save corruption. No exact Skyrim-authenticity claim is made. |
| No remote global admin QA view | Intentional public-boundary limitation | Player APIs remain actor/locality/knowledge scoped. A privileged global inspector was not added to the public action surface. |

## Verification evidence

- Consolidated bug-fix regression set: **63 passed**, one third-party deprecation warning.
- Release-critical feature set: **459 passed**, one third-party deprecation warning.
- Strict release verifier: identity, OpenAPI, runtime/schema policy, save lifecycle, critical features, context capacity, and process isolation all **passed**.
- Context capacity receipt: all authorized candidates fit the measured 60,000-character profile; determinism, exact accounting, and confidentiality checks passed.
- First complete repository run: **1,856 passed, 2 failed, 2 skipped, 52 subtests passed**. Both failures were stale historical-test assumptions; after correction, the exact failing pair passed **2/2**.

The first complete run is not described as a post-correction full-suite pass because only the exact two failures were rerun afterward. A guarded package qualification must rerun the complete suite from source and again from a cleanly extracted ZIP before a final release claim.

## Remaining boundaries

- Live Windows double-click and Service Control Manager behavior.
- Live ngrok, Cloudflare, and Tailscale connectivity.
- Physical audio output and complete `pywebview` graphical behavior.
- Native image generation and image-pixel inspection.
- Exact third-party setting reconstruction from authoritative, licensed, structured data.

