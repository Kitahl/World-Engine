"""Regression coverage for roads beside completed but inactive construction."""

from __future__ import annotations

from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.civilization_defaults import new_game_civilization
from world_engine.item_defaults import new_game_items
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.procedural import ProceduralWorldGenerator
from world_engine.world_systems import WorldSystemsKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 4,
    "resource_count": 6,
    "quest_count": 1,
}


def _stage_current_world(engine: WorldEngine) -> None:
    generation = {
        "namespace": "probe",
        "spatial_spec": {"mode": "original"},
        "demographic_profile": new_game_demographics(),
        "employment_profile": new_game_employment(),
        "civilization_profile": new_game_civilization(),
        "item_management_profile": new_game_items(),
    }
    # Exercise generation before staging so this regression fails at the same
    # contract boundary as a real generated campaign, rather than a hand-built DB.
    ProceduralWorldGenerator().generate("probe", CONFIG, **generation)
    engine.stage_generated_world("c", "current", "probe", CONFIG, **generation)
    validation = engine.author_validate("c", "current")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "current", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", "current")["status"] == "promoted"


def test_closed_service_does_not_invalidate_surviving_building_for_road_completion(
    tmp_path,
) -> None:
    engine = WorldEngine(tmp_path / "closed-service.sqlite3")
    engine.ensure_campaign("c", "Closed construction service", START.isoformat())
    _stage_current_world(engine)
    engine.advance_world("c", 1440, "complete station and start road")

    elapsed_days = 1
    service = None
    while elapsed_days < 29 and service is None:
        with engine._db() as db:
            service = db.execute(
                """SELECT * FROM town_services WHERE campaign_id='c'
                   AND json_extract(state_json,'$.construction.receipt_id') IS NOT NULL"""
            ).fetchone()
        if service is None:
            engine.advance_world("c", 1440, "await completed station")
            elapsed_days += 1

    with engine._db() as db:
        road = db.execute(
            """SELECT id,status FROM politics_projects WHERE campaign_id='c'
               AND project_kind='infrastructure.transport.v1'"""
        ).fetchone()
        assert road is not None and road["status"] == "active"
        assert service is not None
        service = dict(service)
        state = engine._loads(service["state_json"])
        tile = state["construction"]["physical_tile"]
        assert db.execute(
            """SELECT terrain_hp FROM spatial_tiles
               WHERE campaign_id='c' AND map_id=? AND x=? AND y=? AND z=?""",
            (tile["map_id"], tile["x"], tile["y"], tile["z"]),
        ).fetchone()["terrain_hp"] > 0

    state["active"] = False
    WorldSystemsKernel(engine).save_service(
        "c",
        service["id"],
        service["location_id"],
        service["kind"],
        service["name"],
        operator_id=service["operator_id"],
        inventory=engine._loads(service["inventory_json"]),
        schedule=engine._loads(service["schedule_json"]),
        state=state,
    )

    engine.advance_world(
        "c", (30 - elapsed_days) * 1440, "complete road after service closure"
    )
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM politics_projects WHERE campaign_id='c' AND id=?",
            (road["id"],),
        ).fetchone()["status"] == "completed"
        assert db.execute(
            """SELECT COUNT(*) FROM spatial_routes WHERE campaign_id='c'
               AND route_id LIKE 'civroad:%'"""
        ).fetchone()[0] == 1
