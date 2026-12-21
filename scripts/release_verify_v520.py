#!/usr/bin/env python3
"""Generate scoped World Engine 5.2.0 release audits.

This verifier reuses the mature schema/OpenAPI/runtime audits and adds explicit
5.2.0 action-time, Session-shell, bridge, benchmark, and documentation gates.
It does not run or claim the full pytest suite; package_v520 owns that evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import world_engine_companion as companion
from scripts import release_verify_v510 as inherited
from world_engine.action_time import (
    ACTION_TIME_POLICY_VERSION,
    MAX_PLAYER_TIME_ADVANCE_MINUTES,
    STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES,
    public_action_time_policy,
)

RELEASE = "5.2.0"
EXPECTED_SCHEMA = 24
DESKTOP_PROJECTION = "WE-DESKTOP-5.1.0"
CONTEXT_RECEIPT = "benchmarks/WORLD_ENGINE_V511_PATCH2_CONTEXT_CAPACITY.json"

UI_REQUIRED_MARKERS: dict[str, tuple[str, ...]] = {
    "companion_ui/index.html": (
        "World Engine 5.2.0 Companion",
        'id="session-feed"',
        'id="settings-dialog"',
        'id="map-dialog"',
        'id="character-dialog"',
        'id="journal-dialog"',
        'id="forge-dialog"',
        'id="ambience-toggle"',
        'id="ambience-volume"',
        'id="ambience-status"',
        'id="connect-button"',
    ),
    "companion_ui/app.js": (
        DESKTOP_PROJECTION,
        "session-feed",
        "settings-dialog",
        "map-dialog",
        "character-dialog",
        "journal-dialog",
        "forge-dialog",
        "map-art",
        "connection_setup",
    ),
    "companion_ui/app.css": (
        ".session-shell",
        ".session-bar",
        ".map-art",
    ),
}

UI_FORBIDDEN_MARKERS: dict[str, tuple[str, ...]] = {
    "companion_ui/index.html": ("mode-rail",),
    "companion_ui/app.css": ("mode-rail",),
    "companion_ui/app.js": ("mode-rail", "MODES", "currentMode"),
}

REQUIRED_BRIDGE_TESTS = (
    "tests/test_v510_bridge_surface.py",
    "tests/test_v510_static_ui.py",
    "tests/test_v511_offline_music.py",
)
EXPECTED_CONNECTION_SETUP_ACTIONS = frozenset(
    {"copy_public_url", "copy_action_schema", "diagnose"}
)

REQUIRED_RELEASE_FILES = (
    "world_engine/action_time.py",
    "tests/test_v520_action_time.py",
    "scripts/headless_player_v511.py",
    "scripts/benchmark_context_capacity_v511_patch2.py",
    CONTEXT_RECEIPT,
    "scripts/release_verify_v520.py",
    "scripts/package_v520.py",
    "tests/test_v520_release_package.py",
    "V5_2_0_CHANGELOG.md",
    "BUILD_REPORT_V520.md",
    "BUGFIX_REPORT_V520.md",
    "HEADLESS_PLAYER_V520.md",
    "world_engine_companion.py",
    "companion_ui/index.html",
    "companion_ui/app.css",
    "companion_ui/app.js",
    "companion_ui/ambient_audio.js",
    *REQUIRED_BRIDGE_TESTS,
)


def _write(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def release_metadata_audit() -> dict[str, Any]:
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    companion_source = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    policy_source = (ROOT / "world_engine" / "turn_policy.py").read_text(encoding="utf-8")
    missing_files = sorted(item for item in REQUIRED_RELEASE_FILES if not (ROOT / item).is_file())
    checks = {
        "app_api_version": 'version="5.2.0"' in app_source,
        "app_engine_receipt_version": 'ENGINE_VERSION = "5.2.0"' in app_source,
        "turn_policy_fallback_version": 'packet.get("engine_version", "5.2.0")' in policy_source,
        "companion_product_identity": "World Engine 5.2.0" in companion_source,
        "schema_unchanged": EXPECTED_SCHEMA == 24,
        "projection_unchanged": DESKTOP_PROJECTION in (ROOT / "companion_ui" / "app.js").read_text(encoding="utf-8"),
        "release_files_present": not missing_files,
        "obsolete_action_time_test_absent": not (ROOT / "tests" / "test_v512_action_time.py").exists(),
    }
    return {
        "release": RELEASE,
        "expected_schema": EXPECTED_SCHEMA,
        "desktop_projection": DESKTOP_PROJECTION,
        "missing_release_files": missing_files,
        "checks": checks,
        "passed": all(checks.values()),
    }


def action_time_audit() -> dict[str, Any]:
    policy = public_action_time_policy()
    router_source = (ROOT / "world_engine" / "turn_router.py").read_text(encoding="utf-8")
    player_source = (ROOT / "scripts" / "headless_player_v511.py").read_text(encoding="utf-8")
    semantic_markers = (
        "failed mechanical attempts consume their planned time",
        "rest and explicit waits report kernel-owned time and are never counted twice",
        "combat uses its own round clock",
        "read-only inspection consumes no canonical world time",
    )
    checks = {
        "policy_version": policy.get("version") == ACTION_TIME_POLICY_VERSION == "WE-ACTION-TIME-1.0",
        "estimate_field": policy.get("estimate_field") == "estimated_minutes",
        "estimate_field_at_intent": policy.get("estimate_field_location") == "intent",
        "automatic_simulation": policy.get("automatic_time_simulation") is True,
        "explicit_wait_cap_1440": STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES == 1_440
        and policy.get("explicit_wait_maximum_minutes") == 1_440,
        "aggregate_cap_30_days": MAX_PLAYER_TIME_ADVANCE_MINUTES == 43_200
        and policy.get("aggregate_turn_maximum_minutes") == 43_200,
        "twenty_intent_cap": "MAX_INTENTS = 20" in player_source
        and "a turn may contain at most 20 intents" in router_source,
        "canonical_multihop_route": policy.get("baselines", {}).get("travel", {}).get("mode") == "canonical_route"
        and policy.get("baselines", {}).get("travel", {}).get("basis") == "location_links.travel_hours",
        "semantic_rules_published": all(
            any(marker in value for value in policy.get("semantics", []))
            for marker in semantic_markers
        ),
        "partial_commit_recovery": all(
            marker in router_source
            for marker in (
                "ACTION_TIME_ADMIN_REPAIR_REQUIRED",
                "PENDING_TURN_RECONCILIATION_REQUIRED",
                "action_committed_time_pending",
                "time_committed_verification_pending",
                '"retry_blocked": True',
            )
        ),
    }
    return {"release": RELEASE, "policy": policy, "checks": checks, "passed": all(checks.values())}


def ui_shell_audit() -> dict[str, Any]:
    sources = {
        relative: (ROOT / relative).read_text(encoding="utf-8")
        for relative in set(UI_REQUIRED_MARKERS) | set(UI_FORBIDDEN_MARKERS)
    }
    missing_required = {
        relative: [marker for marker in markers if marker not in sources[relative]]
        for relative, markers in UI_REQUIRED_MARKERS.items()
    }
    missing_required = {key: value for key, value in missing_required.items() if value}
    forbidden_present = {
        relative: [marker for marker in markers if re.search(rf"\b{re.escape(marker)}\b", sources[relative])]
        for relative, markers in UI_FORBIDDEN_MARKERS.items()
    }
    forbidden_present = {key: value for key, value in forbidden_present.items() if value}
    html = sources["companion_ui/index.html"]
    navigation_labels = sorted(
        {
            match.casefold()
            for match in re.findall(
                r"<(?:button|a)\b[^>]*>\s*(Dialogue|Combat)\s*</(?:button|a)>",
                html,
                flags=re.IGNORECASE,
            )
        }
    )
    checks = {
        "required_shell_markers": not missing_required,
        "legacy_shell_markers_absent": not forbidden_present,
        "dialogue_combat_not_navigation": not navigation_labels,
        "projection_schema_retained": DESKTOP_PROJECTION in sources["companion_ui/app.js"],
    }
    return {
        "release": RELEASE,
        "missing_required_markers": missing_required,
        "forbidden_markers_present": forbidden_present,
        "forbidden_navigation_labels_present": navigation_labels,
        "checks": checks,
        "passed": all(checks.values()),
    }


def bridge_security_audit() -> dict[str, Any]:
    companion_source = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    js_source = (ROOT / "companion_ui" / "app.js").read_text(encoding="utf-8")
    missing_tests = sorted(path for path in REQUIRED_BRIDGE_TESTS if not (ROOT / path).is_file())
    checks = {
        "connection_setup_bridge_method": "def connection_setup(" in companion_source,
        "connection_setup_ui_call": "connection_setup" in js_source,
        "connection_setup_actions_exact": companion._CONNECTION_SETUP_ACTIONS
        == EXPECTED_CONNECTION_SETUP_ACTIONS,
        "bridge_security_tests_present": not missing_tests,
        "bridge_test_pins_connection_setup": "connection_setup" in (ROOT / "tests" / "test_v510_bridge_surface.py").read_text(encoding="utf-8"),
        "arbitrary_copy_text_bridge_absent": "def copy_text(" not in companion_source
        and "window.pywebview.api.copy_text" not in js_source,
        "real_schema_size_regression_present": '"x" * 20_000' in (ROOT / "tests" / "test_v510_bridge_surface.py").read_text(encoding="utf-8"),
        "bounded_setup_clipboard_path": "_clipboard_write_bounded(value" in companion_source
        and "else 1_000_000" in companion_source,
        "companion_server_header_5_2": 'server_version = "WorldEngineCompanion/5.2.0"' in companion_source,
    }
    return {
        "release": RELEASE,
        "required_bridge_security_tests": list(REQUIRED_BRIDGE_TESTS),
        "expected_connection_setup_actions": sorted(EXPECTED_CONNECTION_SETUP_ACTIONS),
        "missing_bridge_security_tests": missing_tests,
        "checks": checks,
        "passed": all(checks.values()),
    }


def context_capacity_audit(*, receipt_path: str = CONTEXT_RECEIPT) -> dict[str, Any]:
    path = ROOT / receipt_path
    receipt = json.loads(path.read_text(encoding="utf-8"))
    qualification = receipt.get("qualification") or {}
    expected_true = (
        "determinism_pass",
        "exact_char_accounting_pass",
        "player_confidentiality_pass",
        "source_private_canaries_seeded",
        "all_authorized_candidates_fit_at_60000",
    )
    expected_code_paths = (
        "scripts/benchmark_context_capacity_v511_patch2.py",
        "world_engine/action_time.py",
        "world_engine/turn_router.py",
    )
    receipt_hashes = receipt.get("code_sha256") or {}
    actual_hashes = {
        relative: hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        for relative in expected_code_paths
    }
    measured = set((receipt.get("claim_boundary") or {}).get("measured") or [])
    not_measured = set((receipt.get("claim_boundary") or {}).get("not_measured") or [])
    checks = {
        "receipt_version": receipt.get("receipt_version") == "WE511-CONTEXT-CAPACITY-1.0",
        "qualification_keys_exact_and_true": set(qualification) == set(expected_true)
        and all(qualification.get(key) is True for key in expected_true),
        "measured_code_hashes_current": set(receipt_hashes) == set(expected_code_paths)
        and receipt_hashes == actual_hashes,
        "measured_boundary_exact": measured == {
            "compiler capacity",
            "candidate and character coverage",
            "determinism",
            "confidentiality canaries",
            "compile latency",
        },
        "quality_limits_explicit": not_measured == {
            "LLM prose quality",
            "subjective story quality",
            "hosted model recall",
        },
    }
    return {
        "release": RELEASE,
        "receipt": receipt_path,
        "qualification": qualification,
        "expected_true_qualification_keys": list(expected_true),
        "measured_code_paths": list(expected_code_paths),
        "checks": checks,
        "passed": all(checks.values()),
    }


def documentation_audit() -> dict[str, Any]:
    required = {
        "V5_2_0_CHANGELOG.md": ("estimated_minutes", "session-feed", "PENDING"),
        "BUILD_REPORT_V520.md": ("partial_failed", "WE-DESKTOP-5.1.0", "PENDING"),
        "BUGFIX_REPORT_V520.md": ("operator reconciliation", "connection_setup", "PENDING"),
        "HEADLESS_PLAYER_V520.md": ("43,200", "20 intents", "pending_recovery", "PENDING"),
    }
    missing_markers: dict[str, list[str]] = {}
    for relative, markers in required.items():
        source = (ROOT / relative).read_text(encoding="utf-8") if (ROOT / relative).is_file() else ""
        folded = source.casefold()
        missing = [marker for marker in markers if marker.casefold() not in folded]
        if missing:
            missing_markers[relative] = missing
    checks = {
        "required_document_markers": not missing_markers,
        "no_final_handoff_present": not (ROOT / "WORLD_ENGINE_V520_HANDOFF.json").exists(),
    }
    return {
        "release": RELEASE,
        "missing_document_markers": missing_markers,
        "evidence_status": "pending final source and clean-extract verification",
        "checks": checks,
        "passed": all(checks.values()),
    }


def run_audits() -> dict[str, dict[str, Any]]:
    inherited.RELEASE = RELEASE
    inherited.EXPECTED_SCHEMA = EXPECTED_SCHEMA
    results = inherited.run_audits()
    results.update(
        {
            "release_metadata": release_metadata_audit(),
            "action_time": action_time_audit(),
            "ui_shell": ui_shell_audit(),
            "bridge_security": bridge_security_audit(),
            "context_capacity": context_capacity_audit(),
            "documentation": documentation_audit(),
        }
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = run_audits()
    for name, result in results.items():
        _write(args.output_dir / f"WORLD_ENGINE_V520_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "release audits only",
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
        "final_evidence_status": "pending package_v520",
        "audits": {name: bool(result["passed"]) for name, result in results.items()},
    }
    summary["passed"] = all(summary["audits"].values())
    _write(args.output_dir / "WORLD_ENGINE_V520_RELEASE_AUDIT.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
