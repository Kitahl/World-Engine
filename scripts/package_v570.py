#!/usr/bin/env python3
"""Build and independently verify the hash-authorized World Engine 5.7.0 ZIP.

Unlike historical packagers, this release may include reviewed files that are
not yet Git-tracked.  A caller-supplied JSON object maps every packaged POSIX
relative path to its SHA-256 digest.  A hash-pinned copy of the final qualified
5.6 source manifest defines the retained baseline inventory; Git and the 5.7
reviewed-file list add independent mandatory subsets.
"""

from __future__ import annotations

import argparse
import compileall
import json
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import package_v470 as package_core
from scripts import package_v540 as isolation_core
from scripts import package_v550 as inherited
from scripts import package_v560 as previous

RELEASE = "5.7.0"
PACKAGE_ROOT = "world_engine_v5_7_0_AUTONOMOUS_CIVILIZATION_WINDOWS_FULL"
PACKAGE_NAME = PACKAGE_ROOT + ".zip"
HANDOFF_NAME = "WORLD_ENGINE_V570_HANDOFF.json"
AUDIT_DIR_NAME = "WORLD_ENGINE_V570_AUDITS"
FULL_SUITE_TIMEOUT_SECONDS = max(3_600, inherited.FULL_SUITE_TIMEOUT_SECONDS)
QUALIFIED_V560_SOURCE_MANIFEST_FILES = 513
QUALIFIED_V560_SOURCE_MANIFEST_SHA256 = (
    "ae83f3f7af8c1c661cde6e61fc6bf47dd93e499099c0bea820f1ec29052a2665"
)
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PUBLIC_ENV_TEMPLATE_LINES = (
    "WORLD_ENGINE_API_KEY=replace-with-a-long-random-secret",
    "WORLD_ENGINE_PUBLIC_URL=https://YOUR-HOST",
)

REQUIRED_RELEASE_METADATA = (
    "CUSTOM_GPT_INSTRUCTIONS_V570.txt",
    "V5_7_0_CHANGELOG.md",
    "BUILD_REPORT_V570.md",
    "RELEASE_QA_REPORT_V570.md",
    "benchmarks/WORLD_ENGINE_V570_CONTEXT_CAPACITY.json",
)
REQUIRED_NEW_MODULES = (
    "world_engine/crop_lifecycle.py",
    "world_engine/player_business.py",
    "world_engine/player_companions.py",
    "world_engine/player_farming.py",
    "world_engine/player_knowledge.py",
    "world_engine/public_visibility.py",
    "world_engine/justice.py",
    "world_engine/legacy_life_action_providers.py",
    "world_engine/player_construction.py",
    "world_engine/player_crafting.py",
    "world_engine/player_discovery.py",
    "world_engine/player_justice.py",
    "world_engine/player_organization_civics.py",
    "world_engine/player_possessions.py",
    "world_engine/player_social.py",
    "world_engine/player_survival.py",
    "world_engine/public_action_providers.py",
    "world_engine/public_action_registry.py",
    "world_engine/survival_defaults.py",
    "world_engine/player_organizations.py",
    "world_engine/player_wilderness.py",
    "world_engine/player_housing.py",
    "world_engine/player_interactions.py",
    "world_engine/player_jobs.py",
    "world_engine/npc_combat.py",
    "world_engine/action_contracts.py",
    "world_engine/player_checks.py",
    "world_engine/action_errors.py",
    "world_engine/action_references.py",
    "world_engine/action_proposals.py",
    "world_engine/observations.py",
    "world_engine/activities.py",
    "world_engine/construction.py",
    "world_engine/institutions.py",
    "world_engine/knowledge_transfer.py",
    "world_engine/life_calendar.py",
    "world_engine/living_defaults.py",
    "world_engine/organizations.py",
    "world_engine/public_institutions.py",
    "world_engine/sqlite_guard.py",
    "world_engine/sqlite_runtime.py",
    "world_engine/training.py",
    "world_engine/civilization.py",
    "world_engine/civilization_adapters.py",
    "world_engine/civilization_culture.py",
    "world_engine/civilization_defaults.py",
    "world_engine/civilization_development.py",
    "world_engine/civilization_economy.py",
    "world_engine/civilization_expansion.py",
    "world_engine/civilization_infrastructure.py",
    "world_engine/civilization_polities.py",
    "world_engine/civilization_society.py",
    "world_engine/settlement_planning.py",
    "world_engine/item_management.py",
    "world_engine/item_constraints.py",
    "world_engine/item_defaults.py",
    "world_engine/item_logistics.py",
    "world_engine/item_maintenance_policies.py",
    "world_engine/item_policies.py",
    "world_engine/item_strategy.py",
    "world_engine/institution_mission_setup.py",
    "world_engine/equipment.py",
    "world_engine/equipment_maintenance.py",
    "world_engine/mechanism_event_policy.py",
    "world_engine/mechanism_execution_policy.py",
    "world_engine/public_turn_contract.py",
    "world_engine/public_infrastructure.py",
    "world_engine/scene_details.py",
)
REQUIRED_NEW_TESTS = (
    "tests/test_crop_authoring_bootstrap.py",
    "tests/test_crop_lifecycle_public.py",
    "tests/test_player_business_controls.py",
    "tests/test_player_companion_duties.py",
    "tests/test_player_companions.py",
    "tests/test_player_farming.py",
    "tests/test_player_shipping.py",
    "tests/test_player_shipping_authoring.py",
    "tests/test_public_proposal_execution.py",
    "tests/test_institution_favor_bootstrap.py",
    "tests/test_player_shared_visibility.py",
    "tests/test_bootstrap_survival_integration.py",
    "tests/test_constructed_interior_access.py",
    "tests/test_justice_crime_intake.py",
    "tests/test_justice_kernel.py",
    "tests/test_legacy_life_action_providers.py",
    "tests/test_organization_resources_kernel.py",
    "tests/test_player_discovery.py",
    "tests/test_player_justice.py",
    "tests/test_player_organization_civics.py",
    "tests/test_player_organization_resources_public_domain.py",
    "tests/test_player_possessions_public.py",
    "tests/test_player_survival_kernel.py",
    "tests/test_public_action_registry.py",
    "tests/test_public_crime_reporting.py",
    "tests/test_public_market_barter.py",
    "tests/test_public_organization_resource_contract.py",
    "tests/test_public_player_construction.py",
    "tests/test_public_player_crafting.py",
    "tests/test_public_player_object_interactions.py",
    "tests/test_public_player_social.py",
    "tests/test_public_player_survival_rest.py",
    "tests/test_public_registered_justice.py",
    "tests/test_public_registered_survival.py",
    "tests/test_registered_time_recovery.py",
    "tests/test_player_housing_review_edges.py",
    "tests/test_player_mechanism_instructions.py",
    "tests/test_player_wilderness.py",
    "tests/test_player_housing.py",
    "tests/test_player_organizations.py",
    "tests/test_presentation_image_association.py",
    "tests/test_canonical_action_contracts.py",
    "tests/test_arrival_observations.py",
    "tests/test_public_owned_quests.py",
    "tests/test_generated_starter_baseline.py",
    "tests/test_qa_loop_2_repairs.py",
    "tests/test_action_error_envelope.py",
    "tests/test_action_references.py",
    "tests/test_public_play_timestamp.py",
    "tests/test_public_transport_accounting.py",
    "tests/test_public_action_life_scenarios.py",
    "tests/test_public_movement_commit.py",
    "tests/test_public_rule_authority.py",
    "tests/test_public_combat_commit.py",
    "tests/test_public_target_references.py",
    "tests/test_public_image_scope.py",
    "tests/test_player_presentation_contract.py",
    "tests/test_civilization_coordinator.py",
    "tests/test_civilization_culture.py",
    "tests/test_civilization_defaults_review.py",
    "tests/test_civilization_development.py",
    "tests/test_civilization_economy.py",
    "tests/test_civilization_generation.py",
    "tests/test_civilization_headless.py",
    "tests/test_civilization_lifecycle_review.py",
    "tests/test_civilization_long_horizon.py",
    "tests/test_civilization_review.py",
    "tests/test_civilization_settlement_planning.py",
    "tests/test_civilization_society.py",
    "tests/test_civilization_spatial_reserve.py",
    "tests/test_v570_release_package.py",
    "tests/test_item_management.py",
    "tests/test_item_management_review.py",
    "tests/test_item_constraints.py",
    "tests/test_item_defaults.py",
    "tests/test_item_logistics.py",
    "tests/test_item_maintenance_policies.py",
    "tests/test_item_policies.py",
    "tests/test_equipment_kernel.py",
    "tests/test_equipment_public_flow.py",
    "tests/test_player_checks.py",
    "tests/test_headless_institution_results.py",
    "tests/test_headless_item_defaults.py",
    "tests/test_action_proposals.py",
    "tests/test_mechanism_event_policy.py",
    "tests/test_public_capability_catalog.py",
    "tests/test_pbem_contract_review.py",
    "tests/test_player_epistemic_review.py",
    "tests/test_player_scene_cascades_review.py",
    "tests/test_public_route_visibility_review.py",
    "tests/test_generated_market_dialogue_grounding.py",
    "tests/test_custom_setting_bootstrap.py",
    "tests/test_item_strategy.py",
    "tests/test_v570_player_presentation.py",
    "tests/test_adaptive_supply_routes.py",
    "tests/test_backend_profile.py",
    "tests/test_base_creature_connections.py",
    "tests/test_base_founding_connections.py",
    "tests/test_base_mechanism_connections.py",
    "tests/test_bootstrap_diagnostics.py",
    "tests/test_bootstrap_without_dependencies.py",
    "tests/test_civilization_expansion.py",
    "tests/test_civilization_infrastructure.py",
    "tests/test_civilization_infrastructure_service_lifecycle.py",
    "tests/test_civilization_polities.py",
    "tests/test_civilization_stock_only.py",
    "tests/test_civilization_warfare.py",
    "tests/test_context_compiler_versioning.py",
    "tests/test_custom_setting_generation.py",
    "tests/test_dead_npc_dialogue.py",
    "tests/test_environment_efficiency.py",
    "tests/test_founded_food_policy.py",
    "tests/test_generated_local_services.py",
    "tests/test_generated_npc_combat.py",
    "tests/test_institutions_discovery_work_metadata.py",
    "tests/test_live_qa_combat_boundaries.py",
    "tests/test_live_qa_discovery_routes.py",
    "tests/test_living_expansion_bootstrap.py",
    "tests/test_living_world_defaults_v11.py",
    "tests/test_location_creation_transaction.py",
    "tests/test_lodging_expiry_projection.py",
    "tests/test_pbem_disabled_policy.py",
    "tests/test_pbem_off_combat_invariants.py",
    "tests/test_pbem_off_gameplay_chains.py",
    "tests/test_player_gift_relationship.py",
    "tests/test_player_interaction_adversarial.py",
    "tests/test_player_interactions.py",
    "tests/test_player_jobs.py",
    "tests/test_public_duel_contract.py",
    "tests/test_public_job_adversarial.py",
    "tests/test_public_npc_combat.py",
    "tests/test_public_npc_pursuit.py",
    "tests/test_public_player_interaction_loop.py",
    "tests/test_public_player_jobs_loop.py",
    "tests/test_public_route_discovery.py",
    "tests/test_public_weather_authority.py",
    "tests/test_route_index_performance.py",
    "tests/test_route_index_review.py",
    "tests/test_settlement_viability.py",
    "tests/test_settlement_viability_connections.py",
    "tests/test_spatial_brief.py",
    "tests/test_spatial_data_consistency.py",
    "tests/test_zero_hp_damage.py",
)
REQUIRED_NEW_DOCUMENTATION = (
    "docs/BACKEND_MAP_ENVIRONMENT_UPDATE.md",
    "docs/BASE_MECHANISMS_INTEGRATION_REPORT.md",
    "docs/BASE_MECHANISMS_PLAN_AND_REUSE.md",
    "docs/CHECKLIST_001_055_EVIDENCE.md",
    "docs/CHECKLIST_056_112_EVIDENCE.md",
    "docs/CHECKLIST_113_158_EVIDENCE.md",
    "docs/CONSTRUCTED_INTERIORS_STORAGE_INTEGRATION.md",
    "docs/CUSTOM_SETTING_HOTFIX2.md",
    "docs/LIVE_INTERACTION_STRESS_QA_2026_09_12.md",
    "docs/LIVE_MY_GPT_QA_2026_09_12.md",
    "docs/LIVE_QA_REPAIR_LOOP_2026_09_12.md",
    "docs/LIVING_WORLD_EXPANSION_CONTINUATION.md",
    "docs/LIVING_WORLD_EXPANSION_INTEGRATION_REPORT.md",
    "docs/PBEM_DISABLED_2026_09_12.md",
    "docs/PLAYER_HOUSING_INTEGRATION_SPEC.md",
    "docs/PLAYER_LIFE_MASTER_CHECKLIST.md",
    "docs/PLAYER_ORGANIZATION_CIVIC_CONNECTION.md",
    "docs/PUBLIC_POSSESSIONS_EVIDENCE.md",
    "docs/QA_ACTION_CATALOG_2026_09_12.md",
    "docs/QA_BASE_MECHANISMS_PBEM_OFF_2026_09_12.md",
    "docs/QA_BROWSER_MATRIX_RUN_2026_09_12.md",
    "docs/QA_HOUSING_LIVELIHOOD_COVERAGE.md",
    "docs/QA_PLAYER_LIFE_MYGPT_2026_09_12.md",
    "docs/QA_SOCIAL_TASKS_2026_09_12.md",
    "docs/QA_SOCIAL_VILLAIN_COVERAGE.md",
    "docs/QA_WILDLIFE_EXPLORATION_COVERAGE.md",
    "docs/QA_WORLD_COMBAT_TASKS_2026_09_12.md",
    "docs/REMAINING_SOCIAL_PRESENTATION_DELTA.md",
    "docs/SETTLEMENT_VIABILITY_CORRECTION.md",
    "docs/REMAINING_IMPLEMENTATION_2026_09_13.md",
    "docs/CANONICAL_ACTION_REDESIGN.md",
    "docs/PBEM_TEN_LOOP_RECONCILIATION.md",
    "docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md",
    "docs/CIVILIZATION_SCOPE_EVIDENCE_V570.md",
    "docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md",
    "docs/ITEM_MANAGEMENT_GUIDE.md",
    "docs/ITEM_EXPANSION_HANDOFF_2026-09-05.md",
    "docs/ITEM_MAINTENANCE_POLICIES.md",
    "docs/ACTION_PROPOSALS.md",
    "docs/EXPANSION_COMPLETION_PLAN.md",
    "docs/EXPANSION_QUALIFICATION_PENDING.md",
    "docs/PLAYER_QA_REMEDIATION_PLAN.md",
    "docs/QA_STRESS_REPORT_RECONCILIATION_V570.md",
    "docs/QA_LOOP_2_RECONCILIATION_V570.md",
    "BUGFIX_REPORT_V570_SKYRIM_QA.md",
)
REQUIRED_REVIEWED_NEW_FILES = tuple(
    dict.fromkeys(
        (
            *previous.REQUIRED_REVIEWED_NEW_FILES,
            *REQUIRED_RELEASE_METADATA,
            *REQUIRED_NEW_MODULES,
            *REQUIRED_NEW_TESTS,
            *REQUIRED_NEW_DOCUMENTATION,
            "scripts/package_v570.py",
            "scripts/qualify_v570_old_save.py",
            "scripts/release_verify_v570.py",
        )
    )
)

FORBIDDEN_SUFFIXES = frozenset({".db", ".pyc", ".shm", ".sqlite", ".sqlite3", ".wal"})
FORBIDDEN_PRIVATE_NAMES = frozenset(
    {
        ".env",
        "auth.json",
        "credentials.json",
        "launcher_config.json",
        "private_config.json",
        "secrets.json",
    }
)
PYTEST_BOOTSTRAP_CODE = (
    "import world_engine;import json,pytest,sys;"
    "raise SystemExit(pytest.main(json.loads(sys.argv[1])))"
)
IMPORT_PROVENANCE_CODE = (
    "import world_engine;"
    "import json,pathlib,app,mapwright,scripts.release_verify_v570 as r;"
    "from world_engine.sqlite_runtime import runtime_status;"
    "root=pathlib.Path.cwd().resolve();"
    "paths=[pathlib.Path(app.__file__).resolve(),pathlib.Path(world_engine.__file__).resolve(),pathlib.Path(r.__file__).resolve()];"
    "ok=all(p==root or root in p.parents for p in paths);"
    "status=runtime_status();"
    "passed=ok and mapwright.__version__=='0.27.1';"
    "print(json.dumps({'root':str(root),'paths':[str(p) for p in paths],'mapwright_version':mapwright.__version__,'sqlite':status,'passed':passed}));"
    "raise SystemExit(0 if passed else 1)"
)


class SourceManifestError(ValueError):
    """The explicit source authorization manifest is unsafe or incomplete."""


def _gate(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return inherited._gate(completed)


def archive_member_manifest(zip_path: Path) -> dict[str, Any]:
    return inherited.archive_member_manifest(zip_path)


def _run_isolated(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    stdout_path: Path | None = None,
    stderr_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return isolation_core._run_isolated(
        command,
        cwd=cwd,
        timeout=timeout,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )


def _json_object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SourceManifestError(f"Duplicate source-manifest path: {key!r}")
        result[key] = value
    return result


def _forbidden_reason(relative: PurePosixPath) -> str | None:
    parts = tuple(part.casefold() for part in relative.parts)
    forbidden_parts = {part.casefold() for part in package_core.FORBIDDEN_PACKAGE_PARTS}
    if forbidden_parts.intersection(parts):
        return "forbidden local/generated directory"
    name = relative.name.casefold()
    if (name == ".env" or name.startswith(".env.")) and relative.as_posix() != ".env.example":
        return "environment file"
    if name in FORBIDDEN_PRIVATE_NAMES or name.endswith(("_private.json", "_secrets.json")):
        return "private configuration"
    if relative.suffix.casefold() in FORBIDDEN_SUFFIXES:
        return "database or generated file"
    return None


def _canonical_relative_path(raw: str) -> PurePosixPath:
    if not isinstance(raw, str) or not raw or "\\" in raw or ":" in raw:
        raise SourceManifestError(f"Non-canonical source path: {raw!r}")
    relative = PurePosixPath(raw)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise SourceManifestError(f"Unsafe source path: {raw!r}")
    if relative.as_posix() != raw:
        raise SourceManifestError(f"Non-canonical source path: {raw!r}")
    reason = _forbidden_reason(relative)
    if reason:
        raise SourceManifestError(f"Forbidden source path ({reason}): {raw}")
    return relative


def _assert_regular_unlinked_file(root: Path, relative: PurePosixPath) -> Path:
    root = root.resolve()
    current = root
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError as exc:
            raise SourceManifestError(f"Manifest source is missing: {relative.as_posix()}") from exc
        attributes = int(getattr(info, "st_file_attributes", 0))
        if stat.S_ISLNK(info.st_mode) or attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise SourceManifestError(f"Symlinks/reparse points are forbidden: {relative.as_posix()}")
    resolved = current.resolve(strict=True)
    if root not in resolved.parents or not resolved.is_file():
        raise SourceManifestError(f"Manifest source escapes the package root: {relative.as_posix()}")
    return resolved


def read_source_manifest(path: Path) -> dict[str, str]:
    try:
        value = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_json_object_without_duplicates,
        )
    except SourceManifestError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SourceManifestError(f"Could not read source manifest: {exc}") from exc
    if not isinstance(value, dict):
        raise SourceManifestError("Source manifest must be one JSON object")
    for name, digest in value.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
            raise SourceManifestError(f"Invalid SHA-256 entry for source path: {name!r}")
    return dict(value)


def validate_qualified_v560_inventory(
    current_manifest: dict[str, str],
    baseline_path: Path,
    *,
    expected_sha256: str = QUALIFIED_V560_SOURCE_MANIFEST_SHA256,
    expected_files: int = QUALIFIED_V560_SOURCE_MANIFEST_FILES,
) -> dict[str, Any]:
    """Prove that the current inventory retains every qualified 5.6 path."""
    if not isinstance(expected_sha256, str) or not SHA256_PATTERN.fullmatch(
        expected_sha256
    ):
        raise ValueError("expected_sha256 must be one lowercase SHA-256 digest")
    if (
        not isinstance(expected_files, int)
        or isinstance(expected_files, bool)
        or expected_files < 1
    ):
        raise ValueError("expected_files must be a positive integer")
    try:
        actual_sha256 = package_core.sha256_file(baseline_path)
    except OSError as exc:
        raise SourceManifestError(
            f"Could not read qualified v5.6 source manifest: {exc}"
        ) from exc
    if actual_sha256 != expected_sha256:
        raise SourceManifestError(
            "Qualified v5.6 source manifest SHA-256 does not match the trust anchor"
        )
    baseline = read_source_manifest(baseline_path)
    if len(baseline) != expected_files:
        raise SourceManifestError(
            f"Qualified v5.6 source manifest has {len(baseline)} files; "
            f"exactly {expected_files} are required"
        )
    baseline_paths: set[str] = set()
    casefolded: dict[str, str] = {}
    for raw in baseline:
        _canonical_relative_path(raw)
        folded = raw.casefold()
        if folded in casefolded and casefolded[folded] != raw:
            raise SourceManifestError(
                f"Case-colliding qualified v5.6 paths: {casefolded[folded]!r}, {raw!r}"
            )
        casefolded[folded] = raw
        baseline_paths.add(raw)
    missing = sorted(baseline_paths - set(current_manifest))
    if missing:
        raise SourceManifestError(
            f"Current source manifest omits qualified v5.6 inventory: {missing}"
        )
    return {
        "manifest_file": baseline_path.name,
        "manifest_sha256": actual_sha256,
        "qualified_files": len(baseline_paths),
        "retained_files": len(baseline_paths),
        "missing_files": [],
        "passed": True,
    }


def validate_source_manifest(
    path: Path,
    *,
    root: Path = ROOT,
    tracked_files: Iterable[Path] | None = None,
    required_files: Iterable[str] = REQUIRED_REVIEWED_NEW_FILES,
    minimum_files: int = 0,
) -> dict[str, str]:
    manifest = read_source_manifest(path)
    tracked = {
        PurePosixPath(item.as_posix()).as_posix()
        for item in (package_core.tracked_files() if tracked_files is None else tracked_files)
    }
    required = set(required_files)
    missing_tracked = sorted(tracked - set(manifest))
    missing_required = sorted(required - set(manifest))
    if not isinstance(minimum_files, int) or isinstance(minimum_files, bool) or minimum_files < 0:
        raise ValueError("minimum_files must be a non-negative integer")
    if missing_tracked or missing_required:
        raise SourceManifestError(
            f"Source manifest omissions: tracked={missing_tracked}, required={missing_required}"
        )
    if len(manifest) < minimum_files:
        raise SourceManifestError(
            f"Source manifest has {len(manifest)} files; at least {minimum_files} are required"
        )

    casefolded: dict[str, str] = {}
    identities: dict[tuple[int, int], str] = {}
    for raw in manifest:
        relative = _canonical_relative_path(raw)
        folded = raw.casefold()
        if folded in casefolded and casefolded[folded] != raw:
            raise SourceManifestError(f"Case-colliding source paths: {casefolded[folded]!r}, {raw!r}")
        casefolded[folded] = raw
        source = _assert_regular_unlinked_file(root, relative)
        info = source.stat()
        identity = (int(info.st_dev), int(info.st_ino))
        if identity in identities and identities[identity] != raw:
            raise SourceManifestError(f"Two manifest paths identify the same file: {identities[identity]!r}, {raw!r}")
        identities[identity] = raw

    verify_manifest_hashes(manifest, root=root)
    return dict(sorted(manifest.items()))


def verify_manifest_hashes(manifest: dict[str, str], *, root: Path = ROOT) -> dict[str, str]:
    actual: dict[str, str] = {}
    identities: dict[tuple[int, int], str] = {}
    for raw, expected in manifest.items():
        relative = _canonical_relative_path(raw)
        source = _assert_regular_unlinked_file(root, relative)
        if raw == ".env.example" and source.read_text(encoding="utf-8").splitlines() != list(PUBLIC_ENV_TEMPLATE_LINES):
            raise SourceManifestError("The public environment template must contain only its reviewed placeholders")
        info = source.stat()
        identity = (int(info.st_dev), int(info.st_ino))
        if identity in identities and identities[identity] != raw:
            raise SourceManifestError(
                f"Two manifest paths identify the same file: {identities[identity]!r}, {raw!r}"
            )
        identities[identity] = raw
        digest = package_core.sha256_file(source)
        if digest != expected:
            raise SourceManifestError(
                f"Source hash mismatch for {raw}: expected {expected}, got {digest}"
            )
        actual[raw] = digest
    return dict(sorted(actual.items()))


def git_state() -> dict[str, Any]:
    head = package_core.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=60
    ).stdout.strip()
    porcelain = package_core.run(
        ["git", "status", "--porcelain=v1", "-uall"], cwd=ROOT, timeout=60
    ).stdout.rstrip("\r\n")
    return {
        "head": head,
        "porcelain": porcelain,
    }


def run_import_provenance(tree: Path) -> subprocess.CompletedProcess[str]:
    return _run_isolated([sys.executable, "-c", IMPORT_PROVENANCE_CODE], cwd=tree, timeout=120)


def _run_pytest(
    tree: Path,
    arguments: list[str],
    *,
    stdout_path: Path | None = None,
    stderr_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return _run_isolated(
        [sys.executable, "-c", PYTEST_BOOTSTRAP_CODE, json.dumps(arguments)],
        cwd=tree,
        timeout=FULL_SUITE_TIMEOUT_SECONDS,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _update_progress(path: Path, progress: dict[str, Any]) -> None:
    progress["updated_at"] = _utc_now()
    _atomic_json(path, progress)


def _failure_process(
    command: str, error: BaseException
) -> subprocess.CompletedProcess[str]:
    stdout = getattr(error, "stdout", "") or ""
    stderr = getattr(error, "stderr", "") or ""
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", errors="replace")
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    code = 124 if isinstance(error, subprocess.TimeoutExpired) else 125
    return subprocess.CompletedProcess(
        [command], code, str(stdout), str(stderr) + f"\n{type(error).__name__}: {error}\n"
    )


def _record_process_gate(
    name: str,
    runner: Callable[..., subprocess.CompletedProcess[str]],
    *,
    phase_dir: Path,
    progress_path: Path,
    progress: dict[str, Any],
) -> dict[str, Any]:
    stdout_path = phase_dir / f"{name}.stdout.log"
    stderr_path = phase_dir / f"{name}.stderr.log"
    stdout_path.touch()
    stderr_path.touch()
    progress["current_gate"] = name
    progress["current_gate_logs"] = {
        "stdout": stdout_path.name,
        "stderr": stderr_path.name,
    }
    _update_progress(progress_path, progress)
    try:
        completed = runner(stdout_path=stdout_path, stderr_path=stderr_path)
    except (OSError, subprocess.SubprocessError) as exc:
        completed = _failure_process(name, exc)
    stdout_path.write_text(completed.stdout or "", encoding="utf-8")
    stderr_path.write_text(completed.stderr or "", encoding="utf-8")
    receipt = {
        "executed": True,
        **_gate(completed),
        "stdout_log": stdout_path.name,
        "stderr_log": stderr_path.name,
        "stdout_bytes": stdout_path.stat().st_size,
        "stderr_bytes": stderr_path.stat().st_size,
    }
    _atomic_json(phase_dir / f"{name}.receipt.json", receipt)
    progress["gates"][name] = receipt
    _update_progress(progress_path, progress)
    return receipt


def _compile_approved_python(
    tree: Path, approved_files: Iterable[Path]
) -> dict[str, Any]:
    python_files = sorted(
        {Path(item.as_posix()) for item in approved_files if item.suffix.casefold() == ".py"},
        key=lambda item: item.as_posix(),
    )
    compiled: list[str] = []
    failed: list[str] = []
    for relative in python_files:
        source = tree / relative
        if source.is_file() and compileall.compile_file(str(source), quiet=1, force=True):
            compiled.append(relative.as_posix())
        else:
            failed.append(relative.as_posix())
    return {
        "executed": True,
        "passed": not failed and len(compiled) == len(python_files),
        "approved_python_files": len(python_files),
        "compiled_files": compiled,
        "failed_files": failed,
    }


def verify_tree(
    tree: Path,
    approved_files: Iterable[Path],
    *,
    audit_dir: Path,
    phase: str,
) -> dict[str, Any]:
    approved = sorted(
        {Path(_canonical_relative_path(item.as_posix()).as_posix()) for item in approved_files},
        key=lambda item: item.as_posix(),
    )
    for relative in approved:
        _assert_regular_unlinked_file(tree, PurePosixPath(relative.as_posix()))
    tests = [
        item.as_posix()
        for item in approved
        if item.parts and item.parts[0] == "tests" and item.name.startswith("test_") and item.suffix == ".py"
    ]
    phase_dir = audit_dir / phase
    if phase_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing gate evidence: {phase_dir}")
    phase_dir.mkdir(parents=True)
    progress_path = phase_dir / "progress.json"
    progress: dict[str, Any] = {
        "release": RELEASE,
        "phase": phase,
        "status": "running",
        "started_at": _utc_now(),
        "current_gate": "python_compilation",
        "approved_files": len(approved),
        "approved_tests": len(tests),
        "gates": {},
    }
    _update_progress(progress_path, progress)

    compilation = _compile_approved_python(tree, approved)
    _atomic_json(phase_dir / "python_compilation.receipt.json", compilation)
    progress["gates"]["python_compilation"] = compilation
    _update_progress(progress_path, progress)

    gates: dict[str, dict[str, Any]] = {"python_compilation": compilation}
    junit_path = phase_dir / "full_pytest.junit.xml"
    progress["pytest_junit"] = junit_path.name
    _update_progress(progress_path, progress)
    runners: tuple[tuple[str, Callable[..., subprocess.CompletedProcess[str]]], ...] = (
        (
            "import_provenance",
            lambda **sinks: _run_isolated(
                [sys.executable, "-c", IMPORT_PROVENANCE_CODE],
                cwd=tree,
                timeout=120,
                **sinks,
            ),
        ),
        (
            "full_pytest",
            lambda **sinks: _run_pytest(
                tree,
                ["-vv", f"--junitxml={junit_path.resolve()}", *tests],
                **sinks,
            ),
        ),
        (
            "static_five_action_audit",
            lambda **sinks: _run_isolated(
                [sys.executable, "scripts/static_openapi_surface_audit.py"],
                cwd=tree,
                timeout=120,
                **sinks,
            ),
        ),
        (
            "release_verifier",
            lambda **sinks: _run_isolated(
                [
                    sys.executable,
                    "scripts/release_verify_v570.py",
                    "--output-dir",
                    str((phase_dir / "release_verifier").resolve()),
                ],
                cwd=tree,
                timeout=1_800,
                **sinks,
            ),
        ),
        (
            "narrative_release_audit",
            lambda **sinks: _run_isolated(
                [
                    sys.executable,
                    "scripts/narrative_release_audit.py",
                    "--output",
                    str((phase_dir / "WORLD_ENGINE_V570_NARRATIVE_AUDIT.json").resolve()),
                    "--release",
                    RELEASE,
                ],
                cwd=tree,
                timeout=300,
                **sinks,
            ),
        ),
        (
            "headless_month_qualification",
            lambda **sinks: _run_isolated(
                [
                    sys.executable,
                    "scripts/headless_life_qualification_v540.py",
                    "--output-dir",
                    str((phase_dir / "headless").resolve()),
                    "--seed",
                    "v570-package-month-gate",
                    "--horizon-days",
                    "30",
                ],
                cwd=tree,
                timeout=1_800,
                **sinks,
            ),
        ),
    )
    if not compilation["passed"]:
        progress["failed_gate"] = "python_compilation"
    for index, (name, runner) in enumerate(runners):
        if progress.get("failed_gate"):
            skipped = {
                "executed": False,
                "passed": False,
                "skipped": f"blocked by failed gate {progress['failed_gate']}",
            }
            gates[name] = skipped
            progress["gates"][name] = skipped
            continue
        gates[name] = _record_process_gate(
            name,
            runner,
            phase_dir=phase_dir,
            progress_path=progress_path,
            progress=progress,
        )
        if name == "full_pytest":
            gates[name]["junit_xml"] = junit_path.name
            gates[name]["junit_exists"] = junit_path.is_file()
            gates[name]["passed"] = bool(
                gates[name]["passed"] and gates[name]["junit_exists"]
            )
            _atomic_json(phase_dir / f"{name}.receipt.json", gates[name])
            progress["gates"][name] = gates[name]
            _update_progress(progress_path, progress)
        if not gates[name]["passed"]:
            progress["failed_gate"] = name
            progress["skipped_gates"] = [item[0] for item in runners[index + 1 :]]
            _update_progress(progress_path, progress)

    passed = bool(tests) and len(gates) == 1 + len(runners) and all(
        gate["executed"] and gate["passed"] for gate in gates.values()
    )
    progress["status"] = "passed" if passed else "failed"
    progress["current_gate"] = None
    progress["finished_at"] = _utc_now()
    _update_progress(progress_path, progress)
    return {
        "passed": passed,
        "gates": gates,
        "approved_files": len(approved),
        "approved_tests": tests,
        "evidence_dir": (Path(audit_dir.name) / phase).as_posix(),
        "progress_receipt": (Path(phase) / progress_path.name).as_posix(),
        "pytest_junit": (Path(phase) / junit_path.name).as_posix(),
        "pytest_import_order": "world_engine imported before pytest",
        "qualification_scope": "only Python and test paths in the approved source manifest",
        "isolation_policy": "one temporary persistent-data root per child command",
    }


def verify_extracted(
    zip_path: Path, approved_files: Iterable[Path], *, audit_dir: Path
) -> dict[str, Any]:
    destination = Path(tempfile.mkdtemp(prefix="world-engine-v570-extracted-"))
    verification: dict[str, Any] | None = None
    verification_error: BaseException | None = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(destination)
        verification = verify_tree(
            destination / PACKAGE_ROOT,
            approved_files,
            audit_dir=audit_dir,
            phase="extracted",
        )
    except Exception as exc:  # noqa: BLE001 - cleanup must not mask the primary gate failure
        verification_error = exc
    try:
        shutil.rmtree(destination)
    except OSError as exc:
        cleanup = {
            "executed": True,
            "passed": False,
            "error": type(exc).__name__,
            "errno": exc.errno,
            "winerror": getattr(exc, "winerror", None),
        }
        if verification_error is not None:
            verification_error.add_note(
                "ExtractionCleanupError: extracted tree could not be removed "
                f"({type(exc).__name__}, errno={exc.errno}, winerror={getattr(exc, 'winerror', None)})"
            )
        elif verification is not None:
            verification["extraction_cleanup"] = cleanup
            verification["passed"] = False
    else:
        if verification is not None:
            verification["extraction_cleanup"] = {"executed": True, "passed": True}
    if verification_error is not None:
        raise verification_error
    assert verification is not None
    return verification


def _output_paths(output_dir: Path) -> tuple[Path, Path]:
    return output_dir.resolve() / PACKAGE_NAME, output_dir.resolve() / HANDOFF_NAME


def ensure_outputs_absent(output_dir: Path) -> tuple[Path, Path]:
    zip_path, handoff_path = _output_paths(output_dir)
    existing = [str(path) for path in (zip_path, handoff_path) if path.exists()]
    if existing:
        raise FileExistsError(f"Refusing to overwrite existing release outputs: {existing}")
    return zip_path, handoff_path


def _abort_archive(zip_path: Path, message: str, details: Any | None = None) -> None:
    zip_path.unlink(missing_ok=True)
    suffix = "" if details is None else "\n" + json.dumps(details, indent=2, ensure_ascii=False)
    raise SystemExit(message + suffix)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--qualified-v560-source-manifest", type=Path, required=True)
    args = parser.parse_args()

    manifest_path = args.source_manifest.resolve()
    manifest_document_hash = package_core.sha256_file(manifest_path)
    manifest = validate_source_manifest(manifest_path)
    qualified_v560_inventory = validate_qualified_v560_inventory(
        manifest, args.qualified_v560_source_manifest.resolve()
    )
    files = [Path(name) for name in manifest]
    initial_hashes = verify_manifest_hashes(manifest)
    initial_git = git_state()
    base_provenance = inherited.git_base_provenance()
    if not base_provenance["passed"]:
        raise SystemExit("Required World Engine 5.5.0 Git ancestry could not be verified.")
    try:
        zip_path, handoff_path = ensure_outputs_absent(args.output_dir)
    except FileExistsError as exc:
        raise SystemExit(str(exc)) from exc

    audit_dir = args.output_dir.resolve() / AUDIT_DIR_NAME
    if audit_dir.exists():
        raise SystemExit(f"Refusing to overwrite existing gate evidence: {audit_dir}")
    audit_dir.mkdir(parents=True)

    source_verification = verify_tree(
        ROOT, files, audit_dir=audit_dir, phase="source"
    )
    after_source_hashes = verify_manifest_hashes(manifest)
    if not source_verification["passed"]:
        raise SystemExit(
            "Source verification failed before packaging:\n"
            + json.dumps(source_verification, indent=2, ensure_ascii=False)
        )
    if after_source_hashes != initial_hashes:
        raise SystemExit("Manifest-authorized source changed during source verification.")

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    package_core.PACKAGE_ROOT = PACKAGE_ROOT
    package_core.build_archive(zip_path, files)
    archive_verification = package_core.verify_archive(zip_path, files)
    after_archive_hashes = verify_manifest_hashes(manifest)
    if not archive_verification["passed"]:
        _abort_archive(zip_path, "Archive verification failed.", archive_verification)
    if after_archive_hashes != initial_hashes:
        _abort_archive(zip_path, "Manifest-authorized source changed during archive construction.")

    member_manifest = archive_member_manifest(zip_path)
    extracted_verification = verify_extracted(
        zip_path, files, audit_dir=audit_dir
    )
    final_hashes = verify_manifest_hashes(manifest)
    final_git = git_state()
    stable = (
        final_hashes == initial_hashes
        and package_core.sha256_file(manifest_path) == manifest_document_hash
        and final_git["head"] == initial_git["head"]
        and final_git["porcelain"] == initial_git["porcelain"]
    )
    if not extracted_verification["passed"]:
        _abort_archive(zip_path, "Clean-extracted verification failed.", extracted_verification)
    if not stable:
        _abort_archive(zip_path, "Source or Git state changed during packaging.")

    handoff = {
        "handoff_version": "WE570-HANDOFF-1.0",
        "release": RELEASE,
        "package": zip_path.name,
        "package_root": PACKAGE_ROOT,
        "source_commit": initial_git["head"],
        "source_worktree_clean": not bool(initial_git["porcelain"]),
        "source_worktree_porcelain": initial_git["porcelain"].splitlines(),
        "source_stable_through_handoff": stable,
        "source_manifest_file": manifest_path.name,
        "source_manifest_sha256": manifest_document_hash,
        "source_file_sha256": initial_hashes,
        "source_files": len(files),
        "qualified_v560_inventory": qualified_v560_inventory,
        "audit_evidence_dir": AUDIT_DIR_NAME,
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": package_core.sha256_file(zip_path),
        "source_verification": source_verification,
        "archive_verification": archive_verification,
        "archive_member_manifest": member_manifest,
        "accepted_base_provenance": base_provenance,
        "extracted_verification": extracted_verification,
        "unverified_boundaries": [
            "live external GPT Builder configuration and private authentication settings",
            "actual Windows double-click and Service Control Manager execution",
            "live ngrok, Cloudflare, and Tailscale connectivity",
            "physical audio output and complete pywebview graphical behavior",
            "native image generation",
        ],
        "passed": True,
    }
    handoff_path.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(handoff, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
