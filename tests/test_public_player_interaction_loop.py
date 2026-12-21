"""Public-turn integration, not just direct new-provider unit tests."""
from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError


def world(tmp_path):
    engine = WorldEngine(tmp_path / "public-loop.sqlite3")
    engine.ensure_campaign("c", "QA", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_npc("c", "local", "Local", location="town")
    engine.upsert_npc("c", "remote", "Remote", location="far")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "apple", "Apple", base_price=1)
    engine.set_inventory_item("c", "character", "hero", "apple", 5)
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    return engine


def act(engine, parameters, key, mode="execute"):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        intents=[{"capability": "player.interact", "parameters": parameters}],
        enforce_pbem=True, idempotency_key=key,
    )


def inventory(engine, kind, owner):
    return sum(row["qty"] for row in engine.get_inventory_items("c", kind, owner))


def test_public_gift_is_real_conserved_once_and_one_minute(tmp_path):
    engine = world(tmp_path)
    before = engine.get_campaign("c")
    params = {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1.0}
    result = act(engine, params, "gift")
    assert result["status"] == "completed", result
    assert inventory(engine, "character", "hero") == 4
    assert inventory(engine, "npc", "local") == 1
    after = engine.get_campaign("c")
    assert (datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"])).total_seconds() == 60
    replay = act(engine, params, "gift")
    assert replay["idempotent_replay"]
    assert inventory(engine, "character", "hero") == 4
    assert inventory(engine, "npc", "local") == 1
    assert engine.get_campaign("c") == after


@pytest.mark.parametrize("action", ["gift", "sneak", "pickpocket"])
def test_plan_does_not_roll_transfer_or_advance(tmp_path, action):
    engine = world(tmp_path)
    params = {"action": action, "npc_id": "local"}
    if action == "gift":
        params.update(item_id="apple", qty=1.0)
    before = engine.get_campaign("c")
    rng = engine.rng.getstate()
    result = act(engine, params, f"plan-{action}", "plan")
    assert result["status"] == "planned"
    assert engine.get_campaign("c") == before
    assert engine.rng.getstate() == rng
    assert inventory(engine, "character", "hero") == 5
    assert inventory(engine, "npc", "local") == 0


@pytest.mark.parametrize("target", ["remote", "missing"])
def test_inaccessible_targets_fail_before_mechanics(tmp_path, target):
    engine = world(tmp_path)
    before = engine.get_campaign("c")
    rng = engine.rng.getstate()
    result = act(engine, {"action": "pickpocket", "npc_id": target}, target)
    assert result["steps"][0]["error"]["stage"] == "availability"
    assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_campaign("c") == before
    assert engine.rng.getstate() == rng


def test_options_read_and_rejected_gift_preserve_state(tmp_path):
    engine = world(tmp_path)
    before = engine.get_campaign("c")
    options = act(engine, {"action": "options"}, "options")
    assert options["status"] == "completed"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    result = act(engine, {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 6.0}, "too-many")
    assert result["steps"][0]["error"]["stage"] == "feasibility"
    assert inventory(engine, "character", "hero") == 5
    assert inventory(engine, "npc", "local") == 0
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    with pytest.raises(ActionContractError) as caught:
        act(engine, {"action": "pickpocket", "npc_id": "local", "dc": 0}, "forged-dc")
    assert caught.value.stage == "schema"
