"""Actual image cue and cache, with no image generation or external service."""

from test_equipment_kernel import _world


def test_scene_and_event_cues_omit_private_people_and_stowed_npc_goods(tmp_path):
    engine, _ = _world(tmp_path)
    engine.upsert_npc("c", "hidden-canary", "Hidden Canary", location="home", stats={"hidden": True})
    engine.save_item_def("c", "private-canary", "Private Canary")
    engine.set_inventory_item("c", "npc", "ada", "private-canary", 1)
    for trigger in ("scene_start", "new_location", "event_choice"):
        cue = engine.build_image_cue("c", trigger_type=trigger, location_id="home", scene_key="test")
        assert "Ada" in cue["prompt"]
        assert "canary" not in str(cue).lower()


def test_scene_art_tracks_equipment_weather_and_location(tmp_path):
    engine, equipment = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")

    def cue(location="home"):
        before = engine.get_campaign("c")
        result = engine.build_image_cue("c", trigger_type="new_location", scene_key="arrival",
                                        location_id=location)
        assert engine.get_campaign("c") == before
        return result

    def record(result):
        engine.record_image_generation("c", "new_location", result["scene_key"],
                                       location_id=result["location_id"], title=result["title"],
                                       prompt=result["prompt"], visual_context=result["visual_context"])

    first = cue()
    assert "Sword (equipped)" not in first["prompt"]
    record(first)
    assert not cue()["should_generate"]
    unit = equipment.equip("c", "equip", "character", "hero", "sword")
    armed = cue()
    assert armed["should_generate"] and "Hero:" in armed["prompt"]
    assert "Sword (equipped)" in armed["prompt"]
    assert "Ada: Sword (equipped)" not in armed["prompt"]
    assert armed["scene_key"] != first["scene_key"]
    record(armed)
    assert not cue()["should_generate"]
    engine.world_systems_dispatch("set_climate", "c", {
        "scope_type": "location", "scope_id": "home", "climate": "temperate", "season": "summer",
        "weather_weights": {"snow": 1.0}, "state": {"auto_weather": True},
    })
    engine.advance_world("c", 360, "reach the local weather update at dawn")
    snow = cue()
    assert "Weather: snow." in snow["prompt"] and "Sword (equipped)" in snow["prompt"]
    assert snow["scene_key"] != armed["scene_key"]
    equipment.unequip("c", "remove", "character", "hero", unit["unit_id"])
    unarmed = cue()
    assert "Sword (equipped)" not in unarmed["prompt"]
    assert unarmed["scene_key"] != snow["scene_key"]
    engine.upsert_location("c", "bay", "South Bay")
    engine.move_actor("c", "character", "hero", "bay", reason="travel")
    arrival = cue("bay")
    assert "Location: South Bay" in arrival["prompt"] and "Ada" not in arrival["prompt"]
    assert arrival["visual_context"]["location_id"] == "bay"
    assert arrival["scene_key"] != unarmed["scene_key"]
