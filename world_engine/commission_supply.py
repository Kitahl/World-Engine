"""Narrow authority for town-funded restocking on existing hourly supply links."""

from hashlib import sha256

from .public_visibility import is_publicly_visible
from .commission_recipes import stock_visible_db


def _pending_orders(engine, db, cid, market_id):
    # A later preparation or cancellation supersedes the placement receipt.
    # Only consider a living customer's latest receipt, never an old order.
    rows = db.execute(
        """SELECT t.metadata_json FROM economy_transactions t
        JOIN characters c ON c.campaign_id=t.campaign_id AND c.id=t.actor_id
        WHERE t.campaign_id=? AND t.kind='workshop_commission'
          AND t.actor_kind='character' AND t.market_id=?
          AND c.status='alive' AND c.hp>0
          AND CASE WHEN json_valid(t.metadata_json)
                   THEN json_extract(t.metadata_json,'$.status')='ordered' END
          AND t.id=(SELECT x.id FROM economy_transactions x
             WHERE x.campaign_id=t.campaign_id AND x.actor_kind='character'
             AND x.actor_id=t.actor_id AND x.kind='workshop_commission'
             ORDER BY x.id DESC LIMIT 1)
        ORDER BY t.id LIMIT 16""",
        (cid, market_id),
    )
    for row in rows:
        yield engine._loads(row[0])


def resolve_restock_db(eco, db, cid, link, when):
    """Resolve a shortfall after consumption. Never automate a character's wallet."""
    from .commissions import _terms, _worker

    engine = eco.e
    item = link["item_id"]
    dest, dest_item = eco._market_item_db(db, cid, link["dest_market_id"], item)
    here = dest["location_id"]
    if eco._inventory_qty_db(db, cid, "location", here, item) >= link["reorder_point"]:
        return
    source, source_item = eco._market_item_db(db, cid, link["source_market_id"], item)
    origin = source["location_id"]
    if not all(stock_visible_db(engine, db, cid, ("location", site), item) for site in (origin, here)):
        return
    for market, listing in ((source, source_item), (dest, dest_item)):
        if (
            market["visibility"] != "public"
            or market["owner_kind"] != "location"
            or market["owner_id"] != market["location_id"]
            or market["currency_key"] != "gp"
            or not is_publicly_visible(engine._loads(market["state_json"]))
            or not is_publicly_visible(engine._loads(listing["state_json"]))
        ):
            return
    if (
        not link["route_id"]
        or not link["settle"]
        or here == origin
        or link["source_reserve"] < link["reorder_point"]
        or link["reorder_qty"] != 2 * link["reorder_point"]
    ):
        return
    edge = db.execute(
        """SELECT metadata_json, travel_hours FROM location_links
        WHERE campaign_id=? AND from_id=? AND to_id=?""",
        (cid, origin, here),
    ).fetchone()
    if not edge:
        return
    road = engine._loads(edge["metadata_json"])
    route = eco._route_details_db(db, cid, origin, here, link["route_id"])
    state = engine._loads(route["state_json"])
    if (
        not is_publicly_visible(state)
        or state.get("travel_closed")
        or not is_publicly_visible(road)
        or road.get("travel_closed")
        or road.get("travel_modes_only")
        or road.get("travel_toll_gp")
        or "travel_permit_item" in road
        or route["risk"]
        or route["cost_per_qty"]
        or route["travel_hours"] <= 0
        or route["travel_hours"] != edge["travel_hours"]
    ):
        return
    for order in _pending_orders(engine, db, cid, dest["id"]):
        if (
            order["destination_id"] != origin
            or order["first_inputs"].get(item) != link["reorder_point"]
        ):
            continue
        try:
            terms = _terms(
                engine, db, cid, {"id": order["customer_id"]}, dest, when=when
            )
            if not all(order.get(k) == v for k, v in terms.items()):
                continue
            _worker(engine, db, cid, order, when=when)
        except (KeyError, TypeError, ValueError):
            continue
        # Each order may trigger at most one shipment per input. Even if the
        # customer drains the shared stock again, the town cannot buy forever.
        identity = engine._dumps([cid, dest["id"], order["order_id"], item])
        shipment = "restock:" + sha256(identity.encode()).hexdigest()[:40]
        if db.execute(
            "SELECT 1 FROM economy_shipments WHERE campaign_id=? AND id=?",
            (cid, shipment),
        ).fetchone():
            continue
        # Keep two shifts funded and decline prices above twice base value.
        return (
            source,
            dest,
            {"shipment_id": shipment, "reserve_balance": 2 * order["wage_gp"]},
        )


def shortage_guidance_db(engine, db, cid, order, economy):
    """Only describe visible missing materials and the town's own inbound stock."""
    site = order["location_id"]
    for item, required in sorted(order["first_inputs"].items()):
        if economy._inventory_qty_db(db, cid, "location", site, item) >= required:
            continue
        row = db.execute(
            "SELECT name,metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
            (cid, item),
        ).fetchone()
        if not row or not is_publicly_visible(engine._loads(row["metadata_json"])):
            continue
        incoming = db.execute(
            """SELECT 1 FROM economy_shipments s JOIN economy_supply_links l
             ON l.campaign_id=s.campaign_id AND l.id=s.supply_link_id
             WHERE s.campaign_id=? AND s.status='in_transit' AND s.item_id=?
             AND s.to_owner_kind='location' AND s.to_owner_id=? AND l.dest_market_id=?
             AND CASE WHEN json_valid(l.state_json) THEN json_extract(l.state_json,'$.workshop_restock_v1')=1 END LIMIT 1""",
            (cid, item, site, order["source_market_id"]),
        ).fetchone()
        if incoming:
            return f"Short of {row['name']}. Supplies are in transit. Check after the next hourly delivery update."
        market = db.execute(
            """SELECT i.demand_pressure FROM economy_market_items i
            JOIN economy_markets m ON m.campaign_id=i.campaign_id AND m.id=i.market_id
            WHERE i.campaign_id=? AND i.market_id=? AND i.item_id=? AND i.enabled=1
            AND m.active=1 AND m.visibility='public'""",
            (cid, order["source_market_id"], item),
        ).fetchone()
        pressure = " Local demand has gone unmet." if market and market[0] > 0 else ""
        return f"Short of {row['name']}.{pressure} Check the local market, wait for supplies or cancel."
    return "Workshop lacks materials"
