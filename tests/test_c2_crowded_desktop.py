"""Follow a named target beyond the first page through the desktop inbox."""
import pytest

from standalone_player import PlayerError, PlayerSession, _binding
from test_action_proposals import _world
from test_commission_delivery import _desktop
from world_engine.action_proposals import propose_actions


def test_search_late_targets_while_keeping_hidden_links_out(tmp_path, monkeypatch):
    engine = _world(tmp_path / "crowd.sqlite3")
    for i in range(26):
        name = f"Arcade {i}"
        engine.upsert_npc("c", f"local-{i}", name, location="square")
        engine.upsert_location("c", f"arcade-{i}", name)
        engine.save_location_link("c", "square", f"arcade-{i}", 1)
    engine.upsert_location("c", "rose", "Rose Hill")
    engine.save_location_link("c", "square", "rose", 2)
    engine.upsert_location("c", "secret", "Hidden Lane")
    engine.save_location_link("c", "square", "secret", 0.5, metadata={"hidden": True})
    engine.upsert_npc("c", "zora", "Zora Bell", location="square")
    engine.upsert_npc("c", "decoy", "Zora Bell", location="square", stats={"hidden": True})
    engine.upsert_npc("c", "remote", "Zora Bell", location="far-harbor")
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert "rose" not in {x["destination_id"] for x in scene["exits"]}
    assert len(scene["exits"]) == 24
    assert not propose_actions(engine, "c", "hero", "go to Hidden Lane",
                               capability_id="actor.move")["candidates"]
    late = propose_actions(engine, "c", "hero", "walk to Rose Hill", capability_id="actor.move")
    assert [o["parameters"]["destination"] for o in late["candidates"]] == ["rose"]
    moves = [item for item in local.suggest("go to Rose Hill") if item["capability"] == "actor.move"]
    assert moves and all(c["parameters"]["destination"] == "rose" and "min" in c["label"] for c in moves)
    assert any(c["parameters"]["pace"] == "walk" for c in moves)
    assert "Zora Bell" not in str(scene["people"])
    bridge = PlayerSession(bridge=True)

    def discover(text):
        before = bridge.get_state()
        params = dict(action="actions", capability_id="npc.dialogue.context", query=text, limit=1)
        pid = bridge.stage_turn(dict(_binding(before), capability="player.discovery.interact",
                                     parameters=params))["proposal_id"]
        assert bridge.get_receipt(pid)["status"] == "pending"
        receipt = local.approve(pid)
        assert receipt == bridge.get_receipt(pid)
        assert receipt["status"] == "completed" and receipt["minutes"] == 0
        assert receipt["revision_after"] == before["expected_revision"]
        assert "decoy" not in str(receipt) and "remote" not in str(receipt)
        return receipt["result"]

    request = "speak with Zora Bell"
    result = discover(request)
    choice, = result["candidates"]
    assert choice["parameters"] == {"npc_id": "zora", "topic": "general"}
    assert choice in local.suggest(request)
    engine.upsert_npc("c", "twin", "Zora Bell", location="square")
    local.resume(scene["save_slot_id"])
    result = discover(request)
    assert not result["candidates"]
    assert {c["id"] for c in result["ambiguous_targets"][0]["choices"]} == {"twin", "zora"}
    with pytest.raises(PlayerError, match="Several targets"):
        local.suggest(request)
    assert not local.pending()
