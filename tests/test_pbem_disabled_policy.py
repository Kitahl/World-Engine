"""PBEM policy opt-out keeps the public boundary and mechanics intact."""

from __future__ import annotations

from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine_connection_guard import (
    pbem_policy_enabled,
    save_pbem_policy_preference,
)


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "pbem-disabled.sqlite3")
    engine.ensure_campaign("c", "PBEM disabled")
    engine.upsert_location("c", "a", "A", region="r")
    engine.upsert_location("c", "b", "B", region="r")
    engine.save_location_link("c", "a", "b", 1.0)
    engine.upsert_character(
        "c", "hero", "Hero", location="a", resources={"gold": 7},
    )
    engine.upsert_character("c", "other", "Other", location="a")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    return engine


def _public(engine: WorldEngine, intents, *, key: str, policy: bool = False):
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=intents,
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=policy,
    )


def test_persistent_switch_defaults_off_and_overrides_environment_default(tmp_path):
    data = tmp_path / "data"
    assert pbem_policy_enabled(data, environ={}) is False
    assert pbem_policy_enabled(
        data, environ={"WORLD_ENGINE_PBEM_ENABLED": "true"}
    ) is True
    saved = save_pbem_policy_preference(data, True)
    assert saved.name == "engine_preferences.json"
    assert pbem_policy_enabled(data, environ={}) is True
    assert pbem_policy_enabled(
        data, environ={"WORLD_ENGINE_PBEM_ENABLED": "0"}
    ) is True
    save_pbem_policy_preference(data, False)
    assert pbem_policy_enabled(data, environ={}) is False
    assert pbem_policy_enabled(
        data, environ={"WORLD_ENGINE_PBEM_ENABLED": "true"}
    ) is False


def test_disabled_policy_never_constructs_or_evaluates_pbem(tmp_path, monkeypatch):
    engine = _engine(tmp_path)

    def unexpected_constructor(*args, **kwargs):
        raise AssertionError("PBEMPolicy constructor must not run while disabled")

    monkeypatch.setattr("world_engine.turn_router.PBEMPolicy", unexpected_constructor)
    result = _public(
        engine,
        [{"intent_id": "wait", "capability": "world.advance", "parameters": {"minutes": 1}}],
        key="disabled-no-constructor",
    )
    assert result["status"] == "completed"
    assert result["pbem"]["enforced"] is False
    assert result["public_boundary_enforced"] is True


def test_disabled_policy_never_evaluates_pbem(tmp_path, monkeypatch):
    engine = _engine(tmp_path)

    def unexpected_evaluate(*args, **kwargs):
        raise AssertionError("PBEMPolicy.evaluate must not run while disabled")

    monkeypatch.setattr("world_engine.turn_router.PBEMPolicy.evaluate", unexpected_evaluate)
    result = _public(
        engine,
        [{"intent_id": "wait", "capability": "world.advance", "parameters": {"minutes": 1}}],
        key="disabled-no-evaluate",
    )
    assert result["status"] == "completed"
    assert result["pbem"]["decisions"] == []


def test_disabled_policy_keeps_catalog_boundary_and_public_mechanics(tmp_path):
    engine = _engine(tmp_path)
    catalog = engine.resolve_turn(
        "c", mode="capabilities", enforce_pbem=True, pbem_policy_enabled=False,
    )
    assert catalog["public_boundary_enforced"] is True
    assert catalog["pbem"]["enforced"] is False

    before = engine.get_campaign("c")
    balance_before = engine.get_character("c", "hero")["resources"]["gold"]
    waited = _public(
        engine,
        [{"intent_id": "wait", "capability": "world.advance", "parameters": {"minutes": 3}}],
        key="disabled-wait",
    )
    assert waited["status"] == "completed"
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) > datetime.fromisoformat(before["world_time"])
    assert engine.get_character("c", "hero")["resources"]["gold"] == balance_before

    moved = _public(
        engine,
        [{"intent_id": "move", "capability": "actor.move", "parameters": {"destination": "b"}}],
        key="disabled-move",
    )
    assert moved["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "b"
    assert moved["action_time"]["enabled"] is True
    assert moved["action_time"]["entries"][0]["applied_minutes"] > 0


def test_disabled_policy_still_rejects_invalid_references_and_forged_actor(tmp_path):
    engine = _engine(tmp_path)
    missing = _public(
        engine,
        [{"intent_id": "missing", "capability": "actor.move", "parameters": {"destination": "missing"}}],
        key="disabled-invalid-reference",
    )
    assert missing["steps"][0]["status"] == "rejected_by_action_boundary"
    assert missing["steps"][0]["error"]["stage"] in {"availability", "feasibility"}
    assert engine.get_character("c", "hero")["location"] == "a"

    forged = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="other",
        mode="execute",
        intents=[{"intent_id": "forged", "capability": "world.advance", "parameters": {"minutes": 1}}],
        idempotency_key="disabled-forged-actor",
        enforce_pbem=True,
        pbem_policy_enabled=False,
    )
    assert forged["steps"][0]["status"] == "rejected_by_action_boundary"
    assert forged["steps"][0]["error"]["code"] == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"


def test_legacy_replay_preserves_turn_and_reports_current_policy_without_mutation(tmp_path):
    engine = _engine(tmp_path)
    first = _public(
        engine,
        [{"intent_id": "move", "capability": "actor.move", "parameters": {"destination": "b"}}],
        key="policy-toggle-replay",
        policy=True,
    )
    revision = engine.get_campaign("c")["revision"]
    with engine._write_db() as db:
        row = db.execute(
            "SELECT result_json FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
            ("c", first["turn_id"]),
        ).fetchone()
        stored = engine._loads(row["result_json"])
        stored.pop("public_boundary_enforced", None)
        db.execute(
            "UPDATE we4_turn_records SET result_json=? WHERE campaign_id=? AND turn_id=?",
            (engine._dumps(stored), "c", first["turn_id"]),
        )
    replay = _public(
        engine,
        [{"intent_id": "move", "capability": "actor.move", "parameters": {"destination": "b"}}],
        key="policy-toggle-replay",
        policy=False,
    )
    assert replay["idempotent_replay"] is True
    assert replay["turn_id"] == first["turn_id"]
    assert engine.get_campaign("c")["revision"] == revision
    assert replay["pbem"]["enforced"] is True
    assert replay["pbem_policy_current"] == {"version": "2.2", "enabled": False}
