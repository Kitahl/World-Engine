"""Public, actor-bound lifecycle witness for canonical physical items."""

from __future__ import annotations

from datetime import datetime

from world_engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "player-equipment-lifecycle.sqlite3")
    engine.ensure_campaign("c", "Player equipment", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=10, max_hp=10)
    engine.upsert_character("c", "rival", "Rival", location="town", hp=10, max_hp=10)
    engine.upsert_npc("c", "smith", "Smith", location="town", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "character",
        "hero",
        body_tags=["humanoid"],
        slot_capacities={"hands": 2},
        manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "character",
        "rival",
        body_tags=["humanoid"],
        slot_capacities={"hands": 2},
        manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )

    for item_id, name, tags in (
        ("device", "Field device", ["tool"]),
        ("ration", "Ration", ["food"]),
        ("repair-kit", "Repair kit", ["material"]),
        ("energy-cell", "Energy cell", ["material"]),
    ):
        engine.save_item_def("c", item_id, name, tags=tags, base_price=1)
    engine.economy_dispatch(
        "save_market",
        "c",
        {"market_id": "market", "location_id": "town", "name": "Town market"},
    )
    for item_id in ("device", "ration", "repair-kit", "energy-cell"):
        engine.economy_dispatch(
            "set_market_item",
            "c",
            {"market_id": "market", "item_id": item_id, "target_stock": 4},
        )
        engine.set_inventory_item("c", "location", "town", item_id, 4)
    with engine._write_db() as db:
        now = engine._now()
        for owner_kind, owner_id, amount in (("character", "hero", 20), ("location", "town", 20)):
            db.execute(
                """INSERT INTO owner_balances(
                       campaign_id,owner_kind,owner_id,currency_key,amount,updated_at
                   ) VALUES('c',?,?,?,?,?)""",
                (owner_kind, owner_id, "gp", amount, now),
            )

    for object_id, activity_id, name in (
        ("device.rules", "device.activate", "Activate field device"),
        ("ration.rules", "ration.consume", "Consume ration"),
    ):
        engine.rules_dispatch(
            "define_object",
            "c",
            {"object_id": object_id, "name": object_id, "object_kind": "other"},
        )
        engine.rules_dispatch(
            "define_activity",
            "c",
            {
                "activity_id": activity_id,
                "object_id": object_id,
                "name": name,
                "activity_type": "utility",
                "activation": "action",
                "targeting": {"mode": "self"},
            },
        )
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c",
        "device",
        rule_object_id="device.rules",
        slot_requirements={"hands": 1},
        manipulator_requirements={"hand": 1},
        charge_capacity=2,
        durability_max=2,
        use_actions={
            "activate": {
                "activity_id": "device.activate",
                "requires_equipped": True,
                "charge_cost": 1,
                "durability_cost": 1,
            }
        },
        maintenance_actions={
            "repair": {
                "duration_minutes": 5,
                "restore_amount": 2,
                "material_costs": {"repair-kit": 1},
                "rule_resource_costs": {},
                "service_kind": "smithy",
            },
            "recharge": {
                "duration_minutes": 5,
                "restore_amount": 2,
                "material_costs": {"energy-cell": 1},
                "rule_resource_costs": {},
                "service_kind": "smithy",
            },
        },
    )
    equipment.define_item_profile(
        "c",
        "ration",
        rule_object_id="ration.rules",
        manipulator_requirements={"hand": 1},
        use_actions={"consume": {"activity_id": "ration.consume", "consume_unit": True}},
    )
    engine.set_inventory_item("c", "character", "rival", "device", 1)
    equipment.equip("c", "fixture-rival-device", "character", "rival", "device")
    engine.world_systems_dispatch(
        "save_service",
        "c",
        {
            "service_id": "smithy",
            "location_id": "town",
            "kind": "smithy",
            "name": "Town smithy",
            "operator_id": "smith",
            "state": {"active": True, "visibility": "public", "maintenance_capacity": 2},
        },
    )
    engine.world_systems_dispatch(
        "save_service",
        "c",
        {
            "service_id": "hidden-smithy",
            "location_id": "town",
            "kind": "smithy",
            "name": "Hidden smithy",
            "operator_id": "smith",
            "state": {"active": True, "visibility": "private", "maintenance_capacity": 2},
        },
    )
    engine.world_systems_dispatch(
        "save_service",
        "c",
        {
            "service_id": "remote-smithy",
            "location_id": "remote",
            "kind": "smithy",
            "name": "Remote smithy",
            "operator_id": "smith",
            "state": {"active": True, "visibility": "public", "maintenance_capacity": 2},
        },
    )
    return engine


def _turn(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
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


def _quantity(engine: WorldEngine, item_id: str) -> float:
    return next(
        (float(row["qty"]) for row in engine.get_inventory_items("c", "character", "hero") if row["item_id"] == item_id),
        0.0,
    )


def _equipment_turn(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return _turn(engine, "equipment.interact", parameters, key)


def test_public_player_equipment_lifecycle_acquires_uses_maintains_and_reopens(tmp_path) -> None:
    engine = _world(tmp_path)
    initial_time = datetime.fromisoformat(engine.get_campaign("c")["world_time"])

    for item_id in ("device", "ration", "repair-kit", "energy-cell"):
        bought = _turn(
            engine,
            "economy.interact",
            {"action": "buy", "market_id": "market", "item_id": item_id, "qty": 1},
            f"buy-{item_id}",
        )
        assert bought["status"] == "completed", bought
        assert bought["public_boundary_enforced"] is True
        assert bought["pbem"]["enforced"] is False
        assert _quantity(engine, item_id) == 1.0

    discovered = _equipment_turn(engine, {"action": "snapshot"}, "equipment-discovery")
    assert discovered["status"] == "completed", discovered
    option_ids = {item["item_id"] for item in discovered["steps"][0]["result"]["options"]}
    assert {"device", "ration"} <= option_ids

    equipped = _equipment_turn(engine, {"action": "equip", "item_id": "device"}, "equip-device")
    assert equipped["status"] == "completed", equipped
    unit_id = equipped["steps"][0]["result"]["unit_id"]
    assert _quantity(engine, "device") == 1.0

    for key in ("use-device-one", "use-device-two"):
        used = _equipment_turn(
            engine,
            {"action": "use", "item_id": "device", "unit_id": unit_id, "use_action": "activate"},
            key,
        )
        assert used["status"] == "completed", used
    exhausted = EquipmentKernel(engine).snapshot("c", "character", "hero")["units"][0]
    assert (exhausted["charges_remaining"], exhausted["durability_remaining"]) == (0, 0)

    before_rejections = (dict(exhausted), _quantity(engine, "repair-kit"))
    for service_id in ("hidden-smithy", "remote-smithy"):
        rejected = _equipment_turn(
            engine,
            {"action": "repair", "unit_id": unit_id, "service_id": service_id},
            f"reject-{service_id}",
        )
        assert rejected["status"] == "failed", rejected
        assert rejected["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert (EquipmentKernel(engine).snapshot("c", "character", "hero")["units"][0], _quantity(engine, "repair-kit")) == before_rejections
    with engine._db() as db:
        foreign_unit_id = str(
            db.execute(
                """SELECT unit_id FROM equipment_units
                   WHERE campaign_id='c' AND owner_kind='character' AND owner_id='rival'"""
            ).fetchone()[0]
        )
    foreign = _equipment_turn(
        engine,
        {"action": "use", "item_id": "device", "unit_id": foreign_unit_id, "use_action": "activate"},
        "reject-foreign-unit",
    )
    assert foreign["status"] == "failed", foreign
    assert foreign["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert EquipmentKernel(engine).snapshot("c", "character", "hero")["units"][0] == exhausted

    consumed = _equipment_turn(
        engine,
        {"action": "use", "item_id": "ration", "use_action": "consume"},
        "consume-ration",
    )
    assert consumed["status"] == "completed", consumed
    assert consumed["steps"][0]["result"]["consumed"] is True
    assert _quantity(engine, "ration") == 0.0

    unequipped = _equipment_turn(engine, {"action": "unequip", "unit_id": unit_id}, "unequip-device")
    assert unequipped["status"] == "completed", unequipped
    assert EquipmentKernel(engine).snapshot("c", "character", "hero")["units"][0]["equipped"] is False

    for action, material in (("repair", "repair-kit"), ("recharge", "energy-cell")):
        started = _equipment_turn(
            engine,
            {"action": action, "unit_id": unit_id, "service_id": "smithy"},
            f"{action}-device",
        )
        assert started["status"] == "completed", started
        assert _quantity(engine, material) == 1.0, "canonical material is reserved until settlement"
        settled = _turn(
            engine,
            "world.advance",
            {"minutes": 5, "reason": f"wait for device {action}"},
            f"wait-{action}",
        )
        assert settled["status"] == "completed", settled
        assert _quantity(engine, material) == 0.0

    restored = EquipmentKernel(engine).snapshot("c", "character", "hero")["units"][0]
    assert (restored["charges_remaining"], restored["durability_remaining"]) == (2, 2)
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) > initial_time

    reopened = WorldEngine(engine.db_path)
    replay = _equipment_turn(
        reopened,
        {"action": "recharge", "unit_id": unit_id, "service_id": "smithy"},
        "recharge-device",
    )
    assert replay["idempotent_replay"] is True
    assert EquipmentKernel(reopened).snapshot("c", "character", "hero")["units"][0] == restored
