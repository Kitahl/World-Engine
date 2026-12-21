from datetime import datetime

from world_engine.engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_survival import PlayerSurvivalKernel
from world_engine.spatial import preview_actor_travel
from standalone_options import travel_options
import pytest


def world(path, **metadata):
    e = WorldEngine(path)
    e.ensure_campaign("c", "Travel", "2020-01-01T00:00:00+00:00")
    e.upsert_location("c", "home", "Home")
    e.upsert_location("c", "road", "Road")
    e.upsert_character("c", "hero", "Hero", location="home")
    e.save_location_link("c", "home", "road", travel_hours=1, metadata=metadata)
    e.save_item_def("c", "pack", "Pack", metadata={"travel_weight_kg": 15})
    e.set_inventory_item("c", "character", "hero", "pack", 2)
    PlayerSurvivalKernel(e).configure("c", "hero")
    e.resolve_turn("c", mode="capabilities")
    return e


def move(e, key, **opts):
    return e.resolve_turn("c", actor_kind="character", actor_id="hero",
        intents=[{"type":"move","parameters":{"destination":"road", **opts}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key)


def preview(e):
    return preview_actor_travel(e, "c", "character", "hero", "road")


def balances(e):
    with e._db() as db:
        return [EconomyKernel(e)._balance_db(db, "c", kind, who, "gp")
                for kind, who in [("character","hero"), ("location","road")]]


def test_pace_toll_and_fatigue_roundtrip(tmp_path):
    path = tmp_path / "trip.db"
    e = world(path, travel_toll_gp=3, route_kind="trail", terrain="forest", secret="private-test")
    with e._write_db() as db:
        EconomyKernel(e)._set_balance_db(db, "c", "character", "hero", "gp", 10)
    before = e.get_campaign("c")["world_time"]
    q = preview(e)
    assert "private-test" not in str(q)
    assert q["legs"][0]["route_kind"] == "trail" and q["legs"][0]["terrain"] == "forest"
    options = travel_options(e, "c", "hero", "home", [{"destination_id":"road","destination_name":"Road"}], [])
    assert [p["minutes"] for p in q["pace_options"]] == [60,94,57]
    assert len(options) == 3 and "toll 3 gp" in options[2]["label"]
    assert balances(e) == [10,0] and e.get_campaign("c")["world_time"] == before
    params = options[2]["parameters"]
    completed = move(e, "run", **params)
    assert completed["status"] == "completed"
    assert completed["steps"][0]["result"]["journey"]["paid_toll_gp"] == 3
    e = WorldEngine(path)
    assert e.get_character("c", "hero")["location"] == "road"
    after = e.get_campaign("c")["world_time"]
    assert (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() == 57*60
    with e._db() as db:
        assert 20 <= PlayerSurvivalKernel(e)._state_db(db, "c", "hero")["fatigue"] < 21
    move(e, "run", **params)
    assert balances(e) == [7,3] and e.get_campaign("c")["world_time"] == after


def test_border_access_insufficient_funds_and_stale_price(tmp_path):
    e = world(tmp_path / "blocked.db", travel_permit_item="pass", travel_toll_gp=3)
    before = e.get_campaign("c")["world_time"]
    assert not preview(e)["access_allowed"]
    assert move(e, "denied", pace="walk", accepted_toll_gp=3)["status"] != "completed"
    e.save_item_def("c","pass","Pass")
    e.set_inventory_item("c","character","hero","pass",1)
    assert preview(e)["access_allowed"]
    assert move(e, "broke", pace="walk", accepted_toll_gp=3)["status"] != "completed"
    with e._write_db() as db:
        EconomyKernel(e)._set_balance_db(db, "c", "character", "hero", "gp", 10)
    assert move(e, "stale", pace="walk", accepted_toll_gp=1)["status"] != "completed"
    assert move(e, "unspecified")["status"] != "completed"
    assert balances(e) == [10,0]
    assert e.get_campaign("c")["world_time"] == before and e.get_character("c","hero")["location"] == "home"
    assert move(e, "walk", pace="walk", accepted_toll_gp=3)["status"] == "completed"
    assert balances(e) == [7,3]


@pytest.mark.parametrize("kind,terrain", [("road","plains"), ("river","water"), ("trail","forest"),
                                          ("off_road","hills")])
def test_public_map_leg_preview_and_committed_arrival(tmp_path, kind, terrain):
    e = world(tmp_path / "route.db", route_kind=kind, terrain=terrain, distance_miles=1.0)
    before = e.get_campaign("c")["world_time"]
    turn = e.resolve_turn("c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key="preview",
        intents=[{"capability":"space.route", "parameters":{"mode":"travel","destination":"road"}}])
    assert turn["status"] == "completed", turn.get("steps")
    result = turn["steps"][0]["result"]
    leg, = result["legs"]
    assert (leg["route_kind"],leg["terrain"]) == (kind,terrain)
    assert result["distance_complete"] and result["distance_miles"] == leg["distance_miles"] == 1
    assert result["default_minutes"] == leg["travel_hours"] * 60 == 60
    assert e.get_campaign("c")["world_time"] == before
    assert move(e, "travel", pace="walk")["status"] == "completed"
    e = WorldEngine(e.db_path)
    assert e.get_character("c","hero")["location"] == leg["to"]
    assert (datetime.fromisoformat(e.get_campaign("c")["world_time"]) -
            datetime.fromisoformat(before)).total_seconds() == 3600


def test_closed_frontier_and_free_interior(tmp_path):
    e = world(tmp_path / "barrier.db", travel_closed=True)
    before = e.get_campaign("c")["world_time"]
    assert not preview(e)["travel_supported"]
    assert move(e,"blocked",pace="run")["status"] != "completed"
    assert e.get_character("c","hero")["location"] == "home"
    e.save_location_link("c","home","road", travel_hours=0, metadata={"route_kind":"interior"})
    assert move(e,"enter",pace="walk")["status"] == "completed"
    assert e.get_campaign("c")["world_time"] == before
