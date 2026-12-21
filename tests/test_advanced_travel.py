from datetime import datetime, timedelta

import pytest

from standalone_options import travel_options
from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine


def setup_trip(tmp_path, meta):
    e = WorldEngine(tmp_path / "trip.db")
    e.ensure_campaign("c", "Travel", "2020-01-01T00:00:00+00:00")
    e.upsert_location("c", "home", "Home")
    e.upsert_location("c", "road", "Road")
    e.upsert_character("c", "hero", "Hero", location="home")
    e.save_location_link("c", "home", "road", travel_hours=1, metadata=meta)
    e.resolve_turn("c", mode="capabilities")
    with e._write_db() as db:
        EconomyKernel(e)._set_balance_db(db, "c", "character", "hero", "gp", 20)
    return e


def turn(e, key, cap, **params):
    return e.resolve_turn(
        "c", actor_kind="character", actor_id="hero",
        enforce_pbem=True, pbem_policy_enabled=False,
        idempotency_key=key,
        intents=[{"capability": cap, "parameters": params}],
    )


def completed(response):
    assert response["status"] == "completed", response
    return response["steps"][0]["result"]


def preview(e, key, destination="road"):
    result = completed(turn(
        e, key, "space.route", mode="travel", destination=destination
    ))
    return result["pace_options"]


def option(options, pace):
    matches = [o for o in options if o["pace"] == pace]
    assert len(matches) == 1, options
    return matches[0]


def state(e):
    with e._db() as db:
        economy = EconomyKernel(e)
        hero = economy._balance_db(db, "c", "character", "hero", "gp")
        road = economy._balance_db(db, "c", "location", "road", "gp")
    return (
        e.get_character("c", "hero")["location"],
        datetime.fromisoformat(e.get_campaign("c")["world_time"]),
        hero, road,
    )


@pytest.mark.parametrize("mode,minutes", [
    ("sneak", 90), ("crawl", 150), ("climb", 120), ("jump", 75),
    ("swim", 105), ("dive", 135), ("mount", 39), ("vehicle", 30),
    ("ship", 45), ("transit", 36),
])
def test_authored_transport(tmp_path, mode, minutes):
    method = {"mode": mode}
    gear = mode in {"mount", "vehicle", "ship"}
    if gear:
        method["item_id"] = "pony"
    if mode == "transit":
        method["fare_gp"] = 4
    due = 2 + method.get("fare_gp", 0)
    e = setup_trip(tmp_path, {
        "travel_modes_only": True,
        "travel_modes": [method],
        "travel_toll_gp": 2,
    })
    before = state(e)
    assert before[0] == "home"
    assert before[2] == 20

    if gear:
        e.save_item_def("c", "pony", "Pony")
        missing = preview(e, "without-gear")
        assert not any(o["pace"] == mode for o in missing)
        assert state(e) == before
        e.set_inventory_item("c", "character", "hero", "pony", 1)

    options = preview(e, "route")
    assert option(options, mode)["minutes"] == minutes
    assert not any(o["pace"] in {"walk", "run", "cautious"} for o in options)

    choices = travel_options(
        e, "c", "hero", "home",
        [dict(destination_id="road", destination_name="Road")], [],
    )
    params = [
        c["parameters"] for c in choices
        if c["parameters"].get("pace") == mode
    ]
    assert len(params) == 1
    assert params[0]["destination"] == "road"
    assert params[0]["accepted_toll_gp"] == due
    assert state(e) == before

    for key, invalid in [
        ("legacy", {"destination": "road", "accepted_toll_gp": 2}),
        ("walk", {"destination": "road", "pace": "walk", "accepted_toll_gp": 2}),
        ("stale", {**params[0], "accepted_toll_gp": 2 if due > 2 else 1}),
    ]:
        denied = turn(e, key, "actor.move", **invalid)
        assert denied["status"] != "completed"
        assert state(e) == before

    completed(turn(e, "travel", "actor.move", **params[0]))
    after = state(e)
    assert after == (
        "road", before[1] + timedelta(minutes=minutes),
        before[2] - due, before[3] + due,
    )
    assert sum(after[2:]) == sum(before[2:])

    reopened = WorldEngine(tmp_path / "trip.db")
    assert state(reopened) == after
    replay = turn(reopened, "travel", "actor.move", **params[0])
    assert replay["status"] in {"completed", "replayed"}
    assert state(reopened) == after


def test_scout_shortcut_and_retreat(tmp_path):
    e = setup_trip(tmp_path, {
        "travel_shortcut_minutes": 15,
        "travel_disorient": True,
    })
    before = state(e)
    assert not any(o["pace"] == "shortcut" for o in preview(e, "unscouted"))
    assert state(e) == before

    scout = completed(turn(e, "scout", "player.wilderness.interact", action="observe"))
    assert scout["shortcuts_discovered"] == 1 and scout["revision"] is not None
    scouted = state(e)
    shortcut = option(preview(e, "scouted"), "shortcut")
    assert state(e) == scouted
    assert 0 < shortcut["minutes"] < 60

    lost = completed(turn(
        e, "out", "actor.move", destination="road",
        pace="shortcut", accepted_toll_gp=0,
    ))
    assert lost["journey"]["navigation"] == "lost"
    arrived = state(e)
    assert arrived == (
        "road", scouted[1] + timedelta(minutes=shortcut["minutes"]),
        *scouted[2:],
    )

    reopened = WorldEngine(tmp_path / "trip.db")
    retreat = option(preview(reopened, "reverse", "home"), "retreat")
    assert state(reopened) == arrived
    assert retreat["minutes"] > 0
    back = completed(turn(
        reopened, "back", "actor.move", destination="home",
        pace="retreat", accepted_toll_gp=0,
    ))
    assert back["journey"]["navigation"] == "retreated"
    assert state(reopened) == (
        "home", arrived[1] + timedelta(minutes=retreat["minutes"]),
        *arrived[2:],
    )


def test_generated_geometry_indirect_public_travel(tmp_path):
    from itertools import pairwise
    import math
    from statistics import mode
    from mapwright import Biome
    from world_engine.spatial import build_original_world, promote_spatial_package_db

    places = [dict(id=f"site{i}", name=f"Site {i}", region="land", x=i, y=i % 2) for i in range(5)]
    generated = build_original_world(
        places, seed="travel", namespace="travel", width=32, height=24, miles_per_unit=0.1,
        config={"template": "peninsula", "cell_area": 12},
    )
    spatial = generated["spatial"]
    path = tmp_path / "map.sqlite3"
    e = WorldEngine(path)
    e.ensure_campaign("c", "Map", "2020-01-01T00:00:00+00:00")
    for place in places:
        e.upsert_location("c", place["id"], place["name"])
    for link in generated["location_links"]:
        e.save_location_link("c", **link)
    e.upsert_character("c", "hero", "Hero", location="site0")
    with e._write_db() as db:
        promote_spatial_package_db(db, "c", spatial)
        for place in places:
            db.execute("INSERT OR IGNORE INTO spatial_discoveries VALUES ('c','hero',?,?,'{}')",
                       (place["id"], e._now()))
    previewed = completed(turn(e, "map", "space.route", mode="travel", destination="site4"))
    assert previewed["path"] == ["site0", "site2", "site4"]
    assert previewed["distance_complete"] and previewed["hops"] == 2
    measured = 0
    cells = spatial["atlas"]["terrain"]["cells"]
    for leg in previewed["legs"]:
        route = next(r for r in spatial["routes"] if r["id"] == leg["spatial_route_id"])
        coords = route["polyline_miles"]
        miles = round(sum(math.dist(a, b) for a, b in pairwise(coords)), 8)
        assert miles == leg["distance_miles"] == leg["travel_hours"]
        measured += miles
        names = [Biome(cells[i]["biome"]).name.lower() for i in route["metadata"]["road_cells"]]
        assert leg["terrain"] == mode([{"beach": "coast", "snow": "tundra", "river": "water",
                                       "lake": "water"}.get(n, n) for n in names])
        assert leg["route_kind"] == "road"
    assert measured == previewed["distance_miles"]
    assert previewed["default_minutes"] == math.ceil(measured * 60)
    assert option(previewed["pace_options"], "transit")["fare_gp"] == 2
    completed(turn(e, "go", "actor.move", destination="site4", pace="walk"))
    reopened = WorldEngine(path)
    assert reopened.get_character("c", "hero")["location"] == "site4"
    assert reopened.get_campaign("c")["world_time"] == previewed["projected_arrival_world_time"]


def test_shared_inventory_mass_and_capacity(tmp_path):
    from world_engine.item_policies import ItemPolicyKernel
    from world_engine.item_constraints import validate_inventory_quantity_db
    from world_engine.spatial import preview_actor_travel

    e = setup_trip(tmp_path, {"travel_modes": [{"mode": "climb", "max_load": 0.5}]})
    e.save_item_def("c", "bag", "Bag", metadata={"mass_kg": 2, "travel_weight_kg": 20})
    e.set_inventory_item("c", "character", "hero", "bag", 3)
    ItemPolicyKernel(e).configure_actor_profile(
        "c", "character", "hero", body_tags=["humanoid"], slot_capacities={"hands": 2},
        manipulators={"hand": 2}, diet={"accepted_item_tags": ["food"]}, carrying_capacity_kg=8,
    )
    with e._db() as db:
        burden = validate_inventory_quantity_db(e, db, "c", "character", "hero", "bag", 3)
    q = preview_actor_travel(e, "c", "character", "hero", "road")
    assert q["load_ratio"] == burden["carried_mass_kg"] / burden["carrying_capacity_kg"] == 0.75
    assert not any(o["pace"] == "climb" for o in q["pace_options"])
    e.set_inventory_item("c", "character", "hero", "bag", 2)
    lighter = preview_actor_travel(e, "c", "character", "hero", "road")
    assert option(lighter["pace_options"], "climb")["minutes"] == 120
    assert option(lighter["pace_options"], "run")["minutes"] < option(q["pace_options"], "run")["minutes"]


def test_lost_without_retreat_desktop_recovery(tmp_path):
    from standalone_options import local_options
    e = setup_trip(tmp_path, {"travel_disorient": True})
    e.upsert_location("c", "exit", "Exit")
    e.save_location_link("c", "road", "exit", 1, metadata={"travel_toll_gp": 3})
    e.save_location_link("c", "road", "home", 1, bidirectional=False, metadata={"travel_closed": True})
    moved = completed(turn(e, "to-road", "actor.move", destination="road"))
    assert moved["journey"]["navigation"] == "lost"
    assert not preview(e, "closed", "home")
    q = completed(turn(e, "onward", "space.route", mode="travel", destination="exit"))
    assert not q["travel_supported"] and q["unavailable_reason"] == "scout_to_regain_bearings"
    before = state(e)
    denied = turn(e, "no-bypass", "actor.move", destination="exit", accepted_toll_gp=3)
    assert denied["status"] != "completed" and state(e) == before
    cap = "player.wilderness.interact"
    slot = {"campaign_id": "c", "active_character": e.get_character("c", "hero")}
    options, *_ = local_options(e, slot, {cap}, [], [])
    recover, = [o for o in options if o["capability"] == cap and o["parameters"]["action"] == "observe"]
    assert "bearings" in recover["label"]
    found = completed(turn(e, "recover", cap, **recover["parameters"]))
    assert found["navigation"] == "oriented" and found["revision"] is not None
    assert found["discoveries"] == [] and found["shortcuts_discovered"] == 0
    assert state(e) == before
    reopened = WorldEngine(tmp_path / "trip.db")
    assert option(preview(reopened, "onward-again", "exit"), "walk")["minutes"] == 60
    completed(turn(reopened, "leave", "actor.move", destination="exit", accepted_toll_gp=3))
    assert state(reopened)[0] == "exit"


def test_scout_visibility_and_actor_scope(tmp_path):
    from world_engine.player_wilderness import PlayerWildernessKernel
    from world_engine.spatial import preview_actor_travel
    e = setup_trip(tmp_path, {"travel_shortcut_minutes": 12})
    e.upsert_location("c", "secret", "Secret")
    e.upsert_character("c", "other", "Other", location="home")
    e.save_location_link("c", "home", "secret", 1, metadata={"hidden": True, "travel_shortcut_minutes": 9})
    exits = e.get_world_context("c", "home")["player_scene"]["exits"]
    assert [edge["destination_id"] for edge in exits] == ["road"]
    scout = PlayerWildernessKernel(e)
    first = scout.observe("c", actor_id="hero")
    assert first["shortcuts_discovered"] == 1
    assert scout.observe("c", actor_id="hero")["revision"] is None
    other = preview_actor_travel(e, "c", "character", "other", "road")
    assert not any(o["pace"] == "shortcut" for o in other["pace_options"])
    e.save_location_link("c", "home", "road", 1, metadata={"travel_shortcut_minutes": 18})
    changed = preview_actor_travel(e, "c", "character", "hero", "road")
    assert not any(o["pace"] == "shortcut" for o in changed["pace_options"])
    assert scout.observe("c", actor_id="hero")["revision"] is not None
    refreshed = preview_actor_travel(e, "c", "character", "hero", "road")
    assert option(refreshed["pace_options"], "shortcut")["minutes"] == 18


def test_post_cascade_offer_change_rolls_back(tmp_path, monkeypatch):
    from world_engine.simulation import SimulationKernel
    e = setup_trip(tmp_path, {"travel_modes": [{"mode": "transit", "fare_gp": 3}]})
    before = state(e)
    advance = SimulationKernel.advance_db
    calls = []

    def change_fare(self, db, *args, **kwargs):
        result = advance(self, db, *args, **kwargs)
        calls.append(True)
        db.execute("UPDATE location_links SET metadata_json='{}' WHERE from_id='home' AND to_id='road'")
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", change_fare)
    result = turn(e, "stale-after-time", "actor.move", destination="road", pace="transit", accepted_toll_gp=3)
    assert calls and result["status"] != "completed" and state(e) == before
    assert option(preview(e, "after-rollback"), "transit")["fare_gp"] == 3


def test_carrier_rechecks_stricter_leg_after_public_unload(tmp_path):
    van = {"mode": "vehicle", "item_id": "van", "max_cargo_kg": 9, "max_cargo_l": 9, "fare_gp": 1}
    e = setup_trip(tmp_path, {"travel_modes_only": True, "travel_modes": [van]})
    e.upsert_location("c", "end", "End")
    e.save_location_link("c", "road", "end", 1, metadata={
        "travel_modes_only": True, "travel_modes": [dict(van, max_cargo_kg=3, max_cargo_l=2)],
    })
    with e._write_db() as db:
        db.execute("INSERT INTO spatial_discoveries VALUES ('c','hero','end',?,'{}')", (e._now(),))
    e.save_item_def("c", "van", "Van")
    e.set_inventory_item("c", "character", "hero", "van", 1)
    e.save_item_def("c", "parcel", "Parcel", metadata={"mass_kg": 3, "bulk_l": 2})
    e.set_inventory_item("c", "character", "hero", "parcel", 2)
    e.save_possession_storage("c", "home", location_id="home", kind="warehouse", label="Locker")
    assert option(preview(e, "near"), "vehicle")["fare_gp"] == 1
    assert not preview(e, "far", "end")
    params = dict(destination="end", pace="vehicle", accepted_toll_gp=2)
    before = state(e)
    assert turn(e, "overloaded", "actor.move", **params)["status"] != "completed"
    assert state(e) == before
    completed(turn(e, "unload", "player.possessions.interact", action="store",
                   storage_id="home", item_id="parcel", qty=1))
    offer = option(preview(e, "fits", "end"), "vehicle")
    assert offer == {"pace": "vehicle", "minutes": 60, "extra_fatigue": 0, "fare_gp": 2}
    before = state(e)
    completed(turn(e, "depart", "actor.move", **params))
    after = state(e)
    assert after[:3] == ("end", before[1] + timedelta(hours=1), before[2] - 2)
    e = WorldEngine(tmp_path / "trip.db")
    assert turn(e, "depart", "actor.move", **params)["status"] in {"completed", "replayed"}
    assert state(e) == after
