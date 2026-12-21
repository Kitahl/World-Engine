"""Selection and evidence controls for the optional replay pass."""
import json

import pytest

import run_turn_controls as controls


def test_selection_uses_current_tests_only():
    root = controls.ROOT
    report = controls.read_object(root / "docs/c12_runtime_actions.json")
    selected, operations = controls.select_scenarios(root, report)
    assert selected and len(selected) == len(set(selected))
    assert all(any(test in selected for cases in paths.values() for test in cases)
               for paths in report["execution_by_operation"].values() if any(paths.values()))
    assert operations == set(report["execution_by_operation"])
    with pytest.raises(ValueError, match="Rebuild"):
        controls.select_scenarios(root, dict(report, index_sha256="stale"))
    paths = next(iter(report["execution_by_operation"].values()))
    paths["desktop"] = ["tests/../example.py::test_case"]
    with pytest.raises(ValueError, match="outside tests/"):
        controls.select_scenarios(root, report)
    paths["desktop"] = ["--help"]
    with pytest.raises(ValueError, match="pytest node"):
        controls.select_scenarios(root, report)


def test_ledger_rejects_evidence_if_source_changed(tmp_path, monkeypatch):
    output = tmp_path / "receipts"
    monkeypatch.setattr(controls.sys, "argv", ["test", "--run", "--output", str(output)])
    hashes = iter(["one", "two"])
    monkeypatch.setattr(controls, "fingerprint", lambda: next(hashes))
    monkeypatch.setattr(controls, "select_scenarios", lambda *_: (["example"], {"actor.move"}))
    monkeypatch.setattr(controls, "run_batch", lambda work: {"actor.move"})
    assert controls.main() == 1
    report = json.loads((output / "controls.json").read_text())
    assert not report["planned_and_replayed"] and report["unknown"] == ["actor.move"]


def test_batch_records_only_actual_keyed_fixture_actions(tmp_path):
    operations = controls.run_batch((tmp_path, 0, [
        "tests/test_c1_legacy_paths.py::test_local_inspections_and_rules_are_bound_to_hero"]))
    assert operations == {"equipment.interact:snapshot", "player.interact:options", "rules.generic:get_actor_rules"}
