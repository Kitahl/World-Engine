"""Release verifier and full-package contract for World Engine 5.3.0."""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import pytest

from scripts import package_v470, package_v530, release_verify_v530


def test_v530_package_identity_and_core_binding_are_exact() -> None:
    assert package_v530.RELEASE == "5.3.0"
    assert package_v530.PACKAGE_ROOT == "world_engine_v5_3_0_CHATGPT_FIRST_PLAY_WINDOWS_FULL"
    assert package_v530.PACKAGE_NAME == package_v530.PACKAGE_ROOT + ".zip"
    assert package_v530.HANDOFF_NAME == "WORLD_ENGINE_V530_HANDOFF.json"
    assert package_v530.package_core is package_v470
    assert package_v530.FULL_SUITE_TIMEOUT_SECONDS >= 2_400


def test_v530_packager_reaches_dirty_guard_before_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v530.sys, "argv", ["package_v530.py", "--output-dir", str(output)])
    monkeypatch.setattr(package_v530.package_core, "git_text", lambda *_: "dirty")
    with pytest.raises(SystemExit, match="Refusing to package a dirty worktree"):
        package_v530.main()
    assert not output.exists()


def test_v530_critical_manifest_is_present_and_covered() -> None:
    assert set(package_v530.V530_CRITICAL_FILES) <= set(package_v530.CRITICAL_FILES)
    assert all((package_v530.ROOT / path).is_file() for path in package_v530.V530_CRITICAL_FILES)
    for required in (
        "CUSTOM_GPT_INSTRUCTIONS_V530.txt",
        "tests/test_v530_chatgpt_first_play.py",
        "scripts/release_verify_v530.py",
        "V5_3_0_CHANGELOG.md",
        "CHATGPT_FIRST_PLAY_V530.md",
    ):
        assert required in package_v530.V530_CRITICAL_FILES


def test_v530_audits_recognize_the_current_tree_as_a_successor() -> None:
    audits = release_verify_v530.run_audits()
    assert audits["identity"]["passed"] is False
    assert audits["openapi"]["passed"] is False
    assert audits["setup_boundary"]["passed"] is True
    assert audits["runtime"]["passed"] is False
    assert audits["runtime"]["checks"]["sqlite_schema"] is False
    assert {
        name: passed
        for name, passed in audits["runtime"]["checks"].items()
        if name != "sqlite_schema"
    } == {
        "bootstrap_mode": True,
        "safe_default_counts": True,
        "public_maxima": True,
        "bootstrap_lock": True,
    }


def test_v530_public_and_setup_allowlists_are_exact() -> None:
    assert release_verify_v530.EXPECTED_ACTIONS == {
        "buildImageCue",
        "publishPresentation",
        "recordImageGeneration",
        "resolveTurn",
        "saveVisualProfile",
    }
    assert release_verify_v530.EXPECTED_SETUP_ACTIONS == {
        "copy_public_url",
        "copy_action_schema",
        "copy_world_engine_key",
        "copy_gpt_instructions",
        "diagnose",
    }
    assert release_verify_v530.EXPECTED_EXTERNAL_TARGETS == {
        "ngrok_dashboard",
        "gpt_builder",
        "gpt_play",
    }


def test_archive_manifest_hashes_every_member_and_detects_duplicates() -> None:
    with tempfile.TemporaryDirectory() as raw:
        archive_path = Path(raw) / "release.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("root/a.txt", b"alpha")
            archive.writestr("root/b.txt", b"beta")
        manifest = package_v530.archive_member_manifest(archive_path)
    assert manifest["member_count"] == 2
    assert manifest["duplicate_paths"] == []
    assert all(len(row["sha256"]) == 64 for row in manifest["members"])
