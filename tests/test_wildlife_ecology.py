"""Qualify daily individual wildlife outcomes through real scheduler catch-up."""

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine
from world_engine.simulation import SimulationKernel


def _animal(engine, npc_id, location="woods", hidden=False, **profile):
    engine.upsert_npc("c", npc_id, npc_id.title(), location=location, stats={
        "wilderness_creature": True, "wildlife_ecology": profile, "hidden": hidden,
    })


def _world_turn(engine, key, capability, **parameters):
    result = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
    )
    assert result["status"] == "completed", result
    return result


def _observe(engine, key):
    result = _turn(engine, {"action": "observe_wildlife"}, key)
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def test_public_observation_reads_real_predation_and_finite_competition(tmp_path):
    engine = _engine(tmp_path)
    for resource, qty, metadata in (
        ("forage", 1, {"wilderness_observable": True}),
        ("prey", 2, {"wilderness_aggregate_wildlife": True}),
        ("private-food", 1, {"wilderness_observable": True, "hidden": True}),
    ):
        engine.save_item_def("c", resource, resource.title())
        engine.save_resource_node("c", resource, "woods", resource, qty=qty, qty_max=2,
                                  regen_per_day=0, metadata=metadata)
    _animal(engine, "doe", food_resource_id="forage")
    _animal(engine, "hare", food_resource_id="forage")
    _animal(engine, "owl", prey_resource_id="prey")
    _animal(engine, "secret-eater", hidden=True, food_resource_id="private-food")
    _animal(engine, "secret-diet", food_resource_id="private-food")
    assert _observe(engine, "before-day")["wildlife_behavior"] == []

    _world_turn(engine, "day", "world.advance", minutes=1440)
    observed = _observe(engine, "after-day")
    records = observed["wildlife_behavior"]
    meals = [record for record in records if record["resource_id"] == "forage"]
    assert {record["npc_id"] for record in meals} == {"doe", "hare"}
    assert {(record["behavior"], record["qty"]) for record in meals} == {("fed", 1), ("competed", 0)}
    assert [record for record in records if record["npc_id"] == "owl"] == [
        {"npc_id": "owl", "name": "Owl", "behavior": "hunted", "resource_id": "prey", "qty": 1},
    ]
    assert {record["npc_id"] for record in records} == {"doe", "hare", "owl"}
    assert observed["aggregate_wildlife"] == [{"resource_id": "prey", "name": "Prey", "qty": 1}]
    assert SimulationKernel(engine).get_resource_node("c", "forage")["qty"] == 0
    assert "private-food" not in str(observed) and "secret-eater" not in str(observed)

    engine = WorldEngine(engine.db_path)
    assert _world_turn(engine, "day", "world.advance", minutes=1440)["idempotent_replay"] is True
    assert _observe(engine, "after-day") == observed
    _world_turn(engine, "day-two", "world.advance", minutes=1440)
    later = _observe(engine, "after-day-two")
    assert {(event["npc_id"], event["behavior"]) for event in later["wildlife_behavior"]} == {
        ("doe", "food_scarce"), ("hare", "food_scarce"), ("owl", "hunted"),
    }
    assert later["aggregate_wildlife"][0]["qty"] == 0


def test_public_observation_tracks_nesting_patrol_and_seasonal_migration(tmp_path):
    engine = _engine(tmp_path)
    for place in ("ridge", "marsh", "secret-den"):
        engine.upsert_location("c", place, place.title(), state={"hidden": place == "secret-den"})
        engine.save_location_link("c", "woods", place, 0.1)
    _animal(engine, "migrant", migration={"winter": "marsh"})
    _animal(engine, "patrol", location="ridge", territory=["ridge", "woods"])
    _animal(engine, "nester", nest_location="woods", nest_season="winter")
    _animal(engine, "blocked", migration={"winter": "secret-den"})

    _world_turn(engine, "first-boundary", "world.advance", minutes=1440)
    assert engine.get_actor("c", "npc", "patrol")["location"] == "woods"
    assert engine.get_actor("c", "npc", "migrant")["location"] == "marsh"
    assert engine.get_actor("c", "npc", "blocked")["location"] == "woods"
    at_woods = _observe(engine, "woods-first")
    assert at_woods["wildlife_behavior"] == [
        {"npc_id": "nester", "name": "Nester", "behavior": "nested", "nest_days": 1},
        {"npc_id": "patrol", "name": "Patrol", "behavior": "territorial_patrol"},
    ]
    _world_turn(engine, "visit-marsh", "actor.move", destination="marsh")
    assert _observe(engine, "marsh-first")["wildlife_behavior"] == [
        {"npc_id": "migrant", "name": "Migrant", "behavior": "migrated"},
    ]
    _world_turn(engine, "return-woods", "actor.move", destination="woods")
    _world_turn(engine, "second-boundary", "world.advance", minutes=1440)
    assert engine.get_actor("c", "npc", "patrol")["location"] == "ridge"
    assert _observe(engine, "woods-second")["wildlife_behavior"] == [
        {"npc_id": "nester", "name": "Nester", "behavior": "nested", "nest_days": 2},
    ]
    engine.advance_world("c", 7 * 1440)
    engine = WorldEngine(engine.db_path)
    latest = _observe(engine, "woods-after-catchup")["wildlife_behavior"]
    assert latest[0] == {"npc_id": "nester", "name": "Nester", "behavior": "nested", "nest_days": 9}
    with engine._db() as db:
        assert db.execute("SELECT count(*) FROM wildlife_ecology_days WHERE campaign_id='c'").fetchone()[0] == 7
        assert db.execute("SELECT count(*) FROM wildlife_ecology_activity WHERE campaign_id='c'").fetchone()[0] == 14
