#!/usr/bin/env python3
"""Confined, process-oriented headless player adapter for World Engine 5.1.1.

``new`` is an explicit controller operation.  ``observe`` and ``act`` are the
player surface: they return only the closed desktop projection and a small turn
receipt, and they never return an engine object, database handle, authoring
payload, context packet, raw event, or private cognition.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import secrets
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world_engine import WorldEngine
from world_engine.action_contracts import (
    ACTION_CONTRACT_VERSION,
    PUBLIC_ACTION_CAPABILITIES,
    action_input_schema,
    validate_action,
)
from world_engine.action_errors import ActionContractError
from world_engine.action_time import ActionTimeError, public_action_time_policy
from world_engine.agency import AgencyKernel
from world_engine.civilization_defaults import new_game_civilization
from world_engine.desktop import DesktopProjectionKernel
from world_engine.item_defaults import new_game_items
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALIAS_TO_ACTION,
    PUBLIC_TURN_ALIAS_TO_CAPABILITY,
)

ADAPTER_VERSION = "WE-HEADLESS-PLAYER-5.1.1"
SESSION_VERSION = 1
DATABASE_NAME = "world_engine.sqlite3"
SESSION_NAME = "headless_session.json"
LOCK_NAME = ".headless_player.lock"
OUTPUT_CHAR_LIMIT = 64_000
MAX_INTENTS = 20
MAX_PLAYER_TEXT = 20_000
MAX_INTENT_JSON = 12_000
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")
_KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")

DEFAULT_CONFIG: dict[str, int] = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 2,
    "quest_count": 1,
}

# This surface stays intentionally narrower than the engine manifest. Its names
# are the shared public aliases that also have a confined-player time policy;
# authoring, direct consequence writers, and admin controls remain absent by
# positive construction rather than a second capability routing table.
_PLAYER_TIME_POLICY = public_action_time_policy()
PLAYER_INTENT_CAPABILITIES: dict[str, str] = {
    alias: PUBLIC_TURN_ALIAS_TO_CAPABILITY[alias]
    for alias in _PLAYER_TIME_POLICY["baselines"]
    if (
        alias in PUBLIC_TURN_ALIAS_TO_CAPABILITY
        and PUBLIC_TURN_ALIAS_TO_CAPABILITY[alias] in PUBLIC_ACTION_CAPABILITIES
    )
}
PLAYER_OBSERVATION_FIELDS = (
    "schema",
    "campaign_id",
    "campaign",
    "mode",
    "presentation",
    "player",
    "location",
    "environment",
    "economy",
    "population",
    "world_map",
    "combat",
    "quests",
    "executable_quests",
    "inventory",
    "balances",
    "known_npcs",
    "known_factions",
    "known_relationships",
    "agency",
    "politics",
    "journal",
    "investigation",
    "projection_sequence",
    "terrain_seed",
    "notification_summary",
    "projection_sha256",
)
TURN_FIELDS = (
    "protocol_version",
    "campaign_id",
    "turn_id",
    "mode",
    "status",
    "actor_key",
    "revision_before",
    "revision_after",
    "revision_delta",
    "completed_intents",
    "failed_intents",
    "authoritative",
    "idempotent_replay",
    "turn_record_status",
    "retry_blocked",
    "recovery_required",
    "public_boundary_enforced",
)
MECHANICAL_RESULT_FIELDS = frozenset(
    {"success", "roll", "total", "dc", "modifier", "mode", "status", "damage_applied"}
)
PRIVATE_EVENT_TYPE = "headless_private_event_canary"
SETUP_EVENT_TYPE = "headless_session_setup_receipt"
SETUP_EVENT_SUMMARY = "Headless session setup receipt"
PRIVATE_BELIEF_PREFIX = "WE511_PRIVATE_BELIEF_CANARY_"


class PlayerError(Exception):
    """A typed, non-secret error suitable for the player stdout boundary."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.detail = dict(detail or {})


def _player_contract_error(
    exc: ActionContractError, *, intent_id: str | None = None
) -> PlayerError:
    """Translate only the shared, player-safe contract envelope."""

    detail = exc.public_detail()
    if intent_id is not None and "intent_id" not in detail:
        detail["intent_id"] = intent_id
    message = {
        "schema": "Intent parameters do not match the current public action contract.",
        "dependency": "Intent dependencies do not form a valid public action plan.",
        "revision": "Observation is stale; observe again before acting.",
        "availability": "The requested action is not available in the current authorized state.",
        "authorization": "The requested action is not authorized for this player.",
        "feasibility": "The requested action is not currently feasible.",
    }.get(str(detail.get("stage")), "The public action was rejected.")
    return PlayerError(
        str(detail["code"]),
        message,
        retryable=bool(detail.get("retryable")),
        detail=detail,
    )


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise PlayerError("USAGE_ERROR", "Invalid command arguments. Use --help for usage.")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise PlayerError("DUPLICATE_JSON_KEY", "JSON objects may not contain duplicate keys.")
        out[key] = value
    return out


def _parse_object(raw: str, *, code: str, max_chars: int) -> dict[str, Any]:
    if len(raw) > max_chars:
        raise PlayerError(code, "JSON input exceeds the permitted size.")
    try:
        value = json.loads(raw, object_pairs_hook=_reject_duplicate_pairs)
    except PlayerError:
        raise
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise PlayerError(code, "Input must be one valid JSON object.") from exc
    if not isinstance(value, dict):
        raise PlayerError(code, "Input must be one JSON object.")
    _validate_json_shape(value)
    return value


def _validate_json_shape(value: Any, *, depth: int = 0) -> None:
    if depth > 7:
        raise PlayerError("INTENT_SHAPE_INVALID", "JSON nesting is too deep.")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise PlayerError("INTENT_SHAPE_INVALID", "JSON numbers must be finite.")
        return
    if isinstance(value, list):
        if len(value) > 100:
            raise PlayerError("INTENT_SHAPE_INVALID", "JSON arrays are limited to 100 items.")
        for item in value:
            _validate_json_shape(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > 100:
            raise PlayerError("INTENT_SHAPE_INVALID", "JSON objects are limited to 100 fields.")
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 128:
                raise PlayerError("INTENT_SHAPE_INVALID", "JSON field names are invalid.")
            _validate_json_shape(item, depth=depth + 1)
        return
    raise PlayerError("INTENT_SHAPE_INVALID", "Only ordinary JSON values are accepted.")


def _normalize_intent(value: Mapping[str, Any], index: int) -> dict[str, Any]:
    allowed_keys = {
        "intent_id",
        "type",
        "parameters",
        "depends_on",
        "requires_success_of",
        "optional",
        "estimated_minutes",
    }
    if set(value) - allowed_keys:
        raise PlayerError(
            "PLAYER_INTENT_FIELD_NOT_ALLOWED",
            "Intent contains a field outside the player action contract.",
        )
    intent_type = str(value.get("type") or "").strip().lower()
    parameters = value.get("parameters", {})
    if not isinstance(parameters, dict):
        raise PlayerError("PLAYER_PARAMETERS_INVALID", "Intent parameters must be a JSON object.")
    capability = PLAYER_INTENT_CAPABILITIES.get(intent_type)
    if capability is None:
        raise PlayerError(
            "PLAYER_INTENT_NOT_ALLOWED",
            "That intent is not available on the confined player surface.",
        )
    intent_id = str(value.get("intent_id") or f"intent_{index}").strip()
    if not _ID_RE.fullmatch(intent_id):
        raise PlayerError("PLAYER_INTENT_ID_INVALID", "Intent ID is invalid.")

    # Validate the server-effective shape without changing the submitted alias
    # payload. TurnRouter remains the one authority that applies defaults.
    effective_parameters = dict(parameters)
    implied_action = PUBLIC_TURN_ALIAS_TO_ACTION.get(intent_type)
    if implied_action is not None:
        supplied_action = effective_parameters.get("action")
        if supplied_action is not None and supplied_action != implied_action:
            raise _player_contract_error(
                ActionContractError("ACTION_SCHEMA_INVALID", field="action"),
                intent_id=intent_id,
            )
        effective_parameters["action"] = implied_action
    try:
        validate_action(capability, effective_parameters)
    except ActionContractError as exc:
        raise _player_contract_error(exc, intent_id=intent_id) from None

    normalized: dict[str, Any] = {
        "intent_id": intent_id,
        "type": intent_type,
        "capability": capability,
        "parameters": dict(parameters),
    }
    if "estimated_minutes" in value:
        estimate = value["estimated_minutes"]
        if isinstance(estimate, bool) or not isinstance(estimate, int):
            raise PlayerError("ACTION_ESTIMATED_TIME_INVALID", "estimated_minutes must be an integer.")
        normalized["estimated_minutes"] = estimate
    for name in ("depends_on", "requires_success_of"):
        refs = value.get(name, [])
        if not isinstance(refs, list) or len(refs) > MAX_INTENTS:
            raise PlayerError("PLAYER_DEPENDENCY_INVALID", "Intent dependencies must be a bounded array.")
        clean_refs = []
        for ref in refs:
            token = str(ref).strip()
            if not _ID_RE.fullmatch(token):
                raise PlayerError("PLAYER_DEPENDENCY_INVALID", "Intent dependency ID is invalid.")
            clean_refs.append(token)
        if clean_refs:
            normalized[name] = clean_refs
    if value.get("optional") is not None:
        if not isinstance(value.get("optional"), bool):
            raise PlayerError("PLAYER_OPTIONAL_INVALID", "optional must be true or false.")
        normalized["optional"] = bool(value["optional"])
    return normalized


def _engine_intent(normalized: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the public alias authoritative when crossing into TurnRouter."""

    return {key: value for key, value in normalized.items() if key != "capability"}

def _session_dir(raw: Path) -> Path:
    if not str(raw).strip():
        raise PlayerError("SESSION_DIR_REQUIRED", "An explicit session directory is required.")
    return raw.expanduser().resolve()


@contextmanager
def _session_lock(directory: Path, *, timeout: float = 5.0) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / LOCK_NAME
    handle = lock_path.open("a+b")
    try:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise PlayerError("SESSION_BUSY", "The session is busy; retry shortly.", retryable=True) from exc
                time.sleep(0.05)
        yield
    finally:
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


def _metadata_path(directory: Path) -> Path:
    return directory / SESSION_NAME


def _database_path(directory: Path) -> Path:
    return directory / DATABASE_NAME


def _write_metadata(directory: Path, metadata: dict[str, Any]) -> None:
    destination = _metadata_path(directory)
    temporary = destination.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, destination)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def _validate_metadata_value(value: Any) -> dict[str, Any]:
    required = {
        "adapter_version",
        "session_version",
        "session_id",
        "campaign_id",
        "character_id",
        "seed",
        "config",
        "config_sha256",
        "database",
    }
    if not isinstance(value, dict) or set(value) != required:
        raise PlayerError("SESSION_METADATA_INVALID", "Session metadata has an unexpected shape.")
    if value.get("adapter_version") != ADAPTER_VERSION or value.get("session_version") != SESSION_VERSION:
        raise PlayerError("SESSION_VERSION_UNSUPPORTED", "Session metadata version is unsupported.")
    if value.get("database") != DATABASE_NAME:
        raise PlayerError("SESSION_METADATA_INVALID", "Session database binding is invalid.")
    if not all(
        _ID_RE.fullmatch(str(value.get(key) or ""))
        for key in ("session_id", "campaign_id", "character_id")
    ):
        raise PlayerError("SESSION_METADATA_INVALID", "Session identity binding is invalid.")
    if not isinstance(value.get("seed"), str) or not isinstance(value.get("config"), dict):
        raise PlayerError("SESSION_METADATA_INVALID", "Session request metadata is invalid.")
    _validate_json_shape(value["config"])
    if _fingerprint(value["config"]) != value.get("config_sha256"):
        raise PlayerError("SESSION_METADATA_INVALID", "Session configuration fingerprint does not match.")
    return dict(value)

def _load_metadata(directory: Path) -> dict[str, Any]:


    path = _metadata_path(directory)
    db_path = _database_path(directory)
    if path.is_symlink() or db_path.is_symlink():
        raise PlayerError("SESSION_PATH_INVALID", "Session state files may not be symbolic links.")
    if not path.is_file() or not db_path.is_file():
        raise PlayerError("SESSION_NOT_FOUND", "No complete headless session exists in that directory.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_pairs)
    except PlayerError:
        raise
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise PlayerError("SESSION_METADATA_INVALID", "Session metadata is invalid.") from exc
    return _validate_metadata_value(value)


def _private_canaries(engine: WorldEngine, campaign_id: str) -> list[str]:
    values: list[str] = []
    with engine._db() as db:
        rows = db.execute(
            "SELECT summary FROM events WHERE campaign_id=? AND event_type=? AND sensitivity='SECRET' ORDER BY id",
            (campaign_id, PRIVATE_EVENT_TYPE),
        ).fetchall()
        values.extend(str(row["summary"]) for row in rows)
        for row in db.execute(
            "SELECT beliefs_json FROM npcs WHERE campaign_id=? ORDER BY id", (campaign_id,)
        ).fetchall():
            beliefs = engine._loads(row["beliefs_json"])
            values.extend(
                str(item)
                for item in beliefs
                if isinstance(item, str) and item.startswith(PRIVATE_BELIEF_PREFIX)
            )
    if len(values) < 2:
        raise PlayerError("CONFIDENTIALITY_CANARY_MISSING", "Session confidentiality canaries are incomplete.")
    return values


def _scan_public(engine: WorldEngine, campaign_id: str, value: Any) -> None:
    encoded = _canonical(value)
    if any(marker and marker in encoded for marker in _private_canaries(engine, campaign_id)):
        raise PlayerError("CONFIDENTIALITY_GATE_FAILED", "Private campaign data reached the player projection.")


def _observation(engine: WorldEngine, metadata: Mapping[str, Any]) -> dict[str, Any]:
    raw = DesktopProjectionKernel(
        engine,
        str(metadata["campaign_id"]),
        str(metadata["character_id"]),
    ).snapshot()
    observation = {key: raw[key] for key in PLAYER_OBSERVATION_FIELDS if key in raw}
    # The confined text player needs known coordinates/routes, not tens of
    # thousands of SVG characters intended for the graphical Companion.
    # Keep the already-authorized map metadata and declare omitted artwork.
    world_map = observation.get("world_map")
    if isinstance(world_map, dict) and isinstance(world_map.get("spatial"), dict):
        spatial = world_map["spatial"]
        map_metadata = {key: value for key, value in spatial.items() if key not in {"regional_svg", "local_svg"}}
        for layer in ("regional", "selected_local"):
            if isinstance(map_metadata.get(layer), dict):
                map_metadata[layer] = {key: value for key, value in map_metadata[layer].items() if key != "svg_text"}
        observation["world_map"] = {**world_map, "spatial": {
            **map_metadata,
            "artwork_omitted": True,
            "artwork_surface": "Companion Map",
        }}
    # Desktop's generic closed projection intentionally carries only stable
    # affordance identity. The confined player contract additionally needs the
    # exact server-reviewed invocation and authored elapsed cost so a listed
    # affordance is actionable without guessing a dialogue shape.
    observation["agency"] = AgencyKernel(engine).public_snapshot(
        str(metadata["campaign_id"]),
        "character",
        str(metadata["character_id"]),
    )
    observation["projection_sha256"] = _fingerprint({
        key: value for key, value in observation.items() if key != "projection_sha256"
    })
    campaign = observation.get("campaign")
    if not isinstance(campaign, dict) or observation.get("projection_sequence") != campaign.get("revision"):
        raise PlayerError("OBSERVATION_REVISION_MISMATCH", "Player observation is not revision-coherent.")
    player = observation.get("player")
    if not isinstance(player, dict) or player.get("id") != metadata["character_id"]:
        raise PlayerError("OBSERVATION_ACTOR_MISMATCH", "Player observation is not bound to the session actor.")
    _scan_public(engine, str(metadata["campaign_id"]), observation)
    return observation


def _session_public(metadata: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "session_id": metadata["session_id"],
        "campaign_id": metadata["campaign_id"],
        "character_id": metadata["character_id"],
    }


def _allowed_intents_public(
    engine: WorldEngine | None = None,
    campaign_id: str | None = None,
) -> dict[str, Any]:
    capability_ids = sorted(set(PLAYER_INTENT_CAPABILITIES.values()))
    schemas = {
        capability_id: action_input_schema(capability_id)
        for capability_id in capability_ids
    }
    alias_defaults = {
        alias: {"action": action}
        for alias, action in PUBLIC_TURN_ALIAS_TO_ACTION.items()
        if alias in PLAYER_INTENT_CAPABILITIES
    }
    minutes_schema = schemas["world.advance"]["properties"]["minutes"]
    result = {
        "types": dict(sorted(PLAYER_INTENT_CAPABILITIES.items())),
        "action_contract_version": ACTION_CONTRACT_VERSION,
        "input_schemas": schemas,
        "alias_defaults": dict(sorted(alias_defaults.items())),
        "constraints": {
            "advance_time": {
                "required_parameters": ["minutes"],
                "minutes": {
                    key: minutes_schema[key]
                    for key in ("type", "minimum", "maximum")
                },
                "server_forced": {"simulate": True},
                "forbidden_player_overrides": ["weather", "season", "simulate"],
            },
        },
        "time_policy": public_action_time_policy(),
        "contract": {
            "version": ACTION_CONTRACT_VERSION,
            "intent": {
                "type": "required",
                "parameters": "must match input_schemas[types[type]]",
                "intent_id": "optional",
                "estimated_minutes": "optional integer routing metadata",
            },
            "unknown_parameter_fields": "forbidden",
            "actor_identity": (
                "derived from the session; caller actor/owner overrides are forbidden"
            ),
            "alias_action_defaults": (
                "injected by the server and rejected on conflict"
            ),
            "act_requires": [
                "text", "intent_json", "expected_revision", "idempotency_key"
            ],
            "act_optional": ["expected_catalog_hash"],
        },
    }
    if engine is not None and campaign_id is not None:
        catalog = engine.resolve_turn(
            campaign_id,
            mode="capabilities",
            enforce_pbem=True,
        )
        result["catalog_hash"] = catalog["catalog_hash"]
        result["catalog_scope"] = catalog["catalog_scope"]
    return result

def _setup_request_fingerprint(
    *,
    seed: str,
    config: Mapping[str, Any],
    campaign_id: str,
    campaign_name: str,
) -> str:
    return _fingerprint(
        {
            "seed": seed,
            "config": dict(config),
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
        }
    )


def _setup_response(
    engine: WorldEngine,
    metadata: Mapping[str, Any],
    *,
    idempotent_replay: bool,
    generation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    response: dict[str, Any] = {
        "ok": True,
        "command": "new",
        "phase": "controller_setup",
        "idempotent_replay": idempotent_replay,
        "session": _session_public(metadata),
        "gates": {
            "generated": True,
            "validated": True,
            "dry_run": True,
            "promoted": True,
            "confidentiality": "pass",
        },
        "observation": _observation(engine, metadata),
        "allowed_intents": _allowed_intents_public(
            engine, str(metadata["campaign_id"])
        ),
    }
    if generation is not None:
        response["generation"] = {
            "contract_version": generation.get("contract_version"),
            "content_digest": generation.get("content_digest"),
        }
    return response


def _checkpoint_staged_database(engine: WorldEngine) -> None:
    with engine._db() as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or str(integrity[0]).casefold() != "ok":
            raise PlayerError("SESSION_DATABASE_INVALID", "Staged session database failed integrity validation.")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


def _read_setup_receipt(engine: WorldEngine) -> tuple[dict[str, Any], str]:
    with engine._db() as db:
        rows = db.execute(
            "SELECT campaign_id,summary,payload_json,sensitivity,scope_type "
            "FROM events WHERE event_type=? ORDER BY id",
            (SETUP_EVENT_TYPE,),
        ).fetchall()
    if len(rows) != 1:
        raise PlayerError(
            "SESSION_RECOVERY_INVALID",
            "The published database has no unique private setup receipt.",
        )
    row = rows[0]
    if (
        row["summary"] != SETUP_EVENT_SUMMARY
        or row["sensitivity"] != "SECRET"
        or row["scope_type"] != "SYSTEM"
    ):
        raise PlayerError("SESSION_RECOVERY_INVALID", "The private setup receipt is invalid.")
    payload = engine._loads(row["payload_json"])
    if not isinstance(payload, dict) or set(payload) != {
        "adapter_version",
        "session_version",
        "metadata",
        "request_sha256",
    }:
        raise PlayerError("SESSION_RECOVERY_INVALID", "The private setup receipt shape is invalid.")
    if payload.get("adapter_version") != ADAPTER_VERSION or payload.get("session_version") != SESSION_VERSION:
        raise PlayerError("SESSION_RECOVERY_INVALID", "The private setup receipt version is invalid.")
    metadata = _validate_metadata_value(payload.get("metadata"))
    if row["campaign_id"] != metadata["campaign_id"]:
        raise PlayerError("SESSION_RECOVERY_INVALID", "The private setup receipt campaign is invalid.")
    request_sha256 = str(payload.get("request_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", request_sha256):
        raise PlayerError("SESSION_RECOVERY_INVALID", "The private setup request fingerprint is invalid.")
    return metadata, request_sha256

def _open_published_engine_without_initialization(db_path: Path) -> WorldEngine:
    """Bind the current engine API to an already-qualified DB without schema writes."""
    engine = object.__new__(WorldEngine)
    engine.db_path = Path(db_path)
    engine.rng = random.Random(0)
    engine._turn_lock = threading.RLock()
    return engine



def _recover_published_session(
    directory: Path,
    *,
    seed: str,
    config: Mapping[str, Any],
    campaign_id: str,
    campaign_name: str,
) -> dict[str, Any]:
    db_path = _database_path(directory)
    engine = _open_published_engine_without_initialization(db_path)
    metadata, recorded_request = _read_setup_receipt(engine)
    requested = _setup_request_fingerprint(
        seed=seed,
        config=config,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
    )
    if (
        recorded_request != requested
        or metadata["seed"] != seed
        or metadata["config_sha256"] != _fingerprint(dict(config))
        or metadata["campaign_id"] != campaign_id
    ):
        raise PlayerError(
            "SESSION_CREATE_CONFLICT",
            "The session directory already belongs to a different world request.",
        )
    _private_canaries(engine, campaign_id)
    response = _setup_response(engine, metadata, idempotent_replay=True)
    if _metadata_path(directory).exists():
        raise PlayerError("SESSION_CREATE_CONFLICT", "Session metadata appeared during recovery.")
    _write_metadata(directory, metadata)
    return response


def _create_session_transaction(
    directory: Path,
    *,
    seed: str,
    config: dict[str, Any],
    campaign_id: str,
    campaign_name: str,
    fault_stage: str | None,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=".headless-build-", dir=directory) as temporary:
        staged_db = Path(temporary) / DATABASE_NAME
        engine = WorldEngine(staged_db)
        engine.ensure_campaign(campaign_id, campaign_name, "1492-01-01T08:00:00+00:00")
        simulation_seed = int.from_bytes(
            hashlib.sha256(seed.encode("utf-8")).digest()[:8], "big"
        ) & 0x7FFFFFFF
        engine.set_simulation_seed(campaign_id, simulation_seed)
        revision = int(engine.get_campaign(campaign_id)["revision"])
        staged = engine.stage_generated_world(
            campaign_id,
            "headless_bootstrap",
            seed,
            config,
            namespace="headless",
            spatial_spec={"mode": "original"},
            demographic_profile=new_game_demographics(),
            employment_profile=new_game_employment(),
            civilization_profile=new_game_civilization(),
            item_management_profile=new_game_items(),
            expected_revision=revision,
        )
        validation = engine.author_validate(campaign_id, "headless_bootstrap")
        if not validation.get("valid"):
            raise PlayerError("WORLD_VALIDATION_FAILED", "Generated world failed authoring validation.")
        dry_run = engine.author_dry_run(campaign_id, "headless_bootstrap", days=1)
        if not dry_run.get("passed"):
            raise PlayerError("WORLD_DRY_RUN_FAILED", "Generated world failed the bounded dry run.")
        promoted = engine.author_promote(campaign_id, "headless_bootstrap")
        if promoted.get("status") != "promoted":
            raise PlayerError("WORLD_PROMOTION_FAILED", "Generated world was not promoted.")
        payload = staged["generation"]["payload"]
        character_id = str(payload["characters"][0]["id"])
        npc_id = str(payload["npcs"][0]["id"])
        engine.commit_event(
            campaign_id,
            PRIVATE_EVENT_TYPE,
            "WE511_PRIVATE_EVENT_CANARY_" + secrets.token_hex(16),
            sensitivity="SECRET",
            scope_type="GM",
        )
        engine.update_npc_state(
            campaign_id,
            npc_id,
            add_beliefs=[PRIVATE_BELIEF_PREFIX + secrets.token_hex(16)],
            reason="private headless qualification belief",
        )
        metadata = {
            "adapter_version": ADAPTER_VERSION,
            "session_version": SESSION_VERSION,
            "session_id": "headless_" + secrets.token_hex(8),
            "campaign_id": campaign_id,
            "character_id": character_id,
            "seed": seed,
            "config": config,
            "config_sha256": _fingerprint(config),
            "database": DATABASE_NAME,
        }
        request_sha256 = _setup_request_fingerprint(
            seed=seed,
            config=config,
            campaign_id=campaign_id,
            campaign_name=campaign_name,
        )
        engine.commit_event(
            campaign_id,
            SETUP_EVENT_TYPE,
            SETUP_EVENT_SUMMARY,
            payload={
                "adapter_version": ADAPTER_VERSION,
                "session_version": SESSION_VERSION,
                "metadata": metadata,
                "request_sha256": request_sha256,
            },
            sensitivity="SECRET",
            scope_type="SYSTEM",
        )
        _checkpoint_staged_database(engine)
        response = _setup_response(
            engine,
            metadata,
            idempotent_replay=False,
            generation=staged["generation"],
        )
        if fault_stage == "before_database_publish":
            raise PlayerError("TEST_FAULT_INJECTED", "Test interruption before database publication.")
        db_path = _database_path(directory)
        metadata_path = _metadata_path(directory)
        if db_path.exists() or metadata_path.exists() or db_path.is_symlink() or metadata_path.is_symlink():
            raise PlayerError("SESSION_CREATE_CONFLICT", "Session state appeared during publication.")
        try:
            # Staging is inside the destination directory. Windows rename is
            # same-volume and refuses an existing target even without hard-link
            # privileges. POSIX rename can replace a save, so retain link there.
            if os.name == "nt":
                os.rename(staged_db, db_path)
            else:
                os.link(staged_db, db_path)
        except FileExistsError as exc:
            raise PlayerError("SESSION_CREATE_CONFLICT", "Session database already exists.") from exc
        except OSError as exc:
            raise PlayerError("SESSION_PUBLISH_FAILED", "Session database could not be published atomically.") from exc
        if fault_stage == "after_database_publish":
            raise PlayerError("TEST_FAULT_INJECTED", "Test interruption after database publication.")
        _write_metadata(directory, metadata)
        return response


def controller_new(
    directory: Path,
    *,
    seed: str,
    config: Mapping[str, Any],
    campaign_id: str = "headless",
    campaign_name: str = "Headless World",
    fault_stage: str | None = None,
) -> dict[str, Any]:
    directory = _session_dir(directory)
    if len(seed) > 200 or not seed:
        raise PlayerError("SEED_INVALID", "Seed must contain 1 to 200 characters.")
    if not _ID_RE.fullmatch(campaign_id):
        raise PlayerError("CAMPAIGN_ID_INVALID", "Campaign ID is invalid.")
    if fault_stage not in {None, "before_database_publish", "after_database_publish"}:
        raise PlayerError("TEST_FAULT_INVALID", "Unknown internal test fault stage.")
    config_value = dict(config)
    _validate_json_shape(config_value)
    with _session_lock(directory):
        metadata_path = _metadata_path(directory)
        db_path = _database_path(directory)
        if metadata_path.is_symlink() or db_path.is_symlink():
            raise PlayerError("SESSION_PATH_INVALID", "Session state files may not be symbolic links.")
        if metadata_path.is_file() and db_path.is_file():
            metadata = _load_metadata(directory)
            if (
                metadata["seed"] != seed
                or metadata["config_sha256"] != _fingerprint(config_value)
                or metadata["campaign_id"] != campaign_id
            ):
                raise PlayerError(
                    "SESSION_CREATE_CONFLICT",
                    "The session directory already belongs to a different world request.",
                )
            return _setup_response(WorldEngine(db_path), metadata, idempotent_replay=True)
        if db_path.is_file() and not metadata_path.exists():
            return _recover_published_session(
                directory,
                seed=seed,
                config=config_value,
                campaign_id=campaign_id,
                campaign_name=campaign_name,
            )
        if metadata_path.exists() or db_path.exists():
            raise PlayerError(
                "SESSION_RECOVERY_INVALID",
                "Incomplete session state was preserved and cannot be recovered automatically.",
            )
        return _create_session_transaction(
            directory,
            seed=seed,
            config=config_value,
            campaign_id=campaign_id,
            campaign_name=campaign_name,
            fault_stage=fault_stage,
        )


def player_observe(directory: Path) -> dict[str, Any]:
    directory = _session_dir(directory)
    with _session_lock(directory):
        metadata = _load_metadata(directory)
        engine = WorldEngine(_database_path(directory))
        observation = _observation(engine, metadata)
        return {
            "ok": True,
            "command": "observe",
            "phase": "player",
            "session": _session_public(metadata),
            "observation": observation,
            "allowed_intents": _allowed_intents_public(
                engine, str(metadata["campaign_id"])
            ),
        }


def _safe_mechanical_result(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, Any] = {}
    for key in MECHANICAL_RESULT_FIELDS:
        item = value.get(key)
        if item is not None and isinstance(item, (str, bool, int, float)):
            result[key] = item
    check = value.get("check")
    if isinstance(check, dict):
        safe_check = {
            key: check[key]
            for key in MECHANICAL_RESULT_FIELDS
            if key in check and isinstance(check[key], (str, bool, int, float))
        }
        if safe_check:
            result["check"] = safe_check
    return result or None


def _safe_investigation_result(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not isinstance(value.get("discovery"), dict):
        return None
    source = value["discovery"]
    result: dict[str, Any] = {
        "contract_version": "WE-INVESTIGATION-RESULT-1.0",
        "location_id": source.get("location_id"),
        "location_name": source.get("location_name"),
        "markets": [],
        "services": [],
    }
    for key, limit in (("markets", 12), ("services", 24)):
        for item in (source.get(key) or [])[:limit]:
            if not isinstance(item, dict):
                continue
            safe = {
                field: str(item[field])[:160]
                for field in ("id", "name", "kind")
                if isinstance(item.get(field), str)
            }
            if safe.get("id") and safe.get("name"):
                result[key].append(safe)
    # This profile surveys the public directory, not a private discovery ledger.
    result["discovered_count"] = 0
    result["observed_count"] = len(result["markets"]) + len(result["services"])
    result["outcome"] = "no_new_discoveries"
    return result


MISSION_RESULT_CHAR_LIMIT = 8_000
_INSTITUTION_ACTIONS = frozenset(
    {
        "mission_offers",
        "accept_mission",
        "training_offerings",
        "start_teaching",
        "cancel_teaching",
        "get_teaching",
    }
)


def _safe_public_mission(raw: Any) -> tuple[dict[str, Any] | None, bool]:
    if not isinstance(raw, dict):
        return None, True
    proposal_id = raw.get("proposal_id")
    quest_id = raw.get("quest_id")
    if (
        not isinstance(proposal_id, str)
        or _ID_RE.fullmatch(proposal_id) is None
        or not isinstance(quest_id, str)
        or _ID_RE.fullmatch(quest_id) is None
    ):
        return None, True
    mission: dict[str, Any] = {"proposal_id": proposal_id, "quest_id": quest_id}
    omitted = False
    for key, maximum in (
        ("title", 500),
        ("region", 100),
        ("currency_key", 100),
        ("status", 100),
    ):
        item = raw.get(key)
        if isinstance(item, str):
            mission[key] = item[:maximum]
            omitted = omitted or len(item) > maximum
        elif key == "region" and item is None:
            mission[key] = None
        else:
            omitted = True
    objectives = raw.get("objectives")
    if isinstance(objectives, list):
        mission["objectives"] = [
            item[:500] for item in objectives[:20] if isinstance(item, str)
        ]
        omitted = omitted or len(objectives) > 20 or any(
            not isinstance(item, str) or len(item) > 500
            for item in objectives[:20]
        )
    else:
        omitted = True
    amount = raw.get("amount")
    if not isinstance(amount, bool) and isinstance(amount, (int, float)):
        try:
            finite_amount = math.isfinite(float(amount))
        except (OverflowError, TypeError, ValueError):
            finite_amount = False
        if finite_amount:
            mission["amount"] = amount
        else:
            omitted = True
    else:
        omitted = True
    return mission, omitted


def _safe_mission_offers_result(
    value: Any,
    *,
    char_limit: int = MISSION_RESULT_CHAR_LIMIT,
) -> dict[str, Any] | None:
    """Project the already-public mission catalogue without raw-result passthrough."""

    if not isinstance(value, dict) or value.get("action") != "mission_offers":
        return None
    raw_missions = value.get("missions")
    if not isinstance(raw_missions, list):
        return None
    missions: list[dict[str, Any]] = []
    truncated = len(raw_missions) > 50
    for raw in raw_missions[:50]:
        mission, row_omitted = _safe_public_mission(raw)
        truncated = truncated or row_omitted
        if mission is None:
            truncated = True
            continue
        candidate = {
            "action": "mission_offers",
            "missions": [*missions, mission],
            # Reserve disclosure space in case this or a later row is omitted.
            "truncated": True,
        }
        if len(_canonical(candidate)) > char_limit:
            truncated = True
            identity_only = {
                "proposal_id": mission["proposal_id"],
                "quest_id": mission["quest_id"],
            }
            identity_candidate = {
                "action": "mission_offers",
                "missions": [*missions, identity_only],
                "truncated": True,
            }
            if len(_canonical(identity_candidate)) > char_limit:
                break
            missions.append(identity_only)
        else:
            missions.append(mission)
    result: dict[str, Any] = {"action": "mission_offers", "missions": missions}
    if truncated:
        result["truncated"] = True
    return result


def _safe_actor_reference(value: Any, expected_kind: str) -> dict[str, str] | None:
    if not isinstance(value, dict) or value.get("kind") != expected_kind:
        return None
    actor_id = value.get("id")
    if not isinstance(actor_id, str) or _ID_RE.fullmatch(actor_id) is None:
        return None
    return {"kind": expected_kind, "id": actor_id}


def _safe_public_offering(raw: Any) -> tuple[dict[str, Any] | None, bool]:
    if not isinstance(raw, dict):
        return None, True
    offering_id = raw.get("id")
    if not isinstance(offering_id, str) or _ID_RE.fullmatch(offering_id) is None:
        return None, True
    offering: dict[str, Any] = {"id": offering_id}
    omitted = False
    educator = _safe_actor_reference(raw.get("educator"), "npc")
    if educator is not None:
        offering["educator"] = educator
    else:
        omitted = True
    for key in ("location_id", "rule_object_id", "currency_key"):
        item = raw.get(key)
        if isinstance(item, str) and _ID_RE.fullmatch(item) is not None:
            offering[key] = item
        else:
            omitted = True
    provider = raw.get("provider_faction_id")
    if provider is None:
        offering["provider_faction_id"] = None
    elif isinstance(provider, str) and _ID_RE.fullmatch(provider) is not None:
        offering["provider_faction_id"] = provider
    else:
        omitted = True
    for key in ("required_minutes", "session_minutes"):
        item = raw.get(key)
        if not isinstance(item, bool) and isinstance(item, int) and item >= 0:
            offering[key] = item
        else:
            omitted = True
    price = raw.get("price")
    if not isinstance(price, bool) and isinstance(price, (int, float)):
        try:
            finite_price = math.isfinite(float(price))
        except (OverflowError, TypeError, ValueError):
            finite_price = False
        if finite_price:
            offering["price"] = price
        else:
            omitted = True
    else:
        omitted = True
    for key in ("waiver_available", "active"):
        if isinstance(raw.get(key), bool):
            offering[key] = raw[key]
        else:
            omitted = True
    return offering, omitted


def _safe_public_enrollment(raw: Any) -> tuple[dict[str, Any] | None, bool]:
    if not isinstance(raw, dict):
        return None, True
    enrollment_id = raw.get("id")
    offering_id = raw.get("offering_id")
    if (
        not isinstance(enrollment_id, str)
        or _ID_RE.fullmatch(enrollment_id) is None
        or not isinstance(offering_id, str)
        or _ID_RE.fullmatch(offering_id) is None
    ):
        return None, True
    enrollment: dict[str, Any] = {"id": enrollment_id, "offering_id": offering_id}
    omitted = False
    for key, kind in (("student", "character"), ("educator", "npc")):
        actor = _safe_actor_reference(raw.get(key), kind)
        if actor is not None:
            enrollment[key] = actor
        else:
            omitted = True
    for key in ("location_id", "rule_object_id", "status", "payment_mode", "currency_key"):
        item = raw.get(key)
        if isinstance(item, str) and _ID_RE.fullmatch(item) is not None:
            enrollment[key] = item
        else:
            omitted = True
    provider = raw.get("provider_faction_id")
    if provider is None:
        enrollment["provider_faction_id"] = None
    elif isinstance(provider, str) and _ID_RE.fullmatch(provider) is not None:
        enrollment["provider_faction_id"] = provider
    else:
        omitted = True
    for key in (
        "required_minutes",
        "completed_minutes",
        "session_minutes",
        "attempt_count",
        "max_attempts",
        "revision",
    ):
        item = raw.get(key)
        if not isinstance(item, bool) and isinstance(item, int) and item >= 0:
            enrollment[key] = item
        else:
            omitted = True
    for key in ("next_due_world_time", "next_retry_world_time", "terminal_receipt_id"):
        item = raw.get(key)
        if item is None:
            enrollment[key] = None
        elif isinstance(item, str) and len(item) <= 100:
            enrollment[key] = item
        else:
            omitted = True
    for key in ("created_world_time", "updated_world_time"):
        item = raw.get(key)
        if isinstance(item, str):
            enrollment[key] = item[:100]
            omitted = omitted or len(item) > 100
        else:
            omitted = True
    amount = raw.get("amount")
    if not isinstance(amount, bool) and isinstance(amount, (int, float)):
        try:
            finite_amount = math.isfinite(float(amount))
        except (OverflowError, TypeError, ValueError):
            finite_amount = False
        if finite_amount:
            enrollment["amount"] = amount
        else:
            omitted = True
    else:
        omitted = True
    if isinstance(raw.get("waiver_authorized"), bool):
        enrollment["waiver_authorized"] = raw["waiver_authorized"]
    else:
        omitted = True
    return enrollment, omitted


def _safe_institution_result(
    value: Any,
    *,
    char_limit: int = MISSION_RESULT_CHAR_LIMIT,
) -> dict[str, Any] | None:
    if not isinstance(value, dict) or value.get("action") not in _INSTITUTION_ACTIONS:
        return None
    action = str(value["action"])
    if action == "mission_offers":
        return _safe_mission_offers_result(value, char_limit=char_limit)
    if action == "training_offerings":
        raw_offerings = value.get("offerings")
        if not isinstance(raw_offerings, list):
            return None
        offerings: list[dict[str, Any]] = []
        truncated = len(raw_offerings) > 50
        for raw in raw_offerings[:50]:
            offering, row_omitted = _safe_public_offering(raw)
            truncated = truncated or row_omitted
            if offering is None:
                continue
            candidate = {
                "action": action,
                "offerings": [*offerings, offering],
                "truncated": True,
            }
            if len(_canonical(candidate)) > char_limit:
                truncated = True
                identity_candidate = {
                    "action": action,
                    "offerings": [*offerings, {"id": offering["id"]}],
                    "truncated": True,
                }
                if len(_canonical(identity_candidate)) > char_limit:
                    break
                offerings.append({"id": offering["id"]})
            else:
                offerings.append(offering)
        result: dict[str, Any] = {"action": action, "offerings": offerings}
        if truncated:
            result["truncated"] = True
        return result

    if action == "accept_mission":
        item, omitted = _safe_public_mission(value.get("mission"))
        key = "mission"
        minimal = (
            {"proposal_id": item["proposal_id"], "quest_id": item["quest_id"]}
            if item is not None
            else None
        )
    else:
        item, omitted = _safe_public_enrollment(value.get("enrollment"))
        key = "enrollment"
        minimal = (
            {"id": item["id"], "offering_id": item["offering_id"]}
            if item is not None
            else None
        )
    result = {"action": action, key: item}
    revision = value.get("revision")
    if not isinstance(revision, bool) and isinstance(revision, int) and revision >= 0:
        result["revision"] = revision
    elif action in {"accept_mission", "start_teaching", "cancel_teaching"}:
        omitted = True
    if omitted:
        result["truncated"] = True
    if len(_canonical(result)) <= char_limit:
        return result
    return {"action": action, key: minimal, "truncated": True}


def _project_turn(result: Mapping[str, Any]) -> dict[str, Any]:
    public = {key: result[key] for key in TURN_FIELDS if key in result}
    action_boundary = result.get("action_boundary")
    if isinstance(action_boundary, dict):
        public["action_boundary"] = {
            key: action_boundary[key]
            for key in ("version", "enforced")
            if key in action_boundary
        }
    policy_current = result.get("pbem_policy_current")
    if isinstance(policy_current, dict):
        public["pbem_policy_current"] = {
            key: policy_current[key]
            for key in ("version", "enabled")
            if key in policy_current
        }
    if isinstance(result.get("recovery"), dict):
        public["recovery"] = {
            key: result["recovery"][key]
            for key in ("code", "automatic_reexecution", "reason")
            if key in result["recovery"]
        }
    pbem = result.get("pbem")
    if isinstance(pbem, dict):
        decisions = []
        for item in list(pbem.get("decisions") or [])[:MAX_INTENTS]:
            if isinstance(item, dict):
                decisions.append(
                    {
                        key: item[key]
                        for key in ("intent_id", "capability_id", "decision", "code", "challengeable")
                        if key in item
                    }
                )
        public["pbem"] = {
            "version": pbem.get("version"),
            "enforced": bool(pbem.get("enforced")),
            "decisions": decisions,
            "rejected_intents": list(pbem.get("rejected_intents") or [])[:MAX_INTENTS],
        }
    action_time = result.get("action_time")
    if isinstance(action_time, dict):
        public_time = {
            key: action_time[key]
            for key in (
                "enabled",
                "version",
                "plan_digest",
                "active_combat_id",
                "aggregate_planned_minutes",
                "aggregate_applied_minutes",
                "maximum_minutes",
                "recovery_required",
            )
            if key in action_time
        }
        public_time["entries"] = [
            {
                key: entry[key]
                for key in (
                    "intent_id",
                    "capability_id",
                    "intent_type",
                    "mode",
                    "basis",
                    "requested_estimate_minutes",
                    "planned_minutes",
                    "applied_minutes",
                    "status",
                    "skip_reason",
                    "world_time_before",
                    "world_time_after",
                    "recovery",
                )
                if key in entry
            }
            for entry in list(action_time.get("entries") or [])[:MAX_INTENTS]
            if isinstance(entry, dict)
        ]
        public["action_time"] = public_time
    source_steps = list(result.get("steps") or [])[:MAX_INTENTS]
    institution_result_count = sum(
        1
        for item in source_steps
        if isinstance(item, dict)
        and item.get("capability_id") == "institutions.interact"
        and isinstance(item.get("result"), dict)
        and item["result"].get("action") in _INSTITUTION_ACTIONS
    )
    minimal_truncated_size = max(
        len(_canonical(value))
        for value in (
            {"action": "mission_offers", "missions": [], "truncated": True},
            {"action": "training_offerings", "offerings": [], "truncated": True},
            {
                "action": "accept_mission",
                "mission": {"proposal_id": "x" * 100, "quest_id": "x" * 100},
                "truncated": True,
            },
            {
                "action": "cancel_teaching",
                "enrollment": {"id": "x" * 100, "offering_id": "x" * 100},
                "truncated": True,
            },
        )
    )
    institution_result_seen = 0
    institution_result_chars = 0
    steps = []
    for item in source_steps:
        if not isinstance(item, dict):
            continue
        step = {
            key: item[key]
            for key in (
                "intent_id",
                "intent_type",
                "capability_id",
                "status",
                "optional",
                "revision_before",
                "revision_after",
                "revision_delta",
            )
            if key in item
        }
        if isinstance(item.get("error"), dict):
            source_error = item["error"]
            safe_error = {
                "code": str(source_error.get("code") or "ACTION_FAILED")[:100],
                "retryable": bool(source_error.get("retryable")),
            }
            for key in ("stage", "field", "intent_id"):
                if isinstance(source_error.get(key), str):
                    safe_error[key] = source_error[key][:100]
            recovery = source_error.get("recovery")
            if isinstance(recovery, dict) and isinstance(recovery.get("action"), str):
                safe_error["recovery"] = {"action": recovery["action"][:100]}
            step["error"] = safe_error
        mechanical = _safe_mechanical_result(item.get("result"))
        if mechanical:
            step["mechanical_result"] = mechanical
        if item.get("capability_id") == "agency.affordance.execute":
            investigation = _safe_investigation_result(item.get("result"))
            if investigation is not None:
                step["investigation_result"] = investigation
        if item.get("capability_id") == "institutions.interact":
            raw_result = item.get("result")
            remaining_results = institution_result_count - institution_result_seen - 1
            allowance = max(
                minimal_truncated_size,
                MISSION_RESULT_CHAR_LIMIT
                - institution_result_chars
                - minimal_truncated_size * max(0, remaining_results),
            )
            institution_result = _safe_institution_result(
                raw_result,
                char_limit=allowance,
            )
            if institution_result is not None:
                step["institution_result"] = institution_result
                institution_result_chars += len(_canonical(institution_result))
                institution_result_seen += 1
        if isinstance(item.get("pbem"), dict):
            step["pbem"] = {
                key: item["pbem"][key]
                for key in ("version", "decision", "code", "challengeable")
                if key in item["pbem"]
            }
        if isinstance(item.get("action_time"), dict):
            step["action_time"] = {
                key: item["action_time"][key]
                for key in (
                    "mode",
                    "basis",
                    "requested_estimate_minutes",
                    "planned_minutes",
                    "applied_minutes",
                    "status",
                    "skip_reason",
                    "world_time_before",
                    "world_time_after",
                    "recovery",
                )
                if key in item["action_time"]
            }
        steps.append(step)
    public["steps"] = steps
    return public


def _require_validated_public_turn(
    result: Mapping[str, Any], metadata: Mapping[str, Any]
) -> None:
    """Fail closed unless the response is a current, actor-bound public turn."""
    action_boundary = result.get("action_boundary")
    pbem = result.get("pbem")
    policy_current = result.get("pbem_policy_current")
    expected_actor = f"character:{metadata['character_id']}"
    valid = (
        result.get("protocol_version") == "WETP-1.0"
        and result.get("campaign_id") == metadata["campaign_id"]
        and result.get("mode") == "execute"
        and result.get("actor_key") == expected_actor
        and result.get("authoritative") is True
        and result.get("public_boundary_enforced") is True
        and isinstance(action_boundary, Mapping)
        and action_boundary.get("enforced") is True
        and action_boundary.get("version") == ACTION_CONTRACT_VERSION
        and isinstance(pbem, Mapping)
        and isinstance(pbem.get("version"), str)
        and bool(pbem.get("version"))
        and isinstance(pbem.get("enforced"), bool)
        and isinstance(policy_current, Mapping)
        and isinstance(policy_current.get("version"), str)
        and bool(policy_current.get("version"))
        and isinstance(policy_current.get("enabled"), bool)
        and pbem.get("version") == policy_current.get("version")
    )
    if not valid:
        raise PlayerError(
            "PUBLIC_ACTION_BOUNDARY_NOT_ENFORCED",
            "Player action did not return a current actor-bound public action receipt.",
        )


def player_act(
    directory: Path,
    *,
    text: str,
    intents: Sequence[Mapping[str, Any]],
    expected_revision: int,
    idempotency_key: str,
    expected_catalog_hash: str | None = None,
) -> dict[str, Any]:
    directory = _session_dir(directory)
    if not text.strip() or len(text) > MAX_PLAYER_TEXT:
        raise PlayerError("PLAYER_TEXT_INVALID", "Player text must contain 1 to 20,000 characters.")
    if not 1 <= len(intents) <= MAX_INTENTS:
        raise PlayerError("PLAYER_INTENT_COUNT_INVALID", "An action requires 1 to 20 intents.")
    if isinstance(expected_revision, bool) or expected_revision < 0:
        raise PlayerError("EXPECTED_REVISION_INVALID", "Expected revision must be a non-negative integer.")
    if not _KEY_RE.fullmatch(idempotency_key):
        raise PlayerError("IDEMPOTENCY_KEY_INVALID", "Idempotency key is invalid.")
    if expected_catalog_hash is not None and not re.fullmatch(
        r"[0-9a-f]{64}", expected_catalog_hash
    ):
        raise PlayerError(
            "EXPECTED_CATALOG_HASH_INVALID",
            "Expected catalog hash must be a lowercase SHA-256 digest.",
        )
    normalized = [_normalize_intent(item, index) for index, item in enumerate(intents, start=1)]
    if len({item["intent_id"] for item in normalized}) != len(normalized):
        raise PlayerError("PLAYER_INTENT_ID_DUPLICATE", "Intent IDs must be unique within a turn.")

    with _session_lock(directory):
        metadata = _load_metadata(directory)
        engine = WorldEngine(_database_path(directory))
        try:
            result = engine.resolve_turn(
                str(metadata["campaign_id"]),
                actor_kind="character",
                actor_id=str(metadata["character_id"]),
                raw_player_text=text,
                intents=[_engine_intent(item) for item in normalized],
                expected_revision=expected_revision,
                expected_catalog_hash=expected_catalog_hash,
                idempotency_key=idempotency_key,
                mode="execute",
                max_context_chars=14_000,
                include_archive=False,
                continue_on_error=False,
                retry_failed=False,
                enforce_pbem=True,
            )
        except ActionContractError as exc:
            raise _player_contract_error(exc) from None
        except ValueError as exc:
            message = str(exc)
            if "revision conflict" in message:
                raise PlayerError("REVISION_CONFLICT", "Observation is stale; observe again before acting.", retryable=True) from exc
            if "IDEMPOTENCY_KEY_CONFLICT" in message:
                raise PlayerError("IDEMPOTENCY_KEY_CONFLICT", "Idempotency key was already used for a different turn.") from exc
            if isinstance(exc, ActionTimeError):
                raise PlayerError(exc.code, exc.message) from exc
            raise PlayerError("ACTION_REJECTED", "The engine rejected the player action.") from exc
        _require_validated_public_turn(result, metadata)
        public_turn = _project_turn(result)
        observation = _observation(engine, metadata)
        response = {
            "ok": True,
            "command": "act",
            "phase": "player",
            "session": _session_public(metadata),
            "normalized_intents": [
                {
                    "intent_id": item["intent_id"],
                    "type": item["type"],
                    "capability": item["capability"],
                    **({"estimated_minutes": item["estimated_minutes"]} if "estimated_minutes" in item else {}),
                }
                for item in normalized
            ],
            "turn": public_turn,
            "observation": observation,
        }
        _scan_public(engine, str(metadata["campaign_id"]), response)
        return response


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="controller-only: generate, validate, dry-run and promote a disposable world")
    new.add_argument("--session-dir", type=Path, required=True)
    new.add_argument("--seed", default="world-engine-headless-v511")
    new.add_argument("--config-json", default=_canonical(DEFAULT_CONFIG))
    new.add_argument("--campaign-id", default="headless")
    new.add_argument("--campaign-name", default="Headless World")

    observe = sub.add_parser("observe", help="read one bounded public player observation")
    observe.add_argument("--session-dir", type=Path, required=True)

    act = sub.add_parser("act", help="submit typed text and normalized intents through PBEM")
    act.add_argument("--session-dir", type=Path, required=True)
    act.add_argument("--text", required=True)
    act.add_argument("--intent-json", action="append", required=True)
    act.add_argument("--expected-revision", type=int, required=True)
    act.add_argument("--expected-catalog-hash")
    act.add_argument("--idempotency-key", required=True)
    return parser


def _error_response(exc: PlayerError, command: str | None) -> dict[str, Any]:
    error = {"code": exc.code, "message": exc.message, "retryable": exc.retryable}
    for key in ("stage", "field", "intent_id", "recovery"):
        if key in exc.detail:
            error[key] = exc.detail[key]
    return {
        "ok": False,
        "command": command,
        "error": error,
    }


def _emit(value: dict[str, Any]) -> bool:
    encoded = _canonical(value)
    within_limit = len(encoded) <= OUTPUT_CHAR_LIMIT
    if len(encoded) > OUTPUT_CHAR_LIMIT:
        encoded = _canonical(
            {
                "ok": False,
                "command": value.get("command"),
                "error": {
                    "code": "PLAYER_OUTPUT_LIMIT_EXCEEDED",
                    "message": "The bounded player response exceeded its hard limit.",
                    "retryable": False,
                },
            }
        )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(encoded)
    return within_limit


def main(argv: Sequence[str] | None = None) -> int:
    command: str | None = None
    try:
        args = _build_parser().parse_args(argv)
        command = args.command
        if command == "new":
            config = _parse_object(args.config_json, code="CONFIG_JSON_INVALID", max_chars=MAX_INTENT_JSON)
            response = controller_new(
                args.session_dir,
                seed=args.seed,
                config=config,
                campaign_id=args.campaign_id,
                campaign_name=args.campaign_name,
                fault_stage=os.environ.get("WORLD_ENGINE_HEADLESS_TEST_FAULT") or None,
            )
        elif command == "observe":
            response = player_observe(args.session_dir)
        elif command == "act":
            intents = [
                _parse_object(raw, code="INTENT_JSON_INVALID", max_chars=MAX_INTENT_JSON)
                for raw in args.intent_json
            ]
            response = player_act(
                args.session_dir,
                text=args.text,
                intents=intents,
                expected_revision=args.expected_revision,
                expected_catalog_hash=args.expected_catalog_hash,
                idempotency_key=args.idempotency_key,
            )
        else:  # pragma: no cover - argparse requires a known command
            raise PlayerError("USAGE_ERROR", "Unknown command.")
    except PlayerError as exc:
        _emit(_error_response(exc, command))
        return 2
    except Exception:  # noqa: BLE001 - stdout must fail closed without private exception text
        # Never reflect exception text: it can contain DB paths, private values,
        # or engine internals.  Detailed diagnostics remain on the controller side.
        _emit(
            _error_response(
                PlayerError("HEADLESS_PLAYER_FAILED", "Headless player operation failed closed."),
                command,
            )
        )
        return 1
    return 0 if _emit(response) else 2


if __name__ == "__main__":
    raise SystemExit(main())
