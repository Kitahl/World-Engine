#!/usr/bin/env python3
"""Generate scoped World Engine 5.3.0 ChatGPT-first release audits."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as api
import world_engine_companion as companion
from world_engine import WorldEngine
from world_engine.openapi_compat import PUBLIC_ACTION_OPERATION_IDS, object_schema_paths_missing_properties

RELEASE = "5.3.0"
EXPECTED_SCHEMA = 24
EXPECTED_ACTIONS = frozenset(
    {"buildImageCue", "publishPresentation", "recordImageGeneration", "resolveTurn", "saveVisualProfile"}
)
EXPECTED_SETUP_ACTIONS = frozenset(
    {"copy_public_url", "copy_action_schema", "copy_world_engine_key", "copy_gpt_instructions", "diagnose"}
)
EXPECTED_EXTERNAL_TARGETS = frozenset({"ngrok_dashboard", "gpt_builder", "gpt_play"})
REQUIRED_FILES = (
    "CUSTOM_GPT_INSTRUCTIONS_V530.txt",
    "scripts/release_verify_v530.py",
    "scripts/package_v530.py",
    "tests/test_v530_chatgpt_first_play.py",
    "tests/test_v530_release_package.py",
    "V5_3_0_CHANGELOG.md",
    "BUILD_REPORT_V530.md",
    "BUGFIX_REPORT_V530.md",
    "CHATGPT_FIRST_PLAY_V530.md",
)


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def identity_audit() -> dict[str, Any]:
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    companion_source = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    html = (ROOT / "companion_ui" / "index.html").read_text(encoding="utf-8")
    instructions = (ROOT / "CUSTOM_GPT_INSTRUCTIONS_V530.txt").read_text(encoding="utf-8")
    missing = [item for item in REQUIRED_FILES if not (ROOT / item).is_file()]
    checks = {
        "app_version": 'version="5.3.0"' in app_source,
        "receipt_version": 'ENGINE_VERSION = "5.3.0"' in app_source,
        "companion_version": "World Engine 5.3.0" in companion_source,
        "ui_version": "World Engine 5.3.0 Companion" in html,
        "active_instruction_file": companion._GPT_INSTRUCTIONS_FILE == "CUSTOM_GPT_INSTRUCTIONS_V530.txt",
        "instruction_limit": len(instructions.encode("utf-8")) <= 8_000,
        "instruction_markers": all(
            item in instructions
            for item in ("mode=\"bootstrap\"", "campaign_setup", "7-day dry-run", "do not send them to Forge")
        ),
        "required_files": not missing,
    }
    return {
        "release": RELEASE,
        "instruction_sha256": hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
        "missing_files": missing,
        "checks": checks,
        "passed": all(checks.values()),
    }


def openapi_audit() -> dict[str, Any]:
    schema = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    operations = {
        operation["operationId"]
        for methods in schema.get("paths", {}).values()
        for operation in methods.values()
        if isinstance(operation, dict) and operation.get("operationId")
    }
    request = schema.get("components", {}).get("schemas", {}).get("ResolveTurnRequest", {})
    properties = request.get("properties", {})
    checks = {
        "schema_version": schema.get("info", {}).get("version") == RELEASE,
        "exact_public_actions": operations == EXPECTED_ACTIONS == PUBLIC_ACTION_OPERATION_IDS,
        "five_public_actions": len(operations) == 5,
        "bootstrap_inside_resolve_turn": "bootstrap" in properties.get("mode", {}).get("enum", []),
        "closed_campaign_setup": "campaign_setup" in properties,
        "openai_object_compatibility": not object_schema_paths_missing_properties(schema),
        "all_non_consequential": all(
            operation.get("x-openai-isConsequential") is False
            for methods in schema.get("paths", {}).values()
            for operation in methods.values()
            if isinstance(operation, dict) and operation.get("operationId")
        ),
    }
    return {"release": RELEASE, "operation_ids": sorted(operations), "checks": checks, "passed": all(checks.values())}


def setup_boundary_audit() -> dict[str, Any]:
    bridge_source = (ROOT / "world_engine_companion.py").read_text(encoding="utf-8")
    js = (ROOT / "companion_ui" / "app.js").read_text(encoding="utf-8")
    html = (ROOT / "companion_ui" / "index.html").read_text(encoding="utf-8")
    normal_ui = html[: html.index('<dialog id="forge-dialog"')]
    checks = {
        "finite_setup_actions": companion._CONNECTION_SETUP_ACTIONS == EXPECTED_SETUP_ACTIONS,
        "finite_external_targets": companion._EXTERNAL_TARGETS == EXPECTED_EXTERNAL_TARGETS,
        "no_generic_copy_bridge": "def copy_text(" not in bridge_source and "api.copy_text" not in js,
        "key_clipboard_only": "load_launcher_api_key" in bridge_source and "copy_world_engine_key" in bridge_source,
        "play_cta": 'id="play-chatgpt-button"' in html,
        "one_setup_dialog": html.count('id="gpt-setup-dialog"') == 1,
        "setup_controls": all(
            marker in html
            for marker in (
                'id="prepare-gpt-link"',
                'id="open-gpt-builder"',
                'id="gpt-entry-url"',
                'id="gpt-setup-confirm"',
                'id="save-play-chatgpt"',
            )
        ),
        "forge_unreachable_normal_ui": 'id="forge-button"' not in normal_ui,
        "no_normal_tunnel_plumbing": all(word not in normal_ui.casefold() for word in ("ngrok", "tunnel", "provider")),
    }
    return {"release": RELEASE, "checks": checks, "passed": all(checks.values())}


def runtime_audit() -> dict[str, Any]:
    schema_version = WorldEngine.SCHEMA_VERSION
    config = api.CampaignBootstrapConfig()
    checks = {
        "sqlite_schema": schema_version == EXPECTED_SCHEMA,
        "bootstrap_mode": "bootstrap" in api.ResolveTurnRequest.model_json_schema()["properties"]["mode"]["enum"],
        "safe_default_counts": config.model_dump()
        == {"location_count": 6, "faction_count": 3, "npcs_per_faction": 2, "resource_count": 6, "quest_count": 2},
        "public_maxima": api.CampaignBootstrapConfig(
            location_count=8,
            faction_count=4,
            npcs_per_faction=3,
            resource_count=10,
            quest_count=4,
        ).model_dump()
        == {"location_count": 8, "faction_count": 4, "npcs_per_faction": 3, "resource_count": 10, "quest_count": 4},
        "bootstrap_lock": hasattr(api, "_BOOTSTRAP_LOCK"),
    }
    return {"release": RELEASE, "schema_version": schema_version, "checks": checks, "passed": all(checks.values())}


def run_audits() -> dict[str, dict[str, Any]]:
    return {
        "identity": identity_audit(),
        "openapi": openapi_audit(),
        "setup_boundary": setup_boundary_audit(),
        "runtime": runtime_audit(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audits = run_audits()
    for name, result in audits.items():
        _write(args.output_dir / f"WORLD_ENGINE_V530_{name.upper()}_AUDIT.json", result)
    summary = {
        "release": RELEASE,
        "scope": "release audits only",
        "full_test_suite_executed": False,
        "clean_extract_executed": False,
        "audits": {name: result["passed"] for name, result in audits.items()},
    }
    summary["passed"] = all(summary["audits"].values())
    _write(args.output_dir / "WORLD_ENGINE_V530_RELEASE_AUDIT.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
