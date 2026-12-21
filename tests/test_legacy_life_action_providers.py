"""Focused contract tests for the unregistered legacy-life registry bridge."""
from __future__ import annotations

from collections.abc import Mapping

import pytest
from pydantic import TypeAdapter

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema
from world_engine.legacy_life_action_providers import LEGACY_LIFE_ACTION_REGISTRY
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY

_READ_REQUESTS = {
    "institutions.interact": {"action": "mission_offers"},
    "player.organizations.interact": {"action": "options"},
    "player.housing.interact": {"action": "options"},
    "player.possessions.interact": {"action": "options"},
    "player.wilderness.interact": {"action": "options"},
}


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "legacy-life.sqlite3")
    engine.ensure_campaign("c", "Legacy life adapters")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    return engine


def _campaign_clock(engine: WorldEngine) -> tuple[int, str]:
    campaign = engine.get_campaign("c")
    return int(campaign["revision"]), str(campaign["world_time"])


def test_descriptors_are_complete_and_registered_once() -> None:
    providers = LEGACY_LIFE_ACTION_REGISTRY.providers()
    assert {provider.capability_id for provider in providers} == set(_READ_REQUESTS)
    for provider in providers:
        assert provider.reference_resolver is not None
        assert provider.time_quote is not None
        assert provider.executor is not None
        assert provider.context_projector is not None
        assert PUBLIC_ACTION_REGISTRY.require(provider.capability_id) is provider
    registered_ids = [provider.capability_id for provider in PUBLIC_ACTION_REGISTRY]
    assert len(registered_ids) == len(set(registered_ids))


@pytest.mark.parametrize("provider", LEGACY_LIFE_ACTION_REGISTRY.providers(), ids=lambda item: item.capability_id)
def test_legacy_contract_schema_is_exactly_current_authority(provider) -> None:
    from world_engine.action_contracts import _omit_schema_titles
    assert _omit_schema_titles(TypeAdapter(provider.contract_type).json_schema(union_format="any_of")) == action_input_schema(
        provider.capability_id
    )


@pytest.mark.parametrize("provider", LEGACY_LIFE_ACTION_REGISTRY.providers(), ids=lambda item: item.capability_id)
def test_read_callbacks_delegate_and_do_not_mutate(provider, tmp_path) -> None:
    engine = _engine(tmp_path)
    request = _READ_REQUESTS[provider.capability_id]
    before = _campaign_clock(engine)

    resolved = provider.reference_resolver(engine, "c", "character", "hero", request)
    quoted = provider.time_quote(engine, "c", "character", "hero", resolved)
    result = provider.executor(engine, "c", "character", "hero", resolved)
    projection = provider.context_projector(engine, "c", "character", "hero")

    assert resolved == request
    assert quoted == 0
    assert isinstance(result, Mapping)
    assert isinstance(projection, Mapping)
    assert _campaign_clock(engine) == before


@pytest.mark.parametrize("provider", LEGACY_LIFE_ACTION_REGISTRY.providers(), ids=lambda item: item.capability_id)
def test_context_projection_never_allows_a_non_character_actor(provider, tmp_path) -> None:
    engine = _engine(tmp_path)
    with pytest.raises(ValueError):
        provider.context_projector(engine, "c", "npc", "other")
