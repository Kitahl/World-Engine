"""C2 combat discovery through the public HTTP player contract."""

import pytest
from fastapi.testclient import TestClient
from test_public_npc_combat import _grant_attack, _start, _world

import app as api
from world_engine.action_contracts import validate_action


@pytest.fixture
def combat_http(tmp_path, monkeypatch):
    engine, rules = _world(tmp_path / "c2-combat.sqlite3")
    _grant_attack(rules, "npc_strike")
    _start(engine)
    engine.upsert_location("c", "remote", "Remote")
    for location, combat_id in (
        ("square", "unowned-combat-canary"),
        ("remote", "remote-combat-canary"),
    ):
        participants = []
        for suffix in ("a", "b"):
            npc_id = f"{combat_id}-{suffix}"
            engine.upsert_npc("c", npc_id, npc_id, location=location)
            participants.append({"kind": "npc", "id": npc_id})
        engine.start_combat("c", combat_id, location, participants)
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    api_key = "isolated-c2-combat-key-123456789"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", api_key)
    with TestClient(api.app) as client:
        yield engine, client, {"Authorization": f"Bearer {api_key}"}


def _turn_result(body):
    return body["_narrative_render_packet"]["authority"]["authoritative_state"][
        "turn_result"
    ]


def test_public_resume_exposes_a_combat_choice_that_executes(
    combat_http, record_property,
):
    engine, client, headers = combat_http

    def request(label, payload):
        response = client.post("/api/turn", headers=headers, json=payload)
        assert response.status_code == 200, response.text
        response_bytes = len(response.content)
        record_property(f"{label}_response_bytes", response_bytes)
        print(f"C2 combat {label} response: {response_bytes} bytes")
        for combat_id in ("unowned-combat-canary", "remote-combat-canary"):
            assert combat_id.encode() not in response.content
        return response.json(), response_bytes

    resumed, _ = request("resume", {"mode": "resume"})
    assert resumed["status"] == "ready"
    discovery_request = resumed["next_request"]
    [discovery] = discovery_request["intents"]
    assert discovery_request["mode"] == "execute"
    assert discovery == {
        "capability": "player.discovery.interact",
        "parameters": {"action": "actions", "capability_id": "combat.next", "limit": 8},
    }

    catalog_request = {"mode": "capabilities", "campaign_id": resumed["campaign_id"]}
    compact, compact_bytes = request("catalog", catalog_request)
    assert compact["catalog_delivery"] == "index"
    assert compact["catalog_response_bytes"] == compact_bytes
    assert compact_bytes <= compact["catalog_response_budget_bytes"]
    index = {entry["capability_id"]: entry for entry in compact["capabilities"]}
    requested = [discovery["capability"], discovery["parameters"]["capability_id"]]
    assert set(requested) <= index.keys()
    assert "author.content" not in index
    assert all("input_schema" not in entry for entry in index.values())

    selected, selected_bytes = request(
        "selected", {**catalog_request, "capability_ids": requested},
    )
    assert selected["catalog_delivery"] == "selected"
    assert selected["catalog_hash"] == compact["catalog_hash"]
    assert selected["catalog_response_bytes"] == selected_bytes
    assert selected_bytes <= selected["catalog_response_budget_bytes"]
    schemas = {
        entry["capability_id"]: entry["input_schema"] for entry in selected["capabilities"]
    }
    assert set(schemas) == set(requested)
    assert "combat_id" in schemas["combat.next"]["required"]
    assert validate_action(discovery["capability"], discovery["parameters"]) == {
        **discovery["parameters"], "query": "",
    }

    before_campaign = engine.get_campaign("c")
    before_combat = engine.get_combat("c", "duel")
    discovered, _ = request("choices", {
        **discovery_request,
        "expected_catalog_hash": selected["catalog_hash"],
        "idempotency_key": "c2-discover",
    })
    step = _turn_result(discovered)["steps"][0]
    assert step["status"] == "completed"
    [choice] = step["result"]["action_proposals"]["candidates"]
    assert choice == {
        "label": "Continue your active combat",
        "capability": "combat.next",
        "parameters": {"combat_id": "duel"},
    }
    assert validate_action(choice["capability"], choice["parameters"]) == choice["parameters"]
    assert engine.get_campaign("c") == before_campaign
    assert engine.get_combat("c", "duel") == before_combat

    advanced, _ = request("execution", {
        **discovery_request,
        "expected_catalog_hash": selected["catalog_hash"],
        "idempotency_key": "c2-continue",
        "intents": [{"capability": choice["capability"], "parameters": choice["parameters"]}],
    })
    assert _turn_result(advanced)["steps"][0]["status"] == "completed"
    after_combat = engine.get_combat("c", "duel")
    assert (after_combat["round"], after_combat["turn_index"]) != (
        before_combat["round"], before_combat["turn_index"],
    )
    assert engine.get_character("c", "hero")["hp"] == 19


def test_public_combat_reference_errors_are_indistinguishable(combat_http):
    engine, client, headers = combat_http
    before = engine.get_campaign("c")
    errors = []
    for combat_id in (
        "unowned-combat-canary", "remote-combat-canary", "missing-combat-canary",
    ):
        response = client.post("/api/turn", headers=headers, json={
            "campaign_id": "c",
            "actor_kind": "character",
            "actor_id": "hero",
            "mode": "execute",
            "idempotency_key": f"c2-denial-{len(errors)}",
            "intents": [{"capability": "combat.next", "parameters": {"combat_id": combat_id}}],
        })
        assert response.status_code == 200, response.text
        step = _turn_result(response.json())["steps"][0]
        assert step["status"] == "rejected_by_action_boundary"
        assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert combat_id.encode() not in response.content
        errors.append(step["error"])
    assert errors[0] == errors[1] == errors[2]
    assert engine.get_campaign("c") == before

    unauthenticated = client.post("/api/turn", json={"mode": "resume"})
    assert unauthenticated.status_code == 401
