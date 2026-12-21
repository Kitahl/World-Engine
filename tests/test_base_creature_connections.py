"""Generic NPC profile connections; no species-specific behavior is introduced."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel, prepare_item_policy_schema_db
from world_engine.simulation import SimulationKernel


START = datetime(2020, 1, 1, tzinfo=timezone.utc)
WOLF_PROFILE = {
    "body_tags": ["quadruped"],
    "slot_capacities": {"torso": 1},
    "manipulators": {"mouth": 1},
    "diet": {"accepted_item_tags": ["meat"]},
}


def test_generic_npc_profile_consumes_compatible_food_and_rejects_hand_equipment(tmp_path):
    engine = WorldEngine(tmp_path / "creature-profile.sqlite3")
    engine.ensure_campaign("c", "Creature profile", START.isoformat())
    engine.upsert_location("c", "den", "Den")
    engine.upsert_npc("c", "wolf", "Wolf", location="den", hp=8, max_hp=8)
    engine.save_item_def("c", "meat", "Meat", tags=["meat"])
    engine.save_item_def("c", "sword", "Sword", tags=["weapon"])
    engine.set_inventory_item("c", "npc", "wolf", "meat", 1)
    engine.set_inventory_item("c", "npc", "wolf", "sword", 1)
    SimulationKernel(engine).save_need("c", "wolf", "hunger", 80, baseline=80)
    with engine._write_db() as db:
        prepare_item_policy_schema_db(db)

    policies = ItemPolicyKernel(engine)
    policies.configure_actor_profile("c", "npc", "wolf", **WOLF_PROFILE)
    policy = policies.configure(
        "c",
        "wolf-hunger",
        "wolf",
        need="hunger",
        options=[
            {"item_id": "sword", "need": "hunger", "min_need": 70,
             "quantity": 1, "relief": 20, "utility": 99},
            {"item_id": "meat", "need": "hunger", "min_need": 70,
             "quantity": 1, "relief": 20, "utility": 1},
        ],
    )
    due = datetime.fromisoformat(policy["next_due_world_time"])
    with engine._write_db() as db:
        result = policies.advance_db(db, "c", due, revision=1)
    assert result["registered"] == 1

    advanced = engine.advance_world("c", 24 * 60, "generic creature food policy")
    assert advanced["simulation"]["agency_plan_steps"] >= 1
    assert {
        row["item_id"]: row["qty"]
        for row in engine.get_inventory_items("c", "npc", "wolf")
    } == {"meat": 0.0, "sword": 1.0}
    assert SimulationKernel(engine).get_need("c", "wolf", "hunger")["value"] == 60

    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c",
        "sword",
        required_body_tags=["humanoid"],
        slot_requirements={"hands": 1},
        manipulator_requirements={"hand": 1},
    )
    with pytest.raises(ActionContractError):
        equipment.equip("c", "wolf-forged-sword", "npc", "wolf", "sword")
    assert {
        row["item_id"]: row["qty"]
        for row in engine.get_inventory_items("c", "npc", "wolf")
    } == {"meat": 0.0, "sword": 1.0}
