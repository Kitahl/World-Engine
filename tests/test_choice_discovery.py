import copy

import pytest

from world_engine.choice_discovery import rank_choices


def choice(label, cap="actor.move", **params):
    return dict(label=label, capability=cap, parameters=params)


def test_exact_unicode_and_boundaries():
    items = [choice("Running"), choice("Inn"), choice("INN")]
    assert rank_choices("Inn", items) == [items[1], items[2]]
    assert rank_choices("ｉｎｎ", items) == items[1:]
    assert rank_choices("inn", items[:1]) == []
    cafe = choice("Talk to Café")
    assert rank_choices("speak cafe\u0301", [cafe]) == [cafe]


@pytest.mark.parametrize("text,label", [
    ("board the bus", "Transit to Harbor"),
    ("scout", "Observe surroundings"),
    ("ride a horse", "Mount toward Road"),
    ("ask for directions", "Directions"),
    ("talk to Mira", "Speak with Mira"),
    ("merchant buying", "Purchase from vendor"),
    ("sell", "Selling supplies"),
    ("take work", "Accept job"),
    ("negotiate companion", "Bargain with follower"),
    ("transfer supplies", "Give provisions"),
])
def test_concepts(text, label):
    item = choice(label)
    assert rank_choices(text, [item]) == [item]


def test_ambiguity_quantities_and_identity():
    items = [
        choice("Buy 12 apples from Mira", target_id="hidden", qty=12),
        choice("Buy 2 apples from Mira", qty=2),
        choice("Buy 2 apples from Soren", qty=2),
        choice("Sell 2 apples to Mira", qty=2),
    ]
    before = copy.deepcopy(items)
    hits = rank_choices("buy 2 apples", items)
    assert hits == items[1:3]
    assert hits[0] is items[1]
    assert rank_choices("buy 2 Mira", items) == [items[1]]
    assert rank_choices("buy 3 apples", items) == []
    assert rank_choices("buy hidden", items) == []
    assert rank_choices("buy Sora", items) == []
    assert items == before


def test_public_metadata_only():
    travel = choice("Harbor", pace="transit", destination="secret")
    scout = choice("Look around", "player.wilderness.interact",
                   action="observe", item_id="pony")
    items = [travel, scout]
    assert rank_choices("board bus Harbor", items) == [travel]
    assert rank_choices("scout", items) == [scout]
    assert rank_choices("secret", items) == []
    assert rank_choices("pony", items) == []
    assert rank_choices("teleport Harbor", items) == []
    assert rank_choices("do not scout", items) == []
    assert rank_choices("  ", items) == []


def test_stable_limit():
    items = [choice(f"Talk to guard {i}") for i in range(20)]
    assert rank_choices("talk", items) == items[:12]
    assert rank_choices("talk", items, 3) == items[:3]
    for invalid in (0, -1, True, 1.5, None):
        with pytest.raises(ValueError):
            rank_choices("talk", items, invalid)


def test_named_travel_does_not_mistake_a_fare_for_a_place_or_hide_other_actions():
    dock = choice("Walk · Dock 3 · 60 min · toll 2 gp", pace="walk", destination="hidden-route")
    gate = choice("Walk · East Gate · 10 min", pace="walk", destination="other-route")
    office = choice("Move the payment deadlines back one day", "player.organization_civic.interact")
    items = [dock, gate, office]
    assert rank_choices("go to Dock 3", items) == [dock]
    assert rank_choices("go to Dock 2", items) == []
    assert rank_choices("go to hidden route", items) == []
    assert rank_choices("move payment deadlines", items) == [office]
    assert rank_choices("head east", items) == [gate]


def test_price_and_duration_cannot_supply_a_quantity():
    sale = choice("Buy 1 berry · 2 gp", "economy.interact", action="buy", qty=1)
    forage = choice("Pick 1 berry · 2 min", "player.wilderness.interact", action="harvest", qty=1)
    for text in ("buy 2 berry", "pick 2 berry", "buy -1 berry", "buy 1/2 berry"):
        assert rank_choices(text, [sale, forage]) == []
    assert rank_choices("purchase 1 berry", [sale]) == [sale]
    assert rank_choices(sale["label"], [sale]) == [sale]


def test_session_suggestions_leave_selection_and_approval_to_player(tmp_path, monkeypatch):
    import app
    import standalone_player
    from standalone_player import PlayerSession, _binding
    from test_standalone_production import _world
    from world_engine.economy import EconomyKernel

    engine = _world(tmp_path)
    market = EconomyKernel(engine)
    market.save_market("c", "shop", "farm", "Shop", buy_markup=1, sell_discount=1)
    for item in ("red", "blue"):
        engine.save_item_def("c", item, f"{item.title()} berry", base_price=2)
        market.set_market_item("c", "shop", item, target_stock=0, demand_per_day=0)
        engine.set_inventory_item("c", "location", "farm", item, 5)
    with engine._write_db() as db:
        market._set_balance_db(db, "c", "character", "hero", "gp", 10)

    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    state = player.resume(engine.get_active_save_slot()["slot_id"])
    before = engine.get_campaign("c")
    choices = player.suggest("purchase 1 berry")
    assert len(choices) == 2
    assert {c["parameters"]["item_id"] for c in choices} == {"red", "blue"}
    assert all(c in state["options"] for c in choices)
    assert player.suggest("buy 2 berry") == []
    assert player.suggest("wait 99999 days") == []
    assert player.pending() == [] and player.get_state() == state
    selected = choices[0]
    proposal = player.stage_turn(dict(_binding(state), capability=selected["capability"],
                                      parameters=selected["parameters"]))
    assert proposal["status"] == "pending" and engine.get_campaign("c") == before
    receipt = player.approve(proposal["proposal_id"])
    assert receipt["status"] == "completed"
    assert receipt["result"]["item_id"] == selected["parameters"]["item_id"]
    assert receipt["result"]["qty"] == 1
    assert player.approve(proposal["proposal_id"]) == receipt
