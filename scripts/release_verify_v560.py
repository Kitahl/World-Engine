#!/usr/bin/env python3
"""Generate strict World Engine 5.6.0 release audits in isolated stores."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Import World Engine before importing/using sqlite3.  On supported Windows x64
# processes this gives the application-private, hash-pinned DLL first chance to
# satisfy CPython's SQLite dependency.
import world_engine  # noqa: F401
from scripts import package_v540 as isolation_core
from scripts import package_v560
from scripts.release_verify_v540 import (
    EXPECTED_OPERATIONS,
    _operations,
    _unresolved_refs,
)
from world_engine import WorldEngine
from world_engine.sqlite_runtime import (
    PINNED_DLL_SHA256,
    PINNED_VERSION,
    runtime_status,
)

RELEASE = "5.6.0"
SCHEMA_VERSION = 27
REQUIRED_FILES = package_v560.REQUIRED_REVIEWED_NEW_FILES
CRITICAL_FEATURE_TESTS = (
    "tests/test_emergent_activity_interruptions.py",
    "tests/test_emergent_construction.py",
    "tests/test_emergent_institution_missions.py",
    "tests/test_emergent_public_institutions.py",
    "tests/test_emergent_training.py",
    "tests/test_emergent_knowledge_transfer.py",
    "tests/test_emergent_life_calendar.py",
    "tests/test_emergent_organization_agency.py",
    "tests/test_emergent_combined_world.py",
    "tests/test_sqlite_runtime_policy.py",
)
RUNTIME_TABLES = {
    "player_activities",
    "player_activity_executions",
    "institution_mission_templates",
    "institution_mission_proposals",
    "institution_teaching_offerings",
    "institution_teaching_enrollments",
    "organization_profiles",
    "organization_memberships",
}
SMALL_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}
FRESH_SQLITE_PROBE = (
    "import world_engine;"
    "import json;"
    "from world_engine.sqlite_runtime import runtime_status;"
    "print(json.dumps(runtime_status()))"
)
LIFECYCLE_PROBE_CODE = (
    "import json;"
    "from scripts.release_verify_v560 import _lifecycle_probe;"
    "result=_lifecycle_probe();"
    "print(json.dumps(result));"
    "raise SystemExit(0 if result.get('passed') else 1)"
)


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read(path: str) -> str:
    candidate = ROOT / path
    return candidate.read_text(encoding="utf-8") if candidate.is_file() else ""


def _gate(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return package_v560._gate(completed)


def identity_audit() -> dict[str, Any]:
    sources = {
        "app": _read("app.py"),
        "companion": _read("world_engine_companion.py"),
        "ui": _read("companion_ui/index.html"),
        "startup": _read("world_engine_startup.py"),
        "instructions": _read("CUSTOM_GPT_INSTRUCTIONS_V560.txt"),
        "readme": _read("README.md"),
    }
    missing = [item for item in REQUIRED_FILES if not (ROOT / item).is_file()]
    instruction_bytes = len(sources["instructions"].encode("utf-8"))
    checks = {
        "app_version": 'version="5.6.0"' in sources["app"],
        "receipt_version": 'ENGINE_VERSION = "5.6.0"' in sources["app"],
        "companion_version": "World Engine 5.6.0" in sources["companion"],
        "ui_version": "World Engine 5.6.0 Companion" in sources["ui"],
        "startup_version": 'VERSION = "5.6.0"' in sources["startup"],
        "active_instruction": "CUSTOM_GPT_INSTRUCTIONS_V560.txt" in sources["companion"],
        "instruction_version": "v5.6.0" in sources["instructions"],
        "instruction_limit": 0 < instruction_bytes <= 8_000,
        "readme_version": "World Engine 5.6.0" in sources["readme"],
        "required_files": not missing,
    }
    return {
        "release": RELEASE,
        "checks": checks,
        "missing_files": missing,
        "instruction_bytes": instruction_bytes,
        "instruction_sha256": hashlib.sha256(
            sources["instructions"].encode("utf-8")
        ).hexdigest(),
        "passed": all(checks.values()),
    }


def openapi_audit() -> dict[str, Any]:
    schema = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    operations = _operations(schema)
    request = schema["components"]["schemas"]["ResolveTurnRequest"]
    modes = set(request["properties"]["mode"].get("enum") or [])
    unresolved = _unresolved_refs(schema)
    checks = {
        "version": schema.get("info", {}).get("version") == RELEASE,
        "five_exact_operations": set(operations) == EXPECTED_OPERATIONS and len(operations) == 5,
        "lifecycle_modes": {"campaigns", "new_game", "resume", "bootstrap"} <= modes,
        "closed_request": request.get("additionalProperties") is False,
        "refs_resolve": not unresolved,
    }
    return {
        "release": RELEASE,
        "operations": operations,
        "modes": sorted(modes),
        "unresolved_refs": unresolved,
        "checks": checks,
        "passed": all(checks.values()),
    }


def _fresh_sqlite_status() -> tuple[dict[str, Any], dict[str, Any]]:
    completed = isolation_core._run_isolated(
        [sys.executable, "-c", FRESH_SQLITE_PROBE], cwd=ROOT, timeout=60
    )
    gate = _gate(completed)
    if completed.returncode:
        return {}, gate
    try:
        status = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {}, {**gate, "passed": False}
    return status, gate


def runtime_audit() -> dict[str, Any]:
    dll = ROOT / "world_engine/vendor/sqlite/windows-x64/sqlite3.dll"
    dll_hash = hashlib.sha256(dll.read_bytes()).hexdigest() if dll.is_file() else None
    fresh_status, fresh_probe = _fresh_sqlite_status()
    private_expected = (
        sys.platform == "win32"
        and platform.machine().lower() in {"amd64", "x86_64"}
        and sys.maxsize > 2**32
    )
    with tempfile.TemporaryDirectory(prefix="world-engine-v560-runtime-") as temporary:
        path = Path(temporary) / "world_engine.sqlite3"
        engine = WorldEngine(path)
        initial = engine.create_save_slot("Release Runtime", idempotency_key="v560-runtime")
        replay = engine.create_save_slot("Release Runtime", idempotency_key="v560-runtime")
        engine.upsert_location(initial["campaign_id"], "start", "Start")
        engine.upsert_character(
            initial["campaign_id"],
            "hero",
            "Hero",
            level=1,
            hp=12,
            max_hp=12,
            ac=13,
            location="start",
        )
        engine.bind_save_slot_character(initial["slot_id"], "hero")
        del engine
        reopened = WorldEngine(path)
        resumed = reopened.resume_save_slot(initial["slot_id"], touch=False)
        with reopened._db() as db:
            schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
            integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            journal_mode = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            tables = {
                str(row["name"])
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        current_status = runtime_status()

    private_or_safe_fallback = (
        fresh_status.get("sqlite_version") == PINNED_VERSION
        and fresh_status.get("private_runtime_loaded") is True
        and fresh_status.get("wal_reset_fixed") is True
        if private_expected
        else fresh_status.get("journal_policy") in {"wal", "delete"}
        and (
            fresh_status.get("journal_policy") == "delete"
            or fresh_status.get("wal_reset_fixed") is True
        )
    )
    checks = {
        "schema_27": schema_version == SCHEMA_VERSION == WorldEngine.SCHEMA_VERSION,
        "private_dll_present": dll.is_file(),
        "private_dll_hash": dll_hash == PINNED_DLL_SHA256,
        "fresh_runtime_probe": fresh_probe["passed"],
        "private_3_53_4_or_safe_fallback": private_or_safe_fallback,
        "journal_policy_applied": journal_mode == current_status["journal_policy"],
        "new_runtime_tables": RUNTIME_TABLES <= tables,
        "idempotent_save_create": replay["slot_id"] == initial["slot_id"]
        and replay.get("idempotent_replay") is True,
        "resume_after_reopen": resumed.get("active_character", {}).get("id") == "hero",
        "integrity": integrity == "ok" and not foreign_keys,
    }
    return {
        "release": RELEASE,
        "checks": checks,
        "schema_version": schema_version,
        "sqlite": current_status,
        "fresh_sqlite": fresh_status,
        "fresh_probe": fresh_probe,
        "private_runtime_expected": private_expected,
        "private_dll_sha256": dll_hash,
        "journal_mode": journal_mode,
        "missing_runtime_tables": sorted(RUNTIME_TABLES - tables),
        "integrity": integrity,
        "passed": all(checks.values()),
    }


def _lifecycle_probe() -> dict[str, Any]:
    """Exercise app lifecycle only after installing disposable data routes."""

    environment_keys = (
        "LOCALAPPDATA",
        "APPDATA",
        "XDG_DATA_HOME",
        "WORLD_ENGINE_DATA_DIR",
        "WORLD_ENGINE_DB",
        "WORLD_ENGINE_PYTEST_DATA_DIR",
    )
    previous_environment = {key: os.environ.get(key) for key in environment_keys}
    previous_app = sys.modules.pop("app", None)
    with tempfile.TemporaryDirectory(prefix="world-engine-v560-lifecycle-") as temporary:
        state = Path(temporary)
        os.environ.update(
            {
                "LOCALAPPDATA": str(state / "local"),
                "APPDATA": str(state / "roaming"),
                "XDG_DATA_HOME": str(state / "xdg"),
                "WORLD_ENGINE_DATA_DIR": str(state / "data"),
                "WORLD_ENGINE_DB": str(state / "data" / "app-import.sqlite3"),
                "WORLD_ENGINE_PYTEST_DATA_DIR": str(state / "pytest"),
            }
        )
        try:
            api = importlib.import_module("app")
            api.engine = WorldEngine(state / "public-lifecycle.sqlite3")
            created = api.resolve_turn(
                api.ResolveTurnRequest(
                    mode="new_game",
                    save_name="Release Chronicle",
                    idempotency_key="v560-new-game",
                )
            )
            bootstrapped = api.resolve_turn(
                api.ResolveTurnRequest(
                    campaign_id=created["campaign_id"],
                    save_slot_id=created["save_slot_id"],
                    mode="bootstrap",
                    campaign_setup=api.CampaignBootstrapRequest(
                        seed="v560-release-lifecycle",
                        namespace="release",
                        title="Release Chronicle",
                        premise="A courier begins an ordinary life in a changing port.",
                        tone="grounded adventure",
                        magic="rare but real",
                        player_name="Tala Reed",
                        player_concept="random level 1 human courier",
                        config=api.CampaignBootstrapConfig(**SMALL_CONFIG),
                    ),
                )
            )
            resumed = api.resolve_turn(
                api.ResolveTurnRequest(mode="resume", save_slot_id=created["save_slot_id"])
            )
            checks = {
                "new_game": created.get("status") == "slot_created",
                "bootstrap": bootstrapped.get("status") == "ready",
                "resume": resumed.get("status") == "ready",
                "same_save": {
                    created.get("save_slot_id"),
                    bootstrapped.get("save_slot_id"),
                    resumed.get("save_slot_id"),
                }
                == {created.get("save_slot_id")},
                "same_actor": resumed.get("actor_id") == bootstrapped.get("actor_id"),
            }
        finally:
            sys.modules.pop("app", None)
            if previous_app is not None:
                sys.modules["app"] = previous_app
            for key, value in previous_environment.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    checks["environment_restored"] = all(
        os.environ.get(key) == value for key, value in previous_environment.items()
    )
    checks["app_module_restored"] = sys.modules.get("app") is previous_app
    return {"release": RELEASE, "checks": checks, "passed": all(checks.values())}


def lifecycle_audit() -> dict[str, Any]:
    completed = isolation_core._run_isolated(
        [sys.executable, "-c", LIFECYCLE_PROBE_CODE], cwd=ROOT, timeout=600
    )
    gate = _gate(completed)
    try:
        result = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        result = {
            "release": RELEASE,
            "checks": {"probe_result": False},
            "passed": False,
        }
    result["subprocess"] = gate
    result["isolated_app_import"] = True
    result["passed"] = bool(result.get("passed") and gate["passed"])
    return result


def critical_features_audit() -> dict[str, Any]:
    missing = [name for name in CRITICAL_FEATURE_TESTS if not (ROOT / name).is_file()]
    if missing:
        return {
            "release": RELEASE,
            "tests": list(CRITICAL_FEATURE_TESTS),
            "missing": missing,
            "executed": False,
            "passed": False,
        }
    completed = package_v560._run_pytest(ROOT, ["-q", *CRITICAL_FEATURE_TESTS])
    return {
        "release": RELEASE,
        "tests": list(CRITICAL_FEATURE_TESTS),
        "missing": [],
        "executed": True,
        **_gate(completed),
    }


def isolation_audit() -> dict[str, Any]:
    from scripts import release_verify_v550 as inherited_verifier

    result = inherited_verifier.isolation_audit()
    return {**result, "release": RELEASE, "inherited_gate": "5.5.2 import/store isolation"}


def run_audits() -> dict[str, dict[str, Any]]:
    return {
        "identity": identity_audit(),
        "openapi": openapi_audit(),
        "runtime": runtime_audit(),
        "lifecycle": lifecycle_audit(),
        "critical_features": critical_features_audit(),
        "context_capacity": context_capacity_audit(),
        "isolation": isolation_audit(),
    }


def context_capacity_audit() -> dict[str, Any]:
    from scripts.release_verify_v520 import context_capacity_audit as audit

    relative = "benchmarks/WORLD_ENGINE_V560_CONTEXT_CAPACITY.json"
    result = audit(receipt_path=relative)
    receipt = json.loads((ROOT / relative).read_text(encoding="utf-8"))
    result["checks"]["nonempty_sample_coverage"] = _context_sample_coverage(receipt)
    result["passed"] = all(result["checks"].values())
    return {**result, "release": RELEASE}


def _context_sample_coverage(receipt: dict[str, Any]) -> bool:
    profiles = receipt.get("profiles") or {}
    if set(profiles) != {"player_overview", "player_rules_check", "player_multi_system"}:
        return False
    budgets = [4_000, 8_000, 14_000, 30_000, 60_000]
    for rows in profiles.values():
        if not isinstance(rows, list) or len(rows) != len(budgets):
            return False
        if sorted(row.get("budget_chars", -1) for row in rows) != budgets:
            return False
        maximum = next(row for row in rows if row["budget_chars"] == 60_000)
        if (maximum.get("status") != "compiled"
                or not isinstance(maximum.get("authorized_count"), int)
                or maximum["authorized_count"] <= 0
                or maximum.get("included_count") != maximum["authorized_count"]):
            return False
        for row in rows:
            if row.get("status") == "rejected":
                if not row.get("error"):
                    return False
                continue
            if row.get("status") != "compiled" or not all(row.get(key) is True for key in (
                "exact_char_accounting", "confidentiality_pass", "deterministic_digest",
                "deterministic_context",
            )):
                return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    # Build the fixed output inventory without running any audit twice.
    audit_names = ("identity", "openapi", "runtime", "lifecycle", "critical_features", "context_capacity", "isolation")
    outputs = [args.output_dir / f"WORLD_ENGINE_V560_{name.upper()}_AUDIT.json" for name in audit_names]
    summary_path = args.output_dir / "WORLD_ENGINE_V560_RELEASE_AUDIT.json"
    existing = [str(path) for path in (*outputs, summary_path) if path.exists()]
    if existing:
        raise SystemExit(f"Refusing to overwrite existing audit outputs: {existing}")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audits = run_audits()
    for name, result in audits.items():
        _write(args.output_dir / f"WORLD_ENGINE_V560_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "strict identity/OpenAPI, schema/private-SQLite policy, public lifecycle, emergent features, and isolation",
        "audits": {name: result["passed"] for name, result in audits.items()},
        "all_gates_executed": all(
            name != "critical_features" or bool(result.get("executed"))
            for name, result in audits.items()
        ),
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
    }
    summary["passed"] = summary["all_gates_executed"] and all(summary["audits"].values())
    _write(summary_path, summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
