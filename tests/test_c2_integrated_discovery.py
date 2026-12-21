"""Compare native discovery with the published menu and the real stdio fallback."""

from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from threading import Timer

import pytest

from standalone_player import PlayerError, PlayerSession, _binding
from test_action_proposals import _world
from test_commission_delivery import _desktop


DIALOGUE = "npc.dialogue.context"
DISCOVERY = "player.discovery.interact"
SERVER = Path(__file__).resolve().parents[1] / "plugins/world-engine-desktop/stdio_server.py"


def test_market_noun_keeps_both_choices_without_dropping_numbers():
    from world_engine.choice_discovery import rank_choices
    choices = [dict(label="Browse " + name, capability="economy.interact",
                    parameters={"action": "browse", "market_id": str(i)})
               for i, name in enumerate(("Apple", "Apple Stall", "Apple Stall 2"))]
    assert rank_choices("browse Apple Stall", choices[:2]) == [choices[1], choices[0]]
    assert rank_choices("browse Apple Stall 2", choices) == [choices[2]]
    assert rank_choices("browse Apple Stall 3", choices) == []
    assert rank_choices("browse Apple at the harbor", choices) == []


def test_named_published_choices_keep_numbers_and_do_not_substitute_synonyms(tmp_path, monkeypatch):
    engine = _world(tmp_path / "names.sqlite3")
    for identifier, name in (("second", "Merchant 2"), ("third", "Vendor 2"), ("twin", "Mira")):
        engine.upsert_npc("c", identifier, name, location="square")
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)

    request = "Could we have a word with Merchant 2?"
    page = bridge.get_state(capability=DIALOGUE, query=request)
    choice, = page["options"]
    assert local.suggest(request) == [choice]
    assert choice["parameters"] == {"npc_id": "second", "topic": "general"}
    assert page["selection"]["discovery_capability"] == DIALOGUE
    for bad in ("talk to Merchant 3", "talk to Shopkeeper 2", "talk to Merchant 2 near the gate",
                "never talk to Merchant 2"):
        assert bridge.get_state(capability=DIALOGUE, query=bad)["options"] == []
        assert local.suggest(bad) == []

    for offset, actor in enumerate(("guide", "twin")):
        page = bridge.get_state(capability=DIALOGUE, query="chat with Mira", page_size=1, offset=offset)
        assert page["selection"]["total"] == 2 and "Ask" in page["selection"]["next_step"]
        assert page["options"][0]["parameters"]["npc_id"] == actor
    with pytest.raises(PlayerError, match="Several targets"):
        local.suggest("chat with Mira")
    assert not local.pending() and local.get_state() == scene


@pytest.mark.skipif(find_spec("mcp") is None, reason="Install requirements-desktop-mcp.txt")
def test_stdio_search_for_late_target_preserves_approval_boundary(tmp_path, monkeypatch):
    engine = _world(tmp_path / "crowd.sqlite3")
    for i in range(25):
        engine.upsert_npc("c", f"person-{i}", f"Arcade {i}", location="square")
    engine.upsert_npc("c", "late", "Zora 2", location="square")
    engine.upsert_npc("c", "hidden", "Zora 2", location="square", stats={"hidden": True})
    engine.upsert_npc("c", "remote", "Zora 2", location="far-harbor")
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert not any(c["parameters"].get("npc_id") == "late" for c in scene["options"]
                   if c["capability"] == DIALOGUE)
    request = "Could we have a word with Zora 2 about the weather"
    native, = local.suggest(request)
    assert native["parameters"] == {"npc_id": "late", "topic": "the weather"}
    partial, = local.suggest("talk to Zora")
    assert partial["parameters"] == {"npc_id": "late", "topic": "general"}
    assert not local.pending() and local.get_state() == scene

    command = [sys.executable, "-B", "-c",
               "import runpy, sys; from pathlib import Path; "
               "runpy.run_path(sys.argv[1])['_serve'](Path(sys.argv[1]).parents[2])", str(SERVER)]
    wire_bytes = []
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=tmp_path) as proc:
        request_id = 0

        def send(method, params, *, notification=False):
            nonlocal request_id
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if not notification:
                request_id += 1
                message["id"] = request_id
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            proc.stdin.flush()
            if not notification:
                frame = proc.stdout.readline()
                wire_bytes.append(len(frame))
                reply = json.loads(frame)
                assert reply["id"] == request_id and "result" in reply, reply
                return reply["result"]

        def call(name, **arguments):
            result = send("tools/call", {"name": name, "arguments": arguments})
            assert not result.get("isError"), result
            return result["structuredContent"]

        timer = Timer(60, proc.kill)
        timer.start()
        try:
            send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "crowded-discovery", "version": "1"}})
            send("notifications/initialized", {}, notification=True)
            page = call("get_state", query=request, capability=DIALOGUE, page_size=1)
            assert page["options"] == [] and page["selection"]["scope"] == "published_choices"
            target = page["selection"]["discovery_capability"]
            assert target == DIALOGUE

            def discover(query):
                before = call("get_state", capability=DISCOVERY, page_size=1)
                pending = call("stage_turn", **_binding(before), capability=DISCOVERY, parameters={
                    "action": "actions", "capability_id": target, "query": query, "limit": 1,
                })
                pid = pending["proposal_id"]
                assert call("get_receipt", proposal_id=pid)["status"] == "pending"
                assert engine.get_active_save_slot()["revision"] == before["expected_revision"]
                receipt = local.approve(pid)
                assert receipt == call("get_receipt", proposal_id=pid)
                assert receipt["status"] == "completed" and receipt["minutes"] == 0
                assert receipt["revision_after"] == before["expected_revision"]
                return receipt["result"]

            result = discover(request)
            candidate, = result["candidates"]
            assert candidate["parameters"] == native["parameters"]
            assert not result["ambiguous_targets"] and "hidden" not in json.dumps(result)
            assert "remote" not in json.dumps(result)

            engine.upsert_npc("c", "twin", "Zora 2", location="square")
            local.resume(scene["save_slot_id"])
            ambiguous = discover("talk to Zora 2")
            assert ambiguous["candidates"] == []
            group, = ambiguous["ambiguous_targets"]
            assert {item["id"] for item in group["choices"]} == {"twin", "late"}
            assert not local.pending()
        finally:
            timer.cancel()
            proc.stdin.close()
    print(f"Crowded discovery: {len(wire_bytes)} frames, {sum(wire_bytes)} bytes, "
          f"largest {max(wire_bytes)} bytes")
