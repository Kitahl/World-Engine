"""Replay the original typed request when a public menu offered a different preset.

Only read test-owned captures from desktop_capture. No request parameters or raw
save contents go to the report. Never count this path as menu discovery.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import tempfile

import run_desktop_cases as replay
from run_turn_controls import ROOT, fingerprint


def typed_case(group):
    from standalone_player import PlayerSession
    from world_engine.action_contracts import validate_action
    original = PlayerSession.stage_turn
    try:
        for case in group:
            row = case[-1]
            params = validate_action(row["capability"], row["parameters"])
            proof = {}

            def typed(self, request):
                capability = request["capability"]
                assert self._bridge and capability == row["capability"]
                scoped = self.get_state(capability, page_size=1)
                assert scoped["schema"] and scoped["schema_for"] == capability
                result = original(self, dict(request, parameters=params))
                proof["typed_parameters"] = result["parameters"] == params
                return result

            PlayerSession.stage_turn = typed
            record = replay.run_one(case)
            record["test"] = "tests/" + record["test"].rsplit("tests/", 1)[-1]
            for field in ("published", "searchable", "exact_parameters"):
                record.pop(field, None)
            record.update(proof)
            if record["stage"] == "completed" and proof.get("typed_parameters"):
                return record
        return record
    finally:
        PlayerSession.stage_turn = original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("captures", type=Path, nargs="+")
    parser.add_argument("--trace", type=Path, default=ROOT / "docs/desktop_operation_trace_226.json")
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    args = parser.parse_args()
    before = fingerprint()
    observed = json.loads(args.trace.read_text(encoding="utf-8"))["observations"]
    wanted = {op: r["test"] for op, r in observed.items() if r["exact_parameters"] is False}
    groups = {}
    for directory in args.captures:
        for op, cases in replay.samples(directory).items():
            for case in cases:
                if (op in wanted and case[3].endswith(wanted[op])
                        and (not observed[op].get("capture_sha256")
                             or observed[op]["capture_sha256"] == replay.capture_digest(case))):
                    groups.setdefault(op, []).append(case)
    with tempfile.TemporaryDirectory() as home:
        with ProcessPoolExecutor(args.workers, initializer=replay.initialize, initargs=(home,)) as pool:
            results = list(pool.map(typed_case, [groups[op] for op in sorted(groups)]))
    if before != fingerprint():
        raise SystemExit("Inputs changed during observation")
    completed = {r["operation"] for r in results if r["stage"] == "completed" and r.get("typed_parameters")}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(dict(source_sha256=before, scope="Typed parameters from same test function, ordinary bridge and local approval. No menu access inferred.",
                       requested=len(wanted), unresolved=sorted(wanted.keys() - completed), observations=results),
                  stream, indent=2)
    print(f"{len(completed)} of {len(wanted)} typed requests completed")
    return int(completed != wanted.keys())


if __name__ == "__main__":
    raise SystemExit(main())
