"""Closed, opt-in actor privacy for mechanism events, not execution authority."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_PRINCIPAL_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_ACTOR_KINDS = frozenset({"character", "npc"})


def validate_event_policy(
    metadata: Mapping[str, Any], binding_specs: Mapping[str, Any]
) -> str | None:
    """Return the declared principal role, or preserve legacy policy if absent.

    Only actor-private events are configurable. The policy cannot select a
    literal principal, widen visibility, or grant authority to an operator.
    """
    if "event_policy" not in metadata:
        return None
    policy = metadata["event_policy"]
    if not isinstance(policy, Mapping) or set(policy) != {
        "sensitivity", "scope_type", "principal_binding"
    }:
        raise ValueError("invalid mechanism event policy fields")
    if policy["sensitivity"] != "PRIVATE" or policy["scope_type"] != "ENTITY":
        raise ValueError("mechanism event policy must be PRIVATE/ENTITY")
    role = policy["principal_binding"]
    if not isinstance(role, str) or role not in binding_specs:
        raise ValueError("mechanism event policy requires a declared principal binding")
    spec = binding_specs[role]
    if not isinstance(spec, Mapping) or spec.get("required", True) is not True:
        raise ValueError("mechanism event principal must be required")
    kinds = spec.get("kinds")
    if (
        not isinstance(kinds, list)
        or not kinds
        or any(not isinstance(kind, str) or kind not in _ACTOR_KINDS for kind in kinds)
    ):
        raise ValueError("mechanism event principal must be an NPC or character")
    return role


def resolve_event_policy(
    metadata: Mapping[str, Any],
    binding_specs: Mapping[str, Any],
    bound_entities: Mapping[str, Any],
) -> dict[str, str]:
    """Resolve the principal from already engine-bound entities, never input IDs."""
    role = validate_event_policy(metadata, binding_specs)
    if role is None:
        return {}
    principal = bound_entities.get(role)
    if not isinstance(principal, Mapping):
        # Missing/invalid resolved bindings are a semantic execution failure.
        raise ValueError("mechanism event principal is not bound")  # noqa: TRY004
    kind, entity_id = principal.get("kind"), principal.get("id")
    if (
        kind not in binding_specs[role]["kinds"]
        or not isinstance(entity_id, str)
        or not _PRINCIPAL_ID.fullmatch(entity_id)
    ):
        raise ValueError("mechanism event principal is invalid")
    return {
        "sensitivity": "PRIVATE",
        "scope_type": "ENTITY",
        "principal_kind": kind,
        "principal_id": entity_id,
    }
