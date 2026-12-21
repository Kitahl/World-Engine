#!/usr/bin/env python3
"""Build and independently verify the full World Engine 5.4.0 Windows ZIP."""

from __future__ import annotations

import argparse
import compileall
import json
import os
import re
import shutil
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
from scripts import package_v532 as inherited

RELEASE = "5.4.0"
PACKAGE_ROOT = "world_engine_v5_4_0_SAVE_SLOTS_HEADLESS_QUALIFIED_WINDOWS_FULL"
PACKAGE_NAME = PACKAGE_ROOT + ".zip"
HANDOFF_NAME = "WORLD_ENGINE_V540_HANDOFF.json"
FULL_SUITE_TIMEOUT_SECONDS = max(3_600, inherited.FULL_SUITE_TIMEOUT_SECONDS)
ACCEPTED_BASE_COMMIT = "3d7005f33da6d3a604396ab573bc67a88f615871"
IMPORT_PROVENANCE_CODE = (
    "import json,pathlib,app,world_engine,webview.util,scripts.release_verify_v540 as r;"
    "root=pathlib.Path.cwd().resolve();"
    "paths=[pathlib.Path(app.__file__).resolve(),pathlib.Path(world_engine.__file__).resolve(),pathlib.Path(r.__file__).resolve()];"
    "ok=all(p==root or root in p.parents for p in paths);"
    "print(json.dumps({'root':str(root),'paths':[str(p) for p in paths],'pywebview':str(pathlib.Path(webview.util.__file__).resolve()),'passed':ok}));"
    "raise SystemExit(0 if ok else 1)"
)

V540_CRITICAL_FILES = (
    ".gitignore",
    "conftest.py",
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
    "CUSTOM_GPT_INSTRUCTIONS_V540.txt",
    "world_engine/save_slots.py",
    "world_engine/engine.py",
    "world_engine/authoring.py",
    "world_engine/rules.py",
    "tests/test_v540_save_slots.py",
    "tests/test_v540_test_isolation.py",
    "tests/test_v540_public_economy_population.py",
    "tests/test_v540_release_package.py",
    "tests/test_generated_starter_combat.py",
    "scripts/headless_life_qualification_v540.py",
    "scripts/release_verify_v540.py",
    "scripts/package_v540.py",
    "SAVE_SLOT_CONTRACT_V540.md",
    "V5_4_0_CHANGELOG.md",
    "BUILD_REPORT_V540.md",
    "BUGFIX_REPORT_V540.md",
    "HEADLESS_LIFE_QUALIFICATION_V540.md",
    "README.md",
    "ONE_CLICK_README.txt",
)
CRITICAL_FILES = tuple(dict.fromkeys((*inherited.CRITICAL_FILES, *V540_CRITICAL_FILES)))


def _gate(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return inherited._gate(completed)


def archive_member_manifest(zip_path: Path) -> dict[str, Any]:
    return inherited.archive_member_manifest(zip_path)


def _run_isolated(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    stdout_path: Path | None = None,
    stderr_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a verifier in disposable state and retain timeout/cleanup evidence.

    Optional sink paths are written by the child as it runs, so a long gate has
    durable output before it exits.  A timeout stops the exact child process
    tree before cleanup; cleanup failures are reported without replacing the
    original timeout outcome.
    """

    state = Path(tempfile.mkdtemp(prefix="world-engine-v540-command-"))
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONUNBUFFERED": "1",
            "PYTHONNOUSERSITE": "1",
            "LOCALAPPDATA": str(state / "local"),
            "APPDATA": str(state / "roaming"),
            "XDG_DATA_HOME": str(state / "xdg"),
            "WORLD_ENGINE_DATA_DIR": str(state / "data"),
            "WORLD_ENGINE_DB": str(state / "data" / "world_engine.sqlite3"),
            "WORLD_ENGINE_PYTEST_DATA_DIR": str(state / "pytest"),
        }
    )
    stdout_file = None
    stderr_file = None
    completed: subprocess.CompletedProcess[str] | None = None
    try:
        if stdout_path is not None:
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
            stdout_file = stdout_path.open("w", encoding="utf-8", errors="replace")
        if stderr_path is not None:
            stderr_path.parent.mkdir(parents=True, exist_ok=True)
            stderr_file = stderr_path.open("w", encoding="utf-8", errors="replace")
        popen_kwargs: dict[str, Any] = {
            "cwd": cwd,
            "env": env,
            "stdout": stdout_file if stdout_file is not None else subprocess.PIPE,
            "stderr": stderr_file if stderr_file is not None else subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        else:
            popen_kwargs["start_new_session"] = True
        process = subprocess.Popen(command, **popen_kwargs)
        timed_out = False
        termination_diagnostics: list[str] = []
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as timeout_error:
            timed_out = True
            stdout = timeout_error.output or ""
            stderr = timeout_error.stderr or ""
            if os.name == "nt":
                try:
                    stopped = subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=30,
                        check=False,
                    )
                    if stopped.returncode not in {0, 128}:
                        termination_diagnostics.append(
                            f"process-tree stop returned {stopped.returncode}"
                        )
                except (OSError, subprocess.SubprocessError) as exc:
                    termination_diagnostics.append(
                        f"process-tree stop failed ({type(exc).__name__})"
                    )
            else:
                try:
                    os.killpg(process.pid, 15)
                except OSError as exc:
                    termination_diagnostics.append(
                        f"process-group SIGTERM failed ({type(exc).__name__})"
                    )
            try:
                stdout, stderr = process.communicate(timeout=30)
            except subprocess.TimeoutExpired as graceful_error:
                stdout = graceful_error.output or stdout
                stderr = graceful_error.stderr or stderr
                try:
                    if os.name == "nt":
                        process.kill()
                    else:
                        os.killpg(process.pid, 9)
                except OSError as exc:
                    termination_diagnostics.append(
                        f"forced process-tree stop failed ({type(exc).__name__})"
                    )
                try:
                    stdout, stderr = process.communicate(timeout=10)
                except subprocess.TimeoutExpired as forced_error:
                    stdout = forced_error.output or stdout
                    stderr = forced_error.stderr or stderr
                    termination_diagnostics.append(
                        "process-tree output pipes remained open after forced stop"
                    )
                    for stream in (process.stdout, process.stderr):
                        if stream is not None:
                            stream.close()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        termination_diagnostics.append(
                            "direct child remained alive after forced stop"
                        )
        finally:
            if stdout_file is not None:
                stdout_file.close()
                stdout_file = None
            if stderr_file is not None:
                stderr_file.close()
                stderr_file = None
        if stdout_path is not None:
            stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
        if stderr_path is not None:
            stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        stderr = stderr or ""
        if timed_out:
            stderr += f"\nTimeoutExpired: isolated command exceeded {timeout} seconds\n"
            for diagnostic in termination_diagnostics:
                stderr += f"TimeoutCleanupDiagnostic: {diagnostic}\n"
        completed = subprocess.CompletedProcess(
            command,
            124 if timed_out else process.returncode,
            stdout or "",
            stderr,
        )
    except OSError as exc:
        completed = subprocess.CompletedProcess(
            command,
            125,
            "",
            f"{type(exc).__name__}: isolated command could not start (errno={exc.errno})\n",
        )
    finally:
        if stdout_file is not None:
            stdout_file.close()
        if stderr_file is not None:
            stderr_file.close()
        try:
            shutil.rmtree(state)
        except OSError as exc:
            cleanup = (
                "IsolationCleanupError: disposable command state could not be removed "
                f"({type(exc).__name__}, errno={exc.errno}, winerror={getattr(exc, 'winerror', None)})\n"
            )
            if completed is None:
                completed = subprocess.CompletedProcess(command, 125, "", cleanup)
            else:
                completed.stderr = (completed.stderr or "") + cleanup
                if completed.returncode == 0:
                    completed.returncode = 125
    assert completed is not None
    return completed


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
    subject = (
        package_core.git_text("show", "-s", "--format=%s", ACCEPTED_BASE_COMMIT)
        if available else None
    )
    return {
        "kind": "required_git_ancestry",
        "release": "5.3.2",
        "commit": ACCEPTED_BASE_COMMIT,
        "subject": subject,
        "available": available,
        "is_ancestor": is_ancestor,
        "passed": bool(available and is_ancestor and subject == "Fix 5.3.2 GPT Action schema refresh"),
    }


def run_import_provenance(tree: Path) -> subprocess.CompletedProcess[str]:
    return _run_isolated(
        [sys.executable, "-c", IMPORT_PROVENANCE_CODE],
        cwd=tree,
        timeout=120,
    )


def verify_tree(tree: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v540-audits-") as temporary:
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
            [sys.executable, "scripts/release_verify_v540.py", "--output-dir", str(audit_dir)],
            cwd=tree,
            timeout=300,
        )
        narrative_result = _run_isolated(
            [
                sys.executable,
                "scripts/narrative_release_audit.py",
                "--output",
                str(audit_dir / "WORLD_ENGINE_V540_NARRATIVE_AUDIT.json"),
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
                "v540-package-month-gate",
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
            "isolation_policy": {
                "passed": True,
                "per_command_temp_roots": True,
                "variables": [
                    "LOCALAPPDATA",
                    "APPDATA",
                    "XDG_DATA_HOME",
                    "WORLD_ENGINE_DATA_DIR",
                    "WORLD_ENGINE_DB",
                    "WORLD_ENGINE_PYTEST_DATA_DIR",
                ],
            },
        }


def verify_extracted(zip_path: Path) -> dict[str, Any]:
    destination = Path(tempfile.mkdtemp(prefix="world-engine-v540-extracted-"))
    verification: dict[str, Any] | None = None
    verification_error: BaseException | None = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(destination)
        verification = verify_tree(destination / PACKAGE_ROOT)
    except Exception as exc:  # noqa: BLE001 - cleanup must not mask the primary gate failure
        verification_error = exc
    try:
        shutil.rmtree(destination)
    except OSError as exc:
        cleanup = {
            "executed": True,
            "passed": False,
            "error": type(exc).__name__,
            "errno": exc.errno,
            "winerror": getattr(exc, "winerror", None),
        }
        if verification_error is not None:
            verification_error.add_note(
                "ExtractionCleanupError: extracted tree could not be removed "
                f"({type(exc).__name__}, errno={exc.errno}, winerror={getattr(exc, 'winerror', None)})"
            )
        elif verification is not None:
            verification["extraction_cleanup"] = cleanup
            verification["passed"] = False
    else:
        if verification is not None:
            verification["extraction_cleanup"] = {"executed": True, "passed": True}
    if verification_error is not None:
        raise verification_error
    assert verification is not None
    return verification


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    dirty = package_core.git_text("status", "--porcelain")
    if dirty:
        raise SystemExit("Refusing to package a dirty worktree. Commit and verify first.")
    source_commit = package_core.git_text("rev-parse", "HEAD")

    # Prove source authority before asking Git for the package inventory. A
    # cleanly extracted release deliberately has no .git directory; packager
    # fail-closed tests must therefore exercise the ancestry gate without
    # first dying in ``git ls-files``.
    base_provenance = git_base_provenance()
    if not base_provenance["passed"]:
        raise SystemExit("Required World Engine 5.3.2 Git ancestry could not be verified.")

    files = package_core.tracked_files()
    tracked_names = {path.as_posix() for path in files}
    missing = sorted(set(CRITICAL_FILES) - tracked_names)
    if missing:
        raise SystemExit(f"Critical package inputs are not tracked: {missing}")
    hashes = {name: package_core.sha256_file(ROOT / name) for name in CRITICAL_FILES}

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
        "handoff_version": "WE540-HANDOFF-1.0",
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
        "headless_qualification": {
            "report": "HEADLESS_LIFE_QUALIFICATION_V540.md",
            "scope": "authenticated player day plus one independently recorded bounded horizon simulation",
        },
        "unverified_boundaries": [
            "live external GPT Builder configuration and private authentication settings",
            "actual Windows double-click and Service Control Manager execution",
            "live ngrok, Cloudflare, and Tailscale connectivity",
            "physical audio output and complete pywebview graphical behavior",
            "native image generation",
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
