# Checklist base connections: implementation handoff

Active unfinished work: `docs/CONTINUATION_RELEASE_WORK_2026_09_15.md`
(unreleased contract 2.12 setup, paid freight, manual cultivation, shared shelter,
response budgets, acceptance-bound favors and unified discovery in progress).
The qualified mapped source baseline is the 539-test contract 2.10 run recorded
there; later changes still require qualification. Current ledger: 29 verified,
91 partial, 38 missing. Do not confuse this work with a release or the historical
2.9 baseline below.

Latest continuation: `docs/CHECKLIST_SHARED_REPAIR_BATCH_2026_09_15.md`
(`WE-ACTION-CONTRACT-2.9`, shared visibility, supply controls and mapped QA).
Prior automation/wildlife evidence is in `docs/CHECKLIST_AUTOMATION_HANDOFF_2026_09_14.md`.
The historical wave below remains evidence for its
own work, not a claim that later limitations were never addressed.

## Priority and scope

Work follows shared dependencies, not one bespoke implementation per checklist
line. Existing saves and domain kernels stay authoritative. A source test is
not a MyGPT browser qualification or a packaged-release claim.

1. Connect ordinary observation to existing local world records (row 8).
2. Connect recipe authoring, actual stations/tools, learned qualifications and
   inventory transforms (67–68; contributes to 43, 53, 58, 66, 133–134).
3. Connect completed buildings to those stations, storage and movement
   (73–78). Explicit open-air works must not become fake rooms.
4. Unify organization leadership across discovery, resource permissions and
   execution, then witness resources flowing into municipal construction and
   development (115–116, 121, 125–127).
5. Next, connect genuinely existing production, jobs and property lifecycle
   operations before introducing missing business/debt or party mechanics.

## Implemented source changes in this wave

- `player_discovery.py`: actor-local canonical observations reuse existing
  scene/access/object projections; no duplicate discovery entities needed.
  Hidden NPCs cannot exhaust the visible-NPC listing before filtering; bounded
  truncation is disclosed. Canonical IDs remain within the public 100-character
  limit even for maximum-length sources and authored-ID collisions.
- `player_crafting.py`: canonical station location, functional owned equipment,
  learned rule-object/proficiency qualification, conserved unbound ingredients.
- `authoring.py`: stations/skills no longer blanket-rejected; tool references,
  tool/input separation and finite recipe numeric values validated at authoring.
- `organizations.py` and `player_organizations.py`: shared resource-leader
  resolver. Player-founded associations use the currently occupied founder
  seat, not officer rank or the original founder's identity. Generic
  organizations retain highest-occupied-rank behavior.
- `construction.py` and `player_construction.py`: explicit open-air classification
  survives completion and reopen migration. Enclosed structures obtain canonical
  interiors; no second room/store system was added.
- The build/use test reproduced a concrete integration bug: completed workshop
  receipts stored the interior under `state.construction`, whereas crafting read
  only `state.building`. Crafting now reconciles both canonical bindings, rejects
  contradictory bindings, and honors both service and nested access restrictions.

## Known limits: do not paper over these

- Crafting uses deterministic authored recipes; quality/failure/waste and
  per-character recipe acquisition are not new mechanisms in this wave.
- The registered crafting receipt commits before router-owned time charging.
  Existing recovery receipts charge once after interruption. Do not claim that
  this is post-time qualification revalidation or an interruptible work session.
- Public construction of a facility does not itself qualify running a business.
- Civic donations do not grant sovereignty or administrative project selection.
- Existing combat core accepts multiple participants, but the public NPC-turn
  adapter and withdrawal/completion paths assume a duel. Loosening only its
  schema would leave combat unusable. General party allegiance, consent and
  multi-actor turn scheduling require an explicit integration step. This does
  not justify banning player attacks on neutral/friendly actors.
- Stored wildlife NPCs and aggregate population are not proof of an ecological
  food web, breeding or habitat simulation.

## Evidence

Tests are isolated save fixtures, not the user's campaigns:

- `tests/test_player_discovery.py`
- `tests/test_player_crafting_prerequisites.py`
- `tests/test_player_recipe_authoring_gates.py`
- `tests/test_registered_time_recovery.py`
- `tests/test_public_player_construction.py`
- `tests/test_emergent_construction.py`
- `tests/test_checklist_civic_cascades.py`
- `tests/test_public_workshop_crafting_chain.py` (build/use connection)

Use the three numbered evidence ledgers and master checklist for row totals;
do not add test counts to checklist counts. Update them only after the complete
row's named behaviors have an executed witness.

## Executed integration results (2026-09-14)

- Root run: crafting prerequisites + canonical discovery + recipe authoring:
  **38 passed**. Six product categories now use actual public turns with exact
  15-minute charges and replay/reopen; all inspection classes use public turns.
- Root run: civic cascades + civic adapter + organization public scenarios:
  **26 passed**. Donated 10 gp/two timber are actually consumed by municipal
  housing/research, +10 housing capacity allows conserved migration, and adopted
  research increases a producer from one to two batches/day. This uses configured
  autonomous scopes, not newly granted player government authority.
- Root run: public workshop/building chain + crafting prerequisites + recipe
  authoring: **31 passed** after fixing the workshop binding mismatch.
- Earlier root run: open-air construction + generic organization resource
  authority: **21 passed**, one existing Starlette/httpx deprecation warning.

These runs overlap; their counts must not be added as unique tests. No complete
suite, new MyGPT browser qualification or extracted release ZIP qualification is
claimed for this wave. No player save was reset or modified.

Master ledger reconciles to **19 VERIFIED, 87 PARTIAL, 52 MISSING**; 158 total.
Rows 8 and 68 are newly verified. Rows 9, 10 and 67 were corrected from stale
MISSING to PARTIAL because their public base adapters demonstrably exist.
