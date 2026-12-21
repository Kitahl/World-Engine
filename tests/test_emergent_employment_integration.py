from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.npc_life import NpcLifeKernel


@pytest.fixture
def employment() -> tuple[WorldEngine, AgencyKernel]:
    temporary = tempfile.TemporaryDirectory()
    engine = WorldEngine(Path(temporary.name) / "world.db")
    engine.ensure_campaign("c", "Employment integration")
    engine.upsert_location("c", "village", "Village")
    engine.upsert_npc("c", "worker", "Worker", location="village")
    kernel = AgencyKernel(engine)
    try:
        yield engine, kernel
    finally:
        temporary.cleanup()


def _save_plan(
    engine: WorldEngine,
    kernel: AgencyKernel,
    *,
    operator_id: str,
    cost_hours: float,
) -> dict:
    MechanismKernel(engine).save_operator(
        "c",
        {
            "id": operator_id,
            "bindings": {"actor": {"kinds": ["npc"]}},
            "planning_effects": {"done": True},
            "cost_hours": cost_hours,
        },
    )
    kernel.save_affordance(
        "c",
        f"affordance:{operator_id}",
        operator_id,
        source_kind="location",
        source_id="village",
        actor_kinds=["npc"],
    )
    kernel.save_goal("c", f"goal:{operator_id}", "npc", "worker", {"done": True})
    return kernel.create_plan("c", f"goal:{operator_id}")


def _save_paid_reservation(engine: WorldEngine, occupied_through: datetime) -> None:
    engine.npc_life_dispatch(
        "create_job",
        "c",
        {
            "job_id": "paid-job",
            "kind": "work",
            "title": "Paid job",
            "location_id": "village",
            "metadata": {
                "employment_terms": {
                    "employer_kind": "location",
                    "employer_id": "village",
                    "currency_key": "gp",
                    "wage_amount": 1,
                    "shift_minutes": 480,
                    "wage_mode": "completed_shift",
                    "max_commute_hours": 2,
                }
            },
        },
    )
    engine.npc_life_dispatch(
        "reserve_job", "c", {"job_id": "paid-job", "npc_id": "worker"}
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE npc_job_reservations SET occupied_through_world_time=?
               WHERE campaign_id='c' AND job_id='paid-job' AND npc_id='worker'""",
            (occupied_through.isoformat(),),
        )


def _execute_at(
    engine: WorldEngine,
    kernel: AgencyKernel,
    plan_id: str,
    boundary: datetime,
) -> dict:
    with engine._write_db() as db:
        revision = int(db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0])
        return kernel._execute_next_step_db(
            db, "c", plan_id, revision, world_time=boundary.isoformat()
        )


def _bootstrap_employment(engine: WorldEngine) -> None:
    with engine._write_db() as db:
        NpcLifeKernel(engine)._ensure_employment_operators_db(db, "c")


def _save_paid_job(
    engine: WorldEngine,
    job_id: str,
    *,
    advertisement: dict | None,
    capacity: int = 1,
    priority: float = 10,
) -> None:
    metadata = {
        "employment_terms": {
            "employer_kind": "location",
            "employer_id": "village",
            "currency_key": "gp",
            "wage_amount": 1,
            "shift_minutes": 480,
            "wage_mode": "completed_shift",
            "max_commute_hours": 2,
        }
    }
    if advertisement is not None:
        metadata["advertisement"] = advertisement
    engine.npc_life_dispatch(
        "create_job",
        "c",
        {
            "job_id": job_id,
            "kind": "work",
            "title": f"Private title {job_id}",
            "location_id": "village",
            "priority": priority,
            "capacity": capacity,
            "metadata": metadata,
        },
    )


def _run_agency_step(
    engine: WorldEngine,
    kernel: AgencyKernel,
    boundary: datetime,
) -> tuple[dict, list[tuple[tuple, dict]]]:
    emitted: list[tuple[tuple, dict]] = []
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tally = kernel.step_db(
            db,
            "c",
            revision,
            boundary,
            lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
    return tally, emitted


def test_paid_employment_occupancy_defers_only_time_bearing_step_without_attempt(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    plan = _save_plan(engine, kernel, operator_id="busy.action", cost_hours=1)
    _save_paid_reservation(engine, boundary + timedelta(hours=8))

    result = _execute_at(engine, kernel, plan["id"], boundary)

    assert result["status"] == "deferred_busy"
    assert result["reason"] == "employment_occupancy"
    with engine._db() as db:
        step = db.execute(
            "SELECT status,attempts FROM agency_plan_steps WHERE campaign_id='c' AND plan_id=?",
            (plan["id"],),
        ).fetchone()
        receipts = db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='c'"
        ).fetchone()[0]
    assert (step["status"], step["attempts"], receipts) == ("pending", 0, 0)


def test_boundary_equal_to_occupancy_end_is_free(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    plan = _save_plan(engine, kernel, operator_id="boundary.action", cost_hours=1)
    _save_paid_reservation(engine, boundary)

    assert _execute_at(engine, kernel, plan["id"], boundary)["status"] == "completed"


def test_simulation_commitment_defers_time_bearing_but_not_zero_time_step(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    busy_plan = _save_plan(engine, kernel, operator_id="sim.busy", cost_hours=1)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO sim_agent_state(
                   campaign_id,npc_id,last_action,last_score,last_decision_time,committed_until,updated_at)
               VALUES('c','worker','legacy-work',1,?,?,?)""",
            (boundary.isoformat(), (boundary + timedelta(hours=2)).isoformat(), engine._now()),
        )
    result = _execute_at(engine, kernel, busy_plan["id"], boundary)
    assert (result["status"], result["reason"]) == ("deferred_busy", "sim_commitment")

    with engine._write_db() as db:
        db.execute(
            "UPDATE agency_plans SET status='abandoned' WHERE campaign_id='c' AND id=?",
            (busy_plan["id"],),
        )
        db.execute(
            "UPDATE agency_goals SET status='abandoned' WHERE campaign_id='c' AND id=?",
            (busy_plan["goal_id"],),
        )
    zero_plan = _save_plan(engine, kernel, operator_id="zero.time", cost_hours=0)
    assert _execute_at(engine, kernel, zero_plan["id"], boundary)["status"] == "completed"


def test_successful_time_bearing_step_claims_interval_and_prevents_same_boundary_reuse(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    first = _save_plan(engine, kernel, operator_id="timed.first", cost_hours=1.5)

    completed = _execute_at(engine, kernel, first["id"], boundary)

    expected = (boundary + timedelta(hours=1.5)).isoformat()
    assert completed["activity_committed_until"] == expected
    with engine._db() as db:
        state = engine._loads(
            db.execute(
                """SELECT state_json FROM agency_actor_state
                   WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='worker'"""
            ).fetchone()["state_json"]
        )
    assert state["activity_committed_until"] == expected

    second = _save_plan(engine, kernel, operator_id="timed.second", cost_hours=0.25)
    deferred = _execute_at(engine, kernel, second["id"], boundary)
    assert (deferred["status"], deferred["reason"], deferred["busy_until"]) == (
        "deferred_busy",
        "agency_activity",
        expected,
    )
    with engine._db() as db:
        step = db.execute(
            """SELECT attempts FROM agency_plan_steps
               WHERE campaign_id='c' AND plan_id=? AND step_index=0""",
            (second["id"],),
        ).fetchone()
        receipt_count = db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='c'"
        ).fetchone()[0]
    assert (step["attempts"], receipt_count) == (0, 1)


def test_failed_time_bearing_step_rolls_back_activity_claim(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, planner = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    plan = _save_plan(engine, planner, operator_id="timed.failure", cost_hours=1)

    def fail_executor(**_kwargs):
        raise RuntimeError("expected test failure")

    executor = AgencyKernel(engine, operator_executor_db=fail_executor)
    assert _execute_at(engine, executor, plan["id"], boundary)["status"] == "failed"
    with engine._db() as db:
        row = db.execute(
            """SELECT state_json FROM agency_actor_state
               WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='worker'"""
        ).fetchone()
    assert row is None


def test_zero_time_step_does_not_write_activity_claim(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    plan = _save_plan(engine, kernel, operator_id="instant.action", cost_hours=0)

    result = _execute_at(engine, kernel, plan["id"], boundary)

    assert result["status"] == "completed"
    assert "activity_committed_until" not in result
    with engine._db() as db:
        assert (
            db.execute(
                """SELECT 1 FROM agency_actor_state
                   WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='worker'"""
            ).fetchone()
            is None
        )


def test_public_advertisement_synthesizes_private_need_goal_and_reserves_real_job(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    engine.upsert_character("c", "worker", "Player with same ID", location="village")
    _bootstrap_employment(engine)
    _save_paid_job(engine, "paid-public", advertisement={"visibility": "public"})
    engine.save_npc_need("c", "worker", "wealth", 90)
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])

    tally, emitted = _run_agency_step(engine, kernel, boundary)

    assert (
        tally["goals_synthesized"],
        tally["plans_created"],
        tally["plan_steps"],
    ) == (1, 1, 1)
    with engine._db() as db:
        reservation = db.execute(
            """SELECT status FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='paid-public' AND npc_id='worker'"""
        ).fetchone()
        goal = db.execute(
            """SELECT status,visibility,description,desired_state_json,initial_state_json,metadata_json
               FROM agency_goals WHERE campaign_id='c' AND actor_kind='npc'
                 AND actor_id='worker' AND source_kind='need' AND source_id='wealth'"""
        ).fetchone()
        step = db.execute(
            """SELECT operator_id,bindings_json FROM agency_plan_steps
               WHERE campaign_id='c' ORDER BY plan_id,step_index LIMIT 1"""
        ).fetchone()
        public_events = db.execute(
            "SELECT summary,payload_json FROM events WHERE campaign_id='c' AND sensitivity='PUBLIC'"
        ).fetchall()
    assert reservation["status"] == "active"
    assert (goal["status"], goal["visibility"]) == ("completed", "private")
    assert engine._loads(goal["desired_state_json"]) == {"employment_reserved": True}
    assert engine._loads(goal["initial_state_json"]) == {"employment_reserved": False}
    assert "paid-public" not in " ".join(
        (goal["description"], goal["desired_state_json"], goal["initial_state_json"], goal["metadata_json"])
    )
    assert step["operator_id"] == "employment.reserve.v1"
    assert engine._loads(step["bindings_json"])["job"] == {"kind": "job", "id": "paid-public"}
    synthesis = next(item for item in emitted if item[0][0] == "agency_goal_synthesized")
    assert synthesis[1] == {
        "sensitivity": "PRIVATE",
        "scope_type": "ENTITY",
        "principal_kind": "npc",
        "principal_id": "worker",
    }
    assert kernel.public_snapshot("c", "npc", "worker")["available_affordances"] == []
    assert kernel.discover_affordances("c", "character", "worker") == []
    assert "paid-public" not in str([tuple(row) for row in public_events])


def test_private_default_and_actor_scoped_advertisements_do_not_leak(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    engine.upsert_npc("c", "other", "Other", location="village")
    _bootstrap_employment(engine)
    _save_paid_job(engine, "private-default", advertisement=None, capacity=3)
    _save_paid_job(
        engine,
        "targeted",
        advertisement={"visibility": "actor", "actor_keys": ["npc:worker"]},
        capacity=3,
    )

    worker = kernel.discover_affordances("c", "npc", "worker")
    other = kernel.discover_affordances("c", "npc", "other")

    assert [item["source"]["id"] for item in worker] == ["targeted"]
    assert other == []
    assert kernel.public_snapshot("c", "npc", "worker")["available_affordances"] == []

    engine.save_npc_need("c", "other", "wealth", 90)
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    with engine._write_db() as db:
        assert (
            kernel._synthesize_employment_goals_db(
                db, "c", boundary, lambda *_args, **_kwargs: None
            )
            == 0
        )


def test_synthesis_does_not_overpromise_one_paid_slot(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    engine.upsert_npc("c", "other", "Other", location="village")
    _bootstrap_employment(engine)
    _save_paid_job(engine, "one-slot", advertisement={"visibility": "public"})
    for npc_id in ("worker", "other"):
        engine.save_npc_need("c", npc_id, "wealth", 90)
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])

    tally, _emitted = _run_agency_step(engine, kernel, boundary)

    assert tally["goals_synthesized"] == 1
    with engine._db() as db:
        goal_count = db.execute(
            """SELECT COUNT(*) FROM agency_goals
               WHERE campaign_id='c' AND source_kind='need' AND source_id='wealth'"""
        ).fetchone()[0]
        reservations = db.execute(
            """SELECT COUNT(*) FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='one-slot' AND status='active'"""
        ).fetchone()[0]
    assert (goal_count, reservations) == (1, 1)


def test_scheduler_boundary_expires_reservation_for_provider_and_mop_preflight(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    _bootstrap_employment(engine)
    _save_paid_job(engine, "expiring", advertisement={"visibility": "public"})
    start = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    engine.npc_life_dispatch(
        "reserve_job",
        "c",
        {
            "job_id": "expiring",
            "npc_id": "worker",
            "expires_world_time": (start + timedelta(hours=12)).isoformat(),
        },
    )

    with engine._db() as db:
        assert kernel._discover_affordances_db(db, "c", "npc", "worker") == []
        future = kernel._discover_affordances_db(
            db,
            "c",
            "npc",
            "worker",
            world_time=(start + timedelta(days=1)).isoformat(),
        )
    assert [item["source_id"] for item in future] == ["expiring"]


def test_employment_planning_state_tracks_release_and_reopens_completed_goal(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    _bootstrap_employment(engine)
    _save_paid_job(engine, "renewable", advertisement={"visibility": "public"})
    engine.save_npc_need("c", "worker", "wealth", 90)
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    _run_agency_step(engine, kernel, boundary)

    with engine._db() as db:
        row = db.execute(
            """SELECT * FROM agency_goals WHERE campaign_id='c'
               AND actor_kind='npc' AND actor_id='worker' AND source_kind='need'
               AND source_id='wealth'"""
        ).fetchone()
        goal = kernel._decode_goal(row)
        assert kernel._planning_state_db(
            db, "c", goal, world_time=boundary.isoformat()
        )["employment_reserved"] is True
    engine.npc_life_dispatch(
        "release_job", "c", {"job_id": "renewable", "npc_id": "worker"}
    )

    next_boundary = boundary + timedelta(days=1)
    with engine._write_db() as db:
        assert kernel._planning_state_db(
            db, "c", goal, world_time=next_boundary.isoformat()
        )["employment_reserved"] is False
        created = kernel._synthesize_employment_goals_db(
            db, "c", next_boundary, lambda *_args, **_kwargs: None
        )
        status = db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
            (goal["id"],),
        ).fetchone()["status"]
    assert (created, status) == (1, "active")


def test_cyclic_synthesis_window_reaches_feasible_actor_after_impossible_window(
    employment: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = employment
    _bootstrap_employment(engine)
    start = datetime.fromisoformat(engine.get_campaign("c")["world_time"]).replace(hour=12)
    actor_ids = [f"candidate{index:02d}" for index in range(17)]
    for actor_id in actor_ids:
        engine.upsert_npc("c", actor_id, actor_id, location="village")
        engine.save_npc_need("c", actor_id, "wealth", 90)
    first_offset = (start.date().toordinal() * 16) % len(actor_ids)
    excluded_first = actor_ids[(first_offset + 16) % len(actor_ids)]
    _save_paid_job(
        engine,
        "only-feasible",
        advertisement={"visibility": "actor", "actor_keys": [f"npc:{excluded_first}"]},
    )

    with engine._write_db() as db:
        first = kernel._synthesize_employment_goals_db(
            db, "c", start, lambda *_args, **_kwargs: None
        )
        second = kernel._synthesize_employment_goals_db(
            db, "c", start + timedelta(days=1), lambda *_args, **_kwargs: None
        )
        owner = db.execute(
            """SELECT actor_id FROM agency_goals WHERE campaign_id='c'
               AND source_kind='need' AND source_id='wealth'"""
        ).fetchone()["actor_id"]
    assert (first, second, owner) == (0, 1, excluded_first)
