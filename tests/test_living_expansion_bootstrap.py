"""Public new-game activation and old-profile replay across a feature update."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine


def setup_request():
    return {
        "seed": "living-expansion-public-01", "namespace": "living",
        "title": "Riverlands", "premise": "A traveller in a living world.",
        "spatial_mode": "custom", "enable_autonomous_items": True,
        "config": {"location_count": 3, "faction_count": 2,
                   "npcs_per_faction": 2, "resource_count": 6, "quest_count": 1},
    }


@pytest.fixture
def public_game(tmp_path, monkeypatch):
    engine = WorldEngine(tmp_path / "expansion.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-expansion-fixture")
    with TestClient(api.app) as client:
        client.headers["Authorization"] = "Bearer isolated-expansion-fixture"
        yield engine, client


def create(client):
    response = client.post("/api/turn", json={
        "mode": "new_game", "save_name": "Riverlands", "idempotency_key": "new-riverlands",
    })
    assert response.status_code == 200, response.text
    slot = response.json()
    return {"mode": "bootstrap", "campaign_id": slot["campaign_id"],
            "save_slot_id": slot["save_slot_id"], "campaign_setup": setup_request()}


def source_payload(engine, campaign):
    with engine._db() as db:
        row = db.execute("SELECT payload_json FROM authoring_batches WHERE campaign_id=? "
                         "AND mode='bootstrap' AND status='promoted'", (campaign,)).fetchone()
        assert row is not None
        return row["payload_json"]


def test_public_bootstrap_installs_current_profiles_and_resumes(public_game):
    engine, client = public_game
    request = create(client)
    response = client.post("/api/turn", json=request)
    assert response.status_code == 200, response.text
    campaign = request["campaign_id"]
    original = source_payload(engine, campaign)
    generation = json.loads(original)["_generation"]
    assert generation["civilization_profile"] == api.new_game_civilization()
    assert generation["item_management_profile"] == api.new_game_items()
    assert generation["item_management_profile"]["contract"] == "WE-ITEM-HUMAN-1.1"
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM item_strategy_production_policies "
                          "WHERE campaign_id=?", (campaign,)).fetchone()[0] > 0
    replay = client.post("/api/turn", json=request)
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    resumed = client.post("/api/turn", json={"mode": "resume", "save_slot_id": request["save_slot_id"]})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["actor_id"] == response.json()["actor_id"]
    assert source_payload(engine, campaign) == original


def test_legacy_bootstrap_retry_preserves_promoted_profile(public_game, monkeypatch):
    engine, client = public_game
    request = create(client)
    current_items, current_civ = api.new_game_items, api.new_game_civilization
    monkeypatch.setattr(api, "new_game_items", lambda: {"contract": "WE-ITEM-HUMAN-1.0"})
    monkeypatch.setattr(api, "new_game_civilization", lambda: {"contract": "WE-CIVILIZATION-HUMAN-1.0"})
    first = client.post("/api/turn", json=request)
    assert first.status_code == 200, first.text
    original = source_payload(engine, request["campaign_id"])
    revision = engine.get_campaign(request["campaign_id"])["revision"]
    monkeypatch.setattr(api, "new_game_items", current_items)
    monkeypatch.setattr(api, "new_game_civilization", current_civ)
    replay = client.post("/api/turn", json=request)
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert source_payload(engine, request["campaign_id"]) == original
    assert engine.get_campaign(request["campaign_id"])["revision"] == revision
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM item_strategy_production_policies "
                          "WHERE campaign_id=?", (request["campaign_id"],)).fetchone()[0] == 0
    request["campaign_setup"]["enable_autonomous_items"] = False
    denied = client.post("/api/turn", json=request)
    assert denied.status_code == 409
    assert source_payload(engine, request["campaign_id"]) == original
