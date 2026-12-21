# Base mechanisms: corrected scope and continuation

Date: 2026-09-06. Development integration, not a release declaration.

Implementation results and exact verification boundaries are recorded in
`BASE_MECHANISMS_INTEGRATION_REPORT.md`.

The follow-up settlement resource, land, freshwater and pacing correction is
specified in `SETTLEMENT_VIABILITY_CORRECTION.md` and supersedes the earlier
minimal founding-cost assumptions.

## Product direction

Build reusable decisions over existing authoritative mechanics, not a separate
subsystem for every setting or faction. A ninja village, merchant guild, animal
cache and frontier town supply different data and permissions to shared resource,
activity, spatial, population and agency owners. Player characters stay controlled
by the player. Setting names alone do not create unimplemented rule effects.

The previous effort-ranked list mixed missing foundations, additional policies,
and existing features. It is superseded by these distinctions:

| Area | Existing base | Actual extension |
| --- | --- | --- |
| Technology | Funded, prerequisite-gated research/adoption with real producer effects in `civilization_development.py` | New setting-defined programs/effects and wider supported diffusion, not rebuilding technology |
| NPC thinking | Simulation DECIDE, Agency bounded goals/plans/execution, NPC cognition | More legitimate opportunities and action adapters; long-action interruption is a separate activity contract |
| Simulation detail | Aggregate populations; `world_layers.py` scene materialization/dematerialization; scheduler skipping, budgets and measured query improvements | General adaptive cross-level reconciliation remains separate; do not call existing LOD absent |
| Storage/allocation | Economy supply links already express destination thresholds, order quantities, source reserves, prices and physical shipment completion | Adaptive route use and additional authorized targets; no second inventory or generic storage brain is needed for this base behavior |
| Creature items | Explicit NPC physiology/diet/manipulators/carrying profiles and recurring need policies | Demonstrate compatible nonhumanoid behavior through the same scheduler; richer caching/hauling remains data and action integration |
| Equipment | Owned compatible equipment, Rules-backed uses and NPC preferences | Group allocation is an application of shared logistics/authority, not a new faction-loadout engine |
| Settlement expansion | Existing Terrain/Mapwright, physical construction, Politics projects, Population migration | Select a valid new site; fund a project; materialize a genuinely new location/map/connection and transfer actual people/resources |
| Warfare | Existing forces, mobilization, deployment, raids, casualties, territory, treaties and strategic candidates | Scheduled selection and bounded aggregate resolution/occupation through Politics; movement timing and treaty-to-war closure must remain explicit |

## Reuse decision

The main reusable implementation is the installed World Engine owner code. No
external runtime or copied donor source is introduced in this pass.

- Unciv's actual `CityLocationTileRanker.getBestTilesToFoundCity` filters viable,
  explored sites, ranks local utility/distance, then checks reachability. Apply
  that decision pattern to existing World Engine terrain; do not copy game-specific
  yield constants or rebuild Mapwright geometry. Source fetched successfully:
  <https://github.com/yairm210/Unciv/blob/master/core/src/com/unciv/logic/automation/unit/CityLocationTileRanker.kt>.
- Unciv's `UnitAutomation.automateUnitMoves` prioritizes feasible tasks and delegates
  to existing movement/battle owners. This supports extending existing policies
  rather than introducing another planner. Source:
  <https://github.com/yairm210/Unciv/blob/master/core/src/com/unciv/logic/automation/unit/UnitAutomation.kt>.
- Freeciv's `dai_manage_military` dispatches existing military task handlers, and
  city improvement evaluation has scheduled and urgent recalculation. Sources:
  <https://github.com/freeciv/freeciv/blob/main/ai/default/daiunit.c> and
  <https://github.com/freeciv/freeciv/blob/main/ai/default/daicity.c>.

Unciv's current LICENSE was fetched and identifies MPL-2.0, correcting an initial
GPL shorthand. Freeciv's COPYING was fetched separately. These are design
references, not tested drop-in Python dependencies or licensed source imports.
Any future literal import needs an immutable revision, applicable notices and a
real compatibility run. ReGoap/py_trees remain earlier design candidates: replacing
the existing durable planner with them is not necessary for these small adapters.

## Work ownership and connected contracts

- Root: integration, create-only location transaction hook, adaptive Economy
  routing/rollback, defaults and release boundaries.
- Sol: new settlement adapter and incremental spatial owner support.
- Sol: additional warfare decisions and source correction audit.
- Terra: independent generated-world connection tests and nonhumanoid profile
  tests. Fixtures are disposable; no player save is seeded, reset or reused.

### Supply and stock distribution

Explicit `economy_supply_links.state.route_policy = "fastest_feasible"` lets an
already authorized order use current active same-endpoint economy routes. Select
the fastest affordable, capacity-available route without increasing the original
route risk. Legacy/pinned links remain pinned. Current civilization profile 1.1
opts generated links in before the authoring digest; existing saves and literal
profile 1.0 are not changed. In-flight shipments retain their original route/time.

The policy does not create demand, trade consent, goods, payment or a new wallet.
Each supply dispatch uses a savepoint so a failure after a tentative payment rolls
back payment and inventory together. A reproduced failed-freight case previously
deducted money without creating a shipment; the regression is retained.

### New settlements

Use the existing civilization settlement domain with an exclusive `expansion`
wrapper. No new public endpoint or autonomous player operation. Site selection
must use persisted original terrain and enforce occupied land, locks, distance,
authority, population and resource constraints. New locations are created inside
the completion transaction, not preseeded to make the test pass. Existing
Mapwright owns local geometry and routes; Politics owns time/commitments; Population
owns cohort movement; Economy owns finite supplies and funds.

### Warfare

Only explicit eligible policies may initiate or resolve conflict. The additional
aggregate battle model is versioned and reports its simplifying assumptions; it
is not a tactical Naruto combat system or an unrestricted success/damage field.
Plan candidates read state; only execution changes forces/resources. Actual
deployment timing must constrain resolution, not just when a raid was proposed.
Existing Politics diplomacy remains authoritative; do not invent a second consent
ledger to force an automatic peace claim.

## Completion standard

Finish small working mechanisms with a normal-scheduler positive case and the
relevant conservation, stale-state, replay and failure checks. Do not turn every
setting example into a new framework or treat each earlier document as a separate
uncompleted feature list. Keep actual source coverage separate from release ZIP
qualification and Windows/live-service boundaries.

The instruction-size release gate remains pending explicit user approval. No
release assertion or gate weakening is implied by this feature plan.
