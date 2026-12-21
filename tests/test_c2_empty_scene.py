"""C2 empty scene checks using the desktop inbox and the public turn route."""

import json

import pytest
from fastapi.testclient import TestClient
from test_action_proposals import _world
from test_c2_http_discovery import _authoritative_turn, _call, _post
from test_commission_delivery import _desktop

import app as api
from standalone_player import PlayerError, PlayerSession, _binding
from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.capability_catalog_delivery import CATALOG_RESPONSE_BUDGET_BYTES

DISCOVERY = "player.discovery.interact"
DIALOGUE = "npc.dialogue.context"
LOOK = {"action": "options"}
EMPTY_PLACE = "north-gate"
PRIVATE_MARKERS = (
    b"remote-empty-canary", b"Remote Empty Canary",
    b"hidden-empty-canary", b"Hidden Empty Canary",
    b"secret-empty-exit", b"Secret Empty Exit",
)
TARGET_PARAMETERS = {"npc_id", "market_id", "combat_id", "object_id", "resource_id"}


@pytest.fixture
def empty_world(tmp_path):
    engine = _world(tmp_path / "empty.sqlite3")
    engine.upsert_npc("c", "remote-empty-canary", "Remote Empty Canary", location="far-harbor")
    engine.upsert_npc("c", "hidden-empty-canary", "Hidden Empty Canary", location="square",
                      stats={"hidden": True})
    engine.upsert_location("c", "secret-empty-exit", "Secret Empty Exit")
    engine.save_location_link("c", EMPTY_PLACE, "secret-empty-exit", 1,
                              metadata={"hidden": True})
    return engine


def _measure(label, payload, record_property):
    if not isinstance(payload, bytes):
        payload = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    record_property(label + "_bytes", len(payload))
    assert all(marker not in payload for marker in PRIVATE_MARKERS)
    return len(payload)


def _proposal(state, choice):
    return {**_binding(state), "capability": choice["capability"],
            "parameters": choice["parameters"]}


def test_empty_scene_desktop_and_stale_named_choice(empty_world, tmp_path, monkeypatch, record_property):
    local, square = _desktop(empty_world, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    mira, = [choice for choice in local.suggest("speak with Mira")
             if choice["capability"] == DIALOGUE]
    stale = _proposal(square, mira)
    move = next(choice for choice in square["options"]
                if choice["capability"] == "actor.move"
                and choice["parameters"]["destination"] == EMPTY_PLACE)
    moved = local.approve(bridge.stage_turn(_proposal(square, move))["proposal_id"])
    assert moved["status"] == "completed"

    scene = bridge.get_state()
    assert scene == local.get_state()
    assert scene["location_id"] == EMPTY_PLACE and scene["people"] == []
    assert {exit["destination_id"] for exit in scene["exits"]} == {"square"}
    assert all(TARGET_PARAMETERS.isdisjoint(choice["parameters"]) for choice in scene["options"])
    assert all(choice["capability"] != DIALOGUE for choice in local.suggest("speak with Mira"))
    with pytest.raises(PlayerError, match="Refresh the scene"):
        bridge.stage_turn(stale)
    assert local.pending() == []

    schema = bridge.get_state(capability="player.interact")
    assert schema == {**scene, "schema_for": "player.interact",
                      "schema": action_input_schema("player.interact")}
    look, = [choice for choice in scene["options"] if choice["capability"] == "player.interact"
             and choice["parameters"] == LOOK]
    pending = bridge.stage_turn(_proposal(scene, look))
    before = empty_world.get_campaign("c")
    assert bridge.get_receipt(pending["proposal_id"])["status"] == "pending"
    receipt = local.approve(pending["proposal_id"])
    assert receipt == bridge.get_receipt(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 0
    assert empty_world.get_campaign("c") == before
    assert bridge.get_state()["expected_revision"] == scene["expected_revision"]
    sizes = [_measure(label, body, record_property) for label, body in (
        ("desktop_previous_scene", square), ("desktop_scene", scene), ("desktop_schema", schema),
        ("desktop_pending", pending), ("desktop_receipt", receipt),
    )]
    record_property("desktop_payload_total_bytes", sum(sizes))


def test_empty_scene_http_discovery_and_next_step(empty_world, monkeypatch, record_property):
    empty_world.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", empty_world)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-c2-empty-scene-key")
    sizes = []

    def read(response, label):
        assert response.status_code == 200, response.text
        size = _measure(label, response.content, record_property)
        sizes.append(size)
        assert size <= CATALOG_RESPONSE_BUDGET_BYTES
        return response.json()

    def step(response, label):
        turn = _authoritative_turn(read(response, label))
        assert turn["status"] == "completed"
        item, = turn["steps"]
        assert item["status"] == "completed"
        return item["result"]

    with TestClient(api.app, headers={"Authorization": "Bearer isolated-c2-empty-scene-key"}) as client:
        catalog = read(_post(client, mode="capabilities", capability_ids=[DISCOVERY]), "http_schema")
        entry, = catalog["capabilities"]
        assert entry["input_schema"] == action_input_schema(DISCOVERY)
        move = {"action": "actions", "capability_id": "actor.move", "limit": 1}
        square = step(_call(client, DISCOVERY, move, "square-exit"), "http_square_exit")
        exit_choice, = square["action_proposals"]["candidates"]
        step(_call(client, exit_choice["capability"], exit_choice["parameters"], "enter-empty-scene"),
             "http_enter_empty")
        before = empty_world.get_campaign("c")

        for label, parameters in (
            ("http_empty_scene", {"action": "actions"}),
            ("http_empty_dialogue", {"action": "actions", "capability_id": DIALOGUE,
                                    "query": "speak with Mira"}),
        ):
            result = step(_call(client, DISCOVERY, parameters, label), label)["action_proposals"]
            assert result["actor"]["location"] == EMPTY_PLACE
            assert result["ambiguous_targets"] == []
            choices = result["candidates"] + result["discovery_actions"]
            for choice in choices:
                assert TARGET_PARAMETERS.isdisjoint(choice["parameters"])
                assert validate_action(choice["capability"], choice["parameters"]) == choice["parameters"]
            if "capability_id" in parameters:
                assert result["candidates"] == []
            else:
                assert any(choice["capability"] == "actor.move"
                           and choice["parameters"]["destination"] == "square" for choice in choices)
                assert any(choice["capability"] == "player.interact"
                           and choice["parameters"] == LOOK for choice in choices)
        step(_call(client, "player.interact", LOOK, "look-empty"), "http_look_receipt")
        assert empty_world.get_campaign("c") == before
    record_property("http_payload_total_bytes", sum(sizes))
