"""Manifest safety and reusable release-gate contracts for World Engine 5.6.0."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts import narrative_release_audit, package_v560, release_verify_v560

REVIEWED_V570_CAPABILITY_COUNT = 40


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(path: Path, entries: dict[str, str]) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def _small_source(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    root = tmp_path / "source"
    root.mkdir()
    (root / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    (root / "reviewed.txt").write_text("reviewed\n", encoding="utf-8")
    entries = {
        "tracked.txt": _sha256(root / "tracked.txt"),
        "reviewed.txt": _sha256(root / "reviewed.txt"),
    }
    return root, _manifest(tmp_path / "source-manifest.json", entries), entries


def test_v560_manifest_accepts_tracked_and_explicit_reviewed_files(tmp_path: Path) -> None:
    root, manifest_path, entries = _small_source(tmp_path)
    loaded = package_v560.validate_source_manifest(
        manifest_path,
        root=root,
        tracked_files=[Path("tracked.txt")],
        required_files=("reviewed.txt",),
    )
    assert loaded == entries


@pytest.mark.parametrize(
    "unsafe",
    [
        "../escape.txt",
        "/absolute.txt",
        "C:/drive-escape.txt",
        "folder\\windows-alias.txt",
        "folder/../alias.txt",
        ".env",
        ".env.production",
        "nested/.env.example",
        "state.sqlite3",
        "credentials.json",
    ],
)
def test_v560_manifest_rejects_traversal_escape_and_private_state(
    tmp_path: Path, unsafe: str
) -> None:
    root = tmp_path / "source"
    root.mkdir()
    manifest_path = _manifest(tmp_path / "unsafe.json", {unsafe: "0" * 64})
    with pytest.raises(package_v560.SourceManifestError):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v560_manifest_rejects_symlinked_source(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private\n", encoding="utf-8")
    link = root / "linked.txt"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    manifest_path = _manifest(tmp_path / "symlink.json", {"linked.txt": _sha256(outside)})
    with pytest.raises(package_v560.SourceManifestError, match="Symlinks/reparse"):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v560_public_env_template_is_allowed_but_credentials_in_it_are_not(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    template = root / ".env.example"
    template.write_text("\n".join(package_v560.PUBLIC_ENV_TEMPLATE_LINES) + "\n", encoding="utf-8")
    manifest = _manifest(tmp_path / "source.json", {".env.example": _sha256(template)})
    assert package_v560.validate_source_manifest(
        manifest, root=root, tracked_files=[Path(".env.example")], required_files=()
    )
    template.write_text("WORLD_ENGINE_API_KEY=not-a-placeholder\n", encoding="utf-8")
    _manifest(manifest, {".env.example": _sha256(template)})
    with pytest.raises(package_v560.SourceManifestError, match="public environment template"):
        package_v560.validate_source_manifest(
            manifest, root=root, tracked_files=[Path(".env.example")], required_files=()
        )


def test_v560_manifest_rejects_hash_tamper(tmp_path: Path) -> None:
    root, manifest_path, _entries = _small_source(tmp_path)
    (root / "tracked.txt").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(package_v560.SourceManifestError, match="hash mismatch"):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[Path("tracked.txt")],
            required_files=("reviewed.txt",),
        )


@pytest.mark.parametrize(
    ("entries", "tracked", "required"),
    [
        ({"reviewed.txt"}, [Path("tracked.txt")], ("reviewed.txt",)),
        ({"tracked.txt"}, [Path("tracked.txt")], ("reviewed.txt",)),
    ],
)
def test_v560_manifest_rejects_tracked_or_reviewed_omission(
    tmp_path: Path,
    entries: set[str],
    tracked: list[Path],
    required: tuple[str, ...],
) -> None:
    root, _manifest_path, hashes = _small_source(tmp_path)
    manifest_path = _manifest(
        tmp_path / "omitted.json", {name: hashes[name] for name in entries}
    )
    with pytest.raises(package_v560.SourceManifestError, match="omissions"):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=tracked,
            required_files=required,
        )


def test_v560_manifest_rejects_duplicate_json_key(tmp_path: Path) -> None:
    manifest_path = tmp_path / "duplicate.json"
    manifest_path.write_text(
        '{"same.txt":"' + "0" * 64 + '","same.txt":"' + "1" * 64 + '"}',
        encoding="utf-8",
    )
    with pytest.raises(package_v560.SourceManifestError, match="Duplicate"):
        package_v560.read_source_manifest(manifest_path)


def test_v560_manifest_rejects_case_alias_double_file(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    source = root / "Same.txt"
    source.write_text("same\n", encoding="utf-8")
    digest = _sha256(source)
    manifest_path = _manifest(
        tmp_path / "case-alias.json", {"Same.txt": digest, "same.txt": digest}
    )
    with pytest.raises(package_v560.SourceManifestError, match="Case-colliding"):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v560_manifest_rejects_hardlink_double_file(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    first = root / "first.txt"
    second = root / "second.txt"
    first.write_text("same inode\n", encoding="utf-8")
    try:
        os.link(first, second)
    except OSError as exc:
        pytest.skip(f"hardlinks unavailable: {exc}")
    digest = _sha256(first)
    manifest_path = _manifest(
        tmp_path / "hardlink.json", {"first.txt": digest, "second.txt": digest}
    )
    with pytest.raises(package_v560.SourceManifestError, match="same file"):
        package_v560.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v560_openapi_gate_keeps_exactly_all_five_public_operations() -> None:
    result = release_verify_v560.openapi_audit()
    assert set(result["operations"]) == release_verify_v560.EXPECTED_OPERATIONS
    assert len(result["operations"]) == 5
    assert result["checks"]["five_exact_operations"] is True
    assert result["checks"]["refs_resolve"] is True


def test_v560_release_contract_is_strict_and_has_critical_new_files() -> None:
    assert package_v560.RELEASE == release_verify_v560.RELEASE == "5.6.0"
    assert release_verify_v560.SCHEMA_VERSION == 27
    assert package_v560.PACKAGE_NAME == package_v560.PACKAGE_ROOT + ".zip"
    assert package_v560.HANDOFF_NAME == "WORLD_ENGINE_V560_HANDOFF.json"
    required = set(package_v560.REQUIRED_NEW_MODULES) | {
        "scripts/package_v560.py",
        "scripts/release_verify_v560.py",
        "tests/test_v560_release_package.py",
        "world_engine/vendor/sqlite/README.md",
        "world_engine/vendor/sqlite/windows-x64/sqlite3.dll",
    }
    assert required <= set(package_v560.REQUIRED_REVIEWED_NEW_FILES)


def test_v560_runtime_gate_accepts_schema_and_private_or_safe_sqlite_policy() -> None:
    # The v5.6 verifier remains a fixed schema-27 historical contract.  The
    # live working tree must be audited by the current release verifier.
    from scripts import release_verify_v570

    assert release_verify_v560.SCHEMA_VERSION == 27
    result = release_verify_v570.runtime_audit()
    assert result["passed"] is True, result
    assert result["schema_version"] == release_verify_v570.SCHEMA_VERSION
    assert result["checks"]["private_3_53_4_or_safe_fallback"] is True


def test_v560_public_lifecycle_gate_covers_new_game_bootstrap_and_resume() -> None:
    result = release_verify_v560.lifecycle_audit()
    assert result["passed"] is True, result
    assert set(result["checks"]) >= {"new_game", "bootstrap", "resume"}


def test_v560_lifecycle_audit_never_touches_ambient_data_path(tmp_path: Path) -> None:
    ambient = tmp_path / "ambient-world-engine"
    ambient.mkdir()
    sentinel = ambient / "sentinel.txt"
    sentinel.write_text("must remain untouched\n", encoding="utf-8")
    ambient_db = ambient / "world_engine.sqlite3"
    environment = os.environ.copy()
    environment["WORLD_ENGINE_DATA_DIR"] = str(ambient)
    environment["WORLD_ENGINE_DB"] = str(ambient_db)
    code = (
        "import json;"
        "from scripts.release_verify_v560 import lifecycle_audit;"
        "result=lifecycle_audit();"
        "print(json.dumps(result));"
        "raise SystemExit(0 if result.get('passed') else 1)"
    )
    completed = subprocess.run(
        [os.fspath(Path(package_v560.sys.executable)), "-c", code],
        cwd=package_v560.ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout.strip().splitlines()[-1])
    assert report["isolated_app_import"] is True
    assert report["passed"] is True
    assert report["checks"]["environment_restored"] is True
    assert report["checks"]["app_module_restored"] is True
    assert sentinel.read_text(encoding="utf-8") == "must remain untouched\n"
    assert not ambient_db.exists()
    assert sorted(path.name for path in ambient.iterdir()) == ["sentinel.txt"]


def test_v560_packager_declares_every_final_gate_and_import_order() -> None:
    source = Path(package_v560.__file__).read_text(encoding="utf-8")
    assert "verify_tree(" in source
    assert "verify_extracted(" in source
    assert "static_openapi_surface_audit.py" in source
    assert "headless_life_qualification_v540.py" in source
    assert "import world_engine;import json,pytest,sys" in source
    assert "package_core.build_archive(zip_path, files)" in source
    assert "package_core.verify_archive(zip_path, files)" in source


def test_v560_historical_receipt_does_not_qualify_changed_v570_code() -> None:
    from scripts import release_verify_v560

    result = release_verify_v560.context_capacity_audit()
    # Retain the historical measurement; do not relabel it as a new benchmark.
    # The current release has its own mandatory, hash-bound v570 receipt.
    assert result["passed"] is False
    assert result["checks"]["measured_code_hashes_current"] is False
    assert result["qualification"]["player_confidentiality_pass"] is True
    assert result["receipt"] == "benchmarks/WORLD_ENGINE_V560_CONTEXT_CAPACITY.json"


def test_v560_capacity_gate_rejects_vacuous_all_green_receipts() -> None:
    from scripts import release_verify_v560 as verifier

    assert verifier._context_sample_coverage({"profiles": {}}) is False
    assert verifier._context_sample_coverage({"profiles": {
        name: [] for name in ("player_overview", "player_rules_check", "player_multi_system")
    }}) is False


def test_v560_tree_gate_compiles_and_runs_only_manifest_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = tmp_path / "tree"
    tree.joinpath("tests").mkdir(parents=True)
    for name in (
        "approved.py",
        "rogue.py",
        "tests/test_approved.py",
        "tests/test_rogue.py",
    ):
        tree.joinpath(name).write_text("VALUE = 1\n", encoding="utf-8")

    compiled: list[str] = []
    commands: list[list[str]] = []

    def fake_compile(path: str, **_kwargs: object) -> bool:
        compiled.append(Path(path).relative_to(tree).as_posix())
        return True

    def fake_run(
        command: list[str], *, cwd: Path, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        del cwd, timeout
        commands.append(command)
        if package_v560.PYTEST_BOOTSTRAP_CODE in command:
            arguments = json.loads(command[-1])
            junit = next(item.split("=", 1)[1] for item in arguments if item.startswith("--junitxml="))
            Path(junit).write_text("<testsuites/>\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "gate passed\n", "")

    monkeypatch.setattr(package_v560.compileall, "compile_file", fake_compile)
    monkeypatch.setattr(package_v560, "_run_isolated", fake_run)
    result = package_v560.verify_tree(
        tree,
        [Path("approved.py"), Path("tests/test_approved.py")],
        audit_dir=tmp_path / "audits",
        phase="source",
    )

    assert result["passed"] is True
    assert compiled == ["approved.py", "tests/test_approved.py"]
    pytest_command = next(command for command in commands if package_v560.PYTEST_BOOTSTRAP_CODE in command)
    pytest_arguments = json.loads(pytest_command[-1])
    assert "tests/test_approved.py" in pytest_arguments
    assert "tests/test_rogue.py" not in pytest_arguments
    assert "rogue.py" not in result["gates"]["python_compilation"]["compiled_files"]
    phase = tmp_path / "audits" / "source"
    assert json.loads(phase.joinpath("progress.json").read_text(encoding="utf-8"))["status"] == "passed"
    assert phase.joinpath("full_pytest.stdout.log").read_text(encoding="utf-8") == "gate passed\n"
    assert phase.joinpath("full_pytest.receipt.json").is_file()


def test_v560_failed_gate_keeps_full_logs_receipt_and_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = tmp_path / "tree"
    tree.joinpath("tests").mkdir(parents=True)
    tree.joinpath("tests/test_only.py").write_text("def test_only(): pass\n", encoding="utf-8")

    monkeypatch.setattr(package_v560.compileall, "compile_file", lambda *_args, **_kwargs: True)

    def fake_run(
        command: list[str], *, cwd: Path, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        del cwd, timeout
        is_pytest = package_v560.PYTEST_BOOTSTRAP_CODE in command
        return subprocess.CompletedProcess(
            command,
            1 if is_pytest else 0,
            "complete pytest failure output\n" if is_pytest else "ok\n",
            "assertion detail\n" if is_pytest else "",
        )

    monkeypatch.setattr(package_v560, "_run_isolated", fake_run)
    result = package_v560.verify_tree(
        tree,
        [Path("tests/test_only.py")],
        audit_dir=tmp_path / "audits",
        phase="source",
    )
    phase = tmp_path / "audits" / "source"
    progress = json.loads(phase.joinpath("progress.json").read_text(encoding="utf-8"))
    receipt = json.loads(
        phase.joinpath("full_pytest.receipt.json").read_text(encoding="utf-8")
    )
    assert result["passed"] is False
    assert progress["status"] == "failed"
    assert receipt["passed"] is False
    assert phase.joinpath("full_pytest.stdout.log").read_text(encoding="utf-8") == "complete pytest failure output\n"
    assert phase.joinpath("full_pytest.stderr.log").read_text(encoding="utf-8") == "assertion detail\n"


def test_v560_refuses_to_overwrite_either_release_output(tmp_path: Path) -> None:
    tmp_path.joinpath(package_v560.PACKAGE_NAME).write_bytes(b"existing")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        package_v560.ensure_outputs_absent(tmp_path)


def test_v560_narrative_audit_accepts_exact_reviewed_capability_catalog() -> None:
    assert (
        len(narrative_release_audit.EXPECTED_CAPABILITY_IDS)
        == REVIEWED_V570_CAPABILITY_COUNT
    )
    result = narrative_release_audit.capability_catalog_audit()
    assert result == {
        "expected_count": REVIEWED_V570_CAPABILITY_COUNT,
        "actual_count": REVIEWED_V570_CAPABILITY_COUNT,
        "missing": [],
        "extra": [],
        "duplicates": [],
        "malformed": False,
        "passed": True,
    }


@pytest.mark.parametrize("mutation", ["missing", "extra", "duplicate", "substitution", "malformed"])
def test_v560_narrative_audit_rejects_catalog_drift(
    mutation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidates = [dict(item) for item in narrative_release_audit.DEFAULT_CAPABILITIES]
    if mutation == "missing":
        candidates.pop()
    elif mutation == "extra":
        candidates.append({"capability_id": "unreviewed.operation"})
    elif mutation == "duplicate":
        candidates[-1] = dict(candidates[0])
    elif mutation == "substitution":
        candidates[-1] = {"capability_id": "unreviewed.operation"}
    else:
        candidates[-1] = {"capability_id": []}
    monkeypatch.setattr(narrative_release_audit, "DEFAULT_CAPABILITIES", candidates)
    result = narrative_release_audit.capability_catalog_audit()
    assert result["passed"] is False
    if mutation in {"duplicate", "substitution", "malformed"}:
        assert (
            result["actual_count"]
            == result["expected_count"]
            == REVIEWED_V570_CAPABILITY_COUNT
        )
    if mutation == "duplicate":
        assert result["duplicates"] == [candidates[0]["capability_id"]]
    if mutation == "malformed":
        assert result["malformed"] is True


def test_v560_full_narrative_audit_runs_current_runtime() -> None:
    result = narrative_release_audit.run(release="5.6.0")
    assert result["passed"] is True, result["checks"]
    assert result["checks"]["capability_catalog_exact"] is True
    assert (
        result["capability_catalog_audit"]["actual_count"]
        == REVIEWED_V570_CAPABILITY_COUNT
    )
    assert result["checks"]["idempotent_replay_no_reconsume"] is True
    assert result["checks"]["bad_hard_fail"] is True
