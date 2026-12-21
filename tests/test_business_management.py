"""Verify owned market management against canonical quotes and trade ledgers."""

import pytest

from test_player_business_controls import _turn, _world
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel


MARKET = "mill-shop"
PRICE_CHANGE = {
    "action": "set_market_prices", "market_id": MARKET,
    "buy_markup": 2, "sell_discount": 0.75,
}


def _result(packet):
    assert packet["status"] == "completed", packet
    return packet["steps"][0]["result"]


def _ledger(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return tuple(
            (economy._balance_db(db, "c", "character", actor, "gp"),
             economy._inventory_qty_db(db, "c", "character", actor, "flour"))
            for actor in ("hero", "member")
        )


def _trade(engine, action, qty):
    return _result(engine.resolve_turn(
        "c", actor_kind="character", actor_id="member", mode="execute",
        intents=[{"capability": "economy.interact", "parameters": {
            "action": action, "market_id": MARKET, "item_id": "flour", "qty": qty,
        }}], enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=f"trade-{action}",
    ))


def _market(engine):
    return next(
        market for market in _result(_turn(engine, "hero", {"action": "options"}, "inspect-prices"))["markets"]
        if market["market_id"] == MARKET
    )


def test_owner_prices_change_later_trade_without_moving_existing_stock_or_funds(tmp_path):
    path = tmp_path / "prices.sqlite3"
    engine, slot = _world(path)
    economy = EconomyKernel(engine)
    economy.save_market("c", MARKET, "town", "Mill Shop", owner_kind="character", owner_id="hero")
    economy.set_market_item("c", MARKET, "flour", target_stock=0)
    with engine._write_db() as db:
        economy._set_inventory_qty_db(db, "c", "character", "hero", "flour", 8)
        economy._set_balance_db(db, "c", "character", "member", "gp", 20)

    market = _market(engine)
    assert market["quotes"][0]["stock"] == 8
    assert market["quotes"][0]["buy_price"] == 3
    assert len(market["actions"]) == 2
    assert market["actions"][0]["parameters"] == {**PRICE_CHANGE, "buy_markup": 0.9, "sell_discount": 0.45}
    before = _ledger(engine)
    world_time = engine.get_campaign("c")["world_time"]
    mutation = _turn(engine, "hero", PRICE_CHANGE, "reprice")
    receipt = _result(mutation)
    assert (receipt["previous_buy_markup"], receipt["previous_sell_discount"]) == (1, 0.5)
    assert receipt["status"] == "market_prices_updated" and receipt["changed"]
    assert receipt["quotes"] == [{"item_id": "flour", "name": "Flour", "stock": 8, "buy_price": 6, "sell_price": 2.25}]
    assert _ledger(engine) == before == ((7, 8), (20, 0))
    assert engine.get_campaign("c")["world_time"] == world_time

    slots = SaveSlotKernel(engine)
    slots.bind_character(slot, "member")
    assert _trade(engine, "buy", 2)["total"] == 12
    assert _ledger(engine) == ((19, 6), (8, 2))
    assert _trade(engine, "sell", 1)["total"] == 2.25
    after = _ledger(engine)
    assert after == ((16.75, 7), (10.25, 1))
    slots.bind_character(slot, "hero")

    engine = WorldEngine(path)
    replay = _turn(engine, "hero", PRICE_CHANGE, "reprice")
    assert replay["idempotent_replay"] is True
    assert _result(replay) == receipt
    assert _ledger(engine) == after
    assert _result(_turn(engine, "hero", PRICE_CHANGE, "no-change"))["changed"] is False
    assert _ledger(engine) == after


def test_market_prices_require_local_ownership_and_valid_canonical_quotes(tmp_path):
    engine, slot = _world(tmp_path / "pricing-guard.sqlite3")
    economy = EconomyKernel(engine)
    engine.upsert_location("c", "remote", "Remote")
    economy.save_market("c", MARKET, "town", "Mill Shop", owner_kind="character", owner_id="hero")
    economy.save_market("c", "remote-shop", "remote", "Remote Shop", owner_kind="character", owner_id="hero")
    economy.save_market("c", "town-shop", "town", "Town Shop")
    for market_id in ("remote-shop", "town-shop"):
        denied = _turn(engine, "hero", {**PRICE_CHANGE, "market_id": market_id}, f"try-{market_id}")
        assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    slots = SaveSlotKernel(engine)
    slots.bind_character(slot, "member")
    denied = _turn(engine, "member", PRICE_CHANGE, "non-owner")
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    slots.bind_character(slot, "hero")

    with pytest.raises(ActionContractError, match="ACTION_SCHEMA_INVALID"):
        _turn(engine, "hero", {**PRICE_CHANGE, "buy_markup": 0.5}, "invalid-spread")
    engine.save_item_def("c", "expensive", "Expensive", base_price=EconomyKernel.MAX_PRICE)
    economy.set_market_item("c", MARKET, "expensive", target_stock=0)
    overflow = _turn(engine, "hero", PRICE_CHANGE, "invalid-quote")
    assert overflow["status"] == "failed", overflow
    stored = economy.get_market("c", MARKET)
    assert (stored["buy_markup"], stored["sell_discount"]) == (1, 0.5)
    assert stored["quotes"][0]["buy_price"] == EconomyKernel.MAX_PRICE
