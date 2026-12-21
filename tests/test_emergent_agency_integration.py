"""Independent qualification of generated-goal scheduler activation.

These tests deliberately exercise the public world-generation/promotion and
world-advance paths where practical.  Focused failure/retry tests use the same
Agency and MOP contracts in a small deterministic world so a failed assertion
identifies scheduler policy rather than unrelated simulation noise.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine.agency import MAX_GOALS_PER_ACTOR_STEP, AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.mechanisms import MechanismKernel


UTC = timezone.utc
START = "2020-01-01T00:00:00+00:00"
GENERATED_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}


def _clone_database(source: Path, destination: Path) -> None:
    """Clone committed SQLite state without depending on WAL sidecars."""

    with sqlite3.connect(source) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)


def _build_generated_world(path: Path) -> None:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Generated agency integration", START)
    engine.set_simulation_seed("c", 553)
    revision = engine.get_campaign("c")["revision"]
    engine.stage_generated_world(
        "c",
        "generated-agency",
        "generated-agency-seed",
        GENERATED_CONFIG,
        namespace="generated_agency",
        expected_revision=revision,
    )
    validation = engine.author_validate("c", "generated-agency")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "generated-agency", days=1)
    assert dry_run["passed"], dry_run
    engine.author_promote("c", "generated-agency")


@pytest.fixture(scope="module")
def generated_baseline(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("emergent-agency") / "generated.sqlite3"
    _build_generated_world(path)
    return path


def _save_operator(
    engine: WorldEngine,
    campaign_id: str,
    operator_id: str,
    state_key: str,
    *,
    actor_kinds: tuple[str, ...] = ("npc",),
) -> None:
    MechanismKernel(engine).save_operator(
        campaign_id,
        {
            "id": operator_id,
            "bindings": {"actor": {"required": True, "kinds": list(actor_kinds)}},
            "effects": [
                {
                    "op": "world_state.set",
                    "key": state_key,
                    "value": True,
                    "reason": "agency integration qualification",
                }
            ],
            "planning_effects": {state_key: True},
            "cost_hours": 1,
        },
    )


def _add_reachable_action(
    engine: WorldEngine,
    campaign_id: str,
    actor_id: str,
    *,
    state_key: str,
    affordance_id: str,
    operator_id: str,
) -> None:
    _save_operator(engine, campaign_id, operator_id, state_key)
    AgencyKernel(engine).save_affordance(
        campaign_id,
        affordance_id,
        operator_id,
        source_kind="location",
        source_id="square",
        location_id="square",
        actor_kinds=["npc"],
        bindings={"actor": {"kind": "npc", "id": actor_id}},
        visibility="public",
    )


def _build_small_world(path: Path, campaign_ids: tuple[str, ...] = ("c",)) -> None:
    engine = WorldEngine(path)
    for campaign_id in campaign_ids:
        engine.ensure_campaign(campaign_id, f"Agency {campaign_id}", START)
        engine.set_simulation_seed(campaign_id, 553)
        engine.upsert_location(campaign_id, "square", "Town Square", region="town")
        engine.upsert_npc(
            campaign_id,
            "ada",
            "Ada",
            location="square",
            hp=5,
            max_hp=5,
        )


def _goal_metadata(engine: WorldEngine, campaign_id: str, goal_id: str) -> dict[str, Any]:
    with engine._db() as db:
        row = db.execute(
            "SELECT metadata_json FROM agency_goals WHERE campaign_id=? AND id=?",
            (campaign_id, goal_id),
        ).fetchone()
    assert row is not None
    return json.loads(row["metadata_json"])


def _agency_counts(engine: WorldEngine, campaign_id: str) -> dict[str, int]:
    with engine._db() as db:
        return {
            "plans": int(
                db.execute(
                    "SELECT COUNT(*) FROM agency_plans WHERE campaign_id=?", (campaign_id,)
                ).fetchone()[0]
            ),
            "attempted_steps": int(
                db.execute(
                    """SELECT COALESCE(SUM(attempts),0) FROM agency_plan_steps
                       WHERE campaign_id=?""",
                    (campaign_id,),
                ).fetchone()[0]
            ),
            "receipts": int(
                db.execute(
                    """SELECT COUNT(*) FROM mechanism_execution_receipts
                       WHERE campaign_id=? AND idempotency_key LIKE 'agency:%'""",
                    (campaign_id,),
                ).fetchone()[0]
            ),
            "blocked_events": int(
                db.execute(
                    """SELECT COUNT(*) FROM events WHERE campaign_id=?
                       AND event_type='agency_goal_plan_blocked'""",
                    (campaign_id,),
                ).fetchone()[0]
            ),
        }


def _world_state(engine: WorldEngine, campaign_id: str, key: str) -> Any:
    with engine._db() as db:
        row = db.execute(
            """SELECT value_json FROM world_state
               WHERE campaign_id=? AND scope_type='world' AND scope_id='global'
                 AND state_key=?""",
            (campaign_id, key),
        ).fetchone()
    return None if row is None else json.loads(row["value_json"])


def test_generated_npc_goal_autoplans_and_executes_but_player_goal_does_not(
    generated_baseline: Path, tmp_path: Path
) -> None:
    path = tmp_path / "generated-auto.sqlite3"
    _clone_database(generated_baseline, path)
    engine = WorldEngine(path)
    agency = AgencyKernel(engine)

    with engine._db() as db:
        generated_goal = db.execute(
            """SELECT id,actor_id,desired_state_json FROM agency_goals
               WHERE campaign_id='c' AND actor_kind='npc' ORDER BY id LIMIT 1"""
        ).fetchone()
        character = db.execute(
            "SELECT id FROM characters WHERE campaign_id='c' ORDER BY id LIMIT 1"
        ).fetchone()
    assert generated_goal is not None
    assert character is not None
    desired = json.loads(generated_goal["desired_state_json"])
    desired_key = next(iter(desired))
    agency.save_goal(
        "c",
        "player-must-remain-player-controlled",
        "character",
        character["id"],
        desired,
        priority=1_000,
        visibility="private",
    )

    # No caller creates a plan. The canonical scheduler must activate and run
    # the reachable generated NPC goal itself.
    engine.advance_world("c", 24 * 60, "generated NPC agency day")

    with engine._db() as db:
        npc_plan = db.execute(
            """SELECT status,created_world_time FROM agency_plans
               WHERE campaign_id='c' AND actor_kind='npc' AND actor_id=?""",
            (generated_goal["actor_id"],),
        ).fetchone()
        player_plans = int(
            db.execute(
                """SELECT COUNT(*) FROM agency_plans
                   WHERE campaign_id='c' AND actor_kind='character'"""
            ).fetchone()[0]
        )
        receipt = db.execute(
            """SELECT world_time,idempotency_key FROM mechanism_execution_receipts
               WHERE campaign_id='c' AND idempotency_key LIKE 'agency:%'
               ORDER BY created_at LIMIT 1"""
        ).fetchone()
    assert npc_plan is not None
    assert npc_plan["status"] == "completed"
    assert npc_plan["created_world_time"] == "2020-01-02T00:00:00+00:00"
    assert receipt is not None
    assert receipt["world_time"] == "2020-01-02T00:00:00+00:00"
    assert player_plans == 0
    assert _world_state(engine, "c", desired_key) is True


def test_dead_and_zero_hp_npcs_never_receive_new_plans(tmp_path: Path) -> None:
    path = tmp_path / "dead.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    engine.upsert_npc("c", "zero", "Zero", location="square", hp=0, max_hp=5)
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="ada_done",
        affordance_id="ada-action",
        operator_id="ada.action",
    )
    _add_reachable_action(
        engine,
        "c",
        "zero",
        state_key="zero_done",
        affordance_id="zero-action",
        operator_id="zero.action",
    )
    agency = AgencyKernel(engine)
    agency.save_goal("c", "ada-goal", "npc", "ada", {"ada_done": True})
    agency.save_goal("c", "zero-goal", "npc", "zero", {"zero_done": True})
    engine.apply_hp_delta("c", "npc", "ada", -5, "qualification death")

    engine.advance_world("c", 24 * 60, "dead actors remain inert")

    with engine._db() as db:
        actors_with_plans = db.execute(
            "SELECT actor_id FROM agency_plans WHERE campaign_id='c' ORDER BY actor_id"
        ).fetchall()
    assert actors_with_plans == []
    assert _world_state(engine, "c", "ada_done") is None
    assert _world_state(engine, "c", "zero_done") is None


def test_one_attempt_and_one_step_per_actor_boundary_and_replay_is_inert(
    tmp_path: Path,
) -> None:
    path = tmp_path / "bounded.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="first_done",
        affordance_id="first-action",
        operator_id="first.action",
    )
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="second_done",
        affordance_id="second-action",
        operator_id="second.action",
    )
    agency = AgencyKernel(engine)
    agency.save_goal("c", "first-goal", "npc", "ada", {"first_done": True}, priority=10)
    agency.save_goal("c", "second-goal", "npc", "ada", {"second_done": True}, priority=5)
    emitted: list[tuple[Any, ...]] = []

    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        boundary = datetime(2020, 1, 2, tzinfo=UTC)
        first = agency.step_db(db, "c", revision, boundary, lambda *args, **_kw: emitted.append(args))
        before_replay = {
            "plans": int(db.execute("SELECT COUNT(*) FROM agency_plans").fetchone()[0]),
            "attempts": int(
                db.execute("SELECT COALESCE(SUM(attempts),0) FROM agency_plan_steps").fetchone()[0]
            ),
            "receipts": int(
                db.execute("SELECT COUNT(*) FROM mechanism_execution_receipts").fetchone()[0]
            ),
            "events": len(emitted),
        }
        replay = agency.step_db(
            db, "c", revision, boundary, lambda *args, **_kw: emitted.append(args)
        )
        after_replay = {
            "plans": int(db.execute("SELECT COUNT(*) FROM agency_plans").fetchone()[0]),
            "attempts": int(
                db.execute("SELECT COALESCE(SUM(attempts),0) FROM agency_plan_steps").fetchone()[0]
            ),
            "receipts": int(
                db.execute("SELECT COUNT(*) FROM mechanism_execution_receipts").fetchone()[0]
            ),
            "events": len(emitted),
        }

    assert first["plan_attempts"] == 1
    assert first["plans_created"] == 1
    assert first["plan_steps"] == 1
    assert before_replay == {"plans": 1, "attempts": 1, "receipts": 1, "events": 2}
    assert replay["plan_attempts"] == 0
    assert replay["plans_created"] == 0
    assert replay["plan_steps"] == 0
    assert after_replay == before_replay


def test_failed_high_priority_goal_does_not_starve_lower_reachable_goal(
    tmp_path: Path,
) -> None:
    path = tmp_path / "starvation.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="lower_done",
        affordance_id="lower-action",
        operator_id="lower.action",
    )
    agency = AgencyKernel(engine)
    agency.save_goal("c", "highest-impossible", "npc", "ada", {"impossible": True}, priority=100)
    agency.save_goal("c", "lower-reachable", "npc", "ada", {"lower_done": True}, priority=10)

    engine.advance_world("c", 24 * 60, "highest goal receives the first attempt")
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM agency_plans WHERE campaign_id='c' AND goal_id='lower-reachable'"
        ).fetchone() is None
    for day in (2, 3):
        engine.advance_world("c", 24 * 60, f"fair goal selection day {day}")

    with engine._db() as db:
        lower = db.execute(
            "SELECT status,created_world_time FROM agency_plans WHERE campaign_id='c' AND goal_id='lower-reachable'"
        ).fetchone()
        high = db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='highest-impossible'"
        ).fetchone()
    assert lower is not None
    assert lower["status"] == "completed"
    assert "2020-01-03T00:00:00+00:00" <= lower["created_world_time"] <= "2020-01-04T00:00:00+00:00"
    assert high["status"] == "active"
    assert _world_state(engine, "c", "lower_done") is True


def test_deferred_goal_window_does_not_permanently_hide_lower_reachable_goal(
    tmp_path: Path,
) -> None:
    path = tmp_path / "bounded-window-fairness.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="window_lower_done",
        affordance_id="window-lower-action",
        operator_id="window.lower.action",
    )
    agency = AgencyKernel(engine)
    # One more active goal than the bounded examination window proves that the
    # bound is fair across boundaries instead of permanently hiding rank N+1.
    for index in range(MAX_GOALS_PER_ACTOR_STEP):
        agency.save_goal(
            "c",
            f"blocked-{index:03d}",
            "npc",
            "ada",
            {f"impossible_{index:03d}": True},
            priority=100 - index,
        )
    agency.save_goal(
        "c",
        "reachable-after-window",
        "npc",
        "ada",
        {"window_lower_done": True},
        priority=-100,
    )

    reached_on: int | None = None
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        for day in range(1, 129):
            agency.step_db(
                db,
                "c",
                revision,
                datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=day),
                lambda *_args, **_kwargs: None,
            )
            if db.execute(
                """SELECT 1 FROM agency_plans
                   WHERE campaign_id='c' AND goal_id='reachable-after-window'"""
            ).fetchone():
                reached_on = day
                break

    assert reached_on is not None, (
        "a fixed pre-filter LIMIT kept every lower-ranked goal outside the "
        "scheduler window despite repeated deferred higher goals"
    )
    assert _world_state(engine, "c", "window_lower_done") is True


def test_blocked_backoff_is_bounded_and_changed_opportunity_recovers_early(
    tmp_path: Path,
) -> None:
    path = tmp_path / "recovery.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    agency = AgencyKernel(engine)
    agency.save_goal("c", "recover-goal", "npc", "ada", {"recovered": True}, priority=100)

    engine.advance_world("c", 24 * 60, "blocked day one")
    first_activation = _goal_metadata(engine, "c", "recover-goal")["scheduler_activation"]
    assert first_activation["attempt_count"] == 1
    assert first_activation["next_retry_world_time"] == "2020-01-03T00:00:00+00:00"
    engine.advance_world("c", 24 * 60, "blocked day two")
    second_activation = _goal_metadata(engine, "c", "recover-goal")["scheduler_activation"]
    assert second_activation["attempt_count"] == 2
    assert second_activation["next_retry_world_time"] == "2020-01-05T00:00:00+00:00"

    # An unrelated action is not a changed input for this goal and must not
    # bypass the blocked-goal backoff.
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="irrelevant",
        affordance_id="irrelevant-action",
        operator_id="irrelevant.action",
    )
    engine.advance_world("c", 24 * 60, "unrelated opportunity remains deferred")
    deferred_activation = _goal_metadata(engine, "c", "recover-goal")["scheduler_activation"]
    assert deferred_activation["attempt_count"] == 2
    assert deferred_activation["last_attempt_world_time"] == "2020-01-03T00:00:00+00:00"
    assert _agency_counts(engine, "c")["blocked_events"] == 2

    # The unchanged goal becomes due on day 4 and receives its third bounded
    # attempt, whose four-day backoff would ordinarily defer it through day 7.
    engine.advance_world("c", 24 * 60, "blocked goal reaches scheduled retry")
    third_activation = _goal_metadata(engine, "c", "recover-goal")["scheduler_activation"]
    assert third_activation["attempt_count"] == 3
    assert third_activation["next_retry_world_time"] == "2020-01-09T00:00:00+00:00"

    # A newly eligible route that can actually reach the desired state changes
    # the relevant planning signature. It must recover at the next canonical
    # boundary instead of waiting for the scheduled day-8 attempt.
    _add_reachable_action(
        engine,
        "c",
        "ada",
        state_key="recovered",
        affordance_id="recovery-action",
        operator_id="recovery.action",
    )
    engine.advance_world("c", 24 * 60, "relevant opportunity permits early recovery")

    with engine._db() as db:
        plan = db.execute(
            "SELECT status,created_world_time FROM agency_plans WHERE campaign_id='c' AND goal_id='recover-goal'"
        ).fetchone()
    assert plan is not None
    assert plan["status"] == "completed"
    assert plan["created_world_time"] == "2020-01-06T00:00:00+00:00"
    assert _world_state(engine, "c", "recovered") is True


def _canonical_agency_state(engine: WorldEngine, campaign_id: str) -> dict[str, Any]:
    """State where host clocks, revision counters and event row IDs are observational."""

    queries = {
        "campaign": "SELECT world_time FROM campaigns WHERE id=?",
        "goals": (
            "SELECT id,actor_kind,actor_id,desired_state_json,priority,status,metadata_json,created_world_time "
            "FROM agency_goals WHERE campaign_id=? ORDER BY id"
        ),
        "plans": (
            "SELECT id,actor_kind,actor_id,goal_id,status,current_step,replan_count,plan_digest,"
            "planner_json,created_world_time FROM agency_plans WHERE campaign_id=? ORDER BY id"
        ),
        "steps": (
            "SELECT plan_id,step_index,affordance_id,operator_id,bindings_json,status,attempts,last_error "
            "FROM agency_plan_steps WHERE campaign_id=? ORDER BY plan_id,step_index"
        ),
        "actor_state": (
            "SELECT actor_kind,actor_id,last_step_world_time,state_json FROM agency_actor_state "
            "WHERE campaign_id=? ORDER BY actor_kind,actor_id"
        ),
        "receipts": (
            "SELECT operator_id,idempotency_key,request_digest,operator_digest,bindings_json,"
            "evaluation_json,effect_results_json,world_time FROM mechanism_execution_receipts "
            "WHERE campaign_id=? AND idempotency_key LIKE 'agency:%' ORDER BY operator_id,idempotency_key"
        ),
        "effects": (
            "SELECT scope_type,scope_id,state_key,value_json FROM world_state "
            "WHERE campaign_id=? ORDER BY scope_type,scope_id,state_key"
        ),
        "agency_events": (
            "SELECT event_type,summary,world_time,sensitivity,scope_type,principal_kind,principal_id,payload_json "
            "FROM events WHERE campaign_id=? AND event_type LIKE 'agency_%' "
            "ORDER BY world_time,event_type,summary,payload_json"
        ),
    }
    with engine._db() as db:
        return {
            name: [tuple(row) for row in db.execute(query, (campaign_id,)).fetchall()]
            for name, query in queries.items()
        }


def test_seven_day_whole_and_daily_advancement_are_canonically_equivalent(
    generated_baseline: Path, tmp_path: Path
) -> None:
    whole_path = tmp_path / "whole.sqlite3"
    daily_path = tmp_path / "daily.sqlite3"
    _clone_database(generated_baseline, whole_path)
    _clone_database(generated_baseline, daily_path)
    whole = WorldEngine(whole_path)
    daily = WorldEngine(daily_path)

    whole.advance_world("c", 7 * 24 * 60, "seven-day whole catch-up")
    for day in range(1, 8):
        daily.advance_world("c", 24 * 60, f"daily catch-up {day}")

    assert _canonical_agency_state(whole, "c") == _canonical_agency_state(daily, "c")


def test_scheduler_mutations_are_campaign_isolated(tmp_path: Path) -> None:
    path = tmp_path / "campaigns.sqlite3"
    _build_small_world(path, ("c1", "c2"))
    engine = WorldEngine(path)
    agency = AgencyKernel(engine)
    for campaign_id in ("c1", "c2"):
        _add_reachable_action(
            engine,
            campaign_id,
            "ada",
            state_key="isolated_done",
            affordance_id="isolated-action",
            operator_id="isolated.action",
        )
        agency.save_goal(
            campaign_id,
            "isolated-goal",
            "npc",
            "ada",
            {"isolated_done": True},
        )

    engine.advance_world("c1", 24 * 60, "only campaign one advances")

    assert _agency_counts(engine, "c1")["plans"] == 1
    assert _agency_counts(engine, "c1")["receipts"] == 1
    assert _world_state(engine, "c1", "isolated_done") is True
    assert _agency_counts(engine, "c2") == {
        "plans": 0,
        "attempted_steps": 0,
        "receipts": 0,
        "blocked_events": 0,
    }
    assert _world_state(engine, "c2", "isolated_done") is None
    assert engine.get_campaign("c2")["world_time"] == START


def test_blocked_plan_diagnostics_are_private_and_absent_from_public_projections(
    tmp_path: Path,
) -> None:
    path = tmp_path / "private.sqlite3"
    _build_small_world(path)
    engine = WorldEngine(path)
    agency = AgencyKernel(engine)
    sentinel = "private-plan-diagnostic-sentinel"
    agency.save_goal(
        "c",
        "private-blocked-goal",
        "npc",
        "ada",
        {"unobtainable": sentinel},
        description=sentinel,
        visibility="private",
    )

    engine.advance_world("c", 24 * 60, "private blocked planning")

    with engine._db() as db:
        event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json
               FROM events WHERE campaign_id='c' AND event_type='agency_goal_plan_blocked'"""
        ).fetchone()
    assert event is not None
    assert (
        event["sensitivity"],
        event["scope_type"],
        event["principal_kind"],
        event["principal_id"],
    ) == ("PRIVATE", "ENTITY", "npc", "ada")
    assert json.loads(event["payload_json"])["perceivable"] is False

    public_context = engine.get_world_context("c", location="square")
    public_agency = agency.public_snapshot("c", "npc", "ada")
    encoded_context = json.dumps(public_context, sort_keys=True)
    encoded_agency = json.dumps(public_agency, sort_keys=True)
    assert "agency_goal_plan_blocked" not in encoded_context
    assert sentinel not in encoded_context
    assert sentinel not in encoded_agency
    assert set(public_agency) == {"contract_version", "actor", "available_affordances"}
