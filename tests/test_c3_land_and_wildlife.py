"""Compare a generated farm and wildlife site with an otherwise equal opt-out."""

import pytest

from standalone_player import PlayerSession, _binding
from test_c3_remote_start import WILDERNESS, _quantity, _resources
from test_c3_starts import _actions, _choose
from test_spatial_setup_recovery import _setup, profile


@pytest.mark.parametrize("farm", [True, False])
@pytest.mark.parametrize("wildlife", [True, False])
def test_forest_work_and_observation_after_reopen(profile, farm, wildlife):
    setup = dict(_setup("forest"), enable_starter_farm=farm,
                 enable_wildlife_stock=wildlife, enable_starter_business_offer=False)
    player = PlayerSession()
    scene = player.new_game("Wind River", "", "Rin", setup=setup)
    assert scene["balances"]["gp"] == 75 and scene["player_name"] == "Rin"
    assert bool(_actions(scene, "prepare_soil")) == farm
    assert not _actions(scene, "place_commission")
    survey_choice, = _actions(scene, "observe_wildlife")
    survey = _choose(player, scene, survey_choice)
    assert survey["status"] == "completed"
    for name in ("Wild game", "Hunting bird"):
        assert (name in survey["summary"]) == wildlife, survey["summary"]
    current = player.get_state()
    if farm:
        field, = _actions(current, "prepare_soil")
        prepared = _choose(player, current, field)
        assert prepared["status"] == "completed" and prepared["minutes"] > 0
        current = player.get_state()
        assert not _actions(current, "prepare_soil")
        with profile._db() as db:
            cycle, = db.execute("SELECT owner_id,phase FROM economy_crop_cycles WHERE campaign_id=?",
                                (scene["campaign_id"],))
            assert tuple(cycle) == (scene["actor_id"], "prepared")
    assert not _actions(current, "hunt")
    scout, = _actions(current, "observe")
    observed = _choose(player, current, scout)
    assert observed["status"] == "completed"
    game = [target for target in observed["result"]["discoveries"] if target["name"] == "Wild game"]
    before = player.get_state()
    bridge = PlayerSession(bridge=True)
    hunt_offers = bridge.get_state(WILDERNESS, query="Hunt Wild game")["options"]
    assert bool(game) == bool(hunt_offers) == wildlife
    if wildlife:
        target, = game
        hunt, = hunt_offers
        assert hunt in _actions(before, "hunt")
        assert hunt["parameters"] == {"action": "hunt", "discovery_id": target["discovery_id"], "qty": 1}
        game_id = target["item_id"]
        stock_before, = [qty for name, qty in _resources(profile, before) if name == "Wild game"]
        assert stock_before >= 1 and _quantity(before, game_id) == 0
        proposal = bridge.stage_turn(dict(_binding(before), capability=WILDERNESS, parameters=hunt["parameters"]))
        assert player.get_state() == before
        harvested = player.approve(proposal["proposal_id"])
        assert (harvested["status"], harvested["minutes"]) == ("completed", 60)
        result = harvested["result"]
        assert (result["method"], result["item_id"], result["qty"], result["inventory_qty"]) == ("hunt", game_id, 1, 1)
        current = player.get_state()
        assert _quantity(current, game_id) == 1 and current["balances"] == before["balances"]
        stock_after, = [qty for name, qty in _resources(profile, current) if name == "Wild game"]
        # Regrowth and predation can run during the hour. Check the committed
        # stock reported by the hunt rather than assuming they were idle.
        assert stock_after == pytest.approx(result["remaining_qty"])
        assert 0 <= stock_after < stock_before
        assert player.approve(proposal["proposal_id"]) == harvested
        assert player.get_state() == current
        assert ("Wild game", stock_after) in _resources(profile, current)
    else:
        assert not _actions(before, "hunt")
        assert not any(name == "Wild game" for name, _ in _resources(profile, before))
        current = before

    reopened = PlayerSession()
    after = reopened.resume(scene["save_slot_id"])
    for key in ("actor_id", "location_id", "balances", "inventory", "world_time", "expected_revision"):
        assert after[key] == current[key]
    assert not _actions(after, "prepare_soil")
    assert not _actions(after, "place_commission")
    if wildlife:
        assert reopened.approve(proposal["proposal_id"]) == harvested
        assert _quantity(after, game_id) == 1
        assert ("Wild game", stock_after) in _resources(profile, after)
        craft, = [option for option in _actions(after, "craft")
                  if option["label"].startswith("Craft Travel Provisions ·")]
        cooked = _choose(reopened, after, craft)
        assert (cooked["status"], cooked["minutes"]) == ("completed", 60)
        assert cooked["result"]["success"]
        consumed, = cooked["result"]["inputs"]
        assert (consumed["item_id"], consumed["quantity"]) == (game_id, 1)
        output = cooked["result"]["output"]
        assert (output["name"], output["quantity"]) == ("Travel Provisions", 1)
        meal_saved = PlayerSession().resume(scene["save_slot_id"])
        assert _quantity(meal_saved, game_id) == 0
        assert _quantity(meal_saved, output["item_id"]) == _quantity(after, output["item_id"]) + 1
