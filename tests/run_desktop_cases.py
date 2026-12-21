"""Replay isolated public scenarios through a real local inbox and PlayerSession.

Each pre-turn state is a separate disposable profile. Never inject recorded
parameters into a menu or classify schema-only access as published discovery.
"""
import argparse
import hashlib
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.checklist_runner import isolated_environment
from scripts.action_witness import operation_id


def samples(folder):
    cases = {}
    for manifest in sorted(folder.glob("*/samples.jsonl")):
        for line in manifest.read_text(encoding="utf-8").splitlines():
            data = json.loads(line)
            file = (manifest.parent / data["file"]).resolve()
            if not file.is_relative_to(folder.resolve()) or file.suffix != ".dbz":
                raise ValueError("Invalid sample file")
            for row in data["rows"]:
                cases.setdefault(row["operation"], []).append((
                    str(file), data["campaign"], data["actor"], data["test"], row))
    return cases


def capture_digest(case, packed=None):
    """Bind the test DB and exact sampled input without publishing player identifiers."""
    file, cid, aid, _, row = case
    digest = hashlib.sha256(Path(file).read_bytes() if packed is None else packed)
    digest.update(json.dumps([cid, aid, row], sort_keys=True, separators=(",", ":")).encode())
    return digest.hexdigest()


def run_one(case):
    file, cid, aid, test, row = case
    op, cap = row["operation"], row["capability"]
    result = dict(operation=op, test=test, stage="opening")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The controller imports app once per process. Its initial database
        # stays inside this worker's isolated root, separate from the copies.
        import app
        from world_engine import WorldEngine
        import standalone_player as local
        from standalone_presentation import receipt_text
        from world_engine.action_contracts import validate_action
        from world_engine.turn_router import TurnRouter
        os.environ["WORLD_ENGINE_PLAYER_HOME"] = tmp
        target = root / "campaigns.sqlite3"
        packed = Path(file).read_bytes()
        result["capture_sha256"] = capture_digest(case, packed)
        target.write_bytes(zlib.decompress(packed))
        original, opener = app.engine, local._open_engine
        try:
            app.engine = engine = WorldEngine(target)
            local._open_engine = lambda _: app
            slot = engine.get_active_save_slot()
            if not slot:
                with engine._db() as db:
                    existing = db.execute("SELECT slot_id,status,active_character_id FROM save_slots WHERE campaign_id=?",
                                          (cid,)).fetchone()
                if existing:
                    if existing["status"] != "active" or existing["active_character_id"] != aid:
                        return dict(result, stage="inactive_slot")
                    slot = engine.select_save_slot(existing["slot_id"])
                    result["selected_existing_slot"] = True
                else:
                    slot = engine.ensure_save_slot_for_campaign(cid, active_character_id=aid, activate=True)
                    result["attached_legacy_slot"] = True
            if slot["campaign_id"] != cid or (slot["active_character"] or {}).get("id") != aid:
                return dict(result, stage="different_actor")
            player = local.PlayerSession()
            scene = player.resume(slot["slot_id"])
            bridge = local.PlayerSession(bridge=True)
            matches = [o for o in scene["options"] if o["capability"] == cap
                       and operation_id(cap, o["parameters"]) == op]
            result["published"] = bool(matches)
            result["exact_parameters"] = any(o["parameters"] == row["parameters"] for o in matches)
            choice = next((o for o in matches if o["parameters"] == row["parameters"]), None)
            if choice is None and matches:
                choice = matches[0]
            if choice:
                result["stage"] = "bridge_search"
                search = bridge.get_state(cap, query=choice["label"], page_size=16)
                result["searchable"] = choice in search["options"]
                if result["searchable"] and not all(search["option_details"][search["options"].index(choice)].values()):
                    return dict(result, stage="missing_review")
            else:
                # Separately exercise the documented typed proposal path.
                result["stage"] = "schema"
                schema = bridge.get_state(cap, page_size=1)
                if not schema.get("schema") or schema.get("schema_for") != cap:
                    return result
                choice = dict(capability=cap, parameters=validate_action(cap, row["parameters"]))
            result["stage"] = "staging"
            initial = engine.get_campaign(cid)
            pending = bridge.stage_turn(dict(local._binding(scene), capability=cap,
                                             parameters=choice["parameters"]))
            if initial != engine.get_campaign(cid) or pending["status"] != "pending":
                return dict(result, stage="stage_changed_save")
            result["stage"] = "approval"
            receipt = player.approve(pending["proposal_id"])
            if receipt["status"] != "completed":
                return dict(result, stage=receipt["status"])
            result["stage"] = "receipt"
            record = TurnRouter(engine)._turn_record(cid, receipt["turn_id"])["result"]
            step, = record["steps"]
            entry, = record["capability_plan"]
            if (not record["public_boundary_enforced"] or record.get("idempotent_replay")
                    or step["status"] != "completed" or step["capability_id"] != cap
                    or operation_id(cap, entry["parameters"]) != op
                    or not receipt_text(receipt)):
                return result
            after = engine.get_campaign(cid)
            if op in {"player.social.interact:continue_successor", "player.social.interact:retire"}:
                successor = choice["parameters"].get("successor_id")
                if not successor or successor == aid or bridge.get_state()["actor_id"] != successor:
                    return dict(result, stage="successor_mismatch")
                # The new character cannot read or approve the old character's
                # private proposal. The approving character saw its receipt once.
                for call in (bridge.get_receipt, player.approve):
                    try:
                        call(pending["proposal_id"])
                    except local.PlayerError as exc:
                        if "unavailable for this player" not in str(exc):
                            raise
                    else:
                        return dict(result, stage="cross_actor_access")
                if engine.get_campaign(cid) != after or record.get("actor_id", aid) != aid:
                    return dict(result, stage="replay_mismatch")
                return dict(result, stage="completed", private_after_handoff=True)
            if (record.get("actor_id", aid) != aid or bridge.get_receipt(pending["proposal_id"]) != receipt
                    or player.approve(pending["proposal_id"]) != receipt or engine.get_campaign(cid) != after):
                return dict(result, stage="replay_mismatch")
            return dict(result, stage="completed")
        except Exception as exc:
            import traceback
            last = traceback.extract_tb(exc.__traceback__)[-1]
            return dict(result, error=type(exc).__name__, source=f"{Path(last.filename).name}:{last.lineno}")
        finally:
            app.engine, local._open_engine = original, opener


def run_group(items):
    best = None
    for attempt, case in enumerate(items):
        record = run_one(case)
        if record["stage"] == "completed" and (record.get("published") or attempt >= 1):
            return record
        if best is None or (record["stage"] == "completed" and best["stage"] != "completed"):
            best = record
    return best


def initialize(home):
    env = isolated_environment(Path(home) / str(os.getpid()))
    os.environ.clear()
    os.environ.update(env)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("samples", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--family", action="append")
    p.add_argument("--operation", action="append")
    p.add_argument("--workers", type=int, default=4, choices=range(1, 5))
    args = p.parse_args()
    cases = samples(args.samples)
    groups = [v for k, v in sorted(cases.items())
              if (not args.family or k.split(":")[0] in args.family)
              and (not args.operation or k in args.operation)]
    with tempfile.TemporaryDirectory() as home, args.output.open("x", encoding="utf-8") as stream:
        with ProcessPoolExecutor(args.workers, initializer=initialize, initargs=(home,)) as pool:
            for record in pool.map(run_group, groups):
                print(json.dumps(record), file=stream, flush=True)


if __name__ == "__main__":
    main()
