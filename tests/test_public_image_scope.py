"""The image Action is a player view, not a remote-world inspection route."""

import importlib
import json

from world_engine import WorldEngine


def test_direct_image_action_uses_bound_character_and_local_scope(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-image-scope-fixture-key")
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "images.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Images", campaign_id_hint="c", idempotency_key="images")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "remote", "UNSEEN_MARSH")
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.upsert_npc("c", "remote_npc", "UNSEEN_MARSH_KEEPER", location="remote")
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    headers = {"Authorization": "Bearer isolated-image-scope-fixture-key"}
    with TestClient(api.app) as client:
        local = client.post("/api/visual/cue", headers=headers, json={"campaign_id": "c", "trigger_type": "scene_start"})
        assert local.status_code == 200, local.text
        assert "UNSEEN_MARSH" not in local.text
        rejected = []
        for destination in ("remote", "missing"):
            response = client.post("/api/visual/cue", headers=headers, json={"campaign_id": "c", "trigger_type": "new_location", "location_id": destination})
            assert response.status_code == 422, response.text
            assert "UNSEEN_MARSH" not in response.text
            rejected.append(response.json()["detail"])
        assert rejected[0] == rejected[1]
        assert rejected[0]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    # Trusted rendering remains available; prove the unavailable fixture exists.
    trusted = engine.build_image_cue("c", trigger_type="new_location", location_id="remote")
    assert "UNSEEN_MARSH" in json.dumps(trusted)
