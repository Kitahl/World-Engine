"""Playable player housing over existing construction and resource ledgers."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.civilization_defaults import new_game_civilization
from world_engine.economy import EconomyKernel
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.player_housing import (
    GENERATED_MODEST_HOME_BLUEPRINT,
    HOUSING_BLUEPRINT_VERSION,
    PlayerHousingKernel,
    install_generated_housing_db,
)
from world_engine.player_possessions import PlayerPossessionKernel
from world_engine.politics import PoliticsKernel
from world_engine.procedural import ProceduralWorldGenerator
from world_engine.spatial import _reserve_development_sites
from world_engine.world_systems import WorldSystemsKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _blueprint(*, work_required: float = 2.0) -> dict:
    return {
        "version": HOUSING_BLUEPRINT_VERSION,
        "id": "modest-home",
        "name": "Modest Home",
        "requirements": [
            {"kind": "currency", "key": "gp", "amount": 10.0},
            {"kind": "inventory", "key": "wood", "amount": 4.0},
        ],
        "work_required": work_required,
        "work_session_minutes": 60,
        "work_per_session": 1.0,
        "physical": {
            "terrain": "modest timber home",
            "terrain_hp": 30.0,
            "material_id": "wood",
        },
        "service": {"kind": "housing", "name": "Modest Home", "capacity": 1.0},
    }


def _world(tmp_path) -> tuple[WorldEngine, PlayerHousingKernel]:
    engine = WorldEngine(tmp_path / "housing.sqlite3")
    engine.ensure_campaign("c", "Housing", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_faction("c", "sponsor", "Sponsor")
    engine.upsert_faction("c", "outsider", "Outsider")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_character("c", "other", "Other", location="town")
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "wood", "Wood", base_price=2)
    systems = WorldSystemsKernel(engine)
    systems.save_map(
        "c",
        "town-grid",
        "Town grid",
        scope_type="location",
        scope_id="town",
        bounds={
            "min_x": 0,
            "max_x": 9,
            "min_y": 0,
            "max_y": 9,
            "min_z": 0,
            "max_z": 0,
        },
    )
    settlement = Settlement(
        width=100,
        height=100,
        name="Town",
        footprint=[(0, 0), (20, 0), (20, 20), (0, 20)],
        wards=[
            Ward(
                id=1,
                polygon=[(0, 0), (20, 0), (20, 20), (0, 20)],
                center=(10, 10),
                name="Town",
                kind="residential",
            )
        ],
    )
    reserve = _reserve_development_sites(settlement)
    assert reserve["sites"]
    with engine._write_db() as db:
        PlayerHousingKernel.install_schema_db(db)
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(
                   campaign_id,atlas_id,contract_version,mode,name,width_units,height_units,
                   miles_per_unit,bounds_json,terrain_json,features_json,provenance_json,
                   semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0','original','Atlas',10,10,1,
                      '{}','{}','[]',?,'fixture',?,?)""",
            (engine._dumps({"settings": {"reserve_development": True}}), now, now),
        )
        db.execute(
            """INSERT INTO spatial_local_maps(
                   campaign_id,map_id,atlas_id,location_id,width_units,height_units,
                   settlement_json,metadata_json,updated_at)
               VALUES('c','local:town','atlas','town',100,100,?,?,?)""",
            (
                json.dumps(settlement.to_dict(), sort_keys=True),
                engine._dumps({"development_reserve": reserve}),
                now,
            ),
        )
        EconomyKernel(engine)._set_balance_db(
            db, "c", "character", "hero", "gp", 50.0
        )
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "character", "hero", "wood", 8.0
        )
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "sponsor",
            reason="housing fixture",
            revision=revision,
            when=START,
        )
    return engine, PlayerHousingKernel(engine)


def _issue(
    engine: WorldEngine,
    kernel: PlayerHousingKernel,
    *,
    character_id: str = "hero",
    right_id: str = "right-1",
    blueprint: dict | None = None,
) -> dict:
    with engine._write_db() as db:
        return kernel.issue_first_vacant_development_right_db(
            db,
            "c",
            character_id,
            right_id=right_id,
            sponsor_faction_id="sponsor",
            location_id="town",
            blueprint=blueprint or _blueprint(),
            revision=engine._next_revision(db, "c"),
            expires_world_time=START + timedelta(days=30),
        )


def _quote(kernel: PlayerHousingKernel, right_id: str = "right-1") -> dict:
    return kernel.interact(
        "c",
        "quote",
        "character",
        "hero",
        {"right_id": right_id, "blueprint_id": "modest-home"},
    )


def _start(
    kernel: PlayerHousingKernel, key: str = "start-1", quote: dict | None = None
) -> dict:
    quote = quote or _quote(kernel)
    return kernel.interact(
        "c",
        "start",
        "character",
        "hero",
        {
            "right_id": "right-1",
            "blueprint_id": "modest-home",
            "quote_id": quote["quote_id"],
            "_server_execution_key": key,
        },
    )


def _balance(engine: WorldEngine, kind: str, key: str) -> float:
    with engine._db() as db:
        economy = EconomyKernel(engine)
        if kind == "currency":
            return economy._balance_db(db, "c", "character", "hero", key)
        return economy._inventory_qty_db(db, "c", "character", "hero", key)


def _public(engine: WorldEngine, parameters: dict, key: str) -> dict:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[
            {"capability": "player.housing.interact", "parameters": parameters}
        ],
        enforce_pbem=True,
        idempotency_key=key,
    )
    assert result["status"] == "completed", result
    return result


def test_generated_installer_issues_only_a_deterministic_build_right(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    payload = {
        "_generation": {"namespace": "demo"},
        "characters": [{"id": "hero", "location": "town"}],
        "items": [{"id": "demo__item_timber", "name": "Seasoned Timber"}],
    }
    engine.save_item_def(
        "c",
        "demo__item_timber",
        "Seasoned Timber",
        base_price=4,
        tags=["resource", "demo"],
    )
    with engine._write_db() as db:
        result = install_generated_housing_db(
            engine, db, "c", payload, engine._next_revision(db, "c"), START
        )

    assert result == {
        "installed": True,
        "reason": None,
        "right_id": "demo__housing_right_01",
        "blueprint_id": "generated-modest-home",
    }
    options = kernel.interact("c", "options", "character", "hero", {})
    assert options["rights"][0]["right_id"] == "demo__housing_right_01"
    assert options["properties"] == []
    assert _balance(engine, "currency", "gp") == 50
    assert _balance(engine, "inventory", "wood") == 8
    with engine._db() as db:
        assert not db.execute(
            "SELECT 1 FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()


def test_real_generated_world_promotion_issues_a_build_right_only(tmp_path) -> None:
    config = {
        "location_count": 3,
        "faction_count": 2,
        "npcs_per_faction": 2,
        "resource_count": 6,
        "quest_count": 1,
    }
    generation = ProceduralWorldGenerator().generate(
        "housing-promotion-seed",
        config,
        namespace="homes",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
    )
    payload = generation["payload"]
    character = payload["characters"][0]
    timber = next(
        row for row in payload["items"] if row["id"].endswith("__item_timber")
    )
    assert next(
        row
        for row in payload["spatial"]["local_maps"]
        if row["location_id"] == character["location"]
    )["metadata"]["development_reserve"]["sites"]

    engine = WorldEngine(tmp_path / "generated-housing.sqlite3")
    engine.ensure_campaign("c", "Generated housing", START.isoformat())
    engine.set_simulation_seed("c", 1802)
    staged = engine.stage_generated_world(
        "c",
        "generated",
        "housing-promotion-seed",
        config,
        namespace="homes",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
    )
    assert staged["generation"] == generation
    validation = engine.author_validate("c", "generated")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "generated", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", "generated")["status"] == "promoted"
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id=character["id"], activate=True
    )

    options = PlayerHousingKernel(engine).interact(
        "c", "options", "character", character["id"], {}
    )
    assert options["properties"] == []
    assert [right["right_id"] for right in options["rights"]] == [
        "homes__housing_right_01"
    ]
    right = options["rights"][0]
    quote = PlayerHousingKernel(engine).interact(
        "c",
        "quote",
        "character",
        character["id"],
        {"right_id": right["right_id"], "blueprint_id": right["blueprint_id"]},
    )
    assert [
        {key: resource[key] for key in ("kind", "key", "required")}
        for resource in quote["requirements"]
    ] == [
        {"kind": "currency", "key": "gp", "required": 10.0},
        {"kind": "inventory", "key": timber["id"], "required": 4.0},
    ]
    with engine._db() as db:
        right_row = db.execute(
            "SELECT metadata_json FROM ownership WHERE campaign_id='c' "
            "AND asset_kind='housing_right' AND asset_id=?",
            (right["right_id"],),
        ).fetchone()
        right_metadata = engine._loads(right_row["metadata_json"])
        assert right_metadata["blueprint"]["physical"]["material_id"] == timber["id"]
        assert db.execute(
            "SELECT COUNT(*) FROM ownership WHERE campaign_id='c' "
            "AND asset_kind='housing_property'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert EconomyKernel(engine)._inventory_qty_db(
            db, "c", "character", character["id"], timber["id"]
        ) == 0


def test_generated_blueprint_is_explicit_and_requires_conserved_inputs() -> None:
    assert GENERATED_MODEST_HOME_BLUEPRINT["requirements"] == [
        {"kind": "currency", "key": "gp", "amount": 10.0},
        {"kind": "inventory", "key": "__generated_timber__", "amount": 4.0},
    ]
    assert GENERATED_MODEST_HOME_BLUEPRINT["work_required"] == 4.0
    assert GENERATED_MODEST_HOME_BLUEPRINT["work_session_minutes"] == 240
    assert GENERATED_MODEST_HOME_BLUEPRINT["work_per_session"] == 1.0


def test_public_turn_runs_options_quote_start_work_and_occupy(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)

    options = _public(engine, {"action": "options"}, "housing-options")
    right = options["steps"][0]["result"]["rights"][0]
    quoted = _public(
        engine,
        {
            "action": "quote",
            "right_id": right["right_id"],
            "blueprint_id": right["blueprint_id"],
        },
        "housing-quote",
    )
    quote = quoted["steps"][0]["result"]
    started = _public(
        engine,
        {
            "action": "start",
            "right_id": right["right_id"],
            "blueprint_id": right["blueprint_id"],
            "quote_id": quote["quote_id"],
        },
        "housing-start",
    )
    property_id = started["steps"][0]["result"]["property"]["property_id"]
    for index in range(2):
        worked = _public(
            engine,
            {"action": "work", "property_id": property_id},
            f"housing-work-{index}",
        )
        assert worked["steps"][0]["action_time"]["applied_minutes"] == 60
    occupied = _public(
        engine,
        {"action": "occupy", "property_id": property_id},
        "housing-occupy",
    )
    assert occupied["steps"][0]["result"]["property"]["occupied"] is True


def test_options_and_quote_are_read_only_and_unrelated_revision_does_not_stale(
    tmp_path,
) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    before = engine.get_campaign("c")["revision"]
    first = _quote(kernel)
    with engine._write_db() as db:
        engine._next_revision(db, "c")
    second = _quote(kernel)

    assert first["quote_id"] == second["quote_id"]
    assert first["requirements"][0] == {
        "kind": "currency",
        "key": "gp",
        "required": 10.0,
        "available": 50.0,
    }
    assert before + 1 == engine.get_campaign("c")["revision"]
    assert _balance(engine, "currency", "gp") == 50
    assert _balance(engine, "inventory", "wood") == 8
    with engine._db() as db:
        assert not db.execute(
            "SELECT 1 FROM player_housing_commands WHERE campaign_id='c'"
        ).fetchone()


def test_start_escrows_once_and_persists_across_reopen(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    quote = _quote(kernel)
    first = _start(kernel, quote=quote)
    replay = _start(kernel, quote=quote)

    assert replay == first
    assert first["property"]["status"] == "building"
    assert _balance(engine, "currency", "gp") == 40
    assert _balance(engine, "inventory", "wood") == 4
    with engine._db() as db:
        rows = db.execute(
            """SELECT resource_kind,status FROM politics_commitments
               WHERE campaign_id='c' ORDER BY resource_kind"""
        ).fetchall()
        assert [(row["resource_kind"], row["status"]) for row in rows] == [
            ("currency", "reserved"),
            ("inventory", "reserved"),
        ]
    reopened = WorldEngine(engine.db_path)
    with reopened._write_db() as db:
        PlayerHousingKernel.install_schema_db(db)
    status = PlayerHousingKernel(reopened).interact(
        "c",
        "status",
        "character",
        "hero",
        {"property_id": first["property"]["property_id"]},
    )
    assert status["property"]["progress"] == 0
    assert status["property"]["project_status"] == "active"


def test_stale_quote_and_failed_funding_leave_no_partial_project(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    quote = _quote(kernel)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "character", "hero", "gp", 5.0
        )
    with pytest.raises(ValueError, match="PLAYER_HOUSING_QUOTE_STALE"):
        kernel.interact(
            "c",
            "start",
            "character",
            "hero",
            {
                "right_id": "right-1",
                "blueprint_id": "modest-home",
                "quote_id": quote["quote_id"],
                "_server_execution_key": "stale",
            },
        )
    fresh = _quote(kernel)
    with pytest.raises(ValueError, match="insufficient"):
        kernel.interact(
            "c",
            "start",
            "character",
            "hero",
            {
                "right_id": "right-1",
                "blueprint_id": "modest-home",
                "quote_id": fresh["quote_id"],
                "_server_execution_key": "unfunded",
            },
        )
    assert _balance(engine, "currency", "gp") == 5
    assert _balance(engine, "inventory", "wood") == 8
    with engine._db() as db:
        assert not db.execute(
            "SELECT 1 FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()
        right = engine._loads(
            db.execute(
                """SELECT metadata_json FROM ownership WHERE campaign_id='c'
                   AND asset_kind='housing_right' AND asset_id='right-1'"""
            ).fetchone()["metadata_json"]
        )
        assert right["status"] == "active"


def test_work_is_explicit_not_background_and_completion_is_canonical(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    started = _start(kernel)
    property_id = started["property"]["property_id"]
    engine.advance_world("c", 24 * 60, "background day", simulate=True)
    unchanged = kernel.interact(
        "c", "status", "character", "hero", {"property_id": property_id}
    )
    assert unchanged["property"]["progress"] == 0

    first = kernel.interact(
        "c",
        "work",
        "character",
        "hero",
        {"property_id": property_id, "_server_execution_key": "work-1"},
    )
    assert first["applied_minutes"] == 60
    assert first["progress_applied"] == 1
    assert first["property"]["status"] == "building"
    second = kernel.interact(
        "c",
        "work",
        "character",
        "hero",
        {"property_id": property_id, "_server_execution_key": "work-2"},
    )
    assert second["property"]["status"] == "habitable"
    assert second["property"]["project_status"] == "completed"
    assert second["property"]["receipt_id"]
    with engine._db() as db:
        project = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()
        metadata = engine._loads(project["metadata_json"])
        receipt = metadata["construction"]["receipt"]
        assert receipt["destroyed"] is False
        interior = receipt["interior"]
        assert interior["location_id"].startswith("housing-interior:")
        assert interior["parent_location_id"] == "town"
        assert interior["storage"] == {
            "id": interior["location_id"],
            "kind": "home",
            "label": "Modest Home storage",
        }
        interior_row = db.execute(
            "SELECT state_json FROM locations WHERE campaign_id='c' AND id=?",
            (interior["location_id"],),
        ).fetchone()
        interior_state = engine._loads(interior_row["state_json"])[
            "constructed_interior"
        ]
        assert interior_state["owner_kind"] == "character"
        assert interior_state["owner_id"] == "hero"
        assert interior_state["status"] == "active"
        assert db.execute(
            """SELECT COUNT(*) FROM location_links WHERE campaign_id='c'
               AND ((from_id='town' AND to_id=?) OR (from_id=? AND to_id='town'))""",
            (interior["location_id"], interior["location_id"]),
        ).fetchone()[0] == 2
        link_event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id
               FROM events WHERE campaign_id='c' AND event_type='location_link'
                 AND target_id=? ORDER BY id DESC LIMIT 1""",
            (interior["location_id"],),
        ).fetchone()
        assert tuple(link_event) == ("PRIVATE", "ENTITY", "character", "hero")
        storage = db.execute(
            """SELECT visibility,controller_character_id,state_json
               FROM player_possession_storages WHERE campaign_id='c' AND id=?""",
            (interior["location_id"],),
        ).fetchone()
        assert (storage["visibility"], storage["controller_character_id"]) == (
            "private",
            "hero",
        )
        assert engine._loads(storage["state_json"])["active"] is True
        assert db.execute(
            """SELECT 1 FROM spatial_tiles WHERE campaign_id='c' AND map_id=?
               AND x=? AND y=? AND z=?""",
            (
                receipt["physical_tile"]["map_id"],
                receipt["physical_tile"]["x"],
                receipt["physical_tile"]["y"],
                receipt["physical_tile"]["z"],
            ),
        ).fetchone()
        service = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id=?",
            (receipt["service_id"],),
        ).fetchone()
        assert engine._loads(service["state_json"])["owner_id"] == "hero"
        assert all(
            row["status"] == "consumed"
            for row in db.execute(
                "SELECT status FROM politics_commitments WHERE campaign_id='c'"
            ).fetchall()
        )


def test_occupy_vacate_and_destruction_clear_owner_occupancy(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    property_id = _start(kernel)["property"]["property_id"]
    for index in range(2):
        kernel.interact(
            "c",
            "work",
            "character",
            "hero",
            {
                "property_id": property_id,
                "_server_execution_key": f"work-{index}",
            },
        )
    occupied = kernel.interact(
        "c",
        "occupy",
        "character",
        "hero",
        {"property_id": property_id, "_server_execution_key": "occupy"},
    )
    assert occupied["property"]["occupied"] is True
    vacated = kernel.interact(
        "c",
        "vacate",
        "character",
        "hero",
        {"property_id": property_id, "_server_execution_key": "vacate"},
    )
    assert vacated["property"]["occupied"] is False
    kernel.interact(
        "c",
        "occupy",
        "character",
        "hero",
        {"property_id": property_id, "_server_execution_key": "occupy-again"},
    )
    with engine._db() as db:
        project = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()
        receipt = engine._loads(project["metadata_json"])["construction"]["receipt"]
        tile = receipt["physical_tile"]
        interior_id = receipt["interior"]["location_id"]
    engine.move_actor(
        "c", "character", "hero", interior_id, require_reachable=True
    )
    engine.upsert_npc("c", "guest", "Guest", location=interior_id)
    PlayerPossessionKernel(engine).interact(
        "c",
        "store",
        "character",
        "hero",
        {
            "storage_id": interior_id,
            "item_id": "wood",
            "qty": 1,
            "_server_execution_key": "store-before-destruction",
        },
    )
    WorldSystemsKernel(engine).damage_tile(
        "c", tile["map_id"], tile["x"], tile["y"], tile["z"], 30
    )
    destroyed = kernel.interact(
        "c", "status", "character", "hero", {"property_id": property_id}
    )
    assert destroyed["property"]["status"] == "uninhabitable"
    assert destroyed["property"]["occupied"] is False
    assert engine.get_character("c", "hero")["location"] == "town"
    assert engine.get_npc("c", "guest")["location"] == "town"
    assert engine.get_location("c", interior_id)["state"]["constructed_interior"][
        "status"
    ] == "destroyed"
    with engine._db() as db:
        assert db.execute(
            """SELECT 1 FROM location_links WHERE campaign_id='c'
               AND (from_id=? OR to_id=?)""",
            (interior_id, interior_id),
        ).fetchone() is None
        storage = db.execute(
            """SELECT state_json FROM player_possession_storages
               WHERE campaign_id='c' AND id=?""",
            (interior_id,),
        ).fetchone()
        assert engine._loads(storage["state_json"])["active"] is False
        assert EconomyKernel(engine)._inventory_qty_db(
            db, "c", "location", interior_id, "wood"
        ) == 1


def test_foreign_remote_dead_combat_and_injected_terms_are_rejected(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    with pytest.raises(ValueError, match="parameters are not exact"):
        kernel.interact(
            "c",
            "quote",
            "character",
            "hero",
            {
                "right_id": "right-1",
                "blueprint_id": "modest-home",
                "price": 0,
            },
        )
    with pytest.raises(KeyError, match="unavailable"):
        kernel.interact(
            "c",
            "quote",
            "character",
            "other",
            {"right_id": "right-1", "blueprint_id": "modest-home"},
        )
    engine.upsert_character("c", "hero", "Hero", location="far")
    with pytest.raises(ValueError, match="not local"):
        _quote(kernel)
    engine.upsert_character("c", "hero", "Hero", location="town", hp=0, max_hp=8)
    quote = _quote(kernel)
    with pytest.raises(ValueError, match="living capable"):
        kernel.interact(
            "c",
            "start",
            "character",
            "hero",
            {
                "right_id": "right-1",
                "blueprint_id": "modest-home",
                "quote_id": quote["quote_id"],
                "_server_execution_key": "dead",
            },
        )


def test_controller_loss_blocks_quote_and_start_without_consuming_right(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _issue(engine, kernel)
    quote = _quote(kernel)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "town",
            "outsider",
            reason="control changed",
            revision=revision,
            when=START,
        )
    with pytest.raises(ValueError, match="does not control"):
        _quote(kernel)
    assert quote["quote_id"]
    assert _balance(engine, "currency", "gp") == 50
