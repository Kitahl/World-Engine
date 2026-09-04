"""Release-package gates for World Engine 5.3.1 startup recovery."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts import package_v531, release_verify_v531


def test_v531_package_identity_is_exact() -> None:
    assert package_v531.RELEASE == "5.3.1"
    assert package_v531.PACKAGE_ROOT == "world_engine_v5_3_1_STARTUP_RECOVERY_WINDOWS_FULL"
    assert package_v531.PACKAGE_NAME == package_v531.PACKAGE_ROOT + ".zip"
    assert package_v531.HANDOFF_NAME == "WORLD_ENGINE_V531_HANDOFF.json"


def test_v531_critical_manifest_covers_every_changed_startup_surface() -> None:
    required = {
        "START_WORLD_ENGINE.bat",
        "START_WORLD_ENGINE.vbs",
        "world_engine_startup.py",
        "launcher.py",
        "world_engine_permanent_endpoint.py",
        "INSTALL_PERMANENT_ENDPOINT.bat",
        "INSTALL_PERMANENT_ENDPOINT_V399.py",
        "INSTALL_PERMANENT_ENDPOINT_V400.py",
        "requirements.txt",
        "CUSTOM_GPT_INSTRUCTIONS_V531.txt",
        "tests/test_v400_automatic_startup.py",
        "tests/test_v531_startup_recovery.py",
        "scripts/startup_recovery_probe_v531.py",
        "scripts/release_verify_v531.py",
        "scripts/package_v531.py",
    }
    assert required <= set(package_v531.V531_CRITICAL_FILES)
    assert set(package_v531.V531_CRITICAL_FILES) <= set(package_v531.CRITICAL_FILES)


def test_v531_verifier_recognizes_current_tree_as_successor_without_live_probe(monkeypatch) -> None:
    identity = release_verify_v531.identity_audit()
    assert identity["passed"] is False
    monkeypatch.setattr(release_verify_v531, "startup_audit", lambda: {"release": "5.3.1", "passed": True})
    audits = release_verify_v531.run_audits()
    assert audits["identity"]["passed"] is False
    assert audits["openapi"]["passed"] is False
    assert audits["setup_boundary"]["passed"] is True
    assert audits["runtime"]["passed"] is False
    assert audits["runtime"]["checks"]["sqlite_schema"] is False
    assert all(
        passed
        for name, passed in audits["runtime"]["checks"].items()
        if name != "sqlite_schema"
    )
    assert audits["startup"]["passed"] is True


def test_failed_startup_recovery_evidence_fails_verify_tree(monkeypatch, tmp_path: Path) -> None:
    def fake_run(command, **_kwargs):
        if "scripts/release_verify_v531.py" in command:
            output_dir = Path(command[command.index("--output-dir") + 1])
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "WORLD_ENGINE_V531_STARTUP_AUDIT.json").write_text(
                json.dumps({"passed": False, "checks": {"live_pipless_probe": False}}),
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(command, 0, "1 passed\n", "")

    monkeypatch.setattr(package_v531.compileall, "compile_dir", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(package_v531.package_core, "run", fake_run)
    result = package_v531.verify_tree(tmp_path)
    assert result["startup_recovery"]["passed"] is False
    assert result["passed"] is False


def test_packager_requires_source_and_clean_extracted_verification() -> None:
    source = Path(package_v531.__file__).read_text(encoding="utf-8")
    assert "source_verification = verify_tree(ROOT)" in source
    assert "extracted_verification" in source
    assert "verify_extracted(zip_path)" in source
    assert '"startup_recovery": startup_recovery' in source
