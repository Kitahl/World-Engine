"""Separate new-game autonomy from player needs and verify the selected save."""
import json
import pytest

from standalone_player import PlayerSession
from test_c3_starts import _actions, _choose
from test_living_expansion_bootstrap import setup_request, source_payload
from test_spatial_setup_recovery import profile


@pytest.mark.parametrize("items", [False, True])
@pytest.mark.parametrize("survival", [False, True])
def test_profiles_independent_at_desktop_and_reopen(profile, items, survival):
    setup = dict(setup_request(), enable_autonomous_items=items, enable_survival=survival)
    player = PlayerSession()
    scene = player.new_game("Riverlands", "", "Ivo", setup=setup)
    cid = scene["campaign_id"]
    original = source_payload(profile, cid)
    generation = json.loads(original)["_generation"]
    assert bool(generation.get("item_management_profile")) == items
    assert bool(generation.get("survival_profile")) == survival
    assert generation["civilization_profile"]
    with profile._db() as db:
        count = db.execute("SELECT COUNT(*) FROM item_strategy_production_policies WHERE campaign_id=?",
                           (cid,)).fetchone()[0]
    assert bool(count) == items
    food = next(item for item in scene["inventory"] if item["name"] == "Travel Provisions")
    meals = [o for o in _actions(scene, "consume") if o["parameters"]["item_id"] == food["item_id"]]
    assert bool(meals) == survival
    if meals:
        assert _choose(player, scene, meals[0])["status"] == "completed"
    reopened = PlayerSession().resume(scene["save_slot_id"])
    assert reopened["campaign_id"] == cid and reopened["actor_id"] == scene["actor_id"]
    assert reopened["player_name"] == "Ivo"
    assert reopened["needs"]["enabled"] == survival
    remaining = next(item for item in reopened["inventory"] if item["item_id"] == food["item_id"])
    assert remaining["qty"] == food["qty"] - int(survival)
    assert source_payload(profile, cid) == original
