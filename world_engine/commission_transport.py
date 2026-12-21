"""Dispatch commissioned goods into destination stock for a separate local pickup."""

from datetime import datetime
from hashlib import sha256

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible, public_location


def status_db(db, cid, order):
    row = db.execute(
        "SELECT status FROM economy_shipments WHERE campaign_id=? AND id=?",
        (cid, order["shipment_id"]),
    ).fetchone()
    if not row:
        raise ValueError("Commission shipment unavailable")
    return row[0]


def route_db(engine, db, cid, order, *, when=None):
    """Check the exact offer and live road without requiring finished stock."""
    economy = EconomyKernel(engine)
    when = when or economy._campaign_time_db(db, cid)
    owner = order["owner_kind"], order["owner_id"]
    start, end = order["location_id"], order["destination_id"]
    if db.execute(
        "SELECT 1 FROM economy_config WHERE campaign_id=? AND enabled=0", (cid,)
    ).fetchone():
        raise ValueError("Freight scheduling is disabled")
    qty = economy._number(
        "quantity",
        order["quantity"],
        minimum=0,
        strict_minimum=True,
        maximum=economy.MAX_QUANTITY,
    )
    market = db.execute(
        """SELECT currency_key,state_json FROM economy_markets WHERE campaign_id=? AND id=?
           AND owner_kind=? AND owner_id=? AND location_id=? AND active=1 AND visibility='public'""",
        (cid, order["source_market_id"], *owner, start),
    ).fetchone()
    if (
        not market
        or not is_publicly_visible(engine._loads(market["state_json"]))
        or owner == ("character", order["customer_id"])
        or (
            owner[0] != "faction"
            and economy._owner_location_db(db, cid, *owner) != start
        )
    ):
        raise ValueError("Commission supplier unavailable")
    customer = order["customer_id"]
    edge = db.execute(
        """SELECT l.metadata_json,a.state_json AS origin,b.state_json AS destination
           FROM location_links l
           JOIN locations a ON a.campaign_id=l.campaign_id AND a.id=l.from_id
           JOIN locations b ON b.campaign_id=l.campaign_id AND b.id=l.to_id
           JOIN characters c ON c.campaign_id=l.campaign_id AND c.id=? AND c.status='alive' AND c.hp>0
           WHERE l.campaign_id=? AND l.from_id=? AND l.to_id=?""",
        (customer, cid, start, end),
    ).fetchone()
    if (
        not edge
        or start == end
        or not public_location(engine._loads(edge["origin"]))
        or not public_location(engine._loads(edge["destination"]))
        or not engine._actor_can_enter_location_db(db, cid, "character", customer, end)
    ):
        raise ValueError("Commission destination unavailable")
    metadata = engine._loads(edge["metadata_json"])
    if (
        not is_publicly_visible(metadata)
        or metadata.get("travel_closed")
        or metadata.get("travel_modes_only")
        or metadata.get("travel_toll_gp")
    ):
        raise ValueError("Commission road unavailable")
    if "travel_permit_item" in metadata:
        permit = metadata["travel_permit_item"]
        if (
            not isinstance(permit, str)
            or economy._inventory_qty_db(db, cid, "character", customer, permit) < 1
        ):
            raise ValueError("Commission road unavailable")
    route = db.execute(
        """SELECT * FROM economy_routes WHERE campaign_id=? AND from_location_id=? AND to_location_id=?
           AND active=1 AND travel_hours>0 AND id=? AND risk=0 AND cost_per_qty=0""",
        (cid, start, end, order["route_id"]),
    ).fetchone()
    state = engine._loads(route["state_json"]) if route else None
    if not route or not is_publicly_visible(state) or state.get("travel_closed"):
        raise ValueError("No available direct freight route")
    if (
        economy._route_capacity_available_db(
            db, cid, route["id"], when, route["capacity_qty_per_day"]
        )
        < qty
    ):
        raise ValueError("Insufficient freight capacity")
    return {**dict(route), "currency_key": market["currency_key"]}


def dispatch_db(engine, db, cid, revision, when, order, emit=None):
    """Run at the current campaign time inside the order's transaction.

    The pilot uses free freight. Order payment belongs to the
    caller. The economy resolves arrival or loss on the first hour at/after ETA.
    """
    economy = EconomyKernel(engine)
    when = economy._utc(datetime.fromisoformat(when) if isinstance(when, str) else when)
    if when != economy._campaign_time_db(db, cid):
        raise ValueError("Commission departure must use current world time")
    owner = order["owner_kind"], order["owner_id"]
    start, end = order["location_id"], order["destination_id"]
    shipment_id = "commission:" + sha256(order["order_id"].encode()).hexdigest()[:40]
    if db.execute(
        "SELECT 1 FROM economy_shipments WHERE campaign_id=? AND id=?",
        (cid, shipment_id),
    ).fetchone():
        raise ValueError("Commission already dispatched")
    route = route_db(engine, db, cid, order)
    db.execute("SAVEPOINT commission_dispatch")
    try:
        result = economy._create_shipment_db(
            db,
            cid,
            shipment_id,
            from_owner_kind=owner[0],
            from_owner_id=owner[1],
            to_owner_kind="location",
            to_owner_id=end,
            from_location_id=start,
            to_location_id=end,
            item_id=order["output_item_id"],
            qty=order["quantity"],
            route_id=route["id"],
            currency_key=route["currency_key"],
            goods_value=0,
            state={"commission_order_id": order["order_id"]},
        )
        if emit:
            emit(
                "economy_shipment_departed",
                "Commission dispatched",
                result,
                start,
                when,
            )
        else:
            engine._insert_event(
                db,
                cid,
                revision,
                "economy_shipment_departed",
                "Commission dispatched",
                region=start,
                payload={"shipment_id": shipment_id},
                world_time_override=when.isoformat(),
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="character",
                principal_id=order["customer_id"],
            )
    except BaseException:
        db.execute("ROLLBACK TO commission_dispatch")
        raise
    finally:
        db.execute("RELEASE commission_dispatch")
    return shipment_id
