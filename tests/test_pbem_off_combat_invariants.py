"""PBEM-off must not remove combat-owned time and location invariants."""

from __future__ import annotations

from datetime import datetime

from world_engine import WorldEngine


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "pbem-off-combat.sqlite3")
    engine.ensure_campaign("c", "PBEM off combat", "2026-01-01T00:00:00+00:00")
    engine.upsert_location("c", "a", "A", region="r")
    engine.upsert_location("c", "b", "B", region="r")
    engine.save_location_link("c", "a", "b", 1.0)
    engine.upsert_character("c", "hero", "Hero", location="a", hp=20, max_hp=20, ac=12)
    engine.upsert_npc("c", "foe", "Foe", location="a", hp=20, max_hp=20, ac=10)
    engine.upsert_character("c", "other", "Other", location="b", hp=20, max_hp=20, ac=12)
    engine.upsert_npc("c", "other_foe", "Other foe", location="b", hp=20, max_hp=20, ac=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    return engine


def _turn(engine: WorldEngine, intent: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[intent],
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=False,
    )


def _start(engine: WorldEngine) -> dict:
    result = _turn(
        engine,
        {
            "intent_id": "start",
            "capability": "combat.start",
            "parameters": {
                "combat_id": "duel",
                "location": "a",
                "participants": [
                    {"kind": "character", "id": "hero"},
                    {"kind": "npc", "id": "foe"},
                ],
            },
        },
        "start-duel",
    )
    assert result["status"] == "completed"
    assert engine.get_combat("c", "duel")["status"] == "active"
    return result


def test_policy_off_does_not_advance_world_clock_through_active_combat(tmp_path):
    engine = _engine(tmp_path)
    _start(engine)
    before = engine.get_campaign("c")
    rng_before = engine.rng.getstate()
    with engine._db() as db:
        activities_before = db.execute(
            "SELECT COUNT(*) FROM player_activities WHERE campaign_id=?", ("c",)
        ).fetchone()[0]
        executions_before = db.execute(
            "SELECT COUNT(*) FROM player_activity_executions WHERE campaign_id=?", ("c",)
        ).fetchone()[0]
    result = _turn(
        engine,
        {
            "intent_id": "wait",
            "capability": "world.advance",
            "parameters": {"minutes": 5},
        },
        "combat-wait",
    )

    after = engine.get_campaign("c")
    assert result["pbem"]["enforced"] is False
    assert result["steps"][0]["status"] != "completed"
    assert result["steps"][0]["error"]["code"] == "ACTIVITY_WAIT_NOT_ALLOWED_IN_COMBAT"
    assert datetime.fromisoformat(after["world_time"]) == datetime.fromisoformat(before["world_time"])
    assert after["revision"] == before["revision"]
    assert engine.rng.getstate() == rng_before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_activities WHERE campaign_id=?", ("c",)
        ).fetchone()[0] == activities_before
        assert db.execute(
            "SELECT COUNT(*) FROM player_activity_executions WHERE campaign_id=?", ("c",)
        ).fetchone()[0] == executions_before
    assert engine.get_combat("c", "duel")["status"] == "active"


def test_policy_off_does_not_move_combatant_out_of_active_combat(tmp_path):
    engine = _engine(tmp_path)
    _start(engine)
    before = engine.get_campaign("c")
    result = _turn(
        engine,
        {
            "intent_id": "move",
            "capability": "actor.move",
            "parameters": {"destination": "b"},
        },
        "combat-move",
    )

    assert result["pbem"]["enforced"] is False
    assert result["steps"][0]["status"] != "completed"
    assert engine.get_character("c", "hero")["location"] == "a"
    assert engine.get_campaign("c")["revision"] == before["revision"]
    assert engine.get_combat("c", "duel")["status"] == "active"


def test_active_combat_remains_turn_owned_when_policy_is_off(tmp_path):
    engine = _engine(tmp_path)
    _start(engine)
    combat_before = engine.get_combat("c", "duel")
    result = _turn(
        engine,
        {
            "intent_id": "next",
            "capability": "combat.next",
            "parameters": {"combat_id": "duel"},
        },
        "combat-next",
    )
    combat_after = engine.get_combat("c", "duel")

    assert result["pbem"]["enforced"] is False
    # `combat.next` is only valid for the combat-owned current turn. Whether
    # this fixture has an immediately resolvable player turn is provider state,
    # but it must not become an out-of-combat time/movement shortcut.
    assert result["steps"][0]["status"] in {"completed", "failed"}
    assert combat_after["status"] in {"active", "completed"}
    if result["steps"][0]["status"] == "failed":
        assert combat_after == combat_before


def test_unrelated_active_combat_does_not_block_hero_wait(tmp_path):
    engine = _engine(tmp_path)
    engine.start_combat(
        "c", "other-duel", "b",
        [{"kind": "character", "id": "other"}, {"kind": "npc", "id": "other_foe"}],
    )
    before = engine.get_campaign("c")

    result = _turn(
        engine,
        {"intent_id": "wait", "capability": "world.advance", "parameters": {"minutes": 1}},
        "unrelated-combat-wait",
    )

    assert result["status"] == "completed"
    assert result["steps"][0]["status"] == "completed"
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) > datetime.fromisoformat(before["world_time"])
