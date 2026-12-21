"""Deferred focused coverage for explicit same-ledger inventory constraints."""

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.item_constraints import ItemConstraintError, validate_inventory_quantity_db
from world_engine.item_policies import ItemPolicyKernel, prepare_item_policy_schema_db


START = datetime(2020, 1, 1, tzinfo=timezone.utc)
PROFILE = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"hands": 2},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["consumable"]},
}


def _world(tmp_path):
    engine = WorldEngine(tmp_path / "constraints.sqlite3")
    engine.ensure_campaign("c", "Constraints", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=5, max_hp=5)
    with engine._write_db() as db:
        prepare_item_policy_schema_db(db)
    return engine


def test_explicit_unit_increment_rejects_off_step_quantity_without_defaulting_legacy_items(tmp_path):
    engine = _world(tmp_path)
    engine.save_item_def("c", "ration", "Ration", metadata={"unit_increment": 0.1, "mass_kg": 0.2})
    engine.save_item_def("c", "legacy", "Legacy", metadata={})
    with engine._write_db() as db:
        accepted = validate_inventory_quantity_db(engine, db, "c", "character", "hero", "ration", 0.1 + 0.2)
        legacy = validate_inventory_quantity_db(engine, db, "c", "character", "hero", "legacy", 0.25)
        with pytest.raises(ItemConstraintError, match="unit_increment") as error:
            validate_inventory_quantity_db(engine, db, "c", "character", "hero", "ration", 1.25)

    assert accepted["quantity"] == 0.3
    assert legacy["unit_increment"] is None
    assert error.value.code == "ITEM_CONSTRAINT_UNIT_INCREMENT"


def test_explicit_capacity_counts_other_canonical_stock_and_never_assumes_unknown_weight(tmp_path):
    engine = _world(tmp_path)
    engine.save_item_def("c", "stone", "Stone", metadata={"mass_kg": 1.0})
    engine.save_item_def("c", "mystery", "Mystery", metadata={})
    engine.set_inventory_item("c", "character", "hero", "stone", 1)
    kernel = ItemPolicyKernel(engine)
    kernel.configure_actor_profile("c", "character", "hero", **PROFILE, carrying_capacity_kg=2.0)
    with engine._write_db() as db:
        accepted = validate_inventory_quantity_db(engine, db, "c", "character", "hero", "stone", 2)
        with pytest.raises(ItemConstraintError, match="capacity exceeded") as capacity_error:
            validate_inventory_quantity_db(engine, db, "c", "character", "hero", "stone", 3)
        db.execute("INSERT INTO inventories(campaign_id,owner_kind,owner_id,item_id,qty,metadata_json,updated_at) VALUES('c','character','hero','mystery',1,'{}',?)", (engine._now(),))
        with pytest.raises(ItemConstraintError, match="cannot assess") as unknown_error:
            validate_inventory_quantity_db(engine, db, "c", "character", "hero", "stone", 2)
        shedding = validate_inventory_quantity_db(engine, db, "c", "character", "hero", "stone", 0)

    assert accepted["carried_mass_kg"] == 2.0
    assert capacity_error.value.code == "ITEM_CONSTRAINT_CARRYING_CAPACITY"
    assert unknown_error.value.code == "ITEM_CONSTRAINT_WEIGHT_UNKNOWN"
    assert shedding["carried_mass_kg"] is None
