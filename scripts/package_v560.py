#!/usr/bin/env python3
"""Build and independently verify the hash-authorized World Engine 5.6.0 ZIP.

Unlike historical packagers, this release may include reviewed files that are
not yet Git-tracked.  A caller-supplied JSON object maps every packaged POSIX
relative path to its SHA-256 digest.  Git still defines the mandatory baseline;
the manifest is the explicit authority for additional files.
"""

from __future__ import annotations

import argparse
import compileall
import json
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import package_v470 as package_core
from scripts import package_v540 as isolation_core
from scripts import package_v550 as inherited

RELEASE = "5.6.0"
PACKAGE_ROOT = "world_engine_v5_6_0_EMERGENT_LIFE_WINDOWS_FULL"
PACKAGE_NAME = PACKAGE_ROOT + ".zip"
HANDOFF_NAME = "WORLD_ENGINE_V560_HANDOFF.json"
AUDIT_DIR_NAME = "WORLD_ENGINE_V560_AUDITS"
FULL_SUITE_TIMEOUT_SECONDS = max(3_600, inherited.FULL_SUITE_TIMEOUT_SECONDS)
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PUBLIC_ENV_TEMPLATE_LINES = (
    "WORLD_ENGINE_API_KEY=replace-with-a-long-random-secret",
    "WORLD_ENGINE_PUBLIC_URL=https://YOUR-HOST",
)

REQUIRED_RELEASE_METADATA = (
    "CUSTOM_GPT_INSTRUCTIONS_V560.txt",
    "V5_6_0_CHANGELOG.md",
    "BUILD_REPORT_V560.md",
    "RELEASE_QA_REPORT_V560.md",
    "benchmarks/WORLD_ENGINE_V560_CONTEXT_CAPACITY.json",
)
REQUIRED_NEW_MODULES = (
    "world_engine/activities.py",
    "world_engine/construction.py",
    "world_engine/institutions.py",
    "world_engine/public_institutions.py",
    "world_engine/training.py",
    "world_engine/knowledge_transfer.py",
    "world_engine/life_calendar.py",
    "world_engine/living_defaults.py",
    "world_engine/organizations.py",
    "world_engine/sqlite_guard.py",
    "world_engine/sqlite_runtime.py",
    "world_engine/vendor/sqlite/README.md",
    "world_engine/vendor/sqlite/windows-x64/sqlite3.dll",
)
REQUIRED_NEW_TESTS = (
    "tests/test_agency_appraisal_prefetch.py",
    "tests/test_emergent_activity_interruptions.py",
    "tests/test_emergent_activity_review_extra.py",
    "tests/test_emergent_agency_incapacity.py",
    "tests/test_emergent_agency_integration.py",
    "tests/test_emergent_agency_unit.py",
    "tests/test_emergent_authoring_embedding.py",
    "tests/test_emergent_combined_world.py",
    "tests/test_emergent_construction.py",
    "tests/test_emergent_construction_review.py",
    "tests/test_emergent_demographic_generation.py",
    "tests/test_emergent_demographics.py",
    "tests/test_emergent_employment.py",
    "tests/test_emergent_employment_contract.py",
    "tests/test_emergent_employment_integration.py",
    "tests/test_emergent_generated_employment.py",
    "tests/test_emergent_institution_agency_integration.py",
    "tests/test_emergent_institution_missions.py",
    "tests/test_emergent_institution_review_extra.py",
    "tests/test_emergent_knowledge_transfer.py",
    "tests/test_emergent_life_calendar.py",
    "tests/test_emergent_mechanism_audit_budget.py",
    "tests/test_emergent_mission_review.py",
    "tests/test_emergent_mission_scope_review.py",
    "tests/test_emergent_month_integration.py",
    "tests/test_emergent_new_game_defaults.py",
    "tests/test_emergent_organization_agency.py",
    "tests/test_emergent_population_embedding.py",
    "tests/test_emergent_provider_isolation.py",
    "tests/test_emergent_public_institutions.py",
    "tests/test_emergent_training.py",
    "tests/test_organizations.py",
    "tests/test_sqlite_runtime_policy.py",
    "tests/test_v560_release_package.py",
    "tests/test_v560_headless_affordance.py",
    "tests/test_v560_affordance_review.py",
)
REQUIRED_NEW_DOCUMENTATION = (
    "EMERGENT_LIFE_UPDATE_PLAN.md",
    "docs/CPU_SCALABLE_WORLD_RESEARCH_REVIEW.md",
    "docs/CPU_SCHEDULER_HARDENING_VERIFICATION.md",
    "docs/EMERGENT_AGENCY_PHASE1_VERIFICATION.md",
    "docs/EMERGENT_INSTITUTION_ADAPTER_CONTRACTS.md",
    "docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md",
    "docs/EMERGENT_LIFE_GAP_LEDGER.md",
    "docs/EMERGENT_LIFE_IMPLEMENTATION_STATUS.md",
    "docs/EMERGENT_WORLD_GUIDANCE_RECONCILIATION.md",
    "reviews/emergent_life_v1/combined_world_qualification.json",
)
REQUIRED_REVIEWED_NEW_FILES = tuple(
    dict.fromkeys(
        (
            *REQUIRED_RELEASE_METADATA,
            *REQUIRED_NEW_MODULES,
            *REQUIRED_NEW_TESTS,
            *REQUIRED_NEW_DOCUMENTATION,
            "scripts/package_v560.py",
            "scripts/release_verify_v560.py",
        )
    )
)

FORBIDDEN_SUFFIXES = frozenset({".db", ".pyc", ".shm", ".sqlite", ".sqlite3", ".wal"})
FORBIDDEN_PRIVATE_NAMES = frozenset(
    {
        ".env",
        "auth.json",
        "credentials.json",
        "launcher_config.json",
        "private_config.json",
        "secrets.json",
    }
)
PYTEST_BOOTSTRAP_CODE = (
    "import world_engine;import json,pytest,sys;"
    "raise SystemExit(pytest.main(json.loads(sys.argv[1])))"
)
IMPORT_PROVENANCE_CODE = (
    "import world_engine;"
    "import json,pathlib,app,mapwright,scripts.release_verify_v560 as r;"
    "from world_engine.sqlite_runtime import runtime_status;"
    "root=pathlib.Path.cwd().resolve();"
    "paths=[pathlib.Path(app.__file__).resolve(),pathlib.Path(world_engine.__file__).resolve(),pathlib.Path(r.__file__).resolve()];"
    "ok=all(p==root or root in p.parents for p in paths);"
    "status=runtime_status();"
    "passed=ok and mapwright.__version__=='0.27.1';"
    "print(json.dumps({'root':str(root),'paths':[str(p) for p in paths],'mapwright_version':mapwright.__version__,'sqlite':status,'passed':passed}));"
    "raise SystemExit(0 if passed else 1)"
)


class SourceManifestError(ValueError):
    """The explicit source authorization manifest is unsafe or incomplete."""


def _gate(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return inherited._gate(completed)


def archive_member_manifest(zip_path: Path) -> dict[str, Any]:
    return inherited.archive_member_manifest(zip_path)


def _run_isolated(
    command: list[str], *, cwd: Path, timeout: int
) -> subprocess.CompletedProcess[str]:
    return isolation_core._run_isolated(command, cwd=cwd, timeout=timeout)


def _json_object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SourceManifestError(f"Duplicate source-manifest path: {key!r}")
        result[key] = value
    return result


def _forbidden_reason(relative: PurePosixPath) -> str | None:
    parts = tuple(part.casefold() for part in relative.parts)
    forbidden_parts = {part.casefold() for part in package_core.FORBIDDEN_PACKAGE_PARTS}
    if forbidden_parts.intersection(parts):
        return "forbidden local/generated directory"
    name = relative.name.casefold()
    if (name == ".env" or name.startswith(".env.")) and relative.as_posix() != ".env.example":
        return "environment file"
    if name in FORBIDDEN_PRIVATE_NAMES or name.endswith(("_private.json", "_secrets.json")):
        return "private configuration"
    if relative.suffix.casefold() in FORBIDDEN_SUFFIXES:
        return "database or generated file"
    return None


def _canonical_relative_path(raw: str) -> PurePosixPath:
    if not isinstance(raw, str) or not raw or "\\" in raw or ":" in raw:
        raise SourceManifestError(f"Non-canonical source path: {raw!r}")
    relative = PurePosixPath(raw)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise SourceManifestError(f"Unsafe source path: {raw!r}")
    if relative.as_posix() != raw:
        raise SourceManifestError(f"Non-canonical source path: {raw!r}")
    reason = _forbidden_reason(relative)
    if reason:
        raise SourceManifestError(f"Forbidden source path ({reason}): {raw}")
    return relative


def _assert_regular_unlinked_file(root: Path, relative: PurePosixPath) -> Path:
    root = root.resolve()
    current = root
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError as exc:
            raise SourceManifestError(f"Manifest source is missing: {relative.as_posix()}") from exc
        attributes = int(getattr(info, "st_file_attributes", 0))
        if stat.S_ISLNK(info.st_mode) or attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise SourceManifestError(f"Symlinks/reparse points are forbidden: {relative.as_posix()}")
    resolved = current.resolve(strict=True)
    if root not in resolved.parents or not resolved.is_file():
        raise SourceManifestError(f"Manifest source escapes the package root: {relative.as_posix()}")
    return resolved


def read_source_manifest(path: Path) -> dict[str, str]:
    try:
        value = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_json_object_without_duplicates,
        )
    except SourceManifestError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SourceManifestError(f"Could not read source manifest: {exc}") from exc
    if not isinstance(value, dict):
        raise SourceManifestError("Source manifest must be one JSON object")
    for name, digest in value.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
            raise SourceManifestError(f"Invalid SHA-256 entry for source path: {name!r}")
    return dict(value)


def validate_source_manifest(
    path: Path,
    *,
    root: Path = ROOT,
    tracked_files: Iterable[Path] | None = None,
    required_files: Iterable[str] = REQUIRED_REVIEWED_NEW_FILES,
) -> dict[str, str]:
    manifest = read_source_manifest(path)
    tracked = {
        PurePosixPath(item.as_posix()).as_posix()
        for item in (package_core.tracked_files() if tracked_files is None else tracked_files)
    }
    required = set(required_files)
    missing_tracked = sorted(tracked - set(manifest))
    missing_required = sorted(required - set(manifest))
    if missing_tracked or missing_required:
        raise SourceManifestError(
            f"Source manifest omissions: tracked={missing_tracked}, required={missing_required}"
        )

    casefolded: dict[str, str] = {}
    identities: dict[tuple[int, int], str] = {}
    for raw in manifest:
        relative = _canonical_relative_path(raw)
        folded = raw.casefold()
        if folded in casefolded and casefolded[folded] != raw:
            raise SourceManifestError(f"Case-colliding source paths: {casefolded[folded]!r}, {raw!r}")
        casefolded[folded] = raw
        source = _assert_regular_unlinked_file(root, relative)
        info = source.stat()
        identity = (int(info.st_dev), int(info.st_ino))
        if identity in identities and identities[identity] != raw:
            raise SourceManifestError(f"Two manifest paths identify the same file: {identities[identity]!r}, {raw!r}")
        identities[identity] = raw

    verify_manifest_hashes(manifest, root=root)
    return dict(sorted(manifest.items()))


def verify_manifest_hashes(manifest: dict[str, str], *, root: Path = ROOT) -> dict[str, str]:
    actual: dict[str, str] = {}
    identities: dict[tuple[int, int], str] = {}
    for raw, expected in manifest.items():
        relative = _canonical_relative_path(raw)
        source = _assert_regular_unlinked_file(root, relative)
        if raw == ".env.example" and source.read_text(encoding="utf-8").splitlines() != list(PUBLIC_ENV_TEMPLATE_LINES):
            raise SourceManifestError("The public environment template must contain only its reviewed placeholders")
        info = source.stat()
        identity = (int(info.st_dev), int(info.st_ino))
        if identity in identities and identities[identity] != raw:
            raise SourceManifestError(
                f"Two manifest paths identify the same file: {identities[identity]!r}, {raw!r}"
            )
        identities[identity] = raw
        digest = package_core.sha256_file(source)
        if digest != expected:
            raise SourceManifestError(
                f"Source hash mismatch for {raw}: expected {expected}, got {digest}"
            )
        actual[raw] = digest
    return dict(sorted(actual.items()))


def git_state() -> dict[str, Any]:
    head = package_core.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=60
    ).stdout.strip()
    porcelain = package_core.run(
        ["git", "status", "--porcelain=v1", "-uall"], cwd=ROOT, timeout=60
    ).stdout.rstrip("\r\n")
    return {
        "head": head,
        "porcelain": porcelain,
    }


def run_import_provenance(tree: Path) -> subprocess.CompletedProcess[str]:
    return _run_isolated([sys.executable, "-c", IMPORT_PROVENANCE_CODE], cwd=tree, timeout=120)


def _run_pytest(tree: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    return _run_isolated(
        [sys.executable, "-c", PYTEST_BOOTSTRAP_CODE, json.dumps(arguments)],
        cwd=tree,
        timeout=FULL_SUITE_TIMEOUT_SECONDS,
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _update_progress(path: Path, progress: dict[str, Any]) -> None:
    progress["updated_at"] = _utc_now()
    _atomic_json(path, progress)


def _failure_process(
    command: str, error: BaseException
) -> subprocess.CompletedProcess[str]:
    stdout = getattr(error, "stdout", "") or ""
    stderr = getattr(error, "stderr", "") or ""
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", errors="replace")
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    code = 124 if isinstance(error, subprocess.TimeoutExpired) else 125
    return subprocess.CompletedProcess(
        [command], code, str(stdout), str(stderr) + f"\n{type(error).__name__}: {error}\n"
    )


def _record_process_gate(
    name: str,
    runner: Callable[[], subprocess.CompletedProcess[str]],
    *,
    phase_dir: Path,
    progress_path: Path,
    progress: dict[str, Any],
) -> dict[str, Any]:
    stdout_path = phase_dir / f"{name}.stdout.log"
    stderr_path = phase_dir / f"{name}.stderr.log"
    stdout_path.touch()
    stderr_path.touch()
    progress["current_gate"] = name
    progress["current_gate_logs"] = {
        "stdout": stdout_path.name,
        "stderr": stderr_path.name,
    }
    _update_progress(progress_path, progress)
    try:
        completed = runner()
    except (OSError, subprocess.SubprocessError) as exc:
        completed = _failure_process(name, exc)
    stdout_path.write_text(completed.stdout or "", encoding="utf-8")
    stderr_path.write_text(completed.stderr or "", encoding="utf-8")
    receipt = {
        "executed": True,
        **_gate(completed),
        "stdout_log": stdout_path.name,
        "stderr_log": stderr_path.name,
        "stdout_bytes": stdout_path.stat().st_size,
        "stderr_bytes": stderr_path.stat().st_size,
    }
    _atomic_json(phase_dir / f"{name}.receipt.json", receipt)
    progress["gates"][name] = receipt
    _update_progress(progress_path, progress)
    return receipt


def _compile_approved_python(
    tree: Path, approved_files: Iterable[Path]
) -> dict[str, Any]:
    python_files = sorted(
        {Path(item.as_posix()) for item in approved_files if item.suffix.casefold() == ".py"},
        key=lambda item: item.as_posix(),
    )
    compiled: list[str] = []
    failed: list[str] = []
    for relative in python_files:
        source = tree / relative
        if source.is_file() and compileall.compile_file(str(source), quiet=1, force=True):
            compiled.append(relative.as_posix())
        else:
            failed.append(relative.as_posix())
    return {
        "executed": True,
        "passed": not failed and len(compiled) == len(python_files),
        "approved_python_files": len(python_files),
        "compiled_files": compiled,
        "failed_files": failed,
    }


def verify_tree(
    tree: Path,
    approved_files: Iterable[Path],
    *,
    audit_dir: Path,
    phase: str,
) -> dict[str, Any]:
    approved = sorted(
        {Path(_canonical_relative_path(item.as_posix()).as_posix()) for item in approved_files},
        key=lambda item: item.as_posix(),
    )
    for relative in approved:
        _assert_regular_unlinked_file(tree, PurePosixPath(relative.as_posix()))
    tests = [
        item.as_posix()
        for item in approved
        if item.parts and item.parts[0] == "tests" and item.name.startswith("test_") and item.suffix == ".py"
    ]
    phase_dir = audit_dir / phase
    if phase_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing gate evidence: {phase_dir}")
    phase_dir.mkdir(parents=True)
    progress_path = phase_dir / "progress.json"
    progress: dict[str, Any] = {
        "release": RELEASE,
        "phase": phase,
        "status": "running",
        "started_at": _utc_now(),
        "current_gate": "python_compilation",
        "approved_files": len(approved),
        "approved_tests": len(tests),
        "gates": {},
    }
    _update_progress(progress_path, progress)

    compilation = _compile_approved_python(tree, approved)
    _atomic_json(phase_dir / "python_compilation.receipt.json", compilation)
    progress["gates"]["python_compilation"] = compilation
    _update_progress(progress_path, progress)

    gates: dict[str, dict[str, Any]] = {"python_compilation": compilation}
    junit_path = phase_dir / "full_pytest.junit.xml"
    progress["pytest_junit"] = junit_path.name
    _update_progress(progress_path, progress)
    runners: tuple[
        tuple[str, Callable[[], subprocess.CompletedProcess[str]]], ...
    ] = (
        ("import_provenance", lambda: run_import_provenance(tree)),
        (
            "full_pytest",
            lambda: _run_pytest(
                tree, ["-q", f"--junitxml={junit_path.resolve()}", *tests]
            ),
        ),
        (
            "static_five_action_audit",
            lambda: _run_isolated(
                [sys.executable, "scripts/static_openapi_surface_audit.py"],
                cwd=tree,
                timeout=120,
            ),
        ),
        (
            "release_verifier",
            lambda: _run_isolated(
                [
                    sys.executable,
                    "scripts/release_verify_v560.py",
                    "--output-dir",
                    str((phase_dir / "release_verifier").resolve()),
                ],
                cwd=tree,
                timeout=1_800,
            ),
        ),
        (
            "narrative_release_audit",
            lambda: _run_isolated(
                [
                    sys.executable,
                    "scripts/narrative_release_audit.py",
                    "--output",
                    str((phase_dir / "WORLD_ENGINE_V560_NARRATIVE_AUDIT.json").resolve()),
                    "--release",
                    RELEASE,
                ],
                cwd=tree,
                timeout=300,
            ),
        ),
        (
            "headless_month_qualification",
            lambda: _run_isolated(
                [
                    sys.executable,
                    "scripts/headless_life_qualification_v540.py",
                    "--output-dir",
                    str((phase_dir / "headless").resolve()),
                    "--seed",
                    "v560-package-month-gate",
                    "--horizon-days",
                    "30",
                ],
                cwd=tree,
                timeout=1_800,
            ),
        ),
    )
    for name, runner in runners:
        gates[name] = _record_process_gate(
            name,
            runner,
            phase_dir=phase_dir,
            progress_path=progress_path,
            progress=progress,
        )
        if name == "full_pytest":
            gates[name]["junit_xml"] = junit_path.name
            gates[name]["junit_exists"] = junit_path.is_file()
            gates[name]["passed"] = bool(
                gates[name]["passed"] and gates[name]["junit_exists"]
            )
            _atomic_json(phase_dir / f"{name}.receipt.json", gates[name])
            progress["gates"][name] = gates[name]
            _update_progress(progress_path, progress)

    passed = bool(tests) and all(
        gate["executed"] and gate["passed"] for gate in gates.values()
    )
    progress["status"] = "passed" if passed else "failed"
    progress["current_gate"] = None
    progress["finished_at"] = _utc_now()
    _update_progress(progress_path, progress)
    return {
        "passed": passed,
        "gates": gates,
        "approved_files": len(approved),
        "approved_tests": tests,
        "evidence_dir": (Path(audit_dir.name) / phase).as_posix(),
        "progress_receipt": (Path(phase) / progress_path.name).as_posix(),
        "pytest_junit": (Path(phase) / junit_path.name).as_posix(),
        "pytest_import_order": "world_engine imported before pytest",
        "qualification_scope": "only Python and test paths in the approved source manifest",
        "isolation_policy": "one temporary persistent-data root per child command",
    }


def verify_extracted(
    zip_path: Path, approved_files: Iterable[Path], *, audit_dir: Path
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="world-engine-v560-extracted-") as temporary:
        destination = Path(temporary)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(destination)
        return verify_tree(
            destination / PACKAGE_ROOT,
            approved_files,
            audit_dir=audit_dir,
            phase="extracted",
        )


def _output_paths(output_dir: Path) -> tuple[Path, Path]:
    return output_dir.resolve() / PACKAGE_NAME, output_dir.resolve() / HANDOFF_NAME


def ensure_outputs_absent(output_dir: Path) -> tuple[Path, Path]:
    zip_path, handoff_path = _output_paths(output_dir)
    existing = [str(path) for path in (zip_path, handoff_path) if path.exists()]
    if existing:
        raise FileExistsError(f"Refusing to overwrite existing release outputs: {existing}")
    return zip_path, handoff_path


def _abort_archive(zip_path: Path, message: str, details: Any | None = None) -> None:
    zip_path.unlink(missing_ok=True)
    suffix = "" if details is None else "\n" + json.dumps(details, indent=2, ensure_ascii=False)
    raise SystemExit(message + suffix)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    args = parser.parse_args()

    manifest_path = args.source_manifest.resolve()
    manifest_document_hash = package_core.sha256_file(manifest_path)
    manifest = validate_source_manifest(manifest_path)
    files = [Path(name) for name in manifest]
    initial_hashes = verify_manifest_hashes(manifest)
    initial_git = git_state()
    base_provenance = inherited.git_base_provenance()
    if not base_provenance["passed"]:
        raise SystemExit("Required World Engine 5.5.0 Git ancestry could not be verified.")
    try:
        zip_path, handoff_path = ensure_outputs_absent(args.output_dir)
    except FileExistsError as exc:
        raise SystemExit(str(exc)) from exc

    audit_dir = args.output_dir.resolve() / AUDIT_DIR_NAME
    if audit_dir.exists():
        raise SystemExit(f"Refusing to overwrite existing gate evidence: {audit_dir}")
    audit_dir.mkdir(parents=True)

    source_verification = verify_tree(
        ROOT, files, audit_dir=audit_dir, phase="source"
    )
    after_source_hashes = verify_manifest_hashes(manifest)
    if not source_verification["passed"]:
        raise SystemExit(
            "Source verification failed before packaging:\n"
            + json.dumps(source_verification, indent=2, ensure_ascii=False)
        )
    if after_source_hashes != initial_hashes:
        raise SystemExit("Manifest-authorized source changed during source verification.")

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    package_core.PACKAGE_ROOT = PACKAGE_ROOT
    package_core.build_archive(zip_path, files)
    archive_verification = package_core.verify_archive(zip_path, files)
    after_archive_hashes = verify_manifest_hashes(manifest)
    if not archive_verification["passed"]:
        _abort_archive(zip_path, "Archive verification failed.", archive_verification)
    if after_archive_hashes != initial_hashes:
        _abort_archive(zip_path, "Manifest-authorized source changed during archive construction.")

    member_manifest = archive_member_manifest(zip_path)
    extracted_verification = verify_extracted(
        zip_path, files, audit_dir=audit_dir
    )
    final_hashes = verify_manifest_hashes(manifest)
    final_git = git_state()
    stable = (
        final_hashes == initial_hashes
        and package_core.sha256_file(manifest_path) == manifest_document_hash
        and final_git["head"] == initial_git["head"]
        and final_git["porcelain"] == initial_git["porcelain"]
    )
    if not extracted_verification["passed"]:
        _abort_archive(zip_path, "Clean-extracted verification failed.", extracted_verification)
    if not stable:
        _abort_archive(zip_path, "Source or Git state changed during packaging.")

    handoff = {
        "handoff_version": "WE560-HANDOFF-1.0",
        "release": RELEASE,
        "package": zip_path.name,
        "package_root": PACKAGE_ROOT,
        "source_commit": initial_git["head"],
        "source_worktree_clean": not bool(initial_git["porcelain"]),
        "source_worktree_porcelain": initial_git["porcelain"].splitlines(),
        "source_stable_through_handoff": stable,
        "source_manifest_file": manifest_path.name,
        "source_manifest_sha256": manifest_document_hash,
        "source_file_sha256": initial_hashes,
        "source_files": len(files),
        "audit_evidence_dir": AUDIT_DIR_NAME,
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": package_core.sha256_file(zip_path),
        "source_verification": source_verification,
        "archive_verification": archive_verification,
        "archive_member_manifest": member_manifest,
        "accepted_base_provenance": base_provenance,
        "extracted_verification": extracted_verification,
        "unverified_boundaries": [
            "live external GPT Builder configuration and private authentication settings",
            "actual Windows double-click and Service Control Manager execution",
            "live ngrok, Cloudflare, and Tailscale connectivity",
            "physical audio output and complete pywebview graphical behavior",
            "native image generation",
        ],
        "passed": True,
    }
    handoff_path.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(handoff, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
