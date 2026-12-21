"""A seed can lack a requested biome without invalidating existing saves."""

import pytest
from fastapi.testclient import TestClient

import app as api
import standalone_player
from world_engine import WorldEngine


def _setup(terrain):
    return {
        "seed": "starter-workshop-receipt",
        "namespace": "workshop",
        "enable_starter_business_offer": True,
        "spatial_brief": {
            "starting_terrain": terrain,
            "starting_climate": "temperate",
            "relationship_scale": "nearby",
        },
        "config": {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 2,
            "resource_count": 6,
            "quest_count": 1,
        },
    }


@pytest.fixture
def profile(tmp_path, monkeypatch):
    engine = WorldEngine(tmp_path / "campaigns.sqlite3")
    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: api)
    return engine


def test_missing_plains_returns_safe_422_and_forest_works_in_same_slot(
    profile, monkeypatch
):
    key = "local-terrain-test-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post(
            "/api/turn",
            json={
                "mode": "new_game",
                "save_name": "Workshop",
                "idempotency_key": "new-workshop",
            },
        )
        assert created.status_code == 200, created.text
        slot = created.json()
        target = {
            "mode": "bootstrap",
            "campaign_id": slot["campaign_id"],
            "save_slot_id": slot["save_slot_id"],
        }
        failed = client.post(
            "/api/turn", json={**target, "campaign_setup": _setup("plains")}
        )
        assert failed.status_code == 422, failed.text
        assert failed.json()["detail"] == {
            "code": "WORLD_BOOTSTRAP_STARTING_TERRAIN_UNAVAILABLE",
            "stage": "generation",
            "retryable": True,
            "recovery": {
                "action": "choose_another_seed_or_starting_terrain",
                "mode": "bootstrap",
                "preserve_existing_save": True,
            },
        }
        assert "starter-workshop-receipt" not in failed.text
        assert profile.get_campaign(slot["campaign_id"])["revision"] == 0
        retry = client.post(
            "/api/turn", json={**target, "campaign_setup": _setup("forest")}
        )
        assert retry.status_code == 200, retry.text
        assert retry.json()["status"] == "ready"
        assert retry.json()["campaign_id"] == slot["campaign_id"]


def test_desktop_offers_retry_and_existing_adventure_can_resume(profile):
    profile.ensure_campaign("before", "Existing journey", "1492-01-01T00:00:00+00:00")
    profile.upsert_location("before", "home", "Home")
    profile.upsert_character("before", "hero", "Rin", location="home", hp=10, max_hp=10)
    profile.ensure_save_slot_for_campaign(
        "before", active_character_id="hero", activate=True
    )
    slot = profile.get_active_save_slot()["slot_id"]
    before = profile.get_campaign("before")
    player = standalone_player.PlayerSession()
    with pytest.raises(standalone_player.PlayerError) as caught:
        player.new_game(
            "Workshop witness", "A busy port", "Mira", "Courier", setup=_setup("plains")
        )
    message = str(caught.value)
    assert "another seed" in message and "starting terrain" in message
    assert "starter-workshop-receipt" not in message and "land cell" not in message
    assert profile.get_campaign("before") == before
    assert player.resume(slot)["actor_id"] == "hero"


def test_similar_or_unrelated_generation_errors_remain_private(profile, monkeypatch):
    message = "generated terrain has no land cell for starting_terrain=plains"
    for exc, stage in [
        (TypeError(message), "generation"),
        (ValueError(message), "promotion"),
        (ValueError(message + " PRIVATE_MARKER"), "generation"),
    ]:
        error = api._bootstrap_exception_response(exc, stage=stage)
        assert error.status_code == 500 and error.detail["retryable"] is False
        assert "PRIVATE_MARKER" not in str(error.detail)

    def fail_generation(*args, **kwargs):
        raise ValueError(message + " PRIVATE_MARKER")

    monkeypatch.setattr(profile, "stage_generated_world", fail_generation)
    with pytest.raises(standalone_player.PlayerError) as caught:
        standalone_player.PlayerSession().new_game(
            "Workshop", "", "Mira", setup=_setup("plains")
        )
    assert "World generation failed" in str(caught.value)
    assert "PRIVATE_MARKER" not in str(caught.value)
