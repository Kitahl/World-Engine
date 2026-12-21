"""Public discovery is an admission contract, never an internal command menu."""
from __future__ import annotations

import copy
import importlib

import pytest

from world_engine import WorldEngine, turn_router
from world_engine.pbem import (
    DIRECT_CONSEQUENCE_CAPABILITIES,
    LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
)
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALIAS_TO_CAPABILITY,
    PUBLIC_TURN_ALLOWED_CAPABILITIES,
)


def _engine(tmp_path):
    engine = WorldEngine(tmp_path / "catalog.sqlite3")
    engine.create_save_slot("Catalog", campaign_id_hint="c", idempotency_key="catalog-slot")
    return engine


def test_public_catalog_is_exact_shared_admissible_surface(tmp_path):
    engine = _engine(tmp_path)
    public = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    internal = engine.resolve_turn("c", mode="capabilities")
    expected = (
        PUBLIC_TURN_ALLOWED_CAPABILITIES
        - DIRECT_CONSEQUENCE_CAPABILITIES
        - LEGACY_UNSAFE_PUBLIC_CAPABILITIES
    )
    assert {c["capability_id"] for c in public["capabilities"]} == expected
    assert public["intent_aliases"] == {
        alias: cap for alias, cap in PUBLIC_TURN_ALIAS_TO_CAPABILITY.items() if cap in expected
    }
    assert public["catalog_scope"] == "public_player"
    assert public["schema_version"] == engine.SCHEMA_VERSION
    assert "state" in public["eligibility"]
    assert internal["catalog_scope"] == "trusted_internal"
    internal_ids = {c["capability_id"] for c in internal["capabilities"]}
    assert internal_ids == {
        c["capability_id"] for c in turn_router.DEFAULT_CAPABILITIES
    }
    assert {"author.content", "equipment.interact"} <= internal_ids
    assert public["catalog_hash"] != internal["catalog_hash"]


def test_catalog_hash_ignores_storage_timestamp_but_tracks_contract(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    first = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    monkeypatch.setattr(engine, "_now", lambda: "2099-01-01T00:00:00+00:00")
    repeated = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    assert first["catalog_hash"] == repeated["catalog_hash"]
    revision = engine.get_campaign("c")["revision"]
    changed = copy.deepcopy(turn_router.DEFAULT_CAPABILITIES)
    next(c for c in changed if c["capability_id"] == "space.route")["input_schema"] = {
        "type": "object", "required": ["start", "goal"]
    }
    monkeypatch.setattr(turn_router, "DEFAULT_CAPABILITIES", changed)
    updated = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    assert updated["catalog_hash"] != first["catalog_hash"]
    assert engine.get_campaign("c")["revision"] == revision


@pytest.mark.parametrize("alias,capability", [
    ("construction", "player.construction.interact"),
    ("storage", "player.possessions.interact"),
    ("possessions", "player.possessions.interact"),
])
def test_http_advertised_player_alias_uses_same_router_mapping(tmp_path, monkeypatch, alias, capability):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "http-alias.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    engine = _engine(tmp_path)
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    monkeypatch.setattr(api, "engine", engine)
    catalog = api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="capabilities"))
    assert catalog["intent_aliases"][alias] == capability
    result = api.resolve_turn(api.ResolveTurnRequest(
        campaign_id="c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"type": alias, "parameters": {"action": "options"}}],
        idempotency_key=f"alias-{alias}",
    ))
    assert result["status"] == "completed", result
    assert result["steps"][0]["capability_id"] == capability


def test_public_catalog_follows_enabled_registry_without_claiming_actor_eligibility(
    tmp_path,
):
    engine = _engine(tmp_path)
    router = turn_router.TurnRouter(engine)
    router.set_capability_enabled("c", "actor.move", False)

    public = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    advertised = {entry["capability_id"] for entry in public["capabilities"]}
    assert "actor.move" not in advertised
    assert "move" not in public["intent_aliases"]
    assert "travel" not in public["intent_aliases"]
    assert router.get_capability("c", "actor.move")["enabled"] is False

    # A disabled registered capability and an unknown capability both remain
    # unavailable to routing.  This does not claim the advertised capabilities
    # are feasible for every actor or state.
    for intent in (
        {"type": "move", "parameters": {"destination": "somewhere"}},
        {"capability": "future.unreviewed", "parameters": {}},
    ):
        with pytest.raises(ValueError, match="ACTION_CAPABILITY_UNAVAILABLE"):
            engine.resolve_turn("c", intents=[intent], mode="plan", enforce_pbem=True)


def test_http_catalog_uses_shared_policy_and_retains_setup_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "http.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "engine", _engine(tmp_path))
    assert api._PUBLIC_TURN_ALLOWED_CAPABILITIES is PUBLIC_TURN_ALLOWED_CAPABILITIES
    assert api._PUBLIC_TURN_ALIAS_TO_CAPABILITY is PUBLIC_TURN_ALIAS_TO_CAPABILITY
    result = api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="capabilities"))
    assert result["catalog_scope"] == "public_player"
    assert result["engine_version"] == api.ENGINE_VERSION
    assert set(result["special_public_modes"]) == {"new_game", "resume", "campaigns", "bootstrap"}
    assert "author.content" not in {c["capability_id"] for c in result["capabilities"]}


def test_enforce_mode_allows_contract_discovery_but_not_raw_context(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "http.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    engine = _engine(tmp_path)
    monkeypatch.setattr(api, "engine", engine)
    engine.configure_narrative("c", mode="enforce")
    revision = engine.get_campaign("c")["revision"]
    result = api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="capabilities"))
    assert result["catalog_scope"] == "public_player"
    assert not {"context", "context_packet", "knowledge", "events"} & result.keys()
    assert engine.get_campaign("c")["revision"] == revision
    with pytest.raises(api.HTTPException) as denied:
        api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="context_only"))
    assert denied.value.detail == "NARRATIVE_ENFORCE_EXECUTE_REQUIRED"
