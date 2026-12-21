"""Bounded relationship consequence for the existing player gift action."""

from __future__ import annotations

import pytest

import world_engine.player_interactions as interaction_module
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_interactions import (
    PlayerInteractionError,
    PlayerInteractionKernel,
)


def _world(tmp_path) -> tuple[WorldEngine, PlayerInteractionKernel]:
    engine = WorldEngine(tmp_path / "gift-relationship.sqlite3")
    engine.ensure_campaign("c", "Gift relationship", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_npc("c", "local", "Local", location="town")
    engine.upsert_npc("c", "remote", "Remote", location="far")
    engine.upsert_npc("c", "dead", "Dead", location="town", hp=0, max_hp=8)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "character", "hero", "apple", 20
        )
    return engine, PlayerInteractionKernel(engine)


def _inventory(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", kind, owner_id, "apple"
        )


def _gift(kernel: PlayerInteractionKernel, npc_id: str = "local") -> dict:
    return kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "gift", "npc_id": npc_id, "item_id": "apple", "qty": 1.0},
    )


def test_accepted_gift_adds_one_npc_to_player_affection_and_safe_event(tmp_path) -> None:
    engine, kernel = _world(tmp_path)

    result = _gift(kernel)

    assert result["outcome"] == "appreciated"
    assert result["relationship_effect"] == "warmer"
    assert "delta" not in result
    assert engine.get_relationship("c", "local", "hero")["affection"] == 1
    assert engine.get_relationship("c", "hero", "local")["affection"] == 0
    events = engine.get_relationship_events("c", "local", "hero")
    assert len(events) == 1
    assert events[0]["event_type"] == "player_gift_gratitude"
    assert events[0]["cause"] == "NPC response to an accepted player gift."


def test_gift_gratitude_has_pair_cooldown_and_resumes_after_world_day(tmp_path) -> None:
    engine, kernel = _world(tmp_path)

    assert _gift(kernel)["relationship_effect"] == "warmer"
    assert _gift(kernel)["relationship_effect"] == "unchanged_recent"
    assert engine.get_relationship("c", "local", "hero")["affection"] == 1
    assert len(engine.get_relationship_events("c", "local", "hero")) == 1

    engine.advance_world("c", 24 * 60, "gift cooldown elapsed", simulate=False)
    assert _gift(kernel)["relationship_effect"] == "warmer"
    assert engine.get_relationship("c", "local", "hero")["affection"] == 2
    assert len(engine.get_relationship_events("c", "local", "hero")) == 2


def test_guarded_relationship_accepts_transfer_without_affection_claim(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.adjust_relationship("c", "local", "hero", affection_delta=-25)

    result = _gift(kernel)

    assert result["success"] is True
    assert result["outcome"] == "accepted_guardedly"
    assert result["relationship_effect"] == "unchanged_guarded"
    assert _inventory(engine, "character", "hero") == 19
    assert _inventory(engine, "npc", "local") == 1
    assert engine.get_relationship("c", "local", "hero")["affection"] == -25
    assert not any(
        row["event_type"] == "player_gift_gratitude"
        for row in engine.get_relationship_events("c", "local", "hero")
    )


def test_gift_affection_clamps_at_ceiling(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.adjust_relationship("c", "local", "hero", affection_delta=100)

    result = _gift(kernel)

    assert result["relationship_effect"] == "unchanged_ceiling"
    assert engine.get_relationship("c", "local", "hero")["affection"] == 100
    event = engine.get_relationship_events("c", "local", "hero")[0]
    assert event["event_type"] == "player_gift_gratitude"
    assert event["affection_delta"] == 0


def test_relationship_event_failure_rolls_back_transfer_and_relationship(
    tmp_path, monkeypatch
) -> None:
    engine, kernel = _world(tmp_path)
    campaign_before = engine.get_campaign("c")

    def fail_event(*args, **kwargs):
        raise RuntimeError("injected relationship event failure")

    monkeypatch.setattr(interaction_module, "record_relationship_event", fail_event)
    with pytest.raises(RuntimeError, match="injected"):
        _gift(kernel)

    assert _inventory(engine, "character", "hero") == 20
    assert _inventory(engine, "npc", "local") == 0
    assert engine.get_relationship("c", "local", "hero")["affection"] == 0
    assert engine.get_campaign("c") == campaign_before


@pytest.mark.parametrize("npc_id", ["remote", "dead", "missing"])
def test_unavailable_gift_target_changes_nothing(tmp_path, npc_id) -> None:
    engine, kernel = _world(tmp_path)
    before = engine.get_campaign("c")

    with pytest.raises(PlayerInteractionError):
        _gift(kernel, npc_id)

    assert _inventory(engine, "character", "hero") == 20
    assert engine.get_campaign("c") == before
    assert engine.get_relationship("c", npc_id, "hero")["affection"] == 0


def test_public_replay_does_not_repeat_gift_or_gratitude(tmp_path) -> None:
    engine, _kernel = _world(tmp_path)
    intent = [{
        "capability": "player.interact",
        "parameters": {
            "action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1.0,
        },
    }]
    kwargs = {
        "actor_kind": "character",
        "actor_id": "hero",
        "mode": "execute",
        "intents": intent,
        "enforce_pbem": True,
        "pbem_policy_enabled": False,
        "idempotency_key": "gift-once",
    }

    first = engine.resolve_turn("c", **kwargs)
    after = engine.get_campaign("c")
    replay = engine.resolve_turn("c", **kwargs)

    assert first["status"] == "completed"
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == after
    assert _inventory(engine, "character", "hero") == 19
    assert _inventory(engine, "npc", "local") == 1
    assert engine.get_relationship("c", "local", "hero")["affection"] == 1
    assert len(engine.get_relationship_events("c", "local", "hero")) == 1


def test_options_project_only_npc_to_player_gift_response(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.adjust_relationship("c", "hero", "local", affection_delta=100)
    engine.adjust_relationship("c", "local", "hero", affection_delta=-30)

    options = kernel.quote("c", "hero", {"action": "options"})
    local = next(row for row in options["npcs"] if row["id"] == "local")

    assert local["gift_response"] == "guarded"
    assert set(local) == {"id", "name", "gift_response"}
