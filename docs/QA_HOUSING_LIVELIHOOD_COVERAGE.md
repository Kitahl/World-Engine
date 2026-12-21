# Housing and livelihood source-coverage audit

Static audit only of `work/World-Engine`: no runtime, browser, live-data, or engine claims. “Player” means a controlled character through the public turn contract, never an author/operator or autonomous NPC/settlement caller.

`SOURCE_ONLY` = public contract, PBEM/reference gate, provider, and persistent path traced in source, not runtime-tested. `PARTIAL` = kernel exists but player loop is incomplete. `NOT_EXPOSED` = internal/admin/autonomous only. `UNRESOLVED` = no canonical player contract found.

## Boundary result

Public capability declarations expose `economy.interact`, `institutions.interact`, `player.interact`, and `equipment.interact`, but no land/property/construction, craft, gather, farm, or business capability ([turn_router.py](../world_engine/turn_router.py:478), [turn_router.py](../world_engine/turn_router.py:628)). PBEM validates the action, controlled save character, and public references before admitting these actor-bound providers; it does not invent a construction/production route ([pbem.py](../world_engine/pbem.py:302)).

| # | Activity | Status | Source trace / finding |
|---:|---|---|---|
| 1 | Discover local lodging | SOURCE_ONLY | Public `player.interact` declares options/lodging ([turn_router.py](../world_engine/turn_router.py:657)); options are built in [player_interactions.py](../world_engine/player_interactions.py:276). |
| 2 | Inspect rental terms | SOURCE_ONLY | Local public service, authored price/currency/capacity/duration, credit owner and reservation checks: [player_interactions.py](../world_engine/player_interactions.py:139). |
| 3 | Rent a bed | SOURCE_ONLY | `rent_lodging` is contracted ([action_contracts.py](../world_engine/action_contracts.py:533)) and dispatched through `_rent_lodging_db` ([player_interactions.py](../world_engine/player_interactions.py:545)). |
| 4 | Pay lodging provider | SOURCE_ONLY | Authorized credit-owner validation belongs to the provider ([player_interactions.py](../world_engine/player_interactions.py:139)); caller-set price is forbidden ([turn_router.py](../world_engine/turn_router.py:667)). |
| 5 | Occupy bed for duration | SOURCE_ONLY | Time-bounded reservations and capacity are persisted/validated in lodging kernel ([player_interactions.py](../world_engine/player_interactions.py:198)). |
| 6 | Own a house | NOT_EXPOSED | Construction creation requires `owner_faction_id`, not character property ([construction.py](../world_engine/construction.py:644)); no property capability exists. |
| 7 | Buy/acquire a land parcel | NOT_EXPOSED | Public economy is active public-market inventory trade only ([economy.py](../world_engine/economy.py:2696)). |
| 8 | View/choose buildable lot/ward | PARTIAL | Geometry/ward/overlap validation exists internally ([construction.py](../world_engine/construction.py:237)); no player discovery/selection contract. |
| 9 | Submit a house blueprint | NOT_EXPOSED | Faction construction adapter has no public turn route ([construction.py](../world_engine/construction.py:644), [turn_router.py](../world_engine/turn_router.py:628)). |
| 10 | Fund build with player money | NOT_EXPOSED | Prepaid currency/inventory/labor are faction project requirements ([construction.py](../world_engine/construction.py:672)); no character bridge. |
| 11 | Supply player-held materials | NOT_EXPOSED | Construction accepts inventory commitments but no controlled-character ledger binding ([construction.py](../world_engine/construction.py:672)). |
| 12 | Hire/provide construction labor | NOT_EXPOSED | Labor preflight exists ([construction.py](../world_engine/construction.py:535)); public work only executes authored job shifts ([public_institutions.py](../world_engine/public_institutions.py:30)). |
| 13 | Progress a build | NOT_EXPOSED | Progress preflight is called by Politics/engine simulation ([construction.py](../world_engine/construction.py:804), [engine.py](../world_engine/engine.py:4701)), not player provider. |
| 14 | Complete house/service | PARTIAL | Completion writes physical/service/receipt/capacity state ([construction.py](../world_engine/construction.py:851)), but no owner/occupant home association. |
| 15 | Destruction cascades capacity | PARTIAL | Tile destruction cascades construction binding state ([construction.py](../world_engine/construction.py:1078)); no tenancy/property cascade. |
| 16 | Store items at home | UNRESOLVED | Item snapshot is character equipment/inventory, not home storage ([equipment.py](../world_engine/equipment.py:1774)). |
| 17 | Sell/lease/transfer a home | UNRESOLVED | No public property/lease/transfer provider; market trade is items only ([economy.py](../world_engine/economy.py:2696)). |
| 18 | Discover public jobs | SOURCE_ONLY | `work_offers` is public ([public_institutions.py](../world_engine/public_institutions.py:30)); offers require local/public/funded/capacity conditions ([player_jobs.py](../world_engine/player_jobs.py:171)). |
| 19 | Inspect wage, shift duration, vacancy | SOURCE_ONLY | Offer projection returns minutes, currency/amount, available slots ([player_jobs.py](../world_engine/player_jobs.py:214)). |
| 20 | Start employment shift | SOURCE_ONLY | Public route executes idempotent shift/activity/event ([public_institutions.py](../world_engine/public_institutions.py:225), [player_jobs.py](../world_engine/player_jobs.py:562)). |
| 21 | Earn wage | SOURCE_ONLY | Employer funding is checked before offer; shift record/activity owns settlement ([player_jobs.py](../world_engine/player_jobs.py:171), [player_jobs.py](../world_engine/player_jobs.py:562)). |
| 22 | Resume interrupted shift | SOURCE_ONLY | Public action resumes remaining activity only at job location ([public_institutions.py](../world_engine/public_institutions.py:30), [player_jobs.py](../world_engine/player_jobs.py:650)). |
| 23 | Cancel shift | SOURCE_ONLY | Public route cancels active/interrupted activity and updates shift state ([player_jobs.py](../world_engine/player_jobs.py:706)). |
| 24 | Career/ongoing employment relationship | PARTIAL | Model is completed shifts against NPC postings, not character occupation/progression ([player_jobs.py](../world_engine/player_jobs.py:1), [player_jobs.py](../world_engine/player_jobs.py:171)). |
| 25 | Buy item | SOURCE_ONLY | Actor-bound public market trade validates owner, visibility and location ([economy.py](../world_engine/economy.py:2696)); PBEM resolves refs ([pbem.py](../world_engine/pbem.py:302)). |
| 26 | Sell item | SOURCE_ONLY | Same public market operation supports `sell` ([turn_router.py](../world_engine/turn_router.py:502), [economy.py](../world_engine/economy.py:2696)). |
| 27 | Browse/quote finite stock | SOURCE_ONLY | `inspect/browse/market/quote` are public reads; quote binds market item ([turn_router.py](../world_engine/turn_router.py:502), [economy.py](../world_engine/economy.py:2696)). |
| 28 | Start player-owned business/market | NOT_EXPOSED | `save_market` is generic internal/admin economy dispatch ([economy.py](../world_engine/economy.py:675), [economy.py](../world_engine/economy.py:2731)), absent from public actions. |
| 29 | Employ staff as business owner | NOT_EXPOSED | Public player shifts exist, but no player-business/employer creation capability ([player_jobs.py](../world_engine/player_jobs.py:171)). |
| 30 | Configure extractor/gathering business | NOT_EXPOSED | `save_extractor` is internal dispatch ([economy.py](../world_engine/economy.py:1337), [economy.py](../world_engine/economy.py:2731)). |
| 31 | Personally gather/harvest | NOT_EXPOSED | Simulation harvests through extractors ([economy.py](../world_engine/economy.py:1412)); no public gather/harvest action. |
| 32 | Craft from recipe | NOT_EXPOSED | Authoring allows craft/smith/cook/harvest recipe kinds ([authoring.py](../world_engine/authoring.py:137)); production strategy is autonomous ([item_strategy.py](../world_engine/item_strategy.py:193)). |
| 33 | Discover usable recipes/stations | UNRESOLVED | Owned equipment can disclose authored `use_actions` ([equipment.py](../world_engine/equipment.py:1774)); no recipe/station discovery contract. |
| 34 | Start/manage farm | NOT_EXPOSED | No farm/plant/tend/harvest public action; `save_producer` is internal ([economy.py](../world_engine/economy.py:1423), [economy.py](../world_engine/economy.py:2731)). |
| 35 | Receive farm yield/seasonal crop effects | NOT_EXPOSED | Environment/producer systems exist but no character farm ownership/yield ledger path ([environment.py](../world_engine/environment.py:534), [economy.py](../world_engine/economy.py:1423)). |
| 36 | Inspect owned compatible equipment | SOURCE_ONLY | Public `snapshot` and projected inventory/use actions ([turn_router.py](../world_engine/turn_router.py:674), [equipment.py](../world_engine/equipment.py:1774)). |
| 37 | Equip/unequip | SOURCE_ONLY | Both actions are contracted ([action_contracts.py](../world_engine/action_contracts.py:479)) and public-control checked in dispatch ([equipment.py](../world_engine/equipment.py:1973)). |
| 38 | Use authored physical item action | SOURCE_ONLY | `use` is contracted ([action_contracts.py](../world_engine/action_contracts.py:490)); provider validates action/compatibility/charges/durability/consumption ([equipment.py](../world_engine/equipment.py:1221)). |

## Reusable kernels and missing seam

Reusable kernels: authoritative item use ([equipment.py](../world_engine/equipment.py:1221)), finite markets ([economy.py](../world_engine/economy.py:2696)), idempotent paid player activities ([player_jobs.py](../world_engine/player_jobs.py:562)), lodging reservations ([player_interactions.py](../world_engine/player_interactions.py:545)), and receipt-backed faction construction with geometry, prepaid inputs, physical/service creation and capacity cascades ([construction.py](../world_engine/construction.py:644), [construction.py](../world_engine/construction.py:851)).

The missing boundary is a **player property/construction provider**, not another construction kernel: it must expose purchasable/leaseable lots; create character property/tenancy rights; translate character currency/item-ledger materials plus player/hired labor into existing prepaid requirements without faction authority; associate completed service with owner/occupants; and cascade destruction, sale/lease expiry and vacancy through that ownership record. Calling settlement/autonomous construction “player house building” before this seam exists would be a category error.

## Audit limit

Statuses are source evidence, not runtime passes. Availability remains authored-state dependent (active save binding, locality, capacity, funds, jobs, services, and provider transaction-time feasibility).

