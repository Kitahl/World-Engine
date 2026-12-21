"""A presentation limit cannot decide which public choice is legal."""
import json

from standalone_player import PlayerSession, _binding
from test_action_proposals import _world as street
from test_commission_delivery import _desktop
from test_player_knowledge import _world as village, CANONICAL_CANARY, FOREIGN_BELIEF
from world_engine.economy import EconomyKernel
from world_engine.player_survival import PlayerSurvivalKernel
from world_engine.turn_router import TurnRouter


def test_late_owned_good_usable_but_private_inventory_absent(tmp_path, monkeypatch):
    engine = street(tmp_path / "stock.sqlite3")
    PlayerSurvivalKernel(engine).configure("c", "hero")
    for i in range(66):
        key = f"owned-{i}"
        name = "Zebra fruit" if i == 65 else f"Accessory {i}"
        metadata = {"survival": {"nutrition": 2}} if i == 65 else {}
        if i == 0:
            metadata = {"hidden": True, "survival": {"nutrition": 1}}
        engine.save_item_def("c", key, name, metadata=metadata)
        engine.set_inventory_item("c", "character", "hero", key, 2)
    engine.save_item_def("c", "private-stack", "Another secret")
    engine.set_inventory_item("c", "character", "hero", "private-stack", 1, metadata={"hidden": True})
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert "Accessory 0" not in json.dumps(scene)
    assert "Another secret" not in json.dumps(scene)
    assert scene["inventory_truncated"] and "Zebra fruit" not in str(scene["inventory"])
    bridge = PlayerSession(bridge=True)
    offer, = bridge.get_state(query="consume zebra fruit")["options"]
    assert offer in local.suggest("consume zebra fruit")
    result = local.play_local(dict(_binding(scene), capability=offer["capability"], parameters=offer["parameters"]))
    assert result["status"] == "completed"
    with engine._db() as db:
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "character", "hero", "owned-65") == 1


def test_late_statement_and_recipient_with_bounded_bridge_response(tmp_path, monkeypatch):
    engine = village(tmp_path)
    for i in range(8):
        engine.upsert_npc("c", f"visitor-{i}", f"Visitor {i}", location="square", hp=5, max_hp=5)
    engine.upsert_npc("c", "zora", "Zora", location="square", hp=5, max_hp=5)
    router = TurnRouter(engine)
    for i in range(26):
        fid = f"note.{i}"
        router.assert_fact("c", "location:bridge", "notice", "PRIVATE-SOURCE", fact_id=fid)
        router.set_belief("c", "character:hero", fid, belief_value="A public notice", confidence=.8)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    first = bridge.get_state()
    assert len(first["options"]) <= 16 and first["selection"]["next_offset"]
    page = bridge.get_state(query="tell Zora", page_size=16)
    assert page["selection"]["total"] == 27
    last = bridge.get_state(query="tell Zora", offset=page["selection"]["next_offset"], page_size=16)
    assert last["selection"]["next_offset"] is None
    choices = page["options"] + last["options"]
    assert len({c["parameters"]["fact_id"] for c in choices}) == 27
    assert all(c["parameters"]["npc_id"] == "zora" for c in choices)
    for marker in ("PRIVATE-SOURCE", CANONICAL_CANARY, FOREIGN_BELIEF, "HIDDEN-NPC-CANARY"):
        assert marker not in json.dumps([scene, page, last])
    option = choices[-1]
    assert option in local.suggest("tell Zora")
    assert local.refresh() == scene
    receipt = local.play_local(dict(_binding(scene), capability=option["capability"], parameters=option["parameters"]))
    assert receipt["status"] == "completed" and receipt["minutes"] == 5


def test_market_search_independent_of_quote_preview_size(tmp_path, monkeypatch):
    engine = street(tmp_path / "market.sqlite3")
    eco = EconomyKernel(engine)
    for i, name in enumerate(("Apple", "Pear", "Zest")):
        key = f"fruit-{i}"
        engine.save_item_def("c", key, name, base_price=1)
        eco.set_market_item("c", "open-stall", key)
        engine.set_inventory_item("c", "npc", "merchant", key, 2)
    preview = eco.public_snapshot("c", market_id="open-stall", quote_limit=1)
    assert preview["quotes_truncated"] and "Zest" not in str(preview)
    with engine._db() as db:
        quotes = list(eco.iter_local_quotes_db(db, "c", "square"))
    assert any(q["name"] == "Zest" for _, q in quotes)
    local, _ = _desktop(engine, tmp_path, monkeypatch)
    assert any(c["parameters"].get("item_id") == "fruit-2" for c in local.suggest("buy zest"))
