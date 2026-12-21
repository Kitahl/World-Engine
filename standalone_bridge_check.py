"""Exercise all three MCP tools over pipes in a disposable profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def check(command, state, proposal, *, verify_pending=None, approve=None, switch=None):
    requests = [
        ("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                        "clientInfo":{"name":"isolated-player-check","version":"1"}}),
        ("notifications/initialized", {}),
        ("tools/list", {}),
        ("tools/call", {"name":"get_state", "arguments":{"capability":"actor.move"}}),
        ("tools/call", {"name":"stage_turn", "arguments":proposal}),
    ]
    def send(process, method, params, i, *, disabled=False):
        message = dict(jsonrpc="2.0", method=method, params=params)
        if i is not None:
            message["id"] = i
        process.stdin.write(json.dumps(message)+"\n")
        process.stdin.flush()
        if i is None:
            return
        reply = json.loads(process.stdout.readline())
        assert reply["id"] == i and "result" in reply, reply
        result = reply["result"]
        if disabled:
            assert result.get("isError") and "ChatGPT access is off" in str(result), result
            return
        assert not result.get("isError"), result
        return result.get("structuredContent", result)
    with subprocess.Popen(command, stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          text=True,encoding="utf-8") as proc:
        try:
            answers = [send(proc,m,p,None if i==1 else i) for i,(m,p) in enumerate(requests)]
            assert {t["name"] for t in answers[2]["tools"]} == {"get_state","stage_turn","get_receipt"}
            assert answers[3]["session"] == state["session"] and answers[3]["schema"]
            pid = answers[4]["proposal_id"]
            receipt = send(proc,"tools/call",{"name":"get_receipt","arguments":{"proposal_id":pid}},5)
            assert receipt["status"]=="pending" and receipt["proposal_id"]==pid
            if approve is not None:
                verify_pending(pid)
                original = approve(pid)
                assert original["status"]=="completed", original
                settled = send(proc,"tools/call",{"name":"get_receipt","arguments":{"proposal_id":pid}},6)
                assert settled == original == approve(pid)
                after = send(proc,"tools/call",{"name":"get_state","arguments":{}},7)
                assert after["expected_revision"] == original["revision_after"] > state["expected_revision"]
                assert after["location_id"] == proposal["parameters"]["destination"]
                print("PASS post-approval receipt, repeat approval and destination via MCP",flush=True)
                if switch:
                    switch(False)
                    try:
                        for i, (name, arguments) in enumerate((
                            ("get_state", {}),
                            ("stage_turn", proposal),
                            ("get_receipt", {"proposal_id": pid}),
                        ), 8):
                            send(proc, "tools/call", {"name": name, "arguments": arguments}, i, disabled=True)
                    finally:
                        switch(True)
                    assert send(proc, "tools/call", {"name":"get_state", "arguments":{}}, 11) == after
                    print("PASS access off blocks all three tools, same bridge resumes", flush=True)
            proc.stdin.close()
            assert proc.wait(timeout=15)==0
        finally:
            if proc.poll() is None:
                proc.kill()
    print("PASS bridge discovery, player state + schema, stage, receipt",flush=True)
    return pid


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="we57-pipes-") as root:
        os.environ["WORLD_ENGINE_PLAYER_HOME"] = root
        from standalone_player import PlayerSession
        p = PlayerSession()
        state = dict(session="disposable",campaign_id="test",actor_id="scout",expected_revision=1,
                     expected_catalog_hash="test",save_slot_id="test",capabilities=["actor.move"])
        with p._connection(write=True,create=True) as db:
            db.execute("CREATE TABLE scene(id INTEGER PRIMARY KEY,body TEXT)")
            db.execute("INSERT INTO scene VALUES(1,?)",(json.dumps(state),))
            db.execute("CREATE TABLE proposals(id TEXT PRIMARY KEY,slot TEXT,actor TEXT,body TEXT,status TEXT,receipt TEXT)")
        from standalone_player import _binding
        check([str(Path(sys.argv[1]).resolve())],state,dict(_binding(state),capability="actor.move",parameters={"destination":"dock"}))
