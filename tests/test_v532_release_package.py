"""Release verifier and full-package contract for World Engine 5.3.2."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import package_v532, release_verify_v532


def test_v532_package_identity_is_exact() -> None:
    assert package_v532.RELEASE == "5.3.2"
    assert package_v532.PACKAGE_ROOT == "world_engine_v5_3_2_SCHEMA_REFRESH_WINDOWS_FULL"
    assert package_v532.PACKAGE_NAME == package_v532.PACKAGE_ROOT + ".zip"
    assert package_v532.HANDOFF_NAME == "WORLD_ENGINE_V532_HANDOFF.json"
    assert package_v532.FULL_SUITE_TIMEOUT_SECONDS >= 2_400


def test_v532_critical_manifest_covers_schema_refresh_and_startup_surfaces() -> None:
    required = {
        ".gitignore",
        "START_WORLD_ENGINE.bat",
        "START_WORLD_ENGINE.vbs",
        "world_engine_startup.py",
        "world_engine_permanent_endpoint.py",
        "world_engine_companion.py",
        "app.py",
        "openapi_actions.json",
        "companion_ui/index.html",
        "companion_ui/app.js",
        "CUSTOM_GPT_INSTRUCTIONS_V532.txt",
        "tests/test_v531_startup_recovery.py",
        "tests/test_v532_schema_refresh.py",
        "tests/test_v532_release_package.py",
        "scripts/startup_recovery_probe_v531.py",
        "scripts/startup_recovery_probe_v532.py",
        "scripts/schema_refresh_probe_v532.py",
        "scripts/release_verify_v532.py",
        "scripts/package_v532.py",
        "V5_3_2_CHANGELOG.md",
        "BUGFIX_REPORT_V532.md",
        "BUILD_REPORT_V532.md",
    }
    assert required <= set(package_v532.V532_CRITICAL_FILES)
    assert set(package_v532.V532_CRITICAL_FILES) <= set(package_v532.CRITICAL_FILES)
    assert all((package_v532.ROOT / item).is_file() for item in required)


def test_v532_audits_recognize_the_current_tree_as_a_successor() -> None:
    identity = release_verify_v532.identity_audit()
    assert identity["passed"] is False
    assert all(
        identity["checks"][name] is False
        for name in (
            "app_version", "receipt_version", "companion_version", "ui_version",
            "startup_version", "active_instruction_file",
        )
    )
    assert all(
        identity["checks"][name] is True
        for name in ("instruction_version", "instruction_limit", "required_files")
    )
    release_verify_v532.inherited.RELEASE = "5.3.2"
    audit = release_verify_v532.inherited.openapi_audit()
    assert audit["passed"] is False
    assert audit["checks"]["schema_version"] is False
    assert all(
        audit["checks"][name] is True
        for name in (
            "exact_public_actions", "five_public_actions",
            "bootstrap_inside_resolve_turn", "closed_campaign_setup",
            "openai_object_compatibility", "all_non_consequential",
        )
    )


def test_v532_schema_refresh_probe_preserves_behavior_as_a_successor() -> None:
    audit = release_verify_v532.schema_refresh_audit()
    assert audit["passed"] is False, audit
    checks = audit["evidence"]["checks"]
    assert checks["release_identity"] is False
    assert all(
        checks[name] is True
        for name in (
            "server_current", "bootstrap_contract", "fingerprint_embedded",
            "persistent_matches", "stale_detected", "reimport_sticky",
            "ack_exact_digest", "ack_clears_pending",
            "legacy_stale_schema_detected", "server_url_drift_detected",
            "concurrent_refreshes",
        )
    )
    assert checks["stale_detected"] is True
    assert checks["legacy_stale_schema_detected"] is True
    assert checks["server_url_drift_detected"] is True
    assert checks["concurrent_refreshes"] is True
    assert checks["ack_exact_digest"] is True
    assert checks["ack_clears_pending"] is True


def test_packager_requires_schema_refresh_evidence() -> None:
    source = Path(package_v532.__file__).read_text(encoding="utf-8")
    assert 'WORLD_ENGINE_V532_SCHEMA_REFRESH_AUDIT.json' in source
    assert 'schema_refresh.get("passed") is True' in source
    assert '"schema_refresh": schema_refresh' in source
    assert "verify_extracted(zip_path)" in source


def test_v532_packager_rejects_dirty_source(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v532.sys, "argv", ["package_v532.py", "--output-dir", str(output)])
    monkeypatch.setattr(package_v532.package_core, "git_text", lambda *_args: "dirty")
    with pytest.raises(SystemExit, match="Refusing to package a dirty worktree"):
        package_v532.main()
    assert not output.exists()
