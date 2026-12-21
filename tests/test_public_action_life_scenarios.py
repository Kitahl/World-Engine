"""Seeded public-API life scenarios, not a hosted-LLM narrative evaluation."""

from datetime import datetime, timedelta
import importlib

import pytest

from world_engine import WorldEngine


@pytest.mark.parametrize("days,name", [(7, "Mira the Scout"), (30, "Oren the Apprentice")])
def test_public_week_and_month_life(tmp_path, monkeypatch, record_property, days, name):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-world-engine-life-test-key")
    api = importlib.import_module("app")
    from fastapi.testclient import TestClient

    engine = WorldEngine(tmp_path / "life.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot(name, campaign_id_hint="life", idempotency_key="life-slot")
    engine.upsert_location("life", "village", "Village")
    engine.upsert_location("life", "farm", "Farm")
    engine.save_location_link("life", "village", "farm", 0.1)
    engine.save_location_link("life", "farm", "village", 0.1)
    engine.upsert_character("life", "hero", name, location="village", hp=10, max_hp=10, ac=12)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.upsert_npc("life", "merchant", "The Merchant", location="village")
    engine.save_item_def("life", "grain", "Grain", base_price=1)
    engine.economy_dispatch("save_market", "life", {"market_id": "stall", "location_id": "village", "name": "Stall"})
    engine.economy_dispatch("set_market_item", "life", {"market_id": "stall", "item_id": "grain", "target_stock": 10})
    engine.set_inventory_item("life", "location", "village", "grain", 10)
    with engine._write_db() as db:
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('life','character','hero','gp',100,?)", (engine._now(),))

    headers = {"Authorization": "Bearer isolated-world-engine-life-test-key"}
    client = TestClient(api.app)
    turn_count = 0

    def act(capability, parameters):
        nonlocal turn_count
        turn_count += 1
        response = client.post("/api/turn", headers=headers, json={
            "campaign_id": "life", "mode": "execute", "actor_kind": "character", "actor_id": "hero",
            "expected_revision": engine.get_campaign("life")["revision"],
            "idempotency_key": f"life-{turn_count}",
            "intents": [{"capability": capability, "parameters": parameters}],
        })
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "completed", body
        return body

    act("npc.dialogue.context", {"npc_id": "merchant", "topic": "Where can I work?"})
    act("economy.interact", {"action": "quote", "market_id": "stall", "item_id": "grain", "qty": 0.5})
    act("economy.interact", {"action": "buy", "market_id": "stall", "item_id": "grain", "qty": 0.5})
    act("actor.move", {"destination": "farm"})
    act("actor.move", {"destination": "village"})
    started = datetime.fromisoformat(engine.get_campaign("life")["world_time"])
    for _ in range(days):
        act("world.advance", {"minutes": 1440})
    finished = datetime.fromisoformat(engine.get_campaign("life")["world_time"])
    assert finished - started == timedelta(days=days)
    act("population.inspect", {})
    act("institutions.interact", {"action": "mission_offers"})
    reopened = WorldEngine(tmp_path / "life.sqlite3")
    assert reopened.get_campaign("life")["world_time"] == engine.get_campaign("life")["world_time"]
    assert reopened.get_character("life", "hero")["location"] == "village"
    record_property("simulated_days", days)
    record_property("successful_http_turns", turn_count)
    record_property("character", name)
    client.close()
