"""Focused contract coverage for catalog schema selection and transport delivery.

These tests deliberately use a temporary engine or the pure delivery helper;
they do not depend on the HTTP application's ambient database.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.capability_catalog_delivery import (
    CapabilityCatalogTooLarge,
    deliver_capability_catalog,
)
from world_engine.turn_router import CAPABILITY_CATALOG_SELECTION_LIMIT


def _engine(tmp_path: Path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "catalog-delivery.sqlite3")
    engine.create_save_slot(
        "Catalog delivery",
        campaign_id_hint="catalog-delivery",
        idempotency_key="catalog-delivery-slot",
    )
    return engine


def _response_bytes(response: dict) -> int:
    return len(
        json.dumps(
            response,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )


def _capability(capability_id: str, *, schema_payload: str = "") -> dict:
    return {
        "capability_id": capability_id,
        "description": f"Browse {capability_id}",
        "mode": "READ",
        "provider": "test.provider",
        "engine_domain": "test",
        "version": "1",
        "input_schema": {
            "type": "object",
            "properties": {"payload": {"type": "string", "description": schema_payload}},
            "required": ["payload"],
        },
        "metadata": {"validation_keyword": "must-not-be-stripped"},
    }


def test_router_selection_keeps_complete_hash_and_exact_selected_schemas(tmp_path):
    engine = _engine(tmp_path)
    full = engine.resolve_turn(
        "catalog-delivery",
        mode="capabilities",
        enforce_pbem=True,
    )
    requested = ["economy.interact", "actor.move"]
    selected = engine.resolve_turn(
        "catalog-delivery",
        mode="capabilities",
        enforce_pbem=True,
        capability_ids=requested,
    )

    full_by_id = {entry["capability_id"]: entry for entry in full["capabilities"]}
    selected_by_id = {entry["capability_id"]: entry for entry in selected["capabilities"]}
    assert selected["catalog_delivery"] == "selected"
    assert selected["catalog_hash"] == full["catalog_hash"]
    assert set(selected_by_id) == set(requested)
    assert {
        capability_id: selected_by_id[capability_id]["input_schema"]
        for capability_id in requested
    } == {
        capability_id: full_by_id[capability_id]["input_schema"]
        for capability_id in requested
    }


def test_router_selection_deduplicates_without_changing_catalog_identity(tmp_path):
    engine = _engine(tmp_path)
    selected = engine.resolve_turn(
        "catalog-delivery",
        mode="capabilities",
        enforce_pbem=True,
        capability_ids=["economy.interact", "economy.interact"],
    )
    full = engine.resolve_turn("catalog-delivery", mode="capabilities", enforce_pbem=True)

    assert [entry["capability_id"] for entry in selected["capabilities"]] == [
        "economy.interact"
    ]
    assert selected["catalog_hash"] == full["catalog_hash"]


@pytest.mark.parametrize(
    "capability_ids,mode,code,stage",
    [
        ([], "capabilities", "ACTION_CAPABILITY_CATALOG_SELECTION_INVALID", "schema"),
        (
            ["future.unreviewed"],
            "capabilities",
            "ACTION_CAPABILITY_UNAVAILABLE",
            "availability",
        ),
        (
            ["economy.interact"] * (CAPABILITY_CATALOG_SELECTION_LIMIT + 1),
            "capabilities",
            "ACTION_CAPABILITY_CATALOG_SELECTION_LIMIT_EXCEEDED",
            "schema",
        ),
        ([None], "capabilities", "ACTION_CAPABILITY_CATALOG_SELECTION_INVALID", "schema"),
        (["Economy.interact"], "capabilities", "ACTION_CAPABILITY_CATALOG_SELECTION_INVALID", "schema"),
        (["economy.interact"], "plan", "ACTION_CAPABILITY_CATALOG_SELECTION_MODE_INVALID", "schema"),
    ],
)
def test_router_selection_rejects_invalid_or_unavailable_requests_without_id_echo(
    tmp_path,
    capability_ids,
    mode,
    code,
    stage,
):
    engine = _engine(tmp_path)
    with pytest.raises(ActionContractError) as raised:
        engine.resolve_turn(
            "catalog-delivery",
            mode=mode,
            enforce_pbem=True,
            capability_ids=capability_ids,
        )

    detail = raised.value.public_detail()
    assert detail["code"] == code
    assert detail["stage"] == stage
    assert detail["field"] == "capability_ids"
    assert "future.unreviewed" not in str(detail)


def test_delivery_forced_index_is_complete_schema_free_and_measures_final_unicode_envelope():
    full_capabilities = [
        _capability(f"test.capability.{index}", schema_payload="雪" * 1_000)
        for index in range(3)
    ]
    delivered = deliver_capability_catalog(
        {
            "campaign_id": "catalog-delivery",
            "catalog_hash": "a" * 64,
            "capabilities": full_capabilities,
            "turn_directives": {"narration": "世界の指示"},
        },
        budget_bytes=2_000,
    )

    assert delivered["catalog_delivery"] == "index"
    assert delivered["catalog_response_bytes"] == _response_bytes(delivered)
    assert delivered["full_catalog_response_bytes"] > delivered["catalog_response_budget_bytes"]
    assert delivered["catalog_response_bytes"] <= delivered["catalog_response_budget_bytes"]
    assert [entry["capability_id"] for entry in delivered["capabilities"]] == [
        entry["capability_id"] for entry in full_capabilities
    ]
    assert all("input_schema" not in entry for entry in delivered["capabilities"])
    assert all(
        entry["description"].startswith("Browse ")
        for entry in delivered["capabilities"]
    )
    assert delivered["schema_detail_request"] == {
        "mode": "capabilities",
        "campaign_id": "catalog-delivery",
        "capability_ids": ["test.capability.0"],
    }


def test_delivery_never_truncates_a_selected_schema_that_exceeds_budget():
    selected_schema = _capability(
        "test.capability.selected", schema_payload="x" * 10_000
    )
    with pytest.raises(
        CapabilityCatalogTooLarge,
        match="CAPABILITY_CATALOG_RESPONSE_TOO_LARGE",
    ):
        deliver_capability_catalog(
            {
                "campaign_id": "catalog-delivery",
                "catalog_delivery": "selected",
                "catalog_hash": "b" * 64,
                "capabilities": [selected_schema],
                "turn_directives": {"narration": "must remain complete"},
            },
            budget_bytes=1_000,
        )
