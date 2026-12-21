"""Check visible review terms against the published choices and their receipts."""

import pytest

from standalone_presentation import choice_details, choice_text
from test_commission_delivery import _desktop
from test_desktop_adventure_access_226 import _play, _published, maintenance_world
from test_desktop_trade_access_226 import open_account


def test_treasury_preview_distinguishes_read_and_payment(tmp_path, monkeypatch):
    player, _ = _desktop(open_account(tmp_path), tmp_path, monkeypatch)
    capability = "economy.interact"
    inquiry, = _published(player, capability, action="finances")
    borrow, = _published(player, capability, action="borrow")
    assert choice_details(inquiry)["cost"] == "No items or coin spent on this preview"
    terms = choice_details(borrow)
    assert (terms["target"], terms["cost"], terms["time"]) == ("Town treasury", "Receive 5 gp", "0 min")
    assert terms["next_step"] in choice_text(borrow, pending=True)
    assert "Approve this attempt" in choice_text(borrow, pending=True)
    receipt = _play(player, borrow)
    assert receipt["minutes"] == 0 and receipt["result"]["debt"] == 5


def test_equipment_preview_separates_reservation_and_service_duration(tmp_path, monkeypatch):
    engine = maintenance_world(tmp_path)
    for item in ("device", "repair-kit", "energy-cell"):
        engine.set_inventory_item("c", "character", "hero", item, 1)
    player, _ = _desktop(engine, tmp_path, monkeypatch)
    cap = "equipment.interact"

    def publish(action):
        option, = _published(player, cap, action=action)
        return option

    _play(player, publish("equip"))
    usage = publish("use")
    terms = choice_details(usage)
    assert terms["cost"] == "1 charge(s) · 1 durability"
    assert "equipped" in terms["prerequisites"]
    _play(player, usage)
    _play(player, publish("unequip"))
    repair = publish("repair")
    terms = choice_details(repair)
    assert terms["time"] == "0 min to start · 5 min of service"
    assert terms["cost"] == "Reserved when you start · 1 Repair kit"
    assert "repair-kit" not in str(terms)
    assert _play(player, repair)["minutes"] == 0
    cancel = publish("cancel_maintenance")
    assert choice_details(cancel)["cost"] == "Releases the reserved inputs"


def test_unquoted_transfer_does_not_copy_request_terms():
    option = {
        "label": "Borrow from treasury · quote expired",
        "capability": "economy.interact",
        "parameters": {"action": "borrow", "amount": 99, "obligation_id": "private-canary"},
    }
    terms = choice_details(option)
    assert terms["cost"] == terms["time"] == "Not quoted"
    assert all(word not in choice_text(option) for word in ("99", "private-canary"))


@pytest.mark.parametrize(("family", "action", "label", "expected"), [
    ("business", "post_vacancy", "Post workshop vacancy · 1 gp / 60 min · hidden-factory",
     "Future wage · 1 gp per 60 min shift"),
    ("companions", "accept_duty", "Assign Guide · Watch duty · Night shift · 60 min · 2 gp · hidden-factory",
     "Companion wage · 2 gp per 60 min shift"),
    ("companions", "negotiate_terms",
     "Discuss terms · Guide · North · 2 gp up front · 25% of local sales · duties none · carries up to 2 units (bread)",
     "Pay 2 gp up front · 25% of local sales"),
    ("organization_civic", "approve_project", "Start Homes · housing +10 · 5 gp (currency), 2 timber (inventory), 1 general (labor)",
     "Project commitments · 5 gp (currency), 2 timber (inventory), 1 general (labor)"),
    ("organization_civic", "approve_project", "Found a settlement · 0.25 gp (currency), 5 settlers (manpower)",
     "Project commitments · 0.25 gp (currency), 5 settlers (manpower)"),
    ("organization_civic", "approve_project", "Approve Local technique · no further cost",
     "No further project cost"),
    ("organization_civic", "establish_state", "Recognize Frontier · Establish its authored government. Your polity contributes 4 gp.",
     "Your polity contributes 4 gp"),
    ("organization_civic", "accept_dependency", "Accept Patron as patron · Record a dependency until 1492-01-06 and pay 7 gp tribute now.",
     "Your polity pays 7 gp in tribute now"),
])
def test_published_pay_and_commitments_keep_amounts_and_payment_timing(family, action, label, expected):
    action_minutes = 5 if family == "companions" else 0
    choice = dict(capability=f"player.{family}.interact", label=label, duration_minutes=action_minutes,
                  parameters=dict(action=action, producer_id="hidden-factory", wage_amount=999,
                                  cost=999, candidate_id="private-canary"))
    terms = choice_details(choice)
    assert terms["cost"] == expected
    assert terms["time"] == f"{action_minutes} min"
    assert all(value not in str(terms) for value in ("999", "hidden-factory", "private-canary"))


@pytest.mark.parametrize(("family", "action", "label"), [
    ("business", "post_vacancy", "Post workshop vacancy · see employer for the wage"),
    ("companions", "accept_duty", "Assign Guide · Watch duty · 60 min · undisclosed"),
    ("companions", "negotiate_terms", "Discuss terms · Guide · 1 gp up front · undisclosed share · duties none · carries nothing"),
    ("organization_civic", "approve_project", "Start Homes · housing +10 · 25 gp change in policy limit"),
    ("organization_civic", "establish_state", "Recognize Frontier · A public estimate might be 4 gp."),
    ("organization_civic", "accept_dependency", "Accept Patron as patron · Other factions could pay 7 gp."),
])
def test_missing_or_unrelated_amounts_leave_cost_unquoted(family, action, label):
    option = dict(capability=f"player.{family}.interact", label=label,
                  parameters=dict(action=action, wage_amount=999, cost=999))
    assert choice_details(option)["cost"] == "Not quoted"
