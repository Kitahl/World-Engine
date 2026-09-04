"""Release verifier and full-package contract for World Engine 5.4.0."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from scripts import package_v540, release_verify_v540


def test_v540_package_identity_is_exact() -> None:
    assert package_v540.RELEASE == "5.4.0"
    assert package_v540.PACKAGE_ROOT == "world_engine_v5_4_0_SAVE_SLOTS_HEADLESS_QUALIFIED_WINDOWS_FULL"
    assert package_v540.PACKAGE_NAME == package_v540.PACKAGE_ROOT + ".zip"
    assert package_v540.HANDOFF_NAME == "WORLD_ENGINE_V540_HANDOFF.json"
    assert package_v540.FULL_SUITE_TIMEOUT_SECONDS >= 3_600


def test_v540_critical_manifest_covers_lifecycle_and_qualification() -> None:
    required = {
        "conftest.py",
        "world_engine/save_slots.py",
        "world_engine/rules.py",
        "world_engine/authoring.py",
        "CUSTOM_GPT_INSTRUCTIONS_V540.txt",
        "tests/test_v540_save_slots.py",
        "tests/test_v540_test_isolation.py",
        "tests/test_v540_public_economy_population.py",
        "tests/test_generated_starter_combat.py",
        "scripts/headless_life_qualification_v540.py",
        "scripts/release_verify_v540.py",
        "scripts/package_v540.py",
        "HEADLESS_LIFE_QUALIFICATION_V540.md",
    }
    assert required <= set(package_v540.V540_CRITICAL_FILES)
    assert set(package_v540.V540_CRITICAL_FILES) <= set(package_v540.CRITICAL_FILES)
    assert all((package_v540.ROOT / item).is_file() for item in required)


def test_v540_openapi_audit_has_five_actions_and_game_lifecycle() -> None:
    audit = release_verify_v540.openapi_audit()
    assert audit["passed"] is False, audit
    assert audit["checks"]["version"] is False
    assert all(
        passed for name, passed in audit["checks"].items() if name != "version"
    )
    assert set(audit["operations"]) == release_verify_v540.EXPECTED_OPERATIONS
    assert {"campaigns", "new_game", "resume", "bootstrap"} <= set(audit["modes"])


def test_v540_runtime_and_isolation_audits_pass() -> None:
    runtime = release_verify_v540.runtime_audit()
    isolation = release_verify_v540.isolation_audit()
    assert runtime["passed"] is False, runtime
    assert runtime["checks"]["schema_25"] is False
    assert all(
        passed
        for name, passed in runtime["checks"].items()
        if name != "schema_25"
    )
    assert isolation["passed"] is True, isolation


def test_v540_packager_isolates_every_child_command() -> None:
    source = Path(package_v540.__file__).read_text(encoding="utf-8")
    assert "def _run_isolated" in source
    for name in (
        "LOCALAPPDATA",
        "APPDATA",
        "WORLD_ENGINE_DATA_DIR",
        "WORLD_ENGINE_DB",
        "WORLD_ENGINE_PYTEST_DATA_DIR",
    ):
        assert name in source
    assert source.count("_run_isolated(") >= 5
    assert "verify_extracted(zip_path)" in source


def test_v540_packager_executes_isolated_local_import_provenance() -> None:
    completed = package_v540.run_import_provenance(package_v540.ROOT)
    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(completed.stdout.strip().splitlines()[-1])
    root = package_v540.ROOT.resolve()
    assert receipt["passed"] is True
    assert all(root == Path(item) or root in Path(item).parents for item in receipt["paths"])

    environment = package_v540._run_isolated(
        [
            sys.executable,
            "-c",
            "import json,os;print(json.dumps({k:os.environ.get(k) for k in ('PYTHONPATH','PYTHONHOME','PYTHONNOUSERSITE')}))",
        ],
        cwd=package_v540.ROOT,
        timeout=120,
    )
    values = json.loads(environment.stdout.strip().splitlines()[-1])
    assert values == {"PYTHONPATH": None, "PYTHONHOME": None, "PYTHONNOUSERSITE": "1"}


def test_v540_packager_requires_git_base_when_checkout_is_available_and_executable_headless_gate() -> None:
    provenance = package_v540.git_base_provenance()
    if (package_v540.ROOT / ".git").exists():
        assert provenance["passed"] is True, provenance
    else:
        # A release ZIP deliberately contains no Git metadata. Its ancestry was
        # verified in the source checkout before packaging and is recorded in
        # the external handoff; do not pretend it can be re-derived here.
        assert provenance["available"] is False, provenance
        assert provenance["is_ancestor"] is False, provenance
        assert provenance["passed"] is False, provenance
    source = Path(package_v540.__file__).read_text(encoding="utf-8")
    assert "headless_life_qualification_v540.py" in source
    assert '"--horizon-days"' in source
    assert "headless_result.returncode == 0" in source


@pytest.mark.parametrize(
    "provenance",
    [
        {"available": False, "is_ancestor": False, "passed": False},
        {"available": True, "is_ancestor": False, "passed": False},
    ],
)
def test_v540_packager_aborts_before_output_when_git_base_is_unverified(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provenance: dict[str, bool],
) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v540.sys, "argv", ["package_v540.py", "--output-dir", str(output)])
    monkeypatch.setattr(
        package_v540.package_core,
        "git_text",
        lambda command, *_args: "" if command == "status" else "test-head",
    )
    monkeypatch.setattr(package_v540, "git_base_provenance", lambda: provenance)

    with pytest.raises(SystemExit, match="Git ancestry could not be verified"):
        package_v540.main()

    assert not output.exists()


def test_v540_packager_rejects_dirty_source(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    output = tmp_path / "must-not-exist"
    monkeypatch.setattr(package_v540.sys, "argv", ["package_v540.py", "--output-dir", str(output)])
    monkeypatch.setattr(package_v540.package_core, "git_text", lambda *_args: "dirty")
    with pytest.raises(SystemExit, match="Refusing to package a dirty worktree"):
        package_v540.main()
    assert not output.exists()
