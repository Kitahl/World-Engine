"""Separate physical connectivity and funded supply from live actor eligibility."""

from copy import deepcopy
import json

import pytest

from world_engine.generated_opportunities import site_opportunities
from world_engine.institution_mission_setup import new_game_institution_favor
from world_engine.item_defaults import new_game_items
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.procedural import ProceduralWorldGenerator


def generate(seed, nodes=6, wage=1, **profiles):
    return ProceduralWorldGenerator().generate(
        seed, dict(location_count=3, faction_count=2, npcs_per_faction=2,
                   resource_count=nodes, quest_count=1),
        namespace="remotetown", demographic_profile=new_game_demographics(),
        employment_profile=dict(new_game_employment(), wage_amount=wage), **profiles)


@pytest.mark.parametrize("seed", ["starter-workshop-receipt", "c3-beacon-larch"])
def test_seed_reports_local_and_remote_supply(seed, record_property):
    for count in (6, 1):
        world = generate(seed, count)
        report = world["manifest"]["site_opportunities"]
        assert report == generate(seed, count)["manifest"]["site_opportunities"]
        assert "site_opportunities" not in world["payload"]["_generation"]
        assert len(report) == 3
        assert all(row["free_route"] and row["posted_slots"] and row["stocked_listings"]
                   for row in report)
        assert report[2]["blockers"] == ([] if count == 6 else ["no_gatherable_node"])
        record_property(f"sites_{count}", json.dumps({"seed": seed, "sites": report}))


@pytest.mark.parametrize("seed", ["starter-workshop-receipt", "c3-beacon-larch"])
def test_station_report_matches_generated_owners_without_mutating_the_save(seed):
    for count in (1, 6):
        world = generate(seed, count, item_management_profile=new_game_items(),
                         wildlife_stock_profile="wild_game_v1")
        payload = world["payload"]
        stations = {row["location_id"] for row in payload["economy_producers"]
                    if row["owner_kind"] == "npc"}
        sites = world["manifest"]["site_opportunities"]
        assert stations and stations == {s["location_id"] for s in sites
                                         if s["npc_provisions_station"] == "configured"}
        assert all(s["npc_provisions_station"] in {"configured", "no_local_operator",
                                                   "insufficient_inputs", "producer_limit"} for s in sites)
        assert '"npc_provisions_station":' not in json.dumps(payload)
        assert all("npc_provisions_station" not in s for s in
                   generate(seed, count)["manifest"]["site_opportunities"])


def test_report_does_not_repair_a_blocked_site_or_count_managed_crops():
    p = generate("starter-workshop-receipt")["payload"]
    remote = p["locations"][-1]
    remote["name"] = "Stonehaven"
    for link in p["location_links"]:
        if link["to_id"] == remote["id"]:
            link["metadata"]["travel_closed"] = True
        if link["from_id"] == remote["id"]:
            link["bidirectional"] = False
    for node in p["resource_nodes"]:
        node["metadata"]["crop_profile_v1"] = {}
    for row in p["economy_inventories"]:
        if row["owner_id"] == remote["id"]:
            row["qty"] = 0
    before = deepcopy(p)
    report = site_opportunities(p, p["_generation"]["runtime"]["employment_jobs"][:-1])
    assert report[-1]["blockers"] == ["no_free_route", "no_posted_shift",
                                       "no_stocked_listing", "no_gatherable_node"]
    assert p == before


def test_favor_transfer_cannot_leave_posted_payroll_unfunded():
    seed = "c3-beacon-larch"
    amount = generate(seed)["payload"]["economy_balances"][0]["amount"]
    generate(seed, wage=amount)
    with pytest.raises(ValueError, match="lacks one funded shift after starting transfers"):
        generate(seed, wage=amount, institution_favor_profile=new_game_institution_favor())
    generate(seed, wage=amount - 10, institution_favor_profile=new_game_institution_favor())


def test_hidden_item_cannot_be_recovered_from_an_old_public_observation(tmp_path):
    from test_player_wilderness import _engine, _node_qty, _inventory
    from world_engine.player_wilderness import PlayerWildernessKernel, WildernessError

    engine = _engine(tmp_path)
    wild = PlayerWildernessKernel(engine)
    resource, = wild.observe("c", actor_id="hero")["discoveries"]
    engine.save_item_def("c", "berries", "Private crop", metadata={"hidden": True})
    assert not wild.options("c", actor_id="hero")["targets"]
    assert not wild.observe("c", actor_id="hero")["discoveries"]
    with engine._db() as db:
        for discovery in (resource["discovery_id"], "missing"):
            with pytest.raises(WildernessError) as exc:
                wild.validate_references_db(db, "c", "hero", {"action": "forage", "discovery_id": discovery})
            assert exc.value.code == "WILDERNESS_DISCOVERY_NOT_AVAILABLE"
    with pytest.raises(WildernessError):
        wild.forage("c", actor_id="hero", discovery_id=resource["discovery_id"], qty=1, execution_key="stale")
    assert (_node_qty(engine), _inventory(engine)) == (3, 0)
