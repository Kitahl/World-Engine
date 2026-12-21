"""Public previews distinguish immediate costs, access periods and recurring rates."""

from datetime import datetime, timedelta

import pytest

from standalone_options import local_options
from standalone_player import _binding
from standalone_presentation import choice_details, choice_text, public_choice
from test_commission_delivery import _desktop
from test_player_payroll_chain import _payroll_world
from test_player_possessions_public import _storage_engine
from test_standalone_production import _choice
from world_engine.economy import EconomyKernel


def test_storage_offer_and_approved_receipt_separate_access_from_action_time(tmp_path, monkeypatch):
    engine = _storage_engine(tmp_path)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 8)
    engine.save_possession_storage(
        "c", "town", location_id="town", kind="warehouse", label="River locker",
        terms={"rent_amount": 2, "rent_minutes": 60, "currency_key": "gp"},
    )
    cap = "player.possessions.interact"
    player, state = _desktop(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    page = player.get_state(capability=cap, page_size=16)
    choice = _choice(page, cap, action="rent")
    terms = page["option_details"][page["options"].index(choice)]
    assert terms["target"] == "River locker"
    assert terms["cost"] == "2 gp" and terms["time"] == "1 min to rent · 60 min of access"
    assert "expires" in terms["risk"] and "expiry" in terms["next_step"]
    pending = player.stage_turn(dict(_binding(state), capability=cap, parameters=choice["parameters"]))
    assert engine.get_campaign("c") == before
    receipt = player.approve(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 1
    result = receipt["result"]
    assert terms["cost"] == f"{result['amount']:g} {result['currency_key']}"
    after = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    # The compact desktop receipt omits expiry. Check the actual grant.
    with engine._db() as db:
        expiry, = db.execute(
            "SELECT expires_world_time FROM player_possession_access "
            "WHERE campaign_id='c' AND storage_id='town' AND character_id='hero'"
        ).fetchone()
    assert datetime.fromisoformat(expiry) - after == timedelta(minutes=60)


def test_recurring_rate_comes_from_the_visible_business_offer(tmp_path):
    engine = _payroll_world(tmp_path / "rates.sqlite3")
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    cap = "player.business.interact"
    before = engine.get_campaign("c")
    choices, *_ = local_options(engine, slot, {cap}, [], [])
    option = _choice({"options": choices}, cap, action="enable_lifecycle", producer_id="hero-mill")
    operate = _choice({"options": choices}, cap, action="operate", producer_id="hero-mill")
    assert choice_details(operate)["cost"] == "Per batch · 2 Grain"
    visible = public_choice(engine, "c", "hero", option, option["parameters"])
    details = choice_details(visible)
    assert details["cost"] == "Overhead 2 gp every 24 h"
    assert "funds" in details["risk"] and "payroll" in details["next_step"]
    assert "hero-mill" not in str(details)
    assert engine.get_campaign("c") == before


@pytest.mark.parametrize("cap,action,label,requirement,risk,follow_up", [
    ("equipment.interact", "equip", "Equip Lantern", "slot", "available", "loadout"),
    ("equipment.interact", "unequip", "Unequip Lantern", "equipped", "use", "slot"),
    ("player.possessions.interact", "store", "Store 1 Rope · Locker", "storage", "reach", "stored"),
    ("player.possessions.interact", "lend", "Lend 1 Rope · Ada", "borrower", "return", "reclaim"),
    ("institutions.interact", "work_shift", "Work · Milling · 45 min · 5 gp", "shift", "interrupt", "payment"),
    ("institutions.interact", "resume_work_shift", "Collect pay · Milling", "owed", "funds", "balance"),
])
def test_display_uses_the_offer_and_never_request_metadata(cap, action, label, requirement, risk, follow_up):
    option = dict(label=label, capability=cap, parameters=dict(
        action=action, target_id="secret-canary", price=999, duration_minutes=888,
    ))
    terms = choice_details(option)
    assert requirement in terms["prerequisites"] and risk in terms["risk"] and follow_up in terms["next_step"]
    assert all(word not in choice_text(option) for word in ("secret-canary", "999", "888"))
    if action == "work_shift":
        assert terms["time"] == "45 min" and terms["cost"] == "Pay offered · 5 gp"
        assert choice_details(dict(option, duration_minutes=30))["time"] == "30 min"


def test_missing_or_malformed_terms_remain_unquoted():
    for cap, action, label in (
        ("player.possessions.interact", "rent", "Rent Locker · unknown · 12 days"),
        ("player.business.interact", "recover", "Business · settle overdue costs · private-canary"),
    ):
        details = choice_details(dict(capability=cap, label=label, parameters={"action": action}))
        assert details["cost"] == details["time"] == "Not quoted"
