"""Reject outdated desktop requests using only test-owned disposable captures.

Use captures produced by tests/desktop_capture.py. A competing writer commits a
revision after staging. Never open an installed player profile or submit a live turn.
"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import hashlib
import json
import os
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_desktop_cases as cases
from run_turn_controls import fingerprint


def check(case):
    import app
    import standalone_player as local
    from c1_turn_probe import _state
    from world_engine import WorldEngine

    source, campaign, actor, test, row = case
    original, opener = app.engine, local._open_engine
    result = dict(operation=row["operation"], test="tests/" + test.rsplit("tests/", 1)[-1])
    try:
        with tempfile.TemporaryDirectory() as home:
            os.environ["WORLD_ENGINE_PLAYER_HOME"] = home
            db_file = Path(home) / "campaigns.sqlite3"
            packed = Path(source).read_bytes()
            result["capture_sha256"] = cases.capture_digest(case, packed)
            db_file.write_bytes(zlib.decompress(packed))
            app.engine = engine = WorldEngine(db_file)
            local._open_engine = lambda _: app
            slot = engine.get_active_save_slot()
            if not slot:
                with engine._db() as db:
                    existing = db.execute("SELECT slot_id,status,active_character_id FROM save_slots "
                                          "WHERE campaign_id=?", (campaign,)).fetchone()
                if existing:
                    if existing["status"] != "active" or existing["active_character_id"] != actor:
                        return dict(result, status="inactive")
                    slot = engine.select_save_slot(existing["slot_id"])
                else:
                    slot = engine.ensure_save_slot_for_campaign(campaign, active_character_id=actor, activate=True)
            if slot["campaign_id"] != campaign or (slot["active_character"] or {}).get("id") != actor:
                return dict(result, status="wrong_actor")
            player = local.PlayerSession()
            scene = player.resume(slot["slot_id"])
            bridge = local.PlayerSession(bridge=True)
            options = [o for o in scene["options"] if o["capability"] == row["capability"]
                       and cases.operation_id(o["capability"], o["parameters"]) == row["operation"]]
            if not options:
                return dict(result, status="no_offer")
            choice = next((o for o in options if o["parameters"] == row["parameters"]), options[0])
            proposal = dict(local._binding(scene), capability=row["capability"], parameters=choice["parameters"])
            pid = bridge.stage_turn(proposal)["proposal_id"]
            with engine._write_db() as db:
                revision = engine._next_revision(db, campaign)
            if revision != proposal["expected_revision"] + 1:
                return dict(result, status="revision_setup")
            before = _state(engine)
            try:
                player.approve(pid)
            except local.PlayerError as exc:
                if "active save changed" not in str(exc):
                    return dict(result, status="different_refusal")
            else:
                return dict(result, status="approval_returned")
            if _state(engine) != before:
                return dict(result, status="changed_during_refusal")
            fresh = player.refresh()
            if (fresh["session"] == scene["session"] or fresh["expected_revision"] != revision
                    or bridge.get_receipt(pid)["status"] != "stale" or player.pending()):
                return dict(result, status="failed_refresh")
            try:
                bridge.stage_turn(proposal)
            except local.PlayerError as exc:
                if "another session or revision" not in str(exc):
                    return dict(result, status="different_restage_error")
            else:
                return dict(result, status="old_binding_accepted")
            if _state(engine) != before:
                return dict(result, status="changed_during_refresh")
            return dict(result, status="refused_and_refreshed")
    finally:
        app.engine, local._open_engine = original, opener


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("captures", type=Path, nargs="+")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--operation", action="append")
    parser.add_argument("--trace", type=Path, default=ROOT / "docs/desktop_operation_trace_226.json")
    args = parser.parse_args()
    trace = args.trace
    def inputs():
        return [fingerprint(), hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                hashlib.sha256(trace.read_bytes()).hexdigest()]
    start = inputs()
    tests = json.loads(trace.read_text(encoding="utf-8"))["observations"]
    selected = set(args.operation or tests)
    chosen = {}
    for directory in args.captures:
        for op, group in cases.samples(directory).items():
            if op in selected:
                for item in group:
                    if (item[3].endswith(tests[op]["test"])
                            and (not tests[op].get("capture_sha256")
                                 or tests[op]["capture_sha256"] == cases.capture_digest(item))):
                        chosen.setdefault(op, item)
    with tempfile.TemporaryDirectory() as root, args.output.open("x", encoding="utf-8") as stream:
        with ProcessPoolExecutor(args.workers, initializer=cases.initialize, initargs=(root,)) as pool:
            passed = set()
            for result in pool.map(check, [chosen[k] for k in sorted(chosen)]):
                print(json.dumps(result), file=stream, flush=True)
                if result["status"] == "refused_and_refreshed":
                    passed.add(result["operation"])
        if start != inputs():
            raise SystemExit("Source changed during the revision check")
        print(json.dumps(dict(source_sha256=start[0], probe_sha256=start[1], trace_sha256=start[2],
                              unresolved=sorted(selected - passed))), file=stream)
    print(f"{len(passed)} of {len(selected)} refused, refreshed and rejected restaging")
    return int(passed != selected)


if __name__ == "__main__":
    raise SystemExit(run())
