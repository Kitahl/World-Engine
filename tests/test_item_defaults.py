"""Focused later-run checks for digest-bound current new-game item defaults."""

from copy import deepcopy

import pytest

from world_engine.item_defaults import ITEM_PROFILE, new_game_items, prepare_generated_items


def test_prepare_generated_items_moves_authored_provisions_without_minting_stock():
    payload = {
        "items": [{"id": "new__item_provisions", "tags": ["crafted", "consumable"]}],
        "npcs": [{"id": "new__npc_01", "location": "home"}],
        "economy_inventories": [{"owner_kind": "location", "owner_id": "home", "item_id": "new__item_provisions", "qty": 2.0, "metadata": {}}],
    }
    before = sum(row["qty"] for row in payload["economy_inventories"])
    prepare_generated_items(payload, new_game_items())
    after = sum(row["qty"] for row in payload["economy_inventories"])
    npc_row = next(row for row in payload["economy_inventories"] if row["owner_kind"] == "npc")

    assert new_game_items() == {"contract": ITEM_PROFILE}
    assert before == after
    assert npc_row["qty"] == 1.0
    assert npc_row["metadata"]["starter_item_profile"] == ITEM_PROFILE


def test_prepare_generated_items_does_not_create_stock_when_location_is_empty():
    payload = {
        "items": [{"id": "new__item_provisions", "tags": ["consumable"]}],
        "npcs": [{"id": "new__npc_01", "location": "home"}],
        "economy_inventories": [{"owner_kind": "location", "owner_id": "home", "item_id": "new__item_provisions", "qty": 0.0, "metadata": {}}],
    }
    before = deepcopy(payload)
    prepare_generated_items(payload, new_game_items())

    assert payload == before


def test_current_human_profile_makes_only_generated_citizen_hunger_recur():
    payload = {
        "items": [{"id": "new__item_provisions", "tags": ["consumable"]}],
        "archetypes": [{"id": "new__archetype_citizen", "needs": {
            "hunger": {"value": 35, "baseline": 35, "drift_per_day": 0.08, "curve": "threshold"},
        }}],
        "npcs": [],
        "economy_inventories": [],
    }

    prepare_generated_items(payload, new_game_items())

    assert payload["archetypes"][0]["needs"]["hunger"] == {
        "value": 35.0, "baseline": 100.0, "drift_per_day": 0.5, "curve": "threshold",
    }


def _town():
    food = "site__item_provisions"
    return {
        "items": [{"id": food, "tags": ["consumable"]}, {"id": "grain"}],
        "locations": [{"id": "home"}],
        "npcs": [{"id": "keeper", "location": "home", "hp": 4}],
        "economy_producers": [],
        "economy_inventories": [
            {"owner_kind": "location", "owner_id": "home", "item_id": "grain", "qty": 2},
        ],
        "recipes": [
            {"id": "cook", "inputs": {"game": 1}, "output_item_id": food,
             "metadata": {"player_craftable": True}},
            {"id": "mill", "inputs": {"grain": 2}, "output_item_id": food,
             "metadata": {"economy_recipe": True, "player_craftable": True}},
        ],
    }


@pytest.mark.parametrize("override", [
    {"stats": {"wilderness_creature": True}}, {"stats": {"animal_husbandry": {}}},
    {"hp": 0}, {"status": "dead"}, {"stats": {"hidden": True}},
])
def test_station_needs_a_living_visible_local_operator(override):
    town = _town()
    town["npcs"][0].update(override)
    before = deepcopy(town)
    assert prepare_generated_items(town, new_game_items()) == {"home": "no_local_operator"}
    assert town == before


@pytest.mark.parametrize("override", [
    {"qty": 1.9999999999}, {"qty": float("inf")}, {"metadata": {"hidden": True}},
    {"owner_id": "another_town"},
])
def test_no_station_can_draw_private_remote_or_insufficient_stock(override):
    town = _town()
    town["economy_inventories"][0].update(override)
    before = deepcopy(town)
    assert prepare_generated_items(town, new_game_items()) == {"home": "insufficient_inputs"}
    assert town == before


def test_station_uses_designated_recipe_regardless_of_order_and_supports_old_single_recipe():
    for legacy in (False, True):
        town = _town()
        if legacy:
            town["recipes"] = town["recipes"][1:]
            town["recipes"][0].pop("metadata")
        assert prepare_generated_items(town, new_game_items()) == {"home": "configured"}
        producer, = town["economy_producers"]
        assert (producer["recipe_id"], producer["owner_id"]) == ("mill", "keeper")
        assert [r["qty"] for r in town["economy_inventories"]] == [0, 2]


def test_station_ambiguity_missing_recipe_and_capacity_never_spend_grain():
    town = _town()
    town["recipes"][0]["metadata"]["economy_recipe"] = True
    with pytest.raises(ValueError, match="only one provisions recipe"):
        prepare_generated_items(town, new_game_items())
    town = _town()
    town["recipes"].pop()
    assert prepare_generated_items(town, new_game_items()) == {"home": "no_economy_recipe"}
    town = _town()
    town["economy_producers"] = [{"id": str(i)} for i in range(20)]
    before = deepcopy(town)
    assert prepare_generated_items(town, new_game_items()) == {"home": "producer_limit"}
    assert town == before
