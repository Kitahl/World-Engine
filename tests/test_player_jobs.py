from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from world_engine import WorldEngine
from world_engine.activities import ActivityKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.player_jobs import PlayerJobKernel
from world_engine.simulation import SimulationKernel

START = datetime.fromisoformat("1492-01-01T08:00:00+00:00")


@pytest.fixture
def employment(tmp_path):
    engine = WorldEngine(tmp_path / "player-jobs.sqlite3")
    engine.ensure_campaign("c", "Player jobs", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=10, max_hp=10)
    engine.upsert_character("c", "other", "Other", location="town", hp=10, max_hp=10)
    engine.upsert_npc("c", "worker", "Worker", location="town", hp=10, max_hp=10)
    engine.upsert_npc("c", "poor", "Poor employer", location="town", hp=10, max_hp=10)
    with engine._write_db() as db:
        PlayerJobKernel.install_schema_db(db)
        for kind, owner, amount in (
            ("location", "town", 10),
            ("location", "remote", 10),
            ("npc", "poor", 0),
            ("character", "hero", 0),
        ):
            db.execute(
                """INSERT INTO owner_balances(
                       campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c',?,?, 'gp',?,?)""",
                (kind, owner, amount, engine._now()),
            )
    return engine


def _job(
    engine: WorldEngine,
    job_id: str,
    *,
    location: str = "town",
    visibility: str | None = "public",
    employer_kind: str = "location",
    employer_id: str | None = None,
    wage: float = 2,
    wage_mode: str = "completed_shift",
    shift_minutes: int = 60,
    capacity: int = 1,
) -> None:
    metadata = {
        "employment_terms": {
            "employer_kind": employer_kind,
            "employer_id": employer_id or location,
            "currency_key": "gp",
            "wage_amount": wage,
            "shift_minutes": shift_minutes,
            "wage_mode": wage_mode,
            "max_commute_hours": 0,
        }
    }
    if visibility is not None:
        metadata["advertisement"] = {"visibility": visibility}
    NpcLifeKernel(engine).create_job(
        "c", job_id, "local_labor", f"Work {job_id}", location_id=location,
        capacity=capacity, metadata=metadata,
    )


def _balance(engine: WorldEngine, kind: str, owner: str) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind=? AND owner_id=? AND currency_key='gp'""",
            (kind, owner),
        ).fetchone()
    return float(row["amount"]) if row else 0.0


def _call(engine: WorldEngine, action: str, key: str = "job-command", **params):
    return engine.institution_interact(
        "c", action, "character", "hero",
        {"action": action, "_server_execution_key": key, **params},
    )


def test_quotes_only_local_public_funded_jobs_and_empty_is_truthful(employment):
    assert _call(employment, "work_offers")["offers"] == []
    _job(employment, "local-public")
    _job(employment, "private", visibility=None)
    _job(employment, "remote-public", location="remote")
    _job(
        employment, "unfunded", employer_kind="npc", employer_id="poor", wage=2
    )
    _job(employment, "pro-rata", wage_mode="pro_rata")

    before = employment.get_campaign("c")
    result = _call(employment, "work_offers")

    assert result == {
        "action": "work_offers",
        "offers": [{
            "job_id": "local-public",
            "title": "Work local-public",
            "kind": "local_labor",
            "location_id": "town",
            "shift_minutes": 60,
            "payment": {"currency_key": "gp", "amount": 2.0},
            "available_slots": 1,
        }],
    }
    assert employment.get_campaign("c") == before
    encoded = employment._dumps(result)
    assert "employer" not in encoded
    assert "private" not in encoded
    assert "pro-rata" not in encoded

    public = PlayerJobKernel(employment)
    with employment._db() as db:
        for hidden in ("private", "remote-public", "pro-rata"):
            with pytest.raises(KeyError, match="unavailable"):
                public.validate_references_db(
                    db, "c", "hero", "work_shift", {"job_id": hidden}
                )
    assert public.quote_duration(
        "c", "hero", {"action": "work_shift", "job_id": "unfunded"}
    ) == 60


def test_mutation_rechecks_active_save_binding_under_write_lock(employment):
    _job(employment, "local-public")
    employment.ensure_save_slot_for_campaign(
        "c", active_character_id="other", activate=True
    )
    before = employment.get_campaign("c")

    with pytest.raises(PermissionError, match="ACTIVE_SAVE_CHARACTER"):
        _call(employment, "work_shift", job_id="local-public")

    assert employment.get_campaign("c") == before
    assert _balance(employment, "character", "hero") == 0


def test_explicit_shift_advances_exact_time_pays_once_and_conserves_money(employment):
    _job(employment, "local-public")
    before_total = _balance(employment, "location", "town") + _balance(
        employment, "character", "hero"
    )

    result = _call(employment, "work_shift", job_id="local-public")

    assert result["action"] == "work_shift"
    assert result["applied_minutes"] == 60
    assert result["shift"]["status"] == "completed"
    assert result["shift"]["payment"] == {
        "currency_key": "gp", "amount": 2.0, "paid": True,
    }
    assert employment.get_campaign("c")["world_time"] == (
        START + timedelta(minutes=60)
    ).isoformat()
    assert _balance(employment, "location", "town") == pytest.approx(8)
    assert _balance(employment, "character", "hero") == pytest.approx(2)
    assert _balance(employment, "location", "town") + _balance(
        employment, "character", "hero"
    ) == pytest.approx(before_total)
    before = employment.get_campaign("c")
    assert _call(employment, "work_shift", job_id="local-public") == result
    assert employment.get_campaign("c") == before
    assert _balance(employment, "character", "hero") == pytest.approx(2)
    with employment._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE event_type='player_employment_payment'"
        ).fetchone()[0] == 1


def test_public_turn_uses_kernel_time_once_and_returns_canonical_shift(employment):
    _job(employment, "local-public")
    result = employment.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{
            "intent_id": "work",
            "type": "institutions",
            "parameters": {"action": "work_shift", "job_id": "local-public"},
        }],
        idempotency_key="public-work-turn",
        enforce_pbem=True,
    )

    assert result["status"] == "completed"
    step = result["steps"][0]
    assert step["status"] == "completed"
    assert step["result"]["shift"]["status"] == "completed"
    assert step["action_time"]["mode"] == "kernel_owned"
    assert step["action_time"]["planned_minutes"] == 60
    assert step["action_time"]["applied_minutes"] == 60
    assert employment.get_campaign("c")["world_time"] == (
        START + timedelta(minutes=60)
    ).isoformat()


def test_work_inputs_cannot_override_time_pay_or_result(employment):
    _job(employment, "local-public")
    for forged in (
        {"minutes": 1}, {"wage_amount": 999}, {"result": {"paid": True}},
        {"employer_id": "hero"},
    ):
        with pytest.raises(ValueError, match="unsupported"):
            _call(employment, "work_shift", job_id="local-public", **forged)
    assert employment.get_campaign("c")["world_time"] == START.isoformat()
    assert _balance(employment, "character", "hero") == 0


def test_player_reservation_counts_against_npc_capacity_and_locks_terms(employment):
    _job(employment, "shared")
    now = employment._now()
    with employment._write_db() as db:
        db.execute(
            """INSERT INTO player_job_shifts(
                   campaign_id,id,job_id,character_id,status,started_world_time,
                   employer_kind,employer_id,currency_key,wage_amount,wage_mode,shift_minutes,
                   request_digest,created_at,updated_at)
               VALUES('c','shift','shared','hero','active',?,'location','town','gp',2,
                      'completed_shift',60,'digest',?,?)""",
            (START.isoformat(), now, now),
        )
        with pytest.raises(ValueError, match="capacity exhausted"):
            NpcLifeKernel(employment)._reserve_job_preflight_db(
                db, "c", "shared", "worker", world_time=START.isoformat()
            )
        with pytest.raises(ValueError, match="cannot change"):
            NpcLifeKernel(employment)._save_employment_terms_db(
                db, "c", "shared", {
                    "employer_kind": "location", "employer_id": "town",
                    "currency_key": "gp", "wage_amount": 9,
                    "shift_minutes": 60, "wage_mode": "completed_shift",
                    "max_commute_hours": 0,
                },
            )


def test_cancel_releases_an_owned_shift_without_payment(employment):
    _job(employment, "local-public")
    now = employment._now()
    with employment._write_db() as db:
        db.execute(
            """INSERT INTO player_job_shifts(
                   campaign_id,id,job_id,character_id,status,started_world_time,
                   employer_kind,employer_id,currency_key,wage_amount,wage_mode,shift_minutes,
                   request_digest,created_at,updated_at)
               VALUES('c','shift','local-public','hero','active',?,'location','town',
                      'gp',2,'completed_shift',60,'digest',?,?)""",
            (START.isoformat(), now, now),
        )
    cancelled = _call(
        employment, "cancel_work_shift", key="cancel", shift_id="shift"
    )
    assert cancelled["shift"]["status"] == "cancelled"
    assert cancelled["shift"]["blocked_reason"] == "player_cancelled"
    assert cancelled["applied_minutes"] == 0
    assert _balance(employment, "character", "hero") == 0
    before = employment.get_campaign("c")
    assert _call(
        employment, "cancel_work_shift", key="cancel", shift_id="shift"
    ) == cancelled
    assert employment.get_campaign("c") == before


def test_funds_lost_during_shift_become_payment_due_then_settle_once(
    employment, monkeypatch,
):
    _job(employment, "local-public")
    original = ActivityKernel.advance_wait_db

    def exhaust_after_wait(kernel, db, *args, **kwargs):
        result = original(kernel, db, *args, **kwargs)
        db.execute(
            """UPDATE owner_balances SET amount=0
               WHERE campaign_id='c' AND owner_kind='location' AND owner_id='town'
                 AND currency_key='gp'"""
        )
        return result

    monkeypatch.setattr(ActivityKernel, "advance_wait_db", exhaust_after_wait)
    worked = _call(employment, "work_shift", job_id="local-public")
    assert worked["shift"]["status"] == "payment_due"
    assert worked["shift"]["blocked_reason"] == "insufficient_funds"
    assert worked["shift"]["payment"]["paid"] is False
    assert _balance(employment, "character", "hero") == 0

    with employment._write_db() as db:
        db.execute(
            """UPDATE owner_balances SET amount=10
               WHERE campaign_id='c' AND owner_kind='location' AND owner_id='town'
                 AND currency_key='gp'"""
        )
    settled = _call(
        employment,
        "resume_work_shift",
        key="settle-payment",
        shift_id=worked["shift"]["shift_id"],
    )
    assert settled["applied_minutes"] == 0
    assert settled["shift"]["status"] == "completed"
    assert settled["shift"]["payment"]["paid"] is True
    assert _balance(employment, "character", "hero") == pytest.approx(2)


def test_interrupted_shift_preserves_progress_and_resumes_exact_residual(
    employment, monkeypatch,
):
    _job(employment, "local-public")
    original = SimulationKernel.advance_db
    calls = 0

    def interrupt_once(kernel, db, campaign_id, minutes, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 1:
            return original(kernel, db, campaign_id, minutes, **kwargs)
        campaign = dict(
            db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        )
        finish = datetime.fromisoformat(campaign["world_time"]) + timedelta(minutes=30)
        db.execute(
            "UPDATE campaigns SET world_time=?,updated_at=? WHERE id=?",
            (finish.isoformat(), employment._now(), campaign_id),
        )
        employment._next_revision(db, campaign_id)
        updated = dict(
            db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        )
        updated["settings"] = employment._loads(updated.pop("settings_json"))
        updated["simulation"] = {}
        updated["simulation_stop"] = {
            "event_id": 1,
            "event_type": "test_interruption",
            "world_time": finish.isoformat(),
            "region": "town",
            "visibility": "public",
        }
        return updated

    monkeypatch.setattr(SimulationKernel, "advance_db", interrupt_once)
    interrupted = _call(employment, "work_shift", job_id="local-public")
    assert interrupted["applied_minutes"] == 30
    assert interrupted["shift"]["status"] == "interrupted"
    assert interrupted["activity"]["remaining_minutes"] == 30
    assert _balance(employment, "character", "hero") == 0

    resumed = _call(
        employment,
        "resume_work_shift",
        key="resume",
        shift_id=interrupted["shift"]["shift_id"],
    )
    assert resumed["applied_minutes"] == 30
    assert resumed["shift"]["status"] == "completed"
    assert resumed["activity"]["remaining_minutes"] == 0
    assert employment.get_campaign("c")["world_time"] == (
        START + timedelta(minutes=60)
    ).isoformat()
    assert _balance(employment, "character", "hero") == pytest.approx(2)


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("move", "actor_moved"),
        ("injure", "actor_incapacitated"),
        ("combat", "combat_active"),
    ],
)
def test_completion_rechecks_moved_injured_and_combat_without_paying(
    employment, monkeypatch, mutation, reason,
):
    _job(employment, "local-public")
    original = ActivityKernel.advance_wait_db

    def mutate_after_wait(kernel, db, *args, **kwargs):
        result = original(kernel, db, *args, **kwargs)
        if mutation == "move":
            db.execute(
                "UPDATE characters SET location='remote' WHERE campaign_id='c' AND id='hero'"
            )
        elif mutation == "injure":
            db.execute(
                "UPDATE characters SET hp=0 WHERE campaign_id='c' AND id='hero'"
            )
        else:
            db.execute(
                """INSERT INTO combats(
                       campaign_id,id,status,location,participants_json,initiative_json,
                       created_at,updated_at)
                   VALUES('c','fight','active','town','[]','[]',?,?)""",
                (employment._now(), employment._now()),
            )
            db.execute(
                """INSERT INTO combat_positions(
                       campaign_id,combat_id,actor_kind,actor_id,x,y,cover)
                   VALUES('c','fight','character','hero',0,0,'none')"""
            )
        return result

    monkeypatch.setattr(ActivityKernel, "advance_wait_db", mutate_after_wait)
    result = _call(employment, "work_shift", job_id="local-public")

    assert result["applied_minutes"] == 60
    assert result["shift"]["status"] == "cancelled"
    assert result["shift"]["blocked_reason"] == reason
    assert result["shift"]["payment"]["paid"] is False
    assert _balance(employment, "character", "hero") == 0
    assert _balance(employment, "location", "town") == 10
