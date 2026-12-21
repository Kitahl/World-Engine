# Major system 02 — economy and production integration

Date: 2026-09-15. Status: source implementation plus focused disposable-database
regression evidence. This note is not a release, browser, live-save, or real
MyGPT gameplay claim.

## Implemented source delta

- Repaired the canonical market quote entry point. The defective body recursively
  called `EconomyKernel.quote()` from itself; current source opens the engine read
  connection and delegates to `_quote_db()` (`world_engine/economy.py:673`). Public
  `economy.interact:quote` therefore has one canonical price calculation rather
  than a second quote path.
- Public buy/sell now rechecks market visibility after entering the canonical
  trade write transaction (`world_engine/economy.py:1273`). Locality, self-trade,
  fractional inventory, price, finite market stock/purse, balance transfer,
  inventory transfer, revision, event and `economy_transactions` receipt remain
  owned by the existing `EconomyKernel.trade()` transaction.
- Added bounded, read-only output-sale discovery
  (`world_engine/business_supply_discovery.py:146`). It joins actual
  character-owned inventory to an exact output item and at most 32 local public
  market candidates, excludes self-owned markets, and returns at most 16 action
  rows. Each row is validated against the existing `economy.interact` contract
  and contains only canonical `quote` or `sell` parameters. Suggested quantities
  preserve fractional stock and are capped by current owned quantity and, when
  supplied, one authored output batch.
- Character-owned business status now exposes fresh `sales_discovery` next to
  the previously implemented input `supply_discovery`
  (`world_engine/player_business.py:671`). Faction producers remain separate;
  the controlling character is not allowed to sell a faction ledger through a
  personal trade action.
- Farming status now groups sale discovery for at most 16 distinct output items
  from the actor's local authored farm extractors
  (`world_engine/player_farming.py:232`). Farm and business mutation receipts do
  not persist these proposals, so replay cannot advertise stale sale actions.

The discovery helper does not quote internally as authority, reserve a price,
promise merchant liquidity, move goods or money, or write a receipt. A returned
sell proposal can still fail normally if inventory, listing, locality, price or
merchant funding changes before commit.

## Reused owners and invariants

- Inventory and currency mutation: `EconomyKernel._adjust_inventory_db()` and
  `_transfer_balance_db()` only.
- Dynamic market price and listing: `_quote_db()` / `_market_item_db()` only.
- Finite stock and merchant purse: `EconomyKernel.trade()` commit checks.
- Production: existing producer scheduler and crop/extractor lifecycle only.
- Durable trade result: existing `economy_transactions` row and economy event.
- No new table, endpoint, market, recipe, producer, crop, money writer, inventory
  writer or setting-specific content was added.

## Remaining major boundaries

- Business overhead, customers/demand attribution, staffing/payroll, insolvency,
  debt, tax and rent are still absent or separate mechanics. Sale discovery is
  not a claim that checklist rows 57–61 are complete.
- Faction-owned production still needs an authorized faction-ledger trade
  operation; personal `economy.interact` must not be reused for that authority.
- Supply agreements and remote player freight remain separate from this local
  output sale connection.
- Farming still does not provide land title, livestock, pests/disease, spoilage,
  agronomic weather effects or pasture mechanics.

## Focused qualification and root-owned seams

No central engine, app, registry, public contract, schema export or prompt change
is required because every proposed action already conforms to
`economy.interact`. Root should keep provider/schema versions synchronized only
if the release policy requires documenting additive projection fields.

`tests/test_major_02_06_completion.py` exercises the public turn boundary against
fresh temporary SQLite databases. It proves direct quote returns without
recursion; business status proposes the exact existing quote/sell contract for a
fractional output batch; private, remote, and self-owned markets are excluded;
quote is read-only; the canonical sale transfers fractional stock and balances
and writes one transaction; reopen plus idempotent replay does not duplicate the
sale; merchant insolvency leaves money, goods, revision, and receipt count
unchanged; and farming work -> status -> proposed canonical sale consumes finite
resource stock and transfers the harvested inventory.

Commands run on 2026-09-15:

- `python -m pytest -q tests/test_major_02_06_completion.py` -> `3 passed in 23.82s`.
- `python -m pytest -q tests/test_player_business.py tests/test_player_farming.py tests/test_public_route_visibility_review.py tests/test_action_references.py tests/test_major_02_06_completion.py` -> `27 passed in 129.86s`.

These focused checks do not qualify stale-listing races, all economy consumers,
the full suite, compilation/lint, browser transport, live saves, or real MyGPT.
They also do not change the broader missing boundaries listed above.
