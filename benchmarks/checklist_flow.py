"""Plan or run isolated checklist groups. Never edit the master or promote results."""
import argparse
import hashlib
from contextlib import contextmanager
from datetime import datetime
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import checklist_runner as runner
from scripts.action_coverage import build_report, read_object

WATCHDOGS = ("tests/test_c2_desktop_bridge.py", "tests/test_c2_integrated_discovery.py")


def select(manifest, args):
    groups = list(args.group)
    if args.retry_failed:
        prior = read_object(args.retry_failed)
        failed = [u for u in prior["test_units"] if u["status"] != "PASS"]
        if prior["mode"] != "run" or not failed or prior["source_fingerprint"]["changed_during_run"]:
            raise ValueError("Retry needs a stable run with failed or skipped units")
        # Resolve IDs against the active manifest. Never run paths from a report.
        groups.extend(g for unit in failed for g in unit["groups"])
        if not groups:
            raise ValueError("No failed group matched")
    mapped = {i for g in manifest.groups for i in g.rows}
    if set(args.row) - mapped:
        raise ValueError(f"Unmapped checklist rows: {sorted(set(args.row) - mapped)}")
    groups.extend(g.id for g in manifest.groups if set(args.row).intersection(g.rows))
    return runner.select_groups(manifest, groups, args.changed, ROOT)


class Capacity:
    """Keep timed bridge processes off the shared worker queue during execution."""
    def __init__(self):
        self.condition = threading.Condition()
        self.exclusive = False
        self.active = 0
        self.waiting = 0

    @contextmanager
    def reserve(self, exclusive):
        with self.condition:
            if exclusive:
                self.waiting += 1
                self.condition.wait_for(lambda: not self.active)
                self.waiting -= 1
            else:
                self.condition.wait_for(lambda: not self.waiting and not self.exclusive)
            self.active += 1
            self.exclusive = exclusive
        try:
            yield
        finally:
            with self.condition:
                self.active -= 1
                self.exclusive = False
                self.condition.notify_all()


def run_unit(root, output, unit, timeout, *, capacity, progress):
    # Both tests start a real stdio process with a wall-clock watchdog.
    timed = unit["test_file"] in WATCHDOGS
    with capacity.reserve(timed):
        result = runner.run_test_unit(root, output, unit, timeout, witness=True)
    with capacity.condition:
        with progress.open("a", encoding="utf8") as f:
            print(json.dumps(dict(file=unit["test_file"], groups=unit["groups"],
                                  status=result["status"], counts=result["counts"])), file=f)
        print(result["status"], unit["test_file"], flush=True)
    return result


def run_stats(report):
    """Count each unit once even when several groups require the same file."""
    units = report["test_units"]
    first = min(datetime.fromisoformat(u["started_at"]) for u in units)
    last = max(datetime.fromisoformat(u["finished_at"]) for u in units)
    return dict(units=len(units), files=len({s.partition("::")[0] for u in units for s in u["selectors"]}),
                elapsed_seconds=round((last - first).total_seconds(), 2),
                test_counts={k: sum(u["counts"][k] for u in units)
                             for k in ("total", "passed", "failures", "errors", "skipped")})


def publish(output, paths):
    paths = [path.resolve().relative_to(ROOT) if path.resolve().is_relative_to(ROOT) else path.resolve()
             for path in paths]
    if len(set(p.resolve() for p in paths)) != len(paths):
        raise ValueError("Duplicate report path")
    snapshots = [p.read_bytes() for p in paths]
    evidence = {}
    text = build_report(ROOT, ROOT / "docs/action_controller_index.json", paths, runtime_index=evidence)
    (output / "coverage.md").write_text(text, encoding="utf8")
    accepted = evidence["accepted_source_fingerprints"]
    if not paths or len(accepted) != len(paths):
        raise ValueError("Excluded or duplicate reports. See coverage.md. No combined receipt.")
    reports = [json.loads(raw.decode("utf-8-sig")) for raw in snapshots]
    if any(p.read_bytes() != raw for p, raw in zip(paths, snapshots)):
        raise ValueError("A report changed during collection")
    observed = evidence["execution_by_operation"]
    unknown = [k for k, routes in observed.items() if not any(routes.values())]
    groups = sorted({g for r in reports for g in r["selected_groups"]})
    timings = []
    for report in reports:
        for unit in report["test_units"]:
            elapsed = datetime.fromisoformat(unit["finished_at"]) - datetime.fromisoformat(unit["started_at"])
            timings.append({"file": unit["test_file"], "seconds": round(elapsed.total_seconds(), 2)})
    summary = dict(contract=evidence["contract_version"], groups=groups,
                   runs={p.as_posix(): run_stats(r) for p, r in zip(paths, reports)},
                   receipt_sha256={p.as_posix(): hashlib.sha256(raw).hexdigest() for p, raw in zip(paths, snapshots)},
                   mapped_rows=sorted({n for r in reports for group in r["groups"] for n in group["rows"]}),
                   slowest_units=sorted(timings, key=lambda item: -item["seconds"])[:10],
                   observed=evidence["observed_count"], inventory=len(observed), unknown=unknown,
                   by_controller={k: sum(bool(row[k]) for row in observed.values())
                                  for k in ("desktop", "http", "router")},
                   unmapped_rows=sorted({i for r in reports for i in r["unmapped_rows"]}),
                   scope="Public execution samples. Review gameplay, live client and checklist status separately.")
    for name, obj in [("runtime.json", evidence), ("summary.json", summary)]:
        (output / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(f'{len(groups)} groups, {summary["observed"]}/{len(observed)} operations witnessed')
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for option in ("group", "changed", "row"):
        p.add_argument("--" + option, action="append", default=[], type=int if option == "row" else str)
    p.add_argument("--run", action="store_true", help="Run the plan. Default prints a plan only.")
    p.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    p.add_argument("--batch-size", type=int, choices=range(1, 9), default=1,
                   help="Share a disposable process across files belonging to the same groups.")
    p.add_argument("--retry-failed", type=Path, help="Select affected groups from a prior report. No pass is carried over.")
    p.add_argument("--desktop", type=Path, nargs="+", help="Also replay all operations on disposable captures")
    p.add_argument("--collect", type=Path, nargs="+", help="Check and combine completed reports without running tests.")
    p.add_argument("--require-all", action="store_true", help="Fail if any public operation lacks a witness.")
    args = p.parse_args(argv)
    os.chdir(ROOT)
    if args.collect and (args.run or args.group or args.changed or args.row or args.retry_failed):
        p.error("Use --collect alone, optionally with --require-all.")

    output = runner.default_output(ROOT)
    def finish(paths):
        summary = publish(output, paths)
        if (args.require_all or args.desktop) and summary["unknown"]:
            return 1
        if args.desktop:
            subprocess.run([sys.executable, "-B", "benchmarks/desktop_flow.py", "--runtime",
                            str(output / "runtime.json"), "--workers", str(args.workers),
                            "--run", *map(str, args.desktop)], check=True)
        return 0

    if args.collect:
        output.mkdir(parents=True)
        print(output, flush=True)
        return finish(args.collect)
    manifest = runner.load_manifest(ROOT)
    groups = select(manifest, args)
    units = runner.build_test_units(groups)
    batches = runner.batch_test_units(units, args.batch_size, exclusive=WATCHDOGS)
    print(f"{len(batches)} isolated processes planned. {len(units) - len(batches)} launches avoided.")
    print(f"{len(groups)} group(s), {len(units)} distinct test files. Rows without groups:",
          sorted({r.number for r in manifest.rows} - {n for g in manifest.groups for n in g.rows}))
    if not args.run:
        for u in batches:
            print(u["test_file"], ", ".join(u["groups"]))
        return 0
    output.mkdir(parents=True)
    print(output, flush=True)
    with tempfile.TemporaryDirectory() as tmp, (output / "audit.log").open("wb") as log:
        subprocess.run([sys.executable, "-B", "scripts/development_workflow.py", "--audit"],
                       env=runner.isolated_environment(Path(tmp)), check=True,
                       stdout=log, stderr=subprocess.STDOUT, timeout=600)
    progress = output / "progress.jsonl"
    task = partial(run_unit, capacity=Capacity(), progress=progress)
    result = runner.execute(root=ROOT, manifest=manifest, selected_groups=groups,
                            run=True, workers=args.workers, timeout=2100, output=output / "checks",
                            argv=list(sys.argv[1:] if argv is None else argv), unit_runner=task,
                            batch_size=args.batch_size, exclusive_files=WATCHDOGS)
    if result["overall_status"] != "PASS":
        print(result["overall_status"], "See checks/report.md for failing units and affected rows.")
        return 1
    return finish([(output / "checks/report.json").relative_to(ROOT)])


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
