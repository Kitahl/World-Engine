from __future__ import annotations

import json

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.spatial import build_original_world, promote_spatial_package_db
from world_engine.world_systems import WorldSystemsKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "presentation.sqlite3")
    engine.ensure_campaign("c", "Presentation")
    engine.upsert_location("c", "square", "Town Square", region="town")
    engine.upsert_location("c", "gate", "North Gate", region="town")
    engine.upsert_location("c", "remote", "Remote Keep", region="wilds")
    engine.upsert_character(
        "c", "hero", "Soren", location="square", hp=12, max_hp=12, ac=10
    )
    return engine


def _install_public_local_affordance(engine: WorldEngine) -> None:
    namespace = "presentation"
    MechanismKernel(engine).save_operator(
        "c",
        {
            "id": f"{namespace}__operator_investigate",
            "name": "Investigate local concerns",
            "bindings": {"actor": {"kinds": ["character", "npc"]}},
            "effects": [
                {
                    "op": "world_state.set",
                    "key": f"{namespace}_investigated",
                    "value": True,
                    "reason": "procedural agency investigation",
                }
            ],
            "planning_effects": {f"{namespace}_investigated": True},
            "base_utility": 0.25,
            "cost_hours": 2.0,
            "tags": ["procedural", namespace, "agency"],
            "metadata": {"generated_namespace": namespace},
        },
    )
    AgencyKernel(engine).save_affordance(
        "c",
        f"{namespace}__affordance_investigate_01",
        f"{namespace}__operator_investigate",
        source_kind="location",
        source_id="square",
        location_id="square",
        visibility="public",
        actor_kinds=["character", "npc"],
        permission={"max_travel_hours": 24.0},
        base_utility=0.25,
        value_modifiers={"curiosity": 0.2, "duty": 0.1},
        metadata={"generated_namespace": namespace},
    )


def test_character_image_cue_is_inventory_authoritative_and_read_only(tmp_path) -> None:
    engine = _engine(tmp_path)
    engine.set_visual_profile(
        "c",
        "character",
        "hero",
        {"occupation": "wandering sellsword", "clothing": "weathered coat"},
    )
    before_campaign = engine.get_campaign("c")
    before_character = engine.get_character("c", "hero")
    with engine._db() as db:
        before_ledger = [
            tuple(row)
            for row in db.execute(
                "SELECT owner_kind,owner_id,item_id,qty,metadata_json FROM inventories WHERE campaign_id='c' ORDER BY owner_kind,owner_id,item_id"
            ).fetchall()
        ]

    gearless = engine.build_image_cue(
        "c",
        trigger_type="character_reference",
        entity_kind="character",
        entity_id="hero",
    )

    assert "Soren: no recorded inventory or equipment" in gearless["prompt"]
    assert "Do not invent or grant weapons, armor, tools, packs, or other gear" in gearless["prompt"]
    assert gearless["visual_context"]["authoritative_inventory_equipment"] == [
        {"kind": "character", "id": "hero", "items": []}
    ]
    assert engine.get_campaign("c") == before_campaign
    assert engine.get_character("c", "hero") == before_character
    with engine._db() as db:
        assert [
            tuple(row)
            for row in db.execute(
                "SELECT owner_kind,owner_id,item_id,qty,metadata_json FROM inventories WHERE campaign_id='c' ORDER BY owner_kind,owner_id,item_id"
            ).fetchall()
        ] == before_ledger

    engine.save_item_def("c", "sword", "Iron Sword")
    engine.save_item_def("c", "rope", "Rope")
    engine.set_inventory_item(
        "c", "character", "hero", "sword", 1, metadata={"equipped": True}
    )
    engine.set_inventory_item("c", "character", "hero", "rope", 1)
    before_equipped = engine.get_inventory_items("c", "character", "hero")
    before_revision = engine.get_campaign("c")["revision"]

    equipped = engine.build_image_cue(
        "c",
        trigger_type="character_reference",
        entity_kind="character",
        entity_id="hero",
        force=True,
    )

    assert "Iron Sword (equipped)" in equipped["prompt"]
    assert "Rope (owned; not recorded equipped)" in equipped["prompt"]
    assert "other recorded items may appear stowed only" in equipped["prompt"]
    assert engine.get_inventory_items("c", "character", "hero") == before_equipped
    assert engine.get_campaign("c")["revision"] == before_revision


def test_world_context_has_actor_keyed_actual_local_presentation(tmp_path) -> None:
    engine = _engine(tmp_path)
    _install_public_local_affordance(engine)
    engine.save_location_link(
        "c",
        "square",
        "gate",
        0.5,
        bidirectional=False,
        metadata={"private_note": "EXIT_PRIVATE_CANARY"},
    )
    engine.save_location_link("c", "remote", "gate", 9.0, bidirectional=False)
    systems = WorldSystemsKernel(engine)
    systems.save_service(
        "c",
        "watch-post",
        "square",
        "guard",
        "Town Watch Post",
        state={
            "active": True,
            "private_note": "SERVICE_PRIVATE_CANARY",
            "construction": {
                "local_map_id": "local:square",
                "lot_id": 7,
                "physical_tile": {"map_id": "square-grid", "x": 2, "y": 2, "z": 0},
            },
        },
    )
    systems.save_service("c", "remote-inn", "remote", "lodging", "Remote Inn")
    systems.save_service(
        "c",
        "secret-cellar",
        "square",
        "meeting_place",
        "Secret Cellar",
        state={
            "active": True,
            "visibility": "private",
            "construction": {
                "local_map_id": "local:square",
                "lot_id": 9,
                "physical_tile": {"map_id": "square-grid", "x": 3, "y": 3, "z": 0},
            },
        },
    )

    scene = engine.get_world_context("c", "square")["player_scene"]

    assert scene["contract_version"] == "WE-PLAYER-SCENE-1.0"
    assert scene["location_id"] == "square"
    assert scene["actor_scenes"] == [
        {
            "actor": {"kind": "character", "id": "hero", "location": "square"},
            "available_affordances": [
                {
                    "id": "presentation__affordance_investigate_01",
                    "operator_id": "presentation__operator_investigate",
                    "location_id": "square",
                    "capability": "agency.affordance.execute",
                    "parameters": {
                        "affordance_id": "presentation__affordance_investigate_01"
                    },
                    "cost_minutes": 120,
                    "execution_profile": "procedural_investigation_v1",
                    "description": "Survey known local services; no new discoveries are promised.",
                    "discovery_policy": "public_directory_only",
                }
            ],
            "action_candidates": [
                {
                    "label": "Look around",
                    "mode": "context_only",
                    "intents": [],
                    "time": "read_only",
                    "basis": "current_scene",
                },
                {
                    "label": "Survey known local services; no new discoveries are promised.",
                    "capability": "agency.affordance.execute",
                    "parameters": {
                        "affordance_id": "presentation__affordance_investigate_01"
                    },
                    "basis": "actor_scoped_affordance",
                    "execution_revalidates": True,
                },
            ],
        }
    ]
    assert scene["exits"] == [
        {
            "destination_id": "gate",
            "destination_name": "North Gate",
            "travel_hours": 0.5,
            "road_quality": "road",
        }
    ]
    assert scene["services"] == [
        {
            "id": "watch-post",
            "kind": "guard",
            "name": "Town Watch Post",
            "available": True,
        }
    ]
    assert scene["buildings"] == [
        {
            "id": "watch-post",
            "kind": "guard",
            "name": "Town Watch Post",
            "available": True,
            "authority": "constructed_service",
            "local_map_id": "local:square",
            "lot_id": 7,
            "status": "active",
        }
    ]
    encoded = json.dumps(scene, sort_keys=True)
    assert "EXIT_PRIVATE_CANARY" not in encoded
    assert "SERVICE_PRIVATE_CANARY" not in encoded
    assert "remote-inn" not in encoded
    assert "secret-cellar" not in encoded
    assert "Secret Cellar" not in encoded

    remote = engine.get_world_context("c", "remote")["player_scene"]
    assert remote["actor_scenes"] == []
    assert remote["exits"] == []
    assert remote["services"] == []
    assert remote["buildings"] == []


def test_scene_details_use_persisted_layout_and_only_authored_visible_features(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    generated = build_original_world(
        [
            {
                "id": "square",
                "name": "Town Square",
                "description": "The public square.",
                "region": "town",
                "x": 0,
                "y": 0,
                "tags": ["public_map"],
                "state": {"population": 100, "visibility": "public_map"},
            },
            {
                "id": "gate",
                "name": "North Gate",
                "description": "The public gate.",
                "region": "town",
                "x": 10,
                "y": 0,
                "tags": ["public_map"],
                "state": {"population": 20, "visibility": "public_map"},
            },
            {
                "id": "remote",
                "name": "Remote Keep",
                "description": "A remote keep.",
                "region": "wilds",
                "x": 20,
                "y": 5,
                "tags": ["public_map"],
                "state": {"population": 40, "visibility": "public_map"},
            },
        ],
        seed="player-scene-details",
        namespace="presentation",
        width=48,
        height=32,
        miles_per_unit=2.0,
        config={"template": "peninsula", "cell_area": 12},
    )
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated["spatial"])
    engine.upsert_location(
        "c",
        "square",
        "Town Square",
        region="town",
        state={
            "scene": {
                "features": [
                    {
                        "kind": "landmark",
                        "name": "Old Bell Tower",
                        "description": "A weathered public clock tower.",
                        "visibility": "public",
                    },
                    {
                        "kind": "door",
                        "name": "PRIVATE FEATURE CANARY",
                        "description": "PRIVATE DESCRIPTION CANARY",
                        "visibility": "private",
                    },
                    {
                        "kind": "landmark",
                        "name": "HIDDEN FEATURE CANARY",
                        "hidden": True,
                    },
                ]
            }
        },
    )
    with engine._db() as db:
        before = list(db.iterdump())

    scene = engine.get_world_context("c", "square")["player_scene"]

    assert scene["detail_contract"] == "WE-LOCAL-SCENE-1.0"
    assert scene["layout"]["available"] is True
    assert scene["layout"]["map_id"] == "local:square"
    assert scene["layout"]["unit"] == "metres"
    assert scene["layout"]["streets"]
    assert all(
        street["movement_target"] is False
        and 1 <= len(street["path_metres"]) <= 12
        for street in scene["layout"]["streets"]
    )
    assert scene["features"] == [
        {
            "kind": "landmark",
            "name": "Old Bell Tower",
            "description": "A weathered public clock tower.",
            "basis": "authored_visible_feature",
        }
    ]
    assert scene["epistemic_basis"]["layout"] == (
        "persisted_local_map_not_interior_observation"
    )
    assert scene["epistemic_basis"]["features"] == (
        "explicitly_authored_visible_local_features"
    )
    assert scene["service_discovery"]["absence_semantics"].startswith(
        "A missing service is not known"
    )
    encoded = json.dumps(scene, sort_keys=True)
    assert "PRIVATE FEATURE CANARY" not in encoded
    assert "PRIVATE DESCRIPTION CANARY" not in encoded
    assert "HIDDEN FEATURE CANARY" not in encoded
    with engine._db() as db:
        assert list(db.iterdump()) == before
