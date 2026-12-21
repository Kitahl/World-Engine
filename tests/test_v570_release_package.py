"""Manifest safety and reusable release-gate contracts for World Engine 5.7.0."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts import (
    narrative_release_audit,
    package_v560,
    package_v570,
    release_verify_v560,
    release_verify_v570,
)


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


def test_v570_manifest_accepts_tracked_and_explicit_reviewed_files(tmp_path: Path) -> None:
    root, manifest_path, entries = _small_source(tmp_path)
    loaded = package_v570.validate_source_manifest(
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
def test_v570_manifest_rejects_traversal_escape_and_private_state(
    tmp_path: Path, unsafe: str
) -> None:
    root = tmp_path / "source"
    root.mkdir()
    manifest_path = _manifest(tmp_path / "unsafe.json", {unsafe: "0" * 64})
    with pytest.raises(package_v570.SourceManifestError):
        package_v570.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v570_manifest_rejects_symlinked_source(tmp_path: Path) -> None:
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
    with pytest.raises(package_v570.SourceManifestError, match="Symlinks/reparse"):
        package_v570.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v570_public_env_template_is_allowed_but_credentials_in_it_are_not(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    template = root / ".env.example"
    template.write_text("\n".join(package_v570.PUBLIC_ENV_TEMPLATE_LINES) + "\n", encoding="utf-8")
    manifest = _manifest(tmp_path / "source.json", {".env.example": _sha256(template)})
    assert package_v570.validate_source_manifest(
        manifest, root=root, tracked_files=[Path(".env.example")], required_files=()
    )
    template.write_text("WORLD_ENGINE_API_KEY=not-a-placeholder\n", encoding="utf-8")
    _manifest(manifest, {".env.example": _sha256(template)})
    with pytest.raises(package_v570.SourceManifestError, match="public environment template"):
        package_v570.validate_source_manifest(
            manifest, root=root, tracked_files=[Path(".env.example")], required_files=()
        )


def test_v570_manifest_rejects_hash_tamper(tmp_path: Path) -> None:
    root, manifest_path, _entries = _small_source(tmp_path)
    (root / "tracked.txt").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(package_v570.SourceManifestError, match="hash mismatch"):
        package_v570.validate_source_manifest(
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
def test_v570_manifest_rejects_tracked_or_reviewed_omission(
    tmp_path: Path,
    entries: set[str],
    tracked: list[Path],
    required: tuple[str, ...],
) -> None:
    root, _manifest_path, hashes = _small_source(tmp_path)
    manifest_path = _manifest(
        tmp_path / "omitted.json", {name: hashes[name] for name in entries}
    )
    with pytest.raises(package_v570.SourceManifestError, match="omissions"):
        package_v570.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=tracked,
            required_files=required,
        )


def test_v570_full_manifest_retains_exact_hash_pinned_v560_inventory(
    tmp_path: Path,
) -> None:
    baseline = _manifest(
        tmp_path / "v560-source-manifest.json",
        {"old-a.txt": "a" * 64, "old-b.txt": "b" * 64},
    )
    expected_sha256 = _sha256(baseline)
    current = {
        "old-a.txt": "1" * 64,
        "old-b.txt": "2" * 64,
        "new-v570.txt": "3" * 64,
    }
    result = package_v570.validate_qualified_v560_inventory(
        current,
        baseline,
        expected_sha256=expected_sha256,
        expected_files=2,
    )
    assert result["passed"] is True
    assert result["qualified_files"] == result["retained_files"] == 2
    assert package_v570.QUALIFIED_V560_SOURCE_MANIFEST_FILES == 513
    assert package_v570.QUALIFIED_V560_SOURCE_MANIFEST_SHA256 == (
        "ae83f3f7af8c1c661cde6e61fc6bf47dd93e499099c0bea820f1ec29052a2665"
    )


def test_v570_baseline_inventory_rejects_same_count_substitution(
    tmp_path: Path,
) -> None:
    baseline = _manifest(
        tmp_path / "v560-source-manifest.json",
        {"old-a.txt": "a" * 64, "old-b.txt": "b" * 64},
    )
    with pytest.raises(package_v570.SourceManifestError, match="omits qualified"):
        package_v570.validate_qualified_v560_inventory(
            {"old-a.txt": "1" * 64, "replacement.txt": "2" * 64},
            baseline,
            expected_sha256=_sha256(baseline),
            expected_files=2,
        )


def test_v570_baseline_inventory_rejects_untrusted_manifest(
    tmp_path: Path,
) -> None:
    baseline = _manifest(
        tmp_path / "v560-source-manifest.json", {"old-a.txt": "a" * 64}
    )
    with pytest.raises(package_v570.SourceManifestError, match="trust anchor"):
        package_v570.validate_qualified_v560_inventory(
            {"old-a.txt": "1" * 64},
            baseline,
            expected_sha256="0" * 64,
            expected_files=1,
        )


def test_v570_manifest_rejects_duplicate_json_key(tmp_path: Path) -> None:
    manifest_path = tmp_path / "duplicate.json"
    manifest_path.write_text(
        '{"same.txt":"' + "0" * 64 + '","same.txt":"' + "1" * 64 + '"}',
        encoding="utf-8",
    )
    with pytest.raises(package_v570.SourceManifestError, match="Duplicate"):
        package_v570.read_source_manifest(manifest_path)


def test_v570_manifest_rejects_case_alias_double_file(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    source = root / "Same.txt"
    source.write_text("same\n", encoding="utf-8")
    digest = _sha256(source)
    manifest_path = _manifest(
        tmp_path / "case-alias.json", {"Same.txt": digest, "same.txt": digest}
    )
    with pytest.raises(package_v570.SourceManifestError, match="Case-colliding"):
        package_v570.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v570_manifest_rejects_hardlink_double_file(tmp_path: Path) -> None:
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
    with pytest.raises(package_v570.SourceManifestError, match="same file"):
        package_v570.validate_source_manifest(
            manifest_path,
            root=root,
            tracked_files=[],
            required_files=(),
        )


def test_v570_openapi_gate_keeps_exactly_all_five_public_operations() -> None:
    result = release_verify_v570.openapi_audit()
    assert set(result["operations"]) == release_verify_v570.EXPECTED_OPERATIONS
    assert len(result["operations"]) == 5
    assert result["checks"]["five_exact_operations"] is True
    assert result["checks"]["refs_resolve"] is True


def test_v570_identity_gate_pins_active_instructions_and_release_metadata() -> None:
    result = release_verify_v570.identity_audit()
    assert result["passed"] is True, result
    assert 0 < result["instruction_bytes"] <= 16_000
    assert result["checks"]["instruction_presentation_contract"] is True


def test_v570_release_contract_is_strict_and_has_critical_new_files() -> None:
    assert package_v570.RELEASE == release_verify_v570.RELEASE == "5.7.0"
    assert release_verify_v570.SCHEMA_VERSION == 32
    assert package_v570.PACKAGE_NAME == package_v570.PACKAGE_ROOT + ".zip"
    assert package_v570.HANDOFF_NAME == "WORLD_ENGINE_V570_HANDOFF.json"
    required = set(package_v570.REQUIRED_NEW_MODULES) | {
        "scripts/package_v570.py",
        "scripts/qualify_v570_old_save.py",
        "scripts/release_verify_v570.py",
        "tests/test_v570_release_package.py",
        "world_engine/vendor/sqlite/README.md",
        "world_engine/vendor/sqlite/windows-x64/sqlite3.dll",
    }
    assert required <= set(package_v570.REQUIRED_REVIEWED_NEW_FILES)
    assert {
        "world_engine/item_strategy.py",
        "tests/test_item_strategy.py",
    } <= set(release_verify_v570.REQUIRED_FILES)
    assert set(package_v560.REQUIRED_REVIEWED_NEW_FILES) <= set(
        package_v570.REQUIRED_REVIEWED_NEW_FILES
    )
    assert release_verify_v560.SCHEMA_VERSION == 27
    assert package_v560.RELEASE == "5.6.0"
    assert package_v560.PACKAGE_ROOT == "world_engine_v5_6_0_EMERGENT_LIFE_WINDOWS_FULL"
    assert {
        "world_engine/civilization.py",
        "world_engine/civilization_culture.py",
        "world_engine/civilization_defaults.py",
        "world_engine/civilization_development.py",
        "world_engine/civilization_economy.py",
        "world_engine/civilization_society.py",
        "world_engine/settlement_planning.py",
        "world_engine/item_strategy.py",
        "world_engine/civilization_expansion.py",
        "world_engine/civilization_infrastructure.py",
        "world_engine/civilization_polities.py",
    } <= set(package_v570.REQUIRED_NEW_MODULES)
    assert {
        "tests/test_civilization_generation.py",
        "tests/test_civilization_long_horizon.py",
        "tests/test_civilization_review.py",
        "tests/test_item_strategy.py",
        "tests/test_v570_player_presentation.py",
    } <= set(release_verify_v570.CRITICAL_FEATURE_TESTS)
    assert set(package_v570.REQUIRED_NEW_TESTS) - {
        "tests/test_v570_release_package.py"
    } <= set(release_verify_v570.CRITICAL_FEATURE_TESTS)


def test_v570_runtime_gate_accepts_schema_and_private_or_safe_sqlite_policy() -> None:
    result = release_verify_v570.runtime_audit()
    assert result["passed"] is True, result
    assert result["schema_version"] == 32
    assert result["checks"]["schema_32"] is True
    assert result["checks"]["new_runtime_tables"] is True
    assert result["checks"]["item_strategy_feature"] is True
    assert result["item_strategy_feature"] == {
        "feature_version": "WE-ITEM-STRATEGY-1.0",
        "details": release_verify_v570.ITEM_STRATEGY_FEATURE,
    }
    assert result["checks"]["private_3_53_4_or_safe_fallback"] is True


def test_v570_public_lifecycle_gate_covers_new_game_bootstrap_and_resume() -> None:
    result = release_verify_v570.lifecycle_audit()
    assert result["passed"] is True, result
    assert set(result["checks"]) >= {
        "new_game",
        "bootstrap",
        "resume",
        "civilization_scopes",
        "development_reserve",
    }


def test_v570_lifecycle_audit_never_touches_ambient_data_path(tmp_path: Path) -> None:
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
        "from scripts.release_verify_v570 import lifecycle_audit;"
        "result=lifecycle_audit();"
        "print(json.dumps(result));"
        "raise SystemExit(0 if result.get('passed') else 1)"
    )
    completed = subprocess.run(
        [os.fspath(Path(package_v570.sys.executable)), "-c", code],
        cwd=package_v570.ROOT,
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


def test_v570_packager_declares_every_final_gate_and_import_order() -> None:
    source = Path(package_v570.__file__).read_text(encoding="utf-8")
    assert "verify_tree(" in source
    assert "verify_extracted(" in source
    assert "static_openapi_surface_audit.py" in source
    assert "headless_life_qualification_v540.py" in source
    assert "import world_engine;import json,pytest,sys" in source
    assert "package_core.build_archive(zip_path, files)" in source
    assert "package_core.verify_archive(zip_path, files)" in source
    assert '"--qualified-v560-source-manifest"' in source


def test_v570_context_capacity_receipt_qualifies_current_code() -> None:
    from scripts import release_verify_v570

    result = release_verify_v570.context_capacity_audit()
    assert result["receipt"] == release_verify_v570.CONTEXT_CAPACITY_RECEIPT
    if not (release_verify_v570.ROOT / result["receipt"]).is_file():
        assert result == {
            "release": "5.7.0",
            "receipt": "benchmarks/WORLD_ENGINE_V570_CONTEXT_CAPACITY.json",
            "checks": {"receipt_present": False},
            "passed": False,
        }
    else:
        assert result["passed"] is True
        assert result["checks"]["measured_code_hashes_current"] is True
        assert result["qualification"]["player_confidentiality_pass"] is True


def test_v570_capacity_gate_rejects_vacuous_all_green_receipts() -> None:
    from scripts import release_verify_v570 as verifier

    assert verifier._context_sample_coverage({"profiles": {}}) is False
    assert verifier._context_sample_coverage({"profiles": {
        name: [] for name in ("player_overview", "player_rules_check", "player_multi_system")
    }}) is False


def test_v570_tree_gate_compiles_and_runs_only_manifest_inventory(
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
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        stdout_path: Path | None = None,
        stderr_path: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        del cwd, timeout, stdout_path, stderr_path
        commands.append(command)
        if package_v570.PYTEST_BOOTSTRAP_CODE in command:
            arguments = json.loads(command[-1])
            junit = next(item.split("=", 1)[1] for item in arguments if item.startswith("--junitxml="))
            Path(junit).write_text("<testsuites/>\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "gate passed\n", "")

    monkeypatch.setattr(package_v570.compileall, "compile_file", fake_compile)
    monkeypatch.setattr(package_v570, "_run_isolated", fake_run)
    result = package_v570.verify_tree(
        tree,
        [Path("approved.py"), Path("tests/test_approved.py")],
        audit_dir=tmp_path / "audits",
        phase="source",
    )

    assert result["passed"] is True
    assert compiled == ["approved.py", "tests/test_approved.py"]
    pytest_command = next(command for command in commands if package_v570.PYTEST_BOOTSTRAP_CODE in command)
    pytest_arguments = json.loads(pytest_command[-1])
    assert "tests/test_approved.py" in pytest_arguments
    assert "tests/test_rogue.py" not in pytest_arguments
    assert "rogue.py" not in result["gates"]["python_compilation"]["compiled_files"]
    phase = tmp_path / "audits" / "source"
    assert json.loads(phase.joinpath("progress.json").read_text(encoding="utf-8"))["status"] == "passed"
    assert phase.joinpath("full_pytest.stdout.log").read_text(encoding="utf-8") == "gate passed\n"
    assert phase.joinpath("full_pytest.receipt.json").is_file()


def test_v570_failed_gate_keeps_full_logs_receipt_and_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = tmp_path / "tree"
    tree.joinpath("tests").mkdir(parents=True)
    tree.joinpath("tests/test_only.py").write_text("def test_only(): pass\n", encoding="utf-8")

    monkeypatch.setattr(package_v570.compileall, "compile_file", lambda *_args, **_kwargs: True)

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        timeout: int,
        stdout_path: Path | None = None,
        stderr_path: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        del cwd, timeout, stdout_path, stderr_path
        is_pytest = package_v570.PYTEST_BOOTSTRAP_CODE in command
        return subprocess.CompletedProcess(
            command,
            1 if is_pytest else 0,
            "complete pytest failure output\n" if is_pytest else "ok\n",
            "assertion detail\n" if is_pytest else "",
        )

    monkeypatch.setattr(package_v570, "_run_isolated", fake_run)
    result = package_v570.verify_tree(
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
    assert progress["failed_gate"] == "full_pytest"
    assert progress["skipped_gates"] == [
        "static_five_action_audit",
        "release_verifier",
        "narrative_release_audit",
        "headless_month_qualification",
    ]
    assert len([gate for gate in result["gates"].values() if gate["executed"]]) == 3
    assert all(
        result["gates"][name]["skipped"].endswith("failed gate full_pytest")
        for name in progress["skipped_gates"]
    )


def test_v570_isolated_runner_streams_and_preserves_timeout_evidence(tmp_path: Path) -> None:
    stdout_path = tmp_path / "stream.stdout.log"
    stderr_path = tmp_path / "stream.stderr.log"
    code = (
        "import sys,time;"
        "print('stdout-before-timeout',flush=True);"
        "print('stderr-before-timeout',file=sys.stderr,flush=True);"
        "time.sleep(30)"
    )
    completed = package_v570._run_isolated(
        [package_v570.sys.executable, "-c", code],
        cwd=package_v570.ROOT,
        timeout=1,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )
    assert completed.returncode == 124
    assert completed.stdout == stdout_path.read_text(encoding="utf-8")
    assert "stdout-before-timeout" in completed.stdout
    assert "stderr-before-timeout" in completed.stderr
    assert "TimeoutExpired" in completed.stderr


def test_v570_isolated_runner_reports_cleanup_without_masking_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "isolated-state"
    state.mkdir()
    monkeypatch.setattr(package_v570.isolation_core.tempfile, "mkdtemp", lambda **_kwargs: str(state))
    monkeypatch.setattr(
        package_v570.isolation_core.shutil,
        "rmtree",
        lambda _path: (_ for _ in ()).throw(PermissionError(13, "locked")),
    )
    completed = package_v570._run_isolated(
        [package_v570.sys.executable, "-c", "print('finished')"],
        cwd=package_v570.ROOT,
        timeout=30,
    )
    assert completed.returncode == 125
    assert completed.stdout.strip() == "finished"
    assert "IsolationCleanupError" in completed.stderr
    assert "PermissionError" in completed.stderr


def test_v570_refuses_to_overwrite_either_release_output(tmp_path: Path) -> None:
    tmp_path.joinpath(package_v570.PACKAGE_NAME).write_bytes(b"existing")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        package_v570.ensure_outputs_absent(tmp_path)


def test_v570_narrative_audit_accepts_exact_reviewed_capability_catalog() -> None:
    expected_count = len(narrative_release_audit.EXPECTED_CAPABILITY_IDS)
    result = narrative_release_audit.capability_catalog_audit()
    assert result == {
        "expected_count": expected_count,
        "actual_count": expected_count,
        "missing": [],
        "extra": [],
        "duplicates": [], "malformed": False, "passed": True,
    }


@pytest.mark.parametrize("mutation", ["missing", "extra", "duplicate", "substitution", "malformed"])
def test_v570_narrative_audit_rejects_catalog_drift(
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
        assert result["actual_count"] == result["expected_count"] == len(
            narrative_release_audit.EXPECTED_CAPABILITY_IDS
        )
    if mutation == "duplicate":
        assert result["duplicates"] == [candidates[0]["capability_id"]]
    if mutation == "malformed":
        assert result["malformed"] is True


def test_v570_full_narrative_audit_runs_current_runtime() -> None:
    result = narrative_release_audit.run(release="5.7.0")
    assert result["passed"] is True, result["checks"]
    assert result["checks"]["capability_catalog_exact"] is True
    assert result["capability_catalog_audit"]["actual_count"] == len(
        narrative_release_audit.EXPECTED_CAPABILITY_IDS
    )
    assert result["checks"]["idempotent_replay_no_reconsume"] is True
    assert result["checks"]["bad_hard_fail"] is True
