"""Build and enter a generated home using the offers available to its owner."""

import pytest

from standalone_player import PlayerSession, _binding
from test_c3_remote_start import TRADE, _pick, _quantity
from test_c3_starts import _choose
from test_spatial_setup_recovery import profile
from world_engine.player_housing import PlayerHousingKernel


HOUSING = "player.housing.interact"


def _offer(scene, capability, **parameters):
    selected = _pick(scene, capability, **parameters)
    option, = [option for option in scene["options"]
               if option["capability"] == capability and option["parameters"] == selected]
    return option


def test_generated_right_market_build_and_owner_entry_survive_reopen(profile):
    player = PlayerSession()
    scene = player.new_game("Builder's Crossing", "", "Rin", setup={
        "seed": "housing-promotion-seed",
        "namespace": "homes",
        "config": dict(location_count=3, faction_count=2, npcs_per_faction=2,
                       resource_count=6, quest_count=1),
    })
    cid, aid = scene["campaign_id"], scene["actor_id"]
    home_town = scene["location_id"]
    opening_quote = _offer(scene, HOUSING, action="quote")
    assert opening_quote["parameters"]["right_id"] == "homes__housing_right_01"
    assert not any(option["capability"] == HOUSING and option["parameters"]["action"] == "start"
                   for option in scene["options"])
    quoted = _choose(player, scene, opening_quote)
    assert (quoted["status"], quoted["minutes"]) == ("completed", 0), quoted
    requirements = {entry["kind"]: entry for entry in quoted["result"]["requirements"]}
    assert (requirements["currency"]["key"], requirements["currency"]["required"]) == ("gp", 10)
    timber = requirements["inventory"]
    timber_id = timber["key"]
    assert (timber["required"], timber["available"], _quantity(scene, timber_id)) == (4, 0, 0)
    assert player.get_state()["balances"] == scene["balances"]
    scene = player.get_state()

    for quantity in range(1, 5):
        purchase = _offer(scene, TRADE, action="buy", item_id=timber_id, qty=1)
        assert "Seasoned Timber" in purchase["label"]
        before_gp = scene["balances"]["gp"]
        bought = _choose(player, scene, purchase)
        assert bought["status"] == "completed", bought
        assert bought["result"]["item_id"] == timber_id and bought["result"]["qty"] == 1
        debit = bought["result"]["total"]
        assert debit > 0
        scene = player.get_state()
        assert scene["balances"]["gp"] == pytest.approx(before_gp - debit)
        assert _quantity(scene, timber_id) == quantity

    start = _offer(scene, HOUSING, action="start", right_id=opening_quote["parameters"]["right_id"])
    funded_quote = _choose(player, scene, _offer(scene, HOUSING, action="quote"))
    assert funded_quote["status"] == "completed", funded_quote
    assert start["parameters"]["quote_id"] == funded_quote["result"]["quote_id"]
    assert funded_quote["result"]["quote_id"] != quoted["result"]["quote_id"]
    property_id = funded_quote["result"]["property_id"]
    funded_scene = player.get_state()
    proposal = player.stage_turn(dict(_binding(funded_scene), capability=HOUSING, parameters=start["parameters"]))
    assert player.get_state() == funded_scene
    started = player.approve(proposal["proposal_id"])
    assert (started["status"], started["minutes"]) == ("completed", 0), started
    scene = player.get_state()
    assert scene["balances"]["gp"] == pytest.approx(funded_scene["balances"]["gp"] - 10)
    assert _quantity(scene, timber_id) == 0
    paid_balance = scene["balances"]["gp"]

    housing = PlayerHousingKernel(profile)

    def property_status():
        home, = housing.interact(cid, "options", "character", aid, {})["properties"]
        assert home["property_id"] == property_id
        return home

    home = property_status()
    assert (home["project_status"], home["progress"], home["work_required"]) == ("active", 0, 4)
    reserved = {(entry["resource_kind"], entry["resource_key"]): (entry["amount"], entry["status"])
                for entry in home["commitments"]}
    assert reserved == {("currency", "gp"): (10, "reserved"), ("inventory", timber_id): (4, "reserved")}

    for progress in range(1, 5):
        worked = _choose(player, scene, _offer(scene, HOUSING, action="work", property_id=property_id))
        assert (worked["status"], worked["minutes"]) == ("completed", 240), worked
        scene = player.get_state()
        assert scene["balances"]["gp"] == pytest.approx(paid_balance)
        assert _quantity(scene, timber_id) == 0
        assert property_status()["progress"] == pytest.approx(progress)

    home = property_status()
    assert (home["project_status"], home["status"]) == ("completed", "habitable")
    assert not home["occupied"]
    consumed = {(entry["resource_kind"], entry["resource_key"]): (entry["consumed"], entry["status"])
                for entry in home["commitments"]}
    assert consumed == {("currency", "gp"): (10, "consumed"), ("inventory", timber_id): (4, "consumed")}

    occupied = _choose(player, scene, _offer(scene, HOUSING, action="occupy", property_id=property_id))
    assert (occupied["status"], occupied["minutes"]) == ("completed", 0), occupied
    assert property_status()["occupied"]
    scene = player.get_state()
    assert scene["location_id"] == home_town
    interior = home["interior_location_id"]
    entered = _choose(player, scene, _offer(scene, "actor.move", destination=interior, pace="walk"))
    assert entered["status"] == "completed", entered
    inside = player.get_state()
    assert inside["location_id"] == interior
    _offer(inside, "actor.move", destination=home_town, pace="walk")

    reopened = PlayerSession()
    after = reopened.resume(scene["save_slot_id"])
    for key in ("actor_id", "location_id", "balances", "inventory", "world_time", "expected_revision"):
        assert after[key] == inside[key]
    assert reopened.approve(proposal["proposal_id"]) == started
    assert reopened.get_state() == after
    assert property_status()["occupied"]
