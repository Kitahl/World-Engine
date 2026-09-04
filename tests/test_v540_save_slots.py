"""World Engine 5.4.0 save-slot lifecycle and public protocol gates."""

from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.save_slots import SaveSlotIdempotencyConflict


def test_slot_create_retry_switch_archive_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "slots.sqlite3"
    engine = WorldEngine(path)

    first = engine.create_save_slot(
        "Sword-Coast Life",
        idempotency_key="new-game-one",
    )
    replay = engine.create_save_slot(
        "Sword-Coast Life",
        idempotency_key="new-game-one",
    )
    assert first["campaign_id"] == "sword_coast_life"
    assert replay["slot_id"] == first["slot_id"]
    assert replay["idempotent_replay"] is True
    assert engine.list_save_slots()["count"] == 1

    with pytest.raises(SaveSlotIdempotencyConflict):
        engine.create_save_slot(
            "A Different World",
            idempotency_key="new-game-one",
        )
    assert engine.list_save_slots()["count"] == 1

    engine.upsert_location(first["campaign_id"], "harbor", "Rain Harbor")
    hero = engine.upsert_character(
        first["campaign_id"],
        "mira",
        "Mira Vale",
        level=1,
        hp=12,
        max_hp=12,
        ac=13,
        location="harbor",
    )
    bound = engine.bind_save_slot_character(first["slot_id"], hero["id"])
    assert bound["active_character"]["level"] == 1

    second = engine.create_save_slot(
        "Sword Coast Life",
        idempotency_key="new-game-two",
    )
    assert second["campaign_id"] == "sword_coast_life_2"
    assert engine.get_active_save_slot()["slot_id"] == second["slot_id"]

    replay_after_switch = engine.create_save_slot(
        "Sword-Coast Life",
        idempotency_key="new-game-one",
    )
    assert replay_after_switch["idempotent_replay"] is True
    assert replay_after_switch["selected"] is True
    assert engine.get_active_save_slot()["slot_id"] == first["slot_id"]

    engine.select_save_slot(first["slot_id"])
    archived = engine.set_save_slot_archived(first["slot_id"], archived=True)
    assert archived["status"] == "archived"
    assert engine.get_active_save_slot()["slot_id"] == second["slot_id"]
    with pytest.raises(ValueError, match="archived"):
        engine.select_save_slot(first["slot_id"])

    engine.set_save_slot_archived(first["slot_id"], archived=False)
    engine.select_save_slot(first["slot_id"])
    revision = engine.get_campaign(first["campaign_id"])["revision"]
    del engine

    reopened = WorldEngine(path)
    resumed = reopened.resume_save_slot(touch=False)
    assert resumed["slot_id"] == first["slot_id"]
    assert resumed["campaign_id"] == first["campaign_id"]
    assert resumed["active_character"]["id"] == "mira"
    assert resumed["active_character"]["level"] == 1
    assert resumed["revision"] == revision
    assert reopened.get_character(first["campaign_id"], "mira")["location"] == "harbor"
    with reopened._db() as db:  # intentional schema gate
        assert db.execute("PRAGMA user_version").fetchone()[0] == WorldEngine.SCHEMA_VERSION
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_public_new_game_bootstrap_resume_and_campaign_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # app is imported during collection by older tests; replace only its
    # process-global engine with this test's isolated authoritative store.
    api = importlib.import_module("app")
    isolated = WorldEngine(tmp_path / "public.sqlite3")
    monkeypatch.setattr(api, "engine", isolated)

    empty = api.resolve_turn(
        api.ResolveTurnRequest(
            mode="new_game",
            save_name="Lantern Coast",
            idempotency_key="public-new-game-1",
        )
    )
    retry = api.resolve_turn(
        api.ResolveTurnRequest(
            mode="new_game",
            save_name="Lantern Coast",
            idempotency_key="public-new-game-1",
        )
    )
    assert empty["status"] == "slot_created"
    assert retry["save_slot_id"] == empty["save_slot_id"]
    assert retry["save"]["idempotent_replay"] is True

    boot = api.resolve_turn(
        api.ResolveTurnRequest(
            campaign_id=empty["campaign_id"],
            save_slot_id=empty["save_slot_id"],
            mode="bootstrap",
            campaign_setup=api.CampaignBootstrapRequest(
                seed="lantern-coast-random-level-one",
                namespace="lantern",
                title="Lantern Coast",
                premise="A young courier looks for a life among storm-lit ports.",
                tone="grounded adventure",
                magic="rare but real",
                player_name="Tala Reed",
                player_concept="random level 1 human courier",
                config=api.CampaignBootstrapConfig(
                    location_count=3,
                    faction_count=2,
                    npcs_per_faction=1,
                    resource_count=1,
                    quest_count=1,
                ),
            ),
        )
    )
    assert boot["status"] == "ready"
    assert boot["campaign_id"] == empty["campaign_id"]
    assert boot["save_slot_id"] == empty["save_slot_id"]
    assert isolated.get_character(boot["campaign_id"], boot["actor_id"])["level"] == 1

    resumed = api.resolve_turn(
        api.ResolveTurnRequest(mode="resume", save_slot_id=empty["save_slot_id"])
    )
    assert resumed["status"] == "ready"
    assert resumed["actor_id"] == boot["actor_id"]
    listed = api.resolve_turn(api.ResolveTurnRequest(mode="campaigns"))
    assert listed["saves"]["count"] == 1

    other = api.resolve_turn(
        api.ResolveTurnRequest(
            mode="new_game",
            save_name="Second Chronicle",
            idempotency_key="public-new-game-2",
        )
    )
    assert other["campaign_id"] != boot["campaign_id"]
    with pytest.raises(KeyError):
        isolated.get_character(other["campaign_id"], boot["actor_id"])


def test_special_save_modes_reject_gameplay_fields() -> None:
    import app as api

    with pytest.raises(api.HTTPException) as caught:
        api._validate_public_turn_request(
            api.ResolveTurnRequest(
                mode="campaigns",
                actor_kind="character",
                actor_id="hero",
            )
        )
    assert caught.value.status_code == 422


def test_public_bootstrap_requires_a_new_game_slot_without_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = importlib.import_module("app")
    isolated = WorldEngine(tmp_path / "no-bypass.sqlite3")
    monkeypatch.setattr(api, "engine", isolated)
    request = api.ResolveTurnRequest(
        mode="bootstrap",
        campaign_setup={
            "seed": "must-not-create",
            "namespace": "blocked",
            "title": "Blocked World",
        },
    )
    with pytest.raises(api.HTTPException) as caught:
        api.resolve_turn(request)
    assert caught.value.status_code == 422
    assert caught.value.detail == "SAVE_SLOT_REQUIRED_FOR_BOOTSTRAP"
    assert isolated.list_save_slots()["count"] == 0
    with isolated._db() as db:
        assert db.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0


def test_schema_v24_migrates_additively_without_adopting_legacy_campaigns(
    tmp_path: Path,
) -> None:
    path = tmp_path / "migration.sqlite3"
    old = WorldEngine(path)
    old.ensure_campaign("legacy", "Legacy World")
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE save_slot_create_requests")
        db.execute("DROP TABLE save_slot_selection")
        db.execute("DROP TABLE save_slots")
        db.execute("PRAGMA user_version=24")
    del old

    migrated = WorldEngine(path)
    assert migrated.get_campaign("legacy")["name"] == "Legacy World"
    assert migrated.list_save_slots()["count"] == 0
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == WorldEngine.SCHEMA_VERSION
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
