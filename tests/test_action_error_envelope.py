"""Public pipeline diagnostics must not serialize provider exception messages."""

import asyncio
import importlib
import json

import pytest

from world_engine.action_errors import ActionContractError


@pytest.mark.parametrize("stage,status", [("schema", 422), ("revision", 409), ("availability", 422)])
def test_typed_errors_have_closed_safe_http_envelope(tmp_path, monkeypatch, stage, status):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "errors.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    error = ActionContractError("ACTION_NOT_AVAILABLE", stage=stage)
    error.args = ("SECRET_PROVIDER_DIAGNOSTIC",)
    response = asyncio.run(api.value_error_handler(None, error))
    body = json.loads(response.body)
    assert response.status_code == status
    assert body["detail"]["stage"] == stage
    assert body["detail"]["code"] == "ACTION_NOT_AVAILABLE"
    assert "SECRET_PROVIDER_DIAGNOSTIC" not in response.body.decode()
    assert "mode" not in body["detail"]["recovery"]


def test_untyped_error_remains_redacted(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "errors.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    response = asyncio.run(api.value_error_handler(None, ValueError("HIDDEN_ENTITY_EXISTS")))
    assert json.loads(response.body) == {"detail": "REQUEST_REJECTED"}


@pytest.mark.parametrize("error,stage", [
    (ValueError("PRIVATE_STOCK_BALANCE"), "feasibility"),
    (KeyError("PRIVATE_TARGET"), "availability"),
    (PermissionError("PRIVATE_OWNER"), "authorization"),
])
def test_provider_failures_have_safe_stage_and_recovery(error, stage):
    from world_engine.turn_router import _public_step_error

    detail = _public_step_error(error)
    assert detail["stage"] == stage
    assert detail["recovery"]["action"]
    assert "PRIVATE_" not in json.dumps(detail)


def test_http_schema_rejection_matches_documented_error_model(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from world_engine import WorldEngine

    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-action-error-fixture-key")
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "http-error.sqlite3")
    engine.ensure_campaign("c")
    monkeypatch.setattr(api, "engine", engine)
    with TestClient(api.app) as client:
        response = client.post("/api/turn", headers={"Authorization": "Bearer isolated-action-error-fixture-key"}, json={
            "campaign_id": "c", "mode": "plan",
            "intents": [{"capability": "npc.dialogue.context", "parameters": {}}],
        })
    assert response.status_code == 422
    body = response.json()
    assert body["detail"]["stage"] == "schema"
    assert body["detail"]["code"] == "ACTION_SCHEMA_INVALID"
    api.ActionErrorResponse.model_validate(body)
    from world_engine.action_contracts import ACTION_CONTRACT_VERSION
    assert api.app.openapi()["info"]["x-action-contract-version"] == ACTION_CONTRACT_VERSION


def test_unsupported_npc_response_does_not_suggest_pointless_retry():
    from world_engine.action_errors import ActionContractError

    detail = ActionContractError("PUBLIC_NPC_RESPONSE_UNSUPPORTED", stage="feasibility").public_detail()
    assert detail["retryable"] is False
    assert detail["recovery"] == {
        "action": "resume_when_npc_combat_support_available",
        "state": "unchanged",
    }
