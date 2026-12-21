"""Public construction must materialize facilities that downstream play can use."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.equipment import EquipmentKernel
from world_engine.player_construction import PlayerConstructionKernel
from world_engine.politics import PoliticsKernel
from world_engine.rules import RulesKernel
from world_engine.world_systems import WorldSystemsKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _blueprint(facility_id: str) -> dict:
    return {
        "id": f"small-{facility_id}",
        "name": facility_id.replace("_", " ").title(),
        "requirements": [
            {"kind": "currency", "key": "gp", "amount": 10.0},
            {"kind": "inventory", "key": "wood", "amount": 4.0},
        ],
        "work_required": 1.0,
        "work_session_minutes": 60,
        "work_per_session": 1.0,
    }


def _contract(facility_id: str, service_kind: str) -> dict:
    return {
        "map_id": "local:town",
        "ward_id": 1,
        "footprint": [[1, 1], [4, 1], [4, 4], [1, 4]],
        "physical": {
            "map_id": "town-grid",
            "x": 2,
            "y": 2,
            "z": 0,
            "terrain": facility_id.replace("_", " "),
            "terrain_hp": 20,
            "material_id": "wood",
        },
        "service": {
            "kind": service_kind,
            "name": facility_id.replace("_", " ").title(),
            "capacity": 1.0,
        },
    }


def _world(tmp_path, facility_id: str, service_kind: str) -> WorldEngine:
    engine = WorldEngine(tmp_path / f"public-{facility_id}.sqlite3")
    engine.ensure_campaign("c", "Public facilities", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "sponsor", "Sponsor")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "wood", "Wood", base_price=2, tags=["resource"])
    WorldSystemsKernel(engine).save_map(
        "c",
        "town-grid",
        "Town",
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
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(
                   campaign_id,atlas_id,contract_version,mode,name,width_units,
                   height_units,miles_per_unit,bounds_json,terrain_json,
                   features_json,provenance_json,semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0','original','Atlas',10,10,1,
                      '{}','{}','[]','{}','facility-fixture',?,?)""",
            (now, now),
        )
        db.execute(
            """INSERT INTO spatial_local_maps(
                   campaign_id,map_id,atlas_id,location_id,width_units,height_units,
                   settlement_json,metadata_json,updated_at)
               VALUES('c','local:town','atlas','town',100,100,?,?,?)""",
            (json.dumps(settlement.to_dict(), sort_keys=True), "{}", now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 50.0)
        economy._set_inventory_qty_db(db, "c", "character", "hero", "wood", 8.0)
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "sponsor",
            reason="facility fixture",
            revision=engine._next_revision(db, "c"),
            when=START,
        )
        PlayerConstructionKernel(engine).issue_right_db(
            db,
            "c",
            "hero",
            right_id=f"{facility_id}-right",
            sponsor_faction_id="sponsor",
            location_id="town",
            blueprint=_blueprint(facility_id),
            construction=_contract(facility_id, service_kind),
            revision=engine._next_revision(db, "c"),
            expires_world_time=START + timedelta(days=30),
        )
    return engine


def _public(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def _build(engine: WorldEngine, facility_id: str) -> dict:
    right_id = f"{facility_id}-right"
    blueprint_id = f"small-{facility_id}"
    quote = _public(
        engine,
        "player.construction.interact",
        {"action": "quote", "right_id": right_id, "blueprint_id": blueprint_id},
        f"{facility_id}-quote",
    )
    started = _public(
        engine,
        "player.construction.interact",
        {
            "action": "start",
            "right_id": right_id,
            "blueprint_id": blueprint_id,
            "quote_id": quote["quote_id"],
        },
        f"{facility_id}-start",
    )
    return _public(
        engine,
        "player.construction.interact",
        {"action": "work", "structure_id": started["structure"]["structure_id"]},
        f"{facility_id}-work",
    )["structure"]


@pytest.mark.parametrize(
    ("facility_id", "service_kind"),
    (
        ("workshop", "workshop"),
        ("shop", "shop"),
        ("storage", "storage"),
        ("public_facility", "community_hall"),
    ),
)
def test_publicly_build_four_facility_types_with_real_cost_and_interior(
    tmp_path, facility_id: str, service_kind: str
) -> None:
    engine = _world(tmp_path, facility_id, service_kind)
    structure = _build(engine, facility_id)
    assert structure["status"] == "completed"
    interior_id = structure["interior_location_id"]
    assert interior_id.startswith("player-construction-interior:")

    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        economy = EconomyKernel(reopened)
        assert economy._balance_db(db, "c", "character", "hero", "gp") == 40.0
        assert economy._inventory_qty_db(db, "c", "character", "hero", "wood") == 4.0
        service = db.execute(
            """SELECT kind,state_json FROM town_services
               WHERE campaign_id='c' AND id=?""",
            (structure["service_id"],),
        ).fetchone()
        assert service is not None
        assert service["kind"] == service_kind
        state = reopened._loads(service["state_json"])
        assert state["active"] is True
        assert state["access"] == "private_owner"
        assert state["owner_id"] == "hero"
        assert state["construction"]["interior_location_id"] == interior_id
        interior = db.execute(
            """SELECT state_json FROM locations
               WHERE campaign_id='c' AND id=?""",
            (interior_id,),
        ).fetchone()
        assert interior is not None
        assert (
            reopened._loads(interior["state_json"])["constructed_interior"]["owner_id"]
            == "hero"
        )

    _public(
        reopened,
        "actor.move",
        {"destination": interior_id},
        f"{facility_id}-enter",
    )
    assert reopened.get_character("c", "hero")["location"] == interior_id


def _install_workshop_recipe(engine: WorldEngine) -> None:
    for item_id in ("stool", "hammer"):
        engine.save_item_def("c", item_id, item_id.title())
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile("c", "hammer", durability_max=5, enabled=True)
    engine.set_inventory_item("c", "character", "hero", "hammer", 1.0)
    RulesKernel(engine).set_actor_profile(
        "c", "character", "hero", skill_proficiencies=["woodworking"]
    )
    with engine._write_db() as db:
        profile = equipment._profile_db(db, "c", "hammer")
        equipment._bind_unit_db(
            db,
            "c",
            "character",
            "hero",
            "hammer",
            "workshop-chain-hammer",
            profile,
            None,
        )
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','make-stool','craft',?,'stool',1,'woodworking',10,
                      0.25,'workshop',?,?)""",
            (
                engine._dumps({"wood": 1.0}),
                engine._dumps(
                    {
                        "player_craftable": True,
                        "required_tool_item_id": "hammer",
                    }
                ),
                engine._now(),
            ),
        )


def _craft_option(engine: WorldEngine, key: str) -> dict:
    result = _public(
        engine,
        "player.crafting.interact",
        {"action": "options"},
        key,
    )
    return next(
        recipe for recipe in result["recipes"] if recipe["recipe_id"] == "make-stool"
    )


def test_completed_public_workshop_is_usable_only_after_entering_its_interior(
    tmp_path,
) -> None:
    engine = _world(tmp_path, "workshop", "workshop")
    _install_workshop_recipe(engine)
    assert (
        _craft_option(engine, "craft-options-before-build")["reason"]
        == "missing_station"
    )

    structure = _build(engine, "workshop")
    interior_id = structure["interior_location_id"]
    street_option = _craft_option(engine, "craft-options-from-street")
    _public(
        engine,
        "actor.move",
        {"destination": interior_id},
        "enter-built-workshop",
    )
    interior_option = _craft_option(engine, "craft-options-from-interior")

    assert (
        street_option["reason"],
        interior_option["available"],
        interior_option["reason"],
    ) == ("missing_station", True, None)
    crafted = _public(
        engine,
        "player.crafting.interact",
        {"action": "craft", "recipe_id": "make-stool"},
        "craft-in-built-workshop",
    )
    assert crafted["success"] is True
    inventory = {
        item["item_id"]: float(item["qty"])
        for item in engine.get_inventory_items("c", "character", "hero")
    }
    assert inventory == {"hammer": 1.0, "stool": 1.0, "wood": 3.0}
