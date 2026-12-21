#!/usr/bin/env python3
"""Refresh or check the C4 public operation register without opening a save."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.action_controller_index import build_index

DOCUMENT = ROOT / "docs/C4_DECISION_MATRIX.md"
INDEX = ROOT / "docs/action_controller_index.json"
START = "<!-- BEGIN PUBLIC OPERATION REGISTER -->"
END = "<!-- END PUBLIC OPERATION REGISTER -->"
FAMILY_ROW = re.compile(r"^\| `([^\x60]+)` \|", re.MULTILINE)
LOCAL_LINK = re.compile(r"\]\(([^():]+)\)")


def operation_ids(index: dict) -> set[str]:
    ids = [
        operation["action_id"]
        for family in index["families"]
        for operation in family["operations"]
    ]
    if len(ids) != len(set(ids)):
        raise ValueError("The public controller index contains duplicate operation IDs.")
    return set(ids)


def source(reference: dict) -> str:
    symbol = reference.get("symbol") or Path(reference["path"]).stem
    return f"[`{symbol}`](../{reference['path']})"


def controller_sources(operation: dict) -> tuple[str, str]:
    route = operation["source_evidence"]["route"]
    if route["kind"] == "registered hook":
        def hook_source(name: str) -> str:
            hook = route["hooks"].get(name)
            if not hook:
                return "Route evidence required"
            selected = hook["selector_checks"] or hook["domain_calls"]
            return source(selected[0] if selected else hook["hook"])

        return hook_source("authority"), hook_source("executor")
    authority = route.get("authority", {})
    authorization = (
        authority.get("selector_checks") or authority.get("possible_domain_calls") or []
    )
    authority_reference = authorization[0] if authorization else authority.get("router")
    selected = route.get("possible_domain_calls", [])
    return (
        source(authority_reference) if authority_reference else "Route evidence required",
        source(selected[0] if selected else route["router"]),
    )


def time_terms(operation: dict) -> str:
    terms = operation["trace"]["time_terms"]
    if not isinstance(terms, dict):
        return "Route evidence required"
    mode = terms.get("mode")
    if mode == "no_time":
        return "No router time charge"
    low, high = terms.get("minimum_minutes"), terms.get("maximum_minutes")
    if low == high and isinstance(low, int):
        return f"{low} min"
    if isinstance(low, int) and isinstance(high, int):
        band = f"{low}–{high} min"
        return f"Kernel {band}" if mode == "kernel_owned" else band
    if mode == "kernel_owned":
        return "Domain quote"
    return "Route evidence required"


def render(index: dict) -> str:
    rows = [
        f"{len(operation_ids(index))} public operations across {len(index['families'])} capabilities.",
        "",
        "| Admitted selector | Authorization source | Resolver source | Time policy |",
        "| --- | --- | --- | --- |",
    ]
    for family in index["families"]:
        for operation in family["operations"]:
            authorization, execution = controller_sources(operation)
            rows.append(
                f"| `{operation['action_id']}` | {authorization} | {execution} "
                f"| {time_terms(operation)} |"
            )
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check without writing.")
    args = parser.parse_args()
    original = DOCUMENT.read_text(encoding="utf-8")
    intro, remainder = original.split(START)
    _, ending = remainder.split(END)
    checked = json.loads(INDEX.read_text(encoding="utf-8"))
    live = build_index()
    if live["summary"]["hard_failure_count"]:
        raise ValueError("The live public controller trace has a hard failure.")
    expected = {family["capability_id"] for family in live["families"]}
    actual = FAMILY_ROW.findall(intro)
    if len(actual) != len(set(actual)) or expected != set(actual):
        raise ValueError(
            f"Public mechanic rows differ. Missing {sorted(expected - set(actual))}. "
            f"Unexpected {sorted(set(actual) - expected)}. Duplicate rows {len(actual) - len(set(actual))}."
        )
    live_ids = operation_ids(live)
    checked_ids = operation_ids(checked)
    if live_ids != checked_ids:
        print(
            f"Saved controller index differs from live contracts. "
            f"Added {sorted(live_ids - checked_ids)}. Removed {sorted(checked_ids - live_ids)}.",
            file=sys.stderr,
        )
        if args.check:
            return 1
    rendered = f"{intro}{START}\n\n{render(live)}\n\n{END}{ending}"
    broken_links = sorted({
        local_path for link in LOCAL_LINK.findall(rendered)
        if (local_path := link.split("#", 1)[0])
        and not (DOCUMENT.parent / local_path).is_file()
    })
    if broken_links:
        raise ValueError(f"C4 source links do not exist. {broken_links}")
    if args.check:
        if rendered != original:
            print("C4 public operation register needs refresh.", file=sys.stderr)
            return 1
        print(f"C4 decision matrix covers {len(live_ids)} operations in {len(expected)} capabilities.")
    else:
        DOCUMENT.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
