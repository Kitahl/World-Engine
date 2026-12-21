"""Focused public gameplay chains with PBEM policy disabled, not boundary disabled."""

from __future__ import annotations

from datetime import datetime

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "pbem-off-gameplay.sqlite3")
    engine.ensure_campaign("c", "PBEM off gameplay", "2026-01-01T00:00:00+00:00")
    engine.upsert_location("c", "a", "A", region="r")
    engine.upsert_location("c", "b", "B", region="r")
    engine.save_location_link("c", "a", "b", 1.0)
    engine.upsert_character(
        "c", "hero", "Hero", location="a", abilities={"str": 2}, resources={"gold": 4},
    )
    engine.upsert_npc("c", "guide", "Guide", location="a")
    engine.upsert_npc("c", "remote", "Remote", location="b")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    engine.save_item_def("c", "bread", "Bread", base_price=2)

    economy = EconomyKernel(engine)
    economy.save_market("c", "market_b", location_id="b", name="Market B", visibility="public")
    economy.set_market_item("c", "market_b", "bread", target_stock=2)
    engine.set_inventory_item("c", "location", "b", "bread", 2)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 20)
        economy._set_balance_db(db, "c", "location", "b", "gp", 0)
    return engine


def _turn(engine: WorldEngine, intents, key: str, *, mode: str = "execute"):
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=intents,
        idempotency_key=key,
        mode=mode,
        enforce_pbem=True,
        pbem_policy_enabled=False,
    )


def _intent(intent_id: str, capability: str, parameters: dict) -> list[dict]:
    return [{"intent_id": intent_id, "capability": capability, "parameters": parameters}]


def test_dialogue_move_trade_wait_and_context_reopen_work_with_policy_off(tmp_path):
    engine = _engine(tmp_path)

    dialogue = _turn(engine, _intent("talk", "npc.dialogue.context", {"npc_id": "guide"}), "talk")
    assert dialogue["status"] == "completed"
    assert dialogue["pbem"]["enforced"] is False
    assert dialogue["public_boundary_enforced"] is True

    moved = _turn(engine, _intent("move", "actor.move", {"destination": "b"}), "move")
    assert moved["status"] == "completed"
    assert moved["action_time"]["enabled"] is True
    assert moved["action_time"]["entries"][0]["applied_minutes"] > 0
    assert engine.get_character("c", "hero")["location"] == "b"

    quoted = _turn(
        engine,
        _intent("quote", "economy.interact", {"action": "quote", "market_id": "market_b", "item_id": "bread"}),
        "quote",
    )
    assert quoted["status"] == "completed"
    assert quoted["steps"][0]["result"]["item_id"] == "bread"

    bought = _turn(
        engine,
        _intent("buy", "economy.interact", {"action": "buy", "market_id": "market_b", "item_id": "bread", "qty": 1}),
        "buy",
    )
    assert bought["status"] == "completed"
    assert bought["steps"][0]["result"]["actor_id"] == "hero"

    before_wait = engine.get_campaign("c")["world_time"]
    waited = _turn(engine, _intent("wait", "world.advance", {"minutes": 2}), "wait")
    assert waited["status"] == "completed"
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) > datetime.fromisoformat(before_wait)

    reopened = WorldEngine(engine.db_path)
    assert reopened.get_character("c", "hero")["location"] == "b"
    with reopened._db() as db:
        bread = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id=? AND owner_kind=?
               AND owner_id=? AND item_id=?""",
            ("c", "character", "hero", "bread"),
        ).fetchone()
        balance = EconomyKernel(reopened)._balance_db(
            db, "c", "character", "hero", "gp",
        )
    assert bread is not None and float(bread["qty"]) == 1.0
    assert balance < 20


def test_public_rules_check_still_uses_server_derived_actor_state(tmp_path):
    engine = _engine(tmp_path)
    result = _turn(engine, _intent("check", "rules.check", {"ability": "str"}), "server-check")
    assert result["status"] == "completed"
    assert result["steps"][0]["status"] == "completed"
    assert result["pbem"]["enforced"] is False


def test_invalid_local_target_is_rejected_by_public_boundary_when_policy_off(tmp_path):
    engine = _engine(tmp_path)
    revision_before = engine.get_campaign("c")["revision"]
    result = _turn(
        engine,
        _intent("remote", "npc.dialogue.context", {"npc_id": "remote"}),
        "invalid-target",
    )
    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "rejected_by_action_boundary"
    assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_campaign("c")["revision"] == revision_before


def test_off_policy_catalog_still_advertises_only_public_contract(tmp_path):
    engine = _engine(tmp_path)
    catalog = engine.resolve_turn(
        "c", mode="capabilities", enforce_pbem=True, pbem_policy_enabled=False,
    )
    ids = {entry["capability_id"] for entry in catalog["capabilities"]}
    assert catalog["public_boundary_enforced"] is True
    assert catalog["pbem"]["enforced"] is False
    assert "economy.interact" in ids
    assert "world.state.set" not in ids
