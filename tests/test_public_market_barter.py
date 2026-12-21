"""End-to-end public witness for finite, fractional market barter."""

from __future__ import annotations

from datetime import datetime

import pytest

from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.action_errors import ActionContractError
from world_engine.engine import WorldEngine
from world_engine.openapi_compat import PUBLIC_ACTION_OPERATION_IDS


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "public-barter.sqlite3")
    engine.ensure_campaign("c", "Public barter", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for item_id, name, price in (("bread", "Bread", 4), ("apples", "Apples", 2)):
        engine.save_item_def("c", item_id, name, base_price=price)
    engine.economy_dispatch(
        "save_market", "c",
        {"market_id": "stall", "location_id": "town", "name": "Town Stall"},
    )
    for item_id in ("bread", "apples"):
        engine.economy_dispatch(
            "set_market_item", "c", {"market_id": "stall", "item_id": item_id, "target_stock": 10},
        )
    engine.set_inventory_item("c", "location", "town", "bread", 10)
    engine.set_inventory_item("c", "character", "hero", "apples", 4)
    with engine._write_db() as db:
        now = engine._now()
        for owner_kind, owner_id, amount in (("character", "hero", 20), ("location", "town", 50)):
            db.execute(
                """INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c',?,?,?,?,?)""",
                (owner_kind, owner_id, "gp", amount, now),
            )
    engine.resolve_turn("c", mode="capabilities")
    return engine


def _turn(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key=key,
        intents=[{"capability": "economy.interact", "parameters": parameters}],
    )


def _aliased_turn(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key=key,
        intents=[{"type": "barter", "parameters": parameters}],
    )


def _qty(engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str) -> float:
    return next((float(row["qty"]) for row in engine.get_inventory_items("c", owner_kind, owner_id) if row["item_id"] == item_id), 0.0)


def test_barter_is_discoverable_and_disallows_caller_quoted_prices() -> None:
    schema = action_input_schema("economy.interact")
    assert "barter" in repr(schema)
    canonical = validate_action("economy.interact", {
        "action": "barter", "market_id": "stall", "item_id": "bread", "qty": 0.5,
        "offer_item_id": "apples", "offer_qty": 1.25,
    })
    assert canonical["offer_qty"] == 1.25
    with pytest.raises(ActionContractError):
        validate_action("economy.interact", {**canonical, "unit_price": 0})
    assert len(PUBLIC_ACTION_OPERATION_IDS) == 5


def test_public_fractional_barter_is_atomic_timed_and_idempotent(tmp_path) -> None:
    engine = _world(tmp_path)
    initial_time = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    result = _aliased_turn(engine, {
        "action": "barter", "market_id": "stall", "item_id": "bread", "qty": 1.5,
        "offer_item_id": "apples", "offer_qty": 3.0,
    }, "barter-once")

    assert result["status"] == "completed", result
    step = result["steps"][0]
    assert step["capability_id"] == "economy.interact"
    assert step["result"]["action"] == "barter"
    assert step["result"]["requested"]["qty"] == 1.5
    assert step["result"]["offered"]["qty"] == 3.0
    assert step["action_time"]["applied_minutes"] == 10
    assert _qty(engine, "character", "hero", "bread") == 1.5
    assert _qty(engine, "character", "hero", "apples") == 1.0
    assert _qty(engine, "location", "town", "bread") == 8.5
    assert _qty(engine, "location", "town", "apples") == 3.0
    assert (datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - initial_time).total_seconds() == 600
    with engine._db() as db:
        transaction = db.execute(
            "SELECT kind,metadata_json FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()
        event = db.execute(
            "SELECT event_type FROM events WHERE campaign_id='c' AND event_type='economy_barter'"
        ).fetchone()
    assert transaction["kind"] == "market_barter"
    assert event is not None

    replay = _aliased_turn(engine, {
        "action": "barter", "market_id": "stall", "item_id": "bread", "qty": 1.5,
        "offer_item_id": "apples", "offer_qty": 3.0,
    }, "barter-once")
    assert replay["idempotent_replay"] is True
    assert _qty(engine, "character", "hero", "bread") == 1.5
    assert _qty(engine, "character", "hero", "apples") == 1.0


def test_public_barter_rejects_unavailable_offer_before_mutation(tmp_path) -> None:
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    result = _turn(engine, {
        "action": "barter", "market_id": "stall", "item_id": "bread", "qty": 1,
        "offer_item_id": "missing", "offer_qty": 1,
    }, "bad-barter")
    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_campaign("c") == before
    assert _qty(engine, "character", "hero", "apples") == 4.0


def test_public_barter_reopens_replays_and_projects_no_market_private_state(tmp_path) -> None:
    engine = _world(tmp_path)
    params = {
        "action": "barter", "market_id": "stall", "item_id": "bread", "qty": 1.0,
        "offer_item_id": "apples", "offer_qty": 2.0,
    }
    first = _turn(engine, params, "barter-reopen")
    assert first["status"] == "completed"
    result = first["steps"][0]["result"]
    # Player-visible result is deliberately a receipt, not the merchant's
    # full balance, stock ledger, or owner identity.
    assert {"owner_id", "owner_kind", "market_balance", "market_stock"}.isdisjoint(result)

    reopened = WorldEngine(engine.db_path)
    assert _qty(reopened, "character", "hero", "bread") == 1.0
    assert _qty(reopened, "character", "hero", "apples") == 2.0
    replay = _turn(reopened, params, "barter-reopen")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == first["steps"]
    snapshot = reopened.economy_dispatch(
        "interact", "c", {"action": "browse", "actor_kind": "character", "actor_id": "hero", "market_id": "stall"},
    )
    assert snapshot["markets"] == [{"id": "stall", "location_id": "town", "name": "Town Stall", "currency_key": "gp", "item_count": 2}]
