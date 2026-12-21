from test_c4_creature_policy import world, actor, advance, choices, do
from world_engine import WorldEngine


def test_creature_trust_in_person_can_reverse(world, tmp_path):
    actor(world, "hero", "character", species="otter")
    world.upsert_npc("c", "person", "Visitor", location="den")
    assert "withdraw" not in choices(world)
    do(world, "bond")
    advance(world)
    assert world.get_relationship("c", "hero", "person")["trust"] == 10
    do(world, "withdraw")
    advance(world)
    reopened = WorldEngine(tmp_path / "individual.sqlite3")
    assert reopened.get_relationship("c", "hero", "person")["trust"] == -10
    assert "bond" not in choices(reopened)
