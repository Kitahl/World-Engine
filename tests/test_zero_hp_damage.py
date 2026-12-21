from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.rules import RulesKernel


def _world(path: Path, *, hp: int = 0, max_hp: int = 10) -> tuple[WorldEngine, RulesKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Zero HP damage", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "room", "Room")
    engine.upsert_character(
        "c", "hero", "Hero", hp=hp, max_hp=max_hp, ac=10, location="room",
    )
    return engine, RulesKernel(engine)


def _profile(engine: WorldEngine, rules: RulesKernel) -> dict[str, Any]:
    with engine._db() as db:
        return rules._profile_db(db, "c", "character", "hero")


def _damage(
    engine: WorldEngine,
    rules: RulesKernel,
    amount: int,
    *,
    damage_type: str = "force",
    critical: bool = False,
) -> dict[str, Any]:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return rules._apply_damage_db(
            db,
            "c",
            "character",
            "hero",
            [{"type": damage_type, "raw": amount}],
            revision=revision,
            source_name="test damage",
            critical=critical,
        )


def test_damage_at_zero_adds_one_failure_and_only_one_death_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, rules = _world(tmp_path / "normal.sqlite3")
    rules.set_actor_profile(
        "c", "character", "hero", death_successes=1, death_failures=2,
        stable=False,
    )
    triggers: list[str] = []

    def reactions(_db: Any, _campaign: str, trigger: str, _context: dict, **_kwargs: Any) -> dict:
        triggers.append(trigger)
        return {"trigger": trigger, "eligible_count": 0, "applied": [], "truncated": False, "cap": 0}

    monkeypatch.setattr(rules, "_fire_reactions_db", reactions)
    first = _damage(engine, rules, 1)
    second = _damage(engine, rules, 1)

    assert first["died"] is True
    assert second["died"] is False
    assert engine.get_character("c", "hero")["status"] == "dead"
    assert _profile(engine, rules)["death_failures"] == 3
    assert triggers.count("on_death") == 1


def test_server_rolled_critical_adds_two_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, rules = _world(tmp_path / "critical.sqlite3")
    engine.upsert_npc("c", "foe", "Foe", hp=10, max_hp=10, ac=10, location="room")
    rules.set_actor_profile("c", "character", "hero", death_failures=1)
    rules.define_object("c", "claw", "Claw", "monster_feature")
    rules.define_activity(
        "c", "claw_attack", "Claw", "attack", object_id="claw",
        attack={"ability": "str", "proficient": False},
        damage=[{"formula": "1", "type": "slashing"}],
        targeting={"mode": "single", "max_targets": 1, "range_cells": 1},
    )
    rules.grant_object("c", "npc", "foe", "claw")

    def natural_twenty(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"natural": 20, "modifier": 0, "total": 20, "dc": 10, "mode": "normal", "success": True}

    monkeypatch.setattr(engine, "_resolve_check_db", natural_twenty)
    result = rules.resolve_activity(
        "c", "claw_attack", "npc", "foe",
        targets=[{"kind": "character", "id": "hero"}],
    )

    assert result["results"][0]["critical"] is True
    assert result["results"][0]["damage"]["died"] is True
    assert _profile(engine, rules)["death_failures"] == 3
    assert engine.get_character("c", "hero")["status"] == "dead"


def test_damage_at_zero_ends_stability_even_when_temp_hp_absorbs_it(tmp_path: Path) -> None:
    engine, rules = _world(tmp_path / "temporary.sqlite3")
    rules.set_actor_profile(
        "c", "character", "hero", temp_hp=5, death_successes=3,
        death_failures=0, stable=True,
    )

    result = _damage(engine, rules, 1)
    profile = _profile(engine, rules)

    assert result["temp_hp_absorbed"] == 1
    assert result["new_hp"] == 0
    assert profile["temp_hp"] == 4
    assert profile["stable"] is False
    assert profile["death_successes"] == 0
    assert profile["death_failures"] == 1


@pytest.mark.parametrize("case", ["immune", "zero", "cancelled"])
def test_no_applied_damage_at_zero_does_not_change_death_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    engine, rules = _world(tmp_path / f"{case}.sqlite3")
    changes: dict[str, Any] = {"death_successes": 3, "stable": True}
    if case == "immune":
        changes["immunities"] = ["force"]
    rules.set_actor_profile("c", "character", "hero", **changes)
    if case == "cancelled":
        def reactions(_db: Any, _campaign: str, trigger: str, _context: dict, **_kwargs: Any) -> dict:
            applied = [{"cancel_damage": True}] if trigger == "before_damage" else []
            return {"trigger": trigger, "eligible_count": len(applied), "applied": applied, "truncated": False, "cap": 1}
        monkeypatch.setattr(rules, "_fire_reactions_db", reactions)

    result = _damage(engine, rules, 0 if case == "zero" else 5)
    profile = _profile(engine, rules)

    assert result["applied_total"] == 0
    assert profile["stable"] is True
    assert profile["death_successes"] == 3
    assert profile["death_failures"] == 0
    assert engine.get_character("c", "hero")["status"] == "alive"


@pytest.mark.parametrize(
    ("hp", "amount", "expected_dead"),
    [(5, 14, False), (5, 15, True), (0, 10, True)],
)
def test_massive_damage_exact_boundaries(
    tmp_path: Path, hp: int, amount: int, expected_dead: bool,
) -> None:
    engine, rules = _world(
        tmp_path / f"massive-{hp}-{amount}.sqlite3", hp=hp, max_hp=10,
    )

    result = _damage(engine, rules, amount)

    assert result["died"] is expected_dead
    assert (engine.get_character("c", "hero")["status"] == "dead") is expected_dead
    if not expected_dead:
        assert result["unconscious"] is True

