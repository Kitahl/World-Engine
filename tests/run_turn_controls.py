"""Repeat plan and replay checks from the source package using disposable profiles."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.action_coverage import TEST_NODE, load_index, read_object
from scripts.checklist_runner import isolated_environment, source_fingerprint


def select_scenarios(root, report, *, desktop_gaps=False):
    index = root / "docs/action_controller_index.json"
    operations, contract = load_index(root, index)
    if (report["contract_version"] != contract or
            report["index_sha256"] != hashlib.sha256(index.read_bytes()).hexdigest()):
        raise ValueError("Rebuild the operation report against the current action index.")
    entries = report["execution_by_operation"]
    if set(entries) != set(operations):
        raise ValueError("Operation IDs differ from the current index.")
    tests = {}
    for op, paths in entries.items():
        for cases in paths.values():
            for node in cases:
                if not TEST_NODE.fullmatch(node):
                    raise ValueError("Expected a pytest node in tests/.")
                path = (root / node.partition("::")[0]).resolve()
                if not path.is_file() or not path.is_relative_to((root / "tests").resolve()):
                    raise ValueError("Missing test or path outside tests/.")
                tests.setdefault(node, set()).add(op)
    selected, uncovered = [], set(operations)
    if desktop_gaps:
        uncovered = {op for op in operations if not entries[op]["desktop"]}
    while uncovered:
        # Cover the most remaining IDs at each step. Running the selection is
        # necessary because fixture setup and unkeyed requests do not count.
        node = max(sorted(tests), key=lambda key: len(tests[key] & uncovered), default=None)
        if not node or not tests[node] & uncovered:
            break
        selected.append(node)
        uncovered -= tests.pop(node)
    return selected, set(operations)


def fingerprint():
    paths = [path for path in ROOT.glob("*.py") if path.is_file()]
    for folder in ("world_engine", "tests", "scripts"):
        paths.extend((ROOT / folder).rglob("*.py"))
    paths.extend(ROOT / "docs" / name for name in ("action_controller_index.json", "c12_runtime_actions.json"))
    return source_fingerprint(ROOT, sorted(paths))["sha256"]


def run_batch(work, *, capture=False):
    directory, number, nodes = work
    out = directory / f"batch-{number}"
    xml = out.with_suffix(".xml")
    with tempfile.TemporaryDirectory() as temporary, out.with_suffix(".log").open("wb") as stream:
        env = isolated_environment(Path(temporary))
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT / "tests"), env.get("PYTHONPATH"))))
        plugin = ["-p", "c1_turn_probe"]
        if capture:
            out.mkdir()
            plugin = ["-p", "desktop_capture", "--desktop-cases", str(out)]
        command = [sys.executable, "-B", "-m", "pytest", "-q", *plugin,
                   "-p", "no:cacheprovider", "--tb=short", "--junitxml", str(xml),
                   "--basetemp", str(Path(temporary) / "pytest"), *nodes]
        outcome = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                 stderr=subprocess.STDOUT, timeout=3600)
    if outcome.returncode:
        return None
    cases = list(ET.parse(xml).iter("testcase"))
    if not cases or any(case.find(tag) is not None for case in cases for tag in ("skipped", "failure", "error")):
        return None
    return {prop.get("value") for case in cases for prop in case.iter("property")
            if prop.get("name") == "planned_and_replayed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    before = fingerprint() if args.run else None
    report = read_object(ROOT / "docs/c12_runtime_actions.json")
    nodes, operations = select_scenarios(ROOT, report)
    print(f"{len(nodes)} test functions selected for {len(operations)} operations.")
    if not args.run:
        return 0
    if not args.output or not nodes:
        parser.error("Use a fresh --output directory and a report containing tests.")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    groups = [nodes[i::args.workers] for i in range(min(args.workers, len(nodes)))]
    (output / "selection.json").write_text(json.dumps(groups, indent=2), encoding="utf-8")
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(run_batch, [(output, i, group) for i, group in enumerate(groups)]))
    failed = [i for i, result in enumerate(results) if result is None]
    after = fingerprint()
    observed = set().union(*(rows for rows in results if rows)) if before == after else set()
    summary = {"before": before, "after": after, "failed_batches": failed,
               "planned_and_replayed": sorted(observed & operations),
               "unknown": sorted(operations - observed)}
    (output / "controls.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"{len(observed & operations)} observed. {len(operations - observed)} unknown. {len(failed)} failed batches.")
    return int(bool(failed or observed != operations))


if __name__ == "__main__":
    raise SystemExit(main())
