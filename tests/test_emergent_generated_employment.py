from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel
from world_engine.economy import EconomyKernel
from world_engine.npc_life import (
    EMPLOYMENT_RESERVE_OPERATOR,
    EMPLOYMENT_WORK_OPERATOR,
    NpcLifeKernel,
)
from world_engine.procedural import (
    GENERATION_CONTRACT_VERSION,
    ProceduralWorldGenerator,
    _digest,
)


START = datetime(1492, 1, 1, 12, tzinfo=timezone.utc)
CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}
PROFILE = {
    "wage_mode": "completed_shift",
    "wage_amount": 1,
    "currency_key": "gp",
    "shift_minutes": 480,
    "max_commute_hours": 0,
    "job_capacity": 1,
    "wealth_need": 80,
}


def _engine(tmp_path, name: str = "generated.sqlite3") -> WorldEngine:
    engine = WorldEngine(tmp_path / name)
    engine.ensure_campaign("c", "Generated employment", START.isoformat())
    engine.set_simulation_seed("c", 604)
    return engine


def _generated(engine: WorldEngine, *, namespace: str = "paid") -> dict:
    return engine.generate_world(
        "employment-seed",
        CONFIG,
        namespace=namespace,
        employment_profile=PROFILE,
    )


def _redigest(payload: dict, engine: WorldEngine) -> dict:
    generation = payload["_generation"]
    generation["base_revision"] = engine.get_campaign("c")["revision"]
    document = {
        "contract_version": generation["contract_version"],
        "seed": generation["seed"],
        "namespace": generation["namespace"],
        "mode": generation["mode"],
        "anchor_location_id": generation["anchor_location_id"],
        "config": generation["config"],
        "payload": {key: value for key, value in payload.items() if key != "_generation"},
        "runtime": generation["runtime"],
        "employment_profile": ProceduralWorldGenerator.normalize_employment_profile(
            generation["employment_profile"]
        ),
    }
    generation["content_digest"] = _digest(document)
    return payload


def test_optional_profile_is_deterministic_and_none_is_exact_legacy_payload() -> None:
    generator = ProceduralWorldGenerator()
    omitted = generator.generate("same", CONFIG, namespace="legacy")
    explicit_none = generator.generate(
        "same", CONFIG, namespace="legacy", employment_profile=None
    )
    assert explicit_none == omitted
    assert "employment_profile" not in omitted["payload"]["_generation"]
    assert "employment_jobs" not in omitted["payload"]["_generation"]["runtime"]

    funded = generator.generate(
        "same", CONFIG, namespace="paid", employment_profile=PROFILE
    )
    repeated = generator.generate(
        "same", CONFIG, namespace="paid", employment_profile=PROFILE
    )
    assert repeated == funded
    payload = funded["payload"]
    jobs = payload["_generation"]["runtime"]["employment_jobs"]
    assert len(jobs) == len(payload["locations"]) == 3
    assert {job["location_id"] for job in jobs} == {
        location["id"] for location in payload["locations"]
    }
    assert all(job["id"].startswith("paid__") for job in jobs)
    assert all(job["metadata"] == {
        "generated_namespace": "paid",
        "advertisement": {"visibility": "public"},
    } for job in jobs)
    assert all(job["requirements"] == {} and job["effects"] == [] for job in jobs)
    assert all(job["terms"]["employer_id"] == job["location_id"] for job in jobs)
    citizen = next(row for row in payload["archetypes"] if row["id"].endswith("__archetype_citizen"))
    assert citizen["needs"]["wealth"]["value"] == 80

    legacy = ProceduralWorldGenerator()
    legacy.contract_version = "WEGEN-1.2"
    with pytest.raises(ValueError, match="current generation contract"):
        legacy.generate("same", CONFIG, namespace="old", employment_profile=PROFILE)


def test_generated_jobs_validate_dry_run_promote_and_pay_on_real_scheduler(tmp_path) -> None:
    engine = _engine(tmp_path)
    staged = engine.stage_generated_world(
        "c", "paid", "employment-seed", CONFIG, namespace="paid",
        expected_revision=engine.get_campaign("c")["revision"],
        employment_profile=PROFILE,
    )
    jobs = staged["generation"]["payload"]["_generation"]["runtime"]["employment_jobs"]
    validation = engine.author_validate("c", "paid")
    assert validation["valid"], validation
    assert validation["counts"]["employment_jobs"] == len(jobs)
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM npc_jobs WHERE campaign_id='c'").fetchone()[0] == 0

    dry_run = engine.author_dry_run("c", "paid", days=1)
    assert dry_run["passed"], dry_run
    runtime_gate = next(check for check in dry_run["checks"] if check["name"] == "runtime_records_installed")
    assert runtime_gate["employment_jobs"] == len(jobs)
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM npc_jobs WHERE campaign_id='c'").fetchone()[0] == 0

    promoted = engine.author_promote("c", "paid")
    assert promoted["status"] == "promoted"
    with engine._db() as db:
        stored = db.execute(
            "SELECT id,location_id,capacity,metadata_json FROM npc_jobs WHERE campaign_id='c' ORDER BY id"
        ).fetchall()
        operators = {
            str(row["id"])
            for row in db.execute(
                "SELECT id FROM mechanism_operators WHERE campaign_id='c'"
            ).fetchall()
        }
    assert [str(row["id"]) for row in stored] == sorted(job["id"] for job in jobs)
    assert all(int(row["capacity"]) == PROFILE["job_capacity"] for row in stored)
    assert {EMPLOYMENT_RESERVE_OPERATOR, EMPLOYMENT_WORK_OPERATOR} <= operators

    first_npc = staged["generation"]["payload"]["npcs"][0]
    local_job = next(job for job in jobs if job["location_id"] == first_npc["location"])
    NpcLifeKernel(engine).reserve_job("c", local_job["id"], first_npc["id"])
    with engine._db() as db:
        economy = EconomyKernel(engine)
        before_total = sum(
            economy._balance_db(db, "c", "location", job["location_id"], "gp")
            for job in jobs
        ) + sum(
            economy._balance_db(db, "c", "npc", npc["id"], "gp")
            for npc in staged["generation"]["payload"]["npcs"]
        )

    result = engine.advance_world("c", 7 * 24 * 60, "generated employment week")
    assert result["simulation"]["employment_payments"] >= 1
    assert engine.get_campaign("c")["world_time"] == (START + timedelta(days=7)).isoformat()
    with engine._db() as db:
        economy = EconomyKernel(engine)
        worker_balance = economy._balance_db(db, "c", "npc", first_npc["id"], "gp")
        after_total = sum(
            economy._balance_db(db, "c", "location", job["location_id"], "gp")
            for job in jobs
        ) + sum(
            economy._balance_db(db, "c", "npc", npc["id"], "gp")
            for npc in staged["generation"]["payload"]["npcs"]
        )
        reservation = db.execute(
            """SELECT status,total_work_minutes,paid_amount FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id=? AND npc_id=?""",
            (local_job["id"], first_npc["id"]),
        ).fetchone()
        payments = db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='employment_payment'"
        ).fetchone()[0]
    assert worker_balance > 0
    assert int(reservation["total_work_minutes"]) >= 480
    assert float(reservation["paid_amount"]) == pytest.approx(worker_balance)
    assert payments >= 1
    assert after_total == pytest.approx(before_total)


def test_forged_cross_campaign_reference_digest_and_metadata_fail_closed(tmp_path) -> None:
    engine = _engine(tmp_path)
    engine.ensure_campaign("other", "Other", START.isoformat())
    engine.upsert_location("other", "foreign", "Foreign")
    authoring = AuthoringKernel(engine)

    cross_campaign = copy.deepcopy(_generated(engine)["payload"])
    cross_campaign["_generation"]["runtime"]["employment_jobs"][0]["location_id"] = "foreign"
    cross_campaign["_generation"]["runtime"]["employment_jobs"][0]["terms"]["employer_id"] = "foreign"
    _redigest(cross_campaign, engine)
    result = authoring.validate_payload("c", cross_campaign)
    assert not result["valid"]
    assert any(error["path"].endswith(".location_id") for error in result["errors"])

    bad_metadata = copy.deepcopy(_generated(engine)["payload"])
    bad_metadata["_generation"]["runtime"]["employment_jobs"][0]["metadata"]["employer_balance"] = 999999
    _redigest(bad_metadata, engine)
    result = authoring.validate_payload("c", bad_metadata)
    assert not result["valid"]
    assert any("metadata" in error["path"] for error in result["errors"])

    stale_digest = copy.deepcopy(_generated(engine)["payload"])
    stale_digest["_generation"]["base_revision"] = engine.get_campaign("c")["revision"]
    stale_digest["_generation"]["runtime"]["employment_jobs"][0]["terms"]["wage_amount"] = 999
    result = authoring.validate_payload("c", stale_digest)
    assert not result["valid"]
    assert any(error["path"] == "_generation.content_digest" for error in result["errors"])


def test_late_generated_job_collision_rolls_back_all_new_world_rows(tmp_path) -> None:
    engine = _engine(tmp_path, "collision.sqlite3")
    staged = engine.stage_generated_world(
        "c", "collision", "employment-seed", CONFIG, namespace="paid",
        expected_revision=engine.get_campaign("c")["revision"],
        employment_profile=PROFILE,
    )
    assert engine.author_validate("c", "collision")["valid"]
    job_id = staged["generation"]["payload"]["_generation"]["runtime"]["employment_jobs"][0]["id"]
    with engine._write_db() as db:
        db.execute(
            """UPDATE authoring_batches SET status='dry_run_passed',dry_run_json='{"passed":true}'
               WHERE campaign_id='c' AND id='collision'"""
        )
        db.execute(
            """INSERT INTO npc_jobs(
                   campaign_id,id,kind,title,location_id,priority,capacity,
                   requirements_json,effects_json,status,metadata_json,
                   created_world_time,updated_at)
               VALUES('c',?,'legacy','Collision',NULL,0,1,'{}','[]','open','{}',?,?)""",
            (job_id, START.isoformat(), engine._now()),
        )

    with pytest.raises(ValueError, match="generated employment job already exists"):
        engine.author_promote("c", "collision")
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM npcs WHERE campaign_id='c'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM npc_jobs WHERE campaign_id='c'").fetchone()[0] == 1
        assert db.execute(
            "SELECT status FROM authoring_batches WHERE campaign_id='c' AND id='collision'"
        ).fetchone()[0] == "dry_run_passed"
