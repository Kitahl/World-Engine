"""Compare successful public turns with desktop access. All saves are disposable."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from run_turn_controls import ROOT, fingerprint, read_object, run_batch, select_scenarios


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--all", action="store_true", help="Include operations with existing desktop evidence.")
    args = parser.parse_args()
    if args.run and (not args.output or args.output.exists()):
        parser.error("Choose a new output file for the run.")
    before = fingerprint()
    report = read_object(ROOT / "docs/c12_runtime_actions.json")
    nodes, operations = select_scenarios(ROOT, report, desktop_gaps=not args.all)
    target = {op for op, paths in report["execution_by_operation"].items()
              if args.all or not paths["desktop"]}
    print(f"{len(nodes)} scenarios, {len(target)} requested operations of {len(operations)}.")
    if not args.run:
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        batches = [(root, i, nodes[i::args.workers]) for i in range(min(args.workers, len(nodes)))]
        with ThreadPoolExecutor(args.workers) as pool:
            results = list(pool.map(partial(run_batch, capture=True), batches))
        if any(r is None for r in results):
            raise SystemExit("A scenario failed or skipped. No evidence published.")
        records = root / "records.jsonl"
        subprocess.run([sys.executable, "-B", str(ROOT / "tests/run_desktop_cases.py"),
                        str(root), str(records), "--workers", str(args.workers)],
                       cwd=ROOT, check=True, timeout=7200)
        observed = {row["operation"]: row for row in map(json.loads, records.read_text(encoding="utf-8").splitlines())
                    if row["operation"] in target}
    if before != fingerprint():
        raise SystemExit("Source changed. No evidence published.")
    missing = sorted(target - set(observed))
    accessible = sorted(op for op, row in observed.items()
                        if row["stage"] == "completed" and row.get("published") and row.get("searchable"))
    report = dict(source_sha256=before, contract_version=report["contract_version"],
                  requested=len(target), selectable=len(accessible), missing_samples=missing,
                  uncovered=sorted(target - set(accessible)), observations=observed)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
    print(f"{len(accessible)} selected and approved. {len(target)-len(accessible)} unresolved.")
    return int(bool(report["uncovered"]))


if __name__ == "__main__":
    sys.exit(main())
