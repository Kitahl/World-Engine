"""An opt-in favor must be completable using the desktop's own offers."""

from standalone_player import PlayerSession, _binding
from standalone_presentation import receipt_text
from test_c3_starts import _actions, _choose
from test_spatial_setup_recovery import profile


def test_desktop_earns_generated_favor_by_delivering_the_requested_item(profile):
    player = PlayerSession()
    state = player.new_game("Harbor", "", "Courier", setup={
        "seed": "institution-favor-witness", "namespace": "favorqa",
        "enable_institution_favor": True,
        "config": dict(location_count=3, faction_count=2, npcs_per_faction=2, resource_count=1, quest_count=1),
    })
    for _ in range(7):
        if _actions(state, "accept_mission"):
            break
        wait, = player.suggest("wait 1 day")
        assert _choose(player, state, wait)["status"] == "completed"
        state = player.get_state()
    offer, = _actions(state, "accept_mission")
    accepted = _choose(player, state, offer)
    assert accepted["status"] == "completed"
    objective, = accepted["result"]["mission"]["objectives"]
    assert objective.startswith("Give 1 "), objective
    assert objective in offer["label"]
    assert objective in receipt_text(accepted)
    state = player.get_state()
    order, = [option for option in _actions(state, "buy")
              if objective.startswith("Give " + option["label"].split(" · ")[0][4:] + " to ")]
    assert _choose(player, state, order)["status"] == "completed"
    before = player.get_state()
    bridge = PlayerSession(bridge=True)
    give, = bridge.get_state("player.interact", query=objective.rstrip("."))["options"]
    assert give in before["options"] and give["label"] + "." == objective
    proposal = bridge.stage_turn(dict(_binding(before), capability=give["capability"],
                                       parameters=give["parameters"], player_text=objective))
    assert player.get_state()["balances"] == before["balances"]
    receipt = player.approve(proposal["proposal_id"])
    assert receipt["status"] == "completed"
    assert player.approve(proposal["proposal_id"]) == receipt
    reopened = PlayerSession().resume(state["save_slot_id"])
    assert reopened["balances"]["gp"] == before["balances"]["gp"] + 10
    assert not _actions(reopened, "accept_mission")
    assert not bridge.get_state("player.interact", query=objective.rstrip("."))["options"]
