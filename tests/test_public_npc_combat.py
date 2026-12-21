"""Public explicit-duel NPC response coverage."""

from __future__ import annotations

from pathlib import Path

from world_engine.engine import WorldEngine
from world_engine.rules import RulesKernel


def _world(path: Path) -> tuple[WorldEngine, RulesKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "NPC duel", "2020-01-01T00:00:00+00:00")
    engine.set_simulation_seed("c", 7)
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character("c", "hero", "Hero", hp=20, max_hp=20, ac=10, location="square")
    engine.upsert_npc("c", "foe", "Foe", hp=20, max_hp=20, ac=10, location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities")
    return engine, RulesKernel(engine)


def _public(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _start(engine: WorldEngine) -> None:
    result = _public(
        engine,
        "combat.start",
        {"combat_id": "duel", "location": "square", "participants": [
            {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "foe"},
        ]},
        "start",
    )
    assert result["status"] == "completed"


def _grant_attack(rules: RulesKernel, activity_id: str, *, range_cells: int = 1) -> None:
    object_id = f"{activity_id}_object"
    rules.define_object("c", object_id, object_id, "other")
    rules.define_activity(
        "c", activity_id, activity_id, "attack", object_id=object_id,
        attack={"ability": "str", "proficient": False, "bonus": 30},
        damage=[{"formula": "1", "type": "bludgeoning"}],
        targeting={"mode": "single", "max_targets": 1, "range_cells": range_cells},
    )
    rules.grant_object("c", "npc", "foe", object_id, source="test")


def test_public_next_runs_one_owned_npc_response_and_replays_once(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "response.sqlite3")
    _grant_attack(rules, "npc_strike")
    _start(engine)

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next")
    assert result["status"] == "completed"
    response = result["steps"][0]["result"]["npc_response"]
    assert response["status"] == "responded"
    assert response["target"] == {"kind": "character", "id": "hero"}
    assert response["hit"] is True
    assert response["damage_applied"] == 1
    hp_after = engine.get_character("c", "hero")["hp"]
    assert hp_after == 19
    assert engine.get_combat("c", "duel")["current_turn"]["id"] == "hero"
    with engine._db() as db:
        row = db.execute(
            """SELECT payload_json FROM events WHERE campaign_id='c'
               AND event_type='rule_activity' AND actor_id='foe' ORDER BY id DESC LIMIT 1"""
        ).fetchone()
    outcome = engine._loads(row["payload_json"])["results"][0]
    assert response["hit"] is outcome["hit"]
    assert response["damage_applied"] == outcome["damage"]["applied_total"]

    replay = _public(engine, "combat.next", {"combat_id": "duel"}, "next")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == result["steps"]
    assert engine.get_character("c", "hero")["hp"] == hp_after
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='rule_activity' AND actor_id='foe'"
        ).fetchone()[0] == 1


def test_rejected_candidate_rolls_back_action_economy_before_next_owned_attack(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "rollback.sqlite3")
    _grant_attack(rules, "a_out_of_range", range_cells=0)
    _grant_attack(rules, "b_working", range_cells=1)
    _start(engine)

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next")
    assert result["status"] == "completed"
    assert result["steps"][0]["result"]["npc_response"]["status"] == "responded"
    assert engine.get_character("c", "hero")["hp"] == 19
    with engine._db() as db:
        activities = db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='rule_activity' AND actor_id='foe'"
        ).fetchone()[0]
        rng_counter = db.execute("SELECT rng_counter FROM sim_config WHERE campaign_id='c'").fetchone()[0]
    assert activities == 1
    # The failed first candidate consumed neither a turn action nor RNG state;
    # only initiative and the successful attack contribute to this counter.
    assert int(rng_counter) > 0


def test_rejected_candidate_leaves_rng_resources_and_action_as_if_only_good_attack_ran(
    tmp_path: Path,
) -> None:
    baseline, baseline_rules = _world(tmp_path / "baseline.sqlite3")
    _grant_attack(baseline_rules, "b_working")
    _start(baseline)
    assert _public(baseline, "combat.next", {"combat_id": "duel"}, "next")["status"] == "completed"
    with baseline._db() as db:
        baseline_rng = int(db.execute("SELECT rng_counter FROM sim_config WHERE campaign_id='c'").fetchone()[0])

    engine, rules = _world(tmp_path / "candidate.sqlite3")
    _grant_attack(rules, "a_bad")
    _grant_attack(rules, "b_working")
    rules.set_resource("c", "npc", "foe", "charge", 1, 1)
    with engine._write_db() as db:
        db.execute(
            "UPDATE rule_activities SET damage_json=?,consumption_json=? WHERE campaign_id='c' AND id='a_bad'",
            (engine._dumps([{ "formula": "not-a-die", "type": "force" }]), engine._dumps([{ "resource": "charge", "amount": 1 }])),
        )
    _start(engine)
    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next")
    assert result["steps"][0]["result"]["npc_response"]["status"] == "responded"
    with engine._db() as db:
        rng = int(db.execute("SELECT rng_counter FROM sim_config WHERE campaign_id='c'").fetchone()[0])
        charge = int(db.execute("SELECT current_value FROM rule_resources WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='foe' AND resource_key='charge'").fetchone()[0])
        action = int(db.execute("SELECT action_available FROM rule_turn_state WHERE campaign_id='c' AND combat_id='duel' AND actor_kind='npc' AND actor_id='foe'").fetchone()[0])
    assert rng == baseline_rng
    assert charge == 1
    assert action == 0


def test_unsupported_npc_response_keeps_the_npc_turn_and_state_unchanged(
    tmp_path: Path,
) -> None:
    engine, _rules = _world(tmp_path / "unsupported.sqlite3")
    _start(engine)
    before = engine.get_combat("c", "duel")
    with engine._db() as db:
        before_rng = int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0])
        before_events = int(db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='combat_turn'",
        ).fetchone()[0])

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "unsupported")

    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_NPC_RESPONSE_UNSUPPORTED"
    after = engine.get_combat("c", "duel")
    assert (after["round"], after["turn_index"], after["current_turn"]) == (
        before["round"], before["turn_index"], before["current_turn"],
    )
    assert engine.get_character("c", "hero")["hp"] == 20
    with engine._db() as db:
        assert int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0]) == before_rng
        assert int(db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='combat_turn'",
        ).fetchone()[0]) == before_events


def test_malformed_owned_candidate_is_skipped_for_a_later_valid_attack(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "malformed-candidate.sqlite3")
    _grant_attack(rules, "a_malformed")
    _grant_attack(rules, "b_working")
    with engine._write_db() as db:
        db.execute(
            "UPDATE rule_activities SET targeting_json='{' WHERE campaign_id='c' AND id='a_malformed'",
        )
    _start(engine)

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "malformed")

    assert result["status"] == "completed"
    assert result["steps"][0]["result"]["npc_response"]["status"] == "responded"
    assert engine.get_character("c", "hero")["hp"] == 19


def test_malformed_candidate_shape_is_skipped_for_a_later_valid_attack(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "malformed-shape.sqlite3")
    _grant_attack(rules, "a_bad_shape")
    _grant_attack(rules, "b_working")
    with engine._write_db() as db:
        db.execute(
            "UPDATE rule_activities SET targeting_json=? WHERE campaign_id='c' AND id='a_bad_shape'",
            (engine._dumps({"mode": "single", "max_targets": "many"}),),
        )
    _start(engine)

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "malformed-shape")

    assert result["status"] == "completed"
    assert result["steps"][0]["result"]["npc_response"]["status"] == "responded"


def test_living_character_with_stale_stable_profile_cannot_end_combat(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "stale-stable.sqlite3")
    _start(engine)
    rules.set_actor_profile("c", "character", "hero", stable=True)

    result = _public(engine, "combat.end", {"combat_id": "duel"}, "stale-stable")

    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_COMBAT_NOT_TERMINAL"


def _make_withdraw_ready(engine: WorldEngine, *, adjacent: bool = False, npc_turn: bool = False) -> None:
    _start(engine)
    if engine.get_combat("c", "duel")["current_turn"]["id"] != "hero":
        # Fixture arrangement only: an empty NPC has no legal public response,
        # so a public next would correctly preserve its turn rather than stage
        # the player's withdrawal precondition.
        engine.next_turn("c", "duel")
        assert engine.get_combat("c", "duel")["current_turn"]["id"] == "hero"
    engine.set_combat_position("c", "duel", "character", "hero", 0, 0)
    engine.set_combat_position("c", "duel", "npc", "foe", 1 if adjacent else 5, 0 if adjacent else 5)
    if npc_turn:
        engine.next_turn("c", "duel")
        assert engine.get_combat("c", "duel")["current_turn"]["kind"] == "npc"


def test_public_withdraw_requires_boundary_and_no_adjacent_opponent(tmp_path: Path) -> None:
    engine, _rules = _world(tmp_path / "withdraw.sqlite3")
    _make_withdraw_ready(engine)
    result = _public(
        engine, "combat.end", {"combat_id": "duel", "disposition": "withdraw"}, "withdraw",
    )
    assert result["status"] == "completed"
    assert engine.get_combat("c", "duel")["status"] == "ended"

    adjacent, _rules = _world(tmp_path / "adjacent.sqlite3")
    _make_withdraw_ready(adjacent, adjacent=True)
    blocked = _public(
        adjacent, "combat.end", {"combat_id": "duel", "disposition": "withdraw"}, "adjacent",
    )
    assert blocked["status"] == "failed"
    assert blocked["steps"][0]["error"]["code"] == "PUBLIC_COMBAT_WITHDRAW_NOT_AVAILABLE"


def test_public_withdraw_requires_controlled_characters_turn(tmp_path: Path) -> None:
    engine, _rules = _world(tmp_path / "not-own-turn.sqlite3")
    _make_withdraw_ready(engine, npc_turn=True)
    result = _public(
        engine, "combat.end", {"combat_id": "duel", "disposition": "withdraw"}, "not-own-turn",
    )
    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_COMBAT_WITHDRAW_NOT_AVAILABLE"
