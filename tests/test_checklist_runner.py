from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "checklist_runner.py"
SPEC = importlib.util.spec_from_file_location("checklist_runner", MODULE_PATH)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "world_engine").mkdir()
    (root / "scripts").mkdir()
    checklist = "\n".join(
        f"{number}. [{'x' if number in {1, 158} else ' '}] Row {number}"
        for number in range(1, 159)
    )
    (root / "docs" / "PLAYER_LIFE_MASTER_CHECKLIST.md").write_text(
        checklist + "\n", encoding="utf-8"
    )
    (root / "world_engine" / "alpha.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "world_engine" / "beta.py").write_text("VALUE = 2\n", encoding="utf-8")
    (root / "tests" / "test_alpha.py").write_text(
        "def test_alpha(): pass\n", encoding="utf-8"
    )
    (root / "tests" / "test_beta.py").write_text(
        "def test_beta(): pass\n", encoding="utf-8"
    )
    (root / "conftest.py").write_text("# isolation fixture\n", encoding="utf-8")
    return root


def _manifest(root: Path, *, mutate=None) -> Path:
    payload = {
        "version": 1,
        "checklist": "docs/PLAYER_LIFE_MASTER_CHECKLIST.md",
        "common_sources": ["conftest.py"],
        "groups": [
            {
                "id": "alpha",
                "rows": [1, 2],
                "sources": ["world_engine/alpha.py"],
                "tests": ["tests/test_alpha.py::test_alpha"],
                "note": "alpha evidence",
            },
            {
                "id": "beta",
                "rows": [2, 3],
                "sources": ["world_engine/beta.py"],
                "tests": ["tests/test_beta.py"],
                "note": "beta evidence",
            },
        ],
    }
    if mutate:
        mutate(payload)
    path = root / "docs" / "checklist_automation.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _junit(path: Path, body: str, tests: int = 1) -> None:
    path.write_text(
        f'<testsuites><testsuite tests="{tests}">{body}</testsuite></testsuites>',
        encoding="utf-8",
    )


def _passing_unit(root, output, unit, timeout):
    del root, output, timeout
    return {
        **unit,
        "status": "PASS",
        "returncode": 0,
        "counts": {"total": 1, "passed": 1, "failures": 0, "errors": 0, "skipped": 0},
        "failed_testcases": [],
        "skipped_testcases": [],
        "infrastructure": [],
        "timed_out": False,
        "command": ["pytest", *unit["selectors"]],
        "command_text": "pytest " + " ".join(unit["selectors"]),
        "started_at": "2026-01-01T00:00:00Z",
        "finished_at": "2026-01-01T00:00:01Z",
        "junit": f"{unit['id']}.junit.xml",
        "log": f"{unit['id']}.log",
    }


def test_parse_checklist_preserves_all_original_markers(tmp_path):
    root = _repo(tmp_path)

    rows = runner.parse_checklist(root / "docs" / "PLAYER_LIFE_MASTER_CHECKLIST.md")

    assert len(rows) == 158
    assert rows[0].checked is True
    assert rows[1].checked is False
    assert rows[-1].checked is True


def test_changed_selection_is_exact_and_conservative(tmp_path):
    root = _repo(tmp_path)
    manifest = runner.load_manifest(root, _manifest(root))

    assert [
        group.id
        for group in runner.select_groups(manifest, [], ["world_engine/alpha.py"], root)
    ] == ["alpha"]
    assert [
        group.id for group in runner.select_groups(manifest, [], ["conftest.py"], root)
    ] == ["alpha", "beta"]
    assert [
        group.id for group in runner.select_groups(manifest, [], ["README.md"], root)
    ] == ["alpha", "beta"]
    assert [
        group.id
        for group in runner.select_groups(
            manifest, ["beta"], ["world_engine/alpha.py"], root
        )
    ] == ["alpha", "beta"]


def test_test_units_deduplicate_and_whole_file_supersedes_nodeids(tmp_path):
    root = _repo(tmp_path)
    path = _manifest(
        root,
        mutate=lambda payload: payload["groups"][1].update(
            {
                "tests": ["tests/test_alpha.py"],
                "sources": ["world_engine/beta.py"],
            }
        ),
    )
    manifest = runner.load_manifest(root, path)

    units = runner.build_test_units(manifest.groups)

    assert len(units) == 1
    assert units[0]["selectors"] == ["tests/test_alpha.py"]
    assert units[0]["groups"] == ["alpha", "beta"]


@pytest.mark.parametrize(
    "mutation, message",
    [
        (
            lambda payload: payload["groups"][0].update({"sources": ["../outside.py"]}),
            "unsafe",
        ),
        (
            lambda payload: payload["groups"][0].update({"tests": ["--maxfail=1"]}),
            "unsafe",
        ),
        (
            lambda payload: payload["groups"][0].update(
                {"tests": ["world_engine/alpha.py"]}
            ),
            "tests/*.py",
        ),
    ],
)
def test_manifest_rejects_unsafe_paths_and_options(tmp_path, mutation, message):
    root = _repo(tmp_path)
    manifest_path = _manifest(root, mutate=mutation)

    with pytest.raises(runner.ManifestError, match=message.replace("*", r"\*")):
        runner.load_manifest(root, manifest_path)


def test_junit_pass_failure_error_skip_empty_and_nonzero(tmp_path):
    xml = tmp_path / "results.xml"
    _junit(xml, '<testcase classname="tests.test_x" name="test_ok"/>')
    assert runner.classify_junit(xml, 0)["status"] == "PASS"

    _junit(
        xml,
        '<testcase classname="tests.test_x" name="test_bad"><failure message="boom"/></testcase>',
    )
    failed = runner.classify_junit(xml, 1)
    assert failed["status"] == "FAIL"
    assert failed["failed_testcases"][0]["test"].endswith("::test_bad")

    _junit(
        xml,
        '<testcase classname="tests.test_x" name="test_error"><error message="broken"/></testcase>',
    )
    assert runner.classify_junit(xml, 1)["status"] == "ERROR"

    _junit(
        xml, '<testcase classname="tests.test_x" name="test_skip"><skipped/></testcase>'
    )
    assert runner.classify_junit(xml, 0)["status"] == "SKIPPED"

    _junit(xml, "", tests=0)
    assert runner.classify_junit(xml, 0)["status"] == "INFRASTRUCTURE"

    _junit(xml, '<testcase classname="tests.test_x" name="test_ok"/>')
    assert runner.classify_junit(xml, 3)["status"] == "INFRASTRUCTURE"
    assert (
        runner.classify_junit(tmp_path / "missing.xml", 5)["status"] == "INFRASTRUCTURE"
    )
    assert runner.classify_junit(xml, -1, timed_out=True)["status"] == "TIMEOUT"


def test_isolated_environment_overrides_test_data_root_and_strips_credentials(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WORLD_ENGINE_PYTEST_DATA_DIR", "C:/danger/ambient")
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("WORLD_ENGINE_PUBLIC_URL", "https://public.example")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--lf")

    env = runner.isolated_environment(tmp_path)

    assert env["WORLD_ENGINE_PYTEST_DATA_DIR"] == str(tmp_path / "data")
    assert env["WORLD_ENGINE_DB"] == str(tmp_path / "data" / "world_engine.sqlite3")
    assert env["PYTEST_ADDOPTS"] == ""
    assert "WORLD_ENGINE_API_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert "WORLD_ENGINE_PUBLIC_URL" not in env


def test_source_change_forces_stale_and_report_does_not_edit_checklist(tmp_path):
    root = _repo(tmp_path)
    manifest = runner.load_manifest(root, _manifest(root))
    checklist_path = root / manifest.checklist
    checklist_before = checklist_path.read_bytes()

    def mutating_runner(call_root, output, unit, timeout):
        (call_root / "world_engine" / "alpha.py").write_text(
            "VALUE = 99\n", encoding="utf-8"
        )
        return _passing_unit(call_root, output, unit, timeout)

    report = runner.execute(
        root=root,
        manifest=manifest,
        selected_groups=(manifest.groups[0],),
        run=True,
        workers=1,
        timeout=10,
        output=root / "reports" / "run",
        argv=["--run", "--group", "alpha"],
        unit_runner=mutating_runner,
    )

    assert report["overall_status"] == "STALE"
    assert report["source_fingerprint"]["changed_during_run"] is True
    assert checklist_path.read_bytes() == checklist_before
    first_row = report["rows"][0]
    assert first_row["original_marker"] == "[x]"
    assert first_row["evidence_status"] == "STALE"
    assert report["groups"][0]["status"] == "STALE"
    assert report["groups"][0]["test_status"] == "PASS"
    assert report["test_units"][0]["status"] == "PASS"
    assert "does not certify feature completeness" in report["disclaimer"]
    written = json.loads(
        (root / "reports" / "run" / "report.json").read_text(encoding="utf-8")
    )
    assert written["overall_status"] == "STALE"


@pytest.mark.parametrize("change", ["add", "delete"])
def test_added_or_deleted_source_file_forces_stale_without_losing_report(
    tmp_path, change
):
    root = _repo(tmp_path)
    manifest = runner.load_manifest(root, _manifest(root))

    def changing_runner(call_root, output, unit, timeout):
        if change == "add":
            (call_root / "world_engine" / "new_during_test.py").write_text(
                "NEW = True\n", encoding="utf-8"
            )
        else:
            (call_root / "world_engine" / "alpha.py").unlink()
        return _passing_unit(call_root, output, unit, timeout)

    output = root / "reports" / change
    report = runner.execute(
        root=root,
        manifest=manifest,
        selected_groups=(manifest.groups[0],),
        run=True,
        workers=1,
        timeout=10,
        output=output,
        argv=["--run", "--group", "alpha"],
        unit_runner=changing_runner,
    )

    assert report["overall_status"] == "STALE"
    assert report["groups"][0]["status"] == "STALE"
    assert (output / "report.json").is_file()
    after_files = report["source_fingerprint"]["after"]["files"]
    if change == "add":
        assert "world_engine/new_during_test.py" in after_files
    else:
        assert after_files["world_engine/alpha.py"] == "MISSING"


def test_passing_units_with_no_stale_change_produce_partial_evidence_pass(tmp_path):
    root = _repo(tmp_path)
    manifest = runner.load_manifest(root, _manifest(root))

    report = runner.execute(
        root=root,
        manifest=manifest,
        selected_groups=(manifest.groups[0],),
        run=True,
        workers=1,
        timeout=10,
        output=root / "reports" / "pass",
        argv=["--run", "--group", "alpha"],
        unit_runner=_passing_unit,
    )

    assert report["overall_status"] == "PASS"
    assert report["rows"][1]["mapped_groups"] == ["alpha", "beta"]
    assert report["rows"][1]["selected_groups"] == ["alpha"]
    assert report["rows"][1]["evidence_status"] == "PASS"
    assert report["rows"][2]["evidence_status"] == "NOT_SELECTED"
