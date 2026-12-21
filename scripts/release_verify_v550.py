#!/usr/bin/env python3
"""Generate isolated World Engine 5.5.2 contract-handoff release audits."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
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

from scripts.release_verify_v540 import (
    EXPECTED_OPERATIONS,
    _operations,
    _unresolved_refs,
)
from world_engine import WorldEngine
from world_engine.desktop import DesktopProjectionKernel
from world_engine.spatial import MAPWRIGHT_VERSION, WESPACE_VERSION

RELEASE = "5.5.2"
REQUIRED_FILES = (
    "CUSTOM_GPT_INSTRUCTIONS_V552.txt",
    "SPATIAL_CARTOGRAPHY_V550.md",
    "THIRD_PARTY_NOTICES_V550.md",
    "scripts/release_verify_v550.py",
    "scripts/package_v550.py",
    "tests/test_v550_spatial.py",
    "tests/test_v550_spatial_integration.py",
    "tests/test_v550_spatial_ui.py",
    "tests/test_v550_release_package.py",
    "tests/test_v551_chatgpt_contract_handoff.py",
    "tests/test_v551_headless_quest_policy.py",
    "tests/test_v552_scheduler_fairness.py",
    "tests/test_release_lifecycle_stress.py",
    "V5_5_1_CHANGELOG.md",
    "BUGFIX_REPORT_V551.md",
    "V5_5_2_CHANGELOG.md",
    "BUGFIX_REPORT_V552.md",
    "RELEASE_QA_REPORT_V552.md",
    "RESEARCH_4X_REVIEW_V552.md",
)
SMALL_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def identity_audit() -> dict[str, Any]:
    sources = {
        "app": (ROOT / "app.py").read_text(encoding="utf-8"),
        "companion": (ROOT / "world_engine_companion.py").read_text(encoding="utf-8"),
        "ui": (ROOT / "companion_ui/index.html").read_text(encoding="utf-8"),
        "startup": (ROOT / "world_engine_startup.py").read_text(encoding="utf-8"),
        "instructions": (ROOT / "CUSTOM_GPT_INSTRUCTIONS_V552.txt").read_text(encoding="utf-8"),
    }
    missing = [item for item in REQUIRED_FILES if not (ROOT / item).is_file()]
    checks = {
        "app_version": 'version="5.5.2"' in sources["app"],
        "receipt_version": 'ENGINE_VERSION = "5.5.2"' in sources["app"],
        "companion_version": "World Engine 5.5.2" in sources["companion"],
        "ui_version": "World Engine 5.5.2 Companion" in sources["ui"],
        "startup_version": 'VERSION = "5.5.2"' in sources["startup"],
        "active_instruction": "CUSTOM_GPT_INSTRUCTIONS_V552.txt" in sources["companion"],
        "instruction_version": "v5.5.2" in sources["instructions"],
        "instruction_limit": len(sources["instructions"].encode("utf-8")) <= 16_000,
        "required_files": not missing,
    }
    return {
        "release": RELEASE,
        "checks": checks,
        "missing_files": missing,
        "instruction_bytes": len(sources["instructions"].encode("utf-8")),
        "instruction_sha256": hashlib.sha256(
            sources["instructions"].encode("utf-8")
        ).hexdigest(),
        "passed": all(checks.values()),
    }


def openapi_audit() -> dict[str, Any]:
    schema = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    operations = _operations(schema)
    request = schema["components"]["schemas"]["ResolveTurnRequest"]
    setup = schema["components"]["schemas"]["CampaignBootstrapRequest"]
    modes = set(request["properties"]["mode"].get("enum") or [])
    spatial_mode = setup["properties"]["spatial_mode"]
    checks = {
        "version": schema.get("info", {}).get("version") == RELEASE,
        "five_exact_operations": set(operations) == EXPECTED_OPERATIONS and len(operations) == 5,
        "lifecycle_modes": {"campaigns", "new_game", "resume", "bootstrap"} <= modes,
        "spatial_mode_exposed": set(spatial_mode.get("enum") or []) == {"original", "canonical"},
        "closed_setup": setup.get("additionalProperties") is False,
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
    with tempfile.TemporaryDirectory(prefix="world-engine-v550-runtime-") as temporary:
        path = Path(temporary) / "world_engine.sqlite3"
        engine = WorldEngine(path)
        engine.ensure_campaign("spatial_audit", "Spatial Audit")
        staged = engine.stage_generated_world(
            "spatial_audit",
            "v550_audit",
            "v550-release-spatial",
            SMALL_CONFIG,
            namespace="release",
            expected_revision=int(engine.get_campaign("spatial_audit")["revision"]),
            spatial_spec={"mode": "original", "width": 48, "height": 32},
        )
        valid = engine.author_validate("spatial_audit", "v550_audit")
        dry = engine.author_dry_run("spatial_audit", "v550_audit", days=1)
        promoted = engine.author_promote("spatial_audit", "v550_audit")
        actor_id = staged["generation"]["payload"]["characters"][0]["id"]
        projected = DesktopProjectionKernel(engine, "spatial_audit", actor_id).snapshot()
        spatial = projected.get("world_map", {}).get("spatial", {})
        del engine
        reopened = WorldEngine(path)
        with reopened._db() as db:
            schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
            integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            counts = {
                name: int(db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
                for name in (
                    "spatial_atlases",
                    "spatial_places",
                    "spatial_routes",
                    "spatial_local_maps",
                )
            }
        checks = {
            "dependency_pin": importlib.metadata.version("mapwright") == MAPWRIGHT_VERSION,
            "current_schema": schema_version == WorldEngine.SCHEMA_VERSION and schema_version >= 26,
            "validated": valid.get("valid") is True,
            "dry_run": dry.get("passed") is True,
            "promoted": promoted.get("status") == "promoted",
            "persisted": all(value > 0 for value in counts.values()),
            "authoritative_regional_svg": str(spatial.get("regional", {}).get("svg_text", "")).startswith("<svg"),
            "authoritative_local_svg": str(spatial.get("selected_local", {}).get("svg_text", "")).startswith("<svg"),
            "contract": spatial.get("contract") == WESPACE_VERSION,
            "integrity": integrity == "ok" and not foreign_keys,
        }
        return {
            "release": RELEASE,
            "checks": checks,
            "schema_version": schema_version,
            "counts": counts,
            "integrity": integrity,
            "passed": all(checks.values()),
        }


def isolation_audit() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v550-isolation-") as temporary:
        root = Path(temporary)
        env = os.environ.copy()
        env.pop("WORLD_ENGINE_DATA_DIR", None)
        env.pop("WORLD_ENGINE_DB", None)
        env["LOCALAPPDATA"] = str(root / "local")
        env["APPDATA"] = str(root / "roaming")
        env["WORLD_ENGINE_PYTEST_DATA_DIR"] = str(root / "pytest")
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/test_v550_spatial_integration.py"],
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
            "live_store_untouched": not live_candidate.exists(),
        }
        return {
            "release": RELEASE,
            "checks": checks,
            "stdout_tail": completed.stdout[-2000:],
            "stderr_tail": completed.stderr[-2000:],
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
        _write(args.output_dir / f"WORLD_ENGINE_V552_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "identity, GPT Action contract, WESPACE generation/persistence/projection, and isolation",
        "audits": {name: result["passed"] for name, result in audits.items()},
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
    }
    summary["passed"] = all(summary["audits"].values())
    _write(args.output_dir / "WORLD_ENGINE_V552_RELEASE_AUDIT.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
