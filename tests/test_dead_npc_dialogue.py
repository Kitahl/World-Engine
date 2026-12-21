from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine, turn_router
from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Dialogue availability", "2020-01-01T08:00:00+00:00")
    engine.set_simulation_seed("c", 1701)
    engine.upsert_location("c", "room", "Room")
    engine.upsert_character("c", "hero", "Hero", location="room", hp=10, max_hp=10)
    engine.upsert_npc("c", "guide", "Guide", location="room", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    return engine


def _snapshot(engine: WorldEngine) -> dict[str, Any]:
    campaign = engine.get_campaign("c")
    with engine._db() as db:
        return {
            "revision": campaign["revision"],
            "world_time": campaign["world_time"],
            "rng_counter": int(db.execute(
                "SELECT rng_counter FROM sim_config WHERE campaign_id='c'"
            ).fetchone()[0]),
            "dialogue_events": int(db.execute(
                "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='npc_interaction'"
            ).fetchone()[0]),
        }


def _talk(engine: WorldEngine, npc_id: str, key: str) -> dict[str, Any]:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key=key,
        intents=[{
            "capability": "npc.dialogue.context",
            "parameters": {"npc_id": npc_id, "topic": "hello"},
        }],
    )


def _make_unavailable(engine: WorldEngine, case: str) -> str:
    if case == "dead":
        with engine._write_db() as db:
            db.execute(
                "UPDATE npcs SET hp=0,status='dead' WHERE campaign_id='c' AND id='guide'"
            )
        return "guide"
    if case == "zero_hp":
        with engine._write_db() as db:
            db.execute("UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='guide'")
        return "guide"
    engine.ensure_campaign("other", "Other")
    engine.upsert_location("other", "room", "Room")
    engine.upsert_npc("other", "foreign-guide", "Foreign Guide", location="room")
    return "foreign-guide"


def test_living_local_npc_dialogue_succeeds_and_costs_five_minutes(tmp_path: Path) -> None:
    engine = _world(tmp_path / "living.sqlite3")
    before = _snapshot(engine)

    result = _talk(engine, "guide", "living")
    after = _snapshot(engine)

    assert result["status"] == "completed"
    assert result["steps"][0]["result"]["npc"]["id"] == "guide"
    assert int((
        datetime.fromisoformat(after["world_time"])
        - datetime.fromisoformat(before["world_time"])
    ).total_seconds() // 60) == 5
    assert after["dialogue_events"] == before["dialogue_events"] + 1


@pytest.mark.parametrize("case", ["dead", "zero_hp", "foreign"])
def test_unavailable_npc_references_are_uniform_and_non_mutating(
    tmp_path: Path, case: str,
) -> None:
    engine = _world(tmp_path / f"{case}.sqlite3")
    npc_id = _make_unavailable(engine, case)
    before = _snapshot(engine)

    with pytest.raises(ActionContractError) as raised:
        resolve_action_references(
            engine, "c", actor_kind="character", actor_id="hero",
            capability_id="npc.dialogue.context", parameters={"npc_id": npc_id},
        )
    assert raised.value.public_detail() == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert _snapshot(engine) == before

    result = _talk(engine, npc_id, f"unavailable-{case}")
    step = result["steps"][0]
    assert result["status"] == "failed"
    assert step["error"] == raised.value.public_detail()
    assert step["action_time"]["applied_minutes"] == 0
    assert _snapshot(engine) == before


def test_dialogue_provider_rechecks_death_after_reference_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _world(tmp_path / "race.sqlite3")
    original = turn_router.resolve_action_references
    post_death: dict[str, Any] = {}
    killed = False

    def kill_after_preflight(*args: Any, **kwargs: Any):
        nonlocal killed, post_death
        resolved = original(*args, **kwargs)
        if kwargs.get("capability_id") == "npc.dialogue.context" and not killed:
            killed = True
            with engine._write_db() as db:
                revision = engine._next_revision(db, "c")
                world_time = db.execute(
                    "SELECT world_time FROM campaigns WHERE id='c'"
                ).fetchone()[0]
                engine._mark_npc_dead_db(
                    db, "c", "guide", revision=revision,
                    world_time=world_time, cause="race fixture",
                )
            post_death = _snapshot(engine)
        return resolved

    # The canonical boundary owns preflight when optional PBEM policy is off.
    monkeypatch.setattr(turn_router, "resolve_action_references", kill_after_preflight)
    result = _talk(engine, "guide", "death-race")

    assert killed is True
    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert result["steps"][0]["action_time"]["applied_minutes"] == 0
    assert _snapshot(engine) == post_death
