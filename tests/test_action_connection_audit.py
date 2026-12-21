from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

from scripts.audit_player_action_connections import (
    LEGACY_RUNTIME_NOTE,
    build_action_connection_audit,
)
from world_engine.action_contracts import PUBLIC_ACTION_CAPABILITIES
from world_engine.pbem import (
    DIRECT_CONSEQUENCE_CAPABILITIES,
    LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
)
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.public_turn_contract import PUBLIC_TURN_ALLOWED_CAPABILITIES


def _failure_codes(report: dict) -> set[tuple[str, str, str]]:
    return {
        (row["capability_id"], row["code"], row["field"])
        for row in report["hard_failures"]
    }


def test_production_audit_maps_every_static_admitted_capability_without_a_verdict():
    report = build_action_connection_audit()
    admitted = (
        PUBLIC_TURN_ALLOWED_CAPABILITIES
        & PUBLIC_ACTION_CAPABILITIES
        - DIRECT_CONSEQUENCE_CAPABILITIES
        - LEGACY_UNSAFE_PUBLIC_CAPABILITIES
    )

    assert report["hard_failures"] == []
    assert [row["capability_id"] for row in report["capabilities"]] == sorted(admitted)
    assert report["summary"] == {
        "admitted_capability_count": len(admitted),
        "hard_failure_count": 0,
        "legacy_runtime_witness_required_count": len(admitted) - len(PUBLIC_ACTION_REGISTRY),
        "registered_capability_count": len(PUBLIC_ACTION_REGISTRY),
    }
    assert report["interpretation"] == (
        "read-only structural audit; not a release gate verdict"
    )
    assert report["scope"] == {
        "campaign_disabled_state": "not measured; no campaign database is opened",
        "feasibility": "not measured",
        "target_field_binding": "not measured; this audit cannot infer all IDs",
    }

    by_id = {row["capability_id"]: row for row in report["capabilities"]}
    for capability_id in admitted:
        row = by_id[capability_id]
        assert row["canonical_schema"]["exists"] is True
        assert len(row["canonical_schema"]["sha256"]) == 64
        assert row["measurements"] == {
            "feasibility": (
                "unmeasured; execution must revalidate current state and resources"
            ),
            "target_field_binding": (
                "unmeasured; contract shape cannot infer every actor-safe target ID"
            ),
        }
        provider = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if provider is None:
            assert row["routing"] == {
                "hooks": None,
                "kind": "legacy",
                "note": LEGACY_RUNTIME_NOTE,
            }
            assert row["discovery"] == {
                "entries": [],
                "source": "not registered",
                "status": "runtime witness required",
            }
        else:
            assert row["routing"]["kind"] == "registered"
            assert all(
                hook["registered"] for hook in row["routing"]["hooks"].values()
            )
            assert row["discovery"]["status"] == "valid"
            assert row["discovery"]["entries"]


def test_missing_registered_hook_is_a_hard_failure():
    provider = replace(PUBLIC_ACTION_REGISTRY.require("player.farming.interact"))
    object.__setattr__(provider, "executor", None)

    report = build_action_connection_audit(registry=(provider,))

    assert report["summary"]["hard_failure_count"] >= 1
    assert (
        "player.farming.interact",
        "registered_hook_invalid",
        "executor",
    ) in _failure_codes(report)


def test_invalid_declared_discovery_entry_is_a_hard_failure():
    provider = replace(PUBLIC_ACTION_REGISTRY.require("player.discovery.interact"))
    object.__setattr__(
        provider,
        "metadata",
        MappingProxyType({"discovery_entry_actions": ("caller_invented",)}),
    )

    report = build_action_connection_audit(registry=(provider,))

    assert (
        "player.discovery.interact",
        "discovery_entry_invalid",
        "discovery_entry_actions",
    ) in _failure_codes(report)
    row = next(
        row
        for row in report["capabilities"]
        if row["capability_id"] == "player.discovery.interact"
    )
    assert row["discovery"]["status"] == "invalid"
    assert row["discovery"]["entries"] == []


def test_schema_generation_failure_is_a_hard_failure():
    def broken_schema(_capability_id: str) -> dict:
        raise RuntimeError("synthetic contract failure")

    report = build_action_connection_audit(schema_loader=broken_schema)

    assert report["summary"]["hard_failure_count"] == len(report["capabilities"])
    assert {
        row["code"] for row in report["hard_failures"]
    } == {"canonical_schema_unavailable"}


def test_cli_runs_outside_repository_without_engine_or_save_creation(tmp_path: Path):
    script = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "audit_player_action_connections.py"
    )
    completed = subprocess.run(
        [sys.executable, "-I", str(script)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["hard_failures"] == []
    assert report["summary"]["admitted_capability_count"] == len(
        PUBLIC_ACTION_CAPABILITIES
    )

    probe = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            (
                "import json,runpy,sys;"
                f"ns=runpy.run_path({str(script)!r});"
                "ns['build_action_connection_audit']();"
                "print(json.dumps({'app': 'app' in sys.modules, "
                "'engine': 'world_engine.engine' in sys.modules}))"
            ),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert json.loads(probe.stdout) == {"app": False, "engine": False}
    assert list(tmp_path.iterdir()) == []
