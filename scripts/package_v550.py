#!/usr/bin/env python3
"""Build and independently verify the full World Engine 5.5.2 Windows ZIP."""

from __future__ import annotations

import argparse
import compileall
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import package_v470 as package_core
from scripts import package_v540 as inherited

RELEASE = "5.5.2"
PACKAGE_ROOT = "world_engine_v5_5_2_RELEASE_QA_HARDENED_WINDOWS_FULL"
PACKAGE_NAME = PACKAGE_ROOT + ".zip"
HANDOFF_NAME = "WORLD_ENGINE_V552_HANDOFF.json"
FULL_SUITE_TIMEOUT_SECONDS = max(3_600, inherited.FULL_SUITE_TIMEOUT_SECONDS)
ACCEPTED_BASE_COMMIT = "328114612138a6d044fa6fdb3793bde6781f3a56"
IMPORT_PROVENANCE_CODE = (
    "import json,pathlib,app,world_engine,mapwright,scripts.release_verify_v550 as r;"
    "root=pathlib.Path.cwd().resolve();"
    "paths=[pathlib.Path(app.__file__).resolve(),pathlib.Path(world_engine.__file__).resolve(),pathlib.Path(r.__file__).resolve()];"
    "ok=all(p==root or root in p.parents for p in paths);"
    "print(json.dumps({'root':str(root),'paths':[str(p) for p in paths],'mapwright_version':mapwright.__version__,'passed':ok and mapwright.__version__=='0.27.1'}));"
    "raise SystemExit(0 if ok and mapwright.__version__=='0.27.1' else 1)"
)

V550_CRITICAL_FILES = (
    ".gitignore",
    "START_WORLD_ENGINE.bat",
    "START_WORLD_ENGINE.vbs",
    "world_engine_startup.py",
    "world_engine_permanent_endpoint.py",
    "world_engine_companion.py",
    "companion_ui/index.html",
    "companion_ui/app.js",
    "companion_ui/app.css",
    "app.py",
    "openapi_actions.json",
    "requirements.txt",
    "CUSTOM_GPT_INSTRUCTIONS_V550.txt",
    "CUSTOM_GPT_INSTRUCTIONS_V552.txt",
    "world_engine/spatial.py",
    "world_engine/procedural.py",
    "world_engine/engine.py",
    "world_engine/authoring.py",
    "world_engine/desktop.py",
    "tests/test_v550_spatial.py",
    "tests/test_v550_spatial_integration.py",
    "tests/test_v550_spatial_ui.py",
    "tests/test_v550_release_package.py",
    "tests/test_v551_chatgpt_contract_handoff.py",
    "tests/test_v551_headless_quest_policy.py",
    "tests/test_v552_scheduler_fairness.py",
    "tests/test_release_lifecycle_stress.py",
    "scripts/release_verify_v550.py",
    "scripts/package_v550.py",
    "SPATIAL_CARTOGRAPHY_V550.md",
    "THIRD_PARTY_NOTICES_V550.md",
    "V5_5_0_CHANGELOG.md",
    "BUILD_REPORT_V550.md",
    "BUGFIX_REPORT_V550.md",
    "V5_5_1_CHANGELOG.md",
    "BUGFIX_REPORT_V551.md",
    "V5_5_2_CHANGELOG.md",
    "BUGFIX_REPORT_V552.md",
    "RELEASE_QA_REPORT_V552.md",
    "RESEARCH_4X_REVIEW_V552.md",
    "README.md",
    "ONE_CLICK_README.txt",
)
CRITICAL_FILES = tuple(dict.fromkeys((*inherited.CRITICAL_FILES, *V550_CRITICAL_FILES)))


def _gate(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return inherited._gate(completed)


def archive_member_manifest(zip_path: Path) -> dict[str, Any]:
    return inherited.archive_member_manifest(zip_path)


def _run_isolated(command: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return inherited._run_isolated(command, cwd=cwd, timeout=timeout)


def git_base_provenance() -> dict[str, Any]:
    available = subprocess.run(
        ["git", "cat-file", "-e", f"{ACCEPTED_BASE_COMMIT}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    ).returncode == 0
    is_ancestor = available and subprocess.run(
        ["git", "merge-base", "--is-ancestor", ACCEPTED_BASE_COMMIT, "HEAD"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    ).returncode == 0
    subject = package_core.git_text("show", "-s", "--format=%s", ACCEPTED_BASE_COMMIT) if available else None
    return {
        "kind": "required_git_ancestry",
        "release": "5.5.0-base",
        "commit": ACCEPTED_BASE_COMMIT,
        "subject": subject,
        "available": available,
        "is_ancestor": is_ancestor,
        "passed": bool(available and is_ancestor and subject == "Add authoritative spatial cartography in 5.5.0"),
    }


def run_import_provenance(tree: Path) -> subprocess.CompletedProcess[str]:
    return _run_isolated([sys.executable, "-c", IMPORT_PROVENANCE_CODE], cwd=tree, timeout=120)


def verify_tree(tree: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v550-audits-") as temporary:
        audit_dir = Path(temporary)
        compilation = compileall.compile_dir(str(tree), quiet=1, force=True)
        import_provenance = run_import_provenance(tree)
        pytest_result = _run_isolated(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=tree,
            timeout=FULL_SUITE_TIMEOUT_SECONDS,
        )
        static_result = _run_isolated(
            [sys.executable, "scripts/static_openapi_surface_audit.py"],
            cwd=tree,
            timeout=120,
        )
        release_result = _run_isolated(
            [sys.executable, "scripts/release_verify_v550.py", "--output-dir", str(audit_dir)],
            cwd=tree,
            timeout=600,
        )
        narrative_result = _run_isolated(
            [
                sys.executable,
                "scripts/narrative_release_audit.py",
                "--output",
                str(audit_dir / "WORLD_ENGINE_V552_NARRATIVE_AUDIT.json"),
                "--release",
                RELEASE,
            ],
            cwd=tree,
            timeout=300,
        )
        headless_result = _run_isolated(
            [
                sys.executable,
                "scripts/headless_life_qualification_v540.py",
                "--output-dir",
                str(audit_dir / "headless"),
                "--seed",
                "v552-package-month-gate",
                "--horizon-days",
                "30",
            ],
            cwd=tree,
            timeout=1_800,
        )
        output = pytest_result.stdout + pytest_result.stderr
        passed_match = re.search(r"(\d+) passed", output)
        subtest_match = re.search(r"(\d+) subtests passed", output)
        passed = all(
            (
                compilation,
                import_provenance.returncode == 0,
                pytest_result.returncode == 0,
                static_result.returncode == 0,
                release_result.returncode == 0,
                narrative_result.returncode == 0,
                headless_result.returncode == 0,
            )
        )
        return {
            "passed": passed,
            "python_compilation": bool(compilation),
            "import_provenance": _gate(import_provenance),
            "pytest": {
                **_gate(pytest_result),
                "passed_tests": int(passed_match.group(1)) if passed_match else None,
                "passed_subtests": int(subtest_match.group(1)) if subtest_match else 0,
            },
            "static_action_audit": _gate(static_result),
            "release_verifier": _gate(release_result),
            "narrative_release_audit": _gate(narrative_result),
            "headless_month_qualification": _gate(headless_result),
            "clean_extract_scope": "all tracked tests; Git ancestry is source-proven and externally recorded",
        }


def verify_extracted(zip_path: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v550-extracted-") as temporary:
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
    base_provenance = git_base_provenance()
    if not base_provenance["passed"]:
        raise SystemExit("Required World Engine 5.5.0 Git ancestry could not be verified.")

    files = package_core.tracked_files()
    tracked_names = {path.as_posix() for path in files}
    missing = sorted(set(CRITICAL_FILES) - tracked_names)
    if missing:
        raise SystemExit(f"Critical package inputs are not tracked: {missing}")
    hashes = {name: package_core.sha256_file(ROOT / name) for name in CRITICAL_FILES}

    source_verification = verify_tree(ROOT)
    if not source_verification["passed"]:
        raise SystemExit("Source verification failed before packaging:\n" + json.dumps(source_verification, indent=2, ensure_ascii=False))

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
    extracted_verification = verify_extracted(zip_path) if archive_verification["passed"] else {"passed": False, "skipped": "archive verification failed"}

    final_commit = package_core.git_text("rev-parse", "HEAD")
    final_dirty = package_core.git_text("status", "--porcelain")
    final_hashes = {name: package_core.sha256_file(ROOT / name) for name in CRITICAL_FILES}
    stable = source_commit == final_commit and not final_dirty and hashes == final_hashes
    if not stable:
        zip_path.unlink(missing_ok=True)
        raise SystemExit("Source changed during packaging; incomplete ZIP removed.")

    handoff = {
        "handoff_version": "WE552-HANDOFF-1.0",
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
        "spatial_claim": "deterministic persisted player-safe procedural regional and local cartography; canonical settings require a separately authorized trusted pack",
        "unverified_boundaries": [
            "canonical Sword Coast or other publisher setting fidelity because no authorized data pack is bundled",
            "live external GPT Builder configuration and private authentication settings",
            "actual Windows double-click and Service Control Manager execution",
            "live ngrok, Cloudflare, and Tailscale connectivity",
            "physical audio output and complete pywebview graphical behavior",
            "native image generation",
        ],
    }
    handoff["passed"] = bool(source_verification["passed"] and archive_verification["passed"] and extracted_verification["passed"])
    handoff_path.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(handoff, indent=2, ensure_ascii=False))
    return 0 if handoff["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
