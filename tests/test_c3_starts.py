"""Compare actual desktop starts without granting the player any extra resources."""

import secrets
from types import SimpleNamespace

import pytest

import standalone_player
from standalone_player import PlayerError, PlayerSession, _binding
from test_spatial_setup_recovery import _setup, profile
from test_starter_workshop_loop import BUSINESS, CONFIG, NAMESPACE, SEED
from world_engine.player_business import PlayerBusinessKernel


NORMAL_SEED = "5b784bc65371a851fe46786c"


def _actions(scene, action):
    return [o for o in scene["options"] if o["parameters"].get("action") == action]


def _terms(engine, scene):
    return PlayerBusinessKernel(engine).options_for_actor(scene["campaign_id"], scene["actor_id"])


def _choose(player, scene, option):
    staged = player.stage_turn(dict(_binding(scene), capability=option["capability"],
                                    parameters=option["parameters"]))
    return player.approve(staged["proposal_id"])


@pytest.mark.parametrize("normal", [True, False], ids=["ordinary", "explicit"])
def test_generated_start_can_order_and_reach_pickup_route(profile, monkeypatch, normal):
    player = PlayerSession()
    if normal:
        # Control the random seed alone. A nonempty manual setup would bypass the UI defaults.
        monkeypatch.setattr(standalone_player, "secrets", SimpleNamespace(
            token_hex=lambda n: NORMAL_SEED if n == 12 else secrets.token_hex(n)))
    setup = None if normal else _setup("forest")
    scene = player.new_game("Hill town", "", "Rin", setup=setup)
    assert scene["player_name"] == "Rin"
    assert scene["balances"]["gp"] == 75
    assert [(row["name"], row["qty"]) for row in scene["inventory"]] == [("Travel Provisions", 3)]
    assert bool(_actions(scene, "prepare_soil")) == normal
    assert _actions(scene, "work_shift") and _actions(scene, "buy")
    business = _terms(profile, scene)
    sale, = business["acquisition_offers"]
    assert sale["affordable"] and sale["price"] == 25 and _actions(scene, "purchase")
    offer, = business["commissions"]
    assert (offer["quantity"], offer["fee_gp"], offer["wage_gp"], offer["minutes"]) == (2, 8, 2, [30, 30])
    place, = _actions(scene, "place_commission")
    assert place in offer["actions"]
    destination = offer["destination_id"]
    road, = [x for x in scene["exits"] if x["destination_id"] == destination]
    assert road["travel_hours"] == offer["travel_hours"] > 0
    if normal:
        assert road["travel_hours"] > 24
    walk, = [o for o in scene["options"] if o["capability"] == "actor.move"
             and o["parameters"]["destination"] == destination and o["parameters"]["pace"] == "walk"]
    print(NORMAL_SEED if normal else SEED, scene["location"], place["label"], walk["label"])
    receipt = _choose(player, scene, place)
    assert (receipt["status"], receipt["minutes"]) == ("completed", 0)
    order = receipt["result"]
    assert (order["status"], order["quantity"], order["destination_id"], order["paid_gp"]) == (
        "ordered", 2, destination, 0)
    reopened = PlayerSession().resume(scene["save_slot_id"])
    assert _actions(reopened, "prepare_commission")
    assert reopened["balances"] == scene["balances"] and reopened["inventory"] == scene["inventory"]


def test_poor_origin_has_work_and_a_real_funding_blocker(profile):
    player = PlayerSession()
    scene = player.new_game("Hill town", "", "Rin", setup=_setup("forest"), origin={"circumstance": "poor"})
    assert scene["balances"]["gp"] == 1 and _actions(scene, "work_shift")
    terms = _terms(profile, scene)
    offer, = terms["commissions"]
    assert offer["fee_gp"] == 8 and offer["actions"] == []
    assert offer["guidance"] in scene["production"]
    assert not _actions(scene, "place_commission") and not _actions(scene, "purchase")
    assert not player.pending()


def test_disabled_start_and_unsupported_terrain_leave_existing_slot_alone(profile):
    player = PlayerSession()
    setup = dict(_setup("forest"), enable_starter_business_offer=False)
    scene = player.new_game("Hill town", "", "Rin", setup=setup)
    assert not _terms(profile, scene)["commissions"]
    assert not _actions(scene, "purchase") and not _actions(scene, "prepare_soil")
    with pytest.raises(PlayerError, match="another seed"):
        player.new_game("Dry steppe", "", "Rin", setup=_setup("plains"))
    reopened = PlayerSession().resume(scene["save_slot_id"])
    for key in ("campaign_id", "actor_id", "expected_revision", "inventory", "balances", "world_time"):
        assert reopened[key] == scene[key]
    assert not _terms(profile, reopened)["commissions"]


def test_legacy_sale_reopens_without_adding_a_commission(profile):
    # A promoted v1 offer on today's engine exercises the previous content contract.
    profile.ensure_campaign("legacy", "Former workshop", "1492-01-01T00:00:00+00:00")
    staged = profile.stage_generated_world(
        "legacy", "generated", SEED, CONFIG, namespace=NAMESPACE,
        starter_business_profile={"contract": "starter_business_sale_v1"})
    actor = staged["generation"]["payload"]["characters"][0]["id"]
    assert profile.author_validate("legacy", "generated")["valid"]
    assert profile.author_dry_run("legacy", "generated", days=1)["passed"]
    assert profile.author_promote("legacy", "generated")["status"] == "promoted"
    profile.ensure_save_slot_for_campaign("legacy", active_character_id=actor, activate=True)
    slot = profile.get_active_save_slot()["slot_id"]
    before = profile.get_campaign("legacy")
    for _ in range(2):
        state = PlayerSession().resume(slot)
        assert any(o["capability"] == BUSINESS for o in _actions(state, "purchase"))
        assert not _terms(profile, state)["commissions"] and not _actions(state, "place_commission")
        assert profile.get_campaign("legacy") == before
