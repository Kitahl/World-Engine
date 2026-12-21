"""One exercised public route per non-registry capability, on temporary saves."""

from datetime import datetime, timedelta

import pytest

from test_action_proposals import _world
from test_player_presentation_contract import _install_public_local_affordance
from test_public_entry_sweep import _canonical_gameplay_state
from test_public_npc_combat import _grant_attack, _world as _duel


@pytest.fixture
def square(tmp_path):
    return _world(tmp_path / "square.sqlite3")


def _state(engine):
    with engine._db() as db:
        counter = db.execute("SELECT rng_counter FROM sim_config WHERE campaign_id='c'").fetchone()
        events = db.execute("SELECT count(*) FROM events WHERE campaign_id='c'").fetchone()[0]
    return _canonical_gameplay_state(engine), counter and counter[0], events


def _request(engine, key, calls, *, mode="execute"):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"capability": capability, "parameters": args} for capability, args in calls],
    )


def _complete(engine, key, *calls):
    before = _state(engine)
    planned = _request(engine, key, calls, mode="plan")
    assert planned["status"] == "planned" and not planned["action_boundary"]["rejections"]
    assert _state(engine) == before
    executed = _request(engine, key, calls)
    assert executed["public_boundary_enforced"] and not executed["pbem"]["enforced"]
    assert executed["authoritative"] and not executed["idempotent_replay"]
    assert executed["status"] == "completed", [
        (step["capability_id"], step["status"], step.get("error")) for step in executed["steps"]
    ]
    assert [(s["capability_id"], s["status"]) for s in executed["steps"]] == [
        (cap, "completed") for cap, _ in calls
    ]
    after = _state(engine)
    replay = _request(engine, key, calls)
    assert replay["idempotent_replay"] and replay["steps"] == executed["steps"]
    assert _state(engine) == after
    return [step["result"] for step in executed["steps"]]


def test_local_inspections_and_rules_are_bound_to_hero(square):
    before = _state(square)
    equipment, interactions, rules = _complete(
        square, "hero",
        ("equipment.interact", {"action": "snapshot"}),
        ("player.interact", {"action": "options"}),
        ("rules.generic", {"operation": "get_actor_rules"}),
    )
    assert equipment["actor_id"] == "hero" and equipment["units"] == []
    assert interactions["action"] == "options"
    assert interactions["location_id"] == "square"
    assert {row["id"] for row in interactions["npcs"]} == {"guide", "merchant"}
    assert rules["actor"] == {"kind": "character", "id": "hero", "name": "Hero"}
    assert _state(square) == before


def test_local_population_environment_market_and_private_market(square):
    population, environment, market = _complete(
        square, "inspect",
        ("population.inspect", {}),
        ("environment.interact", {"action": "inspect", "target": {"type": "location", "id": "square"}}),
        ("economy.interact", {"action": "inspect", "market_id": "open-stall"}),
    )
    assert population["location_id"] == "square"
    assert (environment["target_type"], environment["target_id"]) == ("location", "square")
    assert [row["id"] for row in market["markets"]] == ["open-stall"]
    assert [row["item_id"] for row in market["quotes"]] == ["ration"]
    before = _state(square)
    denied = _request(square, "private", [("economy.interact", {
        "action": "inspect", "market_id": "private-ledger",
    })])
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _state(square) == before


def test_cue_dialogue_and_server_owned_roll(square):
    cue, dialogue, check = _complete(
        square, "meet",
        ("visual.cue", {"trigger_type": "scene_start", "location_id": "square"}),
        ("npc.dialogue.context", {"npc_id": "guide", "topic": "directions"}),
        ("rules.check", {"ability": "wis", "dc": 12}),
    )
    assert cue["trigger_type"] == "scene_start" and cue["location_id"] == "square"
    assert cue["should_generate"] and cue["prompt"]
    assert dialogue["npc"]["id"] == "guide" and dialogue["topic"] == "directions"
    assert check["d20_rolls"] == [check["natural"]] and 1 <= check["natural"] <= 20
    assert check["total"] == check["natural"] + check["modifier"]
    assert check["dc"] == 12 and check["success"] == (check["total"] >= 12)
    with square._db() as db:
        assert db.execute(
            "SELECT count(*) FROM events WHERE campaign_id='c' AND event_type='npc_interaction' "
            "AND actor_id='hero' AND target_id='guide'"
        ).fetchone()[0] == 1


def test_route_preview_move_and_wait_then_reject_former_neighbor(square):
    before = datetime.fromisoformat(square.get_campaign("c")["world_time"])
    preview, = _complete(square, "route", ("space.route", {"mode": "travel", "destination": "north-gate"}))
    assert preview["pace_options"]
    assert square.get_character("c", "hero")["location"] == "square"
    _complete(square, "move", ("actor.move", {"destination": "north-gate"}))
    assert square.get_character("c", "hero")["location"] == "north-gate"
    _complete(square, "wait", ("world.advance", {"minutes": 3}))
    assert datetime.fromisoformat(square.get_campaign("c")["world_time"]) == before + timedelta(minutes=63)
    moved = _state(square)
    blocked = _request(square, "out-of-range", [("npc.dialogue.context", {"npc_id": "guide"})])
    assert blocked["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _state(square) == moved


def test_investigate_visible_affordance_once(square):
    _install_public_local_affordance(square)
    scene = _request(square, "look", [], mode="context_only")["context_packet"]["context"]
    actor_scene, = [
        actor for items in scene.values() for item in items if item["kind"] == "player_scene"
        for actor in item["payload"]["actor_scenes"] if actor["actor"]["id"] == "hero"
    ]
    affordance, = actor_scene["available_affordances"]
    before = datetime.fromisoformat(square.get_campaign("c")["world_time"])
    outcome, = _complete(square, "investigate", ("agency.affordance.execute", {"affordance_id": affordance["id"]}))
    assert outcome["affordance_id"] == affordance["id"]
    assert datetime.fromisoformat(square.get_campaign("c")["world_time"]) == before + timedelta(hours=2)
    assert any(row["state_key"] == "presentation_investigated" and row["value"] is True
               for row in square.get_world_state("c", "world", "global"))


def test_duel_response_and_controlled_withdrawal(tmp_path):
    engine, rules = _duel(tmp_path / "duel.sqlite3")
    _grant_attack(rules, "strike")
    _complete(engine, "start", ("combat.start", {
        "combat_id": "duel", "location": "square",
        "participants": [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "foe"}],
    }))
    assert engine.get_combat("c", "duel")["status"] == "active"
    turn, = _complete(engine, "next", ("combat.next", {"combat_id": "duel"}))
    assert turn["npc_response"]["damage_applied"] == 1
    assert engine.get_character("c", "hero")["hp"] == 19
    # Position fixture models a legal retreat at the edge, clear of enemies.
    engine.set_combat_position("c", "duel", "character", "hero", 0, 0)
    engine.set_combat_position("c", "duel", "npc", "foe", 5, 5)
    _complete(engine, "withdraw", ("combat.end", {"combat_id": "duel", "disposition": "withdraw"}))
    assert engine.get_combat("c", "duel")["status"] == "ended"
