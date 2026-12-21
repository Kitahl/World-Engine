"""Distinguish copy coverage from the real menus, approval and receipt comparisons."""

import pytest

from standalone_player import _binding
from standalone_presentation import choice_details, choice_text, public_choice
from test_commission_delivery import _desktop
from test_crop_lifecycle_public import PROFILE, _world
from test_standalone_production import _ledger
from world_engine.public_turn_contract import available_public_capabilities_db


def test_every_admitted_family_has_review_guidance_without_echoing_ids(tmp_path):
    engine = _world(tmp_path)
    with engine._db() as db:
        admitted = available_public_capabilities_db(db, "c")
    for cap in admitted:
        option = dict(label="Visible subject", capability=cap,
                      parameters=dict(minutes=15, target_id="private-canary"))
        details = choice_details(option)
        assert all(details.values()) and "private-canary" not in choice_text(option), cap
        assert "Other requirements not shown" not in details["prerequisites"], cap
        assert "Review the exact request" not in details["next_step"], cap


def test_farm_quote_agrees_across_menu_bridge_and_approval(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    player, state = _desktop(engine, tmp_path, monkeypatch)
    before = _ledger(engine)
    cap = "player.farming.interact"
    page = player.get_state(capability=cap, page_size=16)
    matches = [(opt, detail) for opt, detail in zip(page["options"], page["option_details"])
               if opt["parameters"]["action"] == "prepare_soil"]
    assert matches
    choice, terms = matches[0]
    assert choice in state["options"] and terms == choice_details(choice)
    assert terms["time"] == f"{PROFILE['prepare_minutes']} min" and terms["target"] == "grain"
    assert "hidden-extractor" not in str(page["option_details"])
    altered = dict(choice, price=999, duration_minutes=888, private="foreign-canary")
    assert public_choice(engine, "c", "hero", altered, choice["parameters"]) == choice
    proposal = player.stage_turn(dict(_binding(state), capability=cap, parameters=choice["parameters"]))
    assert _ledger(engine) == before
    receipt = player.approve(proposal["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == PROFILE["prepare_minutes"]
    assert all(opt["parameters"].get("action") != "prepare_soil"
               for opt in player.get_state()["options"] if opt["capability"] == cap)


@pytest.mark.parametrize("cap,action,label,target,cost", [
    ("economy.interact", "sell", "Sell 1 Grain · 4 gp · Farm Market", "1 Grain at Farm Market", "Receive 4 gp"),
    ("player.interact", "rent_lodging", "Rent a bed · Inn · 2 gp for 60 min", "Inn", "2 gp"),
    ("player.housing.interact", "quote", "Quote Cabin · 3 wood", "Cabin", "To start · 3 wood"),
    ("institutions.interact", "work_shift", "Work · Baking · 30 min · 3 gp", "Baking", "Pay offered · 3 gp"),
    ("player.companions.interact", "recruit", "Recruit Sam · 5 gp", "Sam", "5 gp"),
])
def test_visible_terms_keep_payment_direction(cap, action, label, target, cost):
    option = dict(label=label, capability=cap, parameters=dict(action=action))
    terms = choice_details(option)
    assert (terms["target"], terms["cost"]) == (target, cost)
