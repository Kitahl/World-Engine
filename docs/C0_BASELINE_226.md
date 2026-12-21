# C0 baseline for contract 2.26

[Master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#consolidation-and-integration-checklist) · [Source trace and prior evidence](DOT_CHECKLIST_INDEX.md) · [Source hashes](c0_snapshot_226.json) · [Measurements](c0_measurements_226.json)

## What is frozen

Use the 2.26 source and Windows pair from WE57_226_SUPPLY for comparisons from this point forward. The 2.24 design baseline remains historical. This measurement includes the commission and restocking changes. It cannot establish their speedup.

The source archive contained exactly the 903 paths in its manifest. All bytes matched the working files before C0 edits. The earlier isolated run 20261220T045117Z_b6f47d13 also matched all 275 fingerprints it recorded. Its scope was narrower. The manifest included 553 untracked files. Checking out Git alone will lose that work. Keep the pair and their SHA-256 values together. The archive is a source selection, excluding live profiles, saves, credentials and caches. The C0 scripts, index and receipts are subsequent work and belong in the next source package.

Librarian matched commit 542963cb10494e1694af03861b35594365df84a4. Its catalog cannot attest to working changes. The snapshot records the branch, logical binding, working status digest and per-file hashes. Refresh the binding after the next reviewed commit.

## Trace and selection

The generated Dot index joins each of the 158 original requirements to its latest evidence entry, design or implementation reference, owner, path, candidate test and first gap. The three source tables contain pointers and scoped observations only. The master and evidence ledger own player status. The index generator rejects duplicate numbers, omitted rows, invalid gap classes and broken paths. An example can cover one part of a row. An unconfirmed path is a hold, never proof that a mechanic does not exist.

The 14 original selection gaps reconcile as follows.

| Rows | Decision |
|---|---|
| 71 | Already selected by commissions-225. Preserve the ownership control. |
| 55, 81, 91, 92 | Select funded staffing, crop hazards, aggregate versus individual wildlife and regrowth while waiting. |
| 76 | Select civic road approval and trusted clock completion only. Bridges, wells, walls, irrigation and tunnels remain open. |
| 152 | Select authored vehicle requirements, travel and cargo limits only. Other operations remain open. |
| 79, 95, 96 | Hold for property transfer, lock or security checks and illicit trade or deception. |
| 146 | Ordinary dwelling occupancy does not exercise a lair. |
| 148, 153, 154 | Hold for staged opposition, supported space survival and species effects. |

151 rows now select at least one group. This includes all 110 historically verified rows. Rows 123 and 145 also lack a confirmed direct example for the specific remaining condition despite existing groups. Reconcile any historical label with the actual scenario before promotion. No player row was promoted on a file match.

## Frozen run

Run `python -B scripts/commission_baseline.py ARCHIVE_FOLDER NEW_OUTPUT_FOLDER` with the two original ZIPs and an unused output path outside the checkout. It checks both archive hashes, uses a temporary profile, then writes only synthetic opening, inbound and collected SQLite snapshots and measurements to that path. Keep those saves out of source packages. Random identifiers and elapsed times can vary. Compare ledger outcomes and action availability. The save hashes identify this run only.

Use seed `starter-workshop-receipt`, namespace `workshop`, generated temperate forest, nearby relationships, three locations, two factions, two NPCs per faction, six resources, one quest and the opted-in starter business. Use the packaged default rules. Ask for two tools delivered. Approve one order, buy out the ore, wait an hour, reopen during inbound freight, then advance by whole hours until work is offered. Prepare, finish, dispatch, walk, wait until ready and collect. An early preparation, a changed order ID, duplicate payment, unequal replay or a missing shipment invalidates the comparison.

One isolated pass on Windows used the extracted bridge with the matching source controller. It completed 15 approvals on one order for 8 gp. Each pending proposal was checked before local approval. Repeated approvals returned the original receipt. Three synthetic backup integrity checks passed. The bridge emitted a Pydantic settings warning about an unresolved lifespan annotation. This run did not exercise a live ChatGPT session.

| Observation | Value |
|---|---:|
| New game including first choices | 13,700.797 ms |
| Peak traced Python allocations during one repeated controller state read | 156,549 bytes |
| Full JSON-RPC replies including initialization | 73 |
| First ordinary state | 47,853 bytes |
| First state with business schema | 62,935 bytes |
| Largest full reply | 69,987 bytes |
| Largest structured payload within that reply | 26,714 bytes |

Wire counts include JSON-RPC framing and any text copy. Structured counts use compact UTF-8 JSON. Neither count estimates model tokens. Python allocations exclude native memory, other processes and prior allocations. The single run supplies a comparison point. It establishes no latency percentile, memory ceiling or release qualification.

## Isolated selection receipt

Run 20261220T050711Z_5d91dad5 passed all 19 cases with zero skips, failures or errors. The vehicle group includes the full transport parameter set. Its 11 cases do not represent 11 distinct vehicle behaviors.

| Group | Cases passed |
|---|---:|
| c0-vehicle | 11 |
| c0-staffing | 2 |
| c0-wildlife-view | 1 |
| c0-crop-risk | 3 |
| c0-civic-road | 1 |
| c0-wait-regrowth | 1 |

Repeat with `python -B scripts/development_workflow.py --audit --run --row 55 --row 76 --row 81 --row 91 --row 92 --row 152 --workers 3`.
