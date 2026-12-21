# Item and production connection: next bounded seam — 2026-09-15

**Status:** source reconnaissance and implementation recommendation only.  No
test was run and no checklist status changes here.  This deliberately excludes
business acquisition/authoring work owned elsewhere.

## Result

The most consequential small connection already backed by canonical mechanics is
**business input resupply guidance**: when an authorized player-owned producer
is unfunded, surface a read-only canonical local-market *browse* next action
alongside the producer's existing missing-input facts.  Do not create a new
``restock`` writer or a second production path.

This is smaller and safer than a spoilage, autonomous-item, or new production
system:

* `PlayerBusinessKernel._recipe_db()` already parses the producer recipe from
  the owner's canonical inventory, returns each required input with
  `owned_quantity`/`available`, and derives `funded`
  ([player_business.py](../world_engine/player_business.py#L127)).
* `PlayerBusinessKernel._producer_db()` already requires controlled-character
  ownership (or canonical faction resource-leader authority), locality, active
  production configuration, and the same owner ledger
  ([player_business.py](../world_engine/player_business.py#L252)).
* Existing public economy buy is the sole money/inventory writer: it verifies
  local market, finite stock and balance, then atomically transfers currency and
  item quantity through `_transfer_balance_db()` and `_adjust_inventory_db()`
  ([economy.py](../world_engine/economy.py#L569),
  [economy.py](../world_engine/economy.py#L1240)).  For a character-owned
  producer, that purchased inventory is exactly the ledger `_recipe_db()` reads.
* `player.discovery.interact:actions` already gives a read-only canonical
  `economy.interact {action: browse, market_id}` candidate for a visible local
  market ([action_proposals.py](../world_engine/action_proposals.py#L500),
  [player_discovery.py](../world_engine/player_discovery.py#L778)).

Thus the existing loop is real but disconnected in presentation:

```text
owned producer → missing recipe input → canonical local-market browse
  → player chooses quote/buy → same owner inventory → existing operate/scheduler
```

## Smallest adapter shape

Add a **read-only** `supply_actions`/`resupply` field to the existing
`player.business.interact:options` projection only for producers whose existing
recipe report has `funded: false`.  Each entry should be an already-valid
`economy.interact` browse call for a public market at the actor's current
location, plus the existing missing input IDs/quantities.  It should never
invent a supplier, price, stock, quantity, credit, purchase, reservation, or
production result.

The likely ownership boundary is `PlayerBusinessKernel.options_for_actor()`
([player_business.py](../world_engine/player_business.py#L339)); reuse
`EconomyKernel.public_snapshot_db()` for player-safe local markets rather than
querying private market rows.  The later quote/buy request must continue through
the existing economy contract and reference resolver.  `operate` must remain a
separate explicit action, so its current scheduler, recipe-input, time,
idempotency, and identity revalidation remain authoritative
([player_business.py](../world_engine/player_business.py#L477)).

## Conservation and scope constraints

1. Suggest only browse.  Buying must remain a player-selected exact item and
   quantity after the market's current quote; the suggestion is not an offer or
   reservation.
2. Preserve owner identity.  Character producer inputs must use that character's
   inventory; faction producers use the faction ledger and are not silently
   resupplied from the resource leader's personal wallet.
3. Preserve finite market stock and seller funding through the existing economy
   writer.  No direct `inventories` or `owner_balances` update in the business
   adapter.
4. Keep missing/hidden/remote markets absent.  A missing local supplier is a
   truthful unavailable state, not a prompt to materialize one.
5. Do not conflate this with acquisition, staffing, customer demand, overhead,
   spoilage, autonomous NPC consumption, quality variation, or a complete
   checklist business row.

## Rejected nearby candidates

* Equipment wear, charges, repair and recharge already have a public lifecycle;
  they are not an unexposed connection ([equipment.py](../world_engine/equipment.py#L1221),
  [CHECKLIST_001_055_EVIDENCE.md](CHECKLIST_001_055_EVIDENCE.md#L76)).
* `ItemManagementKernel.request_consumption()` deliberately builds private,
  NPC-only consumption goals.  Exposing it to characters would be a new needs
  model/authority decision, not a small player connection
  ([item_management.py](../world_engine/item_management.py#L329)).
* Autonomous item strategy is scheduled simulation policy, not character
  agency; reusing it for player production would bypass the existing explicit
  business `operate` ownership and time boundary.
* Food spoilage/loss and a full business overhead/customer loop remain missing
  mechanics, not dormant public adapters.
