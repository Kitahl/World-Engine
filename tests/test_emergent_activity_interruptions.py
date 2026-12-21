from __future__ import annotations

from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.activities import ActivityError, ActivityKernel
from world_engine.pbem import PBEMPolicy


def _minutes(before: str, after: str) -> int:
    return int(
        (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
        // 60
    )


@pytest.fixture()
def engine(tmp_path) -> WorldEngine:
    value = WorldEngine(tmp_path / "activities.sqlite3")
    value.ensure_campaign("c", "Activities", "1492-07-01T05:00:00+00:00")
    value.ensure_campaign("other", "Other", "1492-07-01T05:00:00+00:00")
    for campaign in ("c", "other"):
        value.upsert_location(campaign, "local", "Local")
        value.upsert_location(campaign, "remote", "Remote")
        value.upsert_character(
            campaign,
            "hero",
            "Hero",
            hp=20,
            max_hp=20,
            ac=12,
            location="local",
        )
        value.upsert_character(
            campaign,
            "other_hero",
            "Other Hero",
            hp=20,
            max_hp=20,
            ac=12,
            location="local",
        )
        value.set_simulation_seed(campaign, 613)
        value.resolve_turn(campaign, mode="capabilities")
    return value


def _wait(
    engine: WorldEngine,
    minutes: int,
    key: str,
    *,
    campaign_id: str = "c",
    actor_id: str = "hero",
    activity_id: str | None = None,
) -> dict:
    parameters: dict[str, object] = {"minutes": minutes}
    if activity_id is not None:
        parameters["activity_id"] = activity_id
    return engine.resolve_turn(
        campaign_id,
        actor_kind="character",
        actor_id=actor_id,
        intents=[{"type": "advance_time", "parameters": parameters}],
        idempotency_key=key,
        enforce_pbem=True,
    )


def _chance_interrupt(
    engine: WorldEngine,
    *,
    campaign_id: str = "c",
    region: str = "local",
    visibility: str = "public",
) -> None:
    engine.save_simulation_rule(
        campaign_id,
        "interrupt",
        "chance",
        cadence="hour",
        params={
            "p": 1.0,
            "event_type": "alarm",
            "summary": "An alarm sounds.",
            "region": region,
            "payload": {
                "interrupts_activity": True,
                "visibility": visibility,
            },
        },
    )


def test_public_wait_stops_at_real_boundary_after_complete_reaction_batch(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine)
    engine.save_simulation_reaction(
        "c",
        "alarm_aftershock",
        "alarm",
        [{"type": "emit", "event_type": "aftershock", "summary": "The alarm echoes."}],
        probability=1.0,
    )
    before = engine.get_campaign("c")["world_time"]
    result = _wait(engine, 180, "wait-interrupt")
    after = engine.get_campaign("c")["world_time"]

    assert _minutes(before, after) == 60
    step = result["steps"][0]
    activity = step["result"]["activity"]
    assert activity["status"] == "interrupted"
    assert activity["applied_minutes"] == 60
    assert activity["remaining_minutes"] == 120
    assert step["action_time"]["status"] == "interrupted"
    assert step["action_time"]["applied_minutes"] == 60
    assert step["action_time"]["remaining_minutes"] == 120
    assert step["result"]["next_intent"] == {
        "type": "advance_time",
        "parameters": {"minutes": 120, "activity_id": activity["id"]},
    }
    events = engine.recent_events("c", 50)
    alarm = next(event for event in events if event["event_type"] == "alarm")
    aftershock = next(event for event in events if event["event_type"] == "aftershock")
    assert alarm["world_time"] == aftershock["world_time"] == after
    assert aftershock["causal_parent_event_id"] == alarm["id"]


def test_explicit_resume_uses_only_residual_and_replays_across_restart(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine)
    first = _wait(engine, 180, "first-leg")
    activity = first["steps"][0]["result"]["activity"]
    activity_id = activity["id"]
    interrupted_time = engine.get_campaign("c")["world_time"]

    replay_engine = WorldEngine(engine.db_path)
    replay = _wait(replay_engine, 180, "first-leg")
    assert replay["idempotent_replay"] is True
    assert replay_engine.get_campaign("c")["world_time"] == interrupted_time

    with pytest.raises(ActivityError) as implicit:
        replay_engine.advance_player_wait(
            "c", "character", "hero", 120, execution_key="implicit-resume"
        )
    assert implicit.value.code == "ACTIVITY_PENDING_EXPLICIT_RESUME_REQUIRED"
    with pytest.raises(ActivityError) as wrong_residual:
        replay_engine.advance_player_wait(
            "c",
            "character",
            "hero",
            119,
            execution_key="wrong-residual",
            activity_id=activity_id,
        )
    assert wrong_residual.value.code == "ACTIVITY_RESIDUAL_REQUIRED"

    with replay_engine._write_db() as db:
        db.execute("UPDATE sim_rules SET enabled=0 WHERE campaign_id='c' AND id='interrupt'")
    resumed = _wait(
        replay_engine,
        120,
        "second-leg",
        activity_id=activity_id,
    )
    completed = resumed["steps"][0]["result"]["activity"]
    assert completed["status"] == "completed"
    assert completed["requested_minutes"] == 180
    assert completed["applied_minutes"] == 180
    assert completed["remaining_minutes"] == 0
    completed_time = replay_engine.get_campaign("c")["world_time"]
    completed_replay = _wait(
        replay_engine,
        120,
        "second-leg",
        activity_id=activity_id,
    )
    assert completed_replay["idempotent_replay"] is True
    assert replay_engine.get_campaign("c")["world_time"] == completed_time
    with replay_engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_activities WHERE campaign_id='c' AND actor_id='hero'"
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM player_activity_executions WHERE campaign_id='c'"
        ).fetchone()[0] == 2


def test_kernel_execution_receipt_replays_before_pending_state_guard(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine)
    first = engine.advance_player_wait(
        "c", "character", "hero", 180, execution_key="direct-once"
    )
    assert first["activity"]["status"] == "interrupted"
    interrupted_time = engine.get_campaign("c")["world_time"]
    replay = engine.advance_player_wait(
        "c", "character", "hero", 180, execution_key="direct-once"
    )
    assert replay["idempotent_replay"] is True
    assert replay["activity"] == first["activity"]
    assert replay["rules_time_update"] == first["rules_time_update"]
    assert engine.get_campaign("c")["world_time"] == interrupted_time
    with pytest.raises(ActivityError) as conflict:
        engine.advance_player_wait(
            "c", "character", "hero", 179, execution_key="direct-once"
        )
    assert conflict.value.code == "ACTIVITY_IDEMPOTENCY_CONFLICT"


def test_remote_private_and_other_campaign_events_do_not_interrupt(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine, region="remote")
    remote = _wait(engine, 120, "remote-marker")
    assert remote["steps"][0]["result"]["activity"]["status"] == "completed"
    assert remote["steps"][0]["action_time"]["applied_minutes"] == 120

    with engine._write_db() as db:
        db.execute("UPDATE campaigns SET world_time='1492-07-02T05:00:00+00:00' WHERE id='c'")
        db.execute("UPDATE sim_rules SET enabled=0 WHERE campaign_id='c'")
    _chance_interrupt(engine, visibility="private")
    hidden = _wait(engine, 120, "private-marker")
    assert hidden["steps"][0]["result"]["activity"]["status"] == "completed"

    _chance_interrupt(engine, campaign_id="other")
    isolated = _wait(engine, 120, "campaign-isolation")
    assert isolated["steps"][0]["result"]["activity"]["status"] == "completed"


def test_exact_entity_private_marker_is_visible_only_to_its_principal(
    engine: WorldEngine,
) -> None:
    kernel = ActivityKernel(engine)
    boundary = datetime.fromisoformat("1492-07-01T06:00:00+00:00")
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        event_id = engine._insert_event(
            db,
            "c",
            revision,
            "private_alarm",
            "A private warning.",
            region="local",
            payload={"interrupts_activity": True},
            world_time_override=boundary.isoformat(),
            sensitivity="PRIVATE",
            scope_type="ENTITY",
            principal_kind="character",
            principal_id="other_hero",
        )
        assert kernel._interrupt_at_boundary_db(
            db, "c", "character", "hero", event_id - 1, boundary
        ) is None
        visible = kernel._interrupt_at_boundary_db(
            db, "c", "character", "other_hero", event_id - 1, boundary
        )
        assert visible == {
            "event_id": event_id,
            "event_type": "private_alarm",
            "world_time": boundary.isoformat(),
            "region": "local",
            "visibility": "actor_private",
        }


def test_gm_and_system_markers_never_leak_or_mask_public_interrupt(
    engine: WorldEngine,
) -> None:
    kernel = ActivityKernel(engine)
    boundary = datetime.fromisoformat("1492-07-01T06:00:00+00:00")
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        floor = int(
            db.execute(
                "SELECT COALESCE(MAX(id),0) FROM events WHERE campaign_id='c'"
            ).fetchone()[0]
        )
        # More internal markers than the actor scan cap must neither leak nor
        # crowd a later public marker out of the bounded candidate query.
        for index in range(300):
            engine._insert_event(
                db,
                "c",
                revision,
                "internal_alarm",
                "Internal warning.",
                region="local",
                payload={"interrupts_activity": True},
                world_time_override=boundary.isoformat(),
                sensitivity="SECRET",
                scope_type="GM" if index % 2 else "SYSTEM",
            )
        public_id = engine._insert_event(
            db,
            "c",
            revision,
            "public_alarm",
            "A public warning.",
            region="local",
            payload={"interrupts_activity": True},
            world_time_override=boundary.isoformat(),
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )
        visible = kernel._interrupt_at_boundary_db(
            db, "c", "character", "hero", floor, boundary
        )
    assert visible is not None
    assert visible["event_id"] == public_id
    assert visible["event_type"] == "public_alarm"
    assert visible["visibility"] == "public"


def test_production_fire_destruction_interrupts_local_wait(engine: WorldEngine) -> None:
    engine.world_systems_dispatch(
        "save_map",
        "c",
        {
            "map_id": "hazard",
            "name": "Hazard",
            "scope_type": "location",
            "scope_id": "local",
            "bounds": {
                "min_x": 0,
                "max_x": 0,
                "min_y": 0,
                "max_y": 0,
                "min_z": 0,
                "max_z": 0,
            },
        },
    )
    engine.world_systems_dispatch(
        "save_tile",
        "c",
        {
            "map_id": "hazard",
            "x": 0,
            "y": 0,
            "z": 0,
            "terrain": "dry wood",
            "walkable": True,
            "terrain_hp": 1,
        },
    )
    engine.environment_dispatch(
        "apply_effect",
        "c",
        {
            "effect_type": "fire",
            "target": {"type": "tile", "map_id": "hazard", "x": 0, "y": 0, "z": 0},
            "intensity": 1.0,
        },
    )
    result = _wait(engine, 180, "production-hazard")
    activity = result["steps"][0]["result"]["activity"]
    assert activity["status"] == "interrupted"
    assert activity["applied_minutes"] == 60
    interrupt = result["steps"][0]["result"]["interruption"]
    assert interrupt["event_type"] == "environment_structure_destroyed"


def test_zero_time_cancel_and_non_time_modes_do_not_advance_clock(
    engine: WorldEngine,
) -> None:
    before = engine.get_campaign("c")["world_time"]
    context = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="context_only"
    )
    assert context["status"] == "planned"
    assert engine.get_campaign("c")["world_time"] == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_activities WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    _chance_interrupt(engine)
    first = _wait(engine, 180, "cancel-start")
    activity_id = first["steps"][0]["result"]["activity"]["id"]
    interrupted_time = engine.get_campaign("c")["world_time"]
    cancelled = _wait(engine, 0, "cancel-finish", activity_id=activity_id)
    activity = cancelled["steps"][0]["result"]["activity"]
    assert activity["status"] == "cancelled"
    assert activity["cancelled_world_time"] == interrupted_time
    assert engine.get_campaign("c")["world_time"] == interrupted_time

    with engine._write_db() as db:
        db.execute("UPDATE sim_rules SET enabled=0 WHERE campaign_id='c'")
    replacement = _wait(engine, 10, "replacement")
    assert replacement["steps"][0]["result"]["activity"]["status"] == "completed"


def test_dead_actor_with_positive_hp_can_cancel_but_cannot_resume_wait(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine)
    first = _wait(engine, 180, "incapacitated-start")
    activity = first["steps"][0]["result"]["activity"]
    interrupted_time = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        db.execute(
            "UPDATE characters SET status='dead',hp=20 "
            "WHERE campaign_id='c' AND id='hero'"
        )

    with pytest.raises(ActivityError) as resume:
        engine.advance_player_wait(
            "c",
            "character",
            "hero",
            activity["remaining_minutes"],
            execution_key="incapacitated-resume",
            activity_id=activity["id"],
        )
    assert resume.value.code == "ACTIVITY_ACTOR_INCAPACITATED"

    cancelled = engine.advance_player_wait(
        "c",
        "character",
        "hero",
        0,
        execution_key="incapacitated-cancel",
        activity_id=activity["id"],
    )
    assert cancelled["activity"]["status"] == "cancelled"
    assert cancelled["activity"]["interrupt_event_id"] is None
    assert engine.get_campaign("c")["world_time"] == interrupted_time


def test_legacy_world_advance_does_not_create_or_stop_for_player_activity(
    engine: WorldEngine,
) -> None:
    _chance_interrupt(engine)
    before = engine.get_campaign("c")["world_time"]
    advanced = engine.advance_world("c", 180, "legacy world advance")
    assert _minutes(before, advanced["world_time"]) == 180
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_activities WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    waited = _wait(engine, 1, "atomic-limitation")
    limitations = waited["steps"][0]["result"]["known_limitations"]
    assert "canonical-route movement remains atomic and is not interruptible" in limitations


def test_pbem_preserves_only_bounded_activity_id(engine: WorldEngine) -> None:
    policy = PBEMPolicy(engine)
    missing = policy.evaluate("c", actor_kind="character", actor_id="hero",
                              capability_id="world.advance", parameters={"minutes": 10, "activity_id": "wait_123"})
    assert missing.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    _chance_interrupt(engine)
    activity_id = _wait(engine, 180, "pbem-first-leg")["steps"][0]["result"]["activity"]["id"]
    allowed = policy.evaluate(
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id="world.advance",
        parameters={"minutes": 120, "activity_id": activity_id},
    )
    assert allowed.allowed is True
    assert allowed.effective_parameters["activity_id"] == activity_id
    denied = policy.evaluate(
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id="world.advance",
        parameters={"minutes": 10, "activity_id": "x" * 101},
    )
    assert denied.code == "ACTION_SCHEMA_INVALID"
    assert denied.error["stage"] == "schema"
