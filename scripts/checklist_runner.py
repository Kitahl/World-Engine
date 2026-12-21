#!/usr/bin/env python3
"""Plan and run bounded pytest evidence for the player-life checklist.

This is an evidence collector, not a feature certifier.  It never imports the
engine, edits the checklist or source tree, or changes a checklist checkbox.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = "docs/checklist_automation.json"
EXPECTED_ROWS = set(range(1, 159))
GROUP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
ROW_RE = re.compile(r"^\s*(\d+)\.\s+\[([xX ])\]\s+(.*\S)?\s*$")
SECRET_ENV_RE = re.compile(
    r"(?:API[_-]?KEY|AUTH[_-]?TOKEN|ACCESS[_-]?TOKEN|CLIENT[_-]?SECRET|"
    r"PASSWORD|PUBLIC[_-]?URL|TUNNEL[_-]?URL)$",
    re.IGNORECASE,
)
STATUS_ORDER = {
    "PASS": 0,
    "NOT_SELECTED": 1,
    "SKIPPED": 2,
    "FAIL": 3,
    "ERROR": 4,
    "INFRASTRUCTURE": 5,
    "TIMEOUT": 6,
    "STALE": 7,
}


class ManifestError(ValueError):
    """Raised when a checklist evidence manifest is unsafe or malformed."""


@dataclass(frozen=True)
class ChecklistRow:
    number: int
    checked: bool
    text: str


@dataclass(frozen=True)
class Group:
    id: str
    rows: tuple[int, ...]
    sources: tuple[str, ...]
    tests: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class Manifest:
    path: str
    checklist: str
    common_sources: tuple[str, ...]
    groups: tuple[Group, ...]
    rows: tuple[ChecklistRow, ...]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def default_output(root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return root / "reports" / "checklist_runs" / f"{stamp}_{uuid.uuid4().hex[:8]}"


def _relative_path(
    root: Path, raw: str, *, label: str, must_exist: bool
) -> tuple[str, Path]:
    if not isinstance(raw, str) or not raw.strip():
        raise ManifestError(f"{label} must be a non-empty relative path")
    value = raw.strip().replace("\\", "/")
    pure = PurePosixPath(value)
    if (
        value.startswith("-")
        or pure.is_absolute()
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise ManifestError(f"unsafe {label}: {raw!r}")
    if ":" in pure.parts[0] or "\x00" in value:
        raise ManifestError(f"unsafe {label}: {raw!r}")
    candidate = (root / Path(*pure.parts)).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ManifestError(f"{label} escapes repository root: {raw!r}") from exc
    if must_exist and (
        not candidate.is_file()
        or candidate.is_symlink()
        and not candidate.resolve().is_file()
    ):
        raise ManifestError(f"{label} does not name an existing file: {value}")
    return pure.as_posix(), candidate


def normalize_changed(root: Path, raw: str) -> str:
    return _relative_path(root, raw, label="changed path", must_exist=False)[0]


def parse_checklist(path: Path) -> tuple[ChecklistRow, ...]:
    rows: list[ChecklistRow] = []
    seen: set[int] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ROW_RE.match(line)
        if not match:
            continue
        number = int(match.group(1))
        if number in seen:
            raise ManifestError(f"duplicate checklist row {number}")
        seen.add(number)
        rows.append(
            ChecklistRow(
                number, match.group(2).casefold() == "x", (match.group(3) or "").strip()
            )
        )
    actual = {row.number for row in rows}
    if actual != EXPECTED_ROWS:
        missing = sorted(EXPECTED_ROWS - actual)
        extra = sorted(actual - EXPECTED_ROWS)
        raise ManifestError(
            "checklist must contain exactly numbered rows 1..158 "
            f"(missing={missing}, extra={extra})"
        )
    return tuple(sorted(rows, key=lambda row: row.number))


def load_manifest(root: Path, manifest_path: str | Path = DEFAULT_MANIFEST) -> Manifest:
    root = root.resolve()
    raw_manifest = str(manifest_path)
    if Path(raw_manifest).is_absolute():
        try:
            rel_manifest = Path(raw_manifest).resolve().relative_to(root).as_posix()
        except ValueError as exc:
            raise ManifestError("manifest must be inside the repository root") from exc
        manifest_file = Path(raw_manifest).resolve()
    else:
        rel_manifest, manifest_file = _relative_path(
            root, raw_manifest, label="manifest", must_exist=True
        )
    try:
        payload = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {rel_manifest}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ManifestError("manifest root must be an object")
    allowed_top = {"version", "checklist", "common_sources", "groups"}
    if set(payload) - allowed_top:
        raise ManifestError(
            f"unknown manifest keys: {sorted(set(payload) - allowed_top)}"
        )
    if payload.get("version") != 1:
        raise ManifestError("manifest version must be 1")

    checklist, checklist_file = _relative_path(
        root, payload.get("checklist"), label="checklist", must_exist=True
    )
    rows = parse_checklist(checklist_file)

    raw_common = payload.get("common_sources", [])
    if not isinstance(raw_common, list):
        raise ManifestError("common_sources must be a list")
    common_sources = tuple(
        _relative_path(root, item, label="common source", must_exist=True)[0]
        for item in raw_common
    )
    if len(set(common_sources)) != len(common_sources):
        raise ManifestError("common_sources contains duplicates")

    raw_groups = payload.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ManifestError("groups must be a non-empty list")
    groups: list[Group] = []
    seen_ids: set[str] = set()
    allowed_group = {"id", "rows", "sources", "tests", "note"}
    for index, raw_group in enumerate(raw_groups):
        if not isinstance(raw_group, dict):
            raise ManifestError(f"group {index} must be an object")
        if set(raw_group) != allowed_group:
            missing = sorted(allowed_group - set(raw_group))
            extra = sorted(set(raw_group) - allowed_group)
            raise ManifestError(
                f"group {index} keys invalid (missing={missing}, extra={extra})"
            )
        group_id = raw_group["id"]
        if not isinstance(group_id, str) or not GROUP_ID_RE.fullmatch(group_id):
            raise ManifestError(f"invalid group id: {group_id!r}")
        if group_id in seen_ids:
            raise ManifestError(f"duplicate group id: {group_id}")
        seen_ids.add(group_id)

        group_rows = raw_group["rows"]
        if (
            not isinstance(group_rows, list)
            or not group_rows
            or any(type(row) is not int for row in group_rows)
            or len(set(group_rows)) != len(group_rows)
        ):
            raise ManifestError(f"group {group_id} rows must be unique integers")
        missing_rows = sorted(set(group_rows) - EXPECTED_ROWS)
        if missing_rows:
            raise ManifestError(
                f"group {group_id} references unknown rows: {missing_rows}"
            )

        raw_sources = raw_group["sources"]
        if not isinstance(raw_sources, list) or not raw_sources:
            raise ManifestError(f"group {group_id} sources must be a non-empty list")
        sources = tuple(
            _relative_path(
                root, item, label=f"group {group_id} source", must_exist=True
            )[0]
            for item in raw_sources
        )
        if len(set(sources)) != len(sources):
            raise ManifestError(f"group {group_id} sources contains duplicates")

        raw_tests = raw_group["tests"]
        if not isinstance(raw_tests, list) or not raw_tests:
            raise ManifestError(f"group {group_id} tests must be a non-empty list")
        tests: list[str] = []
        for selector in raw_tests:
            if (
                not isinstance(selector, str)
                or not selector.strip()
                or selector.startswith("-")
            ):
                raise ManifestError(
                    f"unsafe group {group_id} test selector: {selector!r}"
                )
            test_path_raw = selector.split("::", 1)[0]
            test_path, _ = _relative_path(
                root, test_path_raw, label=f"group {group_id} test", must_exist=True
            )
            parts = PurePosixPath(test_path).parts
            if not parts or parts[0] != "tests" or not test_path.endswith(".py"):
                raise ManifestError(
                    f"group {group_id} test selector must target tests/*.py: {selector!r}"
                )
            suffix = selector[len(test_path_raw) :]
            if suffix and (
                not suffix.startswith("::") or any(ch in suffix for ch in "\r\n\x00")
            ):
                raise ManifestError(
                    f"unsafe group {group_id} test selector: {selector!r}"
                )
            tests.append(test_path + suffix)
        if len(set(tests)) != len(tests):
            raise ManifestError(f"group {group_id} tests contains duplicates")
        note = raw_group["note"]
        if not isinstance(note, str):
            raise ManifestError(f"group {group_id} note must be a string")
        groups.append(Group(group_id, tuple(group_rows), sources, tuple(tests), note))
    return Manifest(rel_manifest, checklist, common_sources, tuple(groups), rows)


def select_groups(
    manifest: Manifest,
    requested_groups: Sequence[str],
    changed: Sequence[str],
    root: Path,
) -> tuple[Group, ...]:
    by_id = {group.id: group for group in manifest.groups}
    unknown_groups = sorted(set(requested_groups) - set(by_id))
    if unknown_groups:
        raise ManifestError(f"unknown group ids: {unknown_groups}")
    selected_ids = set(requested_groups)
    if changed:
        source_to_groups: dict[str, set[str]] = {}
        for group in manifest.groups:
            for source in group.sources:
                source_to_groups.setdefault(source, set()).add(group.id)
        for item in changed:
            path = normalize_changed(root, item)
            if path in manifest.common_sources or path not in source_to_groups:
                selected_ids.update(by_id)
            else:
                selected_ids.update(source_to_groups[path])
    if not requested_groups and not changed:
        selected_ids.update(by_id)
    return tuple(group for group in manifest.groups if group.id in selected_ids)


def build_test_units(groups: Sequence[Group]) -> tuple[dict[str, Any], ...]:
    by_file: dict[str, list[str]] = {}
    file_wide: set[str] = set()
    group_ids: dict[str, set[str]] = {}
    for group in groups:
        for selector in group.tests:
            test_file = selector.split("::", 1)[0]
            group_ids.setdefault(test_file, set()).add(group.id)
            if selector == test_file:
                file_wide.add(test_file)
                by_file[test_file] = [test_file]
            elif test_file not in file_wide and selector not in by_file.setdefault(
                test_file, []
            ):
                by_file[test_file].append(selector)
    units = []
    for index, test_file in enumerate(sorted(by_file), start=1):
        selectors = [test_file] if test_file in file_wide else by_file[test_file]
        units.append(
            {
                "id": f"unit-{index:03d}",
                "test_file": test_file,
                "selectors": selectors,
                "groups": sorted(group_ids[test_file]),
            }
        )
    return tuple(units)


def batch_test_units(units, size=1, *, exclusive=()):
    """Share interpreter startup only within identical group memberships."""
    if size < 1 or size > 8:
        raise ValueError("A test batch must have 1 to 8 files")
    if size == 1:
        return units
    batches = []
    current = {}
    for unit in units:
        if unit["test_file"] in exclusive:
            batches.append(unit)
            continue
        key = tuple(unit["groups"])
        chunk = current.get(key)
        if chunk is None or len(chunk["files"]) >= size:
            chunk = {**unit, "files": [], "selectors": []}
            current[key] = chunk
            batches.append(chunk)
        chunk["files"].append(unit["test_file"])
        chunk["selectors"].extend(unit["selectors"])
        chunk["test_file"] = ", ".join(chunk["files"])
    return tuple(batches)


def fingerprint_paths(
    root: Path, manifest: Manifest, selected_groups: Sequence[Group]
) -> tuple[Path, ...]:
    candidates: set[Path] = set()
    candidates.update(path for path in root.glob("*.py") if path.is_file())
    for subtree in ("world_engine", "scripts"):
        base = root / subtree
        if base.is_dir():
            candidates.update(path for path in base.rglob("*.py") if path.is_file())
    for pattern in (
        "requirements*.txt",
        "pyproject.toml",
        "pytest.ini",
        "setup.cfg",
        "tox.ini",
    ):
        candidates.update(path for path in root.glob(pattern) if path.is_file())
    relative_names = {manifest.path, manifest.checklist}
    for group in selected_groups:
        relative_names.update(group.sources)
        relative_names.update(selector.split("::", 1)[0] for selector in group.tests)
    for name in relative_names:
        path = (root / name).resolve()
        # Keep explicitly tracked paths even if a test deletes them.  The
        # after-snapshot then records a MISSING sentinel instead of crashing or
        # silently dropping the evidence input.
        candidates.add(path)
    return tuple(sorted(candidates, key=lambda path: path.relative_to(root).as_posix()))


def source_fingerprint(root: Path, paths: Iterable[Path]) -> dict[str, Any]:
    files: dict[str, str] = {}
    aggregate = hashlib.sha256()
    for path in paths:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            digest = "MISSING"
        files[relative] = digest
        aggregate.update(relative.encode("utf-8"))
        aggregate.update(b"\0")
        aggregate.update(digest.encode("ascii"))
        aggregate.update(b"\n")
    return {"sha256": aggregate.hexdigest(), "file_count": len(files), "files": files}


def _case_name(case: ET.Element) -> str:
    file_name = case.attrib.get("file", "")
    class_name = case.attrib.get("classname", "")
    name = case.attrib.get("name", "<unnamed>")
    prefix = file_name or class_name
    return f"{prefix}::{name}" if prefix else name


def classify_junit(
    xml_path: Path, returncode: int, *, timed_out: bool = False
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "INFRASTRUCTURE",
        "returncode": returncode,
        "counts": {"total": 0, "passed": 0, "failures": 0, "errors": 0, "skipped": 0},
        "failed_testcases": [],
        "skipped_testcases": [],
        "infrastructure": [],
        "timed_out": timed_out,
    }
    if timed_out:
        result["status"] = "TIMEOUT"
        result["infrastructure"].append("pytest exceeded the execution-unit timeout")
        return result
    if not xml_path.is_file():
        result["infrastructure"].append("JUnit XML was not produced")
        if returncode != 0:
            result["infrastructure"].append(f"pytest exited with code {returncode}")
        return result
    try:
        tree = ET.parse(xml_path)
    except (ET.ParseError, OSError) as exc:
        result["infrastructure"].append(f"JUnit XML is unreadable: {exc}")
        return result
    cases = list(tree.getroot().iter("testcase"))
    if not cases:
        result["infrastructure"].append("JUnit XML contains no test cases")
        if returncode != 0:
            result["infrastructure"].append(f"pytest exited with code {returncode}")
        return result
    for case in cases:
        name = _case_name(case)
        failure = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        if failure is not None:
            result["counts"]["failures"] += 1
            result["failed_testcases"].append(
                {
                    "test": name,
                    "kind": "failure",
                    "message": failure.attrib.get("message", ""),
                }
            )
        elif error is not None:
            result["counts"]["errors"] += 1
            result["failed_testcases"].append(
                {
                    "test": name,
                    "kind": "error",
                    "message": error.attrib.get("message", ""),
                }
            )
        elif skipped is not None:
            result["counts"]["skipped"] += 1
            result["skipped_testcases"].append(name)
        else:
            result["counts"]["passed"] += 1
    result["counts"]["total"] = len(cases)
    if returncode != 0:
        if result["counts"]["errors"]:
            result["status"] = "ERROR"
        elif result["counts"]["failures"]:
            result["status"] = "FAIL"
        else:
            result["status"] = "INFRASTRUCTURE"
            result["infrastructure"].append(f"pytest exited with code {returncode}")
    elif result["counts"]["errors"]:
        result["status"] = "ERROR"
    elif result["counts"]["failures"]:
        result["status"] = "FAIL"
    elif result["counts"]["skipped"]:
        result["status"] = "SKIPPED"
    else:
        result["status"] = "PASS"
    return result


def isolated_environment(temp_root: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("WORLD_ENGINE_")
        and not SECRET_ENV_RE.search(key)
        and key not in {"PYTEST_ADDOPTS"}
    }
    data_root = temp_root / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "PYTEST_ADDOPTS": "",
            "PYTHONHASHSEED": "0",
            "WORLD_ENGINE_PYTEST_DATA_DIR": str(data_root),
            "WORLD_ENGINE_PLAYER_HOME": str(data_root / "player"),
            "WORLD_ENGINE_DATA_DIR": str(data_root),
            "WORLD_ENGINE_DB": str(data_root / "world_engine.sqlite3"),
            "DATA_DIR": str(data_root),
        }
    )
    return env


def command_text(command: Sequence[str]) -> str:
    return (
        subprocess.list2cmdline(list(command))
        if os.name == "nt"
        else shlex.join(command)
    )


def run_test_unit(
    root: Path, output: Path, unit: dict[str, Any], timeout: int, *, witness=False
) -> dict[str, Any]:
    junit_path = output / f"{unit['id']}.junit.xml"
    log_path = output / f"{unit['id']}.log"
    with tempfile.TemporaryDirectory(prefix=f"checklist-{unit['id']}-") as temp_name:
        temp_root = Path(temp_name)
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--junitxml",
            str(junit_path),
            "--basetemp",
            str(temp_root / "pytest"),
            *unit["selectors"],
        ]
        records = output / f"{unit['id']}.actions.json"
        if witness:
            command[3:3] = ["-p", "scripts.action_witness", f"--action-witness={records}"]
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        timed_out = False
        returncode = -1
        started = utc_now()
        with log_path.open("wb") as log:
            try:
                process = subprocess.Popen(
                    command,
                    cwd=root,
                    env=isolated_environment(temp_root),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    shell=False,
                    creationflags=creationflags,
                )
                try:
                    returncode = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    process.kill()
                    returncode = process.wait()
            except OSError as exc:
                log.write(f"could not start pytest: {exc}\n".encode("utf-8", "replace"))
        parsed = classify_junit(junit_path, returncode, timed_out=timed_out)
        if witness and parsed["status"] == "PASS":
            parsed["action_witnesses"] = json.loads(records.read_text(encoding="utf-8"))
    return {
        **unit,
        **parsed,
        "command": command,
        "command_text": command_text(command),
        "started_at": started,
        "finished_at": utc_now(),
        "junit": junit_path.relative_to(output).as_posix(),
        "log": log_path.relative_to(output).as_posix(),
    }


def _worst_status(statuses: Iterable[str]) -> str:
    values = list(statuses)
    return (
        max(values, key=lambda value: STATUS_ORDER.get(value, 99))
        if values
        else "INFRASTRUCTURE"
    )


def _group_results(
    groups: Sequence[Group], units: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    results = []
    for group in groups:
        related = [unit for unit in units if group.id in unit["groups"]]
        counts = {
            key: sum(unit["counts"][key] for unit in related)
            for key in ("total", "passed", "failures", "errors", "skipped")
        }
        results.append(
            {
                "id": group.id,
                "status": _worst_status(unit["status"] for unit in related),
                "rows": list(group.rows),
                "sources": list(group.sources),
                "tests": list(group.tests),
                "note": group.note,
                "execution_units": [unit["id"] for unit in related],
                "counts": counts,
                "failed_testcases": [
                    case for unit in related for case in unit["failed_testcases"]
                ],
                "skipped_testcases": [
                    case for unit in related for case in unit["skipped_testcases"]
                ],
                "infrastructure": [
                    item for unit in related for item in unit["infrastructure"]
                ],
            }
        )
    return results


def _row_results(
    manifest: Manifest, group_results: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    all_mapping: dict[int, list[str]] = {row.number: [] for row in manifest.rows}
    selected_mapping: dict[int, list[dict[str, Any]]] = {
        row.number: [] for row in manifest.rows
    }
    for group in manifest.groups:
        for row in group.rows:
            all_mapping[row].append(group.id)
    for result in group_results:
        for row in result["rows"]:
            selected_mapping[row].append(result)
    rows = []
    for row in manifest.rows:
        selected = selected_mapping[row.number]
        if selected:
            status = _worst_status(item["status"] for item in selected)
        elif all_mapping[row.number]:
            status = "NOT_SELECTED"
        else:
            status = "UNMAPPED"
        rows.append(
            {
                "row": row.number,
                "original_checked": row.checked,
                "original_marker": "[x]" if row.checked else "[ ]",
                "text": row.text,
                "mapped_groups": sorted(all_mapping[row.number]),
                "selected_groups": sorted(item["id"] for item in selected),
                "evidence_status": status,
            }
        )
    return rows


def _failure_analysis(
    groups: Sequence[Group], units: Sequence[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_id = {group.id: group for group in groups}
    ranked = []
    for unit in units:
        if unit["status"] == "PASS":
            continue
        affected_rows = sorted(
            {row for gid in unit["groups"] for row in by_id[gid].rows}
        )
        ranked.append(
            {
                "rank_score": len(unit["groups"]) * 1000 + len(affected_rows),
                "status": unit["status"],
                "test_file": unit["test_file"],
                "groups": unit["groups"],
                "affected_rows": affected_rows,
                "candidate_cause_not_proof": (
                    f"The shared test execution unit for {unit['test_file']} reported "
                    f"{unit['status']}; inspect its JUnit and private log before attributing cause."
                ),
            }
        )
    ranked.sort(key=lambda item: (-item["rank_score"], item["test_file"]))
    briefs = []
    failing_ids = {gid for item in ranked for gid in item["groups"]}
    for group in groups:
        if group.id not in failing_ids:
            continue
        briefs.append(
            {
                "group": group.id,
                "objective": "Diagnose and repair only the bounded evidence group; do not edit checklist status.",
                "allowed_sources": list(group.sources),
                "tests": list(group.tests),
                "context": group.note,
                "constraints": [
                    "Treat the report as evidence, not proof of the root cause.",
                    "Do not auto-apply changes or certify feature completeness.",
                    "Re-run the bounded selectors in an isolated test data directory.",
                ],
            }
        )
    return ranked, briefs


def build_report(
    *,
    root: Path,
    manifest: Manifest,
    selected_groups: Sequence[Group],
    mode: str,
    workers: int,
    timeout: int,
    argv: Sequence[str],
    units: Sequence[dict[str, Any]],
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    group_results = (
        _group_results(selected_groups, units)
        if mode == "run"
        else [
            {
                "id": group.id,
                "status": "NOT_RUN",
                "rows": list(group.rows),
                "sources": list(group.sources),
                "tests": list(group.tests),
                "note": group.note,
                "execution_units": [],
                "counts": {
                    "total": 0,
                    "passed": 0,
                    "failures": 0,
                    "errors": 0,
                    "skipped": 0,
                },
                "failed_testcases": [],
                "skipped_testcases": [],
                "infrastructure": [],
            }
            for group in selected_groups
        ]
    )
    stale = before["sha256"] != after["sha256"]
    if mode == "run" and stale:
        for result in group_results:
            result["test_status"] = result["status"]
            result["status"] = "STALE"
    if mode == "plan":
        overall = "PLANNED"
    elif stale:
        overall = "STALE"
    else:
        overall = _worst_status(result["status"] for result in group_results)
    ranked, briefs = _failure_analysis(selected_groups, units)
    mapped_rows = {row for group in manifest.groups for row in group.rows}
    return {
        "schema_version": 1,
        "generated_at": utc_now(),
        "mode": mode,
        "overall_status": overall,
        "disclaimer": (
            "Automated tests provide partial evidence only. This report does not certify feature "
            "completeness and never changes checklist checkboxes."
        ),
        "repository_root": str(root),
        "manifest": manifest.path,
        "checklist": manifest.checklist,
        "invocation": command_text(
            [sys.executable, str(Path(__file__).resolve()), *argv]
        ),
        "workers": workers,
        "timeout_seconds_per_execution_unit": timeout,
        "selected_groups": [group.id for group in selected_groups],
        "selected_test_count": sum(
            len(unit["selectors"]) for unit in build_test_units(selected_groups)
        ),
        "unmapped_rows": sorted(EXPECTED_ROWS - mapped_rows),
        "source_fingerprint": {
            "before": before,
            "after": after,
            "changed_during_run": stale,
        },
        "test_units": list(units),
        "groups": group_results,
        "rows": _row_results(manifest, group_results),
        "ranked_shared_group_failures": ranked,
        "agent_repair_briefs": briefs,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Checklist automation evidence report",
        "",
        f"- Mode: `{report['mode']}`",
        f"- Overall status: `{report['overall_status']}`",
        f"- Selected groups: {', '.join(report['selected_groups']) or '(none)'}",
        f"- Unmapped master rows: {len(report['unmapped_rows'])}",
        f"- Source changed during run: `{report['source_fingerprint']['changed_during_run']}`",
        "",
        f"> {report['disclaimer']}",
        "",
        "## Group evidence",
        "",
        "| Group | Status | Rows | Tests |",
        "|---|---:|---:|---:|",
    ]
    for group in report["groups"]:
        lines.append(
            f"| `{group['id']}` | `{group['status']}` | {len(group['rows'])} | {len(group['tests'])} |"
        )
    lines.extend(["", "## Checklist rows (original markers preserved)", ""])
    for row in report["rows"]:
        mappings = ", ".join(row["mapped_groups"]) or "unmapped"
        lines.append(
            f"{row['row']}. {row['original_marker']} {row['text']} — evidence: "
            f"`{row['evidence_status']}`; mapping: {mappings}"
        )
    if report["ranked_shared_group_failures"]:
        lines.extend(["", "## Ranked shared-group failures", ""])
        for index, failure in enumerate(
            report["ranked_shared_group_failures"], start=1
        ):
            lines.append(
                f"{index}. `{failure['status']}` `{failure['test_file']}` — "
                f"groups: {', '.join(failure['groups'])}. "
                f"{failure['candidate_cause_not_proof']}"
            )
    lines.extend(["", "## Reproduction commands", ""])
    if report["test_units"]:
        for unit in report["test_units"]:
            lines.append(f"- `{unit['command_text']}`")
    else:
        lines.append(f"- Plan invocation: `{report['invocation']}`")
    return "\n".join(lines) + "\n"


UnitRunner = Callable[[Path, Path, dict[str, Any], int], dict[str, Any]]


def execute(
    *,
    root: Path,
    manifest: Manifest,
    selected_groups: Sequence[Group],
    run: bool,
    workers: int,
    timeout: int,
    output: Path,
    argv: Sequence[str],
    unit_runner: UnitRunner = run_test_unit,
    batch_size: int = 1,
    exclusive_files: Sequence[str] = (),
) -> dict[str, Any]:
    paths = fingerprint_paths(root, manifest, selected_groups)
    before = source_fingerprint(root, paths)
    units: list[dict[str, Any]] = []
    output.mkdir(parents=True, exist_ok=False)
    if run:
        planned_units = batch_test_units(build_test_units(selected_groups), batch_size, exclusive=exclusive_files)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(unit_runner, root, output, unit, timeout): unit["id"]
                for unit in planned_units
            }
            for future in as_completed(futures):
                try:
                    units.append(future.result())
                except Exception as exc:  # noqa: BLE001 - preserve executor failures in report
                    unit = next(
                        item for item in planned_units if item["id"] == futures[future]
                    )
                    units.append(
                        {
                            **unit,
                            "status": "INFRASTRUCTURE",
                            "returncode": -1,
                            "counts": {
                                "total": 0,
                                "passed": 0,
                                "failures": 0,
                                "errors": 0,
                                "skipped": 0,
                            },
                            "failed_testcases": [],
                            "skipped_testcases": [],
                            "infrastructure": [
                                f"runner exception: {type(exc).__name__}: {exc}"
                            ],
                            "timed_out": False,
                            "command": [],
                            "command_text": "",
                            "started_at": utc_now(),
                            "finished_at": utc_now(),
                            "junit": "",
                            "log": "",
                        }
                    )
        units.sort(key=lambda unit: unit["id"])
    # Re-enumerate so source files created during pytest are part of the
    # after-state.  Explicit selected files remain tracked with MISSING
    # sentinels when removed.
    after = source_fingerprint(root, fingerprint_paths(root, manifest, selected_groups))
    report = build_report(
        root=root,
        manifest=manifest,
        selected_groups=selected_groups,
        mode="run" if run else "plan",
        workers=workers,
        timeout=timeout,
        argv=argv,
        units=units,
        before=before,
        after=after,
    )
    if any("action_witnesses" in unit for unit in units):
        # A passing test demonstrates execution, not that the player could
        # discover it, or that its economic and narrative consequences passed.
        by_action = {}
        if not report["source_fingerprint"]["changed_during_run"]:
            for unit in units:
                if unit["status"] != "PASS":
                    continue
                for item in unit.get("action_witnesses", []):
                    paths = by_action.setdefault(item["action_id"], {})
                    paths.setdefault(item["controller"], []).append(item["test"])
        report["observed_public_actions"] = by_action
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def _bounded_int(name: str, minimum: int, maximum: int) -> Callable[[str], int]:
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{name} must be an integer") from exc
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(
                f"{name} must be between {minimum} and {maximum}"
            )
        return number

    return parse


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Plan or run bounded pytest evidence mapped to the player-life checklist."
    )
    result.add_argument(
        "--run", action="store_true", help="Execute tests; default is a plan only."
    )
    result.add_argument("--manifest", default=DEFAULT_MANIFEST)
    result.add_argument("--witness-actions", action="store_true",
                        help="Trace completed public operations in passing isolated test units.")
    result.add_argument(
        "--group",
        action="append",
        default=[],
        help="Select one manifest group (repeatable).",
    )
    result.add_argument(
        "--changed",
        action="append",
        default=[],
        help="Select by repo-relative changed source (repeatable).",
    )
    result.add_argument("--workers", type=_bounded_int("workers", 1, 4), default=1)
    result.add_argument("--timeout", type=_bounded_int("timeout", 1, 3600), default=300)
    result.add_argument(
        "--output", type=Path, help="New report directory; existing paths are refused."
    )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(argv) if argv is not None else sys.argv[1:]
    args = parser().parse_args(args_list)
    try:
        manifest = load_manifest(ROOT, args.manifest)
        selected = select_groups(manifest, args.group, args.changed, ROOT)
        output = args.output.resolve() if args.output else default_output(ROOT)
        try:
            output.relative_to(ROOT)
        except ValueError as exc:
            raise ManifestError(
                "output directory must be inside the repository root"
            ) from exc
        if output.exists():
            raise ManifestError(f"output directory already exists: {output}")
        report = execute(
            root=ROOT,
            manifest=manifest,
            selected_groups=selected,
            run=args.run,
            workers=args.workers,
            timeout=args.timeout,
            output=output,
            argv=args_list,
            unit_runner=partial(run_test_unit, witness=True) if args.witness_actions else run_test_unit,
        )
    except ManifestError as exc:
        print(f"checklist runner error: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "mode": report["mode"],
                "overall_status": report["overall_status"],
                "selected_groups": report["selected_groups"],
                "report": str(output / "report.json"),
            },
            ensure_ascii=True,
        )
    )
    return 0 if not args.run or report["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
