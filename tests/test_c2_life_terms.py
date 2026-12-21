"""C2 review terms describe the selected action and its resource direction."""

import pytest

from standalone_options import local_options
from standalone_presentation import choice_details, public_choice
from test_player_wilderness import _engine, _inventory, _node_qty, _turn
from world_engine.player_wilderness import PlayerWildernessKernel


@pytest.mark.parametrize(("cap", "action", "label", "cost", "risk"), [
    ("player.wilderness.interact", "maintain_pasture", "Maintain pasture · South meadow",
     "up to 1 unit", "Available room"),
    ("player.wilderness.interact", "train_animal", "Train Doe",
     "No direct item or coin cost", "today's attempt"),
    ("player.wilderness.interact", "damage_habitat", "Damage habitat · Trout stock",
     "No direct item or coin cost", "stops the site's resource regrowth"),
    ("player.farming.interact", "harvest", "Field · Harvest · Grain",
     "Receive harvested crops", "reduce yield"),
    ("player.farming.interact", "pause", "Field · Pause · Grain",
     "earned production credit", "stops accruing production time"),
    ("player.construction.interact", "pause", "Pause construction · Shed",
     "Keeps committed resources", "resume the project"),
    ("player.housing.interact", "occupy", "Occupy Cottage",
     "No direct item or coin cost", "one home"),
    ("player.companions.interact", "dismiss", "Dismiss Guide",
     "joining fee is nonrefundable", "ends following"),
    ("player.social.interact", "retire", "Retire and continue as Ada · pass on funds and transferable supplies",
     "after settling applicable debt, tax and credit", "changes the character"),
    ("institutions.interact", "cancel_work_shift", "Cancel shift · Milling",
     "forgo its completion pay", "elapsed time"),
    ("institutions.interact", "resume_work_shift", "Collect pay · Milling",
     "Collect the wage already owed", "employer lacks funds"),
])
def test_review_terms_show_debits_transfers_and_consequences(cap, action, label, cost, risk):
    option = dict(capability=cap, label=label,
                  parameters=dict(action=action, cost=999, wage_amount=888, target_id="private-canary"))
    details = choice_details(option)
    assert cost in details["cost"]
    assert risk in details["risk"]
    assert all(marker not in str(details) for marker in ("999", "888", "private-canary"))


def test_social_attempt_with_barter_keeps_payment_conditional():
    cap = "player.social.interact"
    option = dict(capability=cap, label="Negotiate with Ada · 2 Rope for 1 Bread",
                  parameters=dict(action="attempt", approach="negotiate", offer_id="private-canary"))
    details = choice_details(option)
    assert details["cost"] == "On agreement, give 1 Bread and receive 2 Rope"
    assert "can fail" in details["risk"]
    assert "private-canary" not in str(details)


def test_named_barter_uses_provider_quantities_even_when_names_look_like_terms(tmp_path, monkeypatch):
    from test_social_lifecycle import _world, _inventory
    from test_commission_delivery import _desktop
    engine, _ = _world(tmp_path)
    engine.upsert_npc("c", "ada", "Ada", location="town", stats={"social_dc": 5, "social_offers": [
        dict(id="deal", approach="negotiate", item_id="rope", qty=2, exchange_item_id="voucher")]})
    engine.save_item_def("c", "rope", "Rope")
    engine.save_item_def("c", "voucher", "Voucher for 99 Apples")
    engine.set_inventory_item("c", "npc", "ada", "rope", 2)
    engine.set_inventory_item("c", "character", "hero", "voucher", 1)
    player, scene = _desktop(engine, tmp_path, monkeypatch)
    offer, = [o for o in scene["options"] if o["parameters"].get("offer_id") == "deal"]
    assert choice_details(offer)["cost"] == "On agreement, give 1 Voucher for 99 Apples and receive 2 Rope"
    assert "give 99 Apples" not in choice_details(dict(offer, review={}))["cost"]
    assert _inventory(engine, "character", "hero") == {"voucher": 1}
    from standalone_player import _binding
    request = dict(_binding(scene), capability=offer["capability"], parameters=offer["parameters"])
    receipt = player.approve(player.stage_turn(request)["proposal_id"])
    assert receipt["status"] == "completed"
    assert _inventory(engine, "character", "hero") == {"rope": 2}
    assert _inventory(engine, "npc", "ada") == {"voucher": 1}


@pytest.mark.parametrize("method", ["Log", "Mine", "Excavate", "Quarry"])
def test_resource_uses_public_quantity(method):
    terms = choice_details(dict(capability="player.wilderness.interact",
                                label=f"{method} · 1 Timber · 60 min",
                                parameters=dict(action="harvest", qty=999)))
    assert terms["target"] == "Timber"
    assert "1 unit of Timber" in terms["cost"]


def test_companion_wage_keeps_visible_amount_and_explains_who_pays():
    cap = "player.companions.interact"
    option = dict(capability=cap, label="Assign Guide · Watch duty · 60 min · 2 gp",
                  parameters=dict(action="accept_duty", job_id="private-canary"))
    details = choice_details(option)
    assert details["cost"] == "Companion wage · 2 gp per 60 min shift"
    assert "employer's later payment to the companion" in details["next_step"]
    assert "pauses following" in details["risk"]


def test_harvest_review_matches_stock_transfer_in_a_disposable_save(tmp_path):
    engine = _engine(tmp_path)
    PlayerWildernessKernel(engine).observe("c", actor_id="hero")
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    cap = "player.wilderness.interact"
    choices, *_ = local_options(engine, slot, {cap}, [], [])
    [offer] = [option for option in choices
               if option["capability"] == cap and option["parameters"]["action"] == "harvest"]
    details = choice_details(public_choice(engine, "c", "hero", offer, offer["parameters"]))
    assert details["target"] == "Berries"
    assert details["cost"] == "Receive 1 unit of Berries from the site if enough stock remains."
    assert details["time"] == "60 min"
    assert "berry_patch" not in str(details)
    assert (_node_qty(engine), _inventory(engine)) == (3, 0)

    turn = _turn(engine, offer["parameters"], "c2-life-harvest")
    assert turn["status"] == "completed", turn
    result = turn["steps"][0]["result"]
    assert (result["qty"], result["duration_minutes"]) == (1, 60)
    assert (_node_qty(engine), _inventory(engine)) == (2, 1)
