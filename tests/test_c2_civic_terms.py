"""Review real local choices before executing any command on a disposable save."""

from datetime import timedelta

import pytest

from standalone_civilization import CIVIC, GROUP, OFFICE, WARFARE, civilization_options
from standalone_options import local_options
from standalone_presentation import choice_details, public_choice
from test_business_services import _inn, _ledger
from test_civic_projects import _accept_office, _world as civic_world
from test_civilization_settlement_planning import START
from test_player_business_controls import _turn, _world as business_world
from test_player_organization_resources_public_domain import _world as group_world
from test_warfare_logistics import _campaign
from world_engine.politics import PoliticsKernel


BUSINESS = "player.business.interact"


def _review(engine, choice, actor="hero"):
    public = public_choice(engine, "c", actor, choice, choice["parameters"])
    details = choice_details(public)
    assert details["cost"] != "Not quoted" and details["time"] != "Not quoted"
    assert all(details[field] for field in ("risk", "prerequisites", "next_step", "target"))
    return details


def test_business_price_is_for_future_guests_and_close_preserves_existing_stay(tmp_path):
    engine, _ = business_world(tmp_path / "inn.sqlite3")
    _inn(engine)
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    before = _ledger(engine)
    choices, *_ = local_options(engine, slot, {BUSINESS}, [], [])
    services = [c for c in choices if c["parameters"]["action"] == "set_service_terms"]
    close, = [c for c in services if not c["parameters"]["open"]]
    assert "Stop new bookings" in _review(engine, close)["cost"]
    assert {_review(engine, c)["cost"] for c in services if c["parameters"]["open"]} == {
        "Future stays · 1.8 gp", "Future stays · 2.2 gp"}
    assert _ledger(engine) == before
    result = _turn(engine, "hero", close["parameters"], "close")
    assert result["steps"][0]["result"]["service"]["open"] is False
    assert _ledger(engine) == before


def test_group_limits_are_distinct_from_transfers(tmp_path):
    engine, _, fid = group_world(tmp_path / "circle.sqlite3")
    before = engine.get_campaign("c")
    menu = civilization_options(engine, "c", "hero", "town", {GROUP})
    terms = {c["parameters"]["action"]: _review(engine, c) for c in menu}
    assert "without moving" in terms["set_resource_policy"]["cost"]
    assert "1 gp" in terms["set_resource_policy"]["target"]
    assert "vacant" in terms["create_role"]["risk"]
    assert "rules" in terms["set_rules"]["next_step"]
    assert fid not in str(terms) and engine.get_campaign("c") == before


def test_office_and_payment_proposals_distinguish_response_and_debtor(tmp_path):
    engine = civic_world(tmp_path)
    offers = civilization_options(engine, "c", "hero", "town", {OFFICE})
    decisions = {c["parameters"]["response"]: _review(engine, c) for c in offers}
    assert "Take office" in decisions["accept"]["cost"]
    assert "Decline" in decisions["refuse"]["cost"]
    _accept_office(engine)
    with engine._write_db() as db:
        PoliticsKernel(engine).create_proposal_db(
            db, "c", "private-agreement-key", proposer_faction_id="other", recipient_faction_id="owner",
            proposal_type="trade", visibility="private", terms={"name": "private-canary", "obligations": [{
                "obligation_type": "payment", "debtor_faction_id": "other", "beneficiary_faction_id": "owner",
                "resource_kind": "currency", "resource_key": "gp", "amount": 5,
                "due_world_time": (START + timedelta(days=1)).isoformat(),
            }]}, revision=engine._next_revision(db, "c"), when=START)
    menu = civilization_options(engine, "c", "hero", "town", {CIVIC})
    reviews = {c["label"].split()[0]: _review(engine, c) for c in menu if c["parameters"]["action"] == "negotiate"}
    assert "The other polity owes 5 gp by" in reviews["Accept"]["cost"]
    assert "Decline" in reviews["Reject"]["cost"] and "5 gp" not in reviews["Reject"]["cost"]
    assert "without paying now" in reviews["Counter"]["cost"]
    assert "The other polity owes 5 gp by " + (START + timedelta(days=2)).date().isoformat() in reviews["Counter"]["cost"]
    assert "private-" not in str(reviews)


def test_command_handoff_is_separate_from_order_costs(tmp_path):
    engine = _campaign(tmp_path)
    menu = civilization_options(engine, "c", "captain", "home", {WARFARE})
    release, = [c for c in menu if c["parameters"]["action"] == "release_command"]
    assert _review(engine, release, "captain")["cost"] == "No order or payment"
    mobilize, = [c for c in menu if c["label"].startswith("Mobilize ")]
    cost = _review(engine, mobilize, "captain")["cost"]
    assert "10 gp · 6 rations" in cost and "daily upkeep 4 gp and 3 rations" in cost
    for choice in menu:
        terms = _review(engine, choice, "captain")
        assert choice["parameters"]["scope_id"] not in str(terms)
        if choice["parameters"]["action"] == "issue_order":
            assert "supplies" in terms["cost"]
            assert choice["parameters"]["candidate_id"] not in str(terms)


@pytest.mark.parametrize("action", ["petition", "campaign", "enact_law"])
def test_policy_limits_are_never_quoted_as_fees(action):
    option = dict(capability=CIVIC, label="Restitution bill · 100 → 25 gp",
                  parameters=dict(action=action, candidate_id="private-canary", price=999))
    details = choice_details(option)
    assert "restitution limit" in details["cost"] and "gp" not in details["cost"]
    assert "private-canary" not in str(details) and "999" not in str(details)


def test_market_prices_require_both_public_rates_and_respect_provider_review():
    choice = dict(capability=BUSINESS, label="Lower prices · Mill Shop · customers pay 0.9× · shop pays 0.45×",
                  parameters=dict(action="set_market_prices", buy_markup=999, sell_discount=888))
    assert choice_details(choice)["cost"] == "Future trades · customers pay 0.9× · shop pays 0.45×"
    choice["label"] = "Lower prices · Mill Shop · customers pay 0.9×"
    assert choice_details(choice)["cost"] == "Not quoted"
    choice["review"] = {"cost": "Provider quote"}
    assert choice_details(choice)["cost"] == "Provider quote"
