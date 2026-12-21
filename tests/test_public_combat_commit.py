"""Public combat authority is rechecked inside each committing transaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from world_engine.action_errors import ActionContractError
from world_engine.engine import WorldEngine


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Public combat", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.upsert_character("c", "other", "Other", location="square")
    engine.upsert_npc("c", "guard", "Guard", location="square", hp=10, max_hp=10)
    engine.upsert_npc("c", "remote-guard", "Remote Guard", location="remote", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities")
    return engine


def _public_start(engine: WorldEngine, location: str, participants: list[dict], *, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{
            "capability": "combat.start",
            "parameters": {"combat_id": "public-combat", "location": location, "participants": participants},
        }],
        enforce_pbem=True,
        idempotency_key=key,
    )


def _assert_unavailable(result: dict) -> None:
    step = result["steps"][0]
    # Static action-boundary reference preflight may reject before the
    # committing provider; a commit-time recheck reports the same public
    # envelope as a failed step. PBEM policy is disabled and owns neither path.
    assert step["status"] in {"failed", "rejected_by_action_boundary"}
    assert step["error"] == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }


def test_public_combat_start_requires_existing_local_location_and_participants(tmp_path: Path) -> None:
    engine = _world(tmp_path / "start.sqlite3")
    participants = [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}]
    before = engine.get_campaign("c")
    _assert_unavailable(_public_start(engine, "missing", participants, key="missing-location"))
    assert engine.get_campaign("c") == before

    _assert_unavailable(
        _public_start(
            engine,
            "square",
            [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "remote-guard"}],
            key="remote-participant",
        )
    )
    with pytest.raises(KeyError):
        engine.get_combat("c", "public-combat")

    result = _public_start(engine, "square", participants, key="local-public-combat")
    assert result["status"] == "completed"
    assert engine.get_combat("c", "public-combat")["location"] == "square"


def test_public_next_and_end_hide_missing_or_nonparticipant_combat(tmp_path: Path) -> None:
    engine = _world(tmp_path / "next-end.sqlite3")
    engine.start_combat(
        "c", "other-combat", "square",
        [{"kind": "character", "id": "other"}, {"kind": "npc", "id": "guard"}],
    )

    for operation, combat_id in (("combat.next", "missing"), ("combat.end", "other-combat")):
        result = engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="hero",
            intents=[{"capability": operation, "parameters": {"combat_id": combat_id}}],
            enforce_pbem=True,
            idempotency_key=f"{operation}-{combat_id}",
        )
        _assert_unavailable(result)


def test_trusted_combat_setup_remains_available_without_public_opt_in(tmp_path: Path) -> None:
    engine = _world(tmp_path / "trusted.sqlite3")
    result = engine.start_combat(
        "c", "trusted-remote", "remote",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
    )
    assert result["location"] == "remote"


def test_direct_public_commit_uses_same_safe_unavailable_envelope(tmp_path: Path) -> None:
    engine = _world(tmp_path / "direct.sqlite3")
    with pytest.raises(ActionContractError) as raised:
        engine.start_combat(
            "c", "direct-missing", "missing",
            [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
            require_player_authority=True,
            controlled_actor_id="hero",
        )
    assert raised.value.public_detail()["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def test_direct_public_commit_requires_the_active_save_character(tmp_path: Path) -> None:
    engine = _world(tmp_path / "save-binding.sqlite3")
    slot = engine.get_active_save_slot()
    assert slot is not None
    engine.bind_save_slot_character(slot["slot_id"], "other")

    with pytest.raises(ActionContractError) as raised:
        engine.start_combat(
            "c", "wrong-save-character", "square",
            [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
            require_player_authority=True,
            controlled_actor_id="hero",
        )
    assert raised.value.public_detail()["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def test_public_combat_commit_rechecks_locality_after_preflight(
    tmp_path: Path, monkeypatch
) -> None:
    engine = _world(tmp_path / "changed-before-commit.sqlite3")
    original_start = engine.start_combat

    def move_guard_then_start(*args, **kwargs):
        # The public planner observed guard at square.  A trusted concurrent
        # update relocates it before this provider transaction opens.
        engine.move_actor("c", "npc", "guard", "remote", "test relocation")
        return original_start(*args, **kwargs)

    monkeypatch.setattr(engine, "start_combat", move_guard_then_start)
    result = _public_start(
        engine,
        "square",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
        key="participant-moved",
    )

    _assert_unavailable(result)
    with pytest.raises(KeyError):
        engine.get_combat("c", "public-combat")
    assert engine.get_character("c", "hero")["location"] == "square"


@pytest.mark.parametrize("capability,method_name", [
    ("combat.next", "next_turn"),
    ("combat.end", "end_combat"),
])
def test_public_lifecycle_hides_combat_deleted_after_preflight(
    tmp_path: Path, monkeypatch, capability: str, method_name: str
) -> None:
    engine = _world(tmp_path / f"deleted-{method_name}.sqlite3")
    engine.start_combat(
        "c", "owned-combat", "square",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
    )
    original = getattr(engine, method_name)

    def delete_then_commit(*args, **kwargs):
        # PBEM observed an actor-owned combat. A trusted concurrent write
        # removes it before the public provider transaction begins.
        with engine._write_db() as db:
            db.execute(
                "DELETE FROM combats WHERE campaign_id=? AND id=?",
                ("c", "owned-combat"),
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, method_name, delete_then_commit)
    revision_before = engine.get_campaign("c")["revision"]
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"capability": capability, "parameters": {"combat_id": "owned-combat"}}],
        enforce_pbem=True,
        idempotency_key=f"deleted-{method_name}",
    )

    _assert_unavailable(result)
    assert engine.get_campaign("c")["revision"] == revision_before
    with pytest.raises(KeyError):
        engine.get_combat("c", "owned-combat")


def test_public_start_does_not_overwrite_combat_created_after_preflight(
    tmp_path: Path, monkeypatch
) -> None:
    engine = _world(tmp_path / "same-id-race.sqlite3")
    original_start = engine.start_combat

    def create_other_combat_then_start(*args, **kwargs):
        # PBEM observed an unused id. Another trusted writer claims it before
        # the public provider transaction begins.
        original_start(
            "c", "public-combat", "square",
            [{"kind": "character", "id": "other"}, {"kind": "npc", "id": "guard"}],
        )
        return original_start(*args, **kwargs)

    monkeypatch.setattr(engine, "start_combat", create_other_combat_then_start)
    result = _public_start(
        engine,
        "square",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guard"}],
        key="same-id-created-after-preflight",
    )

    _assert_unavailable(result)
    assert {
        (item["kind"], item["id"])
        for item in engine.get_combat("c", "public-combat")["participants"]
    } == {("character", "other"), ("npc", "guard")}


def test_public_start_duplicate_request_replays_before_existing_id_guard(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "idempotent-start.sqlite3")
    participants = [
        {"kind": "character", "id": "hero"},
        {"kind": "npc", "id": "guard"},
    ]
    first = _public_start(
        engine, "square", participants, key="idempotent-public-start"
    )
    revision_after_first = engine.get_campaign("c")["revision"]
    replay = _public_start(
        engine, "square", participants, key="idempotent-public-start"
    )

    assert first["idempotent_replay"] is False
    assert replay["idempotent_replay"] is True
    assert replay["status"] == "completed"
    assert replay["turn_id"] == first["turn_id"]
    assert replay["steps"] == first["steps"]
    assert engine.get_campaign("c")["revision"] == revision_after_first
