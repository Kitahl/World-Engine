"""Public rules and map operations on isolated saves."""

import pytest

from test_c1_legacy_paths import _complete, _request, _state
from test_player_wilderness import _engine
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError


def test_skill_and_fpc_derive_modifier_and_difficulty_on_the_public_turn(tmp_path):
    engine = _engine(tmp_path)
    engine.set_simulation_seed("c", 700)
    engine.upsert_character(
        "c", "hero", "Hero", location="woods", hp=10, max_hp=10,
        abilities={"str": 3}, proficiency_bonus=2,
    )
    engine.rules_dispatch("set_actor_profile", "c", {
        "actor_kind": "character", "actor_id": "hero", "skill_proficiencies": ["athletics"],
        "metadata": {"expertise": ["athletics"]},
    })

    before = _state(engine)
    with pytest.raises(ActionContractError) as rejected:
        _request(engine, "fpc-client-dc", [("rules.check", {
            "pbem_fpc": {"severity": "severe", "skill": "athletics", "dc": 1},
        })])
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert _state(engine) == before
    skill, fpc_skill, fpc_ability = _complete(
        engine, "public-checks",
        ("rules.check", {"skill": "athletics", "dc": 17}),
        ("rules.check", {"pbem_fpc": {"severity": "severe", "skill": "athletics"}}),
        ("rules.check", {"pbem_fpc": {"severity": "mild", "ability": "str"}}),
    )
    for result, modifier, dc in [(skill, 7, 17), (fpc_skill, 7, 22), (fpc_ability, 3, 15)]:
        assert (result["modifier"], result["dc"]) == (modifier, dc)
        assert result["d20_rolls"] == [result["natural"]]
        assert result["total"] == result["natural"] + modifier
        assert result["success"] == (result["total"] >= dc)


def test_tactical_move_spends_the_controlled_actors_saved_movement_once(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "opponent", "Opponent", location="woods", hp=10, max_hp=10, stats={"dex_mod": -20})
    combat = engine.start_combat(
        "c", "grid", "woods", [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "opponent"}],
        positions=[{"kind": "character", "id": "hero", "x": 0, "y": 0},
                   {"kind": "npc", "id": "opponent", "x": 4, "y": 4}],
        terrain=[{"x": 1, "y": 0, "kind": "mud", "difficult": True}],
    )
    assert combat["current_turn"]["id"] == "hero"
    clock = engine.get_campaign("c")["world_time"]
    move, = _complete(engine, "public-grid-move", ("rules.generic", {
        "operation": "move", "payload": {"combat_id": "grid", "path": [{"x": 1, "y": 0}, {"x": 2, "y": 0}]},
    }))
    assert move["actor"] == {"kind": "character", "id": "hero"}
    assert move["position"] == {"x": 2, "y": 0}
    assert (move["movement_cost"], move["movement_remaining"]) == (3, 3)

    reopened = WorldEngine(engine.db_path)
    positions = {row["actor_id"]: (row["x"], row["y"]) for row in reopened.get_combat("c", "grid")["positions"]}
    assert positions == {"hero": (2, 0), "opponent": (4, 4)}
    with reopened._db() as db:
        remaining = db.execute("""SELECT movement_remaining FROM rule_turn_state
            WHERE campaign_id='c' AND combat_id='grid' AND actor_kind='character' AND actor_id='hero'""").fetchone()[0]
    assert remaining == 3
    assert reopened.get_campaign("c")["world_time"] == clock


def test_death_save_roll_persists_for_the_bound_character(tmp_path):
    engine = _engine(tmp_path)
    engine.set_simulation_seed("c", 700)
    engine.apply_hp_delta("c", "character", "hero", -10, "isolated death save fixture")
    assert engine.get_character("c", "hero")["hp"] == 0
    clock = engine.get_campaign("c")["world_time"]
    result, = _complete(engine, "public-death-save", ("rules.generic", {"operation": "death_save"}))
    roll = result["roll"]
    assert 1 <= roll <= 20
    assert result["successes"] == int(10 <= roll < 20)
    assert result["failures"] == int(roll < 10) + int(roll == 1)

    reopened = WorldEngine(engine.db_path)
    profile = reopened.rules_dispatch("get_actor_rules", "c", {"actor_kind": "character", "actor_id": "hero"})["profile"]
    assert (profile["death_successes"], profile["death_failures"]) == (result["successes"], result["failures"])
    assert reopened.get_character("c", "hero")["hp"] == int(roll == 20)
    assert reopened.get_campaign("c")["world_time"] == clock
    assert sum(event["event_type"] == "death_save" for event in reopened.recent_events("c", 30)) == 1


def test_map_route_is_read_only_and_cannot_include_a_hidden_map(tmp_path):
    engine = _engine(tmp_path)
    for map_id, metadata in [("public_map", {}), ("secret_map", {"visibility": "secret"})]:
        engine.world_systems_dispatch("save_map", "c", {
            "map_id": map_id, "name": map_id, "scope_type": "location", "scope_id": "woods",
            "bounds": {"min_x": 0, "max_x": 2, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0},
            "default_walkable": True, "metadata": metadata,
        })
    engine.world_systems_dispatch("save_tile", "c", {
        "map_id": "public_map", "x": 1, "y": 0, "z": 0, "terrain": "path", "walkable": True, "move_cost": 2,
    })
    start = {"map_id": "public_map", "x": 0, "y": 0}
    goal = {"map_id": "public_map", "x": 2, "y": 0}
    before = _state(engine)
    route, = _complete(engine, "public-map", ("space.route", {"mode": "map", "start": start, "goal": goal}))
    assert route["found"] is True and route["cost"] == 3
    assert [(row["map_id"], row["x"], row["y"]) for row in route["path"]] == [
        ("public_map", 0, 0), ("public_map", 1, 0), ("public_map", 2, 0),
    ]
    for map_id in ("secret_map", "absent_map"):
        denied = _request(engine, map_id, [("space.route", {"mode": "map", "start": start, "goal": {**goal, "map_id": map_id}})])
        assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_character("c", "hero")["location"] == "woods"
    assert _state(engine) == before
