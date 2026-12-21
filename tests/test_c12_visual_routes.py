"""Check cue construction and delivery without generating or recording any artwork."""
import json

from standalone_player import PlayerSession, _binding
from test_c1_legacy_paths import _complete
from test_commission_delivery import _desktop
from test_equipment_kernel import _world
from test_public_player_object_interactions import _world as crate_world


def test_current_scene_brief_through_desktop_approval(tmp_path, monkeypatch):
    engine, gear = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    gear.equip("c", "equip", "character", "hero", "sword")
    engine.save_item_def("c", "secret", "Canary", metadata={"hidden": True})
    engine.set_inventory_item("c", "character", "hero", "secret", 1, metadata={"equipped": True})
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    offer, = bridge.get_state(query="scene picture")["options"]
    assert offer in local.suggest("scene picture")
    pending = bridge.stage_turn(dict(_binding(scene), capability=offer["capability"],
                                     parameters=offer["parameters"]))
    receipt = local.approve(pending["proposal_id"])
    assert receipt == bridge.get_receipt(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 0
    result = receipt["result"]
    assert result["equipped"] == ["Sword"] and result["weather"]
    assert all(word in result["illustration_brief"] for word in ("Home", "Sword", result["weather"]))
    assert not {"prompt", "visual_context", "image_ref"}.intersection(result)
    assert "Canary" not in json.dumps(receipt)


def test_visual_triggers_hide_scene_features_and_stacks(tmp_path, monkeypatch):
    _, engine, _ = crate_world(tmp_path, monkeypatch)
    engine.upsert_npc("c", "visitor", "Visitor", location="town", importance="major")
    engine.save_item_def("c", "canary", "Canary")
    engine.set_inventory_item("c", "character", "hero", "canary", 1,
                              metadata={"hidden": True, "equipped": True})
    for trigger, params in (
        ("new_location", {"location_id": "town"}),
        ("event_choice", {"choice_options": ["Stay", "Leave"]}),
        ("character_reference", {"entity_id": "hero"}),
        ("npc_reference", {"entity_id": "visitor"}),
    ):
        cue, = _complete(engine, trigger, ("visual.cue", dict(trigger_type=trigger, **params)))
        assert cue["trigger_type"] == trigger and cue["location_id"] == "town"
        assert cue["should_generate"] and cue["prompt"]
        assert not any(word in json.dumps(cue).lower() for word in ("hidden_crate", "canary", "private_author_note"))
    engine.start_combat("c", "fight", "town", [
        {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "visitor"}])
    battle, = _complete(engine, "battle", ("visual.cue", {"trigger_type": "battle_start", "combat_id": "fight"}))
    assert battle["combat_id"] == "fight" and "Visitor" in battle["prompt"]
    assert "canary" not in json.dumps(battle).lower()
