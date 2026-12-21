from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

import app as api
from world_engine import WorldEngine
from world_engine.procedural import ProceduralWorldGenerator


def _request(campaign_id: str = "fresh_chatgpt") -> api.ResolveTurnRequest:
    return api.ResolveTurnRequest(
        campaign_id=campaign_id,
        mode="bootstrap",
        campaign_setup={
            "seed": "sword-coast-beginnings",
            "namespace": "chatgpt",
            "title": "Lanterns of the Coast",
            "premise": "A grounded coastal fantasy campaign shaped around player choices.",
            "tone": "adventurous mystery",
            "magic": "rare but consequential",
            "player_name": "Mira Vale",
            "player_concept": "A level-one courier with an inconvenient conscience.",
        },
    )


def test_profile_is_bounded_and_changes_only_profiled_generated_fields() -> None:
    generator = ProceduralWorldGenerator()
    base = generator.generate("same", namespace="plain")
    profiled = generator.generate(
        "same",
        namespace="plain",
        profile={
            "title": "The Long Road",
            "premise": "A frontier mystery.",
            "tone": "quiet suspense",
            "magic": "low",
            "player_name": "Tamsin Reed",
            "player_concept": "A reluctant guide.",
        },
    )
    assert base["payload"]["locations"] == profiled["payload"]["locations"]
    assert profiled["payload"]["world_bible"]["title"] == "The Long Road"
    assert profiled["payload"]["world_bible"]["premise"] == "A frontier mystery."
    assert profiled["payload"]["characters"][0]["name"] == "Tamsin Reed"
    assert profiled["payload"]["characters"][0]["notes"]["concept"] == "A reluctant guide."
    with pytest.raises(ValueError, match="unknown world profile keys"):
        generator.generate("same", profile={"unbounded": "no"})


def test_resolve_turn_bootstrap_creates_one_playable_world_and_replays(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as raw:
        engine = WorldEngine(Path(raw) / "world.sqlite3")
        monkeypatch.setattr(api, "engine", engine)
        req = _request()
        first = api._bootstrap_campaign(req)
        assert first["status"] == "ready"
        assert first["idempotent_replay"] is False
        assert first["actor_id"] == "chatgpt__character_start"
        assert first["player_name"] == "Mira Vale"
        assert engine.get_campaign(req.campaign_id)["name"] == "Lanterns of the Coast"
        assert first["world"]["counts"]["locations"] == 6
        assert engine.get_world_bible(req.campaign_id)["bible"]["premise"].startswith("A grounded")
        replay = api._bootstrap_campaign(req)
        assert replay["status"] == "ready"
        assert replay["idempotent_replay"] is True
        assert replay["actor_id"] == first["actor_id"]


def test_bootstrap_rejects_actor_intents_and_cannot_replace_existing_world(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as raw:
        engine = WorldEngine(Path(raw) / "world.sqlite3")
        monkeypatch.setattr(api, "engine", engine)
        req = _request("closed_campaign")
        api._bootstrap_campaign(req)
        conflicting = _request("closed_campaign")
        assert conflicting.campaign_setup is not None
        conflicting.campaign_setup.seed = "different"
        with pytest.raises(api.HTTPException) as conflict:
            api._bootstrap_campaign(conflicting)
        assert conflict.value.status_code == 409
        invalid = _request("invalid_campaign")
        invalid.actor_kind = "character"
        invalid.actor_id = "invented"
        with pytest.raises(api.HTTPException) as rejected:
            api._validate_public_turn_request(invalid)
        assert rejected.value.status_code == 422



def test_bootstrap_busy_guard_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    req = _request("busy_campaign")
    assert api._BOOTSTRAP_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(api.HTTPException) as busy:
            api._bootstrap_campaign(req)
    finally:
        api._BOOTSTRAP_LOCK.release()
    assert busy.value.status_code == 409
    assert busy.value.detail == "WORLD_BOOTSTRAP_BUSY"


def test_openapi_keeps_five_actions_and_exposes_first_play_inside_resolve_turn() -> None:
    schema = api.app.openapi()
    operations = {
        operation["operationId"]
        for methods in schema["paths"].values()
        for operation in methods.values()
        if isinstance(operation, dict) and operation.get("operationId")
    }
    assert len(operations) >= 5
    turn = schema["components"]["schemas"]["ResolveTurnRequest"]
    assert "bootstrap" in turn["properties"]["mode"]["enum"]
    assert "campaign_setup" in turn["properties"]


def test_v530_instructions_fit_builder_and_define_first_play() -> None:
    path = Path(api.__file__).resolve().parent / "CUSTOM_GPT_INSTRUCTIONS_V530.txt"
    instructions = path.read_text(encoding="utf-8")
    assert len(instructions.encode("utf-8")) <= 8_000
    for marker in (
        "mode=\"bootstrap\"",
        "campaign_setup",
        "7-day dry-run",
        "actor_id",
        "do not send them to Forge",
    ):
        assert marker in instructions

def test_public_bootstrap_rejects_operator_scale_generation_counts() -> None:
    with pytest.raises(ValidationError):
        api.CampaignBootstrapConfig(
            location_count=20,
            faction_count=8,
            npcs_per_faction=5,
            resource_count=40,
            quest_count=8,
        )

def test_maximum_public_bootstrap_configuration_passes_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as raw:
        engine = WorldEngine(Path(raw) / "world.sqlite3")
        monkeypatch.setattr(api, "engine", engine)
        req = api.ResolveTurnRequest(
            campaign_id="max_public",
            mode="bootstrap",
            campaign_setup={
                "seed": "max-public",
                "namespace": "maxpub",
                "title": "Maximum Public",
                "config": {
                    "location_count": 8,
                    "faction_count": 4,
                    "npcs_per_faction": 3,
                    "resource_count": 10,
                    "quest_count": 4,
                },
            },
        )
        result = api._bootstrap_campaign(req)
        assert result["status"] == "ready"
        assert result["world"]["counts"] == {
            "locations": 8,
            "factions": 4,
            # Twelve faction members plus one generated local service provider
            # for each of the eight playable locations.
            "npcs": 20,
            "characters": 1,
            "resource_nodes": 10,
            "quests": 4,
        }
        assert engine.get_campaign("max_public")["name"] == "Maximum Public"
