"""Search action phrases without changing names, authorizing movement or guessing costs."""
from copy import deepcopy

import pytest

from world_engine.choice_discovery import rank_choices, request_words, _TRAVEL_PREFIXES


def route(name, pace="walk", destination="private-route"):
    return {"label": f"{pace.title()} · {name} · 60 min · toll 2 gp",
            "capability": "actor.move", "parameters": {
                "pace": pace, "destination": destination, "accepted_toll_gp": 2}}


def test_every_registered_phrase_preserves_the_original_quoted_option():
    choices = [route("North Gate", p) for p in ("walk", "run", "cautious")]
    before = deepcopy(choices)
    seen = set()
    for pace, phrases in _TRAVEL_PREFIXES.items():
        for phrase in phrases:
            assert phrase not in seen
            seen.add(phrase)
            request = f"Could I please {phrase} the North Gate?"
            assert request_words(request)[0] == pace
            expected = [o for o in choices if pace == "go" or o["parameters"]["pace"] == pace]
            matches = rank_choices(request, choices)
            assert matches == expected
            assert all(a is b for a, b in zip(matches, expected))
            assert not rank_choices(f"don't {phrase} North Gate", choices)
    assert choices == before


@pytest.mark.parametrize("query", [
    "go to Vendor Road", "go to Road Merchant", "go to Merchant Road 60",
    "go to private route", "go to Merchant Road 2", "don't go to Merchant Road",
    "go to Merchant Road and buy grain", "sprint to Merchant Road",
])
def test_cannot_substitute_an_alias_price_or_wrong_pace_for_a_destination(query):
    assert not rank_choices(query, [route("Merchant Road")])


def test_ambiguous_names_and_numbered_docks():
    options = [route("East Gate", destination="a"), route("East Gate", destination="b"),
               route("Dock 2"), route("Dock 20"), route("The Mill", "run")]
    assert rank_choices("head for east", options) == options[:2]
    assert rank_choices("head for East Gate", options) == options[:2]
    assert rank_choices("go to Dock 2", options) == [options[2]]
    assert not rank_choices("go to 2", options)
    assert rank_choices("run to the mill", options) == [options[-1]]
    assert not rank_choices("run the mill", options)
    assert not rank_choices("go to sleep", [route("Sleep")])
    assert rank_choices(options[-1]["label"], options) == [options[-1]]


def test_destinations_keep_their_own_words_and_do_not_gain_actions():
    merchant, vendor = route("Merchant Road"), route("Vendor Road")
    assert rank_choices("go to Merchant Road", [merchant, vendor]) == [merchant]
    assert rank_choices("walk to Vendor Road", [merchant, vendor]) == [vendor]
    assert rank_choices("walk to East Gate", [route("East Old Gate")]) == []


def test_typing_a_faster_pace_quotes_then_charges_once(tmp_path, monkeypatch):
    from standalone_player import PlayerSession, _binding
    from test_action_proposals import _world
    from test_commission_delivery import _desktop
    from world_engine.economy import EconomyKernel

    engine = _world(tmp_path / "toll.sqlite3")
    economy = EconomyKernel(engine)
    engine.save_location_link("c", "square", "north-gate", 1, metadata={"travel_toll_gp": 2})
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 5)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    query = "Could I jog to North Gate?"
    selection = bridge.get_state(query=query)
    option, = selection["options"]
    assert local.suggest(query) == [option]
    assert option["parameters"]["pace"] == "run"
    details, = selection["option_details"]
    assert details["time"] == "45 min" and details["cost"] == "toll 2 gp"
    command = dict(_binding(scene), player_text=query, capability="actor.move",
                   parameters=option["parameters"])
    rejected = bridge.stage_turn(command)["proposal_id"]
    assert local.reject(rejected)["status"] == "declined"
    assert local.get_state() == scene
    pending = bridge.stage_turn(command)["proposal_id"]
    assert local.get_state() == scene
    receipt = local.approve(pending)
    assert receipt["status"] == "completed" and receipt["minutes"] == 45
    assert receipt == bridge.get_receipt(pending) == local.approve(pending)
    after = local.get_state()
    assert after["location_id"] == "north-gate" and after["balances"]["gp"] == 3
    assert not bridge.get_state(query=query)["options"]
    resumed = PlayerSession().resume(scene["save_slot_id"])
    assert resumed["world_time"] == after["world_time"]
    with engine._db() as db:
        assert economy._balance_db(db, "c", "location", "north-gate", "gp") == 2
