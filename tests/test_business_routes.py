"""Exercise authored business supply agreements and canonical cargo movement."""

import pytest

from test_player_business_controls import _turn, _world
from world_engine import WorldEngine
from world_engine.business_routes import PLAYER_SUPPLY_OFFER
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel


AGREEMENT = "mill-grain-supply"
OFFER = {PLAYER_SUPPLY_OFFER: {
    "buyer_id": "hero", "supplier_kind": "location", "supplier_id": "source",
    "max_unit_price": 1, "max_freight_per_qty": 2,
}}
ACCEPT = {"action": "set_supply_agreement", "agreement_id": AGREEMENT, "enabled": True}


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _route(economy, *, capacity=2, freight=2, carrier_kind="location", carrier_id="carrier"):
    economy.save_route(
        "c", "grain-road", "source", "town", travel_hours=1, capacity_qty_per_day=capacity,
        cost_per_qty=freight, carrier_owner_kind=carrier_kind, carrier_owner_id=carrier_id,
    )


def _supply_world(path, *, enabled=False, offer=OFFER):
    engine, slot = _world(path)
    engine.upsert_location("c", "source", "Source")
    engine.upsert_location("c", "carrier", "Carrier")
    economy = EconomyKernel(engine)
    economy.save_market("c", "mill-shop", "town", "Mill Shop", owner_kind="character", owner_id="hero")
    economy.save_market("c", "grain-market", "source", "Grain Market")
    for market_id in ("mill-shop", "grain-market"):
        economy.set_market_item("c", market_id, "grain", target_stock=0)
    engine.set_inventory_item("c", "character", "hero", "grain", 0)
    engine.set_inventory_item("c", "location", "source", "grain", 7)
    _route(economy)
    economy.save_supply_link(
        "c", AGREEMENT, "grain-market", "mill-shop", "grain", reorder_point=0,
        reorder_qty=2, source_reserve=3, route_id="grain-road", enabled=enabled, state=offer,
    )
    return engine, slot, economy


def _orders(engine, key):
    return _result(_turn(engine, "hero", {"action": "options"}, key))["supply_agreements"]


def _wait(engine, key):
    return _result(engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 60}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    ))


def _ledger(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        balances = tuple(
            economy._balance_db(db, "c", kind, owner, "gp")
            for kind, owner in (("character", "hero"), ("location", "source"), ("location", "carrier"))
        )
        stock = tuple(economy._inventory_qty_db(db, "c", kind, owner, "grain")
                      for kind, owner in (("character", "hero"), ("location", "source")))
        shipments = [tuple(row) for row in db.execute(
            """SELECT status,qty,goods_value,shipping_cost FROM economy_shipments
                WHERE campaign_id='c' AND supply_link_id=? ORDER BY id""", (AGREEMENT,),
        )]
    return balances, stock, shipments


def _denied(turn):
    assert turn["status"] == "failed", turn
    assert turn["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def test_owner_establishes_paid_agreement_and_pauses_without_cancelling_transit(tmp_path):
    path = tmp_path / "supply.sqlite3"
    engine, slot, economy = _supply_world(path)
    available, = _orders(engine, "available")
    assert not available["enabled"] and available["latest_shipment"] is None
    assert available["actions"][0]["parameters"] == ACCEPT
    assert (available["source_reserve"], available["reorder_qty"], available["max_unit_price"]) == (3, 2, 1)
    SaveSlotKernel(engine).bind_character(slot, "member")
    _denied(_turn(engine, "member", ACCEPT, "wrong-owner"))
    SaveSlotKernel(engine).bind_character(slot, "hero")

    active = _turn(engine, "hero", ACCEPT, "accept")
    assert _result(active)["agreement"]["enabled"]
    assert _ledger(engine) == ((7, 0, 0), (0, 7), [])
    _wait(engine, "dispatch")
    in_transit = _ledger(engine)
    # Hourly demand updates the canonical wholesale price before dispatch.
    price = economy.quote("c", "grain-market", "grain")["wholesale_price"] * 2
    assert in_transit[0] == pytest.approx((7 - price - 4, price, 4))
    assert in_transit[1:] == ((0, 5), [("in_transit", 2, price, 4)])
    movement = _orders(engine, "in-transit")[0]["latest_shipment"]
    assert movement["status"] == "in_transit"
    pause = {**ACCEPT, "enabled": False}
    assert not _result(_turn(engine, "hero", pause, "pause"))["agreement"]["enabled"]
    assert _ledger(engine) == in_transit
    _wait(engine, "receive")
    received = _ledger(engine)
    assert received[2] == [("delivered", 2, price, 4)]
    assert received[0] == in_transit[0]
    # Arrival precedes the hourly mill cycle, so the delivered grain becomes flour.
    assert received[1] == (0, 5)
    with engine._db() as db:
        assert economy._inventory_qty_db(db, "c", "character", "hero", "flour") == 1
    assert _orders(engine, "received")[0]["latest_shipment"]["status"] == "delivered"

    engine = WorldEngine(path)
    replay = _turn(engine, "hero", ACCEPT, "accept")
    assert replay["idempotent_replay"] is True
    assert _result(replay) == _result(active)
    _wait(engine, "next-boundary")
    assert _ledger(engine) == received


def test_preauthorization_terms_and_owner_approval_gate_every_shipment(tmp_path):
    engine, _, economy = _supply_world(tmp_path / "guard.sqlite3", enabled=True)
    before = _ledger(engine)
    _wait(engine, "authored-only")
    assert _ledger(engine) == before
    assert _result(_turn(engine, "hero", ACCEPT, "approve"))["agreement"]["enabled"]
    _route(economy, carrier_kind="character", carrier_id="hero")
    _wait(engine, "unsafe-carrier")
    assert _ledger(engine) == before
    _denied(_turn(engine, "hero", ACCEPT, "cannot-self-pay"))
    _route(economy, capacity=1, freight=1)
    _wait(engine, "binding-changed")
    assert _ledger(engine) == before
    assert not _orders(engine, "approval-stale")[0]["enabled"]
    assert _result(_turn(engine, "hero", ACCEPT, "approve-new-terms"))["changed"]
    _wait(engine, "insufficient-capacity")
    assert _ledger(engine) == before
    _denied(_turn(engine, "hero", {**ACCEPT, "agreement_id": "forged"}, "forged-agreement"))
