"""Verify that construction management changes the original project and structure."""

from datetime import datetime, timedelta

from test_major_warfare_connection import _public_action, _select_character
from test_public_player_construction import (
    START,
    _blueprint,
    _contract,
    _public,
    _world,
)

from standalone_building import building_options
from world_engine import WorldEngine
from world_engine.construction import ConstructionKernel
from world_engine.economy import EconomyKernel
from world_engine.player_construction import PlayerConstructionKernel
from world_engine.world_systems import WorldSystemsKernel


def _structure(response):
    return response["steps"][0]["result"]["structure"]


def _balance(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return (economy._balance_db(db, "c", "character", "hero", "gp"),
                economy._inventory_qty_db(db, "c", "character", "hero", "wood"))


def _control(engine, action, actor="hero"):
    structure, = PlayerConstructionKernel(engine).options_for_actor("c", actor)["structures"]
    option = next(option for option in structure.get("controls", []) if option["action"] == action)
    payload = {"action": action, "structure_id": structure["structure_id"],
               **({"quote_id": option["quote_id"]} if "quote_id" in option else {})}
    assert any(choice["capability"] == "player.construction.interact" and choice["parameters"] == payload
               for choice in building_options(engine, "c", actor, structure["location_id"]))
    return payload


def _deny(engine, payload, key, actor="hero"):
    result = _public_action(engine, actor, payload, key, capability="player.construction.interact")
    assert result["status"] != "completed", result


def test_pause_and_paid_maintenance_use_the_original_project_and_bound_assets(tmp_path):
    engine, kernel = _world(tmp_path)
    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 100)
        economy._set_inventory_qty_db(db, "c", "character", "hero", "wood", 20)
        kernel.issue_right_db(db, "c", "hero", right_id="two-session-shed", sponsor_faction_id="sponsor",
            location_id="town", blueprint={**_blueprint(), "work_required": 2}, construction=_contract(),
            revision=engine._next_revision(db, "c"), expires_world_time=START + timedelta(days=30))
    right = {"right_id": "two-session-shed", "blueprint_id": "small-shed"}
    quote = _public(engine, {"action": "quote", **right}, "build-quote")["steps"][0]["result"]
    started = _structure(_public(engine, {"action": "start", "quote_id": quote["quote_id"], **right}, "build-start"))
    structure_id = started["structure_id"]
    worked = _structure(_public(engine, {"action": "work", "structure_id": structure_id}, "first-work"))
    assert worked["progress"] == 1 and worked["project_status"] == "active"
    pause = _control(engine, "pause")
    paused = _structure(_public(engine, pause, "pause-build"))
    assert paused["project_status"] == "paused" and paused["progress"] == worked["progress"]
    assert _balance(engine) == (90, 16)
    with engine._db() as db:
        row = db.execute("SELECT * FROM politics_projects WHERE campaign_id='c' AND id=?", (paused["project_id"],)).fetchone()
        assert ConstructionKernel(engine).project_progress_preflight_db(db, "c", row, START)["reason"] == "player_construction_paused"

    engine = WorldEngine(engine.db_path)
    assert _public(engine, pause, "pause-build")["idempotent_replay"]
    _deny(engine, {"action": "work", "structure_id": structure_id}, "cannot-work-paused")
    assert _structure(_public(engine, _control(engine, "resume"), "resume-build"))["project_status"] == "active"
    finished = _structure(_public(engine, {"action": "work", "structure_id": structure_id}, "finish-build"))
    assert finished["project_status"] == "completed" and finished["project_id"] == started["project_id"]

    systems = WorldSystemsKernel(engine)
    systems.damage_tile("c", "town-grid", 2, 2, 0, 5)
    stale_repair = _control(engine, "repair")
    systems.damage_tile("c", "town-grid", 2, 2, 0, 1)
    before = engine.get_campaign("c")["world_time"]
    _deny(engine, stale_repair, "stale-repair")
    assert _balance(engine) == (90, 16) and engine.get_campaign("c")["world_time"] == before
    repair = _control(engine, "repair")
    _select_character(engine, "foreign")
    _deny(engine, repair, "foreign-repair", "foreign")
    _select_character(engine, "hero")
    repaired = _public(engine, repair, "paid-repair")
    assert _balance(engine) == (87.5, 15)
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - datetime.fromisoformat(before) == timedelta(minutes=30)
    assert _public(engine, repair, "paid-repair")["idempotent_replay"]
    assert _public(engine, repair, "paid-repair")["steps"] == repaired["steps"]

    _public(engine, _control(engine, "renovate"), "paid-renovation")
    _public(engine, _control(engine, "expand"), "paid-expansion")
    assert _balance(engine) == (77.5, 11)
    with engine._db() as db:
        hp, state = db.execute("SELECT terrain_hp,state_json FROM spatial_tiles WHERE campaign_id='c' AND map_id='town-grid' AND x=2 AND y=2").fetchone()
        assert hp == engine._loads(state)["_max_terrain_hp"] == 25
        raw = db.execute("SELECT settlement_json FROM spatial_local_maps WHERE campaign_id='c' AND map_id='local:town'").fetchone()[0]
        lot, = engine._loads(raw)["lots"]
        assert sorted({x for x, _y in lot["polygon"]}) == [0.625, 4.375]
        assert db.execute("SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c' AND purpose_kind='construction_maintenance' AND status='consumed'").fetchone()[0] == 6
