from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.organizations import OrganizationKernel


UTC = timezone.utc
START = datetime(1492, 7, 1, tzinfo=UTC)


def _world(tmp_path, *, co_located: bool = True, funded: float = 10.0):
    engine = WorldEngine(tmp_path / "employment.sqlite3")
    engine.ensure_campaign("c", "Employment", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "shop", "Shop")
    engine.save_location_link("c", "home", "shop", 0.5, bidirectional=True)
    engine.upsert_faction("c", "guild", "Guild")
    OrganizationKernel(engine).save_profile("c", "guild", kind="guild")
    engine.upsert_npc(
        "c", "worker", "Worker", hp=5, max_hp=5,
        location="shop" if co_located else "home",
    )
    life = NpcLifeKernel(engine)
    life.create_job("c", "job", "labor", "Paid work", location_id="shop")
    life.save_employment_terms(
        "c", "job", employer_kind="faction", employer_id="guild",
        wage_amount=1, shift_minutes=480, max_commute_hours=2,
        wage_mode="completed_shift",
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "faction", "guild", "gp", funded)
    life.reserve_job("c", "job", "worker")
    return engine, life


def _step(engine: WorldEngine, life: NpcLifeKernel, when: datetime):
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return life.step_jobs_db(db, "c", revision, when)


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", kind, owner_id, "gp")


def _reservation(engine: WorldEngine):
    with engine._db() as db:
        return dict(db.execute(
            "SELECT * FROM npc_job_reservations WHERE campaign_id='c' AND job_id='job' AND npc_id='worker'"
        ).fetchone())


def test_funded_elapsed_shift_pays_once_and_replay_is_inert(tmp_path) -> None:
    engine, life = _world(tmp_path)
    boundary = START + timedelta(days=1)
    first = _step(engine, life, boundary)
    assert first["attempted"] == first["settled"] == first["payments"] == 1
    assert first["work_minutes"] == 480
    assert _balance(engine, "faction", "guild") == pytest.approx(9)
    assert _balance(engine, "npc", "worker") == pytest.approx(1)

    replay = _step(engine, life, boundary)
    assert replay["replayed"] == 1
    assert replay["work_minutes"] == replay["payments"] == 0
    assert _balance(engine, "faction", "guild") == pytest.approx(9)
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='employment_payment'"
        ).fetchone()[0] == 1


def test_zero_hp_interval_is_checked_without_release_and_recovery_resumes(tmp_path) -> None:
    engine, life = _world(tmp_path)
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='worker'")
    blocked = _step(engine, life, START + timedelta(hours=8))
    row = _reservation(engine)
    assert blocked["blocked"] == 1
    assert row["status"] == "active"
    assert row["blocked_code"] == "actor_incapacitated"
    assert row["last_settled_world_time"] == (START + timedelta(hours=8)).isoformat()
    assert row["unpaid_work_minutes"] == 0
    assert _balance(engine, "npc", "worker") == 0

    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=5 WHERE campaign_id='c' AND id='worker'")
    resumed = _step(engine, life, START + timedelta(hours=16))
    assert resumed["work_minutes"] == 480
    assert resumed["payments"] == 1
    assert _balance(engine, "npc", "worker") == pytest.approx(1)


def test_commute_requires_elapsed_time_and_stale_route_cannot_arrive(tmp_path) -> None:
    engine, life = _world(tmp_path, co_located=False)
    partial = _step(engine, life, START + timedelta(minutes=10))
    assert partial["work_minutes"] == partial["payments"] == 0
    assert engine.get_npc("c", "worker")["location"] == "home"
    assert _reservation(engine)["remaining_commute_minutes"] == 20

    with engine._write_db() as db:
        db.execute("DELETE FROM location_links WHERE campaign_id='c'")
    blocked = _step(engine, life, START + timedelta(minutes=20))
    assert blocked["blocked"] == 1
    assert _reservation(engine)["remaining_commute_minutes"] == 20
    assert engine.get_npc("c", "worker")["location"] == "home"
    assert _balance(engine, "npc", "worker") == 0


def test_midnight_split_is_chunk_invariant_and_tracks_new_day_minutes(tmp_path) -> None:
    def run(path, boundaries):
        engine = WorldEngine(path)
        start = START + timedelta(hours=23, minutes=55)
        engine.ensure_campaign("c", "Employment", start.isoformat())
        engine.upsert_location("c", "shop", "Shop")
        engine.upsert_faction("c", "guild", "Guild")
        OrganizationKernel(engine).save_profile("c", "guild", kind="guild")
        engine.upsert_npc("c", "worker", "Worker", hp=5, max_hp=5, location="shop")
        life = NpcLifeKernel(engine)
        life.create_job("c", "job", "labor", "Paid work", location_id="shop")
        life.save_employment_terms(
            "c", "job", employer_kind="faction", employer_id="guild",
            wage_amount=48, shift_minutes=480, max_commute_hours=0, wage_mode="pro_rata",
        )
        with engine._write_db() as db:
            EconomyKernel(engine)._set_balance_db(db, "c", "faction", "guild", "gp", 100)
        life.reserve_job("c", "job", "worker")
        for boundary in boundaries:
            _step(engine, life, boundary)
        return _balance(engine, "npc", "worker"), _reservation(engine)

    end = START + timedelta(days=1, minutes=5)
    one_balance, one_row = run(tmp_path / "one.sqlite3", [end])
    split_balance, split_row = run(
        tmp_path / "split.sqlite3", [START + timedelta(days=1), end]
    )
    assert one_balance == split_balance == pytest.approx(1)
    assert one_row["last_work_minutes"] == split_row["last_work_minutes"] == 5


def test_unfunded_interval_has_no_commute_work_or_retroactive_pay(tmp_path) -> None:
    engine, life = _world(tmp_path, co_located=False, funded=0)
    blocked = _step(engine, life, START + timedelta(hours=9))
    row = _reservation(engine)
    assert blocked["blocked"] == 1
    assert row["remaining_commute_minutes"] == 30
    assert row["unpaid_work_minutes"] == 0
    assert engine.get_npc("c", "worker")["location"] == "home"

    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "faction", "guild", "gp", 10)
    resumed = _step(engine, life, START + timedelta(hours=17, minutes=30))
    assert resumed["work_minutes"] == 480
    assert resumed["payments"] == 1
    assert _balance(engine, "npc", "worker") == pytest.approx(1)


def test_bounded_scheduler_rotates_past_first_256_workers(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "fair.sqlite3")
    engine.ensure_campaign("c", "Employment", START.isoformat())
    engine.upsert_location("c", "shop", "Shop")
    engine.upsert_faction("c", "guild", "Guild")
    OrganizationKernel(engine).save_profile("c", "guild", kind="guild")
    life = NpcLifeKernel(engine)
    life.create_job("c", "job", "labor", "Paid work", location_id="shop", capacity=257)
    life.save_employment_terms(
        "c", "job", employer_kind="faction", employer_id="guild",
        wage_amount=0, shift_minutes=1, max_commute_hours=0, wage_mode="pro_rata",
    )
    with engine._write_db() as db:
        db.executemany(
            """INSERT INTO npcs(campaign_id,id,name,hp,max_hp,location,updated_at)
               VALUES('c',?,?,1,1,'shop',?)""",
            [(f"worker-{index:03d}", f"Worker {index}", engine._now()) for index in range(257)],
        )
        for index in range(257):
            life._reserve_job_db(
                db, "c", "job", f"worker-{index:03d}", world_time=START.isoformat(),
            )
    first = _step(engine, life, START + timedelta(minutes=1))
    assert first["attempted"] == 256
    assert first["work_minutes"] == 256
    with engine._db() as db:
        assert db.execute(
            """SELECT last_settled_world_time FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='job' AND npc_id='worker-256'"""
        ).fetchone()[0] is None
    second = _step(engine, life, START + timedelta(minutes=2))
    assert second["attempted"] == 256
    with engine._db() as db:
        assert db.execute(
            """SELECT last_settled_world_time FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='job' AND npc_id='worker-256'"""
        ).fetchone()[0] == (START + timedelta(minutes=2)).isoformat()


def test_nonemployment_commitment_consumes_interval_before_work(tmp_path) -> None:
    engine, life = _world(tmp_path)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO sim_agent_state(
                   campaign_id,npc_id,last_action,last_score,last_decision_time,committed_until,updated_at)
               VALUES('c','worker','other',1,?,?,?)""",
            (START.isoformat(), (START + timedelta(hours=4)).isoformat(), engine._now()),
        )
    result = _step(engine, life, START + timedelta(hours=8))
    assert result["work_minutes"] == 240
    assert result["payments"] == 0
    row = _reservation(engine)
    assert row["unpaid_work_minutes"] == 240
    assert row["last_settled_world_time"] == (START + timedelta(hours=8)).isoformat()


def test_paid_v1_rejects_legacy_requirements_effects_and_operator_collision(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "guards.sqlite3")
    engine.ensure_campaign("c", "Employment", START.isoformat())
    engine.upsert_location("c", "shop", "Shop")
    engine.upsert_faction("c", "guild", "Guild")
    OrganizationKernel(engine).save_profile("c", "guild", kind="guild")
    engine.upsert_npc("c", "worker", "Worker", hp=1, max_hp=1, location="shop")
    life = NpcLifeKernel(engine)
    life.create_job(
        "c", "unsupported", "labor", "Unsupported", location_id="shop",
        requirements={"skill": "smith"}, effects=[{"op": "anything"}],
    )
    with pytest.raises(ValueError, match="empty legacy requirements and effects"):
        life.save_employment_terms(
            "c", "unsupported", employer_kind="faction", employer_id="guild",
            wage_amount=1, wage_mode="completed_shift",
        )

    life.create_job("c", "job", "labor", "Paid work", location_id="shop")
    life.save_employment_terms(
        "c", "job", employer_kind="faction", employer_id="guild",
        wage_amount=1, wage_mode="completed_shift",
    )
    life.reserve_job("c", "job", "worker")
    from world_engine.mechanisms import MechanismKernel
    MechanismKernel(engine).save_operator(
        "c", {"id": "employment.work.v1", "bindings": {"actor": {"kinds": ["npc"]}},
              "planning_effects": {"alien": True}},
    )
    with pytest.raises(RuntimeError, match="system operator collision"):
        _step(engine, life, START + timedelta(hours=8))


def test_active_paid_job_recreation_cannot_drift_or_erase_terms(tmp_path) -> None:
    engine, life = _world(tmp_path)
    original = life.get_job("c", "job")
    with pytest.raises(ValueError, match="capacity"):
        life.create_job("c", "job", "labor", "Paid work", location_id="shop", capacity=0)
    with pytest.raises(ValueError, match="finite"):
        life.create_job("c", "job", "labor", "Paid work", location_id="shop", priority=float("nan"))
    with pytest.raises(ValueError, match="active paid job"):
        life.create_job("c", "job", "labor", "Paid work", location_id="shop")
    engine.upsert_location("c", "elsewhere", "Elsewhere")
    with pytest.raises(ValueError, match="active paid job"):
        life.create_job(
            "c", "job", "labor", "Paid work", location_id="elsewhere",
            metadata=original["metadata"],
        )
    changed = dict(original["metadata"])
    changed["employment_terms"] = {**changed["employment_terms"], "wage_amount": 99}
    with pytest.raises(ValueError, match="active paid job"):
        life.create_job(
            "c", "job", "labor", "Paid work", location_id="shop", metadata=changed,
        )
    after = life.get_job("c", "job")
    assert after["location_id"] == "shop"
    assert after["capacity"] == 1
    assert after["metadata"] == original["metadata"]
    assert after["status"] == "active"


def test_pro_rata_cumulative_rounding_matches_480_one_minute_chunks(tmp_path) -> None:
    def settle(path, chunk_minutes):
        engine = WorldEngine(path)
        engine.ensure_campaign("c", "Employment", START.isoformat())
        engine.upsert_location("c", "shop", "Shop")
        engine.upsert_faction("c", "guild", "Guild")
        OrganizationKernel(engine).save_profile("c", "guild", kind="guild")
        engine.upsert_npc("c", "worker", "Worker", hp=1, max_hp=1, location="shop")
        life = NpcLifeKernel(engine)
        life.create_job("c", "job", "labor", "Paid work", location_id="shop")
        life.save_employment_terms(
            "c", "job", employer_kind="faction", employer_id="guild",
            wage_amount=0.1, shift_minutes=480, max_commute_hours=0,
            wage_mode="pro_rata",
        )
        with engine._write_db() as db:
            economy = EconomyKernel(engine)
            economy._set_balance_db(db, "c", "faction", "guild", "gp", 1)
            life._reserve_job_db(db, "c", "job", "worker", world_time=START.isoformat())
            revision = int(db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0])
            elapsed = 0
            while elapsed < 480:
                elapsed += chunk_minutes
                life._settle_job_db(
                    db, "c", "job", "worker", revision,
                    (START + timedelta(minutes=elapsed)).isoformat(), f"direct-{elapsed}",
                )
            row = db.execute(
                "SELECT total_work_minutes,paid_amount FROM npc_job_reservations WHERE campaign_id='c' AND job_id='job' AND npc_id='worker'"
            ).fetchone()
            balance = economy._balance_db(db, "c", "npc", "worker", "gp")
        return int(row["total_work_minutes"]), float(row["paid_amount"]), balance

    whole = settle(tmp_path / "whole.sqlite3", 480)
    ten = settle(tmp_path / "ten.sqlite3", 10)
    minute = settle(tmp_path / "minute.sqlite3", 1)
    assert whole[:2] == ten[:2] == minute[:2] == (480, 0.1)
    assert round(whole[2], 9) == round(ten[2], 9) == round(minute[2], 9) == 0.1


def test_earlier_or_no_elapsed_settlement_preserves_cursor_allowance_and_occupancy(tmp_path) -> None:
    engine, life = _world(tmp_path)
    boundary = START + timedelta(hours=8)
    _step(engine, life, boundary)
    before = _reservation(engine)
    assert before["occupied_through_world_time"] == boundary.isoformat()
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='worker'")
        revision = int(db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0])
        result = life._settle_job_db(
            db, "c", "job", "worker", revision,
            (START + timedelta(hours=4)).isoformat(), "earlier-direct",
        )
    after = _reservation(engine)
    assert result["status"] == "no_elapsed"
    assert after["last_settled_world_time"] == before["last_settled_world_time"]
    assert after["last_work_minutes"] == before["last_work_minutes"]
    assert after["occupied_through_world_time"] == before["occupied_through_world_time"]


def test_expiry_settles_earned_interval_before_releasing_reservation(tmp_path) -> None:
    engine, life = _world(tmp_path)
    life.release_job("c", "job", "worker")
    life.save_employment_terms(
        "c", "job", employer_kind="faction", employer_id="guild",
        wage_amount=48, shift_minutes=480, max_commute_hours=0,
        wage_mode="pro_rata",
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "faction", "guild", "gp", 100)
    expiry = START + timedelta(hours=4)
    life.reserve_job("c", "job", "worker", expires_world_time=expiry.isoformat())

    result = _step(engine, life, START + timedelta(hours=8))
    row = _reservation(engine)

    assert result["work_minutes"] == 240
    assert result["payments"] == 1
    assert result["expired"] == 1
    assert _balance(engine, "npc", "worker") == pytest.approx(24)
    assert row["last_settled_world_time"] == expiry.isoformat()
    assert row["total_work_minutes"] == 240
    assert row["paid_amount"] == pytest.approx(24)
    assert row["status"] == "expired"
    assert row["blocked_code"] == "reservation_expired"
    assert life.get_job("c", "job")["status"] == "open"


def test_legacy_faction_employer_without_organization_profile_remains_valid(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "legacy-faction.sqlite3")
    engine.ensure_campaign("c", "Legacy faction", START.isoformat())
    engine.upsert_location("c", "shop", "Shop")
    engine.upsert_faction("c", "guild", "Guild")
    engine.upsert_npc("c", "worker", "Worker", hp=1, max_hp=1, location="shop")
    life = NpcLifeKernel(engine)
    life.create_job("c", "job", "labor", "Paid work", location_id="shop")
    life.save_employment_terms(
        "c", "job", employer_kind="faction", employer_id="guild",
        wage_amount=1, shift_minutes=60, max_commute_hours=0,
        wage_mode="completed_shift",
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "faction", "guild", "gp", 1)
    life.reserve_job("c", "job", "worker")

    assert _step(engine, life, START + timedelta(hours=1))["payments"] == 1
    assert _balance(engine, "npc", "worker") == pytest.approx(1)
