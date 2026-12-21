"""C2 resource exhaustion through the public HTTP player contract."""

from fastapi.testclient import TestClient
from test_player_wilderness import _engine, _inventory, _node_qty

import app as api


def test_public_wilderness_choice_refreshes_after_exhaustion(
    tmp_path, monkeypatch, record_property,
):
    engine = _engine(tmp_path)
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    api_key = "isolated-c2-exhaustion-key-123456789"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", api_key)
    headers = {"Authorization": f"Bearer {api_key}"}

    with TestClient(api.app) as client:
        def wilderness(label, parameters, *, key=None):
            response = client.post("/api/turn", headers=headers, json={
                "campaign_id": "c",
                "actor_kind": "character",
                "actor_id": "hero",
                "mode": "execute",
                "idempotency_key": key or f"c2-wilderness-{label}",
                "intents": [{
                    "capability": "player.wilderness.interact",
                    "parameters": parameters,
                }],
            })
            assert response.status_code == 200, response.text
            size = len(response.content)
            record_property(f"{label}_response_bytes", size)
            print(f"C2 wilderness {label} response: {size} bytes")
            turn = response.json()["_narrative_render_packet"]["authority"][
                "authoritative_state"
            ]["turn_result"]
            [step] = turn["steps"]
            return step

        options = wilderness("options", {"action": "options"})
        assert options["status"] == "completed"
        [target] = options["result"]["targets"]
        assert (target["name"], target["available_qty"]) == ("Berries", 3.0)
        assert options["result"]["forage_duration_minutes"] == 60

        observed = wilderness("observe", {"action": "observe"})
        assert observed["status"] == "completed"
        [discovery] = observed["result"]["discoveries"]
        assert discovery["target_id"] == target["target_id"]
        assert "forage" in discovery["methods"]
        choice = {
            "action": "forage",
            "discovery_id": discovery["discovery_id"],
            "qty": discovery["available_qty"],
        }
        assert _inventory(engine) == 0

        harvested = wilderness("harvest", choice)
        assert harvested["status"] == "completed"
        outcome = harvested["result"]
        assert (outcome["qty"], outcome["remaining_qty"], outcome["duration_minutes"]) == (
            3.0, 0.0, 60,
        )
        assert (_node_qty(engine), _inventory(engine)) == (0.0, 3.0)
        after_harvest = engine.get_campaign("c")
        assert after_harvest["world_time"] == "2026-01-01T01:00:00+00:00"

        replay = wilderness("replay", choice, key="c2-wilderness-harvest")
        assert replay["status"] == "completed"
        assert replay["result"] == outcome

        # A fresh key reaches the current provider state after the earlier harvest.
        stale = wilderness("stale", choice)
        assert stale["status"] == "failed"
        error_code = stale["error"]["code"]
        assert error_code == "WILDERNESS_STOCK_UNAVAILABLE"
        assert stale["error"]["recovery"]["action"] == "refresh_authorized_state_and_replan"
        record_property("stale_error_code", error_code)
        print(f"C2 wilderness stale choice error: {error_code}")

        refreshed = wilderness("refresh", {"action": "options"})
        assert refreshed["status"] == "completed"
        assert refreshed["result"]["targets"] == []

        assert (_node_qty(engine), _inventory(engine)) == (0.0, 3.0)
        assert engine.get_campaign("c") == after_harvest
