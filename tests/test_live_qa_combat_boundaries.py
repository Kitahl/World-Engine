"""Public-turn witnesses for unresolved combat authority boundaries.

These are intentionally assertions of the current exposed behavior.  They
provide a compact, repeatable repro for policy work rather than treating a
trusted engine call as evidence about the player surface.
"""

from __future__ import annotations

from pathlib import Path

from world_engine.engine import WorldEngine


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Combat QA", "2020-01-01T00:00:00+00:00")
    engine.set_simulation_seed("c", 1701)
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character("c", "hero", "Hero", hp=20, max_hp=20, location="square")
    engine.upsert_npc("c", "hostile", "Hostile", hp=20, max_hp=20, location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities")
    return engine


def _turn(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
        idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _start(engine: WorldEngine, key: str = "start") -> dict:
    return _turn(
        engine,
        "combat.start",
        {
            "combat_id": "fight",
            "location": "square",
            "participants": [
                {"kind": "character", "id": "hero"},
                {"kind": "npc", "id": "hostile"},
            ],
        },
        key,
    )


def _next(engine: WorldEngine, key: str) -> dict:
    return _turn(engine, "combat.next", {"combat_id": "fight"}, key)


def test_public_next_does_not_skip_an_empty_hostile_turn(tmp_path: Path) -> None:
    engine = _world(tmp_path / "skip-hostile.sqlite3")
    assert _start(engine)["status"] == "completed"
    hero_hp = engine.get_character("c", "hero")["hp"]
    advanced = _next(engine, "resolve-empty-hostile")

    assert advanced["status"] == "failed"
    current = engine.get_combat("c", "fight")["current_turn"]
    assert (current["kind"], current["id"]) == ("character", "hero")
    assert engine.get_character("c", "hero")["hp"] == hero_hp
    assert advanced["steps"][0]["error"]["code"] == "PUBLIC_NPC_RESPONSE_UNSUPPORTED"


def test_public_player_cannot_end_an_active_local_combat_without_resolution(tmp_path: Path) -> None:
    engine = _world(tmp_path / "end-hostile.sqlite3")
    assert _start(engine)["status"] == "completed"

    ended = _turn(
        engine,
        "combat.end",
        {"combat_id": "fight", "reason": "player ended active combat"},
        "end-active-hostile",
    )

    assert ended["status"] == "failed"
    assert ended["steps"][0]["error"]["code"] == "PUBLIC_COMBAT_NOT_TERMINAL"
    assert engine.get_combat("c", "fight")["status"] == "active"
    assert engine.get_npc("c", "hostile")["status"] == "alive"
    assert engine.get_npc("c", "hostile")["hp"] == 20


def test_public_start_stages_owned_generated_basic_strike_without_positions(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "generated-starter-no-positions.sqlite3")
    engine.ensure_campaign("c", "Generated combat", "2020-01-01T00:00:00+00:00")
    engine.set_simulation_seed("c", 1701)
    staged = engine.stage_generated_world(
        "c", "generated", "combat-qa-seed", namespace="combatqa", mode="bootstrap",
        expected_revision=engine.get_campaign("c")["revision"],
    )
    assert engine.author_validate("c", "generated")["valid"]
    assert engine.author_dry_run("c", "generated", days=1)["passed"]
    assert engine.author_promote("c", "generated")["status"] == "promoted"
    hero_id = staged["generation"]["payload"]["characters"][0]["id"]
    location = engine.get_character("c", hero_id)["location"]
    engine.upsert_npc("c", "local-dummy", "Local Dummy", hp=20, max_hp=20, location=location)
    engine.ensure_save_slot_for_campaign("c", active_character_id=hero_id, activate=True)
    engine.resolve_turn("c", mode="capabilities")

    started = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=hero_id,
        enforce_pbem=True,
        idempotency_key="public-start-without-positions",
        intents=[{
            "capability": "combat.start",
            "parameters": {
                "combat_id": "generated-fight",
                "location": location,
                "participants": [
                    {"kind": "character", "id": hero_id},
                    {"kind": "npc", "id": "local-dummy"},
                ],
            },
        }],
    )
    assert started["status"] == "completed"

    combat = engine.get_combat("c", "generated-fight")
    if combat["current_turn"]["id"] != hero_id:
        advance = engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id=hero_id,
            enforce_pbem=True,
            idempotency_key="skip-to-hero",
            intents=[{"capability": "combat.next", "parameters": {"combat_id": "generated-fight"}}],
        )
        assert advance["status"] == "completed"

    strike = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=hero_id,
        enforce_pbem=True,
        idempotency_key="public-starter-strike-without-positions",
        intents=[{
            "capability": "rules.generic",
            "parameters": {
                "operation": "resolve_activity",
                "payload": {
                    "activity_id": "combatqa__basic_strike",
                    "combat_id": "generated-fight",
                    "targets": [{"kind": "npc", "id": "local-dummy"}],
                },
            },
        }],
    )

    positions = engine.get_combat("c", "generated-fight")["positions"]
    assert {(item["actor_kind"], item["actor_id"]) for item in positions} == {
        ("character", hero_id),
        ("npc", "local-dummy"),
    }
    assert len({(item["x"], item["y"]) for item in positions}) == 2
    assert strike["status"] == "completed"
    resolved = strike["steps"][0]["result"]
    assert resolved["activity"]["id"] == "combatqa__basic_strike"
    assert resolved["results"][0]["spatial"]["distance_cells"] == 1


def test_abstract_fallback_staging_is_deterministic_across_participant_order(
    tmp_path: Path,
) -> None:
    first = _world(tmp_path / "first.sqlite3")
    second = _world(tmp_path / "second.sqlite3")
    first_result = _turn(
        first,
        "combat.start",
        {"combat_id": "first", "location": "square", "participants": [
            {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "hostile"},
        ]},
        "first",
    )
    second_result = _turn(
        second,
        "combat.start",
        {"combat_id": "second", "location": "square", "participants": [
            {"kind": "npc", "id": "hostile"}, {"kind": "character", "id": "hero"},
        ]},
        "second",
    )
    assert first_result["status"] == second_result["status"] == "completed"
    first_positions = sorted(
        (item["actor_kind"], item["actor_id"], item["x"], item["y"])
        for item in first.get_combat("c", "first")["positions"]
    )
    second_positions = sorted(
        (item["actor_kind"], item["actor_id"], item["x"], item["y"])
        for item in second.get_combat("c", "second")["positions"]
    )
    assert first_positions == second_positions


def test_legacy_position_repair_is_safe_and_never_overwrites_existing_staging(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "repair.sqlite3")
    participants = [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "hostile"}]
    engine.start_combat(
        "c", "trusted", "square", participants,
        positions=[
            {"kind": "character", "id": "hero", "x": 0, "y": 0},
            {"kind": "npc", "id": "hostile", "x": 1, "y": 0},
        ],
    )
    before = engine.get_combat("c", "trusted")["positions"]
    assert engine.repair_missing_combat_positions("c", "trusted") == {
        "campaign_id": "c", "combat_id": "trusted", "status": "unchanged", "reason": "positions_present",
    }
    assert engine.get_combat("c", "trusted")["positions"] == before

    with engine._write_db() as db:
        db.execute("DELETE FROM combat_positions WHERE campaign_id='c' AND combat_id='trusted'")
    repaired = engine.repair_missing_combat_positions("c", "trusted")
    assert repaired["status"] == "repaired"
    assert repaired["canonical_world_geometry"] is False
    positions = engine.get_combat("c", "trusted")["positions"]
    assert len(positions) == 2
    assert len({(item["x"], item["y"]) for item in positions}) == 2
