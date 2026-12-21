# First playable player-house adapter

## Decision

Add a dedicated `player.housing.interact` capability backed by a new `PlayerHousingKernel`; do not overload `player.interact`, whose supported actions are currently a tight local interaction set ([player_interactions.py](../world_engine/player_interactions.py:218)).

Reuse `ConstructionKernel` for construction-contract normalization, geometry, physical/service completion, capacity activation, and destruction. Do **not** call its present `create_project_db` directly for a character: it takes `owner_faction_id`, verifies faction control, and requires currency/inventory/labor commitments ([construction.py](../world_engine/construction.py:644), [construction.py](../world_engine/construction.py:466), [construction.py](../world_engine/construction.py:535)). Letting a request select that faction would forge authority.

The new adapter needs a server-issued, exact `character_property_right`: character, sponsor faction, location, lot, eligible blueprint, expiry. The provider derives sponsor faction exclusively from that right. It must never accept `owner_faction_id` from the player.

## Bounded first loop

1. Discover player-eligible local rights/lots and authored housing blueprints.
2. Return a server-generated quote: fixed footprint, canonical requirements, labor terms, and quote revision/expiry.
3. Idempotently escrow character currency and transferable physical materials, then create a receipt-bound project.
4. Progress only through an explicit authored construction-labor fulfillment route.
5. Complete via `ConstructionKernel.complete_project_db`; bind the resulting service/receipt to the property, and allow owner occupancy.
6. On `physical_tile_destroyed_db`, mark property uninhabitable and clear occupancy in the same transaction.

Out of scope: resale, co-ownership, mortgages, subletting, home storage, freeform footprints, business premises, farming, and faction land-control changes.

## Public contract

Add `player.housing.interact` to the capability registry, action contracts, PBEM, action references/time, and router dispatch. PBEM should require controlled active-save character, reject use in combat like local/economy/institution providers ([pbem.py](../world_engine/pbem.py:352)), and resolve public identities before provider commit ([pbem.py](../world_engine/pbem.py:382)).

| Action | Client IDs | Server-owned output |
|---|---|---|
| `options` | none | Actor-local eligible rights/lots and blueprint IDs. |
| `quote` | `right_id`, `blueprint_id` | Canonical footprint, requirements/labor, expiry/revision. |
| `start` | `right_id`, `blueprint_id`, `quote_id` | Idempotent escrow, project, property receipt. |
| `status` | `property_id` or `project_id` | Owned property/escrow/progress/occupancy view. |
| `occupy` / `vacate` | `property_id` | Caller occupancy update only after completed-habitable receipt validation. |

Only mutations receive router execution keys. Clients cannot provide price, quantity, labor amount, capacity, footprint, material, service, sponsor, or project requirements.

## Minimal migration

| Table | Minimum state/invariant |
|---|---|
| `character_property_rights` | campaign, ID, character, sponsor faction, location, lot, blueprint eligibility, status, expiry, issued revision. Issue only after sponsor control validation. |
| `player_housing_properties` | campaign, ID, character, right, project, service, receipt, status, occupied character, timestamps. Unique active property per consumed right/project. |
| `player_housing_escrow` | property, kind, item/currency/labor key, amount, source owner, state. Immutable receipt rows, not a second wallet/inventory. |
| `player_housing_commands` | command/request digest, actor/action/result/revision/world time; follow player-job command idempotency ([public_institutions.py](../world_engine/public_institutions.py:225)). |

Authoring must supply the fixed validated housing blueprint plus right issuance semantics: controlled local lot/ward, footprint/physical material, lodging/home service, exact material/currency/labor requirements, and expiry/eligibility. Do not invent any amounts or prices in code.

## Exact reuse versus new seam

| Concern | Existing call | New responsibility |
|---|---|---|
| Currency | `EconomyKernel._balance_db`, `_transfer_balance_db` ([economy.py](../world_engine/economy.py:543), [economy.py](../world_engine/economy.py:567)) | Debit character to project escrow receipt in one transaction; never debit sponsor faction. |
| Materials | `EquipmentKernel.physical_item_balance_db`, `assert_transferable_quantity_db` ([equipment.py](../world_engine/equipment.py:599), [equipment.py](../world_engine/equipment.py:658)) | Reserve/consume character transferable physical units and record source units; add a tiny escrow transfer/return helper only if needed. |
| Construction | `_normalise_contract_db`, `complete_project_db`, `physical_tile_destroyed_db` ([construction.py](../world_engine/construction.py:237), [construction.py](../world_engine/construction.py:851), [construction.py](../world_engine/construction.py:1078)) | Derive sponsor from right, bind property/receipt/service, and clear occupancy on destruction. |
| Progress | `project_progress_preflight_db` ([construction.py](../world_engine/construction.py:804)) | Add a character-project funding preflight/wrapper; faction commitments are not character escrow. |
| Labor | `PlayerJobKernel.execute_shift_db` ([player_jobs.py](../world_engine/player_jobs.py:562)) | Introduce authored construction-labor contract. Ordinary paid job shifts pay player and must not advance the house. |

Safest implementation is a narrow character-project entry point in `ConstructionKernel` (or funding-adapter parameter) that consumes only server-built `PlayerHousingFundingReceipt` escrow rows while retaining existing normalized contract/completion/destroy logic. Do not duplicate polygon/capacity/destruction code.

## Acceptance tests to add

1. No issued right: cannot options/quote/start.
2. A right for sponsor A cannot create under B, outside exact lot, or after expiry/control loss; faction ID injection fails.
3. `start` idempotency yields one escrow debit/project; a conflicting retry fails.
4. Insufficient funds, bound/nontransferable materials, stale quote, overlap, or changed authority leave no partial debit/project.
5. Only completed authored construction labor changes progress.
6. Completion produces one bound service/receipt and owner occupancy; destruction clears occupancy through canonical construction cascade.
7. PBEM/router/reference tests reject combat, wrong active character, remote/foreign IDs, malformed input, and client-supplied costs.

This makes “right + blueprint → escrowed player resources → authored labor → occupiable home” playable without conferring faction land or fiscal authority.
