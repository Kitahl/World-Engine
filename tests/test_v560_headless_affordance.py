"""Public regression coverage for executable generated affordances."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from scripts import headless_player_v511 as player
from world_engine import WorldEngine
from world_engine.action_contracts import ACTION_CONTRACT_VERSION


@pytest.fixture(scope="module")
def base_session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("v560-affordance-base")
    created = player.controller_new(
        path,
        seed="v560-public-affordance",
        config=player.DEFAULT_CONFIG,
    )
    assert created["ok"] is True
    return path


@pytest.fixture()
def session(base_session: Path, tmp_path: Path) -> Path:
    destination = tmp_path / "session"
    destination.mkdir()
    for name in (player.DATABASE_NAME, player.SESSION_NAME):
        shutil.copy2(base_session / name, destination / name)
    return destination


def _metadata(path: Path) -> dict[str, Any]:
    return json.loads((path / player.SESSION_NAME).read_text(encoding="utf-8"))


def _engine(path: Path) -> WorldEngine:
    return WorldEngine(path / player.DATABASE_NAME)


def _local_affordance(observation: dict[str, Any]) -> dict[str, Any]:
    current = observation["player"]["location_id"]
    matches = [
        item
        for item in observation["agency"]["available_affordances"]
        if item["location_id"] == current
    ]
    assert len(matches) == 1
    return matches[0]


def _world_state(engine: WorldEngine, campaign_id: str, key: str) -> Any:
    matches = [
        item["value"]
        for item in engine.get_world_state(campaign_id, "world", "global")
        if item["state_key"] == key
    ]
    return matches[0] if matches else None


def _assert_rejected_without_mutation(
    path: Path,
    *,
    parameters: dict[str, Any],
    code: str,
    key: str,
) -> None:
    engine = _engine(path)
    metadata = _metadata(path)
    campaign_id = str(metadata["campaign_id"])
    before = engine.get_campaign(campaign_id)
    before_receipts = engine.mechanism_dispatch(
        "list_receipts", campaign_id, {"limit": 200}
    )
    response = player.player_act(
        path,
        text="Attempt an unavailable affordance.",
        intents=[{"type": "affordance", "parameters": parameters}],
        expected_revision=int(before["revision"]),
        idempotency_key=key,
    )
    step = response["turn"]["steps"][0]
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"] == {
        "code": code,
        "retryable": True,
        "stage": "availability",
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert response["turn"]["public_boundary_enforced"] is True
    assert response["turn"]["pbem"]["enforced"] is False
    assert response["turn"]["pbem"]["decisions"] == []
    assert response["turn"]["action_boundary"] == {
        "version": ACTION_CONTRACT_VERSION,
        "enforced": True,
    }
    after = _engine(path).get_campaign(campaign_id)
    assert after["revision"] == before["revision"]
    assert after["world_time"] == before["world_time"]
    assert _engine(path).mechanism_dispatch(
        "list_receipts", campaign_id, {"limit": 200}
    ) == before_receipts


def test_explicit_affordance_alias_surveys_public_directory_once_with_exact_cost(
    session: Path,
) -> None:
    observed = player.player_observe(session)
    affordance = _local_affordance(observed["observation"])
    advertised = observed["observation"]["agency"]["available_affordances"]
    assert advertised == [affordance]
    assert affordance["location_id"] == observed["observation"]["player"]["location_id"]
    assert affordance["capability"] == "agency.affordance.execute"
    assert affordance["parameters"] == {"affordance_id": affordance["id"]}
    assert affordance["execution_profile"] == "procedural_investigation_v1"
    assert affordance["cost_minutes"] == 120

    campaign = observed["observation"]["campaign"]
    before_time = datetime.fromisoformat(campaign["world_time"])
    request = {
        "type": "affordance",
        "parameters": {"affordance_id": affordance["id"]},
    }
    acted = player.player_act(
        session,
        text="Investigate the local concerns.",
        intents=[request],
        expected_revision=int(campaign["revision"]),
        idempotency_key="v560-investigate-once",
    )
    assert acted["normalized_intents"][0]["capability"] == "agency.affordance.execute"
    assert acted["turn"]["status"] == "completed"
    step = acted["turn"]["steps"][0]
    assert acted["turn"]["public_boundary_enforced"] is True
    assert acted["turn"]["action_boundary"] == {
        "version": ACTION_CONTRACT_VERSION,
        "enforced": True,
    }
    assert acted["turn"]["pbem"]["enforced"] is False
    assert acted["turn"]["pbem"]["decisions"] == []
    assert step["mechanical_result"] == {"success": True}
    investigation = step["investigation_result"]
    assert investigation["contract_version"] == "WE-INVESTIGATION-RESULT-1.0"
    assert investigation["location_id"] == observed["observation"]["player"]["location_id"]
    assert investigation["discovered_count"] == 0
    assert investigation["observed_count"] >= 1
    assert investigation["outcome"] == "no_new_discoveries"
    assert investigation["markets"]
    assert step["action_time"]["planned_minutes"] == 120
    assert step["action_time"]["applied_minutes"] == 120
    after_time = datetime.fromisoformat(acted["observation"]["campaign"]["world_time"])
    assert int((after_time - before_time).total_seconds() // 60) == 120

    namespace = affordance["operator_id"].removesuffix("__operator_investigate")
    engine = _engine(session)
    assert _world_state(engine, "headless", f"{namespace}_investigated") is True
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='headless'"
        ).fetchone()[0] == 1

    replay = player.player_act(
        session,
        text="Investigate the local concerns.",
        intents=[request],
        expected_revision=int(campaign["revision"]),
        idempotency_key="v560-investigate-once",
    )
    assert replay["turn"]["idempotent_replay"] is True
    assert replay["observation"]["campaign"]["revision"] == acted["observation"]["campaign"]["revision"]
    assert replay["observation"]["campaign"]["world_time"] == acted["observation"]["campaign"]["world_time"]
    with _engine(session)._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='headless'"
        ).fetchone()[0] == 1


def test_explicit_affordance_alias_and_dialogue_interact_remain_unambiguous() -> None:
    explicit = player._normalize_intent(
        {"type": "affordance", "parameters": {"affordance_id": "safe-id"}}, 1
    )
    dialogue = player._normalize_intent(
        {"type": "interact", "parameters": {"npc_id": "npc-id"}}, 2
    )
    assert explicit["capability"] == "agency.affordance.execute"
    assert dialogue["capability"] == "npc.dialogue.context"

    with pytest.raises(player.PlayerError) as not_an_affordance_alias:
        player._normalize_intent(
            {"type": "interact", "parameters": {"affordance_id": "safe-id"}}, 3
        )
    assert not_an_affordance_alias.value.code == "ACTION_SCHEMA_INVALID"
    assert not_an_affordance_alias.value.detail["field"] == "npc_id"

def test_unknown_affordance_is_closed_and_mutation_free(session: Path) -> None:
    _assert_rejected_without_mutation(
        session,
        parameters={"affordance_id": "unknown-affordance"},
        code="ACTION_REFERENCE_NOT_AVAILABLE",
        key="v560-unknown-affordance",
    )


def test_private_affordance_is_not_advertised_or_executable(session: Path) -> None:
    observed = player.player_observe(session)
    affordance = _local_affordance(observed["observation"])
    engine = _engine(session)
    with engine._write_db() as db:
        db.execute(
            "UPDATE agency_affordances SET visibility='private' WHERE campaign_id='headless' AND id=?",
            (affordance["id"],),
        )
    advertised = player.player_observe(session)["observation"]["agency"]["available_affordances"]
    assert affordance["id"] not in {item["id"] for item in advertised}
    _assert_rejected_without_mutation(
        session,
        parameters={"affordance_id": affordance["id"]},
        code="ACTION_REFERENCE_NOT_AVAILABLE",
        key="v560-private-affordance",
    )


def test_cross_actor_override_is_rejected_by_schema_before_lookup_or_effect(
    session: Path,
) -> None:
    observed = player.player_observe(session)
    affordance = _local_affordance(observed["observation"])
    engine = _engine(session)
    location = observed["observation"]["player"]["location_id"]
    engine.upsert_character(
        "headless", "other-player", "Other Player", hp=10, max_hp=10, location=location
    )
    with engine._db() as db:
        database_before = list(db.iterdump())
    revision = int(engine.get_campaign("headless")["revision"])

    with pytest.raises(player.PlayerError) as rejected:
        player.player_act(
            session,
            text="Attempt an unavailable affordance.",
            intents=[{
                "type": "affordance",
                "parameters": {
                    "affordance_id": affordance["id"],
                    "actor_id": "other-player",
                },
            }],
            expected_revision=revision,
            idempotency_key="v560-cross-actor-affordance",
        )
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.detail["stage"] == "schema"
    assert rejected.value.detail["field"].endswith("actor_id")
    with engine._db() as db:
        assert list(db.iterdump()) == database_before


def test_authenticated_http_resolve_turn_accepts_explicit_affordance_alias(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app as api

    key = "v560-public-affordance-http-key"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)
    monkeypatch.setattr(api, "engine", _engine(session))
    client = TestClient(api.app)

    schema = client.get("/openapi.json").json()
    operation_ids = {
        operation["operationId"]
        for methods in schema["paths"].values()
        for operation in methods.values()
        if isinstance(operation, dict) and operation.get("operationId")
    }
    assert operation_ids == {
        "buildImageCue",
        "publishPresentation",
        "recordImageGeneration",
        "resolveTurn",
        "saveVisualProfile",
    }

    observed = player.player_observe(session)["observation"]
    affordance = _local_affordance(observed)
    request = {
        "campaign_id": "headless",
        "actor_kind": "character",
        "actor_id": _metadata(session)["character_id"],
        "expected_revision": observed["campaign"]["revision"],
        "idempotency_key": "v560-http-affordance-once",
        "intents": [
            {
                "intent_id": "http-affordance",
                "type": "affordance",
                "parameters": {"affordance_id": affordance["id"]},
            }
        ],
    }
    api.ResolveTurnRequest.model_validate(request)
    response = client.post(
        "/api/turn",
        headers={"Authorization": f"Bearer {key}"},
        json=request,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    step = body["steps"][0]
    assert step["capability_id"] == "agency.affordance.execute"
    assert body["public_boundary_enforced"] is True
    assert body["action_boundary"]["rejections"] == []
    assert body["pbem"]["enforced"] is False
    assert body["pbem"]["decisions"] == []
    assert step["result"]["success"] is True
    assert step["action_time"]["planned_minutes"] == 120
    assert step["action_time"]["applied_minutes"] == 120
