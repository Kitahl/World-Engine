"""Authenticated public contract coverage for player organization resources."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel

API_KEY = "organization-resource-contract-test-key"
RESOURCE_ACTIONS = {
    "resource_status",
    "set_resource_policy",
    "contribute_money",
    "contribute_item",
    "contribute_labor",
    "grant_money",
    "grant_item",
}


def _api_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, WorldEngine]:
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", API_KEY)
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "organizations.sqlite3")
    engine.ensure_campaign("c", "Organization resources", "1492-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 10.0)
    monkeypatch.setattr(api, "engine", engine)
    return api, engine


def _turn(
    client: TestClient,
    *,
    mode: str,
    intents: list[dict[str, Any]] | None = None,
    key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"campaign_id": "c", "mode": mode}
    if mode != "capabilities":
        payload.update({"actor_kind": "character", "actor_id": "hero", "intents": intents or []})
    if key is not None:
        payload["idempotency_key"] = key
    return client.post(
        "/api/turn",
        headers={"Authorization": f"Bearer {API_KEY}"},
        json=payload,
    )


def _organization_intent(parameters: dict[str, Any]) -> dict[str, Any]:
    return {"capability": "player.organizations.interact", "parameters": parameters}


def _form(client: TestClient) -> str:
    response = _turn(
        client,
        mode="execute",
        key="organization-resource-form",
        intents=[_organization_intent({
            "action": "form", "name": "Lantern Circle", "purpose": "Mutual aid.",
        })],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed", body
    return str(body["steps"][0]["result"]["organization"]["faction_id"])


def test_authenticated_api_discovers_resource_actions_and_executes_status_and_contribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, _engine = _api_world(tmp_path, monkeypatch)
    with TestClient(api.app) as client:
        discovery = _turn(client, mode="capabilities")
        assert discovery.status_code == 200, discovery.text
        capability = next(
            item for item in discovery.json()["capabilities"]
            if item["capability_id"] == "player.organizations.interact"
        )
        schema = json.dumps(capability["input_schema"], sort_keys=True)
        assert RESOURCE_ACTIONS <= {value for value in RESOURCE_ACTIONS if value in schema}
        assert {"organization_resource_policies", "organization_resource_labor", "owner_balances", "inventories"} <= set(capability["writes"])
        time_description = capability["metadata"]["time"]
        assert "contribute_labor advances exactly its provider-owned minutes" in time_description
        assert "all other organization resource mutations are zero time" in time_description

        faction_id = _form(client)
        policy = _turn(
            client,
            mode="execute",
            key="organization-resource-policy",
            intents=[_organization_intent({
                "action": "set_resource_policy", "faction_id": faction_id,
                "currency_key": "gp", "max_money_contribution": 5,
                "max_item_contribution_qty": 2, "max_labor_minutes": 60,
                "max_money_benefit": 5, "max_item_benefit_qty": 2,
            })],
        )
        assert policy.status_code == 200, policy.text
        assert policy.json()["status"] == "completed"

        contribution = _turn(
            client,
            mode="execute",
            key="organization-resource-contribution",
            intents=[_organization_intent({
                "action": "contribute_money", "faction_id": faction_id,
                "currency_key": "gp", "amount": 3,
            })],
        )
        assert contribution.status_code == 200, contribution.text
        contribution_step = contribution.json()["steps"][0]
        assert contribution_step["result"]["organization_balance"] == 3.0
        assert contribution_step["action_time"]["applied_minutes"] == 0

        status = _turn(
            client,
            mode="execute",
            intents=[_organization_intent({
                "action": "resource_status", "faction_id": faction_id,
            })],
        )
    assert status.status_code == 200, status.text
    status_result = status.json()["steps"][0]["result"]
    assert status_result["action"] == "resource_status"
    assert status_result["resources"]["treasury"] == [{"currency_key": "gp", "amount": 3.0}]


@pytest.mark.parametrize(
    "parameters",
    [
        {"action": "contribute_money", "faction_id": "guild", "currency_key": "gp"},
        {"action": "contribute_money", "faction_id": "guild", "currency_key": "gp", "amount": 1, "unexpected": True},
        {"action": "contribute_money", "faction_id": "guild", "currency_key": "gp", "amount": 0},
        {"action": "contribute_item", "faction_id": "guild", "item_id": "apple", "qty": 1_000_001},
        {"action": "contribute_labor", "faction_id": "guild", "minutes": 1_441},
        {
            "action": "set_resource_policy", "faction_id": "guild", "currency_key": "gp",
            "max_money_contribution": 1_000_000_001,
            "max_item_contribution_qty": 1,
            "max_labor_minutes": 60,
            "max_money_benefit": 1,
            "max_item_benefit_qty": 1,
        },
    ],
)
def test_authenticated_api_rejects_missing_unknown_and_out_of_bound_resource_parameters_at_schema_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parameters: dict[str, Any],
) -> None:
    api, _engine = _api_world(tmp_path, monkeypatch)
    with TestClient(api.app) as client:
        response = _turn(
            client,
            mode="plan",
            intents=[_organization_intent(parameters)],
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["stage"] == "schema"
    assert response.json()["detail"]["code"] == "ACTION_SCHEMA_INVALID"
