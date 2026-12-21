from test_business_routes import _supply_world, AGREEMENT
from test_desktop_civic_and_hiring import session, approve


def test_desktop_supply_toggle(tmp_path, monkeypatch):
    engine, _, _ = _supply_world(tmp_path / "supply.sqlite3")
    player = session(engine, tmp_path, monkeypatch)
    for enabled in (True, False):
        receipt = approve(player, "player.business.interact", action="set_supply_agreement",
                          agreement_id=AGREEMENT, enabled=enabled)
        assert receipt["result"]["agreement"]["enabled"] is enabled
        assert any("reorder" in line for line in player.get_state()["production"])


def test_desktop_animal_not_a_person(tmp_path, monkeypatch):
    from test_player_wilderness import _engine
    engine = _engine(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.upsert_npc("c", "buck", "Buck", location="woods", stats={"animal_husbandry": {
        "species": "goat", "sex": "male", "feed_item_id": "berries", "trainable": True,
        "gestation_days": 1, "maturity_days": 30,
    }})
    engine.save_ownership("c", "animal", "buck", "character", "hero")
    engine.set_inventory_item("c", "character", "hero", "berries", 1)
    player = session(engine, tmp_path, monkeypatch)
    assert not any(p["id"] == "buck" for p in player.get_state()["people"])
    assert not any(o["capability"] == "npc.dialogue.context" for o in player.get_state()["options"])
    before = engine.get_campaign("c")
    denied = engine.resolve_turn("c", actor_kind="character", actor_id="hero", mode="execute",
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="no-animal-dialogue",
        intents=[{"capability": "npc.dialogue.context", "parameters": {"npc_id": "buck", "topic": "general"}}])
    assert denied["status"] != "completed" and engine.get_campaign("c") == before
    approve(player, "player.wilderness.interact", action="feed_animal", npc_id="buck")
    assert any("Buck · fed" in line for line in player.get_state()["production"])
