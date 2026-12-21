"""Check the paired Windows bridge and source controller with a disposable player home."""

import tempfile, subprocess, sys, os, json, zipfile
from pathlib import Path
from contextlib import ExitStack
import hashlib, time, platform, tracemalloc
from contextlib import closing

# Immutable reference pair. A new qualification needs a new explicit pin.
pins = {
    "World_Engine_5_7_Source.zip": "60b01818069c3523b21d3cca2c3b36d9c8a3c5ff860fbdbb8464de2538da523a",
    "World_Engine_5_7_Windows_x64.zip": "c728fd88357610e1c34308117565c0beaefac1906421077a6cc4243e8463b5a7",
}
if __name__ != "__main__" or len(sys.argv) not in (3,4) or not __debug__:
    raise SystemExit("Run without -O: commission_baseline.py ARCHIVE_FOLDER NEW_OUTPUT_FOLDER")
out = Path(sys.argv[2]).resolve()
requests = []
saves = {}
approvals = []
digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
with ExitStack() as stack:
    if len(sys.argv) == 3:
        from checklist_runner import isolated_environment

        bundle = Path(sys.argv[1]).resolve()
        out.mkdir(parents=True, exist_ok=False)
        with tempfile.TemporaryDirectory(prefix="we226-") as directory:
            for filename, pin in pins.items():
                path = bundle / filename
                if digest(path) != pin:
                    raise SystemExit(f"Unexpected archive {filename}")
                with zipfile.ZipFile(path) as z:
                    z.extractall(directory)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).resolve()),
                    str(bundle),
                    str(out),
                    directory,
                ],
                check=True,
                timeout=480,
                env=isolated_environment(Path(directory)),
            )
        sys.exit(0)
    if len(sys.argv) != 4 or not Path(sys.argv[3]).name.startswith("we226-"):
        raise SystemExit("Expected archive folder and a fresh output directory")
    temp = Path(sys.argv[3])
    game = temp / "World Engine 5.7 Source"
    bridge = (
        temp / "World Engine 5.7/plugins/world-engine-desktop/WorldEngineBridge.exe"
    )
    assert game.is_dir() and bridge.is_file()
    home = temp / "profile"
    home.mkdir()
    os.chdir(game)
    sys.path.insert(0, str(game))
    os.environ.update(
        WORLD_ENGINE_PLAYER_HOME=str(home),
        WORLD_ENGINE_DATA_DIR=str(home),
        WORLD_ENGINE_DB=str(home / "campaigns.sqlite3"),
    )
    from standalone_player import PlayerSession, _binding

    p = PlayerSession()
    assert not p.list_saves()
    setup = dict(
        seed="starter-workshop-receipt",
        namespace="workshop",
        enable_starter_business_offer=True,
        spatial_brief=dict(
            starting_terrain="forest",
            starting_climate="temperate",
            relationship_scale="nearby",
        ),
        config=dict(
            location_count=3,
            faction_count=2,
            npcs_per_faction=2,
            resource_count=6,
            quest_count=1,
        ),
    )

    def snapshot(name):
        import sqlite3

        target = out / (name + ".sqlite3")
        with p.start().engine._db() as source, closing(sqlite3.connect(target)) as dest:
            source.backup(dest)
            assert dest.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        saves[name] = {"sha256": digest(target), "bytes": target.stat().st_size}

    start = time.perf_counter()
    a = p.new_game("Workshop witness", "A busy port", "Mira", "Courier", setup=setup)
    startup = time.perf_counter() - start
    snapshot("opening")
    bus = "player.business.interact"
    offer = next(
        o for o in a["options"] if o["parameters"].get("action") == "place_commission"
    )
    print(ascii(offer["label"]), flush=True)
    assert offer in p.suggest("Can I commission two tools and have them delivered?")
    proc = stack.enter_context(
        subprocess.Popen(
            [str(bridge)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=False,
        )
    )
    stack.callback(proc.stdin.close)
    ids = iter(range(100))

    def send(method, params, notify=False):
        i = next(ids)
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            msg["id"] = i
        start = time.perf_counter()
        proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        proc.stdin.flush()
        if notify:
            return
        line = proc.stdout.readline()
        elapsed = time.perf_counter() - start
        reply = json.loads(line)
        assert reply["id"] == i and "result" in reply, reply
        result = reply["result"]
        assert not result.get("isError"), result
        data = result.get("structuredContent", result)
        requests.append(
            dict(
                operation=params.get("name", method),
                schema=params.get("arguments", {}).get("capability"),
                ms=round(1000 * elapsed, 3),
                wire_bytes=len(line),
                structured_bytes=len(
                    json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(
                        "utf8"
                    )
                ),
            )
        )
        return data

    send(
        "initialize",
        dict(
            protocolVersion="2025-06-18",
            capabilities={},
            clientInfo=dict(name="commission-check", version="1"),
        ),
    )
    send("notifications/initialized", {}, True)

    def call(name, **args):
        return send("tools/call", dict(name=name, arguments=args))

    opening = call("get_state")
    reference = call("get_state", capability=bus)
    assert reference["options"] == opening["options"] == a["options"]
    tracemalloc.start()
    try:
        repeat = p.get_state(capability=bus)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert repeat["options"] == reference["options"] and repeat["schema_for"] == bus

    def step(cap, **params):
        state = call("get_state", capability=cap)
        assert (
            state["schema_for"] == cap and state["options"] == p.get_state()["options"]
        )
        if cap == bus:
            assert params["action"] in json.dumps(state["schema"])
        if cap == "economy.interact":
            assert params["action"] in json.dumps(state["schema"])
            opt = {"parameters": params}
        else:
            opt = next(
                o
                for o in state["options"]
                if o["capability"] == cap
                and all(o["parameters"].get(k) == v for k, v in params.items())
            )
        pid = call(
            "stage_turn",
            **_binding(state),
            capability=cap,
            parameters=opt["parameters"],
        )["proposal_id"]
        assert call("get_receipt", proposal_id=pid)["status"] == "pending"
        start = time.perf_counter()
        receipt = p.approve(pid)
        approvals.append(
            {
                "action": params.get("action", cap),
                "ms": round(1000 * (time.perf_counter() - start), 3),
            }
        )
        assert receipt["status"] == "completed", receipt
        assert call("get_receipt", proposal_id=pid) == receipt == p.approve(pid)
        print(ascii(receipt["summary"]), flush=True)
        return receipt["result"]

    order = step(bus, action="place_commission")
    trade = "economy.interact"
    sale = next(
        o["parameters"]
        for o in a["options"]
        if o["capability"] == trade
        and o["parameters"].get("action") == "buy"
        and o["parameters"]["item_id"].endswith("__item_ore")
    )
    entry = {k: sale[k] for k in ("market_id", "item_id")}
    first = step(trade, action="quote", **entry)
    print("Opening", ascii(first), flush=True)
    step(trade, action="buy", qty=first["stock"], **entry)

    def can_prepare(state):
        return any(
            o["parameters"].get("action") == "prepare_commission"
            for o in state["options"]
        )

    before = call("get_state")
    assert not can_prepare(before)
    print("After buying ore", ascii(before["production"]), flush=True)
    step("world.advance", minutes=60)
    pending = call("get_state")
    assert not can_prepare(pending)
    print("After wholesale decision", ascii(pending["production"]), flush=True)
    assert "in transit" in str(pending["production"])
    snapshot("inbound")
    p.resume(a["save_slot_id"])
    assert not can_prepare(call("get_state"))
    for _ in range(8):
        if can_prepare(call("get_state")):
            break
        step("world.advance", minutes=60)
    assert can_prepare(call("get_state"))
    for key in ["prepare", "finish", "dispatch"]:
        stage = step(bus, action=key + "_commission")
        assert stage["order_id"] == order["order_id"]
    step("actor.move", destination=order["destination_id"], pace="walk")
    print("After travel", ascii(p.get_state().get("production")), flush=True)
    for hour in range(5):
        if any(
            o["parameters"].get("action") == "collect_commission"
            for o in p.get_state()["options"]
        ):
            break
        step("world.advance", minutes=60)
    final = step(bus, action="collect_commission")
    assert (
        final["status"] == "collected"
        and final["paid_gp"] == 8
        and final["order_id"] == order["order_id"]
    )
    snapshot("collected")
    proc.stdin.close()
    assert proc.wait(timeout=15) == 0
    report = dict(
        archives=pins,
        setup=setup,
        python=platform.python_version(),
        platform=platform.platform(),
        workload_sha256=digest(Path(__file__)),
        startup_ms=round(1000 * startup, 3),
        controller_state_python_peak_bytes=peak,
        saves=saves,
        requests=requests,
        approvals=approvals,
        paid_gp=final["paid_gp"],
        status=final["status"],
    )
    (out / "measurements.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(
        "PASS same order, eight GP paid, two tools collected via extracted bridge and source controller"
    )
