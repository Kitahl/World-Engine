"""Compare local menu and desktop bridge workshop choices on copied saves."""

import sqlite3
from contextlib import closing
from datetime import timedelta

from standalone_player import PlayerSession, _binding
from test_commission_blockers import _consent, _ledger, _site
from test_commission_delivery import _desktop, _offered, _orders
from test_standalone_production import _choice
from test_starter_workshop_loop import BUSINESS, generated_workshop as workshop_fixture
from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema
from world_engine.choice_discovery import rank_choices


generated_workshop = workshop_fixture
REQUEST = "Can I commission two tools and have them delivered?"
TOO_MANY = "Can I commission three tools and have them delivered?"


def _stage(controller, state, choice, **extra):
    return controller.stage_turn({
        **_binding(state),
        "capability": choice["capability"],
        "parameters": choice["parameters"],
        **extra,
    })["proposal_id"]


def _preflight(engine, state, parameters, key):
    return engine.resolve_turn(
        state["campaign_id"],
        actor_kind="character",
        actor_id=state["actor_id"],
        mode="plan",
        enforce_pbem=True,
        expected_revision=state["expected_revision"],
        expected_catalog_hash=state["expected_catalog_hash"],
        idempotency_key=key,
        intents=[{"capability": BUSINESS, "parameters": parameters}],
    )


def _denied_preflight(engine, state, parameters, key):
    result = _preflight(engine, state, parameters, key)
    (rejection,) = result["action_boundary"]["rejections"]
    assert rejection["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert result["action_time"]["aggregate_planned_minutes"] == 0
    assert result["revision_after"] == state["expected_revision"]


def _commission_count(engine, state):
    with engine._db() as db:
        return db.execute(
            """SELECT COUNT(*) FROM economy_transactions
            WHERE campaign_id=? AND actor_id=? AND kind='workshop_commission'""",
            (state["campaign_id"], state["actor_id"]),
        ).fetchone()[0]


def _receipt_values(receipt):
    # Independent approvals own different receipt, turn and order IDs.
    result = {key: value for key, value in receipt["result"].items() if key != "order_id"}
    return {
        **{key: receipt[key] for key in ("status", "summary", "minutes", "capability",
                                        "revision_before", "revision_after")},
        "result": result,
    }


def test_commission_menu_and_bridge_preserve_offer_authority_and_receipts(
    generated_workshop, tmp_path, monkeypatch,
):
    template, payload, _ = generated_workshop
    _, terms, actor = _site(payload)
    offer, offered_choice = _offered(template, actor, "place_commission")
    assert (offer["status"], offer["quantity"]) == ("offered", 2)
    assert offer["destination_id"] == terms["destination_id"]
    assert offer["fee_gp"] == terms["fee_gp"] == 8
    assert (offer["minutes"], offer["travel_hours"]) == ([30, 30], 2)
    baseline = _ledger(template, payload)
    outcomes = {}

    for route in ("menu", "bridge"):
        home = tmp_path / route
        home.mkdir()
        db_path = home / "world.sqlite3"
        with template._db() as source, closing(sqlite3.connect(db_path)) as target:
            source.backup(target)
        engine = WorldEngine(db_path)
        local, initial = _desktop(engine, home, monkeypatch)
        bridge = PlayerSession(bridge=True)
        controller = local if route == "menu" else bridge
        visible = bridge.get_state()
        assert visible == initial
        schema_state = bridge.get_state(capability=BUSINESS)
        assert schema_state.pop("schema_for") == BUSINESS
        schema = schema_state.pop("schema")
        assert schema == action_input_schema(BUSINESS)
        assert schema == local.get_state(capability=BUSINESS)["schema"]
        assert schema_state == visible

        menu_choice = _choice(initial, BUSINESS, action="place_commission")
        ranked = rank_choices(REQUEST, visible["options"])
        assert ranked and ranked[0] == menu_choice == offered_choice
        assert local.suggest(REQUEST)[0] == menu_choice
        assert offer["guidance"] == menu_choice["label"]
        assert offer["guidance"] in visible["production"]
        assert rank_choices(TOO_MANY, visible["options"]) == []
        assert not any(c["parameters"].get("action") == "place_commission" for c in local.suggest(TOO_MANY))
        wrong_quantity = dict(menu_choice["parameters"], quantity=3)
        _denied_preflight(engine, initial, wrong_quantity, "wrong-quantity")
        assert _ledger(engine, payload) == baseline

        selected = menu_choice if route == "menu" else ranked[0]
        extra = {} if route == "menu" else {"player_text": REQUEST}
        declined_id = _stage(controller, visible, selected, **extra)
        assert bridge.get_receipt(declined_id)["status"] == "pending"
        (reviewed,) = local.pending()
        assert reviewed["proposal_id"] == declined_id
        assert reviewed["parameters"] == offered_choice["parameters"]
        assert reviewed["player_text"] == extra.get("player_text", "")
        assert _ledger(engine, payload) == baseline
        assert local.reject(declined_id) == bridge.get_receipt(declined_id)
        assert bridge.get_receipt(declined_id)["status"] == "declined"
        assert local.pending() == []
        assert _ledger(engine, payload) == baseline
        assert _commission_count(engine, initial) == 0

        place = _stage(controller, visible, selected, **extra)
        assert place != declined_id
        placed = local.approve(place)
        assert (placed["status"], placed["minutes"]) == ("completed", 0)
        order = placed["result"]
        assert (order["status"], order["quantity"]) == ("ordered", offer["quantity"])
        assert order["destination_id"] == offer["destination_id"]
        assert order["paid_gp"] == order["cost_gp"] == 0
        assert _ledger(engine, payload) == baseline

        engine = WorldEngine(engine.db_path)
        local, ordered = _desktop(engine, home, monkeypatch)
        bridge = PlayerSession(bridge=True)
        controller = local if route == "menu" else bridge
        assert bridge.get_receipt(place) == local.approve(place) == placed
        assert _commission_count(engine, ordered) == 1
        assert bridge.get_state() == ordered

        prepare = _choice(ordered, BUSINESS, action="prepare_commission", order_id=order["order_id"])
        plan = _preflight(engine, ordered, prepare["parameters"], "available-worker")
        assert plan["action_boundary"]["rejections"] == []
        assert plan["action_time"]["aggregate_planned_minutes"] == offer["minutes"][0]
        stale = _stage(controller, ordered, prepare)
        assert bridge.get_receipt(stale)["status"] == "pending"
        _consent(engine, terms["worker_id"], False)
        assert bridge.get_state() == ordered
        _denied_preflight(engine, ordered, prepare["parameters"], "unavailable-worker")
        refused = local.approve(stale)
        assert (refused["status"], refused["minutes"]) == ("failed", 0)
        assert bridge.get_receipt(stale) == refused
        assert _ledger(engine, payload) == baseline
        assert _commission_count(engine, ordered) == 1
        assert prepare not in bridge.get_state()["options"]
        (blocked_order,) = _orders(engine, actor, "after-refusal")
        assert (blocked_order["status"], blocked_order["paid_gp"]) == ("ordered", 0)

        _consent(engine, terms["worker_id"], True)
        refreshed = local.resume(ordered["save_slot_id"])
        restored = _choice(refreshed, BUSINESS, action="prepare_commission", order_id=order["order_id"])
        assert restored == prepare
        recovery = _stage(controller, refreshed, restored)
        prepared = local.approve(recovery)
        assert (prepared["status"], prepared["minutes"]) == ("completed", offer["minutes"][0])
        assert (prepared["result"]["status"], prepared["result"]["paid_gp"]) == ("prepared", terms["wage_gp"])
        assert prepared["result"]["order_id"] == order["order_id"]
        after = _ledger(engine, payload)
        assert after["customer"] == baseline["customer"] - terms["wage_gp"]
        assert after["worker"] == baseline["worker"] + terms["wage_gp"]
        assert after["time"] == baseline["time"] + timedelta(minutes=prepared["minutes"])
        assert after["parts"] == 2
        assert bridge.get_receipt(recovery) == local.approve(recovery) == prepared
        assert _commission_count(engine, refreshed) == 2
        assert _ledger(engine, payload) == after

        outcomes[route] = (
            {key: value for key, value in visible.items() if key != "session"},
            schema,
            _receipt_values(placed),
            _receipt_values(refused),
            _receipt_values(prepared),
            after,
        )

    assert outcomes["menu"] == outcomes["bridge"]
    assert _ledger(template, payload) == baseline
