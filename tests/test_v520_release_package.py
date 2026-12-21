"""Release verifier and full-package contract for World Engine 5.2.0."""

from __future__ import annotations

import hashlib
import tempfile
import zipfile
from pathlib import Path

import pytest

from scripts import package_v470, package_v520, release_verify_v520, release_verify_v530


def test_v520_package_identity_is_exact() -> None:
    assert package_v520.RELEASE == "5.2.0"
    assert package_v520.PACKAGE_ROOT == "world_engine_v5_2_0_SESSION_ACTION_TIME_WINDOWS_FULL"
    assert package_v520.PACKAGE_NAME == package_v520.PACKAGE_ROOT + ".zip"
    assert package_v520.HANDOFF_NAME == "WORLD_ENGINE_V520_HANDOFF.json"
    assert package_v520.FULL_SUITE_TIMEOUT_SECONDS >= 2_400


def test_v520_packager_binds_directly_to_the_core_helper_module() -> None:
    assert package_v520.package_core is package_v470
    for name in ("git_text", "run", "tracked_files", "sha256_file", "build_archive", "verify_archive"):
        assert callable(getattr(package_v520.package_core, name))
    assert hasattr(package_v520.package_core, "PACKAGE_ROOT")
    source = (package_v520.ROOT / "scripts/package_v520.py").read_text(encoding="utf-8")
    assert "inherited.inherited" not in source

def test_v520_packager_reaches_prewrite_dirty_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    output_dir = tmp_path / "must-not-be-created"
    monkeypatch.setattr(
        package_v520.sys,
        "argv",
        ["package_v520.py", "--output-dir", str(output_dir)],
    )
    monkeypatch.setattr(package_v520.package_core, "git_text", lambda *_: "dirty")
    with pytest.raises(SystemExit, match="Refusing to package a dirty worktree"):
        package_v520.main()
    assert not output_dir.exists()

def test_v520_delta_manifest_is_exact_and_covered_by_full_critical_manifest() -> None:
    expected = (
        "scripts/release_verify_v520.py",
        "scripts/package_v520.py",
        "scripts/headless_player_v511.py",
        "scripts/benchmark_context_capacity_v511_patch2.py",
        "benchmarks/WORLD_ENGINE_V511_PATCH2_CONTEXT_CAPACITY.json",
        "world_engine/action_time.py",
        "world_engine/turn_router.py",
        "world_engine/pbem.py",
        "world_engine_companion.py",
        "companion_ui/index.html",
        "companion_ui/app.css",
        "companion_ui/app.js",
        "companion_ui/ambient_audio.js",
        "tests/test_v520_action_time.py",
        "tests/test_v520_release_package.py",
        "tests/test_v450_pbem.py",
        "tests/test_v500_playtest_qualification.py",
        "tests/test_v510_bridge_surface.py",
        "tests/test_v510_static_ui.py",
        "tests/test_v511_offline_music.py",
        "V5_2_0_CHANGELOG.md",
        "BUILD_REPORT_V520.md",
        "BUGFIX_REPORT_V520.md",
        "HEADLESS_PLAYER_V520.md",
    )
    assert package_v520.V520_CRITICAL_FILES == expected
    assert set(expected) <= set(package_v520.CRITICAL_FILES)
    assert all((package_v520.ROOT / path).is_file() for path in expected)


def test_verifier_pins_exact_ui_shell_contract() -> None:
    assert release_verify_v520.UI_REQUIRED_MARKERS == {
        "companion_ui/index.html": (
            "World Engine 5.2.0 Companion",
            'id="session-feed"',
            'id="settings-dialog"',
            'id="map-dialog"',
            'id="character-dialog"',
            'id="journal-dialog"',
            'id="forge-dialog"',
            'id="ambience-toggle"',
            'id="ambience-volume"',
            'id="ambience-status"',
            'id="connect-button"',
        ),
        "companion_ui/app.js": (
            "WE-DESKTOP-5.1.0",
            "session-feed",
            "settings-dialog",
            "map-dialog",
            "character-dialog",
            "journal-dialog",
            "forge-dialog",
            "map-art",
            "connection_setup",
        ),
        "companion_ui/app.css": (".session-shell", ".session-bar", ".map-art"),
    }
    assert release_verify_v520.UI_FORBIDDEN_MARKERS == {
        "companion_ui/index.html": ("mode-rail",),
        "companion_ui/app.css": ("mode-rail",),
        "companion_ui/app.js": ("mode-rail", "MODES", "currentMode"),
    }


def test_bridge_connection_setup_enum_and_security_tests_are_exact() -> None:
    assert release_verify_v520.EXPECTED_CONNECTION_SETUP_ACTIONS == {
        "copy_public_url",
        "copy_action_schema",
        "diagnose",
    }
    assert release_verify_v520.REQUIRED_BRIDGE_TESTS == (
        "tests/test_v510_bridge_surface.py",
        "tests/test_v510_static_ui.py",
        "tests/test_v511_offline_music.py",
    )


def test_v520_bridge_audit_is_historically_pinned_and_v530_supersedes_it() -> None:
    historical = release_verify_v520.bridge_security_audit()
    assert historical["passed"] is False
    assert historical["checks"]["connection_setup_actions_exact"] is False
    assert historical["checks"]["companion_server_header_5_2"] is False
    assert historical["checks"]["arbitrary_copy_text_bridge_absent"] is True
    assert historical["checks"]["real_schema_size_regression_present"] is True
    current = release_verify_v530.setup_boundary_audit()
    assert current["passed"] is True
    assert current["checks"]["finite_setup_actions"] is True
    assert current["checks"]["no_generic_copy_bridge"] is True
    assert current["checks"]["key_clipboard_only"] is True

def test_action_time_benchmark_and_document_contracts_pass_independently_of_ui() -> None:
    assert release_verify_v520.action_time_audit()["passed"] is True
    benchmark = release_verify_v520.context_capacity_audit()
    # Preserve the historical receipt; it must not qualify later routing code.
    assert benchmark["passed"] is False
    assert benchmark["checks"]["measured_code_hashes_current"] is False
    assert all(value for key, value in benchmark["checks"].items()
               if key != "measured_code_hashes_current")
    assert set(benchmark["qualification"]) == set(benchmark["expected_true_qualification_keys"])
    assert benchmark["qualification"]["source_private_canaries_seeded"] is True
    assert release_verify_v520.documentation_audit()["passed"] is True


def test_verifier_is_scoped_and_package_invokes_it() -> None:
    verifier_source = (package_v520.ROOT / "scripts/release_verify_v520.py").read_text(encoding="utf-8")
    package_source = (package_v520.ROOT / "scripts/package_v520.py").read_text(encoding="utf-8")
    assert '"full_test_suite_executed": False' in verifier_source
    assert '"clean_extract_executed": False' in verifier_source
    assert '"scripts/release_verify_v520.py"' in package_source
    assert "verify_extracted(zip_path)" in package_source


def test_archive_member_manifest_hashes_all_members_and_detects_duplicates() -> None:
    with tempfile.TemporaryDirectory() as raw:
        archive_path = Path(raw) / "release.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("root/a.txt", b"alpha")
            archive.writestr("root/b.txt", b"beta")
        manifest = package_v520.archive_member_manifest(archive_path)
    by_path = {row["path"]: row for row in manifest["members"]}
    assert manifest["member_count"] == 2
    assert manifest["duplicate_paths"] == []
    assert by_path["root/a.txt"]["sha256"] == hashlib.sha256(b"alpha").hexdigest()
    assert by_path["root/b.txt"]["sha256"] == hashlib.sha256(b"beta").hexdigest()
