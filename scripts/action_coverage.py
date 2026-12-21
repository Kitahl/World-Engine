#!/usr/bin/env python3
"""Join current checklist witness reports to the generated action index."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.checklist_runner import source_fingerprint

CONTROLLERS = {"desktop": "Desktop", "http": "HTTP", "router": "Public router"}
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
TEST_NODE = re.compile(r"tests/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+\.py(?:::[a-zA-Z_][a-zA-Z_0-9]*)+\Z")


def read_object(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def source_paths(root: Path, files: dict) -> list[Path]:
    if not isinstance(files, dict) or not files:
        raise ValueError("missing source file hashes")
    for name, digest in files.items():
        relative = PurePosixPath(name)
        if (not isinstance(digest, str) or not DIGEST.fullmatch(digest) or relative.is_absolute()
                or ".." in relative.parts or "\\" in name or ":" in name or relative.as_posix() != name):
            raise ValueError("invalid source fingerprint entry")
        if not (root / name).resolve().is_relative_to(root):
            raise ValueError("source fingerprint path leaves the repository")
    return [root / name for name in sorted(files)]


def load_index(root: Path, path: Path) -> tuple[list[str], str]:
    index = read_object(path)
    families = index.get("families")
    if not isinstance(families, list):
        raise ValueError("missing action index families")
    operations = [entry["action_id"] for family in families for entry in family["operations"]]
    if (not operations or any(not isinstance(action, str) or not action.strip() for action in operations)
            or len(operations) != len(set(operations)) or index["summary"]["operation_count"] != len(operations)):
        raise ValueError("invalid or duplicate operation IDs in the index")
    files = index.get("working_source_sha256")
    for source in source_paths(root, files):
        relative = source.relative_to(root).as_posix()
        contents = source.read_text(encoding="utf-8-sig")
        if hashlib.sha256(contents.encode("utf-8")).hexdigest() != files[relative]:
            raise ValueError(f"action index cites changed source {relative}. Regenerate the action index")
    contract = index.get("contract_version")
    if not isinstance(contract, str) or not contract:
        raise ValueError("missing action contract version")
    return operations, contract


def selected_test_node(test: str, selectors: list[str]) -> bool:
    nodes = [selector.partition("[")[0] for selector in selectors]
    return any(test == node or test.startswith(node + "::") for node in nodes)


def accepted_witnesses(root: Path, report: dict, operations: set[str]) -> tuple[str, set[tuple[str, str, str]]]:
    if report.get("schema_version") != 1 or report.get("mode") != "run" or report.get("overall_status") != "PASS":
        raise ValueError("the checklist aggregate must be a passing run")
    fingerprint = report.get("source_fingerprint", {})
    after = fingerprint.get("after")
    if fingerprint.get("changed_during_run") is not False or not isinstance(after, dict) or after != fingerprint.get("before"):
        raise ValueError("the run is stale or has an incomplete fingerprint")
    paths = source_paths(root, after.get("files"))
    current = source_fingerprint(root, paths)
    if current != after:
        differences = sum(current["files"].get(path) != digest for path, digest in after["files"].items())
        raise ValueError(f"source fingerprint differs from the checkout ({differences} changed recorded files)")

    def witness(action, controller, test):
        if action not in operations:
            raise ValueError("witness has an unknown operation ID")
        if controller not in CONTROLLERS or not isinstance(test, str) or not TEST_NODE.fullmatch(test):
            raise ValueError("witness has an invalid controller or test node ID")
        if test.partition("::")[0] not in after["files"]:
            raise ValueError("witness test file is outside the recorded fingerprint")
        return action, controller, test

    aggregate = report.get("observed_public_actions")
    units = report.get("test_units")
    if not isinstance(aggregate, dict) or not isinstance(units, list) or not units:
        raise ValueError("missing --witness-actions aggregate or test units")
    recorded = set()
    for action, channels in aggregate.items():
        if action not in operations or not isinstance(channels, dict) or not channels:
            raise ValueError("witness has an unknown operation ID or missing controllers")
        for controller, tests in channels.items():
            if not isinstance(tests, list) or not tests:
                raise ValueError("witness has an invalid test list")
            recorded.update(witness(action, controller, test) for test in tests)
    passing = set()
    for unit in units:
        if unit["status"] != "PASS":
            raise ValueError("aggregate contains a test unit that did not pass")
        for row in unit.get("action_witnesses", []):
            item = witness(row["action_id"], row["controller"], row["test"])
            if not selected_test_node(item[2], unit["selectors"]):
                raise ValueError("witness is outside the test unit's selectors")
            passing.add(item)
    if recorded != passing or not any("action_witnesses" in unit for unit in units):
        raise ValueError("witness aggregate differs from the passing test units")
    return after["sha256"], recorded


def code(value: str) -> str:
    # Markdown table separators still need escaping inside inline code.
    return "`" + value.replace("`", "&#96;").replace("|", "&#124;").replace("\n", " ").replace("\r", " ") + "`"


def build_report(root: Path, index: Path, reports: list[Path], *, runtime_index: dict | None = None) -> str:
    operations, contract = load_index(root, index)
    keys = set(operations)
    evidence = defaultdict(set)
    decisions = []
    accepted = {}
    for supplied in reports:
        name = supplied.as_posix()
        try:
            digest, rows = accepted_witnesses(root, read_object(supplied), keys)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            decisions.append(f"- {code(name)} — excluded. {str(exc).replace(chr(10), ' ')}.")
            continue
        accepted[name] = digest
        decisions.append(f"- {code(name)} — accepted. {len(rows)} unique witnesses, fingerprint {code(digest)}.")
        for action, controller, test in rows:
            evidence[action, controller].add(test)

    observed = sum(any((action, channel) in evidence for channel in CONTROLLERS) for action in operations)
    if runtime_index is not None:
        # Join by operation ID. Never promote an execution to a discovery or consent claim.
        runtime_index.update({
            "contract_version": contract,
            "index_sha256": hashlib.sha256(index.read_bytes()).hexdigest(),
            "accepted_source_fingerprints": accepted,
            "observed_count": observed,
            "scope": "Completed public steps in the listed fixtures. Empty lists mean unknown.",
            "execution_by_operation": {
                action: {channel: sorted(evidence.get((action, channel), ())) for channel in CONTROLLERS}
                for action in operations
            },
        })
    lines = [
        "# Public action runtime coverage", "",
        f"Contract {code(contract)}. {len(operations)} operations. {observed} observed through at least one controller. "
        f"{len(operations) - observed} have no accepted runtime witness.", "",
        "A test listed here observed a completed public turn step through the stated controller. "
        "UNKNOWN marks a controller without an accepted witness. The report measures execution in the recorded fixtures. "
        "Discovery, live conversation, autonomous decisions, save migration and release readiness need separate evidence.", "",
        "The report checks each recorded file against current checkout bytes and checks the index's recorded source hashes. "
        "Files outside the recorded sets, dependency installations, runtime settings and other revisions fall outside this fingerprint.", "",
        f"## Witness reports ({len(accepted)} accepted of {len(set(reports))})", "", *decisions, "",
        "## Operations", "", "| Operation | " + " | ".join(CONTROLLERS.values()) + " |", "|---|---|---|---|",
    ]
    for action in operations:
        cells = ["<br>".join(map(code, sorted(evidence.get((action, channel), ())))) or "UNKNOWN" for channel in CONTROLLERS]
        lines.append("| " + " | ".join([code(action), *cells]) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path, help="checklist_runner --witness-actions report.json files")
    parser.add_argument("--index", type=Path, default=ROOT / "docs/action_controller_index.json")
    parser.add_argument("--output", type=Path, help="write Markdown here instead of stdout")
    parser.add_argument("--json-output", type=Path, help="also write the operation-to-test index")
    args = parser.parse_args(argv)
    try:
        runtime_index = {}
        markdown = build_report(ROOT, args.index, list(dict.fromkeys(args.reports)), runtime_index=runtime_index)
        if args.json_output:
            args.json_output.write_text(json.dumps(runtime_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if args.output:
            args.output.write_text(markdown, encoding="utf-8")
        else:
            sys.stdout.write(markdown)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Cannot build action coverage report. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
