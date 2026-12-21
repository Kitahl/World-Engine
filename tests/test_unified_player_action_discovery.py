"""Actor-safe action discovery through the ordinary public turn seam."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine
from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel
from world_engine.player_discovery import PlayerDiscoveryError, PlayerDiscoveryKernel
from world_engine.turn_router import TurnRouter


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Unified discovery", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "square", "Town Square")
    engine.upsert_location("c", "gate", "North Gate")
    engine.upsert_location("c", "harbor", "Far Harbor")
    engine.save_location_link("c", "square", "gate", 1)
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    for index in range(20):
        engine.upsert_npc(
            "c", f"local-{index:02}", f"Local Resident {index:02}",
            location="square",
        )
    engine.upsert_npc("c", "merchant", "Public Merchant", location="square")
    engine.upsert_npc("c", "private-merchant", "PRIVATE MERCHANT CANARY", location="square")
    engine.upsert_npc("c", "foreign-merchant", "FOREIGN MERCHANT CANARY", location="harbor")
    engine.save_item_def("c", "ration", "Ration", base_price=2)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c", "open-stall", "square", "Open Stall",
        owner_kind="npc", owner_id="merchant", visibility="public",
    )
    economy.set_market_item("c", "open-stall", "ration")
    economy.save_market(
        "c", "private-stall", "square", "PRIVATE MARKET CANARY",
        owner_kind="npc", owner_id="private-merchant", visibility="private",
    )
    economy.set_market_item("c", "private-stall", "ration")
    economy.save_market(
        "c", "foreign-stall", "harbor", "FOREIGN MARKET CANARY",
        owner_kind="npc", owner_id="foreign-merchant", visibility="public",
    )
    economy.set_market_item("c", "foreign-stall", "ration")
    return engine


def _dump(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return list(db.iterdump())


def _all_calls(proposals: dict) -> list[dict]:
    return proposals["candidates"] + proposals["discovery_actions"]


def test_actions_contract_is_strict_and_bounded() -> None:
    assert validate_action(
        "player.discovery.interact",
        {
            "action": "actions", "query": "browse", 
            "capability_id": "economy.interact", "limit": 16,
        },
    ) == {
        "action": "actions", "query": "browse",
        "capability_id": "economy.interact", "limit": 16,
    }
    for parameters in (
        {"action": "actions", "limit": 0},
        {"action": "actions", "limit": 17},
        {"action": "actions", "query": "x" * 501},
        {"action": "actions", "opaque_token": "not-supported"},
    ):
        with pytest.raises(ActionContractError):
            validate_action("player.discovery.interact", parameters)


def test_actions_are_read_only_actor_safe_and_selector_precedes_limit(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "direct.sqlite3")
    before = _dump(engine)

    result = PlayerDiscoveryKernel(engine).dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={
            "action": "actions",
            "query": "browse Open Stall",
            "capability_id": "economy.interact",
            "limit": 1,
        },
    )

    assert _dump(engine) == before
    assert result["action"] == "actions"
    assert result["completed"] is True
    assert result["advisory"] == {
        "authorization": "unknown",
        "feasibility": "unknown",
        "discovery_is_authorization": False,
    }
    proposals = result["action_proposals"]
    assert proposals["world_time"] == "2020-01-01T08:00:00+00:00"
    assert proposals["revision"] == engine.get_campaign("c")["revision"]
    assert proposals["candidates"] == [{
        "label": "Browse Open Stall",
        "capability": "economy.interact",
        "parameters": {"action": "browse", "market_id": "open-stall"},
    }]
    assert proposals["discovery_actions"] == []
    serialized = json.dumps(result, sort_keys=True)
    assert "PRIVATE MARKET CANARY" not in serialized
    assert "private-stall" not in serialized
    assert "FOREIGN MARKET CANARY" not in serialized
    assert "foreign-stall" not in serialized
    assert "npc.dialogue.context" not in serialized
    assert len(serialized) < 20_000


def test_registry_entries_are_canonical_and_unavailable_selectors_are_uniform(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "registry.sqlite3")
    kernel = PlayerDiscoveryKernel(engine)
    broad = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "actions", "limit": 8},
    )["action_proposals"]
    assert any(
        item["capability"] == "player.crafting.interact"
        and item["parameters"] == {"action": "options"}
        for item in broad["discovery_actions"]
    )
    for call in _all_calls(broad):
        assert validate_action(call["capability"], call["parameters"]) == call["parameters"]

    unknown = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "actions", "capability_id": "unknown.public.action"},
    )["action_proposals"]
    TurnRouter(engine).set_capability_enabled("c", "economy.interact", False)
    disabled = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "actions", "capability_id": "economy.interact"},
    )["action_proposals"]
    assert unknown == disabled
    assert "unknown.public.action" not in repr(unknown)
    assert "economy.interact" not in repr(disabled)

    engine.start_combat(
        "c", "other-fight", "square",
        [{"kind": "npc", "id": "local-00"}, {"kind": "npc", "id": "local-01"}],
    )
    engine.start_combat(
        "c", "fight", "square",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "merchant"}],
    )
    in_combat = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "actions", "capability_id": "combat.next"},
    )["action_proposals"]
    assert in_combat["candidates"] == [{
        "label": "Continue your active combat",
        "capability": "combat.next",
        "parameters": {"combat_id": "fight"},
    }]
    assert "other-fight" not in repr(in_combat)
    assert "local-00" not in repr(in_combat)
    assert "local-01" not in repr(in_combat)

    for payload in (
        {"action": "options"},
        {"action": "search", "_server_execution_key": "blocked-search"},
    ):
        with pytest.raises(PlayerDiscoveryError, match="unavailable"):
            kernel.dispatch(
                "c", actor_kind="character", actor_id="hero", payload=payload,
            )


def test_public_enforce_discovers_and_executes_direct_market_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _world(tmp_path / "http.sqlite3")
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    monkeypatch.setenv(
        "WORLD_ENGINE_API_KEY", "isolated-unified-discovery-key-123456789"
    )
    headers = {
        "Authorization": "Bearer isolated-unified-discovery-key-123456789"
    }
    before = engine.get_campaign("c")
    base = {
        "campaign_id": "c", "actor_kind": "character", "actor_id": "hero",
        "mode": "execute",
    }

    with TestClient(api.app) as client:
        discovered = client.post(
            "/api/turn", headers=headers,
            json={
                **base,
                "idempotency_key": "discover-market",
                "intents": [{
                    "capability": "player.discovery.interact",
                    "parameters": {
                        "action": "actions",
                        "capability_id": "economy.interact",
                        "limit": 1,
                    },
                }],
            },
        )
        assert discovered.status_code == 200, discovered.text
        body = discovered.json()
        authoritative = body["_narrative_render_packet"]["authority"][
            "authoritative_state"
        ]["turn_result"]
        action_result = authoritative["steps"][0]["result"]
        candidate = action_result["action_proposals"]["candidates"][0]
        assert candidate == {
            "label": "Browse Open Stall",
            "capability": "economy.interact",
            "parameters": {"action": "browse", "market_id": "open-stall"},
        }
        assert validate_action(candidate["capability"], candidate["parameters"]) == candidate["parameters"]
        assert len(discovered.text) < 100_000

        browsed = client.post(
            "/api/turn", headers=headers,
            json={
                **base,
                "idempotency_key": "browse-market",
                "intents": [{
                    "capability": candidate["capability"],
                    "parameters": candidate["parameters"],
                }],
            },
        )
        assert browsed.status_code == 200, browsed.text
        browse_turn = browsed.json()["_narrative_render_packet"]["authority"][
            "authoritative_state"
        ]["turn_result"]
        assert browse_turn["steps"][0]["status"] == "completed"

    after = engine.get_campaign("c")
    assert after["world_time"] == before["world_time"]
    assert after["revision"] == before["revision"]
