"""Use isolated campaigns and the real scheduler. No scripted autonomous goals."""
import json
from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.creature_policy import (
    act_db,
    bind_db,
    delegate_db,
    release_db,
    validate_profile,
    view_db,
)
from world_engine.simulation import SimulationKernel

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
SHORT = {"wean_hours": 4, "mature_hours": 6, "old_hours": 18, "lifespan_hours": 20, "age_hours": 6, "gestation_hours": 2}


@pytest.fixture
def world(tmp_path):
    e = WorldEngine(tmp_path / "individual.sqlite3")
    e.ensure_campaign("c", "Individuals", START.isoformat())
    e.upsert_location("c", "den", "Den")
    e.upsert_location("c", "marsh", "Marsh")
    e.save_item_def("c", "game", "Game", tags=["meat"])
    e.save_item_def("c", "fresh", "Fresh water", tags=["water"])
    return e


def actor(e, aid, kind="npc", **p):
    create = e.upsert_npc if kind == "npc" else e.upsert_character
    create("c", aid, aid, hp=9, max_hp=9, location="den")
    with e._write_db() as db:
        bind_db(e, db, "c", kind, aid, {"species": "hound", **p})


def node(e, item="game", qty=1, **metadata):
    SimulationKernel(e).save_resource_node("c", item, "den", item, qty=qty, regen_per_day=0,
                                           metadata={"wilderness_observable": True, **metadata})


def status(e, aid="hero", kind="character"):
    with e._db() as db:
        return view_db(e, db, "c", kind, aid)


def choices(e):
    return {r["action"] for r in status(e)["choices"]}


def do(e, action):
    with e._write_db() as db:
        return act_db(e, db, "c", "character", "hero", action)


def advance(e, hours=1):
    return e.advance_world("c", 60 * hours, "ordinary world time")


def log(e, aid):
    with e._db() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM creature_decisions WHERE actor_id=? ORDER BY id", (aid,))]


@pytest.mark.parametrize("bad", [
    {}, {"species": "dog", "terrain": ["lava"]}, {"species": "dog", "pack_enabled": 0},
    {"species": "dog", "carry_limit": -1}, {"species": "dog", "age_hours": 122640},
    {"species": "dog", "diet": {"accepted_item_tags": []}}, {"species": "dog", "extra": 1},
])
def test_explicit_profile_required(bad):
    with pytest.raises(ValueError):
        validate_profile(bad)


@pytest.mark.parametrize("hunger,expected,remaining", [(80, "forage", 0), (5, "mark", 1)])
def test_pressure_control(world, hunger, expected, remaining):
    actor(world, "wild", hunger=hunger)
    node(world)
    advance(world)
    row, = log(world, "wild")
    assert row["action"] == expected
    assert row["controller"] == "npc"
    assert SimulationKernel(world).get_resource_node("c", "game")["qty"] == remaining
    if hunger == 80:
        assert row["target"] == "game"
        assert json.loads(row["consequences_json"])["units"] == 1
        assert SimulationKernel(world).get_need("c", "wild", "hunger")["value"] == 34


def test_competition_and_watch(world):
    actor(world, "hero", "character", hunger=80)
    actor(world, "one", hunger=80)
    actor(world, "two", hunger=80)
    node(world)
    assert "forage" in choices(world)
    advance(world)
    assert not log(world, "hero")
    assert status(world)["hunger"] == 82
    assert [log(world, aid)[0]["action"] for aid in ("one", "two")].count("forage") == 1
    assert SimulationKernel(world).get_resource_node("c", "game")["qty"] == 0
    with pytest.raises(ValueError):
        do(world, "forage")
    assert "forage" not in choices(world)


def test_delegation_and_revocation(world):
    actor(world, "hero", "character", thirst=80)
    node(world, "fresh", qty=2)
    with world._write_db() as db:
        delegate_db(world, db, "c", "character", "hero", True)
    assert not choices(world)
    with pytest.raises(ValueError):
        do(world, "drink")
    advance(world)
    assert status(world)["last_action"] == "drink"
    with world._write_db() as db:
        delegate_db(world, db, "c", "character", "hero", False)
    advance(world)
    assert len(log(world, "hero")) == 1
    assert "drink" in choices(world)


def test_profile_terrain_diet_and_injury(world):
    actor(world, "hero", "character", terrain=["air"], body_tags=["winged"], manipulators={"beak": 1},
          diet={"accepted_item_tags": ["grain"]}, scent_range=0, pack_enabled=False, reproduce=False)
    world.save_location_link("c", "den", "marsh", 1)
    node(world)
    assert not {"carry", "forage", "explore", "follow_scent"} & choices(world)
    world.upsert_location("c", "marsh", "Marsh", state={"creature_terrain": "air"})
    assert "explore" not in choices(world)
    world.save_location_link("c", "den", "marsh", 1, metadata={"creature_terrain": "air"})
    world.save_item_def("c", "game", "Seeds", tags=["grain"], metadata={"survival": {"nutrition": 9}})
    assert {"explore", "carry", "forage"} <= choices(world)
    assert do(world, "forage")["hunger"] == 16
    node(world)
    world.apply_hp_delta("c", "character", "hero", -7, "injury")
    assert not {"carry", "explore"} & choices(world)


def test_defence_rank_retreat_and_territory_release(world):
    actor(world, "hero", "character", pack="north", rank=4)
    do(world, "mark")
    actor(world, "rival", pack="south", rank=2)
    world.save_location_link("c", "den", "marsh", 1)
    assert "defend" in choices(world)
    assert "defend" not in {c["action"] for c in status(world, "rival", "npc")["choices"]}
    do(world, "defend")
    assert world.get_relationship("c", "rival", "hero")["trust"] < 0
    advance(world)
    assert world.get_actor("c", "npc", "rival")["location"] == "marsh"
    assert do(world, "leave_pack")["pack_member"] is False


@pytest.mark.parametrize("modes,habitat,edge,permitted", [
    (["water"], "water", {"transport_mode": "road"}, False),
    (["water"], "water", {"creature_terrain": "water"}, True),
    (["water"], "water", {"route_kind": "river"}, True),
    (["water"], "water", {"terrain": "water"}, True),
    (["water"], "land", {"creature_terrain": "water"}, False),
    (["air"], "air", {}, False),
    (["air"], "air", {"creature_terrain": "air"}, True),
    (["air", "land"], "land", {}, True),
    (["land"], "land", {}, True),
    (["land"], "land", {"creature_terrain": "water"}, False),
])
def test_crossing_and_destination_are_separate_requirements(world, modes, habitat, edge, permitted):
    actor(world, "hero", "character", terrain=modes)
    world.upsert_location("c", "marsh", "Marsh", state={"creature_terrain": habitat})
    world.save_location_link("c", "den", "marsh", 1, metadata=edge)
    assert ("explore" in choices(world)) == permitted
    if permitted:
        do(world, "explore")
        advance(world)
        assert world.get_actor("c", "character", "hero")["location"] == "marsh"
    else:
        with pytest.raises(ValueError):
            do(world, "explore")


def test_aquatic_trip_stops_if_waterway_replaced_by_road(world):
    actor(world, "hero", "character", terrain=["water"])
    world.upsert_location("c", "marsh", "Marsh", state={"creature_terrain": "water"})
    world.save_location_link("c", "den", "marsh", 2, metadata={"creature_terrain": "water"})
    do(world, "explore")
    advance(world)
    world.save_location_link("c", "den", "marsh", 2)
    advance(world)
    assert status(world)["travel"] is None
    assert world.get_actor("c", "character", "hero")["location"] == "den"


@pytest.mark.parametrize("reach,location", [(3, "marsh"), (0, "den")])
def test_npc_can_follow_real_trail_or_ignore_lost_one(world, reach, location):
    actor(world, "hero", "character", pack="friends")
    world.save_location_link("c", "den", "marsh", 1)
    do(world, "explore")
    advance(world)
    actor(world, "seeker", scent_range=reach)
    advance(world)
    assert (log(world, "seeker")[-1]["action"] == "follow_scent") == bool(reach)
    assert world.get_actor("c", "npc", "seeker")["location"] == location


def test_disabled_body_and_no_grant_of_water(world):
    actor(world, "hero", "character", thirst=99)
    with world._write_db() as db:
        db.execute("UPDATE item_actor_profiles SET enabled=0 WHERE campaign_id='c'")
    assert not choices(world)
    with pytest.raises(ValueError):
        do(world, "rest")
    advance(world, 9)
    assert not status(world)["alive"]
    assert log(world, "hero")[-1]["reason"] == "Dehydration."


def test_rank_join_pack_and_dependent_player(world):
    actor(world, "hero", "character", **SHORT)
    actor(world, "peer", pack="nearby", rank=4, sex="male", **SHORT)
    world.adjust_relationship("c", "hero", "peer", trust_delta=25)
    world.adjust_relationship("c", "peer", "hero", trust_delta=25)
    assert do(world, "join_pack")["rank"] == 3
    assert do(world, "mate")["expecting"] is True
    # The other parent would otherwise be eligible to feed the newborn first.
    world.set_condition("c", "npc", "peer", "unconscious", True)
    advance(world, 2)
    baby = next(r["target"] for r in log(world, "hero") if r["action"] == "birth")
    assert status(world, baby, "npc")["stage"] == "dependent"
    assert "nurse" in choices(world)
    do(world, "nurse")
    assert status(world, baby, "npc")["hunger"] == 0


def test_shelter_loss_and_threat_interruption(world):
    actor(world, "hero", "character")
    world.upsert_location("c", "den", "Den", state={"creature_shelter": "den"})
    assert do(world, "shelter")["sheltered"]
    world.upsert_location("c", "den", "Den")
    advance(world)
    assert not status(world)["sheltered"]
    world.save_location_link("c", "den", "marsh", 3)
    do(world, "explore")
    advance(world)
    world.upsert_location("c", "den", "Den", state={"creature_threat": True})
    advance(world)
    assert status(world)["travel"] is None
    assert log(world, "hero")[-1]["action"] == "interrupted"


def test_cache_reopen_and_reject_restricted_stock(world, tmp_path):
    actor(world, "hero", "character", cache_limit=1)
    for metadata in ({"hidden": True}, {"wilderness_permitted_actor_ids": ["someone"]},
                     {"wilderness_required_tools": ["trap"]}, {"crop_profile_v1": {}},
                     {"wilderness_aggregate_wildlife": True}):
        node(world, **metadata)
        assert not {"forage", "carry"}.intersection(choices(world))
    node(world, qty=2)
    assert do(world, "carry")["carrying"] == 1
    assert "carry" not in choices(world)
    assert do(world, "cache")["cached"] == 1
    world = WorldEngine(tmp_path / "individual.sqlite3")
    assert status(world)["cached"] == 1
    assert do(world, "recover")["carrying"] == 1
    assert do(world, "eat")["carrying"] == 0
    assert SimulationKernel(world).get_resource_node("c", "game")["qty"] == 1


def test_timed_travel_and_interrupt(world):
    actor(world, "hero", "character")
    world.save_location_link("c", "den", "marsh", 3)
    assert do(world, "explore")["travel"]["remaining_hours"] == 3
    advance(world, 2)
    assert status(world)["travel"]["remaining_hours"] == 1
    assert world.get_actor("c", "character", "hero")["location"] == "den"
    world.set_condition("c", "character", "hero", "unconscious", True)
    advance(world)
    assert not choices(world)
    assert status(world)["travel"] is None
    assert world.get_actor("c", "character", "hero")["location"] == "den"
    world.set_condition("c", "character", "hero", "unconscious", False)
    do(world, "explore")
    advance(world, 3)
    assert world.get_actor("c", "character", "hero")["location"] == "marsh"


def test_revocation_stops_delegated_travel(world):
    actor(world, "hero", "character", hunger=80)
    world.save_location_link("c", "den", "marsh", 3)
    with world._write_db() as db:
        delegate_db(world, db, "c", "character", "hero", True)
    advance(world)
    assert status(world)["travel"]["remaining_hours"] == 2
    with world._write_db() as db:
        delegate_db(world, db, "c", "character", "hero", False)
    advance(world, 3)
    assert status(world)["travel"] is None
    assert world.get_actor("c", "character", "hero")["location"] == "den"


def test_cache_claim_released_on_death(world):
    actor(world, "hero", "character", **{**SHORT, "age_hours": 17})
    node(world)
    do(world, "carry")
    do(world, "cache")
    advance(world)
    assert status(world)["carry_limit"] == 0
    assert status(world)["cached"] == 1
    advance(world, 2)
    assert not status(world)["alive"]
    assert world.get_inventory_items("c", "location", "den")[0]["qty"] == 1
    assert status(world)["cached"] == 0


@pytest.mark.parametrize("terms", [
    {"travel_closed": True}, {"travel_toll_gp": 1}, {"travel_toll_gp": False},
    {"travel_modes_only": True}, {"travel_permit_item": "pass"}, {"private": True},
    {"terrain": "water"}, {"route_kind": "sea"},
])
def test_free_creature_route_required_at_departure_and_arrival(world, terms):
    actor(world, "hero", "character")
    world.save_location_link("c", "den", "marsh", 3)
    do(world, "explore")
    advance(world)
    world.save_location_link("c", "den", "marsh", 3, metadata=terms)
    advance(world, 2)
    assert world.get_actor("c", "character", "hero")["location"] == "den"
    assert status(world)["travel"] is None
    assert "explore" not in choices(world)
    with pytest.raises(ValueError):
        do(world, "explore")


def test_undelegated_player_does_not_commit_to_npc_pair_or_pack(world):
    actor(world, "hero", "character", sex="female")
    actor(world, "other", sex="male")
    for a, b in [("hero", "other"), ("other", "hero")]:
        world.adjust_relationship("c", a, b, trust_delta=30)
    assert {"join_pack", "mate"} <= choices(world)
    offered = {r["action"] for r in status(world, "other", "npc")["choices"]}
    assert not {"join_pack", "mate"} & offered
    advance(world, 5)
    assert not status(world)["expecting"]
    assert not status(world)["pack_member"]
    assert not log(world, "hero")


@pytest.mark.parametrize("profile", [
    {"species": "otter"}, {"pack_enabled": False, "reproduce": False},
])
def test_actor_pairing_requires_mutual_profiles(world, profile):
    actor(world, "hero", "character", sex="female")
    actor(world, "other", sex="male", **profile)
    for a, b in [("hero", "other"), ("other", "hero")]:
        world.adjust_relationship("c", a, b, trust_delta=30)
    assert not {"join_pack", "mate"} & choices(world)
    with pytest.raises(ValueError):
        do(world, "mate")


def test_invisible_or_absent_actor_cannot_disclose_its_signs(world):
    actor(world, "hero", "character")
    actor(world, "other")
    advance(world, 6)
    assert status(world, "other", "npc")["territory"]
    assert status(world)["rival_sign"]
    with world._write_db() as db:
        db.execute("UPDATE npcs SET status='missing' WHERE campaign_id='c' AND id='other'")
    assert not status(world)["rival_sign"]
    with world._write_db() as db:
        db.execute("""UPDATE npcs SET status='alive',stats_json='{"hidden":true}'
                    WHERE campaign_id='c' AND id='other'""")
    assert not status(world)["rival_sign"]
    assert status(world, "other", "npc") is None


def test_original_trail_does_not_reappear_after_rain_stops(world):
    actor(world, "hero", "character")
    actor(world, "scout", "character", scent_range=6)
    world.save_location_link("c", "den", "marsh", 1)
    do(world, "explore")
    advance(world)
    assert status(world, "scout")["scent"] == "fresh"
    with world._write_db() as db:
        db.execute("UPDATE campaigns SET weather='rain' WHERE id='c'")
    advance(world, 2)
    assert status(world, "scout")["scent"] == "faded"
    with world._write_db() as db:
        db.execute("UPDATE campaigns SET weather='clear' WHERE id='c'")
    assert status(world, "scout")["scent"] == "faded"


@pytest.mark.parametrize("elapsed,blocked,expected", [(2, False, "den"), (24, False, "bog"), (2, True, "bog")])
def test_first_hand_food_memory_is_bounded_and_cannot_override_access(world, tmp_path, elapsed, blocked, expected):
    actor(world, "hero", "character", hunger=80, thirst=5)
    node(world, qty=2)
    world.upsert_location("c", "bog", "Bog")
    world.save_location_link("c", "den", "marsh", 2)
    world.save_location_link("c", "marsh", "bog", 1)
    do(world, "forage")
    do(world, "explore")
    advance(world, elapsed)
    assert world.get_actor("c", "character", "hero")["location"] == "marsh"
    if blocked:
        world.save_location_link("c", "den", "marsh", 2, metadata={"travel_closed": True})
    world = WorldEngine(tmp_path / "individual.sqlite3")
    seen = do(world, "explore")
    assert '"den"' not in json.dumps(seen)
    assert log(world, "hero")[-1]["target"] == expected


def test_trip_interrupted_by_arriving_rival(world):
    actor(world, "hero", "character", pack="north")
    world.save_location_link("c", "den", "marsh", 3)
    do(world, "explore")
    advance(world)
    actor(world, "rival", pack="south")
    advance(world)
    assert not status(world)["travel"]
    assert log(world, "hero")[-1]["action"] == "interrupted"


def test_missing_player_does_not_resume_journey_after_return(world):
    actor(world, "hero", "character")
    world.save_location_link("c", "den", "marsh", 3)
    do(world, "explore")
    advance(world)
    with world._write_db() as db:
        db.execute("UPDATE characters SET status='missing' WHERE campaign_id='c' AND id='hero'")
    advance(world)
    assert not status(world)["alive"]
    assert not choices(world)
    with world._write_db() as db:
        db.execute("UPDATE characters SET status='alive' WHERE campaign_id='c' AND id='hero'")
    advance(world, 3)
    assert world.get_actor("c", "character", "hero")["location"] == "den"
    assert not status(world)["travel"]


def test_death_invalidates_social_choices_and_release_is_idempotent(world):
    actor(world, "hero", "character")
    actor(world, "companion", sex="male")
    for a, b in [("hero", "companion"), ("companion", "hero")]:
        world.adjust_relationship("c", a, b, trust_delta=30)
    assert "mate" in choices(world)
    with world._write_db() as db:
        world._mark_npc_dead_db(db, "c", "companion", revision=world._next_revision(db, "c"),
                                 world_time=START.isoformat(), cause="injury")
        assert db.execute("SELECT dead FROM creature_state WHERE actor_id='companion'").fetchone()[0] == 1
        for _ in range(2):
            release_db(world, db, "c", "npc", "companion")
    with pytest.raises(ValueError):
        do(world, "mate")
    assert not status(world)["expecting"]
    assert [row["action"] for row in log(world, "companion")] == ["death"]


def test_territorial_claim_lapses_without_renewal(world):
    actor(world, "hero", "character", scent_range=1, thirst=0)
    do(world, "mark")
    advance(world, 23)
    assert status(world)["territory"]
    advance(world)
    assert not status(world)["territory"]
    assert "mark" in choices(world)


@pytest.mark.parametrize("age,wet,expected", [(1, False, "fresh"), (3, False, "faded"), (1, True, "faded")])
def test_actual_departure_trail(world, age, wet, expected):
    actor(world, "hero", "character")
    actor(world, "scout", "character")
    world.save_location_link("c", "den", "marsh", 1)
    do(world, "explore")
    advance(world, 1 + age)
    if wet:
        with world._write_db() as db:
            db.execute("UPDATE campaigns SET weather='rain' WHERE id='c'")
    seen = status(world, "scout")
    assert seen["scent"] == expected
    assert ("follow_scent" in {c["action"] for c in seen["choices"]}) == (expected == "fresh")


def test_npc_automatic_birth_care_growth_aging_and_death(world):
    actor(world, "dam", **SHORT)
    actor(world, "sire", sex="male", **SHORT)
    node(world, qty=8)
    node(world, "fresh", qty=8)
    advance(world, 7)
    assert any(r["action"] == "mate" for a in ("dam", "sire") for r in log(world, a))
    child = next(r["target"] for r in log(world, "dam") if r["action"] == "birth")
    assert status(world, child, "npc")["stage"] == "dependent"
    assert any(r["action"] == "nurse" for a in ("dam", "sire") for r in log(world, a))
    advance(world, 6)
    assert status(world, child, "npc")["stage"] == "adult"
    assert status(world, "dam", "npc")["stage"] == "old"
    advance(world)
    assert not status(world, "dam", "npc")["alive"]
    assert log(world, "dam")[-1]["action"] == "death"
    with world._db() as db:
        assert not db.execute("SELECT 1 FROM creature_signs WHERE actor_id='dam'").fetchone()


def test_player_care_and_natural_death(world):
    actor(world, "hero", "character", **{**SHORT, "age_hours": 0}, hunger=85)
    world.upsert_npc("c", "person", "Caretaker", location="den", stats={"creature_care": True})
    world.set_inventory_item("c", "npc", "person", "game", 1)
    node(world)
    assert "forage" not in choices(world)
    assert do(world, "seek_care")["hunger"] == 37
    assert world.get_inventory_items("c", "npc", "person")[0]["qty"] == 0
    assert world.get_relationship("c", "hero", "person")["trust"] == 15
    advance(world, 4)
    assert "forage" in choices(world)
    advance(world, 16)
    assert not status(world)["alive"]
    assert not choices(world)
