"""Natural-text planning must lead to real admitted player actions."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine


@pytest.mark.parametrize("narrative_mode", ["off", "enforce"])
def test_http_discovery_survives_real_narrative_projection(tmp_path, monkeypatch, narrative_mode):
    engine = WorldEngine(tmp_path / "discovery-http.sqlite3")
    engine.ensure_campaign("c", "Discovery QA", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "square", "Town Square")
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.configure_narrative("c", mode=narrative_mode)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-discovery-qa-key-123456789")
    headers = {"Authorization": "Bearer isolated-discovery-qa-key-123456789"}
    before = engine.get_campaign("c")
    with TestClient(api.app) as client:
        response = client.post("/api/turn", headers=headers, json={
            "campaign_id": "c", "actor_kind": "character", "actor_id": "hero",
            "mode": "execute", "idempotency_key": "discover-http",
            "intents": [{"capability": "player.discovery.interact", "parameters": {"action": "options"}}],
        })
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "completed", result
        # Pin the public reads independently of the registry. A missing read
        # cannot be concealed by a duplicate entry or a newly exposed verb.
        entries = result["action_discovery"]["entries"]
        expected = {
            (f"player.{domain}.interact", "options") for domain in (
                "advancement", "business", "companions", "construction", "crafting",
                "housing", "justice", "knowledge", "organization_civic", "organization_office",
                "organization_warfare", "organizations", "possessions", "social", "wilderness",
            )
        } | {
            ("institutions.interact", "mission_offers"),
            ("institutions.interact", "training_offerings"),
            ("institutions.interact", "work_offers"),
            ("player.discovery.interact", "actions"),
            ("player.farming.interact", "status"),
            ("player.knowledge.interact", "journal"),
            ("player.survival.interact", "status"),
        }
        assert len(entries) == len(expected)
        for cap, action in expected:
            params = {"action": action}
            if cap == "player.discovery.interact":
                params.update(query="", limit=8)
            assert {"capability": cap, "parameters": params} in entries
        if narrative_mode == "enforce":
            assert "_narrative_render_packet" in result
            assert "context_packet" not in result
        catalog = client.post("/api/turn", headers=headers, json={"campaign_id": "c", "mode": "capabilities"})
        assert catalog.status_code == 200, catalog.text
        print(json.dumps({
            "narrative_mode": narrative_mode,
            "whole_turn_bytes": len(response.content),
            "discovery_bytes": len(json.dumps(result["action_discovery"], separators=(",", ":")).encode()),
            "complete_catalog_bytes": len(catalog.content),
            "complete_catalog_characters": len(catalog.text),
        }, sort_keys=True))
        # GPT Actions requires each complete response to be <100,000 characters.
        # Measure the HTTP body including the catalog, not one context subsection.
        assert len(catalog.text) < 100_000
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    assert engine.get_campaign("c")["revision"] == before["revision"]


def test_shared_narrative_result_budget_does_not_expand_trusted_or_unregistered_results():
    from world_engine.narrative import NarrativeKernel

    kernel = NarrativeKernel(None)
    large = {"values": ["value" * 50 for _ in range(50)]}
    registered = {"capability_id": "player.organizations.interact", "status": "completed", "result": large}
    legacy = {**registered, "capability_id": "context.compile"}
    for request in ({"steps": [registered]}, {"public_boundary_enforced": True, "steps": [legacy]}):
        assert kernel._authoritative_result_projection(request)["steps"][0]["result"].get("_truncated") is True
    public = kernel._authoritative_result_projection({"public_boundary_enforced": True, "steps": [registered]})
    assert public["steps"][0]["result"] == large
    full = kernel._authoritative_result_projection({"public_boundary_enforced": True, "steps": [registered] * 20})
    # Same per-step limit when all twenty slots actually need their allowance.
    assert all(step["result"].get("_truncated") is True for step in full["steps"])
    assert len(json.dumps(full, separators=(",", ":"))) < 55_000
    huge = {**registered, "result": {"values": "x" * 60_000}}
    failed = {"status": "failed", "error": "error" * 200}
    mixed = kernel._authoritative_result_projection({"public_boundary_enforced": True, "steps": [huge] + [failed] * 19})
    assert mixed["steps"][0]["result"].get("_truncated") is True
    assert len(json.dumps(mixed, separators=(",", ":"))) < 55_000


def test_http_text_plan_discovery_and_travel_execute_without_guessed_verbs(tmp_path, monkeypatch):
    path = tmp_path / "proposal-execution.sqlite3"
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Proposal QA", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "square", "Town Square")
    engine.upsert_location("c", "gate", "North Gate")
    engine.save_location_link("c", "square", "gate", 1)
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-proposal-qa-test-key-123456789")
    headers = {"Authorization": "Bearer isolated-proposal-qa-test-key-123456789"}
    base = {"campaign_id": "c", "actor_kind": "character", "actor_id": "hero"}

    with TestClient(api.app) as client:
        for word, capability in (
            ("business", "player.business.interact"),
            ("farming", "player.farming.interact"),
            ("companions", "player.companions.interact"),
        ):
            before = engine.get_campaign("c")
            response = client.post("/api/turn", headers=headers, json={
                **base, "mode": "plan", "player_text": word,
                "idempotency_key": f"plan-{word}",
            })
            assert response.status_code == 200, response.text
            proposals = response.json()["action_proposals"]
            assert proposals["recommendation"] is None
            candidate = next(x for x in proposals["candidates"] if x["capability"] == capability)
            assert engine.get_campaign("c")["world_time"] == before["world_time"]
            assert engine.get_campaign("c")["revision"] == before["revision"]
            discovered = client.post("/api/turn", headers=headers, json={
                **base, "mode": "execute", "intents": [
                    {"capability": candidate["capability"], "parameters": candidate["parameters"]}
                ], "idempotency_key": f"discover-{word}",
            })
            assert discovered.status_code == 200, discovered.text
            assert discovered.json()["status"] == "completed", discovered.json()
            assert engine.get_campaign("c")["world_time"] == before["world_time"]

        plan = client.post("/api/turn", headers=headers, json={
            **base, "mode": "plan", "player_text": "walk to North Gate",
            "idempotency_key": "plan-travel",
        })
        assert plan.status_code == 200, plan.text
        chosen = next(x for x in plan.json()["action_proposals"]["candidates"] if x["capability"] == "actor.move")
        request = {**base, "mode": "execute", "intents": [
            {"capability": chosen["capability"], "parameters": chosen["parameters"]}
        ], "idempotency_key": "execute-travel"}
        moved = client.post("/api/turn", headers=headers, json=request)
        assert moved.status_code == 200, moved.text
        assert moved.json()["status"] == "completed", moved.json()
        assert engine.get_character("c", "hero")["location"] == "gate"
        after = engine.get_campaign("c")
        reopened = WorldEngine(path)
        monkeypatch.setattr(api, "engine", reopened)
        replay = client.post("/api/turn", headers=headers, json=request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"]
        assert reopened.get_campaign("c") == after
        assert reopened.get_character("c", "hero")["location"] == "gate"


def test_enforce_preserves_complete_registered_options_within_shared_result_budget(tmp_path, monkeypatch):
    engine = WorldEngine(tmp_path / "dense-public-options.sqlite3")
    engine.ensure_campaign("c", "Town gathering", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for index in range(40):
        engine.upsert_npc("c", f"resident_{index:02}", f"Resident {index:02} of the town gathering",
                          location="square", hp=8, max_hp=8)
    engine.upsert_npc("c", "hidden_person", "PRIVATE_OPTIONS_PERSON_CANARY", location="square",
                      stats={"visibility": "private"})
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-dense-options-qa-key-123456789")
    request = {
        "campaign_id": "c", "actor_kind": "character", "actor_id": "hero", "mode": "execute",
        "intents": [{"capability": "player.organizations.interact", "parameters": {"action": "options"}}],
    }
    before = engine.get_campaign("c")
    with TestClient(api.app) as client:
        headers = {"Authorization": "Bearer isolated-dense-options-qa-key-123456789"}
        original = client.post("/api/turn", headers=headers, json={**request, "idempotency_key": "options-off"})
        assert original.status_code == 200, original.text
        expected = original.json()["steps"][0]["result"]
        assert len(expected["local_npcs"]) == 40
        assert len(json.dumps(expected, separators=(",", ":"))) > 2600
        engine.configure_narrative("c", mode="enforce")
        response = client.post("/api/turn", headers=headers, json={**request, "idempotency_key": "options-enforce"})
        assert response.status_code == 200, response.text
        packet = response.json()["_narrative_render_packet"]
        actual = packet["authority"]["authoritative_state"]["turn_result"]["steps"][0]["result"]
        assert actual == expected
        assert "context_packet" not in response.json()
        assert "PRIVATE_OPTIONS_PERSON_CANARY" not in response.text
        assert len(response.text) < 100_000
        print(json.dumps({"registered_options_characters": len(json.dumps(actual)),
                          "complete_enforce_turn_characters": len(response.text)}, sort_keys=True))
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
