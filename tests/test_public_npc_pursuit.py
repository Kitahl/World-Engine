"""Bounded public-duel NPC pursuit regressions."""

from __future__ import annotations

from pathlib import Path

from world_engine.engine import WorldEngine
from world_engine.npc_combat import NpcCombatKernel
from world_engine.rules import RulesKernel


def _world(path: Path, *, movement_cells: int = 6) -> tuple[WorldEngine, RulesKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "NPC pursuit", "2020-01-01T00:00:00+00:00")
    engine.set_simulation_seed("c", 1701)
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character(
        "c", "hero", "Hero", hp=20, max_hp=20, ac=10, location="square",
    )
    engine.upsert_npc(
        "c", "foe", "Foe", hp=20, max_hp=20, ac=10, location="square",
    )
    rules = RulesKernel(engine)
    rules.set_actor_profile("c", "npc", "foe", movement_cells=movement_cells)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities")
    return engine, rules


def _public(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
        idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _grant_attack(
    rules: RulesKernel,
    activity_id: str = "npc_strike",
    *,
    range_cells: int = 1,
    consumption: list[dict] | None = None,
) -> None:
    object_id = f"{activity_id}_object"
    rules.define_object("c", object_id, object_id, "other")
    rules.define_activity(
        "c",
        activity_id,
        activity_id,
        "attack",
        object_id=object_id,
        attack={"ability": "str", "proficient": False, "bonus": 30},
        damage=[{"formula": "1", "type": "bludgeoning"}],
        targeting={"mode": "single", "max_targets": 1, "range_cells": range_cells},
        consumption=consumption or [],
    )
    rules.grant_object("c", "npc", "foe", object_id, source="test")


def _start(engine: WorldEngine) -> None:
    result = _public(
        engine,
        "combat.start",
        {
            "combat_id": "duel",
            "location": "square",
            "participants": [
                {"kind": "character", "id": "hero"},
                {"kind": "npc", "id": "foe"},
            ],
        },
        "start",
    )
    assert result["status"] == "completed"


def _position(engine: WorldEngine, kind: str, actor_id: str) -> tuple[int, int]:
    position = next(
        item for item in engine.get_combat("c", "duel")["positions"]
        if (item["actor_kind"], item["actor_id"]) == (kind, actor_id)
    )
    return int(position["x"]), int(position["y"])


def _set_positions(
    engine: WorldEngine,
    *,
    hero: tuple[int, int],
    foe: tuple[int, int],
) -> None:
    engine.set_combat_position("c", "duel", "character", "hero", *hero)
    engine.set_combat_position("c", "duel", "npc", "foe", *foe)


def _combat_move_events(engine: WorldEngine) -> list[dict]:
    with engine._db() as db:
        rows = db.execute(
            """SELECT payload_json FROM events
               WHERE campaign_id='c' AND event_type='combat_move' AND actor_id='foe'
               ORDER BY id""",
        ).fetchall()
    return [engine._loads(row["payload_json"]) for row in rows]


def test_adjacent_owned_attack_is_unchanged_and_does_not_move(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "adjacent.sqlite3")
    _grant_attack(rules)
    _start(engine)
    _set_positions(engine, hero=(11, 10), foe=(10, 9))

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-adjacent")

    assert result["status"] == "completed"
    response = result["steps"][0]["result"]["npc_response"]
    assert response["status"] == "responded"
    assert "reason" not in response
    assert response["damage_applied"] == 1
    assert _position(engine, "npc", "foe") == (10, 9)
    assert _combat_move_events(engine) == []


def test_reachable_pursuit_moves_then_uses_the_same_owned_attack(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "reachable.sqlite3")
    _grant_attack(rules)
    _start(engine)
    _set_positions(engine, hero=(12, 10), foe=(10, 9))

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-pursuit")

    assert result["status"] == "completed"
    response = result["steps"][0]["result"]["npc_response"]
    assert response["status"] == "responded"
    assert "reason" not in response
    assert response["damage_applied"] == 1
    assert response["movement"]["position"] == {"x": 11, "y": 9}
    assert response["movement"]["movement_cost"] == 1
    assert _position(engine, "npc", "foe") == (11, 9)
    moves = _combat_move_events(engine)
    assert len(moves) == 1
    assert moves[0]["movement_cost"] == 1
    assert moves[0]["movement_remaining"] == 5


def test_too_far_commits_an_authoritative_movement_only_turn(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "too-far.sqlite3")
    rules.set_resource("c", "npc", "foe", "charge", 1, 1)
    _grant_attack(rules, consumption=[{"resource": "charge", "amount": 1}])
    _start(engine)
    _set_positions(engine, hero=(9, 9), foe=(0, 0))
    with engine._db() as db:
        before_rng = int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0])

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-too-far")

    assert result["status"] == "completed"
    response = result["steps"][0]["result"]["npc_response"]
    assert response["status"] == "responded"
    assert response["reason"] == "pursuit_movement_only"
    assert response["damage_applied"] == 0
    assert response["movement"]["position"] == {"x": 6, "y": 6}
    assert response["movement"]["movement_cost"] == 6
    assert response["movement"]["movement_remaining"] == 0
    assert engine.get_character("c", "hero")["hp"] == 20
    assert _position(engine, "npc", "foe") == (6, 6)
    moves = _combat_move_events(engine)
    assert len(moves) == 1
    assert moves[0]["movement_cost"] == 6
    assert moves[0]["movement_remaining"] == 0
    with engine._db() as db:
        assert int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0]) == before_rng
        assert int(db.execute(
            """SELECT current_value FROM rule_resources
               WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='foe'
                 AND resource_key='charge'""",
        ).fetchone()[0]) == 1
        assert int(db.execute(
            """SELECT COUNT(*) FROM events
               WHERE campaign_id='c' AND event_type='rule_activity' AND actor_id='foe'""",
        ).fetchone()[0]) == 0


def test_pursuit_avoids_blocked_and_occupied_cells(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "obstacles.sqlite3")
    _grant_attack(rules)
    engine.upsert_npc(
        "c", "bystander", "Bystander", hp=20, max_hp=20, ac=10, location="square",
    )
    _start(engine)
    _set_positions(engine, hero=(4, 0), foe=(0, 0))
    engine.set_combat_terrain("c", "duel", 1, 0, kind="wall", blocks_los=True)
    engine.set_combat_position("c", "duel", "npc", "bystander", 1, 1)

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-obstacles")

    assert result["status"] == "completed"
    assert result["steps"][0]["result"]["npc_response"]["damage_applied"] == 1
    move_path = _combat_move_events(engine)[0]["path"]
    visited = {(cell["x"], cell["y"]) for cell in move_path}
    assert (1, 0) not in visited
    assert (1, 1) not in visited
    assert _position(engine, "npc", "foe") not in {(1, 0), (1, 1)}


def test_fully_blocked_pursuit_returns_an_explicit_bounded_outcome(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "blocked.sqlite3")
    _grant_attack(rules)
    _start(engine)
    _set_positions(engine, hero=(4, 4), foe=(0, 0))
    for cell in ((0, 1), (1, 0), (1, 1)):
        engine.set_combat_terrain("c", "duel", *cell, kind="wall", blocks_los=True)
    if engine.get_combat("c", "duel")["current_turn"]["kind"] != "npc":
        engine.next_turn("c", "duel")
    combat = engine.get_combat("c", "duel")

    with engine._write_db() as db:
        response = NpcCombatKernel(engine).resolve_public_duel_response_db(
            db, "c", combat, "hero",
        )

    assert response == {
        "status": "unsupported",
        "reason": "no_reachable_attack_position",
        "candidates_rejected": 1,
    }
    assert _position(engine, "npc", "foe") == (0, 0)
    assert _combat_move_events(engine) == []


def test_zero_movement_budget_does_not_invent_progress_or_an_attack(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "zero-budget.sqlite3", movement_cells=0)
    _grant_attack(rules)
    _start(engine)
    _set_positions(engine, hero=(3, 0), foe=(0, 0))
    before = engine.get_combat("c", "duel")

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-zero-budget")

    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_NPC_RESPONSE_UNSUPPORTED"
    after = engine.get_combat("c", "duel")
    assert (after["round"], after["turn_index"], after["current_turn"]) == (
        before["round"], before["turn_index"], before["current_turn"],
    )
    assert _position(engine, "npc", "foe") == (0, 0)
    assert engine.get_character("c", "hero")["hp"] == 20
    assert _combat_move_events(engine) == []


def test_pursuit_search_cap_fails_closed_without_partial_movement(
    tmp_path: Path, monkeypatch,
) -> None:
    engine, rules = _world(tmp_path / "search-cap.sqlite3")
    _grant_attack(rules)
    _start(engine)
    _set_positions(engine, hero=(9, 9), foe=(0, 0))
    if engine.get_combat("c", "duel")["current_turn"]["kind"] != "npc":
        engine.next_turn("c", "duel")
    combat = engine.get_combat("c", "duel")
    monkeypatch.setattr(NpcCombatKernel, "MAX_PURSUIT_EXPANSIONS", 1)

    with engine._write_db() as db:
        response = NpcCombatKernel(engine).resolve_public_duel_response_db(
            db, "c", combat, "hero",
        )

    assert response == {
        "status": "unsupported",
        "reason": "pursuit_search_cap_reached",
        "candidates_rejected": 1,
    }
    assert _position(engine, "npc", "foe") == (0, 0)
    assert _combat_move_events(engine) == []


def test_no_legal_owned_attack_configuration_remains_unsupported(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "no-attack.sqlite3")
    object_id = "utility_object"
    rules.define_object("c", object_id, object_id, "other")
    rules.define_activity(
        "c",
        "not_an_attack",
        "not_an_attack",
        "utility",
        object_id=object_id,
        targeting={"mode": "self", "max_targets": 1},
    )
    rules.grant_object("c", "npc", "foe", object_id, source="test")
    _start(engine)
    _set_positions(engine, hero=(3, 0), foe=(0, 0))

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-no-attack")

    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_NPC_RESPONSE_UNSUPPORTED"
    assert _position(engine, "npc", "foe") == (0, 0)
    assert _combat_move_events(engine) == []


def test_failed_post_move_candidate_rolls_back_position_rng_resources_and_events(
    tmp_path: Path,
) -> None:
    engine, rules = _world(tmp_path / "rollback.sqlite3")
    _grant_attack(
        rules,
        consumption=[{"resource": "missing_charge", "amount": 1}],
    )
    _start(engine)
    _set_positions(engine, hero=(2, 0), foe=(0, 0))
    before_combat = engine.get_combat("c", "duel")
    before_campaign = engine.get_campaign("c")
    with engine._db() as db:
        before_rng = int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0])
        before_events = int(db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c'",
        ).fetchone()[0])

    result = _public(engine, "combat.next", {"combat_id": "duel"}, "next-rollback")

    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "PUBLIC_NPC_RESPONSE_UNSUPPORTED"
    after_combat = engine.get_combat("c", "duel")
    assert (after_combat["round"], after_combat["turn_index"], after_combat["current_turn"]) == (
        before_combat["round"], before_combat["turn_index"], before_combat["current_turn"],
    )
    assert _position(engine, "npc", "foe") == (0, 0)
    assert engine.get_character("c", "hero")["hp"] == 20
    assert engine.get_campaign("c")["revision"] == before_campaign["revision"]
    with engine._db() as db:
        assert int(db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'",
        ).fetchone()[0]) == before_rng
        assert int(db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c'",
        ).fetchone()[0]) == before_events
    assert _combat_move_events(engine) == []
