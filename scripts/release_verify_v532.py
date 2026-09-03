#!/usr/bin/env python3
"""Generate World Engine 5.3.2 startup-recovery release audits."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import world_engine_companion as companion
import world_engine_startup as startup
from scripts import release_verify_v530 as inherited

RELEASE = "5.3.2"
REQUIRED_FILES = (
    "CUSTOM_GPT_INSTRUCTIONS_V532.txt",
    "scripts/startup_recovery_probe_v532.py",
    "scripts/schema_refresh_probe_v532.py",
    "scripts/release_verify_v532.py",
    "scripts/package_v532.py",
    "tests/test_v531_startup_recovery.py",
    "tests/test_v532_schema_refresh.py",
    "tests/test_v532_release_package.py",
    "V5_3_2_CHANGELOG.md",
    "BUGFIX_REPORT_V532.md",
    "BUILD_REPORT_V532.md",
)


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def identity_audit() -> dict[str, Any]:
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    companion_source = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    html = (ROOT / "companion_ui" / "index.html").read_text(encoding="utf-8")
    instructions = (ROOT / "CUSTOM_GPT_INSTRUCTIONS_V532.txt").read_text(encoding="utf-8")
    missing = [item for item in REQUIRED_FILES if not (ROOT / item).is_file()]
    checks = {
        "app_version": 'version="5.3.2"' in app_source,
        "receipt_version": 'ENGINE_VERSION = "5.3.2"' in app_source,
        "companion_version": "World Engine 5.3.2" in companion_source,
        "ui_version": "World Engine 5.3.2 Companion" in html,
        "startup_version": startup.VERSION == RELEASE,
        "active_instruction_file": companion._GPT_INSTRUCTIONS_FILE == "CUSTOM_GPT_INSTRUCTIONS_V532.txt",
        "instruction_version": "v5.3.2" in instructions,
        "instruction_limit": len(instructions.encode("utf-8")) <= 8_000,
        "required_files": not missing,
    }
    return {
        "release": RELEASE,
        "instruction_sha256": hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
        "missing_files": missing,
        "checks": checks,
        "passed": all(checks.values()),
    }


def startup_audit() -> dict[str, Any]:
    startup_source = (ROOT / "world_engine_startup.py").read_text(encoding="utf-8")
    bat = (ROOT / "START_WORLD_ENGINE.bat").read_text(encoding="utf-8")
    vbs = (ROOT / "START_WORLD_ENGINE.vbs").read_text(encoding="utf-8")
    active_sources = "\n".join(
        (ROOT / item).read_text(encoding="utf-8")
        for item in (
            "world_engine_startup.py",
            "START_WORLD_ENGINE.bat",
            "START_WORLD_ENGINE.vbs",
            "launcher.py",
            "world_engine_permanent_endpoint.py",
            "INSTALL_PERMANENT_ENDPOINT.bat",
            "INSTALL_PERMANENT_ENDPOINT_V399.py",
            "INSTALL_PERMANENT_ENDPOINT_V400.py",
            "app.py",
            "world_engine_companion.py",
            "companion_ui/index.html",
            "openapi_actions.json",
            "world_engine/turn_policy.py",
        )
    )
    probe = subprocess.run(
        [sys.executable, "scripts/startup_recovery_probe_v532.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    checks = {
        "missing_pip_recovery": all(
            marker in startup_source
            for marker in ("pip_check", '"ensurepip", "--upgrade", "--default-pip"', "dependency_install.log")
        ),
        "post_install_import_check": startup_source.count("_runtime_probe(import_command, timeout=30)") >= 2,
        "bat_no_stale_block_expansion": "if %errorlevel%" not in bat.casefold() and "set RC=%errorlevel%" not in bat,
        "bat_preserves_exit": 'set "RC=%errorlevel%"' in bat and "exit /b %RC%" in bat,
        "vbs_visible_bootstrap": 'shell.Run Chr(34) & batch & Chr(34), 1, False' in vbs,
        "vbs_failure_notice": "MsgBox" in vbs and "WORLD_ENGINE_VBS_SYNTAX_ONLY" in vbs,
        "active_surfaces_current": all(old not in active_sources for old in ("5.1.1", "5.3.0", "5.3.1")),
        "bat_current": "World Engine 5.3.2" in bat,
        "vbs_current": "World Engine 5.3.2 startup failed" in vbs,
        "startup_current": 'VERSION = "5.3.2"' in startup_source,
        "live_pipless_probe": probe.returncode == 0,
    }
    return {
        "release": RELEASE,
        "checks": checks,
        "probe_exit_code": probe.returncode,
        "probe_output_tail": (probe.stdout + probe.stderr)[-4_000:],
        "passed": all(checks.values()),
    }


def schema_refresh_audit() -> dict[str, Any]:
    probe = subprocess.run(
        [sys.executable, "scripts/schema_refresh_probe_v532.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    try:
        evidence = json.loads(probe.stdout)
    except (TypeError, ValueError):
        evidence = {"passed": False, "error": "probe did not return JSON"}
    return {
        "release": RELEASE,
        "probe_exit_code": probe.returncode,
        "evidence": evidence,
        "probe_stderr_tail": probe.stderr[-2_000:],
        "passed": probe.returncode == 0 and evidence.get("passed") is True,
    }

def run_audits() -> dict[str, dict[str, Any]]:
    inherited.RELEASE = RELEASE
    return {
        "identity": identity_audit(),
        "openapi": inherited.openapi_audit(),
        "setup_boundary": inherited.setup_boundary_audit(),
        "runtime": inherited.runtime_audit(),
        "startup": startup_audit(),
        "schema_refresh": schema_refresh_audit(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audits = run_audits()
    for name, result in audits.items():
        _write(args.output_dir / f"WORLD_ENGINE_V532_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "release audits, real pip-less-venv startup probe, and real stale-schema refresh probe",
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
        "audits": {name: result["passed"] for name, result in audits.items()},
    }
    summary["passed"] = all(summary["audits"].values())
    _write(args.output_dir / "WORLD_ENGINE_V532_RELEASE_AUDIT.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
