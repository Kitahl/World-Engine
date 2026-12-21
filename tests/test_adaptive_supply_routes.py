from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel


def _world(tmp_path, *, adaptive=True, freight=0):
    engine = WorldEngine(tmp_path / "supply.sqlite3")
    engine.ensure_campaign("c", "Adaptive supply", datetime(1492, 1, 1, tzinfo=timezone.utc).isoformat())
    economy = EconomyKernel(engine)
    for location in ("source", "dest", "other"):
        engine.upsert_location("c", location, location)
    engine.save_item_def("c", "goods", "Goods", base_price=2)
    for location in ("source", "dest"):
        economy.save_market("c", location, location, location)
        economy.set_market_item("c", location, "goods", target_stock=10)
    engine.set_inventory_item("c", "location", "source", "goods", 10)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "location", "dest", "gp", 100)
    economy.save_route("c", "old", "source", "dest", travel_hours=8, risk=0,
                       cost_per_qty=freight, carrier_owner_kind="location", carrier_owner_id="other")
    economy.save_supply_link("c", "supply", "source", "dest", "goods",
                             reorder_point=0, reorder_qty=2, source_reserve=3,
                             route_id="old", state={"route_policy": "fastest_feasible"} if adaptive else {})
    return engine, economy


def _shipments(engine):
    with engine._db() as db:
        return [dict(row) for row in db.execute("SELECT * FROM economy_shipments WHERE campaign_id='c' ORDER BY id")]


def test_existing_supply_uses_new_route_and_delivers_on_world_clock(tmp_path):
    engine, economy = _world(tmp_path)
    economy.save_route("c", "new", "source", "dest", travel_hours=2, risk=0)
    engine.advance_world("c", 60)
    shipment = _shipments(engine)[0]
    assert shipment["route_id"] == "new"
    assert shipment["status"] == "in_transit"
    assert datetime.fromisoformat(shipment["eta_world_time"]) - datetime.fromisoformat(shipment["depart_world_time"]) == timedelta(hours=2)
    engine.advance_world("c", 120)
    assert _shipments(engine)[0]["status"] == "delivered"
    with engine._db() as db:
        assert economy._inventory_qty_db(db, "c", "location", "source", "goods") == 8
        assert economy._inventory_qty_db(db, "c", "location", "dest", "goods") == 2
        assert db.execute("SELECT SUM(amount) FROM owner_balances WHERE campaign_id='c'").fetchone()[0] == pytest.approx(100)


@pytest.mark.parametrize("alternative", ["pinned", "capacity", "cost", "risk", "inactive"])
def test_route_selection_respects_existing_constraints(tmp_path, alternative):
    engine, economy = _world(tmp_path, adaptive=alternative != "pinned")
    economy.save_route("c", "new", "source", "dest", travel_hours=1,
                       capacity_qty_per_day=1 if alternative == "capacity" else 100,
                       risk=1 if alternative == "risk" else 0,
                       cost_per_qty=1000 if alternative == "cost" else 0,
                       carrier_owner_kind="location", carrier_owner_id="other",
                       active=alternative != "inactive")
    engine.advance_world("c", 60)
    assert _shipments(engine)[0]["route_id"] == "old"


def test_failed_supply_dispatch_does_not_partially_pay_merchant(tmp_path):
    engine, economy = _world(tmp_path, adaptive=False, freight=1000)
    engine.advance_world("c", 120)
    assert _shipments(engine) == []
    with engine._db() as db:
        assert economy._balance_db(db, "c", "location", "dest", "gp") == 100
        assert economy._balance_db(db, "c", "location", "source", "gp") == 0
        assert economy._inventory_qty_db(db, "c", "location", "source", "goods") == 10


def test_stockpile_link_preserves_source_reserve_and_does_not_mint_goods(tmp_path):
    engine, economy = _world(tmp_path)
    engine.set_inventory_item("c", "location", "source", "goods", 4)
    economy.save_route("c", "new", "source", "dest", travel_hours=1, risk=0)
    engine.advance_world("c", 240)
    assert len(_shipments(engine)) == 1
    with engine._db() as db:
        assert economy._inventory_qty_db(db, "c", "location", "source", "goods") == 3
        assert economy._inventory_qty_db(db, "c", "location", "dest", "goods") == 1
