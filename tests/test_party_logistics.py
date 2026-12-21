"""Public party contracts, custody and settlement in disposable worlds."""

import pytest

from standalone_party import party_options
from standalone_player import _public_outcome
from test_major_warfare_connection import _public_action, _select_character
from test_player_companion_duties import _author_duty, _balance, _recruit, _turn, _world
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_companions import PlayerCompanionKernel


def _offer(**changes):
    return dict({
        "id": "road", "wage": 2, "share_bps": 2500, "currency_key": "gp",
        "carry_limit": 2, "carry_items": ["bread"], "min_score": -10,
        "duty_job_ids": [], "betray_on_withdrawal": True,
    }, **changes)


def _guide(engine, offers, npc_id="guide"):
    engine.upsert_npc(
        "c", npc_id, npc_id.title(), location="square", hp=10, max_hp=10,
        stats={"companion_offer": {
            "version": 2, "willing": True, "fee": 0, "currency_key": "gp",
            "autonomy_policy": {"version": 1, "review_interval_hours": 24,
                                "join_min_score": -20, "stay_min_score": -40},
        }, "party_logistics_offers": offers},
    )


def _setup(tmp_path, *offers):
    engine = _world(tmp_path / "party.sqlite3")
    engine.save_item_def("c", "bread", "Bread", base_price=10)
    engine.set_inventory_item("c", "character", "hero", "bread", 5)
    engine.set_inventory_item("c", "npc", "guide", "bread", 3)
    _guide(engine, list(offers) or [_offer()])
    _recruit(engine)
    return engine


def _status(engine):
    return PlayerCompanionKernel(engine).status_for_actor("c", "hero")


def _stock(engine):
    with engine._db() as db:
        return tuple(EconomyKernel(engine)._inventory_qty_db(db, "c", kind, owner, "bread")
                     for kind, owner in (("character", "hero"), ("npc", "guide")))


def _pick(engine, action):
    choices = party_options(engine, "c", "hero", [{"id": "guide", "name": "Guide"}])
    return next(c["parameters"] for c in choices if c["parameters"]["action"] == action)


def _perform(engine, action, key):
    params = _pick(engine, action)
    turn = _turn(engine, params, key)
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def test_party_terms_plan_pay_sale_and_replay(tmp_path):
    engine = _setup(tmp_path)
    params = _pick(engine, "negotiate_terms")
    before = engine.get_campaign("c")
    assert _turn(engine, params, "plan", mode="plan")["status"] == "planned"
    assert engine.get_campaign("c") == before
    assert _balance(engine, "character", "hero") == 10
    terms = _perform(engine, "negotiate_terms", "hire")
    assert terms["wage_paid"] == 2 and terms["logistics"]["share_bps"] == 2500
    assert _turn(engine, params, "hire")["idempotent_replay"]
    assert _balance(engine, "character", "hero") == 8
    assert _balance(engine, "npc", "guide") == 2
    market = EconomyKernel(engine)
    market.dispatch("save_market", "c", dict(market_id="shop", location_id="square", name="Shop"))
    market.dispatch("set_market_item", "c", dict(market_id="shop", item_id="bread", target_stock=10))
    with engine._write_db() as db:
        market._set_balance_db(db, "c", "location", "square", "gp", 100)
    sale = dict(action="sell", market_id="shop", item_id="bread", qty=2)
    turn = _turn(engine, sale, "sale", capability="economy.interact")
    assert turn["status"] == "completed", turn
    result = turn["steps"][0]["result"]
    share = result["total"] / 4
    assert share > 0
    assert _public_outcome(result)["party_shares"] == [
        {"npc_id": "guide", "amount": share, "currency_key": "gp"}
    ]
    assert _turn(engine, sale, "sale", capability="economy.interact")["idempotent_replay"]
    engine = WorldEngine(engine.db_path)
    assert _balance(engine, "character", "hero") == 8 + result["total"] - share
    assert _balance(engine, "npc", "guide") == 2 + share
    assert _balance(engine, "location", "square") == 100 - result["total"]
    assert _stock(engine) == (3, 3)
    assert _status(engine)["companions"][0]["logistics"] == terms["logistics"]


def test_custody_travels_and_return_is_bounded_by_entrusted_stock(tmp_path):
    engine = _setup(tmp_path)
    _perform(engine, "negotiate_terms", "terms")
    share = _pick(engine, "share_supply")
    assert _perform(engine, "share_supply", "share")["carried_supplies"] == [{"item_id": "bread", "qty": 1}]
    assert _turn(engine, share, "share")["idempotent_replay"]
    assert _stock(engine) == (4, 4)
    before = engine.get_campaign("c")
    for action in ("return_supply", "share_supply"):
        assert _turn(engine, dict(share, action=action, qty=2), action)["status"] != "completed"
    assert engine.get_campaign("c") == before
    move = _turn(engine, {"destination": "road"}, "move", capability="actor.move")
    assert move["status"] == "completed", move
    engine = WorldEngine(engine.db_path)
    assert engine.get_actor("c", "npc", "guide")["location"] == "road"
    assert _perform(engine, "return_supply", "retrieve")["carried_supplies"] == []
    assert _stock(engine) == (5, 3)
    assert _turn(engine, dict(share, action="return_supply"), "steal")["status"] != "completed"


def test_offer_refusal_share_limit_and_duty_boundaries(tmp_path):
    engine = _setup(tmp_path, _offer(min_score=300, id="hard"), _offer(id="costly", wage=30),
                    _offer(hidden=True, id="secret"), _offer(share_bps=True, id="invalid"), _offer())
    for term_id, reason in (("hard", "unwilling"), ("costly", "insufficient_pay")):
        turn = _turn(engine, dict(action="negotiate_terms", npc_id="guide", term_id=term_id), term_id)
        assert turn["steps"][0]["result"]["reason_band"] == reason
    assert _balance(engine, "character", "hero") == 10
    assert "secret" not in str(_status(engine)) and "invalid" not in str(_status(engine))
    assert _turn(engine, dict(action="negotiate_terms", npc_id="guide", term_id="road"), "road")["status"] == "completed"
    _author_duty(engine)
    assert PlayerCompanionKernel(engine).duty_options_for_actor("c", "hero", "guide")["offers"] == []
    _guide(engine, [_offer(share_bps=7501)], "second")
    assert _turn(engine, dict(action="recruit", npc_id="second"), "second")["status"] == "completed"
    assert _turn(engine, dict(action="negotiate_terms", npc_id="second", term_id="road"), "excess")["status"] != "completed"
    assert _balance(engine, "character", "hero") == 8


def test_public_status_does_not_disclose_private_metadata_or_ineligible_duty_ids(tmp_path):
    engine = _setup(tmp_path, _offer(id="forbidden", carry_items=["hidden_item"]),
                    _offer(duty_job_ids=["secret_job"]))
    engine.save_item_def("c", "hidden_item", "Private", metadata={"hidden": True})
    public = _turn(engine, {"action": "status"}, "offers")["steps"][0]["result"]
    choice, = public["logistics_actions"]
    assert "duties restricted" in choice["label"] and "2 units" in choice["label"]
    terms = _perform(engine, "negotiate_terms", "agreement")
    assert terms["logistics"]["duty_scope"] == "restricted"
    for private in ("secret_job", "hidden_item", "betray_on_withdrawal", "'min_score'"):
        assert private not in str((public, terms, _status(engine)))
    assert _status(engine)["logistics_actions"][0]["parameters"]["action"] == "share_supply"
    _select_character(engine, "other")
    rejected = _public_action(engine, "other", dict(action="share_supply", item_id="bread", npc_id="guide", qty=1),
                              "unauthorized", capability="player.companions.interact")
    assert rejected["status"] != "completed"
    assert PlayerCompanionKernel(engine).status_for_actor("c", "other")["logistics_actions"] == []
    assert _stock(engine) == (5, 3)


@pytest.mark.parametrize("betray", [False, True])
def test_distinguish_adverse_withdrawal_and_betrayal(tmp_path, betray):
    engine = _setup(tmp_path, _offer(betray_on_withdrawal=betray))
    _perform(engine, "negotiate_terms", "terms")
    _perform(engine, "share_supply", "share")
    assert _status(engine)["companions"][0]["loyalty"] == "steady"
    for i in range(5):
        assert _turn(engine, dict(action="attempt", npc_id="guide", approach="insult"),
                     f"insult-{i}", capability="player.social.interact")["status"] == "completed"
    strained = _status(engine)
    assert strained["companions"][0]["loyalty"] == "strained"
    assert "betray_on_withdrawal" not in str(strained)
    assert all(c["parameters"]["action"] != "share_supply" for c in strained["logistics_actions"])
    engine.advance_world("c", 2880, "consent review")
    engine = WorldEngine(engine.db_path)
    status = _status(engine)
    assert status["companions"] == []
    assert status["recent_withdrawals"][0]["reason_band"] == "adverse_history"
    assert _stock(engine) == (4, 4)
    if betray:
        assert status["recent_breaches"][0]["retained_supplies"] == [{"item_id": "bread", "qty": 1}]
        assert status["logistics_actions"] == []
    else:
        assert status["recent_breaches"] == []
        _perform(engine, "return_supply", "return")
        assert _stock(engine) == (5, 3)
