"""Adversarial public-turn checks for player-paid employment."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.npc_life import NpcLifeKernel
from world_engine.simulation import SimulationKernel

START = datetime.fromisoformat("2020-01-01T08:00:00+00:00")


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "public-job-adversarial.sqlite3")
    engine.ensure_campaign("c", "Public job attacks", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "elsewhere", "Elsewhere")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character("c", "other", "Other", hp=10, max_hp=10, location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES('c','location','town','gp',20,?)""",
            (engine._now(),),
        )
    NpcLifeKernel(engine).create_job(
        "c", "job", "labor", "Public labor", location_id="town", capacity=1,
        metadata={
            "advertisement": {"visibility": "public"},
            "employment_terms": {
                "employer_kind": "location", "employer_id": "town",
                "currency_key": "gp", "wage_amount": 2,
                "shift_minutes": 60, "wage_mode": "completed_shift",
                "max_commute_hours": 0,
            },
        },
    )
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    return engine


def _turn(engine: WorldEngine, actor_id: str, action: str, key: str, **parameters):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id=actor_id, mode="execute",
        intents=[{
            "capability": "institutions.interact",
            "parameters": {"action": action, **parameters},
        }],
        enforce_pbem=True,
        idempotency_key=key,
    )


def _balance(engine: WorldEngine, owner_id: str) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind IN ('location','character') AND owner_id=? AND currency_key='gp'""",
            (owner_id,),
        ).fetchone()
    return float(row["amount"]) if row else 0.0


def test_root_turn_interruption_then_resume_pays_once_for_exact_residual(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    original = SimulationKernel.advance_db
    calls = 0

    def interrupt_once(kernel, db, campaign_id, minutes, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 1:
            return original(kernel, db, campaign_id, minutes, **kwargs)
        finish = START + timedelta(minutes=30)
        db.execute(
            "UPDATE campaigns SET world_time=?,updated_at=? WHERE id=?",
            (finish.isoformat(), engine._now(), campaign_id),
        )
        engine._next_revision(db, campaign_id)
        updated = dict(db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone())
        updated["settings"] = engine._loads(updated.pop("settings_json"))
        updated["simulation"] = {}
        updated["simulation_stop"] = {
            "event_id": 1, "event_type": "adversarial_interrupt",
            "world_time": finish.isoformat(), "region": "town", "visibility": "public",
        }
        return updated

    monkeypatch.setattr(SimulationKernel, "advance_db", interrupt_once)
    interrupted = _turn(engine, "hero", "work_shift", "interrupt", job_id="job")
    step = interrupted["steps"][0]
    assert step["result"]["shift"]["status"] == "interrupted"
    assert step["action_time"]["applied_minutes"] == 30
    assert step["result"]["activity"]["remaining_minutes"] == 30
    assert _balance(engine, "hero") == 0

    shift_id = step["result"]["shift"]["shift_id"]
    resumed = _turn(engine, "hero", "resume_work_shift", "resume", shift_id=shift_id)
    resumed_step = resumed["steps"][0]
    assert resumed_step["result"]["shift"]["status"] == "completed"
    assert resumed_step["action_time"]["applied_minutes"] == 30
    assert engine.get_campaign("c")["world_time"] == (START + timedelta(minutes=60)).isoformat()
    assert _balance(engine, "hero") == 2
    assert _balance(engine, "town") == 18
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='player_employment_payment'"
        ).fetchone()[0] == 1


def test_foreign_shift_and_active_save_actor_are_not_publicly_usable(tmp_path):
    engine = _world(tmp_path)
    now = engine._now()
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO player_job_shifts(
                   campaign_id,id,job_id,character_id,status,started_world_time,
                   employer_kind,employer_id,currency_key,wage_amount,wage_mode,shift_minutes,
                   request_digest,created_at,updated_at)
               VALUES('c','other-shift','job','other','active',?,'location','town','gp',2,
                      'completed_shift',60,'attack',?,?)""",
            (START.isoformat(), now, now),
        )
    foreign = _turn(engine, "hero", "get_work_shift", "foreign-read", shift_id="other-shift")
    assert foreign["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert foreign["steps"][0]["error"]["stage"] == "availability"
    forged_actor = _turn(engine, "other", "work_shift", "other-work", job_id="job")
    assert forged_actor["steps"][0]["error"]["stage"] == "authorization"
    assert _balance(engine, "other") == 0
    assert _balance(engine, "hero") == 0


def test_capacity_blocks_second_character_before_money_or_clock_change(tmp_path):
    engine = _world(tmp_path)
    now = engine._now()
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO player_job_shifts(
                   campaign_id,id,job_id,character_id,status,started_world_time,
                   employer_kind,employer_id,currency_key,wage_amount,wage_mode,shift_minutes,
                   request_digest,created_at,updated_at)
               VALUES('c','hero-shift','job','hero','active',?,'location','town','gp',2,
                      'completed_shift',60,'held-slot',?,?)""",
            (START.isoformat(), now, now),
        )
        db.execute(
            "UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c' AND status='active'"
        )
    before = engine.get_campaign("c")
    rejected = _turn(engine, "other", "work_shift", "capacity", job_id="job")
    assert rejected["steps"][0]["error"]["stage"] == "feasibility"
    assert engine.get_campaign("c") == before
    assert _balance(engine, "town") == 20
    assert _balance(engine, "other") == 0


def test_maximum_authored_shift_is_not_caller_reducible(tmp_path):
    engine = _world(tmp_path)
    with engine._write_db() as db:
        row = db.execute("SELECT metadata_json FROM npc_jobs WHERE campaign_id='c' AND id='job'").fetchone()
        metadata = engine._loads(row["metadata_json"])
        metadata["employment_terms"]["shift_minutes"] = 720
        db.execute("UPDATE npc_jobs SET metadata_json=? WHERE campaign_id='c' AND id='job'", (engine._dumps(metadata),))
    result = _turn(engine, "hero", "work_shift", "max-shift", job_id="job")
    assert result["steps"][0]["action_time"]["planned_minutes"] == 720
    assert result["steps"][0]["action_time"]["applied_minutes"] == 720
    assert engine.get_campaign("c")["world_time"] == (START + timedelta(minutes=720)).isoformat()
    with pytest.raises(ActionContractError):
        _turn(engine, "hero", "work_shift", "forged-short", job_id="job", minutes=1)
