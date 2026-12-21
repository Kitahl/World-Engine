"""Bootstrap errors must not tell users to erase a valid save to fix setup."""
import pytest
from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine


@pytest.mark.parametrize("message", [
    "bootstrap generation requires a materially empty campaign",
    "campaign revision changed after generated content was staged",
    "stale campaign revision: expected 0, current 1",
])
def test_actual_save_guards_keep_conflict_classification(message):
    error = api._bootstrap_exception_response(ValueError(message), stage="generation")
    assert error.status_code == 409
    assert error.detail == "CAMPAIGN_NOT_EMPTY_OR_CHANGED"


@pytest.mark.parametrize("stage", ["generation", "promotion"])
def test_setup_failure_has_safe_stage_and_preserves_save(stage):
    error = api._bootstrap_exception_response(ValueError("PRIVATE_MARKER"), stage=stage)
    assert error.status_code == 500
    assert error.detail["code"] == f"WORLD_BOOTSTRAP_{stage.upper()}_FAILED"
    assert error.detail["recovery"]["preserve_existing_save"] is True
    assert "PRIVATE_MARKER" not in str(error.detail)


def test_http_generation_failure_does_not_claim_campaign_occupied(tmp_path, monkeypatch):
    engine = WorldEngine(tmp_path / "setup-failure.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    key = "local-bootstrap-fixture-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)

    def fail_generation(*args, **kwargs):
        raise ValueError("PRIVATE_GENERATED_LOCATION")

    monkeypatch.setattr(engine, "stage_generated_world", fail_generation)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post("/api/turn", json={"mode": "new_game", "save_name": "Fresh fixture",
                                                "idempotency_key": "fixture-slot"})
        assert created.status_code == 200, created.text
        slot = created.json()
        response = client.post("/api/turn", json={
            "mode": "bootstrap", "campaign_id": slot["campaign_id"], "save_slot_id": slot["save_slot_id"],
            "campaign_setup": {"seed": "fixture", "namespace": "fixture"},
        })
    assert response.status_code == 500, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "WORLD_BOOTSTRAP_GENERATION_FAILED"
    assert detail["recovery"]["preserve_existing_save"] is True
    assert "PRIVATE_GENERATED_LOCATION" not in response.text
    assert engine.get_campaign(slot["campaign_id"])["revision"] == 0
