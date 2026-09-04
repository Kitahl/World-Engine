"""World Engine 5.5.1 ChatGPT contract-drift and first-scene regressions."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from world_engine import WorldEngine
import world_engine_permanent_endpoint as endpoint


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_MODES = {
    "execute",
    "plan",
    "context_only",
    "capabilities",
    "campaigns",
    "new_game",
    "resume",
    "bootstrap",
}


def _bootstrap_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, WorldEngine, dict[str, object]]:
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "contract.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = api.resolve_turn(
        api.ResolveTurnRequest(
            mode="new_game",
            save_name="Masks of the Coast",
            idempotency_key="v551-contract-new-game",
        )
    )
    boot = api.resolve_turn(
        api.ResolveTurnRequest(
            mode="bootstrap",
            campaign_id=slot["campaign_id"],
            save_slot_id=slot["save_slot_id"],
            campaign_setup={
                "seed": "masks-of-the-coast",
                "namespace": "swordcoast",
                "title": "Masks of the Coast",
                "premise": "A level-one confidence artist seeks a life on the coast.",
                "tone": "grounded intrigue",
                "magic": "rare but real",
                "player_name": "Lucan Vale",
                "player_concept": "young human con man and social infiltrator",
                "config": {
                    "location_count": 3,
                    "faction_count": 2,
                    "npcs_per_faction": 1,
                    "resource_count": 1,
                    "quest_count": 1,
                },
            },
        )
    )
    return api, engine, boot


def test_bootstrap_returns_exact_playable_context_request_and_it_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, engine, boot = _bootstrap_ready(tmp_path, monkeypatch)
    expected = {
        "mode": "context_only",
        "campaign_id": boot["campaign_id"],
        "actor_kind": "character",
        "actor_id": boot["actor_id"],
        "player_text": "",
        "intents": [],
    }
    assert boot["status"] == "ready"
    assert boot["next_mode"] == "context_only"
    assert boot["next_request"] == expected
    revision = engine.get_campaign(str(boot["campaign_id"]))["revision"]

    request = api.ResolveTurnRequest.model_validate(boot["next_request"])
    context = api.resolve_turn(request)

    assert context["mode"] == "context_only"
    assert context["campaign_id"] == boot["campaign_id"]
    assert context["actor_key"] == f"character:{boot['actor_id']}"
    assert engine.get_campaign(str(boot["campaign_id"]))["revision"] == revision


def test_resume_returns_exact_playable_context_request_and_it_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, engine, boot = _bootstrap_ready(tmp_path, monkeypatch)
    resumed = api.resolve_turn(
        api.ResolveTurnRequest(mode="resume", save_slot_id=boot["save_slot_id"])
    )
    assert resumed["status"] == "ready"
    assert resumed["next_request"] == {
        "mode": "context_only",
        "campaign_id": boot["campaign_id"],
        "actor_kind": "character",
        "actor_id": boot["actor_id"],
        "player_text": "",
        "intents": [],
    }
    revision = engine.get_campaign(str(boot["campaign_id"]))["revision"]
    context = api.resolve_turn(
        api.ResolveTurnRequest.model_validate(resumed["next_request"])
    )
    assert context["mode"] == "context_only"
    assert engine.get_campaign(str(boot["campaign_id"]))["revision"] == revision


def test_current_schema_is_complete_and_stale_five_mode_schema_is_rejected() -> None:
    schema = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    modes = schema["components"]["schemas"]["ResolveTurnRequest"]["properties"]["mode"]["enum"]
    assert set(modes) == EXPECTED_MODES
    assert endpoint.action_schema_supports_bootstrap(schema) is True

    stale = json.loads(json.dumps(schema))
    stale_modes = stale["components"]["schemas"]["ResolveTurnRequest"]["properties"]["mode"]["enum"]
    stale_modes[:] = ["execute", "plan", "context_only", "capabilities", "bootstrap"]
    assert endpoint.action_schema_supports_bootstrap(stale) is False


def test_schema_catches_bad_namespace_and_backend_rejects_invented_opening_alias() -> None:
    import app as api

    with pytest.raises(ValidationError):
        api.CampaignBootstrapRequest(namespace="sword-coast")
    with pytest.raises(api.HTTPException) as caught:
        api._validate_public_turn_request(
            api.ResolveTurnRequest(
                campaign_id="existing",
                actor_kind="character",
                actor_id="hero",
                mode="execute",
                intents=[{"type": "inspect"}],
            )
        )
    assert caught.value.status_code == 403
    assert caught.value.detail == "PUBLIC_TURN_CAPABILITY_NOT_ALLOWED"


def test_active_instructions_and_setup_ui_define_contract_preflight() -> None:
    instructions = (ROOT / "CUSTOM_GPT_INSTRUCTIONS_V551.txt").read_text(
        encoding="utf-8"
    )
    ui = (ROOT / "companion_ui" / "index.html").read_text(encoding="utf-8")
    javascript = (ROOT / "companion_ui" / "app.js").read_text(encoding="utf-8")
    assert len(instructions.encode("utf-8")) <= 16_000
    for marker in (
        "executable schema is authoritative",
        "immediately send its exact `next_request`",
        "Never require a second `resume` after a successful bootstrap",
        "not an `inspect`, `scene`, or `narrative` capability",
        "Normalize a requested bootstrap namespace",
    ):
        assert marker in instructions
    assert "if resume is absent, the old schema is still installed" in ui
    assert "confirm its mode list includes resume" in javascript
