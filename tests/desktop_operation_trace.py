"""Measure a published desktop operation on a disposable test snapshot.

This is a developer evidence file. Never read a live profile or export event
payloads, generated item IDs, character identities or raw world state.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re
import tempfile

import run_desktop_cases as replay
from run_turn_controls import fingerprint, ROOT


def snapshot(engine):
    from c1_turn_probe import _state
    return _state(engine)


def trace(group):
    import standalone_player as player
    original = player.PlayerSession
    evidence = {}

    class Monitor(original):
        def resume(self, *args, **kwargs):
            evidence.clear()
            result = super().resume(*args, **kwargs)
            evidence["original"] = snapshot(self._app.engine)
            with self._app.engine._db() as db:
                evidence["event_index"] = [r[1] for r in db.execute("PRAGMA table_info(events)")].index("event_type")
            evidence["scene"] = result
            return result

        def stage_turn(self, proposal):
            from standalone_presentation import choice_details
            import app
            pending = super().stage_turn(proposal)
            scene = evidence["scene"]
            choice = next((row for row in scene["options"] if row["capability"] == proposal["capability"]
                           and row["parameters"] == proposal["parameters"]), None)
            if choice:
                details = choice_details(choice)
                # Keep the terms of the actor-safe preview. The public label is
                # an example from a synthetic fixture, never a general rule.
                evidence["example"] = {k: details[k] for k in
                    ("target", "prerequisites", "cost", "time", "risk", "next_step")}
            evidence["unchanged"] = snapshot(app.engine) == evidence["original"]
            return pending

        def approve(self, pid):
            retry = "after" in evidence
            try:
                receipt = super().approve(pid)
            finally:
                if retry:
                    evidence["retry"] = snapshot(self._app.engine) == evidence["after"]
            if "after" not in evidence:
                evidence["after"] = snapshot(self._app.engine)
                evidence["minutes"] = receipt["minutes"]
            return receipt

    player.PlayerSession = Monitor
    try:
        result = replay.run_group(group)
        result["test"] = "tests/" + result["test"].rsplit("tests/", 1)[-1]
        if result["stage"] == "completed":
            before, after = evidence["original"], evidence["after"]
            result["preview_unchanged"] = evidence["unchanged"]
            result["minutes"] = evidence["minutes"]
            result["example"] = evidence.get("example")
            result["changed_in_sample"] = sorted(k for k, v in before.items() if after[k] != v)
            index = evidence["event_index"]
            result["retry_unchanged"] = evidence.get("retry", False)
            result["event_kinds"] = sorted({row[index] for row in set(after["events"]) - set(before["events"])
                                            if re.fullmatch(r"[A-Za-z0-9_:.\-]{1,100}", str(row[index]))})
        return result
    finally:
        player.PlayerSession = original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("fixtures", type=Path, nargs="+")
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    parser.add_argument("--operation", action="append")
    args = parser.parse_args()
    before = fingerprint()
    cases = {}
    for source in args.fixtures:
        for op, group in replay.samples(source).items():
            cases.setdefault(op, []).extend(group)
    requested = set(args.operation or (row["action_id"] for f in
                    json.loads((ROOT / "docs/action_controller_index.json").read_text(encoding="utf-8"))["families"]
                    for row in f["operations"]))
    with tempfile.TemporaryDirectory() as home, args.output.open("x", encoding="utf-8") as stream:
        with ProcessPoolExecutor(args.workers, initializer=replay.initialize, initargs=(home,)) as pool:
            for row in pool.map(trace, [cases[op] for op in sorted(requested.intersection(cases))]):
                print(json.dumps(row), file=stream, flush=True)
        if before != fingerprint():
            raise SystemExit("Inputs changed during observation")
        print(json.dumps(dict(source_sha256=before, missing=sorted(requested - cases.keys()))), file=stream)


if __name__ == "__main__":
    main()
