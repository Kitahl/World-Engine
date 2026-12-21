"""Release verifier and full-package contract for World Engine 5.5.2."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import package_v550, release_verify_v550
from world_engine import WorldEngine


def test_v550_package_identity_and_manifest_are_exact() -> None:
    assert package_v550.RELEASE == "5.5.2"
    assert package_v550.PACKAGE_NAME == package_v550.PACKAGE_ROOT + ".zip"
    assert package_v550.HANDOFF_NAME == "WORLD_ENGINE_V552_HANDOFF.json"
    required = {
        "world_engine/spatial.py",
        "tests/test_v550_spatial.py",
        "tests/test_v550_spatial_integration.py",
        "tests/test_v550_spatial_ui.py",
        "scripts/release_verify_v550.py",
        "scripts/package_v550.py",
        "SPATIAL_CARTOGRAPHY_V550.md",
        "THIRD_PARTY_NOTICES_V550.md",
        "CUSTOM_GPT_INSTRUCTIONS_V552.txt",
        "tests/test_v551_chatgpt_contract_handoff.py",
        "tests/test_v551_headless_quest_policy.py",
        "tests/test_v552_scheduler_fairness.py",
        "tests/test_release_lifecycle_stress.py",
        "V5_5_1_CHANGELOG.md",
        "BUGFIX_REPORT_V551.md",
        "V5_5_2_CHANGELOG.md",
        "BUGFIX_REPORT_V552.md",
        "RELEASE_QA_REPORT_V552.md",
        "RESEARCH_4X_REVIEW_V552.md",
    }
    assert required <= set(package_v550.V550_CRITICAL_FILES)
    assert all((package_v550.ROOT / item).is_file() for item in required)


def test_v550_openapi_recognizes_successor_and_spatial_runtime_still_passes() -> None:
    openapi = release_verify_v550.openapi_audit()
    runtime = release_verify_v550.runtime_audit()
    isolation = release_verify_v550.isolation_audit()
    assert openapi["passed"] is False, openapi
    assert openapi["checks"]["version"] is False
    # The frozen v5.5 verifier recognizes only the historical
    # ``original|canonical`` enum.  The successor intentionally adds the
    # public ``custom`` spelling, so both identity and this exact-enum check
    # must fail while the rest of the historical contract remains intact.
    assert openapi["checks"]["spatial_mode_exposed"] is False
    assert all(
        value
        for name, value in openapi["checks"].items()
        if name not in {"version", "spatial_mode_exposed"}
    )
    assert runtime["passed"] is True, runtime
    assert isolation["passed"] is True, isolation
    assert runtime["schema_version"] == WorldEngine.SCHEMA_VERSION
    assert all(value > 0 for value in runtime["counts"].values())


def test_v550_import_provenance_is_local_and_pinned() -> None:
    completed = package_v550.run_import_provenance(package_v550.ROOT)
    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(completed.stdout.strip().splitlines()[-1])
    root = package_v550.ROOT.resolve()
    assert receipt["passed"] is True
    assert receipt["mapwright_version"] == "0.27.1"
    assert all(root == Path(item) or root in Path(item).parents for item in receipt["paths"])


def test_v550_packager_requires_source_ancestry_when_git_is_available() -> None:
    provenance = package_v550.git_base_provenance()
    if (package_v550.ROOT / ".git").exists():
        assert provenance["passed"] is True, provenance
    else:
        assert provenance["available"] is False
        assert provenance["passed"] is False


@pytest.mark.parametrize(
    "provenance",
    [
        {"available": False, "is_ancestor": False, "passed": False},
        {"available": True, "is_ancestor": False, "passed": False},
    ],
)
def test_v550_packager_aborts_before_inventory_when_base_is_unverified(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provenance: dict[str, bool],
) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v550.sys, "argv", ["package_v550.py", "--output-dir", str(output)])
    monkeypatch.setattr(
        package_v550.package_core,
        "git_text",
        lambda command, *_args: "" if command == "status" else "test-head",
    )
    monkeypatch.setattr(package_v550, "git_base_provenance", lambda: provenance)
    with pytest.raises(SystemExit, match="Git ancestry could not be verified"):
        package_v550.main()
    assert not output.exists()


def test_v550_packager_rejects_dirty_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v550.sys, "argv", ["package_v550.py", "--output-dir", str(output)])
    monkeypatch.setattr(package_v550.package_core, "git_text", lambda *_args: "dirty")
    with pytest.raises(SystemExit, match="Refusing to package a dirty worktree"):
        package_v550.main()
    assert not output.exists()


def test_v550_packager_runs_full_clean_extract_and_headless_month() -> None:
    source = Path(package_v550.__file__).read_text(encoding="utf-8")
    assert '["sys.executable", "-m", "pytest", "-q"]' not in source
    assert "pytest_result = _run_isolated(" in source
    assert "verify_extracted(zip_path)" in source
    assert "headless_life_qualification_v540.py" in source
    assert '"--horizon-days"' in source
    assert "headless_result.returncode == 0" in source
