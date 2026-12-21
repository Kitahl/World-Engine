# Settlement expansion: resource and land correction

2026-09-06. This supersedes the earlier rapid-expansion demonstration as a
default game-balance target; it does not invalidate that historical test result.

## What was wrong

The previous mechanism charged elapsed labor and reserved seed resources, but
its 5 gp and 5 provisions were transferred to the destination. They were not
consumed construction materials. A valid unoccupied point, biome and distance
did not establish that the surrounding land could support an independent
settlement. Four foundings in a month therefore demonstrated connectivity, not
adequate settlement economics.

## Small correction over existing owners

- Derive a bounded, contiguous regional land catchment from persisted Mapwright
  neighbor relationships. Count only allowed dry-land biomes; do not traverse
  water to borrow land from another island. Require real river/lake access when
  the authored policy requests freshwater; coast alone is not freshwater.
- Prevent overlap with existing settlements and other pending founding
  catchments. Store the selected evidence in the existing project contract and
  recheck before mutation. This is founding-site allocation, not a new sovereign
  territory or property ledger.
- Keep completed hardened footprints fixed across later policy changes, and
  compare terrain cell IDs only inside their own atlas. Existing settlements
  without recorded footprints receive a conservative dry-land approximation.
- Keep seed currency/provisions as an endowment. Separately reserve and consume
  construction material through the existing Politics/Economy commitment path.
- Retain actual food, money and material reserves at the source, and preserve its
  population floor. A source without surplus cannot found merely because time
  passed. Food uses explicit item nutrition metadata and an authored daily need.
  Food accounting subtracts both outgoing seed provisions and any edible
  construction material before approval.
- Allow only one pending founding from a source, and require a recovery interval
  after completion. Required labor-work establishes a minimum founding duration
  under the existing work-per-reserved-worker-day calculation.

No new runtime dependency, scheduler, inventory store, spatial authority or
public endpoint is needed. Existing active founding contracts are not rewritten.
Policies without the optional viability block retain their prior behavior;
the conservative defaults below apply to newly generated current-profile worlds.

## Current generated human-profile defaults

| Rule | Value |
| --- | --- |
| Colonists | 20 actual people transferred |
| Population left at home | At least 200 |
| Minimum founding duration | 60 days; travel/work/scarcity can take longer |
| Recovery after a completed founding | 180 days |
| Land catchment | One regional adjacency ring; at least three usable cells |
| Eligible biomes | Plains, forest and hills |
| Freshwater | Required |
| Food left at source | At least seven person-days per remaining resident |
| Money left at source | At least 25 gp |
| Seed provisions left at source | At least one unit |
| Building material consumed | 20 timber units, with five left at source |

These are explicit, adjustable gameplay defaults, not historical construction
cost estimates. Regional cells are not claimed to be equal-area farm parcels.
Different settings may author other biomes, needs, materials and time costs.

## Research reconciliation

The user-supplied `WORLD_ENGINE_4X_CIVILIZATION_RESEARCH_PACKAGE_2026-09-04.zip`
supports real construction inputs, persistent land use, non-overlap, and retaining
existing World Engine authorities. Its proposed schema numbers and claims of
missing modules predate current source and are not implementation authority.

The useful first step is a regional catchment and costed project, not immediately
building the document's complete parcel/farm/organization stack. The official
[Workers & Resources construction reference](https://wiki.hoodedhorse.com/Workers_Resources_Soviet_Republic/Construction)
also distinguishes material inputs and worker-days from simple currency-funded
building. Its wiki page is marked for content review; it is a design reference,
not an oracle for World Engine balance constants.

## Explicit limits

This does not implement crop yields, soil depletion, exact acres, cadastral
ownership, a guaranteed profitable colony, or instant farms/markets/producers.
Existing terrain includes moisture, but that is not an authoritative agricultural
yield model. Suitable land does not create free food. Sparse or poor worlds may
correctly produce no new settlements during the tested period.

## Verification

- Generated current/legacy profiles and public bootstrap: six tests passed in
  106.54 seconds. The thirty-day current-world scenario retained exactly its
  original three settlements, with no completed founding; the original road
  completion and item-production checks remained in place.
  Evidence: `deliverables/settlement_viability_01/generated_month/` (workspace).
- Independent scheduler scenario: a funded, freshwater-accessible site completes
  through normal time advancement. Seed currency and provisions are transferred,
  two authored timber units are net consumed, and retries do not duplicate assets.
  Actual generated terrain also rejects insufficient land, absent freshwater and
  overlap. The fixture uses a two-day minimum to exercise completion efficiently,
  not to change the production sixty-day default.

- Final frozen-source integration: **21 passed, zero failed, zero skipped** in
  **66.54 seconds** (67.91 seconds including harness). This includes both new
  viability files, legacy founding/spatial tests, current/legacy generated-world
  defaults and public bootstrap. One dependency warning remains: Starlette's
  test client deprecates its current httpx integration. This was not a failure.
  Evidence: `deliverables/settlement_viability_01/final_integrated/receipt.json`,
  `results.xml` and `stdout.log` (workspace-relative).
- The final run includes atlas-scoped reservations, preservation of completed
  wider catchments, and edible-construction-material food accounting. Counts
  overlap earlier runs and must not be summed.
- Refreshed bounded Graphify AST snapshot: 15 source files, 956 nodes and 3,750
  edges; source hashes captured before and after extraction. Evidence:
  `deliverables/settlement_viability_01/graph_final/snapshot.json`. This confirms
  current structural evidence, not simulation correctness; the scheduler tests
  provide execution evidence. Librarian's baseline doctor returned OK with no
  findings, but its frozen catalog is not authority for the new dirty changes.

This is development verification, not a newly packaged release or a live Windows
launcher/service qualification. No player save was used for the scenarios.
