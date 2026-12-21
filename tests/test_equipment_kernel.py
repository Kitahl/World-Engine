"""Deferred focused coverage for canonical physical equipment and item use."""

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.equipment import EQUIPMENT_SCHEMA_VERSION, EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
HUMANOID = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"head": 1, "torso": 1, "hands": 2, "feet": 2},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["consumable"]},
}


def _world(tmp_path):
    engine = WorldEngine(tmp_path / "equipment.sqlite3")
    engine.ensure_campaign("c", "Equipment", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=5, max_hp=12, ac=12)
    engine.upsert_npc("c", "ada", "Ada", location="home", hp=8, max_hp=8, ac=11)
    profiles = ItemPolicyKernel(engine)
    profiles.configure_actor_profile("c", "character", "hero", **HUMANOID)
    profiles.configure_actor_profile("c", "npc", "ada", **HUMANOID)
    for item_id, name, tags, owner_kind, owner_id, qty in (
        ("sword", "Sword", ["weapon"], "character", "hero", 2),
        ("wand", "Wand", ["tool"], "character", "hero", 1),
        ("potion", "Potion", ["consumable"], "character", "hero", 1),
        ("sword", "Sword", ["weapon"], "npc", "ada", 1),
    ):
        engine.save_item_def("c", item_id, name, tags=tags)
        engine.set_inventory_item("c", owner_kind, owner_id, item_id, qty)
    for object_id, kind in (("wand.rules", "magic_item"), ("potion.rules", "other")):
        engine.rules_dispatch("define_object", "c", {
            "object_id": object_id, "name": object_id, "object_kind": kind,
        })
    engine.rules_dispatch("define_activity", "c", {
        "activity_id": "wand.heal", "object_id": "wand.rules", "name": "Wand healing",
        "activity_type": "heal", "activation": "action", "healing": [{"formula": "2"}],
        "targeting": {"mode": "self"},
    })
    engine.rules_dispatch("define_activity", "c", {
        "activity_id": "potion.drink", "object_id": "potion.rules", "name": "Drink potion",
        "activity_type": "heal", "activation": "action", "healing": [{"formula": "3"}],
        "targeting": {"mode": "self"},
    })
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c", "sword", required_body_tags=["humanoid"],
        slot_requirements={"hands": 1}, manipulator_requirements={"hand": 1},
    )
    equipment.define_item_profile(
        "c", "wand", rule_object_id="wand.rules", manipulator_requirements={"hand": 1},
        charge_capacity=2, durability_max=3,
        use_actions={"heal": {"activity_id": "wand.heal", "charge_cost": 1, "durability_cost": 1}},
    )
    equipment.define_item_profile(
        "c", "potion", rule_object_id="potion.rules", manipulator_requirements={"hand": 1},
        use_actions={"drink": {"activity_id": "potion.drink", "consume_unit": True}},
    )
    return engine, equipment


def _revision(engine):
    with engine._db() as db:
        return int(db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0])


def test_equip_reserves_stock_and_exact_replay_is_nonmutating(tmp_path):
    engine, equipment = _world(tmp_path)
    first = equipment.equip("c", "equip-1", "character", "hero", "sword")
    after_first = _revision(engine)
    replay = equipment.equip("c", "equip-1", "character", "hero", "sword")
    assert first["unit_created"] is True
    assert replay["idempotent_replay"] is True
    assert replay["unit_id"] == first["unit_id"]
    assert _revision(engine) == after_first
    with engine._db() as db:
        assert equipment.physical_item_balance_db(db, "c", "character", "hero", "sword") == {
            "quantity": 2.0,
            "bound_units": 1,
            "reserved_quantity": 0.0,
            "available": 1.0,
        }
    with pytest.raises(ValueError, match="bound equipment"):
        engine.set_inventory_item("c", "character", "hero", "sword", 0)
    with pytest.raises(ActionContractError) as conflict:
        equipment.equip("c", "equip-1", "character", "hero", "wand")
    assert conflict.value.code == "ACTION_IDEMPOTENCY_CONFLICT"


def test_snapshot_is_actor_scoped_and_exposes_owned_options(tmp_path):
    engine, equipment = _world(tmp_path)
    snapshot = equipment.snapshot(
        "c", "character", "hero", public_actor_kind="character", public_actor_id="hero"
    )
    assert snapshot["contract_version"] == EQUIPMENT_SCHEMA_VERSION
    assert {row["item_id"] for row in snapshot["options"]} == {"potion", "sword", "wand"}
    sword = next(row for row in snapshot["options"] if row["item_id"] == "sword")
    assert sword["can_equip"] is True
    assert snapshot["operations"]["equip"] == {
        "time_policy": "ACTIVITY_TIME", "minutes": 1,
        "combat": "unsupported_without_authored_action_economy",
    }
    with pytest.raises(ActionContractError) as forged:
        equipment.snapshot(
            "c", "npc", "ada", public_actor_kind="character", public_actor_id="hero"
        )
    assert forged.value.code == "ACTION_ACTOR_MISMATCH"
    with pytest.raises(TypeError, match="unsupported equipment fields"):
        engine.equipment_dispatch("use", "c", {
            "request_id": "forged-mechanics", "actor_kind": "character",
            "actor_id": "hero", "item_id": "wand", "use_action": "heal",
            "mode": "advantage", "bonus": 99,
        })


def test_item_use_runs_rules_and_state_in_one_idempotent_write(tmp_path):
    engine, equipment = _world(tmp_path)
    with pytest.raises(ValueError, match="does not possess rule object"):
        engine.rules_dispatch("resolve_activity", "c", {
            "activity_id": "wand.heal", "actor_kind": "character", "actor_id": "hero",
        })
    used = equipment.use_item("c", "use-wand-1", "character", "hero", "wand", "heal")
    assert engine.get_character("c", "hero")["hp"] == 7
    assert (used["charges_remaining"], used["durability_remaining"]) == (1, 2)
    revision = _revision(engine)
    replay = equipment.use_item("c", "use-wand-1", "character", "hero", "wand", "heal")
    assert replay["idempotent_replay"] is True
    assert engine.get_character("c", "hero")["hp"] == 7
    assert _revision(engine) == revision
    equipment.use_item(
        "c", "use-wand-2", "character", "hero", "wand", "heal", unit_id=used["unit_id"]
    )
    before_failed = _revision(engine)
    with pytest.raises(ActionContractError) as empty:
        equipment.use_item(
            "c", "use-wand-3", "character", "hero", "wand", "heal", unit_id=used["unit_id"]
        )
    assert empty.value.code == "EQUIPMENT_NOT_AVAILABLE"
    assert _revision(engine) == before_failed


def test_consumption_and_bound_transfer_preserve_physical_authority(tmp_path):
    engine, equipment = _world(tmp_path)
    potion = equipment.use_item("c", "drink-1", "character", "hero", "potion", "drink")
    assert potion["consumed"] is True
    with engine._db() as db:
        assert equipment.physical_item_balance_db(db, "c", "character", "hero", "potion") == {
            "quantity": 0.0,
            "bound_units": 0,
            "reserved_quantity": 0.0,
            "available": 0.0,
        }
    wand = equipment.use_item(
        "c", "use-before-transfer", "character", "hero", "wand", "heal"
    )
    with engine._write_db() as db:
        moved = equipment.transfer_bound_unit_db(
            db, "c", wand["unit_id"], from_owner_kind="character", from_owner_id="hero",
            to_owner_kind="npc", to_owner_id="ada",
        )
    assert (moved["charges_remaining"], moved["durability_remaining"]) == (1, 2)
    with engine._db() as db:
        stored = equipment._unit_db(db, "c", wand["unit_id"])
        assert (stored["owner_kind"], stored["owner_id"]) == ("npc", "ada")
        assert equipment.physical_item_balance_db(db, "c", "character", "hero", "wand")["quantity"] == 0
        assert equipment.physical_item_balance_db(db, "c", "npc", "ada", "wand")["quantity"] == 1


def test_combat_player_guard_and_bounded_npc_loadout(tmp_path):
    engine, equipment = _world(tmp_path)
    with pytest.raises(ActionContractError) as autonomous_player:
        equipment.equip("c", "auto-player", "character", "hero", "sword", autonomous=True)
    assert autonomous_player.value.code == "ACTION_ACTOR_MISMATCH"
    engine.start_combat(
        "c", "fight", "home",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "ada"}],
    )
    with pytest.raises(ActionContractError) as combat_change:
        equipment.equip("c", "combat-equip", "character", "hero", "sword")
    assert combat_change.value.code == "EQUIPMENT_COMBAT_ACTION_UNSUPPORTED"
    engine.end_combat("c", "fight")
    policy = equipment.configure_loadout_policy(
        "c", "ada.loadout", "ada", candidates=[{"item_id": "sword", "priority": 10}]
    )
    due = datetime.fromisoformat(policy["next_due_world_time"])
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        result = equipment.step_autonomous_db(db, "c", revision, due - timedelta(minutes=1), due)
    assert [row["actor_id"] for row in result["equipped"]] == ["ada"]
    assert equipment.snapshot("c", "character", "hero")["units"] == []
    assert equipment.snapshot("c", "npc", "ada")["units"][0]["equipped"] is True
