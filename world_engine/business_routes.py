"""Resolve terms of explicitly offered player-owned supply links."""

from collections.abc import Mapping


PLAYER_SUPPLY_OFFER = "player_supply_agreement_v1"
PLAYER_SUPPLY_APPROVAL = "player_supply_agreement_approval"
_OFFER_FIELDS = {"buyer_id", "supplier_kind", "supplier_id", "max_unit_price", "max_freight_per_qty"}


def resolve_player_supply_db(economy, db, campaign_id, link, state):
    """Validate a pinned, paid supplier offer and its current binding."""
    offer = state.get(PLAYER_SUPPLY_OFFER)
    if (
        not isinstance(offer, Mapping) or set(offer) != _OFFER_FIELDS
        or state.get("route_policy", "pinned") != "pinned" or not link["route_id"] or not link["settle"]
    ):
        raise ValueError("supply agreement is unavailable")
    item_id = str(link["item_id"])
    source, _ = economy._market_item_db(db, campaign_id, link["source_market_id"], item_id)
    dest, _ = economy._market_item_db(db, campaign_id, link["dest_market_id"], item_id)
    buyer = ("character", dest["owner_id"])
    supplier = (source["owner_kind"], source["owner_id"])
    if (
        source["visibility"] != "public" or source["location_id"] == dest["location_id"]
        or source["currency_key"] != dest["currency_key"] or buyer == supplier
        or dest["owner_kind"] != buyer[0] or dest["owner_id"] != offer["buyer_id"]
        or supplier != (offer["supplier_kind"], offer["supplier_id"])
    ):
        raise ValueError("supply agreement is unavailable")
    if not db.execute(
        "SELECT 1 FROM characters WHERE campaign_id=? AND id=? AND status='alive' AND hp>0",
        (campaign_id, buyer[1]),
    ).fetchone():
        raise ValueError("supply agreement is unavailable")
    economy._validate_owner_db(db, campaign_id, *supplier)
    supplier_location = economy._owner_location_db(db, campaign_id, *supplier)
    if supplier_location is not None and supplier_location != source["location_id"]:
        raise ValueError("supply agreement is unavailable")
    route = economy._route_details_db(db, campaign_id, source["location_id"], dest["location_id"], link["route_id"])
    cap = economy.MAX_PRICE
    max_unit = economy._number("maximum goods unit price", offer["max_unit_price"], minimum=0.0, maximum=cap, strict_minimum=True)
    max_freight = economy._number("maximum freight unit price", offer["max_freight_per_qty"], minimum=0.0, maximum=cap)
    freight = economy._number("freight unit price", route["cost_per_qty"], minimum=0.0, maximum=cap)
    carrier = (route["carrier_owner_kind"], route["carrier_owner_id"])
    if freight > max_freight or (freight > 0 and (not all(carrier) or carrier == buyer)):
        raise ValueError("supply agreement is unavailable")
    if freight > 0:
        economy._validate_owner_db(db, campaign_id, *carrier)
    limits = {"max_unit_price": max_unit, "max_freight_per_qty": max_freight}
    fingerprint = economy._canonical_fingerprint({
        "buyer": buyer, "supplier": supplier, "currency_key": source["currency_key"],
        "terms": limits, "carrier": carrier,
        "link": {key: link[key] for key in ("id", "source_market_id", "dest_market_id", "item_id",
                                           "reorder_point", "reorder_qty", "source_reserve", "route_id")},
        "route": {key: route[key] for key in ("from_location_id", "to_location_id", "travel_hours",
                                             "capacity_qty_per_day", "risk", "cost_per_qty")},
    })
    return source, dest, route, limits, fingerprint
