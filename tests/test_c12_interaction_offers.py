"""Choose from what is actually published, with no fabricated action parameters."""
import json

from standalone_player import PlayerSession, _binding
from test_commission_delivery import _desktop
from test_public_crime_reporting import _world as crime_world
from test_public_player_object_interactions import _world as object_world, _inventory
from world_engine.action_proposals import propose_actions
from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine


def _choose(engine, local, text, action):
    bridge = PlayerSession(bridge=True)
    page = bridge.get_state("player.interact", query=text)
    choice, = page["options"]
    assert choice["parameters"]["action"] == action
    assert choice in local.suggest(text)
    result = propose_actions(engine, "c", "hero", text, capability_id="player.interact")
    assert [option["parameters"] for option in result["candidates"]] == [choice["parameters"]]
    pending = bridge.stage_turn(dict(_binding(page), capability=choice["capability"],
                                     parameters=choice["parameters"], player_text=text))
    assert local.get_state()["expected_revision"] == page["expected_revision"]
    receipt = local.approve(pending["proposal_id"])
    assert receipt["status"] == "completed", receipt
    assert bridge.get_receipt(pending["proposal_id"]) == receipt
    assert receipt["minutes"] == choice["duration_minutes"]
    return receipt


def test_real_object_choices_follow_world_state_and_player_direction(tmp_path, monkeypatch):
    _, engine, path = object_world(tmp_path, monkeypatch)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert all(marker not in json.dumps(scene) for marker in ("hidden_crate", "far_crate", "private_author_note"))
    assert not local.suggest("do not open crate")
    for text, action in (("look at the crate", "inspect"), ("open crate", "open"),
                         ("shut the crate", "close"), ("activate crate", "activate"),
                         ("push crate north", "push"), ("pull crate west", "pull"),
                         ("carry crate", "carry")):
        _choose(engine, local, text, action)
    assert not local.suggest("carry crate")
    assert _inventory(engine, "character", "hero", "apple") == 1
    _choose(engine, local, "place apple on crate", "place")
    reopened = WorldEngine(path)
    assert _inventory(reopened, "character", "hero", "apple") == 0
    assert _inventory(reopened, "location", "town", "apple") == 1
    with reopened._db() as db:
        row = db.execute("SELECT x,y,state_json FROM scene_features WHERE id='crate'").fetchone()
        assert (row["x"], row["y"]) == (0, 1)
        spec = json.loads(row["state_json"])["player_object"]
        assert spec["activated"] and not spec["is_open"]


def test_witness_report_unlocks_investigation_and_a_single_bounty(tmp_path, monkeypatch):
    engine = crime_world(tmp_path)
    local, _ = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    assert not bridge.get_state(query="claim bounty for theft")["options"]
    _choose(engine, local, "report theft", "report_crime")
    _choose(engine, local, "investigate theft", "investigate_crime")
    page = bridge.get_state(query="claim bounty for theft")
    assert page["option_details"][0]["cost"] == "Receive 10 gp if the claim succeeds"
    assert "bounty_gp" not in page["options"][0]["parameters"]
    _choose(engine, local, "claim bounty for theft", "claim_bounty")
    assert not bridge.get_state(query="claim bounty for theft")["options"]
    with engine._db() as db:
        assert [EconomyKernel(engine)._balance_db(db, "c", *owner, "gp")
                for owner in (("character", "hero"), ("location", "town"))] == [10, 10]


def test_late_and_ambiguous_targets_and_transferable_goods(tmp_path, monkeypatch):
    engine = crime_world(tmp_path)
    for i in range(51):
        engine.upsert_npc("c", f"local{i}", f"Person {i}", location="town")
    for key in ("visitor", "wanderer"):
        engine.upsert_npc("c", key, "Mira", location="town")
    engine.upsert_npc("c", "z", "Zora", location="town")
    engine.save_item_def("c", "apple", "Apple")
    engine.set_inventory_item("c", "character", "hero", "apple", 1)
    local, _ = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    page = bridge.get_state(query="pickpocket Mira")
    assert page["selection"]["total"] == 2 and "Ask which" in page["selection"]["next_step"]
    assert len({o["label"] for o in page["options"]}) == 2 and local.pending() == []
    assert not bridge.get_state(query="give two apples to Zora")["options"]
    _choose(engine, local, "give an apple to Zora", "gift")
    assert _inventory(engine, "npc", "z", "apple") == 1
    assert not bridge.get_state(query="gift apple to Zora")["options"]
    _choose(engine, local, "slip past Zora", "sneak")
