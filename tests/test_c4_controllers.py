"""The game window, the proposal matcher and public turns use one set of choices."""
import pytest
from fastapi.testclient import TestClient

import app as api
from test_c4_player import player, _start, _behaviors, _decisions, WILDERNESS
from test_spatial_setup_recovery import profile
from world_engine.action_proposals import propose_actions
from world_engine.creature_setup import PRESETS


@pytest.mark.parametrize("species", list(PRESETS))
def test_every_preset_uses_public_choices_and_costs(profile, player, species, monkeypatch):
    scene = _start(player, species)
    cid, aid = scene["campaign_id"], scene["actor_id"]
    params = _behaviors(scene)["forage"]["parameters"]
    assert scene["capabilities"] == [WILDERNESS, "world.advance"]
    assert player.suggest("Forage and eat")[0]["parameters"] == params
    assert not propose_actions(profile, cid, aid, capability_id="economy.interact")["candidates"]
    assert propose_actions(profile, cid, aid, limit=16)["candidates"] == scene["options"]
    assert not scene["balances"]
    key = "local-c4-controller-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"

        def call(mode, label, parameters=None):
            request = dict(mode=mode, campaign_id=cid, actor_kind="character", actor_id=aid,
                           expected_revision=scene["expected_revision"], idempotency_key=label)
            if parameters:
                request["intents"] = [{"capability": WILDERNESS, "parameters": parameters}]
            response = client.post("/api/turn", json=request)
            assert response.status_code == 200, response.text[:500]
            return response.json()

        ready = client.post("/api/turn", json={"mode": "resume", "save_slot_id": scene["save_slot_id"]})
        assert ready.status_code == 200, ready.text[:300]
        first = ready.json()["next_request"]
        assert first["intents"] == [{"capability": WILDERNESS, "parameters": {"action": "options"}}]
        read = client.post("/api/turn", json=first)
        assert read.status_code == 200 and read.json().get("completed_intents"), read.text[:450]
        context = call("context_only", "read")
        assert context["creature"] == scene["creature"]
        assert context["options"] == scene["options"]
        assert "context_packet" not in context and "render_packet" not in context
        for mode in ("plan", "execute"):
            denied = call(mode, "deny_" + mode, {"action": "observe"})
            assert denied["action_boundary"]["rejections"] or denied.get("failed_intents")
            assert denied["revision"] == scene["expected_revision"]
            assert denied["world_time"] == scene["world_time"]
        plan = call("plan", "consider", params)
        assert not plan["action_boundary"]["rejections"]
        assert plan["creature"] == scene["creature"] and not _decisions(profile, scene)
        result = call("execute", "feed", params)
        assert result["completed_intents"] and not result["failed_intents"]
        assert result["creature"]["age_hours"] == scene["creature"]["age_hours"] + 1
        replay = call("execute", "feed", params)
        assert replay["idempotent_replay"] and replay["world_time"] == result["world_time"]
        assert len(_decisions(profile, scene)) == 1
