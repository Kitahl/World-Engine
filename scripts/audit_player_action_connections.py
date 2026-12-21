#!/usr/bin/env python3
"""Deterministically audit structural public-action connections.

This utility reads declarations only.  It does not create an engine, open a
campaign database, evaluate actor authorization or feasibility, or issue a
release-gate verdict.  Registered providers are checked against their existing
descriptor and executable contract; legacy routes require runtime witnesses.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world_engine.action_contracts import (
    ACTION_CONTRACT_VERSION,
    PUBLIC_ACTION_CAPABILITIES,
    action_input_schema,
    validate_action,
)
from world_engine.pbem import (
    DIRECT_CONSEQUENCE_CAPABILITIES,
    LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
)
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.public_action_registry import (
    PublicActionProvider,
    discovery_entry_actions,
    zero_input_action_literals,
)
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALLOWED_CAPABILITIES,
)

AUDIT_VERSION = "WE-ACTION-CONNECTION-AUDIT-1.0"
LEGACY_RUNTIME_NOTE = "legacy routing: runtime witness required"
_HOOK_FIELDS = (
    ("resolver", "reference_resolver_name", "reference_resolver"),
    ("time", "time_quote_name", "time_quote"),
    ("executor", "executor_name", "executor"),
    ("projector", "context_projection_name", "context_projector"),
)


def _failure(
    failures: list[dict[str, str]],
    code: str,
    capability_id: str,
    field: str,
    detail: str,
) -> None:
    failures.append(
        {
            "capability_id": capability_id,
            "code": code,
            "detail": detail,
            "field": field,
        }
    )


def _schema_record(
    capability_id: str,
    schema_loader: Callable[[str], dict[str, Any]],
    failures: list[dict[str, str]],
) -> dict[str, Any]:
    try:
        schema = schema_loader(capability_id)
    except Exception:  # noqa: BLE001 - adapters are injected and failure is reported safely
        _failure(
            failures,
            "canonical_schema_unavailable",
            capability_id,
            "contract",
            "canonical action_input_schema could not be generated",
        )
        return {"exists": False, "sha256": None}
    if not isinstance(schema, dict):
        _failure(
            failures,
            "canonical_schema_malformed",
            capability_id,
            "contract",
            "canonical action_input_schema must return an object",
        )
        return {"exists": False, "sha256": None}
    encoded = json.dumps(
        schema,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return {"exists": True, "sha256": hashlib.sha256(encoded).hexdigest()}


def _registered_provider_record(
    provider: PublicActionProvider,
    capability_id: str,
    action_validator: Callable[[str, Mapping[str, Any]], dict[str, Any]],
    failures: list[dict[str, str]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        # Re-run the descriptor's own canonical validation.  This catches a
        # descriptor altered after construction without creating new rules.
        replace(provider)
    except Exception:  # noqa: BLE001 - revalidation may raise provider-specific errors
        _failure(
            failures,
            "registered_provider_malformed",
            capability_id,
            "provider",
            "provider no longer satisfies PublicActionProvider validation",
        )

    hooks: dict[str, dict[str, Any]] = {}
    for label, name_field, callable_field in _HOOK_FIELDS:
        declared_name = getattr(provider, name_field, None)
        registered = callable(getattr(provider, callable_field, None))
        name_present = isinstance(declared_name, str) and bool(declared_name)
        hooks[label] = {
            "declared_name": declared_name if name_present else None,
            "registered": registered and name_present,
        }
        if not registered or not name_present:
            _failure(
                failures,
                "registered_hook_invalid",
                capability_id,
                label,
                "registered hook requires its canonical name and callable",
            )

    recovery_required = getattr(provider, "time_application", None) == "router"
    recovery_registered = callable(
        getattr(provider, "time_recovery_receipt_exists", None)
    )
    recovery = {
        "required": recovery_required,
        "registered": recovery_registered if recovery_required else None,
    }
    if recovery_required and not recovery_registered:
        _failure(
            failures,
            "registered_hook_invalid",
            capability_id,
            "time_recovery_receipt",
            "router-owned time requires a durable receipt verifier callable",
        )

    metadata = getattr(provider, "metadata", None)
    declared = metadata.get("discovery_entry_actions") if isinstance(metadata, Mapping) else None
    source = "declared" if declared is not None else "inferred"
    try:
        entries = discovery_entry_actions(provider)
        zero_input = set(zero_input_action_literals(provider.contract_type))
    except Exception:  # noqa: BLE001 - Pydantic schema errors are version-dependent
        entries = ()
        zero_input = set()
        _failure(
            failures,
            "discovery_entry_contract_malformed",
            capability_id,
            "discovery_entry_actions",
            "zero-input actions could not be derived from the provider contract",
        )

    if declared is not None and (
        not isinstance(declared, (list, tuple))
        or not declared
        or len(declared) != len(set(declared))
        or any(not isinstance(action, str) for action in declared)
    ):
        _failure(
            failures,
            "discovery_entry_declaration_malformed",
            capability_id,
            "discovery_entry_actions",
            "declared discovery entries must be a non-empty unique string list",
        )

    validated_entries: list[dict[str, Any]] = []
    entry_valid = True
    for action in entries:
        if not isinstance(action, str) or action not in zero_input:
            entry_valid = False
            _failure(
                failures,
                "discovery_entry_invalid",
                capability_id,
                "discovery_entry_actions",
                "discovery entry must name a zero-input action in the provider contract",
            )
            continue
        try:
            parameters = action_validator(capability_id, {"action": action})
        except Exception:  # noqa: BLE001 - injected validators have an open exception surface
            entry_valid = False
            _failure(
                failures,
                "discovery_entry_invalid",
                capability_id,
                "discovery_entry_actions",
                "discovery entry did not validate through the canonical action contract",
            )
            continue
        if not isinstance(parameters, dict) or parameters.get("action") != action:
            entry_valid = False
            _failure(
                failures,
                "discovery_entry_invalid",
                capability_id,
                "discovery_entry_actions",
                "canonical validation did not preserve the discovery action",
            )
            continue
        validated_entries.append({"action": action, "parameters": parameters})

    discovery = {
        "entries": validated_entries,
        "source": source,
        "status": "valid" if entry_valid else "invalid",
    }
    routing = {
        "hooks": hooks,
        "kind": "registered",
        "time_recovery_receipt": recovery,
    }
    return routing, discovery


def build_action_connection_audit(
    *,
    registry: Iterable[PublicActionProvider] = PUBLIC_ACTION_REGISTRY,
    allowed_capabilities: Iterable[str] = PUBLIC_TURN_ALLOWED_CAPABILITIES,
    contract_capabilities: Iterable[str] = PUBLIC_ACTION_CAPABILITIES,
    direct_consequence_capabilities: Iterable[str] = DIRECT_CONSEQUENCE_CAPABILITIES,
    legacy_unsafe_capabilities: Iterable[str] = LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
    schema_loader: Callable[[str], dict[str, Any]] = action_input_schema,
    action_validator: Callable[[str, Mapping[str, Any]], dict[str, Any]] = validate_action,
) -> dict[str, Any]:
    """Return a state-free connection audit over the canonical declarations."""

    failures: list[dict[str, str]] = []
    allowed = frozenset(allowed_capabilities)
    contracted = frozenset(contract_capabilities)
    admitted = (
        allowed
        & contracted
        - frozenset(direct_consequence_capabilities)
        - frozenset(legacy_unsafe_capabilities)
    )

    providers: dict[str, PublicActionProvider] = {}
    for raw_provider in registry:
        if not isinstance(raw_provider, PublicActionProvider):
            _failure(
                failures,
                "registered_provider_malformed",
                "<invalid>",
                "provider",
                "registry entry must be a PublicActionProvider",
            )
            continue
        capability_id = raw_provider.capability_id
        if capability_id in providers:
            _failure(
                failures,
                "registered_provider_duplicate",
                capability_id,
                "capability_id",
                "registered capability is duplicated",
            )
            continue
        providers[capability_id] = raw_provider
        if capability_id not in admitted:
            _failure(
                failures,
                "registered_provider_dangling",
                capability_id,
                "capability_id",
                "registered capability is outside the static admitted intersection",
            )

    capabilities: list[dict[str, Any]] = []
    for capability_id in sorted(admitted):
        schema = _schema_record(capability_id, schema_loader, failures)
        provider = providers.get(capability_id)
        if provider is None:
            routing: dict[str, Any] = {
                "hooks": None,
                "kind": "legacy",
                "note": LEGACY_RUNTIME_NOTE,
            }
            discovery: dict[str, Any] = {
                "entries": [],
                "source": "not registered",
                "status": "runtime witness required",
            }
        else:
            routing, discovery = _registered_provider_record(
                provider,
                capability_id,
                action_validator,
                failures,
            )
        capabilities.append(
            {
                "canonical_schema": schema,
                "capability_id": capability_id,
                "discovery": discovery,
                "measurements": {
                    "feasibility": "unmeasured; execution must revalidate current state and resources",
                    "target_field_binding": (
                        "unmeasured; contract shape cannot infer every actor-safe target ID"
                    ),
                },
                "routing": routing,
            }
        )

    failures.sort(
        key=lambda item: (
            item["capability_id"],
            item["code"],
            item["field"],
            item["detail"],
        )
    )
    registered_count = sum(
        item["routing"]["kind"] == "registered" for item in capabilities
    )
    return {
        "audit_version": AUDIT_VERSION,
        "capabilities": capabilities,
        "contract_version": ACTION_CONTRACT_VERSION,
        "hard_failures": failures,
        "interpretation": "read-only structural audit; not a release gate verdict",
        "scope": {
            "campaign_disabled_state": "not measured; no campaign database is opened",
            "feasibility": "not measured",
            "target_field_binding": "not measured; this audit cannot infer all IDs",
        },
        "summary": {
            "admitted_capability_count": len(capabilities),
            "hard_failure_count": len(failures),
            "legacy_runtime_witness_required_count": len(capabilities) - registered_count,
            "registered_capability_count": registered_count,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit structural public-action registry connections as JSON."
    )
    parser.parse_args(argv)
    report = build_action_connection_audit()
    json.dump(report, sys.stdout, ensure_ascii=True, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 1 if report["hard_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
