from __future__ import annotations

import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path

from world_engine import WorldEngine
from world_engine.environment import EnvironmentKernel


BOUNDARY = datetime(1492, 7, 1, 6, tzinfo=timezone.utc)


class _UncachedEnvironmentKernel(EnvironmentKernel):
    """Pre-optimization behavior retained only as a differential test oracle."""

    def _rand_keyed(self, db, campaign_id, namespace, key, _step_context=None):
        digest = hashlib.sha256(
            f"{self._seed(db, campaign_id)}:{namespace}:{key}".encode()
        ).digest()
        return int.from_bytes(digest[:8], "big") / float(1 << 64)

    def _update_weather_db(
        self, db, campaign_id, when, emit, _step_context=None
    ):
        if when.minute or when.second or when.hour % 6:
            return 0
        changed = 0
        rows = db.execute(
            "SELECT * FROM regional_climate "
            "WHERE campaign_id=? ORDER BY scope_type,scope_id",
            (campaign_id,),
        ).fetchall()
        for row in rows:
            state = self.e._loads(row["state_json"] or "{}")
            auto_weather = state.get("auto_weather", True)
            season = self.season_for_time_db(
                db,
                campaign_id,
                when,
                scope_type=row["scope_type"],
                scope_id=row["scope_id"],
                fallback=str(row["season"] or "summer"),
            )
            if season != str(row["season"]):
                db.execute(
                    "UPDATE regional_climate SET season=?,updated_at=? "
                    "WHERE campaign_id=? AND scope_type=? AND scope_id=?",
                    (
                        season,
                        self.e._now(),
                        campaign_id,
                        row["scope_type"],
                        row["scope_id"],
                    ),
                )
            if not auto_weather:
                continue
            weather = self._weather_for_scope_db(db, campaign_id, row, when)
            old = db.execute(
                "SELECT condition FROM environment_weather "
                "WHERE campaign_id=? AND scope_type=? AND scope_id=?",
                (campaign_id, row["scope_type"], row["scope_id"]),
            ).fetchone()
            db.execute(
                """INSERT INTO environment_weather(
                       campaign_id,scope_type,scope_id,condition,precipitation,
                       precipitation_intensity,temperature_c,wind_speed,
                       wind_direction,humidity,visibility,severity,
                       generated_world_time,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,scope_type,scope_id) DO UPDATE SET
                       condition=excluded.condition,
                       precipitation=excluded.precipitation,
                       precipitation_intensity=excluded.precipitation_intensity,
                       temperature_c=excluded.temperature_c,
                       wind_speed=excluded.wind_speed,
                       wind_direction=excluded.wind_direction,
                       humidity=excluded.humidity,
                       visibility=excluded.visibility,
                       severity=excluded.severity,
                       generated_world_time=excluded.generated_world_time,
                       state_json=excluded.state_json,
                       updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    row["scope_type"],
                    row["scope_id"],
                    weather["condition"],
                    weather["precipitation"],
                    weather["precipitation_intensity"],
                    weather["temperature_c"],
                    weather["wind_speed"],
                    weather["wind_direction"],
                    weather["humidity"],
                    weather["visibility"],
                    weather["severity"],
                    when.isoformat(),
                    self.e._dumps(
                        {
                            "climate": weather["climate"],
                            "season": weather["season"],
                        }
                    ),
                    self.e._now(),
                ),
            )
            if not old or old["condition"] != weather["condition"]:
                changed += 1
                if emit:
                    emit(
                        "weather_changed",
                        f"Weather changed to {weather['condition']}",
                        {
                            key: weather[key]
                            for key in (
                                "scope_type",
                                "scope_id",
                                "condition",
                                "precipitation",
                                "precipitation_intensity",
                                "temperature_c",
                                "wind_speed",
                                "wind_direction",
                                "humidity",
                                "visibility",
                                "severity",
                                "season",
                            )
                        },
                        weather["scope_id"]
                        if weather["scope_type"] == "location"
                        else None,
                        when,
                    )
        return changed


def _add_campaign(
    engine: WorldEngine, campaign_id: str, seed: int, *, climate_count: int = 1
) -> None:
    engine.ensure_campaign(
        campaign_id, f"Environment {campaign_id}", "1492-07-01T05:00:00+00:00"
    )
    engine.set_simulation_seed(campaign_id, seed)
    for index in range(climate_count):
        location_id = f"{campaign_id}-loc-{index}"
        engine.upsert_location(
            campaign_id, location_id, location_id, tags=["outdoors"]
        )
        engine.world_systems_dispatch(
            "set_climate",
            campaign_id,
            {
                "scope_type": "location",
                "scope_id": location_id,
                "climate": "temperate",
                "weather_weights": {"clear": 0.4, "rain": 0.6},
                "state": {"auto_weather": True, "auto_season": True},
            },
        )


def _build_hazard_world(path: Path, *, climate_count: int = 4) -> None:
    engine = WorldEngine(path)
    _add_campaign(engine, "c", 777, climate_count=climate_count)
    engine.upsert_character(
        "c", "hero", "Hero", hp=100, max_hp=100, location="c-loc-0"
    )
    engine.world_systems_dispatch(
        "save_map",
        "c",
        {
            "map_id": "m",
            "name": "m",
            "scope_type": "location",
            "scope_id": "c-loc-0",
            "bounds": {
                "min_x": 0,
                "max_x": 1,
                "min_y": 0,
                "max_y": 0,
                "min_z": 0,
                "max_z": 0,
            },
        },
    )
    for x in (0, 1):
        engine.world_systems_dispatch(
            "save_tile",
            "c",
            {
                "map_id": "m",
                "x": x,
                "y": 0,
                "z": 0,
                "terrain": "wood beam",
                "terrain_hp": 30,
            },
        )
    engine.environment_dispatch(
        "apply_effect",
        "c",
        {
            "effect_type": "fire",
            "target": {"type": "tile", "map_id": "m", "x": 0, "y": 0, "z": 0},
            "intensity": 0.8,
        },
    )
    with engine._db() as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _durable_state(engine: WorldEngine) -> dict[str, list[tuple[object, ...]]]:
    queries = {
        "climate": (
            "SELECT scope_type,scope_id,climate,season,weather_weights_json,state_json "
            "FROM regional_climate WHERE campaign_id='c' ORDER BY scope_type,scope_id"
        ),
        "weather": (
            "SELECT scope_type,scope_id,condition,precipitation,"
            "precipitation_intensity,temperature_c,wind_speed,wind_direction,"
            "humidity,visibility,severity,generated_world_time,state_json "
            "FROM environment_weather WHERE campaign_id='c' "
            "ORDER BY scope_type,scope_id"
        ),
        "targets": (
            "SELECT target_key,target_type,target_id,location_id,map_id,x,y,z,"
            "material_id,properties_json,active FROM environment_targets "
            "WHERE campaign_id='c' ORDER BY target_key"
        ),
        "effects": (
            "SELECT id,effect_type,target_key,intensity,amount,source_key,state_json,"
            "created_world_time,last_world_time,expires_world_time,active "
            "FROM environment_effects WHERE campaign_id='c' ORDER BY effect_type,id"
        ),
        "tiles": (
            "SELECT map_id,x,y,z,terrain,walkable,move_cost,terrain_hp,state_json "
            "FROM spatial_tiles WHERE campaign_id='c' ORDER BY map_id,z,y,x"
        ),
        "world_state": (
            "SELECT scope_type,scope_id,state_key,value_json FROM world_state "
            "WHERE campaign_id='c' AND state_key LIKE 'environment.%' "
            "ORDER BY scope_type,scope_id,state_key"
        ),
        "characters": (
            "SELECT id,hp,max_hp,status,location FROM characters "
            "WHERE campaign_id='c' ORDER BY id"
        ),
    }
    with engine._db() as db:
        return {
            name: [tuple(row) for row in db.execute(sql).fetchall()]
            for name, sql in queries.items()
        }


def _run_direct_step(path: Path, kernel_type):
    engine = WorldEngine(path)
    emitted = []
    statements: list[str] = []
    with engine._write_db() as db:
        db.set_trace_callback(statements.append)
        tally = kernel_type(engine).step_db(
            db, "c", 7, BOUNDARY, emit=lambda *args: emitted.append(args)
        )
        db.set_trace_callback(None)
    return engine, tally, emitted, statements


def _statement_counts(statements: list[str]) -> dict[str, int]:
    lowered = [statement.lower() for statement in statements]
    return {
        "selects": sum(statement.lstrip().startswith("select") for statement in lowered),
        "seed": sum("select seed from sim_config" in statement for statement in lowered),
        "climate_point": sum(
            "select season,state_json from regional_climate" in statement
            for statement in lowered
        ),
        "prior_weather": sum(
            "select condition from environment_weather" in statement
            for statement in lowered
        ),
    }


def test_request_local_reuse_matches_uncached_weather_and_active_hazard(
    tmp_path: Path,
) -> None:
    baseline = tmp_path / "baseline.sqlite3"
    _build_hazard_world(baseline)
    reference_path = tmp_path / "reference.sqlite3"
    optimized_path = tmp_path / "optimized.sqlite3"
    shutil.copy2(baseline, reference_path)
    shutil.copy2(baseline, optimized_path)

    reference, old_tally, old_events, _ = _run_direct_step(
        reference_path, _UncachedEnvironmentKernel
    )
    optimized, new_tally, new_events, _ = _run_direct_step(
        optimized_path, EnvironmentKernel
    )

    assert new_tally == old_tally
    assert new_events == old_events
    assert new_tally["effects"] > 0
    assert _durable_state(optimized) == _durable_state(reference)


def test_environment_step_reduces_invariant_sql_reads(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.sqlite3"
    _build_hazard_world(baseline)
    reference_path = tmp_path / "reference.sqlite3"
    optimized_path = tmp_path / "optimized.sqlite3"
    shutil.copy2(baseline, reference_path)
    shutil.copy2(baseline, optimized_path)

    _, _, _, old_statements = _run_direct_step(
        reference_path, _UncachedEnvironmentKernel
    )
    _, _, _, new_statements = _run_direct_step(optimized_path, EnvironmentKernel)
    old = _statement_counts(old_statements)
    new = _statement_counts(new_statements)

    assert old["seed"] > 1
    assert new["seed"] == 1
    assert old["climate_point"] == 8
    assert new["climate_point"] == 0
    assert old["prior_weather"] == 8
    assert new["prior_weather"] == 0
    assert new["selects"] < old["selects"]


def test_whole_and_split_advances_match_with_active_hazard(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.sqlite3"
    _build_hazard_world(baseline, climate_count=2)
    whole_path = tmp_path / "whole.sqlite3"
    split_path = tmp_path / "split.sqlite3"
    shutil.copy2(baseline, whole_path)
    shutil.copy2(baseline, split_path)

    whole = WorldEngine(whole_path)
    split = WorldEngine(split_path)
    whole.advance_world("c", 12 * 60, "whole environment advance")
    for hour in range(12):
        split.advance_world("c", 60, f"split environment advance {hour}")

    assert whole.get_campaign("c")["world_time"] == split.get_campaign("c")["world_time"]
    assert _durable_state(whole) == _durable_state(split)


def test_step_seed_reuse_isolated_across_campaigns_and_seed_updates(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "seed-isolation.sqlite3")
    _add_campaign(engine, "c", 101)
    _add_campaign(engine, "other", 202)

    class CountingKernel(EnvironmentKernel):
        def __init__(self, world_engine):
            super().__init__(world_engine)
            self.seed_reads: list[tuple[str, int]] = []

        def _seed(self, db, campaign_id):
            value = super()._seed(db, campaign_id)
            self.seed_reads.append((campaign_id, value))
            return value

    kernel = CountingKernel(engine)
    with engine._write_db() as db:
        kernel.step_db(db, "c", 1, BOUNDARY)
        kernel.step_db(db, "other", 1, BOUNDARY)
        db.execute("UPDATE sim_config SET seed=303 WHERE campaign_id='c'")
        kernel.step_db(
            db, "c", 2, datetime(1492, 7, 1, 12, tzinfo=timezone.utc)
        )

    assert kernel.seed_reads == [("c", 101), ("other", 202), ("c", 303)]
