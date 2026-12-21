"""HTTP qualification for bounded, persistent ordinary scene-object actions."""

from __future__ import annotations

import importlib
import json

from fastapi.testclient import TestClient
import pytest

from world_engine import WorldEngine
from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.world_layers import WorldLayerKernel


def _request(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": "hero",
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [{"capability": "player.interact", "parameters": parameters}],
    }


def _object_state(*, hidden: bool = False) -> dict:
    return {
        "player_object": {
            "visibility": "public",
            "hidden": hidden,
            "operations": [
                "inspect", "open", "close", "push", "pull", "carry", "place", "activate",
            ],
            "is_open": False,
            "activated": False,
            "item_id": "apple",
        },
        # Arbitrary authoring notes must never appear in the player projection.
        "private_author_note": "the combination is 9-9-9",
    }


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "public-scene-object-key-2026")
    api = importlib.import_module("app")
    database = tmp_path / "objects.sqlite3"
    engine = WorldEngine(database)
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Objects", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=10, max_hp=10)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    engine.set_inventory_item("c", "location", "town", "apple", 1)
    WorldLayerKernel(engine).start_scene(
        "c", "market_scene", "town", entities=[{"kind": "character", "id": "hero", "x": 0, "y": 0}],
        features=[
            {"id": "crate", "kind": "crate", "x": 1, "y": 0, "persistent": True, "state": _object_state()},
            {"id": "hidden_crate", "kind": "crate", "x": 1, "y": 1, "state": _object_state(hidden=True)},
            {"id": "far_crate", "kind": "crate", "x": 10, "y": 0, "state": _object_state()},
        ],
    )
    engine.resolve_turn("c", mode="capabilities")
    return api, engine, database


def _inventory(engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str) -> float:
    return next((row["qty"] for row in engine.get_inventory_items("c", owner_kind, owner_id) if row["item_id"] == item_id), 0.0)


def _assert_one_minute(response) -> None:
    assert response.json()["action_time"]["entries"][0]["planned_minutes"] == 1
    assert response.json()["action_time"]["entries"][0]["applied_minutes"] == 1


def test_scene_object_actions_have_closed_public_schema():
    with pytest.raises(ActionContractError) as rejected:
        validate_action("player.interact", {
            "action": "open", "object_id": "crate", "server_duration_minutes": 0,
        })
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.stage == "schema"


def test_public_scene_objects_are_discoverable_reachable_persistent_and_idempotent(tmp_path, monkeypatch):
    api, engine, database = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer public-scene-object-key-2026"}
    with TestClient(api.app) as client:
        options = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "options"}, "objects-options"))
        assert options.status_code == 200, options.text
        public = options.json()["steps"][0]["result"]
        assert public["objects"] == [{
            "id": "crate", "kind": "crate",
            "operations": ["activate", "carry", "close", "inspect", "open", "place", "pull", "push"],
            "is_open": False, "activated": False, "item_id": "apple",
        }]
        assert "private_author_note" not in json.dumps(options.json())

        inspect = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "inspect", "object_id": "crate"}, "inspect"))
        assert inspect.status_code == 200, inspect.text
        assert inspect.json()["steps"][0]["result"]["duration_minutes"] == 0

        open_request = _request(engine, {"action": "open", "object_id": "crate"}, "open-once")
        opened = client.post("/api/turn", headers=headers, json=open_request)
        assert opened.status_code == 200, opened.text
        assert opened.json()["steps"][0]["result"]["outcome"] == "opened"
        _assert_one_minute(opened)
        after_open = engine.get_campaign("c")
        replay = client.post("/api/turn", headers=headers, json=open_request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == after_open

        pushed = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "push", "object_id": "crate", "direction": "north"}, "push"))
        assert pushed.status_code == 200, pushed.text
        assert pushed.json()["steps"][0]["result"]["outcome"] == "moved"
        _assert_one_minute(pushed)
        pulled = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "pull", "object_id": "crate", "direction": "east"}, "pull"))
        assert pulled.status_code == 200, pulled.text
        _assert_one_minute(pulled)
        activated = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "activate", "object_id": "crate"}, "activate"))
        assert activated.status_code == 200, activated.text
        assert activated.json()["steps"][0]["result"]["object"]["activated"] is True
        _assert_one_minute(activated)

        carried = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "carry", "object_id": "crate"}, "carry"))
        assert carried.status_code == 200, carried.text
        _assert_one_minute(carried)
        assert _inventory(engine, "location", "town", "apple") == 0
        assert _inventory(engine, "character", "hero", "apple") == 1
        placed = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "place", "object_id": "crate", "item_id": "apple"}, "place"))
        assert placed.status_code == 200, placed.text
        _assert_one_minute(placed)
        assert _inventory(engine, "location", "town", "apple") == 1
        assert _inventory(engine, "character", "hero", "apple") == 0
        closed = client.post("/api/turn", headers=headers, json=_request(engine, {"action": "close", "object_id": "crate"}, "close"))
        assert closed.status_code == 200, closed.text
        assert closed.json()["steps"][0]["result"]["object"]["is_open"] is False
        _assert_one_minute(closed)

    reopened = WorldEngine(database)
    scene = WorldLayerKernel(reopened).get_scene("c", "market_scene")
    crate = next(feature for feature in scene["features"] if feature["id"] == "crate")
    assert crate["x"] == 0.0 and crate["y"] == 1.0
    assert crate["state"]["player_object"]["activated"] is True
    assert crate["state"]["player_object"]["is_open"] is False
    assert _inventory(reopened, "location", "town", "apple") == 1


def test_public_scene_object_hidden_and_remote_references_fail_closed(tmp_path, monkeypatch):
    api, engine, _database = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer public-scene-object-key-2026"}
    with TestClient(api.app) as client:
        before = engine.get_campaign("c")
        for object_id in ("hidden_crate", "far_crate", "missing_crate"):
            response = client.post(
                "/api/turn", headers=headers,
                json=_request(engine, {"action": "inspect", "object_id": object_id}, f"deny-{object_id}"),
            )
            assert response.status_code in {200, 400, 409, 422}, response.text
            body = response.json()
            if response.status_code == 200:
                assert body["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
            else:
                assert body["detail"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
            assert engine.get_campaign("c") == before
