"""Read-only turn-result caches must be invalidated with context compiler changes."""

import pytest

from world_engine import WorldEngine
from world_engine import turn_router


def _engine(tmp_path):
    engine = WorldEngine(tmp_path / "context-version.sqlite3")
    engine.ensure_campaign("c", "Context cache version", "1492-01-01T05:00:00+00:00")
    engine.upsert_location("c", "gate", "Gate")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, ac=12, location="gate")
    return engine


@pytest.mark.parametrize("idempotency_key", [None, "context-read-once"])
def test_context_only_recompiles_when_projection_version_changes(
    tmp_path, monkeypatch, idempotency_key
):
    engine = _engine(tmp_path)
    request = {
        "actor_kind": "character",
        "actor_id": "hero",
        "mode": "context_only",
        "enforce_pbem": True,
    }
    if idempotency_key is not None:
        request["idempotency_key"] = idempotency_key
    monkeypatch.setattr(turn_router, "CONTEXT_COMPILER_VERSION", "WECC-test-old")
    old = engine.resolve_turn("c", **request)

    monkeypatch.setattr(turn_router, "CONTEXT_COMPILER_VERSION", "WECC-test-new")
    refreshed = engine.resolve_turn("c", **request)

    assert old["status"] == refreshed["status"] == "planned"
    assert old["turn_id"] != refreshed["turn_id"]
    assert refreshed["idempotent_replay"] is False
    assert old["context_packet"]["compilation_id"] != refreshed["context_packet"]["compilation_id"]
    with engine._db() as db:
        receipt = db.execute(
            "SELECT compiler_version FROM context_compile_receipts "
            "WHERE campaign_id=? AND compile_id=?",
            ("c", refreshed["context_packet"]["compilation_id"]),
        ).fetchone()
    assert receipt["compiler_version"] == "WECC-test-new"


def test_execute_replay_identity_ignores_context_compiler_version(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    request = {
        "actor_kind": "character",
        "actor_id": "hero",
        "mode": "execute",
        "idempotency_key": "execute-once",
        "enforce_pbem": True,
    }
    monkeypatch.setattr(turn_router, "CONTEXT_COMPILER_VERSION", "WECC-test-old")
    first = engine.resolve_turn("c", **request)

    monkeypatch.setattr(turn_router, "CONTEXT_COMPILER_VERSION", "WECC-test-new")
    replay = engine.resolve_turn("c", **request)

    assert first["status"] == "completed"
    assert replay["turn_id"] == first["turn_id"]
    assert replay["idempotent_replay"] is True


def test_execute_turn_id_preserves_the_pre_projection_version_digest(tmp_path):
    engine = _engine(tmp_path)
    router = turn_router.TurnRouter(engine)
    revision = int(engine.get_campaign("c")["revision"])

    keyed = router._turn_id(
        "c", "character", "hero", revision, "", [], "execute-once", "execute", True
    )
    expected_keyed = "turn_pbem22_" + router._digest([
        "PBEM", turn_router.PBEM_VERSION, "c", "character", "hero", "execute", "execute-once",
    ])[:24]
    unkeyed = router._turn_id(
        "c", "character", "hero", revision, "inspect the gate", [], None, "execute", True
    )
    expected_unkeyed = "turn_" + router._digest([
        "c", "character", "hero", revision, "inspect the gate", [], "execute", True,
    ])[:24]

    assert keyed == expected_keyed
    assert unkeyed == expected_unkeyed
