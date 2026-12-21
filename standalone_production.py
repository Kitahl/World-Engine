"""Build standalone production trade choices from actor and market providers."""

from decimal import Decimal, ROUND_FLOOR

from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel
from world_engine.item_constraints import (
    ItemConstraintError,
    _normalized_increment,
    validate_inventory_quantity_db,
)
from world_engine.player_business import BUSINESS_PROVIDER
from world_engine.player_farming import FARMING_PROVIDER


def commission_display(business):
    """Project the provider's existing order choices and guidance without a new quote."""
    choices, lines = [], []
    for order in business.get("commissions", []):
        choices.extend(
            choice for choice in order.get("actions", [])
            if choice["parameters"].get("action") not in ("buy", "sell")
        )
        lines.append(order["guidance"])
    return choices, lines


def commission_summary(detail):
    """Use only the public ledger projection, including on receipt replay."""
    summary = (f"{detail['quantity']:g} × {detail['name']} · {detail['status'].replace('_', ' ')}"
               f" · paid {detail['paid_gp']} gp so far.")
    if detail["status"] == "in_transit":
        summary += f" Collect at {detail['destination_name']} after arrival."
    return summary


def _discover(provider, engine, cid, aid):
    try:
        return provider.context_projector(engine, cid, "character", aid)
    except (KeyError, ValueError, PermissionError):
        return {}


def _trade_quantities(engine, db, cid, aid, item_id, owned, required, sale_limit):
    """Return the missing input and the transferable portion of an owned output."""
    buy_qty = sell_qty = 0.0
    check = validate_inventory_quantity_db
    if required > owned + 1e-9:
        try:
            check(engine, db, cid, "character", aid, item_id, required)
            buy_qty = float(Decimal(str(required)) - Decimal(str(owned)))
        except ItemConstraintError:
            pass
    if sale_limit and owned > 0:
        try:
            item = check(engine, db, cid, "character", aid, item_id, owned)
            available = item["unreserved_quantity"]
            qty = min(available, sale_limit)
            increment = item["unit_increment"]
            if increment:
                normalized = _normalized_increment(qty, increment)
                if normalized is None:
                    # Physical reservations can leave part of a whole unit.
                    step = Decimal(str(increment))
                    units = (Decimal(str(qty)) / step).to_integral_value(rounding=ROUND_FLOOR)
                    normalized = float(units * step)
                qty = normalized
            if qty > 0:
                check(engine, db, cid, "character", aid, item_id, owned - qty)
                sell_qty = qty
        except ItemConstraintError:
            pass
    return buy_qty, sell_qty


def production_options(engine, cid, aid, location_id, inventory, *, farm=None, business=None):
    """Offer exact production-input purchases and sales of local owned outputs."""
    if not location_id:
        return []
    if farm is None:
        farm = _discover(FARMING_PROVIDER, engine, cid, aid)
    if business is None:
        business = _discover(BUSINESS_PROVIDER, engine, cid, aid)

    required = {}
    outputs = {}
    if farm.get("location_id") == location_id:
        for field in farm.get("extractors", []):
            outputs[field["item_id"]] = EconomyKernel.MAX_QUANTITY
            profile = (field.get("crop") or {}).get("profile", {})
            for action, resource in (("plant", "seed"), ("irrigate", "water")):
                if action in field["available_actions"] and profile:
                    item_id = profile[f"{resource}_item_id"]
                    required[item_id] = max(required.get(item_id, 0), profile[f"{resource}_qty"])
    if business.get("location_id") == location_id:
        for producer in business.get("producers", []):
            if producer["owner_kind"] != "character" or producer["owner_id"] != aid:
                continue
            for entry in producer.get("supply_discovery", {}).get("missing_inputs", []):
                item_id = entry["item_id"]
                required[item_id] = max(required.get(item_id, 0), entry["quantity"])
            output = producer["recipe"]["output"]
            item_id = output["item_id"]
            outputs[item_id] = max(outputs.get(item_id, 0), output["quantity"])
    if not (required or outputs):
        return []

    options = []
    owned_inventory = {item["item_id"]: item["qty"] for item in inventory}
    economy = EconomyKernel(engine)
    with engine._db() as db:
        if economy._owner_location_db(db, cid, "character", aid) != location_id:
            return []
        quantities = {}
        for item_id in dict.fromkeys((*required, *outputs)):
            owned = owned_inventory.get(item_id)
            if owned is None:
                # The standalone inventory panel displays only its first page.
                owned = economy._inventory_qty_db(db, cid, "character", aid, item_id)
            buy, sell = _trade_quantities(
                engine, db, cid, aid, item_id, owned, required.get(item_id, 0), outputs.get(item_id, 0)
            )
            if buy or sell:
                quantities[item_id] = (buy, sell)
        if not quantities:
            return []
        market = economy.public_snapshot_db(
            db, cid, location_id=location_id, limit=32, quote_limit=EconomyKernel.MAX_PUBLIC_QUOTES
        )
        names = {}
        for row in market["markets"]:
            listing = economy._market_db(db, cid, row["id"])
            if (listing["owner_kind"], listing["owner_id"]) != ("character", aid):
                names[row["id"]] = row["name"]
        for quote in market["quotes"]:
            item_id, market_id = quote["item_id"], quote["market_id"]
            if item_id not in quantities or market_id not in names:
                continue
            buy, sell = quantities[item_id]
            for action, qty in (("buy", buy), ("sell", sell)):
                if qty <= 0 or (action == "buy" and quote["stock"] + 1e-9 < qty):
                    continue
                total = qty * quote[f"{action}_price"]
                if total > EconomyKernel.MAX_PRICE:
                    continue
                try:
                    parameters = validate_action(
                        "economy.interact",
                        {"action": action, "item_id": item_id, "market_id": market_id, "qty": qty},
                    )
                except ActionContractError:
                    continue
                options.append({
                    "label": f"{action.capitalize()} {qty:g} {quote['name']} · {total:g} "
                             f"{quote['currency_key']} · {names[market_id]}",
                    "capability": "economy.interact",
                    "parameters": parameters,
                })
    return options
