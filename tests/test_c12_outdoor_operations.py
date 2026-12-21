"""Verify outdoor operation receipts against isolated saved world state."""

from datetime import datetime, timedelta

import pytest

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine


def _step_result(turn):
    assert turn["status"] == "completed", turn
    assert turn["authoritative"] and turn["public_boundary_enforced"]
    [step] = turn["steps"]
    assert step["status"] == "completed", step
    return step["result"]


def _elapsed(engine, before):
    after = engine.get_campaign("c")["world_time"]
    return datetime.fromisoformat(after) - datetime.fromisoformat(before)


@pytest.mark.parametrize("action,item_id", [
    ("hunt", "game_stock"), ("fish", "river_stock"), ("trap", "snare_stock"),
])
def test_public_wilderness_receipt_keeps_one_hour_and_one_transfer_after_reopen(tmp_path, action, item_id):
    engine = _engine(tmp_path)
    engine.save_item_def("c", item_id, item_id, tags=["resource", "food"])
    engine.save_resource_node(
        "c", "method_node", "woods", item_id, qty=1, qty_max=1, regen_per_day=0,
        metadata={"wilderness_observable": True, "wilderness_methods": [action]},
    )
    observed = _step_result(_turn(engine, {"action": "observe"}, "outdoor-observe"))
    discovery = next(row for row in observed["discoveries"] if row["target_id"] == "method_node")
    assert discovery["methods"] == [action]
    choice = {"action": action, "discovery_id": discovery["discovery_id"], "qty": discovery["available_qty"]}
    before = engine.get_campaign("c")["world_time"]

    result = _step_result(_turn(engine, choice, "outdoor-harvest"))
    assert (result["method"], result["item_id"], result["qty"], result["remaining_qty"]) == (action, item_id, 1, 0)
    assert result["duration_minutes"] == 60
    assert _elapsed(engine, before) == timedelta(hours=1)

    reopened = WorldEngine(engine.db_path)
    saved = reopened.get_campaign("c")
    replay = _turn(reopened, choice, "outdoor-harvest")
    assert replay["idempotent_replay"] is True
    assert _step_result(replay) == result
    assert reopened.get_campaign("c") == saved
    assert {row["item_id"]: row["qty"] for row in reopened.get_inventory_items("c", "character", "hero")} == {item_id: 1}
    with reopened._db() as db:
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='method_node'").fetchone()[0] == 0
    assert sum(event["event_type"] == "player_harvest" for event in reopened.recent_events("c", 50)) == 1


def _environment_turn(engine, key, parameters):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"intent_id": key, "capability": "environment.interact", "parameters": parameters}],
    )


def _environment_state(engine, target_key):
    snapshot = engine.environment_dispatch("snapshot", "c", {"location_id": "woods"})
    target = next(row for row in snapshot["targets"] if row["target_key"] == target_key)
    fire = next((row["intensity"] for row in snapshot["effects"]
                 if row["target_key"] == target_key and row["effect_type"] == "fire"), 0)
    return fire, target["properties"].get("wetness", 0)


@pytest.mark.parametrize("action,tool,extra", [
    ("extinguish", "blanket", {"method": "smother"}), ("douse", "water_bucket", {}),
])
def test_public_environment_uses_owned_items_and_persists_the_effect(tmp_path, action, tool, extra):
    engine = _engine(tmp_path)
    engine.world_systems_dispatch("save_map", "c", {
        "map_id": "camp_map", "name": "Camp", "scope_type": "location", "scope_id": "woods",
        "bounds": {"min_x": 0, "max_x": 0, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0},
    })
    engine.world_systems_dispatch("save_tile", "c", {
        "map_id": "camp_map", "x": 0, "y": 0, "z": 0, "terrain": "dry hay",
        "walkable": True, "terrain_hp": 25,
    })
    for item in ("torch", tool):
        engine.save_item_def("c", item, item, tags=["tool"])
        engine.set_inventory_item("c", "character", "hero", item, 1)

    target = {"type": "tile", "map_id": "camp_map", "x": 0, "y": 0, "z": 0}
    start = engine.get_campaign("c")["world_time"]
    ignition = _step_result(_environment_turn(engine, "ignite-camp", {
        "action": "ignite", "target": target, "source": {"type": "item", "item_id": "torch"},
    }))
    assert ignition["success"] is True
    assert _elapsed(engine, start) == timedelta(minutes=10)
    target_key = ignition["target_key"]
    fire_before, wet_before = _environment_state(engine, target_key)
    assert fire_before > 0

    suppress = {"action": action, "target": target, "source": {"type": "item", "item_id": tool}, **extra}
    changed = _step_result(_environment_turn(engine, "suppress-camp", suppress))
    assert changed["success"] is True and changed["target_key"] == target_key
    fire_after, wet_after = _environment_state(engine, target_key)
    assert fire_after < fire_before
    if action == "douse":
        assert wet_after > wet_before
    else:
        assert wet_after == wet_before
    assert _elapsed(engine, start) == timedelta(minutes=20)

    reopened = WorldEngine(engine.db_path)
    replay = _environment_turn(reopened, "suppress-camp", suppress)
    assert replay["idempotent_replay"] is True
    assert _step_result(replay) == changed
    assert _environment_state(reopened, target_key) == (fire_after, wet_after)
    assert _elapsed(reopened, start) == timedelta(minutes=20)
    events = [event["event_type"] for event in reopened.recent_events("c", 50)]
    assert events.count("environment_ignited") == events.count("environment_extinguished") == 1
