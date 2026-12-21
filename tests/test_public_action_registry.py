from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import pytest
from pydantic import BaseModel, ConfigDict

from world_engine.public_action_registry import (
    EMPTY_PUBLIC_ACTION_REGISTRY,
    DiscoveryProjection,
    PublicActionProvider,
    PublicActionRegistry,
)


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target_id: str


def _resolve(*_args): return {"target_id": "safe"}
def _quote(*_args): return 1
def _receipt(*_args): return True
def _execute(*_args): return {"ok": True}
def _project(*_args): return {"safe": True}


def _provider(capability_id="demo.interact"):
    return PublicActionProvider(
        capability_id=capability_id, version="1.0", domain="demo_domain", mode="SIMULATED",
        contract_type=_Contract,
        reference_resolver_name="demo.resolve", time_quote_name="demo.quote", executor_name="demo.execute",
        context_projection_name="demo.project",
        reference_resolver=_resolve, time_quote=_quote, time_recovery_receipt_exists=_receipt,
        executor=_execute, context_projector=_project,
        discovery=DiscoveryProjection(
            description="Safe demo.", discovery="Use an advertised target.",
            projection="Show only actor-safe output.", time="Takes one exact minute.",
        ),
        combat_availability="unavailable", time_application="router",
        context_tiers=("HOT", "WARM"), priority=890,
        write_domains=("events", "inventories"),
    )


def test_registry_is_functional_deterministic_and_rejects_duplicates():
    base = EMPTY_PUBLIC_ACTION_REGISTRY
    later = _provider("zeta.interact")
    earlier = _provider("alpha.interact")
    registry = base.with_provider(later).with_provider(earlier)
    assert len(base) == 0
    assert [provider.capability_id for provider in registry] == ["alpha.interact", "zeta.interact"]
    assert registry.require("alpha.interact") is earlier
    assert registry.get("missing") is None
    with pytest.raises(ValueError, match="duplicate public capability"):
        registry.with_provider(_provider("alpha.interact"))
    with pytest.raises(ValueError, match="duplicate public capability"):
        PublicActionRegistry((earlier, _provider("alpha.interact")))


def test_descriptor_is_closed_frozen_and_validates_contract_hooks_and_metadata():
    provider = _provider()
    assert provider.write_domains == ("events", "inventories")
    assert provider.manifest() == {
        "capability_id": "demo.interact",
        "mode": "SIMULATED",
        "provider": "demo.execute",
        "engine_domain": "demo_domain",
        "version": "1.0",
        "requires": ["target_id"],
        "writes": ["events", "inventories"],
        "context_tiers": ["HOT", "WARM"],
        "priority": 890,
        "metadata": {
            "description": "Safe demo.",
            "discovery": "Use an advertised target.",
            "projection": "Show only actor-safe output.",
            "time": "Takes one exact minute.",
            "combat_availability": "unavailable",
            "time_application": "router",
            "context_projection": "demo.project",
            "registry_managed": True,
        },
    }
    with pytest.raises(FrozenInstanceError):
        provider.version = "2.0"  # type: ignore[misc]
    with pytest.raises(TypeError, match="Pydantic object contract"):
        replace(provider, contract_type=str)
    with pytest.raises(TypeError, match="callable"):
        PublicActionProvider(
            capability_id="bad.interact", version="1", domain="bad", mode="SIMULATED", contract_type=_Contract,
            reference_resolver_name="bad.resolve", time_quote_name="bad.quote", executor_name="bad.execute",
            context_projection_name="bad.project",
            discovery=provider.discovery, combat_availability="available", time_application="router",
            context_tiers=("HOT",), priority=1,
            executor="not-a-hook",  # type: ignore[arg-type]
        )
    with pytest.raises(TypeError, match="registered callable"):
        replace(provider, reference_resolver=None)
    with pytest.raises(TypeError, match="recovery receipt callable"):
        replace(provider, time_recovery_receipt_exists=None)
    provider_owned = replace(provider, time_application="provider", time_recovery_receipt_exists=None)
    assert provider_owned.time_recovery_receipt_exists is None
    with pytest.raises(ValueError, match="write_domains must be unique"):
        replace(provider, write_domains=("events", "events"))
    with pytest.raises(ValueError, match="cannot override canonical provider fields"):
        replace(provider, metadata={"time_application": "provider"})
    with pytest.raises(ValueError):
        DiscoveryProjection(description="x", discovery="y", projection=None, time="z")  # type: ignore[arg-type]
