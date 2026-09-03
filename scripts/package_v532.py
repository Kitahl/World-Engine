#!/usr/bin/env python3
"""Build and independently verify the full World Engine 5.3.2 Windows ZIP."""

from __future__ import annotations

import argparse
import compileall
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import package_v470 as package_core
from scripts import package_v511 as provenance
from scripts import package_v531 as inherited

RELEASE = "5.3.2"
PACKAGE_ROOT = "world_engine_v5_3_2_SCHEMA_REFRESH_WINDOWS_FULL"
PACKAGE_NAME = PACKAGE_ROOT + ".zip"
HANDOFF_NAME = "WORLD_ENGINE_V532_HANDOFF.json"
FULL_SUITE_TIMEOUT_SECONDS = inherited.FULL_SUITE_TIMEOUT_SECONDS

V532_CRITICAL_FILES = (
    ".gitignore",
    "START_WORLD_ENGINE.bat",
    "START_WORLD_ENGINE.vbs",
    "world_engine_startup.py",
    "launcher.py",
    "world_engine_permanent_endpoint.py",
    "INSTALL_PERMANENT_ENDPOINT.bat",
    "INSTALL_PERMANENT_ENDPOINT_V399.py",
    "INSTALL_PERMANENT_ENDPOINT_V400.py",
    "requirements.txt",
    "app.py",
    "world_engine/turn_policy.py",
    "world_engine_companion.py",
    "companion_ui/index.html",
    "companion_ui/app.js",
    "openapi_actions.json",
    "CUSTOM_GPT_INSTRUCTIONS_V532.txt",
    "tests/test_v400_automatic_startup.py",
    "tests/test_v440_local_first_startup.py",
    "tests/test_v510_bridge_surface.py",
    "tests/test_v510_static_ui.py",
    "tests/test_v531_startup_recovery.py",
    "tests/test_v532_schema_refresh.py",
    "tests/test_v532_release_package.py",
    "scripts/startup_recovery_probe_v531.py",
    "scripts/startup_recovery_probe_v532.py",
    "scripts/schema_refresh_probe_v532.py",
    "scripts/release_verify_v532.py",
    "scripts/package_v532.py",
    "V5_3_2_CHANGELOG.md",
    "BUILD_REPORT_V532.md",
    "BUGFIX_REPORT_V532.md",
    "README.md",
    "ONE_CLICK_README.txt",
)
CRITICAL_FILES = tuple(dict.fromkeys((*inherited.CRITICAL_FILES, *V532_CRITICAL_FILES)))


def _gate(completed: Any) -> dict[str, Any]:
    return inherited._gate(completed)


def archive_member_manifest(zip_path: Path) -> dict[str, Any]:
    return inherited.archive_member_manifest(zip_path)


def verify_tree(tree: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v532-audits-") as temporary:
        audit_dir = Path(temporary)
        compilation = compileall.compile_dir(str(tree), quiet=1, force=True)
        pytest_result = package_core.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=tree,
            check=False,
            timeout=FULL_SUITE_TIMEOUT_SECONDS,
        )
        static_result = package_core.run(
            [sys.executable, "scripts/static_openapi_surface_audit.py"],
            cwd=tree,
            check=False,
            timeout=120,
        )
        release_result = package_core.run(
            [sys.executable, "scripts/release_verify_v532.py", "--output-dir", str(audit_dir)],
            cwd=tree,
            check=False,
            timeout=600,
        )
        narrative_result = package_core.run(
            [
                sys.executable,
                "scripts/narrative_release_audit.py",
                "--output",
                str(audit_dir / "WORLD_ENGINE_V532_NARRATIVE_AUDIT.json"),
                "--release",
                RELEASE,
            ],
            cwd=tree,
            check=False,
            timeout=300,
        )
        startup_audit_path = audit_dir / "WORLD_ENGINE_V532_STARTUP_AUDIT.json"
        startup_recovery = (
            json.loads(startup_audit_path.read_text(encoding="utf-8"))
            if startup_audit_path.is_file()
            else {"passed": False, "error": "release verifier did not produce startup recovery evidence"}
        )
        schema_audit_path = audit_dir / "WORLD_ENGINE_V532_SCHEMA_REFRESH_AUDIT.json"
        schema_refresh = (
            json.loads(schema_audit_path.read_text(encoding="utf-8"))
            if schema_audit_path.is_file()
            else {"passed": False, "error": "release verifier did not produce schema refresh evidence"}
        )
        output = pytest_result.stdout + pytest_result.stderr
        passed_match = re.search(r"(\d+) passed", output)
        subtest_match = re.search(r"(\d+) subtests passed", output)
        passed = all(
            (
                compilation,
                pytest_result.returncode == 0,
                static_result.returncode == 0,
                release_result.returncode == 0,
                startup_recovery.get("passed") is True,
                schema_refresh.get("passed") is True,
                narrative_result.returncode == 0,
            )
        )
        return {
            "passed": passed,
            "python_compilation": bool(compilation),
            "pytest": {
                **_gate(pytest_result),
                "passed_tests": int(passed_match.group(1)) if passed_match else None,
                "passed_subtests": int(subtest_match.group(1)) if subtest_match else 0,
            },
            "static_action_audit": _gate(static_result),
            "release_verifier": _gate(release_result),
            "startup_recovery": startup_recovery,
            "schema_refresh": schema_refresh,
            "narrative_release_audit": _gate(narrative_result),
        }


def verify_extracted(zip_path: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v532-extracted-") as temporary:
        destination = Path(temporary)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(destination)
        return verify_tree(destination / PACKAGE_ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    dirty = package_core.git_text("status", "--porcelain")
    if dirty:
        raise SystemExit("Refusing to package a dirty worktree. Commit and verify first.")
    source_commit = package_core.git_text("rev-parse", "HEAD")
    files = package_core.tracked_files()
    tracked_names = {path.as_posix() for path in files}
    missing = sorted(set(CRITICAL_FILES) - tracked_names)
    if missing:
        raise SystemExit(f"Critical package inputs are not tracked: {missing}")
    hashes = {name: package_core.sha256_file(ROOT / name) for name in CRITICAL_FILES}

    base_provenance = provenance.accepted_base_provenance()
    if base_provenance["available"] and not base_provenance["sha256_matches_expected"]:
        raise SystemExit("Accepted-base archive SHA-256 does not match supplied provenance.")

    source_verification = verify_tree(ROOT)
    if not source_verification["passed"]:
        raise SystemExit(
            "Source verification failed before packaging:\n"
            + json.dumps(source_verification, indent=2, ensure_ascii=False)
        )

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / PACKAGE_NAME
    handoff_path = output_dir / HANDOFF_NAME
    existing = [str(path) for path in (zip_path, handoff_path) if path.exists()]
    if existing:
        raise SystemExit(f"Refusing to overwrite existing outputs: {existing}")

    package_core.PACKAGE_ROOT = PACKAGE_ROOT
    package_core.build_archive(zip_path, files)
    archive_verification = package_core.verify_archive(zip_path, files)
    member_manifest = archive_member_manifest(zip_path)
    extracted_verification = (
        verify_extracted(zip_path)
        if archive_verification["passed"]
        else {"passed": False, "skipped": "archive verification failed"}
    )

    final_commit = package_core.git_text("rev-parse", "HEAD")
    final_dirty = package_core.git_text("status", "--porcelain")
    final_hashes = {name: package_core.sha256_file(ROOT / name) for name in CRITICAL_FILES}
    stable = source_commit == final_commit and not final_dirty and hashes == final_hashes
    if not stable:
        zip_path.unlink(missing_ok=True)
        raise SystemExit("Source changed during packaging; incomplete ZIP removed.")

    handoff = {
        "handoff_version": "WE532-HANDOFF-1.0",
        "release": RELEASE,
        "package": zip_path.name,
        "package_root": PACKAGE_ROOT,
        "source_commit": source_commit,
        "source_worktree_clean": True,
        "source_stable_through_handoff": True,
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": package_core.sha256_file(zip_path),
        "tracked_source_files": len(files),
        "critical_file_sha256": hashes,
        "source_verification": source_verification,
        "archive_verification": archive_verification,
        "archive_member_manifest": member_manifest,
        "accepted_base_provenance": base_provenance,
        "extracted_verification": extracted_verification,
        "unverified_boundaries": [
            "live external GPT Builder configuration and private authentication settings",
            "continued stability of ChatGPT /g/<slug> and /gpts/editor URLs",
            "actual Windows double-click startup and Service Control Manager execution",
            "live ngrok, Cloudflare, and Tailscale connectivity",
            "physical clipboard/browser focus and complete assistive-technology behavior",
        ],
    }
    handoff["passed"] = bool(
        source_verification["passed"]
        and archive_verification["passed"]
        and extracted_verification["passed"]
    )
    handoff_path.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(handoff, indent=2, ensure_ascii=False))
    return 0 if handoff["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
