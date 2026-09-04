#!/usr/bin/env python3
"""Generate isolated World Engine 5.4.0 release audits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world_engine import WorldEngine

RELEASE = "5.4.0"
EXPECTED_OPERATIONS = {
    "resolveTurn",
    "publishPresentation",
    "saveVisualProfile",
    "buildImageCue",
    "recordImageGeneration",
}
REQUIRED_FILES = (
    "CUSTOM_GPT_INSTRUCTIONS_V540.txt",
    "SAVE_SLOT_CONTRACT_V540.md",
    "scripts/headless_life_qualification_v540.py",
    "scripts/release_verify_v540.py",
    "scripts/package_v540.py",
    "tests/test_v540_save_slots.py",
    "tests/test_v540_test_isolation.py",
    "tests/test_v540_public_economy_population.py",
    "tests/test_v540_release_package.py",
    "tests/test_generated_starter_combat.py",
    "V5_4_0_CHANGELOG.md",
    "BUILD_REPORT_V540.md",
    "BUGFIX_REPORT_V540.md",
    "HEADLESS_LIFE_QUALIFICATION_V540.md",
)


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _operations(schema: dict[str, Any]) -> list[str]:
    return [
        str(operation["operationId"])
        for path in (schema.get("paths") or {}).values()
        for operation in path.values()
        if isinstance(operation, dict) and operation.get("operationId")
    ]


def _unresolved_refs(schema: dict[str, Any]) -> list[str]:
    unresolved: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            ref = value.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/"):
                current: Any = schema
                for token in ref[2:].split("/"):
                    token = token.replace("~1", "/").replace("~0", "~")
                    if not isinstance(current, dict) or token not in current:
                        unresolved.append(ref)
                        break
                    current = current[token]
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(schema)
    return sorted(set(unresolved))


def identity_audit() -> dict[str, Any]:
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    companion = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    html = (ROOT / "companion_ui/index.html").read_text(encoding="utf-8")
    startup = (ROOT / "world_engine_startup.py").read_text(encoding="utf-8")
    instructions = (ROOT / "CUSTOM_GPT_INSTRUCTIONS_V540.txt").read_text(encoding="utf-8")
    missing = [item for item in REQUIRED_FILES if not (ROOT / item).is_file()]
    checks = {
        "app_version": 'version="5.4.0"' in app_source,
        "receipt_version": 'ENGINE_VERSION = "5.4.0"' in app_source,
        "companion_version": "World Engine 5.4.0" in companion,
        "ui_version": "World Engine 5.4.0 Companion" in html,
        "startup_version": 'VERSION = "5.4.0"' in startup,
        "active_instruction": 'CUSTOM_GPT_INSTRUCTIONS_V540.txt' in companion,
        "instruction_version": "v5.4.0" in instructions,
        "instruction_limit": len(instructions.encode("utf-8")) <= 16_000,
        "required_files": not missing,
    }
    return {
        "release": RELEASE,
        "checks": checks,
        "missing_files": missing,
        "instruction_bytes": len(instructions.encode("utf-8")),
        "instruction_sha256": hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
        "passed": all(checks.values()),
    }


def openapi_audit() -> dict[str, Any]:
    schema = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    operations = _operations(schema)
    request = schema["components"]["schemas"]["ResolveTurnRequest"]
    intent = schema["components"]["schemas"]["TurnIntentRequest"]
    mode_schema = request["properties"]["mode"]
    modes = set(mode_schema.get("enum") or [])
    estimate_schema = intent["properties"]["estimated_minutes"]
    integer_estimate = next(
        (item for item in estimate_schema.get("anyOf", []) if item.get("type") == "integer"),
        estimate_schema,
    )
    checks = {
        "version": schema.get("info", {}).get("version") == RELEASE,
        "five_exact_operations": set(operations) == EXPECTED_OPERATIONS and len(operations) == 5,
        "lifecycle_modes": {"campaigns", "new_game", "resume", "bootstrap"} <= modes,
        "save_fields": {"save_slot_id", "save_name", "campaign_setup"} <= set(request["properties"]),
        "estimated_minutes": integer_estimate.get("minimum") == 0 and integer_estimate.get("maximum") == 43_200,
        "closed_request": request.get("additionalProperties") is False,
        "refs_resolve": not _unresolved_refs(schema),
    }
    return {
        "release": RELEASE,
        "operations": operations,
        "modes": sorted(modes),
        "unresolved_refs": _unresolved_refs(schema),
        "checks": checks,
        "passed": all(checks.values()),
    }


def runtime_audit() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v540-runtime-") as temporary:
        path = Path(temporary) / "world_engine.sqlite3"
        engine = WorldEngine(path)
        initially_empty = engine.list_save_slots()["count"] == 0
        first = engine.create_save_slot("Release Audit", idempotency_key="v540-release")
        replay = engine.create_save_slot("Release Audit", idempotency_key="v540-release")
        engine.upsert_location(first["campaign_id"], "start", "Start")
        engine.upsert_character(
            first["campaign_id"], "hero", "Hero", level=1, hp=12,
            max_hp=12, ac=13, location="start",
        )
        engine.bind_save_slot_character(first["slot_id"], "hero")
        del engine
        reopened = WorldEngine(path)
        resumed = reopened.resume_save_slot(first["slot_id"], touch=False)
        with reopened._db() as db:
            schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
            integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            tables = {
                str(row["name"])
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        checks = {
            "no_import_default": initially_empty,
            "schema_25": schema_version == 25 == WorldEngine.SCHEMA_VERSION,
            "save_tables": {"save_slots", "save_slot_selection", "save_slot_create_requests"} <= tables,
            "idempotent_create": replay["slot_id"] == first["slot_id"] and replay.get("idempotent_replay") is True,
            "resume_after_reopen": resumed.get("active_character", {}).get("id") == "hero",
            "integrity": integrity == "ok" and not foreign_keys,
        }
        return {
            "release": RELEASE,
            "checks": checks,
            "schema_version": schema_version,
            "integrity": integrity,
            "passed": all(checks.values()),
        }


def isolation_audit() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v540-isolation-") as temporary:
        root = Path(temporary)
        env = os.environ.copy()
        env.pop("WORLD_ENGINE_DATA_DIR", None)
        env.pop("WORLD_ENGINE_DB", None)
        env["LOCALAPPDATA"] = str(root / "local")
        env["APPDATA"] = str(root / "roaming")
        env["WORLD_ENGINE_PYTEST_DATA_DIR"] = str(root / "pytest")
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--collect-only",
                "-q",
                "tests/test_api.py",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        mutation = subprocess.run(
            [
                sys.executable,
                "-c",
                "import conftest,app; app.engine.ensure_campaign('isolation_probe')",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        live_candidate = root / "local" / "WorldEngine" / "world_engine.sqlite3"
        checks = {
            "collection_succeeds": completed.returncode == 0,
            "isolated_mutation_succeeds": mutation.returncode == 0,
            "localappdata_untouched": not live_candidate.exists(),
            "test_store_created": (root / "pytest" / "world_engine.sqlite3").exists(),
        }
        return {
            "release": RELEASE,
            "checks": checks,
            "stdout_tail": completed.stdout[-2000:],
            "stderr_tail": completed.stderr[-2000:],
            "mutation_stdout_tail": mutation.stdout[-2000:],
            "mutation_stderr_tail": mutation.stderr[-2000:],
            "passed": all(checks.values()),
        }


def run_audits() -> dict[str, dict[str, Any]]:
    return {
        "identity": identity_audit(),
        "openapi": openapi_audit(),
        "runtime": runtime_audit(),
        "isolation": isolation_audit(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audits = run_audits()
    for name, result in audits.items():
        _write(args.output_dir / f"WORLD_ENGINE_V540_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "identity, GPT Action contract, schema/save runtime, and live-store isolation",
        "audits": {name: result["passed"] for name, result in audits.items()},
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
    }
    summary["passed"] = all(summary["audits"].values())
    _write(args.output_dir / "WORLD_ENGINE_V540_RELEASE_AUDIT.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
