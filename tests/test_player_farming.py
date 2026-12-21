"""Public registration tests for the finite-resource farming adapter."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_farming import FARMING_PROVIDER
from world_engine.simulation import SimulationKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "farming.sqlite3")
    engine.ensure_campaign("c", "Farming", START.isoformat())
    engine.upsert_location("c", "farm", "Farm")
    engine.upsert_character("c", "hero", "Hero", location="farm")
    engine.upsert_character("c", "other", "Other", location="farm")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for item_id in ("grain",):
        engine.save_item_def("c", item_id, item_id.title())
    engine.save_resource_node(
        "c", "hero-field", "farm", "grain", qty=10, qty_max=10, regen_per_day=0,
        metadata={"farm_public_action_enabled": True},
    )
    engine.save_resource_node("c", "other-field", "farm", "grain", qty=10, qty_max=10, regen_per_day=0)
    economy = EconomyKernel(engine)
    economy.save_extractor("c", "hero-harvest", "farm", "character", "hero", "hero-field", units_per_day=24, max_units_per_step=10)
    economy.save_extractor("c", "other-harvest", "farm", "character", "other", "other-field", units_per_day=24, max_units_per_step=10)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO environment_weather(
                   campaign_id,scope_type,scope_id,condition,precipitation,
                   precipitation_intensity,temperature_c,wind_speed,wind_direction,
                   humidity,visibility,severity,generated_world_time,state_json,updated_at)
                 VALUES('c','location','farm','rain','rain',0.5,12,8,'N',0.8,0.7,0.2,?,'{}',?)""",
            (START.isoformat(), engine._now()),
        )
    return engine


def _turn(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": FARMING_PROVIDER.capability_id, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def test_public_farm_pause_resume_preserves_stock_and_never_backfills_paused_time(tmp_path):
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    plan = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="plan",
        intents=[{"capability": FARMING_PROVIDER.capability_id,
                  "parameters": {"action": "pause", "extractor_id": "hero-harvest"}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="plan-pause",
    )
    assert plan["status"] == "planned"
    assert engine.get_campaign("c") == before
    paused = _turn(engine, {"action": "pause", "extractor_id": "hero-harvest"}, "pause")
    assert paused["status"] == "completed", paused
    assert paused["steps"][0]["result"]["active"] is False
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    denied = _turn(engine, {"action": "work", "extractor_id": "hero-harvest"}, "paused-work")
    assert denied["status"] == "failed"
    waited = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 180}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="wait-paused",
    )
    assert waited["status"] == "completed", waited
    with engine._db() as db:
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "character", "hero", "grain") == 0
        assert db.execute("SELECT qty FROM resource_nodes WHERE id='hero-field' AND campaign_id='c'").fetchone()[0] == 10
    resumed = _turn(engine, {"action": "resume", "extractor_id": "hero-harvest"}, "resume")
    assert resumed["status"] == "completed", resumed
    resumed_time = engine.get_campaign("c")["world_time"]
    reopened = WorldEngine(engine.db_path)
    replay = _turn(reopened, {"action": "pause", "extractor_id": "hero-harvest"}, "pause")
    assert replay["idempotent_replay"]
    with reopened._db() as db:
        assert db.execute("SELECT active FROM economy_extractors WHERE id='hero-harvest' AND campaign_id='c'").fetchone()[0] == 1
    worked = _turn(reopened, {"action": "work", "extractor_id": "hero-harvest"}, "after-resume")
    assert worked["status"] == "completed", worked
    assert worked["steps"][0]["result"]["inventory_after"] == 1
    with reopened._db() as db:
        clock = db.execute("SELECT last_processed_world_time FROM economy_extractors WHERE id='hero-harvest' AND campaign_id='c'").fetchone()[0]
    no_op = _turn(reopened, {"action": "resume", "extractor_id": "hero-harvest"}, "same-state")
    assert no_op["steps"][0]["result"]["changed"] is False
    with reopened._db() as db:
        assert db.execute("SELECT last_processed_world_time FROM economy_extractors WHERE id='hero-harvest' AND campaign_id='c'").fetchone()[0] == clock
    assert resumed_time != clock


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_farm_controls_reject_foreign_missing_and_remote(tmp_path, action):
    engine = _world(tmp_path)
    for extractor_id in ("other-harvest", "missing"):
        before = engine.get_campaign("c")
        result = _turn(engine, {"action": action, "extractor_id": extractor_id}, action + extractor_id)
        assert result["status"] == "failed"
        assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_campaign("c") == before
    engine.upsert_location("c", "far", "Far")
    with engine._write_db() as db:
        db.execute("UPDATE economy_extractors SET location_id='far' WHERE campaign_id='c' AND id='hero-harvest'")
    result = _turn(engine, {"action": action, "extractor_id": "hero-harvest"}, action + "remote")
    assert result["status"] == "failed"


def test_farm_control_rechecks_ownership_after_plan(tmp_path):
    engine = _world(tmp_path)
    intent = {"capability": FARMING_PROVIDER.capability_id,
              "parameters": {"action": "pause", "extractor_id": "hero-harvest"}}
    planned = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="plan", intents=[intent],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="owner-plan",
    )
    assert planned["status"] == "planned"
    with engine._write_db() as db:
        db.execute("UPDATE economy_extractors SET owner_id='other' WHERE campaign_id='c' AND id='hero-harvest'")
    before = engine.get_campaign("c")
    failed = _turn(engine, intent["parameters"], "owner-changed")
    assert failed["status"] == "failed"
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute("SELECT active FROM economy_extractors WHERE campaign_id='c' AND id='hero-harvest'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM player_farming_executions").fetchone()[0] == 0


def test_public_pause_keeps_fractional_active_time_between_economy_ticks(tmp_path):
    engine = _world(tmp_path)

    def wait(minutes, key):
        result = engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero", mode="execute",
            intents=[{"capability": "world.advance", "parameters": {"minutes": minutes}}],
            enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        )
        assert result["status"] == "completed", result

    wait(5, "five-active")
    assert _turn(engine, {"action": "pause", "extractor_id": "hero-harvest"}, "fraction-pause")["status"] == "completed"
    wait(180, "three-hours-paused")
    assert _turn(engine, {"action": "resume", "extractor_id": "hero-harvest"}, "fraction-resume")["status"] == "completed"
    wait(55, "remaining-active")
    with engine._db() as db:
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "character", "hero", "grain") == pytest.approx(1)
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='hero-field'").fetchone()[0] == pytest.approx(9)
        state = engine._loads(db.execute("SELECT state_json FROM economy_extractors WHERE campaign_id='c' AND id='hero-harvest'").fetchone()[0])
        assert "production_control_pause_v1" not in state


def test_farm_control_event_failure_rolls_back_active_revision_and_receipt(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    original = engine._insert_event

    def fail_control_event(db, campaign_id, revision, event_type, *args, **kwargs):
        if event_type == "player_farming_control":
            raise RuntimeError("injected control event failure")
        return original(db, campaign_id, revision, event_type, *args, **kwargs)

    monkeypatch.setattr(engine, "_insert_event", fail_control_event)
    failed = _turn(engine, {"action": "pause", "extractor_id": "hero-harvest"}, "control-failure")
    assert failed["status"] == "failed"
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute("SELECT active FROM economy_extractors WHERE campaign_id='c' AND id='hero-harvest'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM player_farming_executions").fetchone()[0] == 0


def test_registered_farming_status_work_conserves_and_reopens(tmp_path) -> None:
    engine = _world(tmp_path)

    status = _turn(engine, {"action": "status"}, "farm-status")
    assert status["status"] == "completed", status
    projection = status["steps"][0]["result"]
    assert [item["id"] for item in projection["extractors"]] == ["hero-harvest"]
    assert projection["weather"] == {
        "condition": "rain",
        "precipitation": "rain",
        "precipitation_intensity": 0.5,
        "temperature_c": 12.0,
        "humidity": 0.8,
        "severity": 0.2,
        "generated_world_time": START.isoformat(),
    }

    worked = _turn(engine, {"action": "work", "extractor_id": "hero-harvest"}, "farm-work")
    assert worked["status"] == "completed", worked
    harvest = worked["steps"][0]["result"]
    assert harvest["stock_before"] == 10
    assert harvest["stock_after"] == 9
    assert harvest["inventory_before"] == 0
    assert harvest["inventory_after"] == 1
    assert harvest["simulation"]["economy_extraction"] >= 1
    assert worked["action_time"]["entries"][0]["planned_minutes"] == 60
    assert worked["action_time"]["entries"][0]["applied_minutes"] == 60

    replay = _turn(engine, {"action": "work", "extractor_id": "hero-harvest"}, "farm-work")
    assert replay["idempotent_replay"] is True
    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='hero-field'").fetchone()["qty"] == 9
        # The canonical clock settles all authored extractors.  The public farm
        # action exposed only hero's opted-in one and did not mutate other by hand.
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='other-field'").fetchone()["qty"] == 9
        economy = EconomyKernel(reopened)
        assert economy._inventory_qty_db(db, "c", "character", "hero", "grain") == 1
        assert economy._inventory_qty_db(db, "c", "character", "other", "grain") == 1


def test_registered_farming_denies_foreign_operation_without_stock_change(tmp_path) -> None:
    engine = _world(tmp_path)
    denied = _turn(engine, {"action": "work", "extractor_id": "other-harvest"}, "foreign-farm-work")
    assert denied["status"] == "failed"
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    with engine._db() as db:
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='other-field'").fetchone()["qty"] == 10


def test_registered_farming_simulation_failure_rolls_back_stock_time_and_receipt(tmp_path, monkeypatch) -> None:
    engine = _world(tmp_path)
    before_time = engine.get_campaign("c")["world_time"]

    def fail_simulation(*_args, **_kwargs):
        raise RuntimeError("injected simulation failure")

    monkeypatch.setattr(SimulationKernel, "advance_db", fail_simulation)
    failed = _turn(engine, {"action": "work", "extractor_id": "hero-harvest"}, "farm-simulation-failure")
    assert failed["status"] == "failed"
    with engine._db() as db:
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='hero-field'").fetchone()["qty"] == 10
        assert db.execute("SELECT COUNT(*) FROM player_farming_executions WHERE campaign_id='c'").fetchone()[0] == 0
    assert engine.get_campaign("c")["world_time"] == before_time
