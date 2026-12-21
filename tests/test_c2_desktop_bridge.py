"""C2 workshop parity through the desktop MCP server. Run with pytest -s for wire sizes."""

from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from threading import Timer

import pytest

from standalone_player import _binding
from test_commission_controller_parity import REQUEST, _commission_count
from test_commission_delivery import _desktop
from test_starter_workshop_loop import BUSINESS, generated_workshop as workshop_fixture
from world_engine.action_contracts import action_input_schema
from world_engine.choice_discovery import rank_choices
from world_engine.player_business import PlayerBusinessKernel


generated_workshop = workshop_fixture
ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "plugins/world-engine-desktop/stdio_server.py"


@pytest.mark.skipif(find_spec("mcp") is None, reason="Install requirements-desktop-mcp.txt")
def test_workshop_choice_through_desktop_stdio(generated_workshop, tmp_path, monkeypatch):
    engine, _, _ = generated_workshop
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    revision = scene["expected_revision"]
    provider = PlayerBusinessKernel(engine).options_for_actor(scene["campaign_id"], scene["actor_id"])
    (offer,) = provider["commissions"]
    (choice,) = [c for c in offer["actions"] if c["parameters"]["action"] == "place_commission"]
    assert choice in scene["options"]
    assert choice["label"] == offer["guidance"] and offer["guidance"] in scene["production"]
    assert engine.get_active_save_slot()["revision"] == revision

    # Use the actual server with the test interpreter, bypassing only private venv selection.
    command = [
        sys.executable, "-B", "-c",
        "import runpy, sys; from pathlib import Path; "
        "runpy.run_path(sys.argv[1])['_serve'](Path(sys.argv[1]).parents[2])",
        str(SERVER),
    ]
    sizes = {}
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=tmp_path) as proc:
        def send(label, method, params):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if label:
                message["id"] = len(sizes) + 1
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            proc.stdin.flush()
            if not label:
                return
            # Count the entire JSON-RPC frame, including text, structured content and delimiter.
            raw = proc.stdout.readline()
            sizes[label] = len(raw)
            reply = json.loads(raw)
            assert reply["id"] == message["id"] and "result" in reply, reply
            result = reply["result"]
            assert not result.get("isError"), result
            return result

        def call(label, name, **arguments):
            result = send(label, "tools/call", {"name": name, "arguments": arguments})
            (content,) = result["content"]
            assert content["type"] == "text" and json.loads(content["text"]) == result["structuredContent"]
            return result["structuredContent"]

        timeout = Timer(90, proc.kill)
        timeout.start()
        try:
            send("initialize", "initialize", {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "desktop-parity", "version": "1"},
            })
            send(None, "notifications/initialized", {})
            tools = send("tools/list", "tools/list", {})["tools"]
            assert {t["name"] for t in tools} == {"get_state", "stage_turn", "get_receipt"}
            visible = call("scene", "get_state")
            assert scene == local.get_state() and visible == local.get_state(page_size=8)
            assert visible["selection"]["total"] == len(scene["options"])
            assert visible["options"] == scene["options"][:8]
            ranked = rank_choices(REQUEST, scene["options"])
            assert ranked and ranked[0] == local.suggest(REQUEST)[0] == choice
            selected = ranked[0]
            focused = call("natural", "get_state", query=REQUEST, capability=BUSINESS, page_size=1)
            assert focused["options"] == [choice] and _binding(focused) == _binding(scene)
            assert set(focused["option_details"][0]) >= {
                "target", "prerequisites", "cost", "time", "risk", "next_step"
            }
            wrong = call("quantity", "get_state", query="commission three tools", capability=BUSINESS)
            assert not wrong["options"] and not local.pending()
            first = call("first_page", "get_state", page_size=1)
            assert first["selection"]["total"] == len(scene["options"])
            second = call("second_page", "get_state", page_size=1, offset=first["selection"]["next_offset"])
            assert first["options"] + second["options"] == scene["options"][:2]
            assert len(scene["options"]) > 1 and "Ask" in first["selection"]["next_step"]
            schema = call("schema", "get_state", capability=selected["capability"])
            assert schema == local.get_state(capability=BUSINESS, page_size=8)
            assert schema["schema_for"] == BUSINESS and schema["schema"] == action_input_schema(BUSINESS)
            assert all(c["capability"] == BUSINESS for c in schema["options"])

            proposal = dict(_binding(visible), capability=selected["capability"],
                            parameters=selected["parameters"], player_text=REQUEST)
            staged = call("stage", "stage_turn", **proposal)
            pid = staged["proposal_id"]
            assert local.pending() == [staged] == [{**proposal, "proposal_id": pid, "status": "pending"}]
            assert call("pending", "get_receipt", proposal_id=pid)["status"] == "pending"
            assert engine.get_active_save_slot()["revision"] == revision
            assert _commission_count(engine, scene) == 0

            approved = local.approve(pid)
            receipt = call("receipt", "get_receipt", proposal_id=pid)
            assert receipt == approved and receipt["status"] == "completed"
            assert receipt["result"]["status"] == "ordered"
            assert receipt["result"]["quantity"] == offer["quantity"] == 2
            assert receipt["result"]["destination_id"] == offer["destination_id"]
            assert receipt["revision_before"] == revision < receipt["revision_after"]
            assert _commission_count(engine, scene) == 1
            after = call("after", "get_state")
            assert after == local.get_state(page_size=8) and after["expected_revision"] == receipt["revision_after"]
            proc.stdin.close()
            assert proc.wait(timeout=15) == 0
        finally:
            timeout.cancel()
            if proc.poll() is None:
                proc.kill()
    print("Desktop MCP response bytes", json.dumps(sizes), "total", sum(sizes.values()))
