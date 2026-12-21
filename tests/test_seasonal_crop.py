"""Qualify seasonal planting and maturity through public farming turns."""

from datetime import datetime, timedelta, timezone

import test_crop_lifecycle_public as fixture
from world_engine import WorldEngine
from world_engine.crop_lifecycle import new_game_starter_farm, normalize_starter_farm_profile


def _world(tmp_path, monkeypatch, *, start_minute, winter):
    # This leap-year date lets short public waits cross the season boundary.
    monkeypatch.setattr(fixture, "START", datetime(1492, 2, 29, 23, start_minute, tzinfo=timezone.utc))
    engine = fixture._world(tmp_path)
    engine.save_resource_node(
        "c", "field", "farm", "grain", qty=0, qty_max=2, regen_per_day=0,
        season_mult={"winter": winter, "spring": 2},
        metadata={"farm_public_action_enabled": True, "crop_profile_v1": fixture.PROFILE},
    )
    return engine


def _farm(engine, action, key):
    turn = fixture._turn(engine, action, key)
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _status(engine, key):
    return next(plot for plot in _farm(engine, "status", key)["extractors"] if plot["id"] == "hero-a")


def _wait(engine, minutes, key):
    turn = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": minutes}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    )
    assert turn["status"] == "completed", turn


def test_winter_plant_keeps_its_delayed_maturity_during_spring(tmp_path, monkeypatch):
    engine = _world(tmp_path, monkeypatch, start_minute=10, winter=0.5)
    _farm(engine, "prepare_soil", "prepare")
    planted = _farm(engine, "plant", "plant")
    matures = datetime.fromisoformat(planted["crop"]["matures_world_time"])
    assert matures - datetime.fromisoformat(planted["world_time"]) == timedelta(minutes=120)
    assert fixture._inventory(engine, "seed") == 0
    _farm(engine, "irrigate", "irrigate")
    assert fixture._inventory(engine, "water") == 0
    _wait(engine, 109, "wait-to-minute-before-maturity")
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]).month == 3

    engine = WorldEngine(engine.db_path)
    replay = fixture._turn(engine, "plant", "plant")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"]["crop"] == planted["crop"]
    before = _status(engine, "before-maturity")
    assert before["crop"]["matures_world_time"] == matures.isoformat()
    assert "harvest" not in before["available_actions"]
    assert fixture._turn(engine, "harvest", "early")["status"] in {"failed", "rejected_by_action_boundary"}
    _wait(engine, 1, "wait-to-maturity")
    assert "harvest" in _status(engine, "at-maturity")["available_actions"]
    assert _farm(engine, "harvest", "harvest")["extraction"]["qty"] == 1
    assert fixture._inventory(engine, "grain") == 1


def test_closed_season_preserves_seed_and_offers_planting_on_boundary(tmp_path, monkeypatch):
    engine = _world(tmp_path, monkeypatch, start_minute=20, winter=0)
    _farm(engine, "prepare_soil", "prepare")
    status = _status(engine, "closed-season")
    assert status["crop"]["planting_blocker"] == "CROP_PLANTING_OUT_OF_SEASON"
    assert "plant" not in status["available_actions"]
    before = engine.get_campaign("c")
    denied = fixture._turn(engine, "plant", "closed-season-attempt")
    assert denied["status"] in {"failed", "rejected_by_action_boundary"}, denied
    assert engine.get_campaign("c") == before
    assert fixture._inventory(engine, "seed") == 1
    assert _status(engine, "still-prepared")["crop"]["phase"] == "prepared"

    _wait(engine, 25, "wait-to-planting-boundary")
    assert "plant" in _status(engine, "eligible-at-boundary")["available_actions"]
    planted = _farm(engine, "plant", "spring-plant")
    planted_at = datetime.fromisoformat(planted["world_time"])
    assert planted_at.month == 3
    assert datetime.fromisoformat(planted["crop"]["matures_world_time"]) - planted_at == timedelta(minutes=30)
    assert fixture._inventory(engine, "seed") == 0


def test_starter_farm_normalization_keeps_legacy_contract():
    legacy = {"contract": "WE-STARTER-FARM-1.0"}
    assert normalize_starter_farm_profile(legacy) == legacy
    assert new_game_starter_farm() == {"contract": "WE-STARTER-FARM-1.1"}
