"""C2 discovery evidence from complete public HTTP response bodies."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as api
from test_unified_player_action_discovery import _world
from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.capability_catalog_delivery import CATALOG_RESPONSE_BUDGET_BYTES
from world_engine.economy import EconomyKernel


DISCOVERY = "player.discovery.interact"
MARKET = "economy.interact"
BASE = {"campaign_id": "c", "actor_kind": "character", "actor_id": "hero"}
PRIVATE_MARKERS = (
    b"PRIVATE MARKET CANARY",
    b"FOREIGN MARKET CANARY",
    b"private-stall",
    b"foreign-stall",
)


@pytest.fixture
def http_world(tmp_path, monkeypatch):
    engine = _world(tmp_path / "c2-http.sqlite3")
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-c2-http-discovery-test-key")
    with TestClient(
        api.app,
        headers={"Authorization": "Bearer isolated-c2-http-discovery-test-key"},
    ) as client:
        yield client, engine


def _post(client, **fields):
    return client.post("/api/turn", json={**BASE, **fields})


def _call(client, capability, parameters, key, **fields):
    return _post(
        client,
        mode="execute",
        idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
        **fields,
    )


def _checked_body(response, scenario, record_property):
    assert response.status_code == 200, response.text
    size = len(response.content)
    record_property(scenario + "_body_bytes", size)
    assert size <= CATALOG_RESPONSE_BUDGET_BYTES, (scenario, size)
    for marker in PRIVATE_MARKERS:
        assert marker not in response.content
    return response.json()


def _authoritative_turn(body):
    return body["_narrative_render_packet"]["authority"]["authoritative_state"]["turn_result"]


def _discover(http_world, selector, key, record_property, **parameters):
    client, engine = http_world
    before = engine.get_campaign("c")
    response = _call(
        client, DISCOVERY,
        {"action": "actions", "capability_id": selector, **parameters}, key,
    )
    body = _checked_body(response, key, record_property)
    turn = _authoritative_turn(body)
    step, = turn["steps"]
    assert step["status"] == "completed"
    assert step["result"]["action"] == "actions"
    proposals = step["result"]["action_proposals"]
    assert engine.get_campaign("c") == before
    assert proposals["revision"] == before["revision"]
    assert proposals["world_time"] == before["world_time"]
    for choice in proposals["candidates"] + proposals["discovery_actions"]:
        assert validate_action(choice["capability"], choice["parameters"]) == choice["parameters"]
    return proposals


def test_compact_catalog_and_selected_schemas(http_world, record_property):
    client, _ = http_world
    index_response = _post(client, mode="capabilities")
    index = _checked_body(index_response, "catalog", record_property)
    assert index["_engine_receipt"]["operation"] == "resolveTurn"
    assert index["catalog_delivery"] == "index"
    assert index["catalog_response_bytes"] == len(index_response.content)
    assert index["full_catalog_response_bytes"] > index["catalog_response_budget_bytes"]
    ids = {entry["capability_id"] for entry in index["capabilities"]}
    assert {DISCOVERY, MARKET} <= ids
    assert "narrative.manage" not in ids
    assert all("input_schema" not in entry for entry in index["capabilities"])

    selected_response = _post(client, mode="capabilities", capability_ids=[DISCOVERY, MARKET])
    selected = _checked_body(selected_response, "selected", record_property)
    assert selected["_engine_receipt"]["operation"] == "resolveTurn"
    assert selected["catalog_delivery"] == "selected"
    assert selected["catalog_response_bytes"] == len(selected_response.content)
    assert selected["catalog_hash"] == index["catalog_hash"]
    assert {
        row["capability_id"]: row["input_schema"] for row in selected["capabilities"]
    } == {capability: action_input_schema(capability) for capability in (DISCOVERY, MARKET)}

    denied = _call(client, "narrative.manage", {}, "operator-capability")
    assert (denied.status_code, denied.json()) == (
        403, {"detail": "PUBLIC_TURN_CAPABILITY_NOT_ALLOWED"},
    )


def test_crowded_market_discovery_filter_and_ambiguity(http_world, record_property):
    _, engine = http_world
    market = EconomyKernel(engine)
    market.save_market("c", "apple-stall", "square", "Apple Stall")
    market.save_market("c", "apple", "square", "Apple")
    for index in range(24):
        market.save_market("c", f"early-market-{index:02}", "square", f"Early Bazaar {index:02}")

    first = _discover(http_world, MARKET, "first-market-page", record_property, limit=1)
    assert len(first["candidates"]) == 1
    assert all(choice["parameters"].get("market_id") != "open-stall" for choice in first["candidates"])

    filtered = _discover(
        http_world, MARKET, "filter-open-stall", record_property,
        query="shop at Open Stall", limit=1,
    )
    assert filtered["candidates"] == [{
        "label": "Browse Open Stall",
        "capability": MARKET,
        "parameters": {"action": "browse", "market_id": "open-stall"},
    }]
    ambiguous = _discover(
        http_world, MARKET, "ambiguous-market", record_property,
        query="browse Apple Stall", limit=1,
    )
    assert ambiguous["candidates"] == []
    ambiguity, = ambiguous["ambiguous_targets"]
    assert ambiguity["field"] == "market_id"
    assert {choice["id"] for choice in ambiguity["choices"]} == {"apple", "apple-stall"}


def test_crowded_npc_discovery_matches_beyond_snapshot_limit(http_world, record_property):
    _, engine = http_world
    engine.upsert_npc("c", "avery", "Avery", location="square")
    # The shared scene has 22 visible residents. Avery puts the first Zinnia
    # at position 24 and the second at 25 in the ordinary name-ordered scan.
    for npc_id, name in (
        ("zinnia-east", "Zinnia Rose"),
        ("zinnia-west", "Zinnia Rose"),
        ("zora", "Zora Bell"),
    ):
        engine.upsert_npc("c", npc_id, name, location="square")

    dialogue = "npc.dialogue.context"
    late = _discover(
        http_world, dialogue, "filter-late-npc", record_property,
        query="speak with Zora Bell", limit=1,
    )
    assert late["candidates"] == [{
        "label": "Talk with Zora Bell",
        "capability": dialogue,
        "parameters": {"npc_id": "zora", "topic": "general"},
    }]
    duplicate = _discover(
        http_world, dialogue, "duplicate-late-npc", record_property,
        query="talk to Zinnia Rose", limit=1,
    )
    assert duplicate["candidates"] == []
    ambiguity, = duplicate["ambiguous_targets"]
    assert ambiguity["field"] == "npc_id"
    assert {choice["id"] for choice in ambiguity["choices"]} == {"zinnia-east", "zinnia-west"}


def test_private_foreign_missing_and_changed_scene(http_world, record_property):
    client, engine = http_world
    before = engine.get_campaign("c")
    failed = []
    for market_id in ("private-stall", "foreign-stall", "missing-stall"):
        response = _call(
            client, MARKET, {"action": "browse", "market_id": market_id},
            "unavailable-" + market_id,
        )
        assert market_id.encode() not in response.content
        body = _checked_body(response, "unavailable-" + market_id, record_property)
        assert body["status"] == "failed"
        # Each distinct idempotency key changes the turn ID and packet digest.
        body.pop("turn_id")
        packet = body["_narrative_render_packet"]
        for field in ("turn_id", "packet_id", "packet_hash", "digest"):
            packet.pop(field)
        runtime = body["_turn_directives"]["narrative_runtime"]
        for field in ("packet_id", "digest"):
            runtime.pop(field)
        failed.append(body)
    assert failed[0] == failed[1] == failed[2]
    assert failed[0]["action_boundary"]["rejections"][0]["error"]["code"] == (
        "ACTION_REFERENCE_NOT_AVAILABLE"
    )

    market = _discover(http_world, MARKET, "square-market", record_property, limit=1)
    choice, = market["candidates"]
    moves = _discover(http_world, "actor.move", "square-exit", record_property, limit=1)
    assert engine.get_campaign("c") == before
    move, = moves["candidates"]
    assert move["parameters"]["destination"] == "gate"
    moved = _call(
        client, move["capability"], move["parameters"], "move-to-gate",
        expected_revision=market["revision"],
    )
    body = _checked_body(moved, "move_to_gate", record_property)
    assert _authoritative_turn(body)["status"] == "completed"
    assert engine.get_campaign("c")["revision"] > market["revision"]

    stale = _call(
        client, choice["capability"], choice["parameters"], "stale-square-market",
        expected_revision=market["revision"],
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "ACTION_REVISION_CONFLICT"

    refreshed = _discover(http_world, MARKET, "empty-gate-market", record_property, limit=1)
    assert refreshed["actor"]["location"] == "gate"
    assert refreshed["revision"] > market["revision"]
    assert refreshed["candidates"] == []
