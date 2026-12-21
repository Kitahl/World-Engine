"""Only offer visible property and bind transfers to the active save."""
import pytest

from standalone_player import PlayerSession, _binding
from test_commission_delivery import _desktop
from test_player_shipping import _world
from test_public_player_interaction_loop import inventory, world
from world_engine.player_possessions import PlayerPossessionKernel


def _play(player, action):
    scene = player.get_state()
    option = next(o for o in scene["options"] if o["capability"] == "player.possessions.interact"
                  and o["parameters"]["action"] == action)
    bridge = PlayerSession(bridge=True)
    page = bridge.get_state(option["capability"], query=option["label"])
    assert option in page["options"]
    if action == "gift":
        from standalone_presentation import choice_details
        terms = page["option_details"][page["options"].index(option)]
        assert terms == choice_details(option)
        assert terms["cost"] == "Give away 1 from inventory and transfer ownership"
    pending = bridge.stage_turn(dict(_binding(scene), capability=option["capability"], parameters=option["parameters"]))
    receipt = player.approve(pending["proposal_id"])
    assert receipt["status"] == "completed", receipt
    assert player.approve(pending["proposal_id"]) == receipt
    return receipt["result"]


def test_real_dispatch_and_owned_status(tmp_path, monkeypatch):
    engine = _world(tmp_path / "freight.db")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    player, _ = _desktop(engine, tmp_path, monkeypatch)
    _play(player, "dispatch")
    assert _play(player, "shipment_status")["status"] == "in_transit"


@pytest.mark.parametrize("action,direction", [
    ("store", "into storage"), ("retrieve", "into inventory"), ("lend", "keep ownership"),
    ("reclaim", "from the borrower"), ("restitute", "to the owner"),
])
def test_fractional_transfer_direction(action, direction):
    from standalone_presentation import choice_details
    option = dict(label="Apples", capability="player.possessions.interact",
                  parameters=dict(action=action, qty=0.125, item_id="private-marker"))
    cost = choice_details(option)["cost"]
    assert "0.125" in cost and direction in cost and "private-marker" not in cost
    for bad in (None, True, -1, float("nan"), 1_000_001):
        option["parameters"]["qty"] = bad
        assert choice_details(option)["cost"] == "Not quoted"


@pytest.mark.parametrize("state,impact", [
    ("shared", "can take"), ("abandoned", "give up ownership"), ("lost", "remain yours"),
])
def test_review_explains_change_of_claim(state, impact):
    from standalone_presentation import choice_details
    terms = choice_details(dict(capability="player.possessions.interact",
                                label="Stored grain", parameters=dict(action="mark", state=state)))
    assert impact in terms["risk"] and "whole stack" in terms["cost"]


def test_ownership_transfer_and_hidden_stack(tmp_path, monkeypatch):
    engine = world(tmp_path)
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    player, _ = _desktop(engine, tmp_path, monkeypatch)
    result = _play(player, "gift")
    item = result["item_id"]
    assert item == "apple"
    assert inventory(engine, "character", "hero") == 4
    with engine._write_db() as db:
        db.execute("UPDATE inventories SET metadata_json=? WHERE campaign_id='c' AND owner_kind='character' "
                   "AND owner_id='hero' AND item_id=?", ('{"hidden":true}', item))
    scene = player.resume(slot["slot_id"])
    assert not any(o["parameters"].get("item_id") == item and o["parameters"].get("action") == "gift"
                   for o in scene["options"])
    with engine._db() as db:
        for target in (item, "absent"):
            with pytest.raises(KeyError, match="property unavailable"):
                PlayerPossessionKernel(engine).validate_references_db(
                    db, "c", "hero", dict(action="gift", qty=1, npc_id="local", item_id=target))
