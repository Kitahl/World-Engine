"""Focused public-turn contract tests for bounded player social attempts."""
from __future__ import annotations

from datetime import datetime
import importlib

import pytest
from fastapi.testclient import TestClient

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema
from world_engine.player_social import PlayerSocialError, PlayerSocialKernel


def _turn(engine: WorldEngine, parameters: dict, key: str, *, actor_id: str = "hero") -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": actor_id,
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [{"capability": "player.social.interact", "parameters": parameters}],
    }


def _minutes_between(before: str, after: str) -> int:
    return int((datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() // 60)


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "public-social-test-key-0123456789")
    monkeypatch.delenv("WORLD_ENGINE_PBEM_ENABLED", raising=False)
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    engine = WorldEngine(tmp_path / "public-social.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Social", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=8, max_hp=8, abilities={"cha": 2})
    engine.upsert_character("c", "other", "Other", location="town", hp=8, max_hp=8)
    engine.upsert_npc("c", "local", "Local", location="town", hp=8, max_hp=8, attitude=1, stats={"social_dc": 11})
    engine.upsert_npc("c", "remote", "Remote", location="far", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    return api, engine


def _success_check(_db, _campaign_id, modifier, _dc, _mode, *, namespace):
    assert namespace.startswith("player_social:hero:local:persuade:")
    return {"natural": 18, "modifier": modifier, "total": 18 + modifier, "dc": 1, "mode": "normal", "success": True}


def test_hidden_social_targets_are_neither_discovered_nor_executable(tmp_path, monkeypatch):
    _api, engine = _world(tmp_path, monkeypatch)
    for npc_id, stats in (("hidden", {"hidden": True}), ("private", {"visibility": "private"})):
        engine.upsert_npc("c", npc_id, "SOCIAL-HIDDEN-CANARY", location="town", stats=stats)
    def public(parameters, key):
        return engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero", mode="execute",
            intents=[{"capability": "player.social.interact", "parameters": parameters}],
            enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        )
    options = public({"action": "options"}, "visibility-options")
    assert options["status"] == "completed", options
    assert "SOCIAL-HIDDEN-CANARY" not in str(options)
    before = engine.get_campaign("c")
    for npc_id in ("hidden", "private", "absent", "remote"):
        result = public({"action": "attempt", "npc_id": npc_id, "approach": "introduce"}, f"deny-{npc_id}")
        assert result["status"] == "failed", result
        assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_campaign("c")["world_time"] == before["world_time"]
        assert engine.get_campaign("c")["revision"] == before["revision"]
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_social_operations WHERE campaign_id='c'").fetchone()[0] == 0
    for capability, parameters in (
        ("player.interact", {"action": "options"}),
        ("npc.dialogue.context", {"npc_id": "hidden"}),
        ("player.interact", {"action": "sneak", "npc_id": "private"}),
    ):
        result = engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero", mode="execute",
            intents=[{"capability": capability, "parameters": parameters}],
            enforce_pbem=True, pbem_policy_enabled=False,
            idempotency_key=f"cross-domain-{capability}-{parameters.get('action', 'talk')}",
        )
        if parameters.get("action") == "options":
            assert result["status"] == "completed", result
            assert "SOCIAL-HIDDEN-CANARY" not in str(result)
        else:
            assert result["status"] == "failed", result
            assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_campaign("c")["world_time"] == before["world_time"]


def _failure_check(_db, _campaign_id, modifier, _dc, _mode, *, namespace):
    assert namespace.startswith("player_social:hero:local:introduce:")
    return {"natural": 1, "modifier": modifier, "total": 1 + modifier, "dc": 30, "mode": "normal", "success": False}


def test_social_attitude_adjustment_is_symmetric_around_a_neutral_band(tmp_path, monkeypatch):
    _api, engine = _world(tmp_path, monkeypatch)
    kernel = PlayerSocialKernel(engine)
    neutral_relation = {"trust": 0, "fear": 0, "respect": 0, "affection": 0}

    def difficulty(attitude: int) -> int:
        dc, _mode = kernel._challenge(
            {"stats_json": "{}", "attitude": attitude},
            neutral_relation,
            "persuade",
        )
        return dc

    assert difficulty(-1) == difficulty(0) == difficulty(1) == 12
    assert difficulty(4) == 11
    assert difficulty(-4) == 13
    assert difficulty(8) == 10
    assert difficulty(-8) == 14


def test_public_social_contract_boundaries_time_reactions_and_reopen(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer public-social-test-key-0123456789"}
    monkeypatch.setattr(engine, "_resolve_check_db", _success_check)

    with TestClient(api.app) as client:
        catalog = client.post(
            "/api/turn", headers=headers,
            json={"campaign_id": "c", "mode": "capabilities", "actor_kind": "character", "actor_id": "hero", "intents": [],
                  "capability_ids": ["player.social.interact"], "idempotency_key": "catalog"},
        )
        assert catalog.status_code == 200, catalog.text
        manifest = next(row for row in catalog.json()["capabilities"] if row["capability_id"] == "player.social.interact")
        assert manifest["input_schema"] == action_input_schema("player.social.interact")
        assert manifest["metadata"]["time_application"] == "router"
        assert manifest["metadata"]["combat_availability"] == "unavailable"
        assert catalog.json()["pbem"]["enforced"] is False

        options = client.post("/api/turn", headers=headers, json=_turn(engine, {"action": "options"}, "options"))
        assert options.status_code == 200, options.text
        result = options.json()["steps"][0]["result"]
        assert result["duration_minutes"] == 0
        assert result["npcs"] == [{"npc_id": "local", "name": "Local"}]
        assert "remote" not in str(result)
        assert "compel" in result["limits"]["outcome"]

        # Unknown caller-authored mechanics are rejected by the executable
        # schema before reference lookup or provider execution.
        forged = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "attempt", "npc_id": "local", "approach": "persuade", "dc": 1}, "forged"),
        )
        assert forged.status_code == 422, forged.text
        assert forged.json()["detail"]["code"] == "ACTION_SCHEMA_INVALID"
        assert forged.json()["detail"]["stage"] == "schema"

        # Remote and foreign targets collapse at the availability boundary.
        for npc_id in ("remote", "missing"):
            denied = client.post(
                "/api/turn", headers=headers,
                json=_turn(engine, {"action": "attempt", "npc_id": npc_id, "approach": "persuade"}, f"remote-{npc_id}"),
            )
            assert denied.status_code == 200, denied.text
            assert denied.json()["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
            assert denied.json()["steps"][0]["error"]["stage"] == "availability"

        foreign_actor = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "options"}, "foreign-actor", actor_id="other"),
        )
        assert foreign_actor.status_code == 200, foreign_actor.text
        assert foreign_actor.json()["steps"][0]["error"]["code"] == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"

        before = engine.get_campaign("c")
        request = _turn(engine, {"action": "attempt", "npc_id": "local", "approach": "persuade", "topic": "directions"}, "persuade")
        success = client.post("/api/turn", headers=headers, json=request)
        assert success.status_code == 200, success.text
        body = success.json()
        social = body["steps"][0]["result"]
        assert social["reaction"] == "more_receptive"
        assert social["roll"] == {"natural": 18, "total": 20}
        assert "success" not in social and "dc" not in social and "outcome" not in social
        assert body["action_time"]["entries"][0]["planned_minutes"] == 5
        assert body["action_time"]["entries"][0]["applied_minutes"] == 5
        assert _minutes_between(before["world_time"], engine.get_campaign("c")["world_time"]) == 5
        assert engine.get_relationship("c", "local", "hero")["trust"] == 2
        assert engine.get_relationship("c", "hero", "local")["trust"] == 0
        assert set(social) >= {"reaction", "roll", "limits"}
        assert "compel" in social["limits"]

        after_success = engine.get_campaign("c")
        replay = client.post("/api/turn", headers=headers, json=request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == after_success

        monkeypatch.setattr(engine, "_resolve_check_db", _failure_check)
        failed = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "attempt", "npc_id": "local", "approach": "introduce"}, "introduce-fail"),
        )
        assert failed.status_code == 200, failed.text
        failed_result = failed.json()["steps"][0]["result"]
        assert failed_result["reaction"] == "guarded"
        assert failed_result["roll"] == {"natural": 1, "total": 3}
        assert engine.get_relationship("c", "local", "hero")["trust"] == 1

        engine.start_combat("c", "combat", "town", [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "local"}])
        combat = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "attempt", "npc_id": "local", "approach": "insult"}, "combat"),
        )
        assert combat.status_code == 200, combat.text
        assert combat.json()["steps"][0]["error"]["code"] == "ACTION_CAPABILITY_UNAVAILABLE"
        assert combat.json()["steps"][0]["error"]["stage"] == "availability"

    reopened = WorldEngine(tmp_path / "public-social.sqlite3")
    assert reopened.get_relationship("c", "local", "hero")["trust"] == 1
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_social_operations WHERE campaign_id='c' AND character_id='hero'").fetchone()[0] == 2


def test_social_receipt_digest_conflict_and_no_compelled_outcome(tmp_path, monkeypatch):
    _api, engine = _world(tmp_path, monkeypatch)
    monkeypatch.setattr(engine, "_resolve_check_db", _success_check)
    kernel = PlayerSocialKernel(engine)
    payload = {"action": "attempt", "npc_id": "local", "approach": "persuade", "_server_execution_key": "same-op"}
    first = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    replay = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    assert replay == first
    assert not ({"transfer", "promise", "consent", "knowledge", "npc_action", "world_action"} & set(first))
    with pytest.raises(PlayerSocialError, match="IDEMPOTENCY_CONFLICT"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "attempt", "npc_id": "local", "approach": "deceive", "_server_execution_key": "same-op"},
        )
