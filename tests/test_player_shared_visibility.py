"""Public consumers share one visibility rule without sharing domain policy."""

from __future__ import annotations

import json

import pytest

from world_engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel
from world_engine.public_infrastructure import public_local_infrastructure_db
from world_engine.world_systems import WorldSystemsKernel


def _quantity(engine: WorldEngine, item_id: str) -> float:
    return next(
        (
            float(row["qty"])
            for row in engine.get_inventory_items(
                "c", "character", "hero"
            )
            if row["item_id"] == item_id
        ),
        0.0,
    )


def _turn(
    engine: WorldEngine, capability: str, parameters: dict, key: str
) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _crafting_world(tmp_path, service_state: dict) -> WorldEngine:
    engine = WorldEngine(tmp_path / "shared-crafting.sqlite3")
    engine.ensure_campaign("c", "Shared crafting visibility")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character(
        "c", "hero", "Hero", location="town", hp=10, max_hp=10
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "ore", "Ore")
    engine.save_item_def("c", "ingot", "Ingot")
    engine.set_inventory_item("c", "character", "hero", "ore", 1)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','forge-ingot','craft',?,'ingot',1,NULL,10,1,
                      'forge',?,?)""",
            (
                engine._dumps({"ore": 1}),
                engine._dumps({"player_craftable": True}),
                engine._now(),
            ),
        )
    WorldSystemsKernel(engine).save_service(
        "c",
        "forge",
        "town",
        "forge",
        "Town Forge",
        state={"active": True, **service_state},
    )
    return engine


@pytest.mark.parametrize(
    ("service_state", "available"),
    [
        pytest.param({"hidden": True}, False, id="hidden-boolean"),
        pytest.param({"hidden": 1}, False, id="hidden-numeric"),
        pytest.param({"visibility": "private"}, False, id="private-visibility"),
        pytest.param(
            {"visibility": "public", "private": True},
            False,
            id="private-domain-flag",
        ),
        pytest.param({"visibility": "unknown"}, False, id="invalid-text"),
        pytest.param({"visibility": 7}, False, id="invalid-scalar"),
        pytest.param({"visibility": "public"}, True, id="public"),
        pytest.param({"visibility": "  ViSiBlE\t"}, True, id="visible-normalized"),
    ],
)
def test_public_crafting_station_visibility_controls_options_and_craft(
    tmp_path, service_state: dict, available: bool
) -> None:
    engine = _crafting_world(tmp_path, service_state)

    options = _turn(
        engine,
        "player.crafting.interact",
        {"action": "options"},
        "craft-options",
    )
    recipe = options["steps"][0]["result"]["recipes"][0]
    assert recipe["recipe_id"] == "forge-ingot"
    assert recipe["available"] is available
    assert recipe["reason"] is (None if available else "missing_station")

    before = (_quantity(engine, "ore"), _quantity(engine, "ingot"))
    crafted = _turn(
        engine,
        "player.crafting.interact",
        {"action": "craft", "recipe_id": "forge-ingot"},
        "craft-ingot",
    )
    reopened = WorldEngine(engine.db_path)
    if available:
        assert crafted["status"] == "completed", crafted
        assert (_quantity(reopened, "ore"), _quantity(reopened, "ingot")) == (
            0.0,
            1.0,
        )
    else:
        assert crafted["status"] == "failed", crafted
        assert crafted["steps"][0]["error"]["stage"] == "availability"
        assert (_quantity(reopened, "ore"), _quantity(reopened, "ingot")) == before


def test_full_public_scene_omits_numeric_hidden_service_building_and_feature(
    tmp_path,
) -> None:
    engine = WorldEngine(tmp_path / "shared-scene.sqlite3")
    engine.ensure_campaign("c", "Shared scene visibility")
    features = [
        {"name": f"NUMERIC HIDDEN FEATURE {index:03d}", "hidden": 1}
        for index in range(128)
    ]
    features.append({"name": "Public Fountain", "visibility": "public"})
    engine.upsert_location(
        "c",
        "town",
        "Town",
        state={"scene": {"features": features}},
    )
    engine.upsert_character(
        "c", "hero", "Hero", location="town", hp=10, max_hp=10
    )
    WorldSystemsKernel(engine).save_service(
        "c",
        "hidden-forge",
        "town",
        "forge",
        "NUMERIC HIDDEN SERVICE",
        state={
            "active": True,
            "hidden": 1,
            "construction": {
                "local_map_id": "local:town",
                "lot_id": 4,
                "physical_tile": {
                    "map_id": "town-grid",
                    "x": 1,
                    "y": 2,
                    "z": 0,
                },
            },
        },
    )
    WorldSystemsKernel(engine).save_service(
        "c", "scalar-service", "town", "forge", "SCALAR STATE SERVICE"
    )
    WorldSystemsKernel(engine).save_service(
        "c", "malformed-service", "town", "forge", "MALFORMED STATE SERVICE"
    )
    for index in range(25):
        WorldSystemsKernel(engine).save_service(
            "c",
            f"a-hidden-{index:02d}",
            "town",
            "forge",
            f"NUMERIC HIDDEN CROWD {index:02d}",
            state={"active": True, "hidden": 1},
        )
    WorldSystemsKernel(engine).save_service(
        "c",
        "y-owner-workshop",
        "town",
        "forge",
        "Owner Workshop",
        state={
            "active": True,
            "access": "private_owner",
            "owner_kind": "character",
            "owner_id": "hero",
            "building": {
                "kind": "workshop",
                "access": "public",
                "description": "The owner's workshop entrance.",
            },
        },
    )
    WorldSystemsKernel(engine).save_service(
        "c",
        "z-visible-workshop",
        "town",
        "forge",
        "Visible Workshop",
        state={"active": True, "visibility": "public"},
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE town_services SET state_json='7'
               WHERE campaign_id='c' AND id='scalar-service'"""
        )
        db.execute(
            """UPDATE town_services SET state_json='{bad-json'
               WHERE campaign_id='c' AND id='malformed-service'"""
        )

    with engine._db() as db:
        infrastructure = public_local_infrastructure_db(
            engine, db, "c", "town"
        )
    scene = engine.get_world_context("c", "town")["player_scene"]

    assert [service["id"] for service in infrastructure["services"]] == [
        "z-visible-workshop"
    ]
    assert [feature["name"] for feature in scene["features"]] == [
        "Public Fountain"
    ]
    assert scene["services"] == [
        {
            "id": "y-owner-workshop",
            "kind": "forge",
            "name": "Owner Workshop",
            "available": True,
            "building": {
                "kind": "workshop",
                "access": "public",
                "description": "The owner's workshop entrance.",
                "interior_location_id": scene["services"][0]["building"][
                    "interior_location_id"
                ],
            },
        },
        {
            "id": "z-visible-workshop",
            "kind": "forge",
            "name": "Visible Workshop",
            "available": True,
        }
    ]
    assert scene["buildings"] == [
        {
            "id": "y-owner-workshop",
            "kind": "forge",
            "building_kind": "workshop",
            "name": "Owner Workshop",
            "available": True,
            "authority": "registered_service_access_point",
            "access": "public",
            "description": "The owner's workshop entrance.",
            "status": "active",
            "interior_location_id": scene["services"][0]["building"][
                "interior_location_id"
            ],
        }
    ]
    encoded = json.dumps(scene, sort_keys=True)
    assert "NUMERIC HIDDEN" not in encoded
    assert "SCALAR STATE SERVICE" not in encoded
    assert "MALFORMED STATE SERVICE" not in encoded


def test_public_maintenance_cannot_use_numeric_hidden_service(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "shared-maintenance.sqlite3")
    engine.ensure_campaign("c", "Shared maintenance visibility")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character(
        "c", "hero", "Hero", location="town", hp=10, max_hp=10
    )
    engine.upsert_npc(
        "c", "smith", "Smith", location="town", hp=10, max_hp=10
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "character",
        "hero",
        body_tags=["humanoid"],
        slot_capacities={"hands": 2},
        manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    engine.save_item_def("c", "device", "Device")
    engine.save_item_def("c", "repair-kit", "Repair Kit")
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c",
        "device",
        slot_requirements={"hands": 1},
        manipulator_requirements={"hand": 1},
        durability_max=2,
        maintenance_actions={
            "repair": {
                "duration_minutes": 5,
                "restore_amount": 2,
                "material_costs": {"repair-kit": 1},
                "rule_resource_costs": {},
                "service_kind": "smithy",
            }
        },
    )
    engine.set_inventory_item("c", "character", "hero", "device", 1)
    engine.set_inventory_item("c", "character", "hero", "repair-kit", 1)
    unit_id = equipment.equip(
        "c", "equip-device", "character", "hero", "device"
    )["unit_id"]
    equipment.unequip(
        "c", "unequip-device", "character", "hero", unit_id
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE equipment_units SET durability_remaining=0
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        )
    WorldSystemsKernel(engine).save_service(
        "c",
        "hidden-smithy",
        "town",
        "smithy",
        "Hidden Smithy",
        operator_id="smith",
        state={
            "active": True,
            "hidden": 1,
            "maintenance_capacity": 2,
        },
    )
    for index in range(25):
        WorldSystemsKernel(engine).save_service(
            "c",
            f"a-hidden-smithy-{index:02d}",
            "town",
            "smithy",
            f"Hidden Smithy {index:02d}",
            operator_id="smith",
            state={
                "active": True,
                "hidden": 1,
                "maintenance_capacity": 2,
            },
        )
    for service_id, name, access in (
        ("m-foreign-smithy", "Foreign Smithy", ("character", "other")),
        ("y-public-smithy", "Public Smithy", None),
        ("z-owner-smithy", "Owner Smithy", ("character", "hero")),
    ):
        state = {
            "active": True,
            "visibility": "public",
            "maintenance_capacity": 2,
        }
        if access is not None:
            state.update(
                {
                    "access": "private_owner",
                    "owner_kind": access[0],
                    "owner_id": access[1],
                }
            )
        WorldSystemsKernel(engine).save_service(
            "c",
            service_id,
            "town",
            "smithy",
            name,
            operator_id="smith",
            state=state,
        )
    snapshot = equipment.snapshot(
        "c",
        "character",
        "hero",
        public_actor_kind="character",
        public_actor_id="hero",
        limit=1,
    )
    assert snapshot["maintenance"]["services"] == [
        {"service_id": "y-public-smithy", "service_kind": "smithy", "capacity": 2}
    ]
    assert snapshot["maintenance"]["services_truncated"] is True
    before_unit = snapshot["units"][0]
    before_material = _quantity(engine, "repair-kit")

    for service_id, expected_code in (
        ("hidden-smithy", "ACTION_REFERENCE_NOT_AVAILABLE"),
        ("m-foreign-smithy", "EQUIPMENT_MAINTENANCE_NOT_AVAILABLE"),
    ):
        rejected = _turn(
            engine,
            "equipment.interact",
            {"action": "repair", "unit_id": unit_id, "service_id": service_id},
            f"repair-rejected-{service_id}",
        )
        assert rejected["status"] == "failed", rejected
        assert rejected["steps"][0]["error"]["code"] == expected_code
        assert EquipmentKernel(engine).snapshot(
            "c", "character", "hero", limit=1
        )["units"][0] == before_unit
        assert _quantity(engine, "repair-kit") == before_material
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    accepted = _turn(
        engine,
        "equipment.interact",
        {"action": "repair", "unit_id": unit_id, "service_id": "z-owner-smithy"},
        "repair-owner-service",
    )
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["service_id"] == "z-owner-smithy"
    assert _quantity(engine, "repair-kit") == before_material
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()[0] == 1
