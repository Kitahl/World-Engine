"""Use current desktop offers and approval on disposable saves."""

import json

from test_action_proposals import _world as market_world
from test_desktop_civic_and_hiring import approve, session
from test_emergent_public_institutions import _balance
from test_emergent_public_institutions import engine as teaching_fixture
from test_finance_223 import open_account
from test_mission_lifecycle import MISSION, TERM, _ledger
from test_mission_lifecycle import _world as mission_world
from test_player_business_controls import _qty
from test_player_business_controls import _world as business_world
from test_player_recipe_learning import _world as crafting_world
from test_public_market_barter import _world as barter_world
from test_public_player_jobs_loop import fixture_world as work_world
from test_standalone_production import _choice

from standalone_player import PlayerSession, _binding
from standalone_presentation import choice_details
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel

INSTITUTIONS = "institutions.interact"
ECONOMY = "economy.interact"
BUSINESS = "player.business.interact"
CRAFTING = "player.crafting.interact"
OBJECTIVE = "Check the ford or the ridge and return."
teaching_engine = teaching_fixture


def test_preview_and_approve_mission_from_published_offer(tmp_path, monkeypatch):
    engine = mission_world(tmp_path / "mission.sqlite3")
    player = session(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    scene = player.get_state()
    accept = _choice(scene, INSTITUTIONS, action="accept_mission", mission_id=MISSION)
    assert OBJECTIVE in accept["label"] and "25 gp and 10 XP" in accept["label"]
    assert choice_details(accept)["cost"] == "Offered on completion · 25 gp and 10 XP"
    assert bridge.get_state(
        capability=INSTITUTIONS, query="accept mission Bring the report"
    )["options"] == [accept]
    before = engine.get_campaign("c"), _ledger(engine)
    preview = approve(player, INSTITUTIONS, action="mission_offers")
    assert OBJECTIVE in preview["summary"]
    assert (engine.get_campaign("c"), _ledger(engine)) == before

    stage = bridge.stage_turn(
        dict(
            _binding(player.get_state()),
            capability=INSTITUTIONS,
            parameters=accept["parameters"],
        )
    )
    assert (engine.get_campaign("c"), _ledger(engine)) == before
    assert player.reject(stage["proposal_id"])["status"] == "declined"
    assert (engine.get_campaign("c"), _ledger(engine)) == before

    negotiated = approve(
        player, INSTITUTIONS, action="negotiate_mission", term_id=TERM["term_id"]
    )
    assert "120 min extension" in negotiated["summary"]
    accepted = approve(
        player, INSTITUTIONS, action="accept_mission", mission_id=MISSION
    )
    assert OBJECTIVE in accepted["summary"] and "deadline" in accepted["summary"]
    assert _ledger(engine) == before[1]
    status = approve(player, INSTITUTIONS, action="mission_status", mission_id=MISSION)
    assert status["result"]["mission"]["quest_status"] == "active"
    assert OBJECTIVE in status["summary"]

    slots = SaveSlotKernel(engine)
    slot = engine.get_active_save_slot()["slot_id"]
    slots.bind_character(slot, "other")
    player.resume(slot)
    assert not any(
        option["parameters"].get("mission_id") == MISSION
        for option in player.get_state()["options"]
    )


def test_desktop_teaching_status_and_cancellation_are_actor_scoped(
    teaching_engine, tmp_path, monkeypatch
):
    engine = teaching_engine
    slots = SaveSlotKernel(engine)
    slot = slots.ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )["slot_id"]
    player = session(engine, tmp_path, monkeypatch)
    course = _choice(
        player.get_state(), INSTITUTIONS, action="start_teaching", payment_mode="paid"
    )
    assert "Study Rope craft" in course["label"]
    assert "120 min of study" in choice_details(course)["time"]
    catalog = approve(player, INSTITUTIONS, action="training_offerings")
    assert catalog["result"]["offerings"][0]["price"] == 10
    start = approve(player, INSTITUTIONS, action="start_teaching", payment_mode="paid")
    enrollment = start["result"]["enrollment"]["id"]
    assert start["result"]["enrollment"]["status"] == "active"
    assert _balance(engine, "hero") == 30
    assert "PRIVATE_" not in json.dumps(start)

    slots.bind_character(slot, "other")
    player.resume(slot)
    assert not any(
        option["parameters"].get("enrollment_id") == enrollment
        for option in player.get_state()["options"]
    )
    slots.bind_character(slot, "hero")
    player.resume(slot)
    status = approve(
        player, INSTITUTIONS, action="get_teaching", enrollment_id=enrollment
    )
    assert "0/120 min studied" in status["summary"]
    assert status["result"]["enrollment"]["next_due_world_time"]
    cancel = approve(
        player, INSTITUTIONS, action="cancel_teaching", enrollment_id=enrollment
    )
    assert "Lesson cancelled" in cancel["summary"]
    assert _balance(engine, "hero") == 40
    assert not any(
        option["parameters"].get("action") == "cancel_teaching"
        for option in player.get_state()["options"]
    )


def test_desktop_work_offers_shift_and_paid_history(tmp_path, monkeypatch):
    engine = work_world(tmp_path)
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    offers = approve(player, INSTITUTIONS, action="work_offers")
    assert "Local work · 60 min · 2 gp" in offers["summary"]
    assert engine.get_campaign("c") == before
    shift = approve(player, INSTITUTIONS, action="work_shift", job_id="job")
    assert shift["result"]["shift"]["payment"]["paid"]
    assert shift["minutes"] == 60
    status = approve(
        player,
        INSTITUTIONS,
        action="get_work_shift",
        shift_id=shift["result"]["shift"]["shift_id"],
    )
    assert "Paid 2 gp" in status["summary"]
    assert status["minutes"] == 0


def test_desktop_market_reads_and_trade(tmp_path, monkeypatch):
    engine = market_world(tmp_path / "market.sqlite3")
    economy = EconomyKernel(engine)
    engine.set_inventory_item("c", "npc", "merchant", "ration", 4)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 10)
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    browse = approve(player, ECONOMY, action="browse", market_id="open-stall")
    assert "Open Stall" in browse["summary"]
    for action in ("inspect", "market"):
        listing = approve(player, ECONOMY, action=action, market_id="open-stall")
        assert listing["result"] == browse["result"]
    assert "Private Ledger" not in json.dumps(player.get_state())
    quote = approve(player, ECONOMY, action="quote", item_id="ration")
    assert "Ration · stock 4" in quote["summary"]
    assert quote["result"]["market_id"] == "open-stall"
    assert engine.get_campaign("c") == before
    buy = approve(player, ECONOMY, action="buy", item_id="ration")
    assert (
        buy["result"]["qty"] == 1 and _qty(engine, "character", "hero", "ration") == 1
    )
    sell = approve(player, ECONOMY, action="sell", item_id="ration")
    assert (
        sell["result"]["qty"] == 1 and _qty(engine, "character", "hero", "ration") == 0
    )


def test_desktop_barter_preserves_the_two_visible_quantities(tmp_path, monkeypatch):
    engine = barter_world(tmp_path)
    player = session(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    scene = bridge.get_state(capability=ECONOMY, query="barter Apples for Bread")
    (offer,) = scene["options"]
    assert offer["parameters"]["qty"] == offer["parameters"]["offer_qty"] == 1
    assert "Town Stall" in offer["label"]
    traded = approve(
        player, ECONOMY, action="barter", item_id="bread", offer_item_id="apples"
    )
    assert (
        traded["result"]["offered"]["qty"] == traded["result"]["requested"]["qty"] == 1
    )
    assert "Exchanged" in traded["summary"] and traded["minutes"] == 10
    assert _qty(engine, "character", "hero", "apples") == 3
    assert _qty(engine, "character", "hero", "bread") == 1


def test_desktop_finance_choices_match_the_current_account(tmp_path, monkeypatch):
    engine = open_account(tmp_path)
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    account = approve(player, ECONOMY, action="finances")
    assert account["result"]["balance"] == 10 and account["result"]["tax_due"] == 1
    assert engine.get_campaign("c") == before
    for action, balance, debt, credit in [
        ("pay_tax", 9, 0, 0),
        ("borrow", 14, 5, 0),
        ("repay", 9, 0, 0),
        ("lend", 4, 0, 5),
        ("collect", 9, 0, 0),
    ]:
        record = approve(player, ECONOMY, action=action)
        result = record["result"]
        assert (
            result["balance"],
            result["debt"],
            result["credit"],
            result["tax_due"],
        ) == (balance, debt, credit, 0)
        assert f"Balance {balance} gp" in record["summary"]


def test_desktop_crafting_uses_the_inputs_and_shows_missing_knowledge(
    tmp_path, monkeypatch
):
    engine = crafting_world(tmp_path / "recipes.sqlite3")
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    recipes = approve(player, CRAFTING, action="options")
    assert (
        "Learn the recipe" in recipes["summary"] and "Secret" not in recipes["summary"]
    )
    assert engine.get_campaign("c") == before
    option = _choice(player.get_state(), CRAFTING, action="craft", recipe_id="porridge")
    assert choice_details(option)["cost"] == "1 Grain"
    assert not any(
        option["parameters"].get("recipe_id") == "bread"
        for option in player.get_state()["options"]
    )
    made = approve(player, CRAFTING, action="craft", recipe_id="porridge")
    assert "Made 1 × Porridge" in made["summary"]
    assert made["minutes"] == 15
    assert _qty(engine, "character", "hero", "grain") == 3
    assert _qty(engine, "character", "hero", "porridge") == 1


def test_desktop_owned_business_status_and_operation(tmp_path, monkeypatch):
    engine, _ = business_world(tmp_path / "business.sqlite3")
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    status = approve(player, BUSINESS, action="status", producer_id="hero-mill")
    assert "Flour · active" in status["summary"]
    assert engine.get_campaign("c") == before
    produced = approve(player, BUSINESS, action="operate", producer_id="hero-mill")
    assert "Completed 1 production batch" in produced["summary"]
    assert produced["minutes"] == 60
    assert _qty(engine, "character", "hero", "grain") == 8
    assert _qty(engine, "character", "hero", "flour") == 1
