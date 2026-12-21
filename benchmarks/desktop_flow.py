"""Replay test-owned captures or collect a finished run into a fresh review folder."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from run_turn_controls import fingerprint
from scripts.action_coverage import build_report, load_index, read_object
from scripts.checklist_runner import default_output, isolated_environment
from benchmarks import desktop_evidence as join


def packed(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    if not rows or "source_sha256" not in rows[-1]:
        raise ValueError(f"Missing completion record in {path}")
    result = rows.pop()
    result["observations"] = {row["operation"]: row for row in rows}
    if len(result["observations"]) != len(rows):
        raise ValueError(f"Repeated operation in {path}")
    return result


def normalized(trials):
    _, contract = load_index(ROOT, join.DOCS / "action_controller_index.json")
    trials.update(contract_version=contract, index_sha256=join.digest("action_controller_index.json"),
                  scope="Test-owned pre-turn copies. Labels are examples. Generated candidate IDs are omitted.")
    for row in trials["observations"].values():
        if row.get("example"):
            row["example"]["target"] = re.sub(r"gmp:[a-f0-9]{32}", "[generated candidate]", row["example"]["target"])
    return trials


def write(path, data):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def inspect_samples(trace, revision, variants):
    replay = normalized(packed(trace))
    guard = packed(revision)
    guard["scope"] = "Stale revision refusal, refresh and restaging. No simultaneous resource race implied."
    typed = read_object(variants)
    if replay["source_sha256"] != fingerprint():
        raise ValueError("Desktop snapshot differs from the checkout. Retain as historical only.")
    if guard["probe_sha256"] != hashlib.sha256((ROOT / "benchmarks/desktop_revision_probe.py").read_bytes()).hexdigest():
        raise ValueError("Revision probe changed")
    selection = (json.dumps(replay, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf8")
    if guard["trace_sha256"] != hashlib.sha256(selection).hexdigest():
        raise ValueError("Revision checks used a different selection")
    if not (replay["source_sha256"] == guard["source_sha256"] == typed["source_sha256"]):
        raise ValueError("Desktop source changed between passes")
    if replay["missing"] or guard["unresolved"] or typed["unresolved"]:
        raise ValueError("Unresolved desktop operations")
    if not replay["observations"] or replay["observations"].keys() != guard["observations"].keys():
        raise ValueError("Incomplete desktop observation set")
    needed = {op for op, row in replay["observations"].items() if row.get("exact_parameters") is False}
    if (typed["requested"] != len(needed) or len(typed["observations"]) != len(needed)
            or needed != {r["operation"] for r in typed["observations"]}):
        raise ValueError("Typed variants differ from offered presets")
    for key, row in replay["observations"].items():
        checked = guard["observations"][key]
        if (row["stage"] != "completed" or not row.get("example")
                or not isinstance(row.get("exact_parameters"), bool)
                or not all(row.get(k) for k in ("published", "searchable", "preview_unchanged", "retry_unchanged"))
                or checked["status"] != "refused_and_refreshed" or checked["test"] != row["test"]):
            raise ValueError(f"Incomplete desktop sample for {key}")
        capture = row.get("capture_sha256")
        if not capture or guard["observations"][key].get("capture_sha256") != capture:
            raise ValueError(f"Revision used a different capture for {key}")
    for row in typed["observations"]:
        if (row["stage"] != "completed" or not row["typed_parameters"]
                or row["test"] != replay["observations"][row["operation"]]["test"]):
            raise ValueError("Typed request did not complete against the selected scenario")
        if row.get("capture_sha256") != replay["observations"][row["operation"]]["capture_sha256"]:
            raise ValueError(f"Typed variant used a different capture for {row['operation']}")
    return replay, guard, typed


REVIEW_FIELDS = ("target", "prerequisites", "cost", "time", "risk", "next_step")


def review_gaps(samples):
    """A completed action may lack a usable preview. Preserve explicit zeroes."""
    missing = {}
    for operation, sample in samples.items():
        terms = sample.get("example") or {}
        gaps = [field for field in REVIEW_FIELDS
                if not isinstance(terms.get(field), str)
                or terms[field].strip().casefold() in {"", "not quoted", "not specified"}]
        if gaps:
            missing[operation] = gaps
    return missing


def collect(output, runtime_path, trace, revision, variants, *, operations=()):
    replay, guard, typed = inspect_samples(trace, revision, variants)
    if operations:
        inventory, _ = load_index(ROOT, join.DOCS / "action_controller_index.json")
        if set(operations) != replay["observations"].keys() or set(operations) - set(inventory):
            raise ValueError("Requested desktop operations differ from observed operations")
        report = dict(scope="Targeted desktop samples only. Live client and broader coverage unverified.",
                      contract=replay["contract_version"], index_sha256=replay["index_sha256"],
                      source_sha256=replay["source_sha256"], samples=replay["observations"],
                      revision=guard["observations"], typed=typed["observations"])
        write(output / "samples.json", report)
        missing = review_gaps(report["samples"])
        write(output / "review.json", dict(entries=len(operations), review=missing,
                                           samples_sha256=hashlib.sha256((output / "samples.json").read_bytes()).hexdigest(),
                                           live_client="unverified"))
        print(f'{len(operations)} targeted operations and {typed["requested"]} typed variants passed. '
              f'{len(missing)} previews need review.')
        return
    runtime = read_object(runtime_path)
    reports = [Path(name) for name in runtime["accepted_source_fingerprints"]]
    current = {}
    build_report(ROOT, join.DOCS / "action_controller_index.json", reports, runtime_index=current)
    if not reports or runtime != current:
        raise ValueError("Stale runtime evidence. Recollect the current passing groups.")
    values = {"c12_runtime_actions.json": runtime, "desktop_replay_final_226.json": replay,
              "desktop_revision_226.json": guard, "desktop_variants_226.json": typed}
    for name, value in values.items():
        write(output / name, value)
    data = join.build(*values.values(), {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
                                        for name in values})
    # Empty payments and times are separate from an explicit zero.
    reviews = data["operations"]
    missing = review_gaps({key: row["desktop_sample"] for key, row in reviews.items()})
    summary = dict(entries=len(reviews), typed=len(typed["observations"]),
                   open_fields=dict(Counter(field for fields in missing.values() for field in fields)),
                   review=missing, live_client="unverified",
                   baseline_runtime_sha256=join.digest("c12_runtime_actions.json"),
                   accepted_runtime_sha256=hashlib.sha256(runtime_path.read_bytes()).hexdigest())
    write(output / "desktop_evidence_226.json", data)
    write(output / "review.json", summary)
    print(f'{len(reviews)} joined, {len(missing)} previews need review. See {output / "review.json"}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path, nargs=3, metavar=("TRACE", "REVISION", "VARIANTS"))
    mode.add_argument("--run", type=Path, nargs="+", help="Trusted disposable desktop capture folders only")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--runtime", type=Path, help="Fresh runtime.json from checklist_flow")
    scope.add_argument("--operation", action="append", help="Only check named public operations. Repeatable.")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.operation:
        inventory, _ = load_index(ROOT, join.DOCS / "action_controller_index.json")
        if len(set(args.operation)) != len(args.operation) or set(args.operation) - set(inventory):
            parser.error("Supply each selected operation once using its exact public ID")
    output = default_output(ROOT)
    output.mkdir(parents=True)
    print(output, flush=True)
    paths = args.collect
    if args.run:
        if any(not list(p.glob("*/samples.jsonl")) for p in args.run):
            parser.error("Use capture directories containing samples.jsonl")
        paths = [output / p for p in ("trace.jsonl", "revision.jsonl", "variants.json")]
        with tempfile.TemporaryDirectory() as home:
            env = isolated_environment(Path(home))
            for script, path in zip(("tests/desktop_operation_trace.py", "benchmarks/desktop_revision_probe.py",
                                     "tests/run_desktop_variants.py"), paths):
                command = [sys.executable, "-B", script, str(path), *map(str, args.run), "--workers", str(args.workers)]
                if path == paths[0]:
                    for operation in args.operation or ():
                        command.extend(["--operation", operation])
                if path == paths[1]:
                    write(output / "selection.json", normalized(packed(paths[0])))
                if path != paths[0]:
                    command.extend(["--trace", str(output / "selection.json")])
                print(script, flush=True)
                subprocess.run(command, cwd=ROOT, check=True, env=env, timeout=7200)
    collect(output, args.runtime, *paths, operations=args.operation)


if __name__ == "__main__":
    main()
