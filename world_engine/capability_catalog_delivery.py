"""Bound the complete public catalog envelope without weakening action schemas.

This is transport projection only. The router hashes the complete semantic
contract before selection; neither delivery form changes that identity.
"""

from __future__ import annotations

import json
from typing import Any


CATALOG_RESPONSE_BUDGET_BYTES = 100_000
_INDEX_FIELDS = (
    "capability_id", "description", "mode", "provider", "engine_domain", "version",
)


class CapabilityCatalogTooLarge(ValueError):
    """The requested complete schemas cannot fit the public response budget."""


def _size(response: dict[str, Any]) -> int:
    # Match the JSON response encoding, including Unicode and the full envelope.
    return len(json.dumps(
        response, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
    ).encode("utf-8"))


def _measured(response: dict[str, Any]) -> dict[str, Any]:
    response["catalog_response_bytes"] = 0
    # Account for the length field itself; only its decimal width can change.
    for _ in range(8):
        size = _size(response)
        if size == response["catalog_response_bytes"]:
            return response
        response["catalog_response_bytes"] = size
    raise ValueError("CAPABILITY_CATALOG_SIZE_DID_NOT_STABILIZE")


def deliver_capability_catalog(
    envelope: dict[str, Any], *, budget_bytes: int = CATALOG_RESPONSE_BUDGET_BYTES,
) -> dict[str, Any]:
    """Return full/selected schemas or an explicitly schema-free complete index.

    Call only AFTER receipts, special modes, and presentation directives have
    been attached. Selected schemas are never truncated or replaced by an index.
    """
    response = dict(envelope)
    response["catalog_delivery"] = str(response.get("catalog_delivery") or "full")
    response["catalog_response_budget_bytes"] = budget_bytes
    response = _measured(response)
    if response["catalog_response_bytes"] <= budget_bytes:
        return response
    if response["catalog_delivery"] == "selected":
        raise CapabilityCatalogTooLarge("CAPABILITY_CATALOG_RESPONSE_TOO_LARGE")

    response["full_catalog_response_bytes"] = response["catalog_response_bytes"]
    response["capabilities"] = [
        {key: capability[key] for key in _INDEX_FIELDS if key in capability}
        for capability in response.get("capabilities", [])
    ]
    response["catalog_delivery"] = "index"
    ids = [capability["capability_id"] for capability in response["capabilities"]]
    response["schema_detail_request"] = {
        "mode": "capabilities",
        "campaign_id": response["campaign_id"],
        "capability_ids": ids[:1],
    }
    response["catalog_delivery_instruction"] = (
        "This is a complete capability index, not executable input schemas. "
        "Request up to 16 listed capability_ids using mode=capabilities, then "
        "construct actions from the returned complete schemas. The example "
        "selector can be replaced with the capabilities needed for this turn."
    )
    response = _measured(response)
    if response["catalog_response_bytes"] > budget_bytes:
        raise CapabilityCatalogTooLarge("CAPABILITY_CATALOG_RESPONSE_TOO_LARGE")
    return response
