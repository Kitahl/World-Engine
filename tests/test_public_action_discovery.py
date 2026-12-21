"""Compact public action discovery must survive context and narrative projection."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.action_contracts import validate_action
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.public_projection import attach_turn_directives
from world_engine.public_turn_contract import public_action_discovery_db
from world_engine.turn_router import TurnRouter


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Action discovery", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    return engine


def _entry_pairs(discovery: dict) -> set[tuple[str, str]]:
    return {
        (entry["capability"], entry["parameters"]["action"])
        for entry in discovery["entries"]
    }


def test_replay_refreshes_only_discovery_when_capability_is_disabled(tmp_path: Path) -> None:
    engine = _world(tmp_path / "replay-menu.sqlite3")
    request = {
        "actor_kind": "character", "actor_id": "hero", "mode": "context_only",
        "intents": [], "enforce_pbem": True, "idempotency_key": "same-menu-turn",
    }
    first = engine.resolve_turn("c", **request)
    pair = ("player.crafting.interact", "options")
    assert pair in _entry_pairs(first["action_discovery"])
    TurnRouter(engine).set_capability_enabled("c", pair[0], False)
    before = engine.get_campaign("c")
    with engine._db() as db:
        stored = db.execute(
            "SELECT result_json FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
            ("c", first["turn_id"]),
        ).fetchone()[0]
    replay = engine.resolve_turn("c", **request)
    assert replay["idempotent_replay"] is True
    assert pair not in _entry_pairs(replay["action_discovery"])
    assert replay["context_packet"] == first["context_packet"]
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute(
            "SELECT result_json FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
            ("c", first["turn_id"]),
        ).fetchone()[0] == stored


def _provider_item_ids(context_packet: dict) -> set[str]:
    included = {
        item["item_id"]
        for tier in context_packet["context"].values()
        for item in tier
        if item["kind"] == "player_domain"
    }
    omitted = {
        item["item_id"]
        for item in context_packet["activation_inspector"]["omitted"]
        if item["kind"] == "player_domain"
    }
    return included | omitted


def _enforce_packet() -> dict:
    return {
        "packet_version": "NRP-1.2",
        "engine_version": "test",
        "enabled": True,
        "campaign_id": "c",
        "turn_id": "turn",
        "mode": "enforce",
        "packet_id": "packet",
        "digest": "digest",
        "packet_hash": "hash",
        "authority": {},
        "scene": {},
        "render_contract": {},
        "quality_contract": {},
    }


def test_default_context_keeps_entry_points_for_budget_omitted_providers(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "budget.sqlite3")
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="context_only",
        intents=[],
        enforce_pbem=True,
        idempotency_key="budget-context",
        max_context_chars=10_000,
    )

    assert "action_proposals" not in result
    assert result["context_packet"]["budget"]["max_chars"] == 10_000
    omitted = {
        item["item_id"]
        for item in result["context_packet"]["activation_inspector"]["omitted"]
        if item["reason"] == "BUDGET"
    }
    expected_omissions = {
        "player_domain:player.crafting.interact:hero",
        "player_domain:player.construction.interact:hero",
        "player_domain:institutions.interact:hero",
    }
    assert expected_omissions <= omitted

    pairs = _entry_pairs(result["action_discovery"])
    assert ("player.crafting.interact", "options") in pairs
    assert ("player.construction.interact", "options") in pairs
    assert ("institutions.interact", "work_offers") in pairs


def test_disabled_provider_is_absent_from_discovery_and_context_projection(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "disabled.sqlite3")
    TurnRouter(engine).set_capability_enabled(
        "c", "player.crafting.interact", False
    )

    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="context_only",
        intents=[],
        enforce_pbem=True,
        idempotency_key="disabled-context",
    )

    capabilities = {
        entry["capability"] for entry in result["action_discovery"]["entries"]
    }
    assert "player.crafting.interact" not in capabilities
    assert (
        "player_domain:player.crafting.interact:hero"
        not in _provider_item_ids(result["context_packet"])
    )


def test_discovery_helper_is_closed_validated_and_read_only(tmp_path: Path) -> None:
    engine = _world(tmp_path / "read-only.sqlite3")
    campaign_before = engine.get_campaign("c")

    with engine._db() as db:
        database_before = list(db.iterdump())
        discovery = public_action_discovery_db(db, "c")
        database_after = list(db.iterdump())

    assert database_after == database_before
    assert engine.get_campaign("c") == campaign_before
    assert discovery == {
        "version": "WE-ACTION-DISCOVERY-1.0",
        "entries": discovery["entries"],
        "eligibility": (
            "Contract entry points only; execution revalidates actor, state and "
            "resources."
        ),
    }
    assert len(discovery["entries"]) == 22
    assert {
        entry["capability"] for entry in discovery["entries"]
    } == {provider.capability_id for provider in PUBLIC_ACTION_REGISTRY}
    for entry in discovery["entries"]:
        assert set(entry) == {"capability", "parameters"}
        assert entry["parameters"] == validate_action(
            entry["capability"], {"action": entry["parameters"]["action"]}
        )
        assert validate_action(entry["capability"], entry["parameters"]) == entry[
            "parameters"
        ]


def test_execute_response_keeps_all_registered_read_entries(tmp_path: Path) -> None:
    engine = _world(tmp_path / "execute.sqlite3")
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[
            {
                "capability": "player.knowledge.interact",
                "parameters": {"action": "options"},
            }
        ],
        enforce_pbem=True,
        idempotency_key="execute-options",
    )

    assert result["status"] == "completed", result
    assert len(result["action_discovery"]["entries"]) == 22
    assert {
        entry["capability"] for entry in result["action_discovery"]["entries"]
    } == {provider.capability_id for provider in PUBLIC_ACTION_REGISTRY}


def test_enforce_projection_retains_only_closed_action_discovery(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "projection.sqlite3")
    with engine._db() as db:
        discovery = public_action_discovery_db(db, "c")
    marker = "PRIVATE-CONTEXT-MARKER"

    projected = attach_turn_directives(
        {
            "protocol_version": "WETP-1.0",
            "campaign_id": "c",
            "turn_id": "turn",
            "mode": "execute",
            "status": "completed",
            "action_discovery": discovery,
            "context_packet": {"context": {"WARM": [{"payload": marker}]}},
            "steps": [{"result": {"private": marker}}],
        },
        narrative_packet=_enforce_packet(),
    )

    assert projected["action_discovery"] == discovery
    assert "context_packet" not in projected
    assert "steps" not in projected
    assert marker not in json.dumps(projected, sort_keys=True)

    malformed = copy.deepcopy(discovery)
    malformed["entries"][0]["private"] = marker
    with pytest.raises(ValueError):
        attach_turn_directives(
            {"action_discovery": malformed},
            narrative_packet=_enforce_packet(),
        )


def test_discovery_projection_allows_only_contract_generated_defaults(tmp_path: Path) -> None:
    from world_engine.public_projection import project_public_action_discovery

    engine = _world(tmp_path / "defaults.sqlite3")
    with engine._db() as db:
        discovery = public_action_discovery_db(db, "c")
    entry = next(
        item for item in discovery["entries"]
        if item["capability"] == "player.discovery.interact"
    )
    assert entry["parameters"] == {"action": "actions", "query": "", "limit": 8}
    assert project_public_action_discovery(discovery) == discovery
    for forged in (
        {"query": "PRIVATE-CANARY"}, {"limit": 9}, {"capability_id": "economy.interact"},
        {"private": "PRIVATE-CANARY"}, {"action": "search"},
    ):
        invalid = copy.deepcopy(discovery)
        target = next(
            item for item in invalid["entries"]
            if item["capability"] == "player.discovery.interact"
        )
        target["parameters"].update(forged)
        with pytest.raises(ValueError, match="ACTION_DISCOVERY_INVALID"):
            project_public_action_discovery(invalid)
