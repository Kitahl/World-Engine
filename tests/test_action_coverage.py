import hashlib
import json

import pytest

from scripts.action_coverage import build_report
from scripts.checklist_runner import source_fingerprint


ACTION = "actor.move"
REST = "rules.generic:rest / short"
TEST = "tests/test_sample.py::test_runtime"


def write_report(directory, name, payload):
    result = directory / name
    result.write_text(json.dumps(payload), encoding="utf-8")
    return result


@pytest.fixture
def coverage_inputs(tmp_path):
    indexed_source = tmp_path / "router.py"
    indexed_source.write_text("# current action index source\n", encoding="utf-8")
    test_file = tmp_path / "tests/test_sample.py"
    test_file.parent.mkdir()
    test_file.write_text("def test_runtime(): pass\n", encoding="utf-8")
    index = write_report(tmp_path, "index.json", {
        "contract_version": "2.26",
        "families": [{"operations": [{"action_id": ACTION}, {"action_id": REST}]}],
        "summary": {"operation_count": 2},
        "working_source_sha256": {
            "router.py": hashlib.sha256(indexed_source.read_text(encoding="utf-8").encode()).hexdigest(),
        },
    })
    fingerprint = source_fingerprint(tmp_path, [indexed_source, test_file])

    def report(name, controller, *, action=ACTION, status="PASS"):
        return write_report(tmp_path, name, {
            "schema_version": 1, "mode": "run", "overall_status": status,
            "source_fingerprint": {"before": fingerprint, "after": fingerprint, "changed_during_run": False},
            "test_units": [{"status": "PASS", "selectors": ["tests/test_sample.py"], "action_witnesses": [
                {"action_id": action, "controller": controller, "test": TEST},
            ]}],
            "observed_public_actions": {action: {controller: [TEST, TEST]}},
        })

    return tmp_path, index, report


def test_coverage_merges_current_reports_by_operation_and_controller(coverage_inputs):
    root, index, report = coverage_inputs
    desktop = report("desktop.json", "desktop")
    http = report("http.json", "http", action=REST)
    result = {}
    markdown = build_report(root, index, [desktop, http, desktop], runtime_index=result)
    assert result["observed_count"] == 2
    assert result["index_sha256"] == hashlib.sha256(index.read_bytes()).hexdigest()
    assert result["execution_by_operation"][ACTION] == {"desktop": [TEST], "http": [], "router": []}
    assert result["execution_by_operation"][REST]["http"] == [TEST]
    assert "2 operations. 2 observed" in markdown
    assert f"| `{ACTION}` | `{TEST}` | UNKNOWN | UNKNOWN |" in markdown
    assert f"| `{REST}` | UNKNOWN | `{TEST}` | UNKNOWN |" in markdown
    assert "1 unique witnesses" in markdown
    assert "Files outside the recorded sets" in markdown


def test_coverage_excludes_failed_stale_and_unindexed_evidence(coverage_inputs):
    root, index, report = coverage_inputs
    failed = report("failed.json", "desktop", status="FAIL")
    unknown = report("mismatched.json", "http", action="actor.move:unindexed")
    stale = report("stale.json", "router")
    changed = json.loads(stale.read_text(encoding="utf-8"))
    changed["source_fingerprint"]["changed_during_run"] = True
    write_report(root, stale.name, changed)
    result = {}
    markdown = build_report(root, index, [failed, unknown, stale], runtime_index=result)
    assert result["observed_count"] == 0 and not result["accepted_source_fingerprints"]
    assert not any(result["execution_by_operation"][ACTION].values())
    assert "0 observed" in markdown and "0 accepted of 3" in markdown
    assert "aggregate must be a passing run" in markdown
    assert "unknown operation ID" in markdown
    assert "stale or has an incomplete fingerprint" in markdown
    assert f"| `{ACTION}` | UNKNOWN | UNKNOWN | UNKNOWN |" in markdown


def test_coverage_checks_test_selector_and_aggregate_against_passing_units(coverage_inputs):
    root, index, report = coverage_inputs
    mismatch = report("mismatch.json", "desktop")
    data = json.loads(mismatch.read_text(encoding="utf-8"))
    data["observed_public_actions"][ACTION]["desktop"] = ["tests/test_sample.py::test_other"]
    write_report(root, mismatch.name, data)
    wrong_selector = report("selector.json", "http")
    data = json.loads(wrong_selector.read_text(encoding="utf-8"))
    data["test_units"][0]["selectors"] = ["tests/test_sample.py::test_other"]
    write_report(root, wrong_selector.name, data)
    markdown = build_report(root, index, [mismatch, wrong_selector])
    assert "witness aggregate differs" in markdown
    assert "outside the test unit's selectors" in markdown
    assert "0 observed" in markdown


def test_coverage_checks_current_checkout_and_index_source(coverage_inputs):
    root, index, report = coverage_inputs
    before = report("before.json", "desktop")
    (root / "tests/test_sample.py").write_text("def test_new(): pass\n", encoding="utf-8")
    markdown = build_report(root, index, [before])
    assert "1 changed recorded files" in markdown
    assert "0 observed" in markdown
    (root / "router.py").write_text("# changed router\n", encoding="utf-8")
    with pytest.raises(ValueError, match="action index cites changed source router.py"):
        build_report(root, index, [before])
