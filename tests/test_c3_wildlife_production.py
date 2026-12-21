"""A second way to cook provisions must not switch off town production."""

import json

import pytest

from standalone_player import PlayerSession
from test_living_expansion_bootstrap import setup_request, source_payload
from test_living_world_defaults_v11 import _inventory_totals
from test_spatial_setup_recovery import profile


def _start(engine, *, wildlife, items):
    setup = dict(setup_request(), enable_autonomous_items=items, enable_wildlife_stock=wildlife,
                 enable_starter_farm=True, enable_starter_business_offer=True, enable_institution_favor=True)
    scene = PlayerSession().new_game("Riverlands", "", "Ivo", setup=setup)
    cid = scene["campaign_id"]
    payload = json.loads(source_payload(engine, cid))
    recipes = {row["id"]: row for row in payload["recipes"]}
    grain = recipes["living__recipe_provisions"]
    assert grain["inputs"] == {"living__item_grain": 2}
    assert ("living__recipe_cook_game" in recipes) == wildlife
    if wildlife:
        game = recipes["living__recipe_cook_game"]
        assert game["output_item_id"] == grain["output_item_id"]
        assert game["inputs"] == {"living__item_wild_game": 1}
        assert game["metadata"]["player_craftable"]
        assert "autonomous_crafting" not in game["metadata"]
        raptor, = [npc for npc in payload["npcs"] if npc.get("stats", {}).get("wilderness_creature")]
        assert not any(row["owner_kind"] == "npc" and row["owner_id"] == raptor["id"]
                       and row["item_id"] == grain["output_item_id"] for row in payload["economy_inventories"])

    with engine._db() as db:
        if wildlife:
            assert not db.execute(
                "SELECT 1 FROM item_actor_profiles WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?",
                (cid, raptor["id"]),
            ).fetchone()
        policies = db.execute(
            "SELECT producer_id, npc_id, item_id FROM item_strategy_production_policies "
            "WHERE campaign_id=? AND enabled=1", (cid,)
        ).fetchall()
    assert bool(policies) == items, (wildlife, items)
    stations = {row["id"]: row for row in payload["economy_producers"] if row["owner_kind"] == "npc"}
    assert {row["producer_id"] for row in policies} == set(stations)
    assert ("autonomous_crafting" in grain["metadata"]) == items
    for policy in policies:
        station = stations[policy["producer_id"]]
        assert station["recipe_id"] == grain["id"]
        assert station["owner_id"] == policy["npc_id"]
        assert policy["item_id"] == grain["output_item_id"]

    day = engine.advance_world(cid, 1440, "First day of town production")
    assert (day["simulation"]["item_strategy_production_started"] > 0) == items
    if wildlife and items:
        # The first hourly decision starts a one-batch-per-day clock. A rate
        # change alone does not prove that a station consumed grain.
        engine.advance_world(cid, 1440, "Finish a batch at the NPC station")
        with engine._db() as db:
            batches = [json.loads(row[0]) for row in db.execute(
                "SELECT payload_json FROM events WHERE campaign_id=? AND event_type='economy_production'",
                (cid,),
            )]
        assert any(batch["producer_id"] in stations and batch["recipe_id"] == grain["id"]
                   and batch["last_batch"]["inputs"] == grain["inputs"]
                   and batch["last_batch"]["output_item_id"] == grain["output_item_id"]
                   and batch["last_batch"]["output_qty"] == 1 for batch in batches)
    reopened = PlayerSession().resume(scene["save_slot_id"])
    assert reopened["campaign_id"] == cid and reopened["actor_id"] == scene["actor_id"]
    assert json.loads(source_payload(engine, cid)) == payload
    totals = _inventory_totals(payload)
    return set(stations), {item: totals[item] for item in (*grain["inputs"], grain["output_item_id"])}


def test_wildlife_preserves_generated_provisions_stations(profile):
    # Keep the seed, setting and other desktop switches fixed for all three starts.
    stations, stock = _start(profile, wildlife=True, items=True)
    ordinary, ordinary_stock = _start(profile, wildlife=False, items=True)
    _, disabled_stock = _start(profile, wildlife=True, items=False)
    assert stations == ordinary
    assert stock == pytest.approx(ordinary_stock)
    assert stock == pytest.approx(disabled_stock)
