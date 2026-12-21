"""Follow an offered workshop order from empty shelves to local pickup."""

from datetime import timedelta

import pytest

import standalone_player
from standalone_player import PlayerSession, _binding
from test_standalone_production import _choice
from test_starter_workshop_loop import BUSINESS, generated_workshop as workshop_fixture
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel


generated_workshop = workshop_fixture


def _play(engine, actor, key, choice, *, mode="execute"):
    response = engine.resolve_turn(
        "shop",
        actor_kind="character",
        actor_id=actor,
        mode=mode,
        enforce_pbem=True,
        idempotency_key=key,
        intents=[
            {"capability": choice["capability"], "parameters": choice["parameters"]}
        ],
    )
    assert response["status"] == ("planned" if mode == "plan" else "completed"), (
        response
    )
    return response


def _orders(engine, actor, key):
    return _play(
        engine,
        actor,
        key,
        {
            "capability": BUSINESS,
            "parameters": {"action": "options"},
        },
    )["steps"][0]["result"]["commissions"]


def _offered(engine, actor, action):
    orders = _orders(engine, actor, "offer-" + action)
    choices = [
        (order, choice)
        for order in orders
        for choice in order["actions"]
        if choice["capability"] == BUSINESS and choice["parameters"]["action"] == action
    ]
    assert len(choices) == 1, orders
    return choices[0]


def _ledger(engine, actor, market, first, last):
    economy = EconomyKernel(engine)
    terms = market["state"]["commission"]
    seller = (market["owner_kind"], market["owner_id"])
    customer = ("character", actor)
    destination = ("location", terms["destination_id"])
    worker = ("npc", terms["worker_id"])
    with engine._db() as db:

        def stock(owner, item):
            return economy._inventory_qty_db(db, "shop", *owner, item)

        return {
            "time": economy._campaign_time_db(db, "shop"),
            "cash": tuple(
                economy._balance_db(db, "shop", *owner, "gp")
                for owner in (customer, seller, worker)
            ),
            "materials": {item: stock(seller, item) for item in first["inputs"]},
            "parts": stock(seller, first["output_item_id"]),
            "tools": tuple(
                stock(owner, last["output_item_id"])
                for owner in (seller, destination, customer)
            ),
            "shipments": [
                tuple(row)
                for row in db.execute(
                    """SELECT status,qty,goods_value,shipping_cost FROM economy_shipments
                   WHERE campaign_id='shop' AND item_id=?""",
                    (last["output_item_id"],),
                )
            ],
        }


def _desktop(engine, tmp_path, monkeypatch):
    import app

    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    return player, player.resume(engine.get_active_save_slot()["slot_id"])


@pytest.mark.parametrize("reopen", [False, True], ids=["uninterrupted", "reopened"])
def test_generated_commission_public_stages_dispatch_travel_and_local_pickup(
    generated_workshop,
    tmp_path,
    monkeypatch,
    reopen,
):
    engine, payload, _ = generated_workshop
    actor = payload["characters"][0]["id"]
    (market,) = [m for m in payload["economy_markets"] if "commission" in m["state"]]
    terms = market["state"]["commission"]
    recipes = {row["id"]: row for row in payload["recipes"]}
    first, last = (recipes[key] for key in terms["recipe_ids"])

    def ledger():
        return _ledger(engine, actor, market, first, last)

    def run(action, status, paid, cost):
        view, choice = _offered(engine, actor, action)
        assert view["order_id"] == order_id
        response = _play(engine, actor, action, choice)
        result = response["steps"][0]["result"]
        assert result["order_id"] == order_id and result["status"] == status
        assert result["paid_gp"] == paid and result["cost_gp"] == cost
        return choice, result

    opening = ledger()
    assert opening["tools"] == (0, 0, 0) and opening["parts"] == 0
    assert not opening["shipments"]
    customer, seller, worker = opening["cash"]
    assert customer >= 8 and seller >= 4
    order, place = _offered(engine, actor, "place_commission")
    destination = order["destination_id"]
    assert destination == terms["destination_id"]
    assert order["output_item_id"] == last["output_item_id"] and order["quantity"] == 2
    assert place["parameters"]["quantity"] == order["quantity"]
    before_plan = engine.get_campaign("shop")
    plan = _play(engine, actor, "preview-place", place, mode="plan")
    assert plan["action_time"]["entries"][0]["planned_minutes"] == 0
    assert engine.get_campaign("shop") == before_plan
    assert ledger() == opening
    assert _orders(engine, actor, "after-preview") == [order]
    ordered = _play(engine, actor, "place", place)["steps"][0]["result"]
    assert ordered["status"] == "ordered" and ordered["paid_gp"] == 0
    order_id = ordered["order_id"]
    placed = ledger()
    assert placed["cash"] == opening["cash"]
    assert placed["tools"] == (0, 0, 0)

    run("prepare_commission", "prepared", 2, 2)
    prepared = ledger()
    assert prepared["time"] - placed["time"] == timedelta(minutes=30)
    assert prepared["cash"] == (customer - 2, seller, worker + 2)
    assert prepared["materials"] == {
        item: opening["materials"][item] - qty for item, qty in first["inputs"].items()
    }
    assert prepared["parts"] == 2 and prepared["tools"] == (0, 0, 0)

    if reopen:
        engine = WorldEngine(engine.db_path)
    assert ledger() == prepared
    run("finish_commission", "finished", 4, 2)
    finished = ledger()
    assert finished["time"] - prepared["time"] == timedelta(minutes=30)
    assert finished["cash"] == (customer - 4, seller, worker + 4)
    assert finished["parts"] == 0 and finished["tools"] == (2, 0, 0)
    dispatch, receipt = run("dispatch_commission", "in_transit", 4, 0)
    departed = ledger()
    assert departed["tools"] == (0, 0, 0)
    assert departed["cash"] == finished["cash"]
    assert departed["shipments"] == [("in_transit", 2, 0, 0)]

    if reopen:
        engine = WorldEngine(engine.db_path)
    replay = _play(engine, actor, "dispatch_commission", dispatch)
    assert replay["idempotent_replay"] and replay["steps"][0]["result"] == receipt
    assert ledger() == departed
    player, state = _desktop(engine, tmp_path, monkeypatch)
    assert order["travel_hours"] == 2
    for hour, expected in enumerate(("in_transit", "delivered"), 1):
        wait = _choice(state, "world.advance", minutes=60)
        _play(engine, actor, f"wait-hour-{hour}", wait)
        (remote,) = _orders(engine, actor, f"status-hour-{hour}")
        assert remote["order_id"] == order_id and remote["status"] == expected
        assert remote["fee_gp"] - remote["paid_gp"] == 4
        assert remote["actions"] == []
        state = player.resume(engine.get_active_save_slot()["slot_id"])
        assert remote["guidance"] in state["production"]
    arrived = ledger()
    assert arrived["shipments"] == [("delivered", 2, 0, 0)]
    assert arrived["tools"] == (0, 2, 0)
    assert arrived["cash"] == departed["cash"]

    walk = _choice(state, "actor.move", destination=destination, pace="walk")
    _play(engine, actor, "walk-to-pickup", walk)
    assert engine.get_character("shop", actor)["location"] == destination
    local = player.resume(engine.get_active_save_slot()["slot_id"])
    offered = _choice(local, BUSINESS, action="collect_commission")
    pickup, receipt = run("collect_commission", "collected", 8, 4)
    assert pickup["parameters"] == offered["parameters"]
    complete = ledger()
    assert complete["tools"] == (0, 0, 2)
    assert complete["cash"] == (customer - 8, seller + 4, worker + 4)
    if reopen:
        engine = WorldEngine(engine.db_path)
    replay = _play(engine, actor, "collect_commission", pickup)
    assert replay["idempotent_replay"] and replay["steps"][0]["result"] == receipt
    assert ledger() == complete


def test_desktop_commission_approval_reuses_the_offered_action(
    generated_workshop, tmp_path, monkeypatch
):
    engine, payload, _ = generated_workshop
    actor = payload["characters"][0]["id"]
    _, choice = _offered(engine, actor, "place_commission")
    player, state = _desktop(engine, tmp_path, monkeypatch)
    option = _choice(state, BUSINESS, action="place_commission")
    assert option["parameters"] == choice["parameters"]
    assert option["parameters"]["quantity"] == 2
    assert option in player.suggest("commission 2 tools")
    assert option in player.suggest(
        "Can I commission two tools and have them delivered?"
    )
    assert all(
        c["parameters"].get("action") != "place_commission"
        for c in player.suggest("commission 3 tools")
    )
    pending = player.stage_turn(
        dict(_binding(state), capability=BUSINESS, parameters=option["parameters"])
    )
    receipt = player.approve(pending["proposal_id"])
    assert receipt["status"] == "completed", receipt
    assert player.approve(pending["proposal_id"]) == receipt
    _choice(player.get_state(), BUSINESS, action="prepare_commission")


def test_commission_presentation_matches_226():
    """Preserve action order, guidance without an action and dispatch vs collection."""
    from standalone_production import commission_display, commission_summary

    choices = [
        {"label": action, "parameters": {"action": action}, "capability": BUSINESS}
        for action in ("finish_commission", "cancel_commission")
    ]
    selected, lines = commission_display({"commissions": [
        {"guidance": "Work available", "actions": choices},
        {"guidance": "Awaiting stock", "actions": []},
    ]})
    assert selected == choices
    assert lines == ["Work available", "Awaiting stock"]
    assert commission_display({}) == ([], [])
    detail = dict(quantity=2, name="Iron hand tool", destination_name="Frost Spire")
    for state, paid, expected in [
        ("ordered", 0, "ordered · paid 0 gp so far."),
        ("prepared", 2, "prepared · paid 2 gp so far."),
        ("finished", 4, "finished · paid 4 gp so far."),
        ("cancelled", 2, "cancelled · paid 2 gp so far."),
        ("in_transit", 4, "in transit · paid 4 gp so far. Collect at Frost Spire after arrival."),
        ("collected", 8, "collected · paid 8 gp so far."),
    ]:
        assert commission_summary(dict(detail, status=state, paid_gp=paid)) == (
            "2 × Iron hand tool · " + expected
        )
