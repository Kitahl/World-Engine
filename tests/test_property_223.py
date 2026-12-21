"""Canonical property, title and durability over real isolated turns."""

from world_engine import WorldEngine
from world_engine.player_interactions import PlayerInteractionKernel
from test_player_storage_ownership import _world, _turn
from test_public_player_interaction_loop import world, act, inventory


def done(turn):
    assert turn["status"] == "completed", turn.get("steps")
    return turn["steps"][0]["result"]


def test_lending_partial_recovery_conserves_title_and_stock(tmp_path):
    e = world(tmp_path)
    item = dict(npc_id="local", item_id="apple", qty=2)
    assert _turn(e, "hero", "lend", "not-accepted", **item)["status"] != "completed"
    e.upsert_npc("c", "local", "Local", location="town", stats={"property_borrow_items": ["apple"]})
    result = done(_turn(e, "hero", "lend", "loan", **item))
    assert result["state"] == "borrowed"
    assert inventory(e, "character", "hero") == 3 and inventory(e, "npc", "local") == 2
    e = WorldEngine(e.db_path)
    assert _turn(e, "hero", "lend", "loan", **item)["idempotent_replay"]
    done(_turn(e, "hero", "reclaim", "first", **dict(item, qty=1)))
    status = done(_turn(e, "hero", "status", "partial"))
    assert status["held_portions"] == [dict(item, qty=1, state="borrowed")]
    assert _turn(e, "hero", "reclaim", "overdraw", **item)["status"] != "completed"
    done(_turn(e, "hero", "reclaim", "rest", **dict(item, qty=1)))
    assert inventory(e, "character", "hero") == 5 and inventory(e, "npc", "local") == 0


def test_stolen_quantity_is_not_owned_or_giftable(tmp_path, monkeypatch):
    e = world(tmp_path)
    e.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    e.set_inventory_item("c", "npc", "local", "apple", 1)
    monkeypatch.setattr(PlayerInteractionKernel, "_opposed_stealth_db", lambda *a, **kw: ({"total": 30}, False))
    assert done(act(e, {"action": "pickpocket", "npc_id": "local"}, "take"))["success"]
    e = WorldEngine(e.db_path)
    item = dict(npc_id="local", item_id="apple", qty=1)
    status = done(_turn(e, "hero", "status", "check"))
    assert status["held_portions"] == [dict(item, state="stolen")]
    done(_turn(e, "hero", "gift", "owned", **dict(item, qty=5)))
    before = e.get_campaign("c")["world_time"]
    assert _turn(e, "hero", "gift", "tainted", **item)["status"] != "completed"
    assert e.get_campaign("c")["world_time"] == before and inventory(e, "character", "hero") == 1
    done(_turn(e, "hero", "restitute", "restore", **item))
    assert inventory(e, "character", "hero") == 0 and inventory(e, "npc", "local") == 6
    assert done(_turn(e, "hero", "status", "clean"))["held_portions"] == []


def test_shared_retrieval_keeps_remaining_title(tmp_path):
    e, slot = _world(tmp_path)
    item = dict(storage_id="store", item_id="grain")
    done(_turn(e, "hero", "store", "put", qty=2, **item))
    done(_turn(e, "hero", "mark", "share", state="shared", **item))
    e.bind_save_slot_character(slot, "other")
    e = WorldEngine(e.db_path)
    status = done(_turn(e, "other", "options", "see"))
    assert status["storages"][0]["items"][0]["state"] == "shared"
    assert _turn(e, "other", "mark", "deny", state="abandoned", **item)["status"] != "completed"
    done(_turn(e, "other", "retrieve", "take", qty=1, **item))
    assert inventory(e, "character", "other") == 5 and inventory(e, "location", "store") == 1


def test_locker_spoilage_at_deadline_replay_and_reopen(tmp_path):
    e, _ = _world(tmp_path)
    e.save_item_def("c", "grain", "Grain", metadata={"storage_life_minutes": 3})
    item = dict(storage_id="store", item_id="grain", qty=1)
    first = done(_turn(e, "hero", "store", "put", **item))
    more = done(_turn(e, "hero", "store", "top-up", **item))
    assert first["expires_world_time"] == more["expires_world_time"]
    assert inventory(e, "location", "store") == 2
    e = WorldEngine(e.db_path)
    e.advance_world("c", 1, "Expiry")
    assert _turn(e, "hero", "store", "put", **item)["idempotent_replay"]
    assert _turn(e, "hero", "retrieve", "empty", **item)["status"] != "completed"
    assert inventory(e, "location", "store") == 0 and inventory(e, "character", "hero") == 2
    with e._db() as db:
        lost, = db.execute("SELECT terms_json FROM player_possession_provenance WHERE state='spoiled'")
        assert e._loads(lost[0])["qty"] == 2


def test_equipment_condition_and_broken_use_refusal(tmp_path):
    from test_player_equipment_lifecycle import _world as equip_world, _turn as turn, _equipment_turn
    e = equip_world(tmp_path)
    done(turn(e, "economy.interact", dict(action="buy", market_id="market", item_id="device", qty=1), "buy"))
    unit = done(_equipment_turn(e, dict(action="equip", item_id="device"), "equip"))["unit_id"]
    use = dict(action="use", item_id="device", unit_id=unit, use_action="activate")
    for state in ("worn", "broken"):
        done(_equipment_turn(e, use, state))
        e = WorldEngine(e.db_path)
        observed = done(_turn(e, "hero", "status", "see-" + state))
        assert observed["equipment_condition"][0]["state"] == state
    assert _equipment_turn(e, use, "unavailable")["status"] != "completed"
