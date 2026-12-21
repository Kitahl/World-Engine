"""Immutable descriptors for incrementally registered public actions.

The existing action router remains authoritative during migration.  A caller can
create a :class:`PublicActionRegistry` and add descriptors functionally, then
use the descriptor's explicit hook names/callables when it is ready to opt a
capability into the registry.  This module deliberately imports no router,
engine, or domain provider, avoiding central-module import cycles.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, TypeAlias

from pydantic import TypeAdapter

_ID_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,99}$")
_HOOK_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,159}$")
CombatAvailability: TypeAlias = Literal["available", "unavailable", "combat_only"]
ActionMode: TypeAlias = Literal["READ", "RESOLVED", "SIMULATED"]
ContextTier: TypeAlias = Literal["HOT", "WARM", "COLD", "ARCHIVE"]
TimeApplication: TypeAlias = Literal["router", "provider"]
ProviderHook: TypeAlias = Callable[..., Any]
_RESERVED_METADATA_FIELDS = frozenset({
    "description",
    "discovery",
    "projection",
    "time",
    "combat_availability",
    "time_application",
    "context_projection",
    "registry_managed",
})


def _required_token(value: str, field: str, *, pattern: re.Pattern[str] = _ID_RE) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{field} must be a canonical identifier")
    return value


def _required_text(value: str, field: str, *, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be non-empty text up to {maximum} characters")
    return value


def _pydantic_object_contract(contract_type: Any) -> None:
    """Reject scalar/arbitrary payload contracts at registration time."""
    try:
        schema = TypeAdapter(contract_type).json_schema()
    except Exception as exc:  # pragma: no cover - exact Pydantic error is version-specific
        raise TypeError("contract_type must be a Pydantic object contract") from exc

    definitions = schema.get("$defs", {})

    def resolves(value: Any) -> bool:
        if not isinstance(value, Mapping):
            return False
        ref = value.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return resolves(definitions.get(ref.rsplit("/", 1)[1]))
        if value.get("type") == "object":
            return True
        for key in ("oneOf", "anyOf", "allOf"):
            options = value.get(key)
            if isinstance(options, list) and options:
                return all(resolves(option) for option in options)
        return False

    if not resolves(schema):
        raise TypeError("contract_type must be a Pydantic object contract")


def zero_input_action_literals(contract_type: Any) -> tuple[str, ...]:
    """Return literal actions whose contract requires no input beyond ``action``."""

    schema = TypeAdapter(contract_type).json_schema()
    definitions = schema.get("$defs") if isinstance(schema.get("$defs"), Mapping) else {}

    def object_schema(value: Any) -> dict[str, Any] | None:
        if not isinstance(value, Mapping):
            return None
        ref = value.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return object_schema(definitions.get(ref.rsplit("/", 1)[1]))
        if value.get("type") == "object" or isinstance(value.get("properties"), Mapping):
            return dict(value)
        all_of = value.get("allOf")
        if isinstance(all_of, list) and all_of:
            merged: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
            for part in all_of:
                resolved = object_schema(part)
                if resolved is None:
                    return None
                merged["properties"].update(dict(resolved.get("properties") or {}))
                merged["required"].extend(list(resolved.get("required") or []))
            merged["required"] = sorted(set(merged["required"]))
            return merged
        return None

    discriminator = schema.get("discriminator")
    mapping = discriminator.get("mapping") if isinstance(discriminator, Mapping) else None
    if isinstance(mapping, Mapping):
        found = set()
        for literal, reference in mapping.items():
            branch = object_schema({"$ref": reference}) if isinstance(reference, str) else None
            if (
                isinstance(literal, str)
                and branch is not None
                and not set(branch.get("required") or ()) - {"action"}
            ):
                found.add(literal)
        return tuple(sorted(found))
    branches = schema.get("oneOf") or schema.get("anyOf") or [schema]
    raw_branches = list(branches) if isinstance(branches, list) else []
    found: set[str] = set()
    for raw in raw_branches:
        branch = object_schema(raw)
        if branch is None or set(branch.get("required") or ()) - {"action"}:
            continue
        action_schema = (branch.get("properties") or {}).get("action")
        if not isinstance(action_schema, Mapping):
            continue
        literal = action_schema.get("const")
        if literal is None:
            values = action_schema.get("enum")
            if isinstance(values, list) and len(values) == 1:
                literal = values[0]
        if isinstance(literal, str):
            found.add(literal)
    return tuple(sorted(found))


def discovery_entry_actions(provider: Any) -> tuple[str, ...]:
    """Shared zero-input discovery conventions; never synthesize mutations."""
    declared = provider.metadata.get("discovery_entry_actions")
    if isinstance(declared, (list, tuple)):
        return tuple(declared)
    found = set(zero_input_action_literals(provider.contract_type))
    return tuple(
        action for action in ("options", "journal", "status", "members")
        if action in found
    )[:1]


@dataclass(frozen=True, slots=True)
class DiscoveryProjection:
    """Closed player-safe discovery/projection copy for one capability."""

    description: str
    discovery: str
    projection: str
    time: str

    def __post_init__(self) -> None:
        _required_text(self.description, "description")
        _required_text(self.discovery, "discovery")
        _required_text(self.projection, "projection")
        _required_text(self.time, "time")


@dataclass(frozen=True, slots=True)
class PublicActionProvider:
    """One typed public-provider declaration, free of routing side effects."""

    capability_id: str
    version: str
    domain: str
    mode: ActionMode
    contract_type: Any
    reference_resolver_name: str
    time_quote_name: str
    executor_name: str
    context_projection_name: str
    discovery: DiscoveryProjection
    combat_availability: CombatAvailability
    time_application: TimeApplication
    context_tiers: tuple[ContextTier, ...]
    priority: int
    write_domains: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    reference_resolver: ProviderHook | None = None
    time_quote: ProviderHook | None = None
    # Internal-only proof that a router-owned provider committed its durable
    # domain receipt before the router charges elapsed time.  It intentionally
    # does not appear in the public manifest: table names and receipt keys are
    # implementation details, not player contract data.
    time_recovery_receipt_exists: ProviderHook | None = None
    executor: ProviderHook | None = None
    context_projector: ProviderHook | None = None

    def __post_init__(self) -> None:
        _required_token(self.capability_id, "capability_id")
        _required_text(self.version, "version", maximum=100)
        _required_token(self.domain, "domain")
        if self.mode not in {"READ", "RESOLVED", "SIMULATED"}:
            raise ValueError("mode is invalid")
        _pydantic_object_contract(self.contract_type)
        _required_token(self.reference_resolver_name, "reference_resolver_name", pattern=_HOOK_RE)
        _required_token(self.time_quote_name, "time_quote_name", pattern=_HOOK_RE)
        _required_token(self.executor_name, "executor_name", pattern=_HOOK_RE)
        _required_token(
            self.context_projection_name,
            "context_projection_name",
            pattern=_HOOK_RE,
        )
        if not isinstance(self.discovery, DiscoveryProjection):
            raise TypeError("discovery must be DiscoveryProjection")
        if self.combat_availability not in {"available", "unavailable", "combat_only"}:
            raise ValueError("combat_availability is invalid")
        if self.time_application not in {"router", "provider"}:
            raise ValueError("time_application is invalid")
        if self.time_application == "router" and (
            self.time_recovery_receipt_exists is None
            or not callable(self.time_recovery_receipt_exists)
        ):
            raise TypeError(
                "router-owned time providers require a registered recovery receipt callable"
            )
        tiers = tuple(self.context_tiers)
        if not tiers or len(tiers) != len(set(tiers)):
            raise ValueError("context_tiers must be non-empty and unique")
        if any(tier not in {"HOT", "WARM", "COLD", "ARCHIVE"} for tier in tiers):
            raise ValueError("context_tiers contains an invalid tier")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise TypeError("priority must be an integer")
        if not 0 <= self.priority <= 1_000:
            raise ValueError("priority must be between 0 and 1000")
        for hook_name, hook in (
            ("reference_resolver", self.reference_resolver),
            ("time_quote", self.time_quote),
            # Provider-owned time commits atomically with its domain mutation;
            # it deliberately has no router recovery receipt contract.
            *(
                (("time_recovery_receipt_exists", self.time_recovery_receipt_exists),)
                if self.time_application == "router"
                else ()
            ),
            ("executor", self.executor),
            ("context_projector", self.context_projector),
        ):
            if hook is None or not callable(hook):
                raise TypeError(f"{hook_name} must be a registered callable")
        writes = tuple(self.write_domains)
        if len(writes) != len(set(writes)):
            raise ValueError("write_domains must be unique")
        for domain in writes:
            if not isinstance(domain, str):
                raise TypeError("write_domain must be a canonical identifier")
            _required_token(domain.removesuffix("?"), "write_domain")
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a mapping")
        reserved_metadata = sorted(set(self.metadata) & _RESERVED_METADATA_FIELDS)
        if reserved_metadata:
            raise ValueError(
                "metadata cannot override canonical provider fields: "
                + ", ".join(reserved_metadata)
            )
        entry_actions = self.metadata.get("discovery_entry_actions")
        if entry_actions is not None:
            if (
                not isinstance(entry_actions, (list, tuple))
                or not entry_actions
                or len(entry_actions) != len(set(entry_actions))
                or any(not isinstance(action, str) for action in entry_actions)
            ):
                raise ValueError("discovery_entry_actions must be a non-empty unique action list")
            zero_input = set(zero_input_action_literals(self.contract_type))
            invalid = sorted(set(entry_actions) - zero_input)
            if invalid:
                raise ValueError(
                    "discovery_entry_actions must name zero-input contract actions: "
                    + ", ".join(invalid)
                )
        object.__setattr__(self, "context_tiers", tiers)
        object.__setattr__(self, "write_domains", tuple(sorted(writes)))
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    def manifest(self) -> dict[str, Any]:
        """Return the router manifest generated from this single declaration."""

        schema = TypeAdapter(self.contract_type).json_schema()
        definitions = schema.get("$defs", {})

        def required_fields(value: Any) -> set[str]:
            if not isinstance(value, Mapping):
                return set()
            ref = value.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return required_fields(definitions.get(ref.rsplit("/", 1)[1]))
            if value.get("type") == "object":
                return {str(field) for field in value.get("required", ())}
            branches = value.get("oneOf") or value.get("anyOf")
            if isinstance(branches, list) and branches:
                branch_sets = [required_fields(branch) for branch in branches]
                return set.intersection(*branch_sets) if branch_sets else set()
            all_of = value.get("allOf")
            if isinstance(all_of, list):
                result: set[str] = set()
                for branch in all_of:
                    result.update(required_fields(branch))
                return result
            return set()

        return {
            "capability_id": self.capability_id,
            "mode": self.mode,
            "provider": self.executor_name,
            "engine_domain": self.domain,
            "version": self.version,
            "requires": sorted(required_fields(schema)),
            "writes": list(self.write_domains),
            "context_tiers": list(self.context_tiers),
            "priority": self.priority,
            "metadata": {
                **self.metadata,
                "description": self.discovery.description,
                "discovery": self.discovery.discovery,
                "projection": self.discovery.projection,
                "time": self.discovery.time,
                "combat_availability": self.combat_availability,
                "time_application": self.time_application,
                "context_projection": self.context_projection_name,
                "registry_managed": True,
            },
        }


class PublicActionRegistry:
    """Persistent-map registry with duplicate rejection and sorted iteration."""

    __slots__ = ("_by_id",)

    def __init__(self, providers: Iterable[PublicActionProvider] = ()) -> None:
        by_id: dict[str, PublicActionProvider] = {}
        for provider in providers:
            if not isinstance(provider, PublicActionProvider):
                raise TypeError("registry entries must be PublicActionProvider")
            if provider.capability_id in by_id:
                raise ValueError(f"duplicate public capability: {provider.capability_id}")
            by_id[provider.capability_id] = provider
        self._by_id: Mapping[str, PublicActionProvider] = MappingProxyType(dict(by_id))

    def with_provider(self, provider: PublicActionProvider) -> PublicActionRegistry:
        """Return a new registry; existing registries and descriptors stay frozen."""
        if not isinstance(provider, PublicActionProvider):
            raise TypeError("provider must be PublicActionProvider")
        if provider.capability_id in self._by_id:
            raise ValueError(f"duplicate public capability: {provider.capability_id}")
        return PublicActionRegistry((*self.providers(), provider))

    def get(self, capability_id: str) -> PublicActionProvider | None:
        return self._by_id.get(capability_id)

    def require(self, capability_id: str) -> PublicActionProvider:
        provider = self.get(capability_id)
        if provider is None:
            raise KeyError(f"unknown public capability: {capability_id}")
        return provider

    def providers(self) -> tuple[PublicActionProvider, ...]:
        return tuple(self._by_id[key] for key in sorted(self._by_id))

    def __iter__(self) -> Iterator[PublicActionProvider]:
        return iter(self.providers())

    def __len__(self) -> int:
        return len(self._by_id)


EMPTY_PUBLIC_ACTION_REGISTRY = PublicActionRegistry()


__all__ = [
    "EMPTY_PUBLIC_ACTION_REGISTRY",
    "ActionMode",
    "CombatAvailability",
    "ContextTier",
    "DiscoveryProjection",
    "ProviderHook",
    "PublicActionProvider",
    "PublicActionRegistry",
    "TimeApplication",
    "discovery_entry_actions",
    "zero_input_action_literals",
]
