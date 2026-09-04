"""Fair bounded scheduling above agency and environment actor caps."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from world_engine import WorldEngine
from world_engine.agency import MAX_ACTIVE_ACTORS, AgencyKernel
from world_engine.environment import EnvironmentKernel


ACTOR_COUNT = 270
ENVIRONMENT_ACTOR_WINDOW = 200


def _build_world(path: Path) -> None:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Fair scheduler", "2020-01-01T00:00:00+00:00")
    engine.set_simulation_seed("c", 552)
    engine.upsert_location("c", "field", "Field", tags=["outdoors"])
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "field",
            "climate": "temperate",
            "weather_weights": {"clear": 1.0},
            "state": {"actor_exposure": True},
        },
    )
    agency = AgencyKernel(engine)
    for index in range(ACTOR_COUNT):
        actor_id = f"npc-{index:03d}"
        engine.upsert_npc(
            "c",
            actor_id,
            actor_id,
            hp=100,
            max_hp=100,
            location="field",
        )
        agency.set_personality_value("c", "npc", actor_id, "duty", 1)
    engine.environment_dispatch(
        "apply_effect",
        "c",
        {
            "effect_type": "gas",
            "target": {"type": "location", "id": "field"},
            "intensity": 1.0,
            "amount": 10.0,
        },
    )
    with engine._db() as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _counts(engine: WorldEngine) -> tuple[int, int, int]:
    with engine._db() as db:
        stepped = int(
            db.execute(
                """SELECT COUNT(*) FROM agency_actor_state
                   WHERE campaign_id='c' AND last_step_world_time IS NOT NULL"""
            ).fetchone()[0]
        )
        targets = int(
            db.execute(
                """SELECT COUNT(*) FROM environment_targets
                   WHERE campaign_id='c' AND target_type='actor'
                     AND target_id LIKE 'npc:%'"""
            ).fetchone()[0]
        )
        damaged = int(
            db.execute(
                "SELECT COUNT(*) FROM npcs WHERE campaign_id='c' AND hp<max_hp"
            ).fetchone()[0]
        )
    return stepped, targets, damaged


def _durable_state(engine: WorldEngine) -> dict[str, list[tuple[object, ...]]]:
    queries = {
        "campaign": "SELECT world_time,weather FROM campaigns WHERE id='c'",
        "npcs": (
            "SELECT id,hp,max_hp,status,location FROM npcs "
            "WHERE campaign_id='c' ORDER BY id"
        ),
        "agency": (
            "SELECT actor_kind,actor_id,last_appraised_event_id,last_step_world_time "
            "FROM agency_actor_state WHERE campaign_id='c' ORDER BY actor_kind,actor_id"
        ),
        "targets": (
            "SELECT target_key,target_type,target_id,location_id,properties_json,active "
            "FROM environment_targets WHERE campaign_id='c' ORDER BY target_key"
        ),
        "effects": (
            "SELECT id,effect_type,target_key,intensity,amount,last_world_time,active "
            "FROM environment_effects WHERE campaign_id='c' ORDER BY id"
        ),
        "weather": (
            "SELECT scope_type,scope_id,condition,precipitation,temperature_c,"
            "wind_speed,humidity,visibility,severity,generated_world_time "
            "FROM environment_weather WHERE campaign_id='c' ORDER BY scope_type,scope_id"
        ),
    }
    with engine._db() as db:
        return {
            name: [tuple(row) for row in db.execute(statement).fetchall()]
            for name, statement in queries.items()
        }


def _assert_clean(engine: WorldEngine) -> None:
    with engine._db() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_actor_windows_are_fair_bounded_and_chunk_invariant(
    tmp_path: Path, monkeypatch
) -> None:
    baseline = tmp_path / "baseline.sqlite3"
    _build_world(baseline)

    hourly_path = tmp_path / "hourly.sqlite3"
    whole_path = tmp_path / "whole.sqlite3"
    chunked_path = tmp_path / "chunked.sqlite3"
    for destination in (hourly_path, whole_path, chunked_path):
        shutil.copy2(baseline, destination)

    hourly = WorldEngine(hourly_path)
    first_hour = hourly.advance_world("c", 60, "first fair environment window")
    assert first_hour["simulation"]["environment_weather_targets"] <= (
        ENVIRONMENT_ACTOR_WINDOW + 1
    )
    assert _counts(hourly) == (
        0,
        ENVIRONMENT_ACTOR_WINDOW,
        ENVIRONMENT_ACTOR_WINDOW,
    )
    hourly.advance_world("c", 60, "second fair environment window")
    assert _counts(hourly) == (0, ACTOR_COUNT, ACTOR_COUNT)

    processed_actor_keys: list[str] = []
    original_weather = EnvironmentKernel._weather_for_target_db

    def observe_weather(self, db, campaign_id, target):
        if str(target["target_type"]) == "actor":
            processed_actor_keys.append(str(target["target_key"]))
        return original_weather(self, db, campaign_id, target)

    monkeypatch.setattr(EnvironmentKernel, "_weather_for_target_db", observe_weather)
    hourly.advance_world("c", 60, "third bounded environment window")
    third_hour = set(processed_actor_keys)
    assert len(processed_actor_keys) == ENVIRONMENT_ACTOR_WINDOW
    processed_actor_keys.clear()
    hourly.advance_world("c", 60, "fourth bounded environment window")
    fourth_hour = set(processed_actor_keys)
    assert len(processed_actor_keys) == ENVIRONMENT_ACTOR_WINDOW
    assert third_hour | fourth_hour == {
        f"actor:npc:npc-{index:03d}" for index in range(ACTOR_COUNT)
    }
    _assert_clean(hourly)

    whole = WorldEngine(whole_path)
    chunked = WorldEngine(chunked_path)
    whole_result = whole.advance_world("c", 2 * 24 * 60, "two-day whole catch-up")
    chunked_results = [
        chunked.advance_world("c", 24 * 60, f"day {day}") for day in (1, 2)
    ]

    assert whole_result["simulation"]["agency_actors"] == 2 * MAX_ACTIVE_ACTORS
    assert all(
        result["simulation"]["agency_actors"] <= MAX_ACTIVE_ACTORS
        for result in chunked_results
    )
    assert _counts(whole) == (ACTOR_COUNT, ACTOR_COUNT, ACTOR_COUNT)
    assert _counts(chunked) == (ACTOR_COUNT, ACTOR_COUNT, ACTOR_COUNT)
    assert _durable_state(whole) == _durable_state(chunked)
    _assert_clean(whole)
    _assert_clean(chunked)


def test_fair_window_supports_pre_unix_campaign_dates(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "pre-unix.sqlite3")
    engine.ensure_campaign("c", "Old calendar", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "field", "Field", tags=["outdoors"])
    engine.upsert_npc("c", "old", "Old", location="field")
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "field",
            "climate": "temperate",
            "weather_weights": {"clear": 1.0},
            "state": {"actor_exposure": True},
        },
    )
    result = engine.advance_world("c", 60, "pre-Unix fair window")
    assert result["simulation"]["environment_weather_targets"] > 0
    assert _counts(engine)[1] == 1
