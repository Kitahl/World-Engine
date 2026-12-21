"""Presentation must report only the obligations the player can actually see."""
import json

import pytest

from standalone_player import PlayerSession, _binding
from standalone_presentation import choice_details, receipt_text
from test_commission_delivery import _desktop
from test_public_registered_justice import _world, _trusted_dispatch


@pytest.mark.parametrize("sentence,quote", [
    ({"kind": "detention", "hours": 2}, "Detention for 2 hours"),
    ({"kind": "restitution", "amount": 3.5}, "Pay 3.5 gp in restitution"),
])
def test_sentence_published_separately_from_request(tmp_path, monkeypatch, sentence, quote):
    _, engine = _world(tmp_path, monkeypatch)
    _trusted_dispatch(engine, "adjudicate", "court", case_id="hero-case", disposition=sentence)
    local, _ = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    cap = "player.justice.interact"
    before = engine.get_campaign("c")
    state = bridge.get_state(cap, query="comply")
    choice, = state["options"]
    details, = state["option_details"]
    assert details == choice_details(choice)
    assert details["cost"] == quote and details["time"] == "5 min"
    assert "other-case" not in json.dumps(state)
    assert choice["parameters"] == {"case_id": "hero-case", "action": "comply"}
    pending = bridge.stage_turn(dict(_binding(state), capability=cap, parameters=choice["parameters"]))
    assert engine.get_campaign("c") == before
    if sentence["kind"] == "detention":
        receipt = local.approve(pending["proposal_id"])
        assert receipt["status"] == "completed" and receipt["minutes"] == 5
        assert receipt["result"]["case_status"] == "closed"


@pytest.mark.parametrize("result,expected", [
    ({"cancelled": True}, "Attempt interrupted"), ({"quality": "scrap"}, "Attempt failed"),
    ({"quality": "fine"}, "Turn completed"), ({"cancelled": False}, "Turn completed"),
])
def test_committed_turn_and_goal_success_are_distinct(result, expected):
    text = receipt_text({"status": "completed", "result": result})
    assert text.startswith(expected)
    assert receipt_text({"status": "pending", "result": result}).startswith("Proposal awaiting")
