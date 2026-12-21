"""HTTP qualification for persisted player rest and bounded downtime."""

from __future__ import annotations

from datetime import datetime
import importlib
import json

from fastapi.testclient import TestClient
import pytest

from world_engine import WorldEngine


def _minutes_between(before: str, after: str) -> int:
    return int((datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() // 60)


def _request(engine: WorldEngine, intent: dict, key: str) -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": "hero",
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [intent],
    }


def test_public_rest_recovers_only_eligible_resources_once_and_reopens(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "public-survival-rest-key")
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "survival.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Rest", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character(
        "c", "hero", "Hero", location="home", hp=3, max_hp=10, ac=12,
        conditions=["unconscious"],
    )
    engine.upsert_character("c", "other", "Other", location="home", hp=10, max_hp=10, ac=12)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.rules_dispatch("set_resource", "c", {
        "actor_kind": "character", "actor_id": "hero", "resource_key": "short_pool",
        "current": 1, "maximum": 5, "recovery": "short_rest", "recovery_amount": 2,
    })
    engine.rules_dispatch("set_resource", "c", {
        "actor_kind": "character", "actor_id": "hero", "resource_key": "long_pool",
        "current": 1, "maximum": 6, "recovery": "long_rest", "recovery_amount": 3,
    })
    engine.rules_dispatch("set_resource", "c", {
        "actor_kind": "character", "actor_id": "hero", "resource_key": "never_pool",
        "current": 1, "maximum": 9, "recovery": "never", "recovery_amount": 8,
    })
    engine.rules_dispatch("set_resource", "c", {
        "actor_kind": "character", "actor_id": "other", "resource_key": "private_other_pool",
        "current": 1, "maximum": 9, "recovery": "long_rest", "recovery_amount": 8,
    })
    engine.resolve_turn("c", mode="capabilities")
    headers = {"Authorization": "Bearer public-survival-rest-key"}

    with TestClient(api.app) as client:
        before = engine.get_campaign("c")["world_time"]
        short = client.post("/api/turn", headers=headers, json=_request(
            engine,
            {"type": "rules", "parameters": {"operation": "rest", "payload": {"rest_type": "short"}}},
            "short-rest-once",
        ))
        assert short.status_code == 200, short.text
        short_body = short.json()
        assert short_body["status"] == "completed"
        short_result = short_body["steps"][0]["result"]
        assert short_result["minutes"] == 60
        assert short_result["resources_recovered"] == [
            {"resource": "short_pool", "old": 1, "new": 3, "policy": "short_rest"}
        ]
        assert _minutes_between(before, engine.get_campaign("c")["world_time"]) == 60
        assert short_body["action_time"]["entries"][0]["planned_minutes"] == 60
        assert short_body["action_time"]["entries"][0]["applied_minutes"] == 60
        assert "private_other_pool" not in json.dumps(short_body)

        before_long = engine.get_campaign("c")["world_time"]
        request = _request(
            engine,
            {"type": "rules", "parameters": {"operation": "rest", "payload": {"rest_type": "long"}}},
            "long-rest-once",
        )
        long_rest = client.post("/api/turn", headers=headers, json=request)
        assert long_rest.status_code == 200, long_rest.text
        long_body = long_rest.json()
        assert long_body["status"] == "completed"
        assert long_body["steps"][0]["result"]["minutes"] == 480
        assert _minutes_between(before_long, engine.get_campaign("c")["world_time"]) == 480
        assert engine.get_character("c", "hero")["hp"] == 10
        assert "unconscious" not in engine.get_character("c", "hero")["conditions"]
        assert long_body["steps"][0]["result"]["resources_recovered"] == [
            {"resource": "long_pool", "old": 1, "new": 4, "policy": "long_rest"},
            {"resource": "short_pool", "old": 3, "new": 5, "policy": "short_rest"},
        ]
        after_long = engine.get_campaign("c")
        replay = client.post("/api/turn", headers=headers, json=request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == after_long

    reopened = WorldEngine(tmp_path / "survival.sqlite3")
    assert reopened.get_character("c", "hero")["hp"] == 10
    persisted = reopened.rules_dispatch("get_actor_rules", "c", {
        "actor_kind": "character", "actor_id": "hero",
    })["resources"]
    assert [
        {key: row[key] for key in (
            "resource_key", "current_value", "max_value", "recovery", "recovery_amount"
        )}
        for row in persisted
    ] == [
        {"resource_key": "long_pool", "current_value": 4, "max_value": 6,
         "recovery": "long_rest", "recovery_amount": 3},
        {"resource_key": "never_pool", "current_value": 1, "max_value": 9,
         "recovery": "never", "recovery_amount": 8},
        {"resource_key": "short_pool", "current_value": 5, "max_value": 5,
         "recovery": "short_rest", "recovery_amount": 2},
    ]


def test_public_downtime_is_day_bounded_and_rest_fails_closed_in_combat(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "public-survival-downtime-key")
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "downtime.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Downtime", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=8, max_hp=8, ac=12)
    engine.upsert_npc("c", "foe", "Foe", location="home", hp=8, max_hp=8, ac=10)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.resolve_turn("c", mode="capabilities")
    headers = {"Authorization": "Bearer public-survival-downtime-key"}

    with TestClient(api.app) as client:
        before = engine.get_campaign("c")["world_time"]
        for day in range(2):
            response = client.post("/api/turn", headers=headers, json=_request(
                engine, {"type": "advance_time", "parameters": {"minutes": 1440}}, f"day-{day}",
            ))
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "completed"
            assert response.json()["action_time"]["entries"][0]["applied_minutes"] == 1440
        assert _minutes_between(before, engine.get_campaign("c")["world_time"]) == 2880

        engine.start_combat("c", "fight", "home", [
            {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "foe"},
        ])
        before_combat_rest = engine.get_campaign("c")
        denied = client.post("/api/turn", headers=headers, json=_request(
            engine,
            {"type": "rules", "parameters": {"operation": "rest", "payload": {"rest_type": "long"}}},
            "combat-rest",
        ))
        assert denied.status_code in {400, 409, 422}, denied.text
        assert engine.get_campaign("c") == before_combat_rest
        with pytest.raises(ValueError, match="active combat"):
            engine.rules_dispatch("rest", "c", {
                "actor_kind": "character", "actor_id": "hero", "rest_type": "long",
            })
        assert engine.get_campaign("c") == before_combat_rest
