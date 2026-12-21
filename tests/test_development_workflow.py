import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import development_workflow as workflow
    from ledger_reconcile import EVIDENCE
finally:
    sys.path.pop(0)


def test_evidence_matches_every_master_row(tmp_path):
    for name in (*EVIDENCE, "PLAYER_LIFE_MASTER_CHECKLIST.md"):
        (tmp_path / "docs").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "docs" / name, tmp_path / "docs" / name)
    assert workflow.reconcile(tmp_path)["errors"] == []
    p = tmp_path / "docs" / "PLAYER_LIFE_MASTER_CHECKLIST.md"
    p.write_text(p.read_text(encoding="utf8").replace("1. [x]", "1. [ ]", 1), encoding="utf8")
    assert workflow.reconcile(tmp_path)["errors"]


def test_contract_sync_preflight(tmp_path):
    for name in [workflow.CONTRACT, *workflow.TARGETS]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    version, drift = workflow.sync(tmp_path)
    assert not drift
    first = tmp_path / workflow.TARGETS[0]
    first.write_bytes(first.read_bytes().replace(version.encode(), b"0.1"))
    assert workflow.sync(tmp_path)[1] == [workflow.TARGETS[0]]
    last = tmp_path / workflow.TARGETS[-1]
    last.write_bytes(b"missing marker")
    with pytest.raises(ValueError):
        workflow.sync(tmp_path, True)
    assert b"WE-ACTION-CONTRACT-0.1" in first.read_bytes()
    shutil.copyfile(ROOT / workflow.TARGETS[-1], last)
    workflow.sync(tmp_path, True)
    assert workflow.sync(tmp_path)[1] == []


def test_selection_and_static_sites():
    manifest = workflow.runner.load_manifest(ROOT)
    assert workflow.plan(ROOT, manifest, [57], [])
    assert len(workflow.plan(ROOT, manifest, [], ["world_engine/engine.py"])) == len(manifest.groups)
    with pytest.raises(ValueError):
        workflow.plan(ROOT, manifest, [999], [])
    assert "player.business.interact" in workflow.inventory(ROOT)
