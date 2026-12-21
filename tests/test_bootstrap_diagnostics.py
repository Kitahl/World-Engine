from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import app as api
from world_engine import WorldEngine


class _FailingBootstrapEngine:
    def __init__(
        self,
        *,
        validation: dict[str, Any],
        dry_run: dict[str, Any],
    ) -> None:
        self.validation = validation
        self.dry_run = dry_run
        self.promotions = 0
        self.save_bindings = 0

    def ensure_campaign(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def get_world_bible(self, _campaign_id: str) -> dict[str, Any]:
        return {}

    def get_campaign(self, campaign_id: str) -> dict[str, Any]:
        return {"id": campaign_id, "revision": 0}

    def stage_generated_world(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"generation": {"manifest": {"counts": {}}}}

    def author_validate(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return self.validation

    def author_dry_run(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return self.dry_run

    def author_promote(self, *_args: Any, **_kwargs: Any) -> None:
        self.promotions += 1
        raise AssertionError("failed bootstrap must not promote")

    def ensure_save_slot_for_campaign(self, *_args: Any, **_kwargs: Any) -> None:
        self.save_bindings += 1
        raise AssertionError("failed bootstrap must not bind a save")


def _request() -> api.ResolveTurnRequest:
    return api.ResolveTurnRequest(
        campaign_id="naruto_world",
        mode="bootstrap",
        campaign_setup={
            "seed": "naruto-inspired-test",
            "namespace": "naruto",
            "title": "Shinobi Provinces",
            "premise": "Rival hidden villages face a fragile peace.",
            "tone": "heroic ninja adventure",
            "magic": "chakra techniques",
            "config": {
                "location_count": 3,
                "faction_count": 2,
                "npcs_per_faction": 2,
                "resource_count": 2,
                "quest_count": 1,
            },
        },
    )


def test_static_dry_run_failure_exposes_only_safe_unique_field_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "SECRET_NARUTO_PAYLOAD_VALUE"
    failure = {
        "passed": False,
        "reason": "static_validation_failed",
        "validation": {
            "valid": False,
            "errors": [
                {"path": "npcs[0].stats.hp", "message": secret},
                {"path": "npcs[0].stats.hp", "message": "duplicate"},
                {"path": "npcs[0].secret/../../token", "message": secret},
                {"path": secret, "message": "looks like a path but has no schema root"},
            ],
        },
    }
    stub = _FailingBootstrapEngine(
        validation={"valid": True, "errors": []}, dry_run=failure
    )
    monkeypatch.setattr(api, "engine", stub)

    details = []
    for _ in range(2):
        with pytest.raises(api.HTTPException) as rejected:
            api._bootstrap_campaign(_request())
        assert rejected.value.status_code == 500
        details.append(rejected.value.detail)

    assert details[0] == details[1] == {
        "code": "WORLD_BOOTSTRAP_DRY_RUN_FAILED",
        "stage": "validation",
        "retryable": True,
        "issues": [
            {
                "code": "WORLD_BOOTSTRAP_FIELD_INVALID",
                "field": "npcs[0].stats.hp",
            }
        ],
        "recovery": {
            "action": "revise_campaign_setup_and_retry",
            "mode": "bootstrap",
            "requires": "valid_static_and_dry_run_gates",
        },
    }
    assert secret not in json.dumps(details)
    assert "secret/" not in json.dumps(details)
    assert stub.promotions == stub.save_bindings == 0


def test_simulation_failure_exposes_only_known_failed_check_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "SECRET_WORLD_DIGEST_CANARY"
    stub = _FailingBootstrapEngine(
        validation={"valid": True, "errors": []},
        dry_run={
            "passed": False,
            "before": {"private": secret},
            "after": {"private": secret},
            "checks": [
                {"name": "population_band", "passed": False, "after": secret},
                {"name": "event_budget", "passed": True},
                {"name": secret, "passed": False},
                {"name": ["population_band"], "passed": False},
                "malformed check entry",
            ],
        },
    )
    monkeypatch.setattr(api, "engine", stub)

    with pytest.raises(api.HTTPException) as rejected:
        api._bootstrap_campaign(_request())

    detail = rejected.value.detail
    assert detail["code"] == "WORLD_BOOTSTRAP_DRY_RUN_FAILED"
    assert detail["stage"] == "dry_run"
    assert detail["issues"] == [
        {
            "code": "WORLD_BOOTSTRAP_DRY_RUN_CHECK_FAILED",
            "check": "population_band",
        }
    ]
    assert detail["recovery"]["action"] == "revise_campaign_setup_and_retry"
    assert secret not in json.dumps(detail)
    assert stub.promotions == stub.save_bindings == 0


def test_pre_dry_validation_failure_uses_same_safe_field_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _FailingBootstrapEngine(
        validation={
            "valid": False,
            "errors": [
                {"path": "characters[0].location", "message": "hidden-value"}
            ],
        },
        dry_run={"passed": True},
    )
    monkeypatch.setattr(api, "engine", stub)

    with pytest.raises(api.HTTPException) as rejected:
        api._bootstrap_campaign(_request())

    assert rejected.value.detail["code"] == "WORLD_BOOTSTRAP_VALIDATION_FAILED"
    assert rejected.value.detail["stage"] == "validation"
    assert rejected.value.detail["issues"] == [
        {
            "code": "WORLD_BOOTSTRAP_FIELD_INVALID",
            "field": "characters[0].location",
        }
    ]
    assert stub.promotions == stub.save_bindings == 0


def test_naruto_themed_public_bootstrap_smoke_passes_current_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_engine = WorldEngine(tmp_path / "naruto-bootstrap.sqlite3")
    monkeypatch.setattr(api, "engine", local_engine)

    result = api._bootstrap_campaign(_request())

    assert result["status"] == "ready"
    assert result["actor_id"] == "naruto__character_start"
    assert result["world"]["counts"] == {
        "locations": 3,
        "factions": 2,
        "npcs": 7,
        "characters": 1,
        "resource_nodes": 2,
        "quests": 1,
    }
    with local_engine._db() as db:
        npc_rows = db.execute(
            """SELECT id,location,stats_json FROM npcs
               WHERE campaign_id=? ORDER BY id""",
            ("naruto_world",),
        ).fetchall()

    assert [row["id"] for row in npc_rows] == [
        "naruto__npc_01",
        "naruto__npc_02",
        "naruto__npc_03",
        "naruto__npc_04",
        "naruto__npc_provider_01",
        "naruto__npc_provider_02",
        "naruto__npc_provider_03",
    ]
    assert {
        row["id"]: {
            "location": row["location"],
            "roles": local_engine._loads(row["stats_json"]).get(
                "provider_roles", []
            ),
        }
        for row in npc_rows
        if "__npc_provider_" in row["id"]
    } == {
        "naruto__npc_provider_01": {
            "location": "naruto__location_01",
            "roles": ["lodging", "market"],
        },
        "naruto__npc_provider_02": {
            "location": "naruto__location_02",
            "roles": ["lodging", "market"],
        },
        "naruto__npc_provider_03": {
            "location": "naruto__location_03",
            "roles": ["lodging", "market"],
        },
    }
    replay = api._bootstrap_campaign(_request())
    assert replay["idempotent_replay"] is True
    assert replay["actor_id"] == result["actor_id"]
