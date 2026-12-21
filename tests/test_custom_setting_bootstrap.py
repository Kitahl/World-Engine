"""Pack-free fan-fiction setup through the authenticated public HTTP contract."""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app as api
from world_engine import WorldEngine


def brief():
    return {
        "seed": "naruto-adventure-custom-01", "namespace": "naruto",
        "title": "Naruto Adventure", "premise": "A young shinobi begins life in Konoha.",
        "magic": "chakra", "player_name": "Ren", "player_concept": "level 1 trainee shinobi",
        "player_ancestry": "human",
        "spatial_mode": "custom", "enable_autonomous_items": True,
        "spatial_brief": {
            "starting_terrain": "forest",
            "starting_climate": "temperate",
            "relationship_scale": "nearby",
        },
        "config": {"location_count": 3, "faction_count": 2, "npcs_per_faction": 1,
                   "resource_count": 3, "quest_count": 1},
        "setting": {
            "locations": [{"name": "Konoha", "description": "Hidden Leaf village and its training grounds."},
                          {"name": "Training Forest"}, {"name": "River Outpost"}],
            "factions": [{"name": "Hidden Leaf", "description": "The village shinobi community."},
                         {"name": "River Merchants"}],
            "npcs": [{"name": "Iruka", "description": "A patient academy instructor."},
                     {"name": "Hana"}],
        },
    }


def test_naruto_http_new_game_bootstrap_scene_replay_and_reopen(tmp_path, monkeypatch):
    db_path = tmp_path / "fanfiction.sqlite3"
    engine = WorldEngine(db_path)
    monkeypatch.setattr(api, "engine", engine)
    key = "custom-setting-test-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        response = client.post("/api/turn", json={"mode": "new_game", "save_name": "Naruto Adventure",
                                                   "idempotency_key": "naruto-new-slot"})
        assert response.status_code == 200, response.text
        slot = response.json()
        request = {"mode": "bootstrap", "campaign_id": slot["campaign_id"],
                   "save_slot_id": slot["save_slot_id"], "campaign_setup": brief()}
        response = client.post("/api/turn", json=request)
        assert response.status_code == 200, response.text
        ready = response.json()
        assert ready["status"] == "ready"
        assert ready["save_slot_id"] == slot["save_slot_id"]
        campaign = ready["campaign_id"]
        actor = engine.get_character(campaign, ready["actor_id"])
        assert actor["name"] == "Ren" and actor["level"] == 1
        assert actor["notes"]["ancestry"] == "human"
        assert ready["player_ancestry"] == "human"
        assert engine.get_location(campaign, actor["location"])["name"] == "Konoha"
        bible = engine.get_world_bible(campaign)["bible"]
        assert bible["setting_spec"]["factions"][0]["name"] == "Hidden Leaf"
        assert bible["spatial_mode"] == "original"
        assert bible["spatial_brief"] == brief()["spatial_brief"]
        start = engine.get_location(campaign, actor["location"])
        assert start["state"]["biome"] == "forest"
        assert start["state"]["terrain_biome"] == "forest"
        scene = client.post("/api/turn", json=ready["next_request"])
        assert scene.status_code == 200, scene.text
        assert "Konoha" in scene.text

        replay = client.post("/api/turn", json=request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert replay.json()["player_ancestry"] == "human"
        toggled = copy.deepcopy(request)
        toggled["campaign_setup"]["enable_autonomous_items"] = False
        denied_toggle = client.post("/api/turn", json=toggled)
        assert denied_toggle.status_code == 409, denied_toggle.text
        changed = copy.deepcopy(request)
        changed["campaign_setup"]["setting"]["locations"][0]["name"] = "Overwritten Village"
        denied = client.post("/api/turn", json=changed)
        assert denied.status_code == 409, denied.text
        changed_spatial = copy.deepcopy(request)
        changed_spatial["campaign_setup"]["spatial_brief"]["relationship_scale"] = "regional"
        denied_spatial = client.post("/api/turn", json=changed_spatial)
        assert denied_spatial.status_code == 409, denied_spatial.text
        assert engine.get_location(campaign, actor["location"])["name"] == "Konoha"
        monkeypatch.setattr(api, "engine", WorldEngine(db_path))
        resumed = client.post("/api/turn", json={"mode": "resume", "save_slot_id": slot["save_slot_id"]})
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["actor_id"] == ready["actor_id"]
        assert api.engine.list_save_slots()["count"] == 1


@pytest.mark.parametrize("mutation", ["extra", "too_many", "empty"])
def test_setting_schema_rejects_invalid_creative_briefs_before_staging(mutation):
    value = brief()
    if mutation == "extra":
        value["setting"]["locations"][0]["hp"] = 999
    elif mutation == "too_many":
        value["setting"]["locations"].append({"name": "Fourth"})
    else:
        value["setting"]["locations"][0]["name"] = "  "
    with pytest.raises(ValidationError):
        api.CampaignBootstrapRequest.model_validate(value)


def test_named_setting_compatibility_modes_need_no_pack():
    for mode in ("original", "custom", "canonical"):
        value = brief()
        value["spatial_mode"] = mode
        model = api.CampaignBootstrapRequest.model_validate(value)
        assert model.spatial_mode == mode
        assert "pack" not in type(model).model_fields
