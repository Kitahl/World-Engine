"""Trace one commissioned batch through the normal hourly delivery ledger."""

import pytest

from world_engine import WorldEngine
from world_engine.commission_transport import dispatch_db, route_db, status_db
from world_engine.economy import EconomyKernel


def _scene(tmp_path):
    engine = WorldEngine(tmp_path / "orders.sqlite3")
    engine.ensure_campaign("c", "Orders", "2026-01-01T00:15:00+00:00")
    engine.upsert_location("c", "mill", "Mill")
    engine.upsert_location("c", "town", "Town")
    engine.save_location_link("c", "mill", "town", 1)
    engine.upsert_character("c", "hero", "Hero", location="mill", hp=10, max_hp=10)
    engine.save_item_def("c", "tools", "Tools")
    economy = EconomyKernel(engine)
    economy.save_market("c", "shop", "mill", "Shop")
    economy.save_route(
        "c", "road", "mill", "town", travel_hours=1, capacity_qty_per_day=2
    )
    return engine, dict(
        order_id="pair",
        source_market_id="shop",
        owner_kind="location",
        owner_id="mill",
        location_id="mill",
        destination_id="town",
        customer_id="hero",
        route_id="road",
        output_item_id="tools",
        quantity=2,
    )


def _stock(engine, db):
    return tuple(
        EconomyKernel(engine)._inventory_qty_db(db, "c", kind, owner, "tools")
        for kind, owner in (
            ("location", "mill"),
            ("location", "town"),
            ("character", "hero"),
        )
    )


def test_dispatch_and_reopen_deliver_once_to_local_stock_without_payment(tmp_path):
    engine, order = _scene(tmp_path)
    with engine._write_db() as db:
        assert _stock(engine, db) == (0, 0, 0)
        assert route_db(engine, db, "c", order)["id"] == "road"
        now = EconomyKernel(engine)._campaign_time_db(db, "c")
        with pytest.raises(ValueError, match="inventory"):
            dispatch_db(engine, db, "c", 1, now, order)
    engine.set_inventory_item("c", "location", "mill", "tools", 2)
    with engine._write_db() as db:
        rev = engine._next_revision(db, "c")
        order["shipment_id"] = dispatch_db(engine, db, "c", rev, now, order)
        assert status_db(db, "c", order) == "in_transit"
        assert _stock(engine, db) == (0, 0, 0)
        assert tuple(
            db.execute(
                "SELECT goods_value,shipping_cost,eta_world_time FROM economy_shipments"
            ).fetchone()
        ) == (0, 0, "2026-01-01T01:15:00+00:00")
        with pytest.raises(ValueError, match="already dispatched"):
            dispatch_db(engine, db, "c", rev, now, order)
        with pytest.raises(ValueError, match="capacity"):
            route_db(engine, db, "c", order)
    # A later closure stops new departures without undoing a shipment in flight.
    engine.save_location_link("c", "mill", "town", 1, metadata={"travel_closed": True})
    engine.advance_world("c", 60)
    engine = WorldEngine(engine.db_path)
    with engine._db() as db:
        assert status_db(db, "c", order) == "in_transit"
        assert _stock(engine, db) == (0, 0, 0)
    engine.advance_world("c", 45)
    with engine._db() as db:
        assert status_db(db, "c", order) == "delivered"
        assert _stock(engine, db) == (0, 2, 0)


def test_invalid_supplier_pinned_route_and_failed_event_preserve_goods(tmp_path):
    engine, order = _scene(tmp_path)
    engine.set_inventory_item("c", "location", "mill", "tools", 2)
    EconomyKernel(engine).save_route(
        "c", "risky", "mill", "town", travel_hours=1, risk=0.5
    )

    def fail(*args):
        raise RuntimeError("event unavailable")

    with engine._write_db() as db:
        now = EconomyKernel(engine)._campaign_time_db(db, "c")
        for change in (
            dict(owner_id="town"),
            dict(route_id="risky"),
            dict(destination_id="mill"),
            dict(customer_id="absent"),
            dict(quantity=3),
            dict(route_id="absent"),
        ):
            with pytest.raises(ValueError):
                dispatch_db(engine, db, "c", 1, now, {**order, **change})
        with pytest.raises(RuntimeError, match="event unavailable"):
            dispatch_db(engine, db, "c", 1, now, order, emit=fail)
        assert _stock(engine, db) == (2, 0, 0)
        assert not db.execute("SELECT 1 FROM economy_shipments").fetchone()
    engine.save_location_link("c", "mill", "town", 1, metadata={"travel_closed": True})
    with engine._write_db() as db:
        with pytest.raises(ValueError, match="road"):
            dispatch_db(engine, db, "c", 1, now, order)
        assert _stock(engine, db) == (2, 0, 0)
