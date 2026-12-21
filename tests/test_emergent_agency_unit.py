from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from world_engine.agency import AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.mechanisms import MechanismKernel
from world_engine.turn_router import TurnRouter


@pytest.fixture
def agency_world(tmp_path):
    engine = WorldEngine(tmp_path / "agency.sqlite3")
    engine.ensure_campaign("c", "Agency activation")
    engine.upsert_location("c", "square", "Town Square")
    engine.upsert_npc("c", "npc", "Planner", location="square", hp=5, max_hp=5)
    engine.upsert_npc("c", "dead", "Dead Planner", location="square", hp=5, max_hp=5)
    engine.upsert_npc("c", "zero", "Zero HP", location="square", hp=0, max_hp=5)
    engine.upsert_character("c", "hero", "Player", location="square", hp=5, max_hp=5)
    TurnRouter(engine).sync_existing_entities("c")
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET status='dead' WHERE campaign_id='c' AND id='dead'")
    return engine, AgencyKernel(engine), MechanismKernel(engine)


def _save_action(mechanisms: MechanismKernel, action_id: str, effect: str) -> None:
    mechanisms.save_operator(
        "c",
        {
            "id": action_id,
            "bindings": {"actor": {"kinds": ["character", "npc"]}},
            "preconditions": [],
            "planning_preconditions": {},
            "planning_effects": {effect: True},
        },
    )


def _step(engine: WorldEngine, kernel: AgencyKernel, boundary: datetime):
    emitted = []

    def capture(*args, **options):
        emitted.append((args, options))

    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tally = kernel.step_db(db, "c", revision, boundary, capture)
    return tally, emitted


def _start(engine: WorldEngine) -> datetime:
    with engine._db() as db:
        return datetime.fromisoformat(
            str(db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0])
        )


def test_only_living_npc_auto_plans_and_executes_at_boundary(agency_world) -> None:
    engine, kernel, mechanisms = agency_world
    _save_action(mechanisms, "finish", "done")
    kernel.save_affordance("c", "finish", "finish", source_kind="location", source_id="square")
    kernel.save_goal("c", "npc-goal", "npc", "npc", {"done": True})
    kernel.save_goal("c", "dead-goal", "npc", "dead", {"done": True})
    kernel.save_goal("c", "zero-goal", "npc", "zero", {"done": True})
    kernel.save_goal("c", "player-goal", "character", "hero", {"done": True})

    boundary = _start(engine) + timedelta(days=1)
    tally, emitted = _step(engine, kernel, boundary)

    assert tally["plan_attempts"] == 1
    assert tally["plans_created"] == 1
    assert tally["plan_steps"] == 1
    with engine._db() as db:
        plans = [tuple(row) for row in db.execute(
            "SELECT actor_kind,actor_id,status,created_world_time FROM agency_plans "
            "WHERE campaign_id='c' ORDER BY actor_kind,actor_id"
        )]
    assert plans == [("npc", "npc", "completed", boundary.isoformat())]
    created = [(args, options) for args, options in emitted if args[0] == "agency_plan_created"]
    assert len(created) == 1
    assert created[0][1]["sensitivity"] == "PRIVATE"
    assert created[0][0][2]["perceivable"] is False


def test_unreachable_priority_goal_backs_off_without_starving_feasible_goal(agency_world) -> None:
    engine, kernel, mechanisms = agency_world
    _save_action(mechanisms, "feasible", "low_done")
    kernel.save_affordance("c", "feasible", "feasible", source_kind="location", source_id="square")
    kernel.save_goal(
        "c", "high", "npc", "npc", {"unreachable": True}, priority=100, metadata={"kept": "yes"}
    )
    kernel.save_goal("c", "low", "npc", "npc", {"low_done": True}, priority=10)
    start = _start(engine)

    day1, events1 = _step(engine, kernel, start + timedelta(days=1))
    replay, replay_events = _step(engine, kernel, start + timedelta(days=1))
    day2, events2 = _step(engine, kernel, start + timedelta(days=2))
    day3, events3 = _step(engine, kernel, start + timedelta(days=3))

    assert (day1["plan_attempts"], day1["plan_attempts_blocked"]) == (1, 1)
    assert replay["plan_attempts"] == 0
    assert replay_events == []
    assert (day2["plan_attempts"], day2["plan_attempts_blocked"]) == (1, 0)
    assert day2["plans_created"] == 1
    assert day2["plan_steps"] == 1
    assert (day3["plan_attempts"], day3["plan_attempts_blocked"]) == (1, 1)
    assert sum(args[0] == "agency_goal_plan_blocked" for args, _ in events1 + events2 + events3) == 2
    with engine._db() as db:
        high = db.execute(
            "SELECT status,metadata_json FROM agency_goals WHERE campaign_id='c' AND id='high'"
        ).fetchone()
        low = db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='low'"
        ).fetchone()
    metadata = json.loads(high["metadata_json"])
    assert high["status"] == "active"
    assert metadata["kept"] == "yes"
    assert metadata["scheduler_activation"]["attempt_count"] == 2
    assert metadata["scheduler_activation"]["blocked_reason"]["code"] == "no_eligible_bounded_plan"
    assert low["status"] == "completed"


def test_changed_opportunity_retries_before_backoff_expires(agency_world) -> None:
    engine, kernel, mechanisms = agency_world
    kernel.save_goal("c", "goal", "npc", "npc", {"reachable": True}, priority=100)
    start = _start(engine)
    first, _ = _step(engine, kernel, start + timedelta(days=1))
    second, _ = _step(engine, kernel, start + timedelta(days=2))
    assert first["plan_attempts_blocked"] == 1
    assert second["plan_attempts_blocked"] == 1

    _save_action(mechanisms, "irrelevant", "unrelated")
    kernel.save_affordance(
        "c", "irrelevant", "irrelevant", source_kind="location", source_id="square"
    )
    deferred, _ = _step(engine, kernel, start + timedelta(days=2, hours=12))
    assert deferred["plan_attempts"] == 0
    assert deferred["plan_attempts_deferred"] == 1

    _save_action(mechanisms, "new-opportunity", "reachable")
    kernel.save_affordance(
        "c", "new-opportunity", "new-opportunity", source_kind="location", source_id="square"
    )
    recovered, _ = _step(engine, kernel, start + timedelta(days=3))
    assert recovered["plan_attempts"] == 1
    assert recovered["plans_created"] == 1
    assert recovered["plan_steps"] == 1


def test_already_satisfied_goal_does_not_count_an_execution_step(agency_world) -> None:
    engine, kernel, _ = agency_world
    kernel.save_goal(
        "c", "already", "npc", "npc", {"ready": True}, initial_state={"ready": True}
    )
    tally, emitted = _step(engine, kernel, _start(engine) + timedelta(days=1))
    assert tally["plans_created"] == 1
    assert tally["plan_steps"] == 0
    assert not any(args[0] == "agency_plan_step" for args, _ in emitted)
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='already'"
        ).fetchone()[0] == "completed"


def test_failed_plan_digest_is_not_returned_as_a_new_active_plan(agency_world) -> None:
    engine, kernel, mechanisms = agency_world
    _save_action(mechanisms, "retryable", "retried")
    kernel.save_affordance(
        "c", "retryable", "retryable", source_kind="location", source_id="square"
    )
    kernel.save_goal("c", "retry-goal", "npc", "npc", {"retried": True})
    first = kernel.create_plan("c", "retry-goal")
    with engine._write_db() as db:
        db.execute(
            "UPDATE agency_plans SET status='failed' WHERE campaign_id='c' AND id=?",
            (first["id"],),
        )
    replacement = kernel.create_plan("c", "retry-goal")
    assert replacement["id"] != first["id"]
    assert replacement["status"] == "active"
    assert replacement["replan_count"] == 1


@pytest.mark.parametrize("legacy_shape", ["nonmapping", "string_count", "overflow_count"])
def test_malformed_legacy_activation_metadata_cannot_crash_scheduler(
    agency_world, legacy_shape: str
) -> None:
    engine, kernel, _ = agency_world
    kernel.save_goal("c", "legacy", "npc", "npc", {"unreachable": True})
    start = _start(engine)
    first, _ = _step(engine, kernel, start + timedelta(days=1))
    assert first["plan_attempts_blocked"] == 1

    with engine._write_db() as db:
        row = db.execute(
            "SELECT metadata_json FROM agency_goals WHERE campaign_id='c' AND id='legacy'"
        ).fetchone()
        metadata = json.loads(row["metadata_json"])
        if legacy_shape == "nonmapping":
            metadata["scheduler_activation"] = "legacy-invalid"
        else:
            activation = metadata["scheduler_activation"]
            activation["next_retry_world_time"] = "not-an-iso-time"
            activation["attempt_count"] = (
                "x" * 5000 if legacy_shape == "string_count" else float("inf")
            )
        db.execute(
            "UPDATE agency_goals SET metadata_json=? WHERE campaign_id='c' AND id='legacy'",
            (json.dumps(metadata),),
        )

    retried, _ = _step(engine, kernel, start + timedelta(days=1, hours=1))
    assert retried["plan_attempts"] == 1
    assert retried["plan_attempts_blocked"] == 1
    with engine._db() as db:
        repaired = json.loads(
            db.execute(
                "SELECT metadata_json FROM agency_goals WHERE campaign_id='c' AND id='legacy'"
            ).fetchone()[0]
        )["scheduler_activation"]
    assert repaired["attempt_count"] == 1
    assert repaired["next_retry_world_time"].endswith("+00:00")
