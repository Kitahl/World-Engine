"""Real new-game integration for the opt-in player survival default."""

from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient
import pytest

import app as api
from world_engine import WorldEngine
from world_engine.player_survival import PlayerSurvivalKernel
from world_engine.survival_defaults import new_game_survival


def _request(campaign_id: str, *, enabled: bool = True) -> api.ResolveTurnRequest:
    return api.ResolveTurnRequest(
        campaign_id=campaign_id,
        mode="bootstrap",
        campaign_setup=api.CampaignBootstrapRequest(
            seed=f"{campaign_id}-survival",
            namespace="survival",
            title="Survival Coast",
            player_name="Rowan",
            premise="A traveller begins with ordinary provisions.",
            config=api.CampaignBootstrapConfig(
                location_count=3,
                faction_count=2,
                npcs_per_faction=1,
                resource_count=2,
                quest_count=1,
            ),
            enable_survival=enabled,
        ),
    )


def _promoted_generation(engine: WorldEngine, campaign_id: str) -> dict:
    with engine._db() as db:
        row = db.execute(
            "SELECT payload_json FROM authoring_batches "
            "WHERE campaign_id=? AND mode='bootstrap' AND status='promoted'",
            (campaign_id,),
        ).fetchone()
    assert row is not None
    return engine._loads(row["payload_json"])["_generation"]


def _minutes_between(before: str, after: str) -> int:
    return int(
        (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
        // 60
    )


def test_default_new_game_installs_survival_metadata_and_public_consume_persists(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "new-game-survival.sqlite3"
    engine = WorldEngine(path)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "survival-bootstrap-test-key")

    boot = api._bootstrap_campaign(_request("survival_default"))
    assert boot["status"] == "ready"
    character_id = boot["actor_id"]
    assert PlayerSurvivalKernel(engine).project("survival_default", character_id) == {
        "enabled": True,
        "hunger": 0.0,
        "thirst": 0.0,
        "fatigue": 0.0,
        "exposure": 0.0,
    }
    generation = _promoted_generation(engine, "survival_default")
    assert generation["survival_profile"] == new_game_survival()
    provisions = next(
        row for row in engine.get_inventory_items("survival_default", "character", character_id)
        if row["item_id"].endswith("__item_provisions")
    )
    with engine._db() as db:
        definition = db.execute(
            "SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
            ("survival_default", provisions["item_id"]),
        ).fetchone()
    assert engine._loads(definition["metadata_json"])["survival"] == {
        "nutrition": 25.0,
        "hydration": 15.0,
    }

    with TestClient(api.app) as client:
        wait_before = engine.get_campaign("survival_default")
        waited = client.post(
            "/api/turn",
            headers={"Authorization": "Bearer survival-bootstrap-test-key"},
            json={
                "campaign_id": "survival_default",
                "mode": "execute",
                "actor_kind": "character",
                "actor_id": character_id,
                "expected_revision": wait_before["revision"],
                "idempotency_key": "become-hungry-before-consuming",
                "intents": [{
                    "capability": "world.advance",
                    "parameters": {"minutes": 60, "reason": "ordinary elapsed time"},
                }],
            },
        )
        assert waited.status_code == 200, waited.text
        hungry = PlayerSurvivalKernel(engine).project("survival_default", character_id)
        assert hungry is not None
        assert hungry["hunger"] == pytest.approx(1.0)
        assert hungry["thirst"] == pytest.approx(1.5)

        before = engine.get_campaign("survival_default")
        response = client.post(
            "/api/turn",
            headers={"Authorization": "Bearer survival-bootstrap-test-key"},
            json={
                "campaign_id": "survival_default",
                "mode": "execute",
                "actor_kind": "character",
                "actor_id": character_id,
                "expected_revision": before["revision"],
                "idempotency_key": "consume-generated-provisions",
                "intents": [{
                    "capability": "player.survival.interact",
                    "parameters": {
                        "action": "consume",
                        "item_id": provisions["item_id"],
                        "quantity": 1,
                    },
                }],
            },
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["action_time"]["entries"][0]["applied_minutes"] == 1
    assert _minutes_between(before["world_time"], engine.get_campaign("survival_default")["world_time"]) == 1
    assert next(
        row["qty"] for row in engine.get_inventory_items("survival_default", "character", character_id)
        if row["item_id"] == provisions["item_id"]
    ) == 2.0
    reopened = WorldEngine(path)
    state = PlayerSurvivalKernel(reopened).project("survival_default", character_id)
    assert state is not None and state["enabled"] is True
    assert state["hunger"] == pytest.approx(1 / 60, abs=1e-6)
    assert state["thirst"] == pytest.approx(1.5 / 60, abs=1e-6)


def test_explicit_survival_toggle_off_leaves_no_profile_or_item_effect(tmp_path, monkeypatch) -> None:
    engine = WorldEngine(tmp_path / "new-game-survival-off.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    boot = api._bootstrap_campaign(_request("survival_off", enabled=False))
    assert PlayerSurvivalKernel(engine).project("survival_off", boot["actor_id"]) is None
    generation = _promoted_generation(engine, "survival_off")
    assert "survival_profile" not in generation
    with engine._db() as db:
        provision = db.execute(
            "SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id LIKE ?",
            ("survival_off", "%__item_provisions"),
        ).fetchone()
    assert provision is not None
    assert "survival" not in engine._loads(provision["metadata_json"])
