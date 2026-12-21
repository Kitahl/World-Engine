"""Authenticated public-path qualification for the registered survival action."""

from __future__ import annotations

from datetime import datetime
import importlib

from fastapi.testclient import TestClient
import pytest

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema
from world_engine.player_survival import PlayerSurvivalKernel


def _turn(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": "hero",
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [
            {
                "capability": "player.survival.interact",
                "parameters": parameters,
            }
        ],
    }


def _minutes_between(before: str, after: str) -> int:
    return int(
        (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
        // 60
    )


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "registered-survival-test-key")
    monkeypatch.delenv("WORLD_ENGINE_PBEM_ENABLED", raising=False)
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    engine = WorldEngine(tmp_path / "registered-survival.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Survival", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "camp", "Camp")
    engine.upsert_character("c", "hero", "Hero", location="camp", hp=8, max_hp=8)
    engine.upsert_character("c", "other", "Other", location="camp", hp=8, max_hp=8)
    engine.upsert_npc("c", "foe", "Foe", location="camp", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.save_item_def(
        "c", "ration", "Ration", metadata={"survival": {"nutrition": 20, "hydration": 5}}
    )
    engine.save_item_def(
        "c", "foreign-ration", "Foreign ration", metadata={"survival": {"nutrition": 20}}
    )
    engine.set_inventory_item("c", "character", "hero", "ration", 2)
    engine.set_inventory_item("c", "character", "other", "foreign-ration", 1)
    PlayerSurvivalKernel(engine).configure(
        "c",
        "hero",
        initial={"hunger": 50, "thirst": 10},
        config={
            "hunger_per_hour": 2,
            "thirst_per_hour": 3,
            "fatigue_per_hour": 4,
            "exposure_per_hour": 0,
        },
    )
    return api, engine


def test_registered_survival_public_contract_status_consume_replay_and_reopen(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer registered-survival-test-key"}

    with TestClient(api.app) as client:
        catalog = client.post(
            "/api/turn",
            headers=headers,
            json={
                "campaign_id": "c",
                "mode": "capabilities",
                "actor_kind": "character",
                "actor_id": "hero",
                "intents": [],
                "idempotency_key": "survival-catalog",
            },
        )
        assert catalog.status_code == 200, catalog.text
        if catalog.json()["catalog_delivery"] == "index":
            index = catalog.json()
            assert any(c["capability_id"] == "player.survival.interact" for c in index["capabilities"])
            catalog = client.post("/api/turn", headers=headers, json={
                "campaign_id": "c", "mode": "capabilities", "actor_kind": "character",
                "actor_id": "hero", "capability_ids": ["player.survival.interact"],
                "idempotency_key": "survival-details",
            })
            assert catalog.status_code == 200, catalog.text
            assert catalog.json()["catalog_delivery"] == "selected"
            assert catalog.json()["catalog_hash"] == index["catalog_hash"]
        manifest = next(
            row
            for row in catalog.json()["capabilities"]
            if row["capability_id"] == "player.survival.interact"
        )
        assert manifest["input_schema"] == action_input_schema("player.survival.interact")
        assert manifest["metadata"]["combat_availability"] == "unavailable"
        assert catalog.json()["pbem"]["enforced"] is False

        before_status = engine.get_campaign("c")
        status = client.post(
            "/api/turn", headers=headers, json=_turn(engine, {"action": "status"}, "survival-status")
        )
        assert status.status_code == 200, status.text
        status_body = status.json()
        assert status_body["status"] == "completed"
        assert status_body["steps"][0]["result"] == {
            "version": "WE-PLAYER-SURVIVAL-1.0",
            "action": "status",
            "survival": {"enabled": True, "hunger": 50, "thirst": 10, "fatigue": 0, "exposure": 0},
        }
        assert engine.get_campaign("c") == before_status
        assert status_body["action_time"]["entries"][0]["applied_minutes"] == 0

        before_consume = engine.get_campaign("c")
        consume_request = _turn(
            engine, {"action": "consume", "item_id": "ration", "quantity": 1}, "survival-consume"
        )
        consumed = client.post("/api/turn", headers=headers, json=consume_request)
        assert consumed.status_code == 200, consumed.text
        body = consumed.json()
        assert body["status"] == "completed"
        assert body["steps"][0]["result"]["action"] == "consume"
        assert body["steps"][0]["result"]["consumed_quantity"] == 1
        assert body["action_time"]["entries"][0]["planned_minutes"] == 1
        assert body["action_time"]["entries"][0]["applied_minutes"] == 1
        assert _minutes_between(before_consume["world_time"], engine.get_campaign("c")["world_time"]) == 1
        assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 1
        # The provider consumes first; the router then owns the exact one-minute
        # advance, which runs the authoritative survival simulation callback.
        state = PlayerSurvivalKernel(engine).status_for_actor(
            "c", actor_kind="character", actor_id="hero"
        )
        assert state == pytest.approx(
            {"enabled": True, "hunger": 30 + 2 / 60, "thirst": 5 + 3 / 60, "fatigue": 4 / 60, "exposure": 0},
            abs=1e-6,
        )

        after_consume = engine.get_campaign("c")
        replay = client.post("/api/turn", headers=headers, json=consume_request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == after_consume
        assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 1

        for item_id in ("foreign-ration", "missing-ration"):
            denied = client.post(
                "/api/turn",
                headers=headers,
                json=_turn(engine, {"action": "consume", "item_id": item_id}, f"foreign-{item_id}"),
            )
            assert denied.status_code == 200, denied.text
            error = denied.json()["steps"][0]["error"]
            assert error["stage"] == "availability"
            assert error["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"

        for index, parameters in enumerate((
            {"action": "consume", "item_id": "ration", "nutrition": 999},
            {"action": "forged", "item_id": "ration"},
        )):
            forged = client.post(
                "/api/turn", headers=headers, json=_turn(engine, parameters, f"forged-{index}")
            )
            assert forged.status_code == 422, forged.text
            assert forged.json()["detail"]["code"] == "ACTION_SCHEMA_INVALID"
            assert forged.json()["detail"]["stage"] == "schema"

        engine.start_combat(
            "c", "survival-combat", "camp",
            [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "foe"}],
        )
        before_combat = engine.get_campaign("c")
        combat = client.post(
            "/api/turn",
            headers=headers,
            json=_turn(engine, {"action": "consume", "item_id": "ration"}, "survival-combat"),
        )
        assert combat.status_code == 200, combat.text
        assert combat.json()["steps"][0]["error"] == {
            "code": "ACTION_CAPABILITY_UNAVAILABLE",
            "stage": "availability",
            "retryable": True,
            "recovery": {"action": "refresh_authorized_state_and_replan"},
        }
        assert engine.get_campaign("c") == before_combat

    reopened = WorldEngine(tmp_path / "registered-survival.sqlite3")
    assert PlayerSurvivalKernel(reopened).status_for_actor(
        "c", actor_kind="character", actor_id="hero"
    ) == pytest.approx(
        {"enabled": True, "hunger": 30 + 2 / 60, "thirst": 5 + 3 / 60, "fatigue": 4 / 60, "exposure": 0},
        abs=1e-6,
    )


@pytest.mark.parametrize("climate,weather", [("arctic", "cold_snap"), ("desert", "heatwave")])
def test_public_weather_exposure_fatigue_and_shelter_reopen(tmp_path, monkeypatch, climate, weather):
    api, engine = _world(tmp_path, monkeypatch)
    engine.upsert_location("c", "camp", "Exposed camp", tags=["outdoors"])
    engine.upsert_location("c", "shelter", "Shelter", tags=["indoors", "building"])
    engine.upsert_character("c", "hero", "Hero", hp=100, max_hp=100, location="camp")
    engine.save_location_link("c", "camp", "shelter", travel_hours=0.1)
    PlayerSurvivalKernel(engine).configure(
        "c", "hero", initial={"fatigue": 74, "exposure": 60},
        config={"fatigue_per_hour": 4, "exposure_per_hour": 5},
    )
    for location_id in ("camp", "shelter"):
        engine.world_systems_dispatch("set_climate", "c", {
            "scope_type": "location", "scope_id": location_id, "climate": climate,
            "season": "summer", "weather_weights": {weather: 1.0},
            "state": {"actor_exposure": True, "auto_weather": True, "auto_season": False},
        })

    def execute(client, capability, parameters, key):
        request = _turn(engine, {}, key)
        request["intents"] = [{"capability": capability, "parameters": parameters}]
        response = client.post("/api/turn", json=request)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "completed", body
        return body, request

    with TestClient(api.app) as client:
        client.headers["Authorization"] = "Bearer registered-survival-test-key"
        # Cross a real six-hour weather boundary; do not qualify only the
        # survival kernel's climate fallback or an injected weather snapshot.
        outdoor, _ = execute(client, "world.advance", {"minutes": 360}, "outdoor-weather")
        assert outdoor["pbem"]["enforced"] is False
        observed, _ = execute(client, "player.survival.interact", {"action": "status"}, "outside-status")
        needs = observed["steps"][0]["result"]["survival"]
        assert needs["fatigue"] == pytest.approx(98)
        assert 60 < needs["exposure"] < 100
        with engine._db() as db:
            assert db.execute(
                "SELECT condition FROM environment_weather WHERE campaign_id='c' AND scope_type='location' AND scope_id='camp'"
            ).fetchone()[0] == weather
        assert {"survival_fatigued", "survival_exposed"} <= set(engine.get_character("c", "hero")["conditions"])

        execute(client, "actor.move", {"destination": "shelter"}, "enter-shelter")
        sheltered, _ = execute(client, "player.survival.interact", {"action": "status"}, "shelter-before")
        before = sheltered["steps"][0]["result"]["survival"]
        waited, wait_request = execute(client, "world.advance", {"minutes": 60}, "sheltered-hour")
        after, _ = execute(client, "player.survival.interact", {"action": "status"}, "shelter-after")
        after_needs = after["steps"][0]["result"]["survival"]
        assert after_needs["exposure"] == before["exposure"]
        assert after_needs["fatigue"] == pytest.approx(min(100, before["fatigue"] + 4))
        assert waited["status"] == "completed"
        replay = client.post("/api/turn", json=wait_request)
        assert replay.status_code == 200 and replay.json()["idempotent_replay"] is True
        reopened = WorldEngine(engine.db_path)
        monkeypatch.setattr(api, "engine", reopened)
        status = client.post("/api/turn", json={
            "campaign_id": "c", "actor_kind": "character", "actor_id": "hero",
            "intents": [{"capability": "player.survival.interact", "parameters": {"action": "status"}}],
        })
        assert status.status_code == 200, status.text
        assert status.json()["steps"][0]["result"]["survival"] == after_needs
