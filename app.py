from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from world_engine import WorldEngine
from world_engine.action_contracts import ACTION_CONTRACT_VERSION
from world_engine.action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES
from world_engine.business_setup import (
    new_game_starter_business,
    normalize_starter_business_profile,
)
from world_engine.civilization_defaults import new_game_civilization
from world_engine.origins import OriginProfile
from world_engine.crop_lifecycle import (
    new_game_starter_farm,
    normalize_starter_farm_profile,
)
from world_engine.institution_mission_setup import (
    new_game_institution_favor,
    normalize_institution_favor_profile,
)
from world_engine.item_defaults import new_game_items, normalize_item_profile
from world_engine.living_defaults import (
    LIVING_WORLD_PROFILE_VERSION,
    new_game_demographics,
    new_game_employment,
)
from world_engine.openapi_compat import (
    ensure_object_properties,
    mark_actions_non_consequential,
)
from world_engine.public_projection import (
    attach_turn_directives as _attach_turn_directives,
)
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALIAS_TO_CAPABILITY as _PUBLIC_TURN_ALIAS_TO_CAPABILITY,
)
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALLOWED_CAPABILITIES as _PUBLIC_TURN_ALLOWED_CAPABILITIES,
)
from world_engine.spatial import WESPACE_VERSION
from world_engine.survival_defaults import new_game_survival, normalize_survival_profile
from world_engine.turn_router import PUBLIC_RULES_GENERIC_OPERATIONS
from world_engine_connection_guard import (
    load_json,
    pbem_policy_enabled,
    persistent_data_dir,
)

ROOT = Path(__file__).resolve().parent
PERSISTENT_DATA_DIR = persistent_data_dir()
PERSISTENT_DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(
    os.environ.get("WORLD_ENGINE_DB", PERSISTENT_DATA_DIR / "world_engine.sqlite3")
)
PERSISTENT_CONFIG_PATH = PERSISTENT_DATA_DIR / "launcher_config.json"
engine = WorldEngine(DB_PATH)

app = FastAPI(
    title="World Engine GPT Actions API",
    version="5.7.0",
    description=(
        "Persistent authoritative world/game-state API for the World Engine GPT, including the World Engine Turn Protocol (WETP-1.0), capability routing, a universal entity/relationship graph, knowledge provenance, a bounded context compiler, deterministic tabletop-RPG rules, WORLD/SCENE spatial layers, off-screen simulation, automatic image cues, persistent visual continuity, and a shadow-safe narrative director/dialogue/prose-quality compiler. "
        "ChatGPT normalizes intent and renders prose; this service owns facts, routing, context selection, mutations, narrative contracts, and audit records."
    ),
)

_original_openapi = app.openapi


def _openai_compatible_openapi():
    schema = _original_openapi()
    schema["info"]["x-action-contract-version"] = ACTION_CONTRACT_VERSION
    ensure_object_properties(schema)
    mark_actions_non_consequential(schema)
    return schema


app.openapi = _openai_compatible_openapi

bearer = HTTPBearer(auto_error=False)

ENGINE_VERSION = "5.7.0"
_BOOTSTRAP_LOCK = threading.Lock()


def _pbem_policy_enabled() -> bool:
    """PBEM is a server-owned, explicit opt-in compatibility policy."""

    return pbem_policy_enabled(PERSISTENT_DATA_DIR)


_ENFORCE_PUBLIC_TURN_FIELDS = (
    "protocol_version",
    "campaign_id",
    "turn_id",
    "mode",
    "status",
    "actor_key",
    "completed_intents",
    "failed_intents",
    "authoritative",
    "idempotent_replay",
    "turn_record_status",
    "retry_blocked",
    "public_boundary_enforced",
    "action_boundary",
    "pbem",
    "pbem_policy_current",
)


def _campaign_probe(campaign_id: str) -> dict[str, Any]:
    try:
        c = engine.get_campaign(campaign_id)
        return {
            "revision": int(c.get("revision", 0)),
            "world_time": c.get("world_time"),
        }
    except Exception:
        return {"revision": None, "world_time": None}


def _simulation_signals(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {}
    out: dict[str, Any] = {}
    if isinstance(result.get("simulation"), dict):
        out["simulation"] = result["simulation"]
    for key in (
        "rules_time_update",
        "world_cascade_events",
        "cascade_events",
        "roll",
        "damage",
        "status",
    ):
        if key in result:
            value = result[key]
            if isinstance(value, (str, int, float, bool, type(None), list, dict)):
                out[key] = value
    return out


def _with_receipt(operation: str, campaign_id: str, fn) -> Any:
    before = _campaign_probe(campaign_id)
    started = time.perf_counter()
    result = fn()
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    after = _campaign_probe(campaign_id)
    receipt = {
        "engine_version": ENGINE_VERSION,
        "schema_version": engine.SCHEMA_VERSION,
        "operation": operation,
        "campaign_id": campaign_id,
        "authoritative": True,
        "revision_before": before["revision"],
        "revision_after": after["revision"],
        "revision_delta": (after["revision"] - before["revision"])
        if before["revision"] is not None and after["revision"] is not None
        else None,
        "world_time_before": before["world_time"],
        "world_time_after": after["world_time"],
        "elapsed_ms": elapsed_ms,
        "signals": _simulation_signals(result),
    }
    if isinstance(result, dict):
        out = dict(result)
        out["_engine_receipt"] = receipt
        return out
    return result


def _safe_image_cue(campaign_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        return engine.build_image_cue(campaign_id, **kwargs)
    except (KeyError, ValueError):
        return None


def _reasoning_context(world_context: dict[str, Any] | None) -> dict[str, Any]:
    ctx = world_context or {}
    directors = ctx.get("directors") or {}
    stack = directors.get("stack") if isinstance(directors, dict) else []
    return {
        "director_count": len(stack or []),
        "active_combats": ctx.get("active_combats") or [],
        "quest_counts": {"active": len(ctx.get("active_quests") or [])},
    }


def _turn_task(capability_ids: list[str], mode: str, major_consequence: bool) -> str:
    if mode == "capabilities":
        return "campaign_setup"
    caps = set(capability_ids)
    if "author.content" in caps:
        return "world_generation"
    if (
        caps & {"faction.adjust", "quest.update", "knowledge.transfer"}
        or major_consequence
    ):
        return "major_plot"
    if caps & {"combat.start", "combat.next", "combat.end", "rules.attack"}:
        return "combat"
    if "npc.dialogue.context" in caps:
        return "dialogue"
    if "actor.move" in caps:
        return "movement"
    if len(caps) >= 4:
        return "multi_system"
    return "routine"


def _infer_turn_image_cue(
    req: "ResolveTurnRequest", result: dict[str, Any]
) -> tuple[dict[str, Any] | None, str | None]:
    trigger = req.image_trigger_type
    location = req.location_id
    combat_id = None
    if not trigger:
        for intent in req.intents:
            cap = (intent.capability or "").strip().lower()
            kind = (intent.type or "").strip().lower()
            p = intent.parameters
            if cap == "actor.move" or kind in {"move", "travel"}:
                trigger = "new_location"
                location = p.get("location") or p.get("destination") or location
            elif cap == "combat.start" or kind == "combat_start":
                trigger = "battle_start"
                location = p.get("location") or location
                combat_id = p.get("combat_id")
    if not trigger:
        return None, None
    scene_key = (
        f"turn:{result.get('turn_id', 'unknown')}:{trigger}:{req.decision_phase}"
    )
    cue = _safe_image_cue(
        req.campaign_id,
        trigger_type=trigger,
        location_id=location,
        combat_id=combat_id,
        scene_key=scene_key,
        summary=req.image_summary or req.player_text or None,
        choice_options=req.choice_options,
        decision_phase=req.decision_phase,
    )
    return cue, trigger


def require_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> None:
    configured = os.environ.get("WORLD_ENGINE_API_KEY", "").strip()
    if not configured:
        configured = str(load_json(PERSISTENT_CONFIG_PATH).get("api_key") or "").strip()
    insecure = {
        "change-me",
        "changeme",
        "change-me-before-public-use",
        "replace-with-a-long-random-secret",
    }
    if len(configured) < 24 or configured.lower() in insecure:
        raise HTTPException(
            status_code=503,
            detail="WORLD_ENGINE_API_KEY is missing or insecure; protected API is disabled",
        )
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not secrets.compare_digest(credentials.credentials, configured)
    ):
        raise HTTPException(status_code=401, detail="Invalid World Engine API key")


def require_operator_key(
    x_world_engine_operator_key: str | None = Header(default=None),
) -> None:
    """Authenticate trusted setup/direct-mutation routes separately from GPT Actions."""
    configured = os.environ.get("WORLD_ENGINE_ADMIN_KEY", "").strip()
    if not configured:
        configured = str(
            load_json(PERSISTENT_CONFIG_PATH).get("admin_key") or ""
        ).strip()
    insecure = {
        "change-me",
        "changeme",
        "change-me-before-public-use",
        "replace-with-a-long-random-secret",
    }
    if len(configured) < 24 or configured.lower() in insecure:
        raise HTTPException(
            status_code=503,
            detail="WORLD_ENGINE_ADMIN_KEY is missing or insecure; trusted direct mutation API is disabled",
        )
    if not x_world_engine_operator_key or not secrets.compare_digest(
        x_world_engine_operator_key, configured
    ):
        raise HTTPException(status_code=401, detail="Invalid World Engine operator key")


class CampaignRequest(BaseModel):
    campaign_id: str = "default"
    name: str = "World Engine Campaign"
    world_time: str | None = None


class CharacterRequest(BaseModel):
    campaign_id: str = "default"
    character_id: str
    name: str
    level: int = Field(default=1, ge=1, le=20)
    hp: int = Field(default=1, ge=0)
    max_hp: int = Field(default=1, ge=1)
    ac: int = Field(default=10, ge=1, le=40)
    location: str = "unknown"
    abilities: dict[str, int] = Field(
        default_factory=dict, description="Ability modifiers, e.g. {str:3,dex:2}"
    )
    proficiency_bonus: int = 2
    conditions: list[str] = Field(default_factory=list)
    resources: dict[str, Any] = Field(default_factory=dict)
    inventory: list[Any] = Field(default_factory=list)
    notes: dict[str, Any] = Field(default_factory=dict)


class NpcRequest(BaseModel):
    campaign_id: str = "default"
    npc_id: str
    name: str
    hp: int = Field(default=1, ge=0)
    max_hp: int = Field(default=1, ge=1)
    ac: int = Field(default=10, ge=1, le=40)
    location: str = "unknown"
    faction_id: str | None = None
    attitude: int = Field(default=0, ge=-10, le=10)
    stats: dict[str, Any] = Field(default_factory=dict)
    conditions: list[str] = Field(default_factory=list)
    beliefs: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    routine: dict[str, Any] = Field(default_factory=dict)
    memory: list[Any] = Field(default_factory=list)
    importance: Literal["minor", "supporting", "major"] = "minor"


class FactionRequest(BaseModel):
    campaign_id: str = "default"
    faction_id: str
    name: str
    region: str = "unknown"
    reputation: int = Field(default=0, ge=-10, le=10)
    reserve_score: int = 0
    goals: list[str] = Field(default_factory=list)
    state: dict[str, Any] = Field(default_factory=dict)
    leader_id: str | None = None


class LocationRequest(BaseModel):
    campaign_id: str = "default"
    location_id: str
    name: str
    region: str = "unknown"
    description: str = ""
    x: float | None = None
    y: float | None = None
    realm_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    state: dict[str, Any] = Field(default_factory=dict)


class HpRequest(BaseModel):
    campaign_id: str = "default"
    kind: Literal["character", "npc"]
    actor_id: str
    delta: int
    reason: str


class MoveRequest(BaseModel):
    campaign_id: str = "default"
    kind: Literal["character", "npc"]
    actor_id: str
    location: str
    reason: str = "moved"


class NpcStateRequest(BaseModel):
    campaign_id: str = "default"
    npc_id: str
    attitude_delta: int = 0
    add_beliefs: list[str] = Field(default_factory=list)
    remove_beliefs: list[str] = Field(default_factory=list)
    add_goals: list[str] = Field(default_factory=list)
    remove_goals: list[str] = Field(default_factory=list)
    add_memory: list[Any] = Field(default_factory=list)
    reason: str = "NPC state changed"


class FactionAdjustRequest(BaseModel):
    campaign_id: str = "default"
    faction_id: str
    reputation_delta: int = 0
    reserve_delta: int = 0
    state_patch: dict[str, Any] = Field(default_factory=dict)
    add_goals: list[str] = Field(default_factory=list)
    remove_goals: list[str] = Field(default_factory=list)
    reason: str = "faction state changed"


class WorldStateRequest(BaseModel):
    campaign_id: str = "default"
    scope_type: str
    scope_id: str
    state_key: str
    value: Any
    reason: str = "world state changed"


class CheckRequest(BaseModel):
    campaign_id: str = "default"
    modifier: int = Field(ge=-30, le=30)
    dc: int = Field(ge=1, le=100)
    mode: Literal["normal", "advantage", "disadvantage"] = "normal"


class AttackRequest(BaseModel):
    campaign_id: str = "default"
    attacker_kind: Literal["character", "npc"]
    attacker_id: str
    target_kind: Literal["character", "npc"]
    target_id: str
    attack_bonus: int = Field(ge=-30, le=30)
    damage_expression: str = Field(description="Dice expression such as 1d8+3")
    mode: Literal["normal", "advantage", "disadvantage"] = "normal"
    attack_name: str = "attack"
    combat_id: str | None = None
    range_cells: float | None = Field(default=None, ge=0)
    ignore_cover: bool = False
    damage_type: str = Field(
        default="untyped",
        description="Structured damage type for resistance, immunity, vulnerability, and ledger output.",
    )


class RulesKernelRequest(BaseModel):
    campaign_id: str = "default"
    operation: Literal[
        "resolve_activity",
        "move",
        "rest",
        "death_save",
        "list_effects",
        "end_effect",
        "get_actor_rules",
    ]
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Operation-specific deterministic rules-kernel payload.",
    )


class RulesKernelAdminRequest(BaseModel):
    campaign_id: str = "default"
    operation: Literal[
        "configure",
        "set_actor_profile",
        "define_object",
        "define_activity",
        "grant_object",
        "set_resource",
        "define_reaction",
        "resolve_activity",
        "move",
        "rest",
        "death_save",
        "list_effects",
        "end_effect",
        "get_actor_rules",
        "define_advancement",
        "apply_advancement",
    ]
    payload: dict[str, Any] = Field(
        default_factory=dict, description="Trusted operator rules-kernel payload."
    )


class ConditionRequest(BaseModel):
    campaign_id: str = "default"
    kind: Literal["character", "npc"]
    actor_id: str
    condition: str
    active: bool
    reason: str = "condition changed"


class ResourceRequest(BaseModel):
    campaign_id: str = "default"
    character_id: str
    resource_delta: dict[str, int] = Field(default_factory=dict)
    add_inventory: list[Any] = Field(default_factory=list)
    remove_inventory_indexes: list[int] = Field(default_factory=list)
    reason: str = "resources updated"


class RelationshipRequest(BaseModel):
    campaign_id: str = "default"
    source_id: str
    target_id: str
    trust_delta: int = 0
    fear_delta: int = 0
    respect_delta: int = 0
    affection_delta: int = 0
    reason: str = "relationship changed"


class QuestRequest(BaseModel):
    campaign_id: str = "default"
    quest_id: str
    title: str
    status: Literal["inactive", "active", "completed", "failed", "abandoned"] = "active"
    owner_id: str | None = None
    region: str | None = None
    objectives: list[Any] = Field(default_factory=list)
    state: dict[str, Any] = Field(default_factory=dict)
    reason: str = "quest updated"


class CombatStartRequest(BaseModel):
    campaign_id: str = "default"
    combat_id: str
    location: str = "unknown"
    participants: list[dict[str, str]] = Field(
        description="Each participant: {kind:'character'|'npc', id:'...'}"
    )
    grid_width: int = Field(default=20, ge=5, le=100)
    grid_height: int = Field(default=20, ge=5, le=100)
    positions: list[dict[str, Any]] = Field(default_factory=list)
    terrain: list[dict[str, Any]] = Field(default_factory=list)
    scene_id: str | None = None


class CombatTurnRequest(BaseModel):
    campaign_id: str = "default"
    combat_id: str


class CombatEndRequest(CombatTurnRequest):
    reason: str = "combat ended"


class AdvanceWorldRequest(BaseModel):
    campaign_id: str = "default"
    minutes: int = Field(ge=0, le=525600)
    reason: str = "elapsed time"
    weather: str | None = None
    simulate: bool = Field(
        default=True,
        description="Execute configured off-screen world simulation while time advances.",
    )
    season: str | None = Field(
        default=None,
        description="Optional season override for resource growth; defaults to campaign setting or summer.",
    )


class SimulationConfigRequest(BaseModel):
    campaign_id: str = "default"
    kind: Literal[
        "seed",
        "rule",
        "resource",
        "need",
        "action",
        "reaction",
        "link",
        "combat_position",
        "combat_terrain",
        "item",
        "inventory",
        "lifecycle",
        "drama",
        "scene",
        "scene_entity",
        "scene_feature",
        "director",
        "ownership",
        "status",
        "npc_life",
        "world_system",
        "spatial3d",
    ]
    object_id: str | None = Field(
        default=None,
        description="Rule/resource/action/reaction identifier, depending on kind.",
    )
    npc_id: str | None = None
    archetype: (
        Literal["drift", "schedule", "stock", "chance", "spread", "decide"] | None
    ) = None
    cadence: Literal["hour", "day", "week"] = "day"
    target: str = ""
    location_id: str | None = None
    item_id: str | None = None
    need: str | None = None
    value: float | None = None
    baseline: float = 50
    drift_per_day: float = 0
    qty: float = 0
    qty_max: float = 10
    regen_per_day: float = 0.5
    seed: int | None = None
    trigger_event_type: str | None = None
    priority: int = 100
    enabled: bool = True
    base_utility: float = 0
    params: dict[str, Any] = Field(default_factory=dict)
    season_mult: dict[str, float] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    considerations: list[dict[str, Any]] = Field(default_factory=list)
    effects: list[dict[str, Any]] = Field(default_factory=list)
    curve: Literal["linear", "quadratic", "urgent", "threshold"] = "quadratic"
    requirements: dict[str, Any] = Field(default_factory=dict)
    cost_hours: float = Field(default=8, ge=0)
    tags: list[str] = Field(default_factory=list)
    selector: dict[str, Any] = Field(default_factory=dict)
    probability: float = Field(default=1.0, ge=0, le=1)
    repeat_policy: Literal["once_per_cascade", "count_limited"] = "once_per_cascade"
    repeat_limit: int = Field(default=1, ge=1)
    from_id: str | None = None
    to_id: str | None = None
    travel_hours: float | None = Field(default=None, ge=0)
    road_quality: str = "road"
    bidirectional: bool = True
    combat_id: str | None = None
    actor_kind: Literal["character", "npc"] | None = None
    actor_id: str | None = None
    x: int | None = None
    y: int | None = None
    cover: Literal["none", "half", "three_quarters", "total"] = "none"
    terrain_kind: str = "open"
    blocks_los: bool = False
    difficult: bool = False
    hazard: dict[str, Any] = Field(default_factory=dict)
    name: str | None = None
    base_price: float = Field(default=0, ge=0)
    effect_dice: str | None = None
    owner_kind: Literal["character", "npc", "faction", "location"] | None = None
    owner_id: str | None = None
    birth_year: int | None = None
    parents: list[str] = Field(default_factory=list)
    spouse_id: str | None = None
    fertility: dict[str, Any] = Field(default_factory=dict)
    heir_id: str | None = None
    mortality: dict[str, Any] = Field(default_factory=dict)
    alive: bool = True
    scene_id: str | None = None
    scene_type: Literal[
        "social", "exploration", "travel", "ritual", "combat", "other"
    ] = "exploration"
    radius_m: float = Field(default=30, ge=1, le=5000)
    feature_id: str | None = None
    z: float = 0
    zone: str = "center"
    stance: str = "neutral"
    persistent: bool = False
    director_kind: Literal["civic", "realm", "faction", "divine", "power"] = "civic"
    scope_type: Literal["location", "region", "realm", "scene", "global"] = "location"
    scope_id: str | None = None
    source_kind: (
        Literal["npc", "faction", "faction_leader", "deity", "power"] | None
    ) = None
    source_id: str | None = None
    authority: float = Field(default=1.0, ge=0, le=1)
    weights: dict[str, float] = Field(default_factory=dict)
    policies: dict[str, Any] = Field(default_factory=dict)
    asset_kind: str | None = None
    asset_id: str | None = None
    status: Literal["alive", "dead", "missing"] = "alive"
    low_hp_threshold: float = Field(default=0.35, ge=0, le=1)
    hardship_window_hours: float = Field(default=72, ge=0)
    calm_boost: float = Field(default=1.5, ge=0)
    hardship_suppression: float = Field(default=0.45, ge=0)
    relief_boost: float = Field(default=1.5, ge=0)


class AuthoringRequest(BaseModel):
    campaign_id: str = "default"
    action: Literal[
        "stage",
        "validate",
        "dry_run",
        "promote",
        "materialization_brief",
        "digest",
        "lock",
        "list_gaps",
        "log_gap",
        "resolve_gap",
    ]
    batch_id: str | None = None
    mode: Literal["bootstrap", "lazy", "reactive", "revision"] = "bootstrap"
    payload: dict[str, Any] = Field(default_factory=dict)
    days: int = Field(default=365, ge=1, le=18250)
    location_id: str | None = None
    object_kind: str | None = None
    object_id: str | None = None
    reason: str = "player touched"
    gap_key: str | None = None
    gap_kind: str | None = None
    summary: str | None = None
    scope_id: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    status: Literal["resolved", "suppressed"] = "resolved"
    limit: int = Field(default=20, ge=1, le=100)


class ActionErrorDetail(BaseModel):
    code: str
    stage: Literal[
        "schema",
        "availability",
        "authorization",
        "feasibility",
        "revision",
        "dependency",
    ]
    retryable: bool
    recovery: dict[str, str]
    field: str | None = None
    intent_id: str | None = None


class ActionErrorResponse(BaseModel):
    # Existing envelope/auth failures and FastAPI request validation remain
    # representable alongside typed canonical-action errors.
    detail: ActionErrorDetail | list[dict[str, Any]] | str


class TurnIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_id: str | None = Field(
        default=None,
        description="Stable identifier within this turn; defaults to intent_1, intent_2, etc.",
    )
    type: str | None = Field(
        default=None,
        description=(
            "Use only an alias returned by the current mode=capabilities contract. "
            "An internal or historical alias does not grant public authority. Do not invent scene, "
            "inspect, narrative, or setup aliases; opening or refreshing a scene "
            "uses the lifecycle next_request or an advertised execute options action."
        ),
    )
    capability: str | None = Field(
        default=None,
        description=(
            "Exact capability ID advertised by mode=capabilities; it takes precedence "
            "over type. Never infer or invent a capability ID."
        ),
    )
    estimated_minutes: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        le=MAX_PLAYER_TIME_ADVANCE_MINUTES,
        description="Optional player estimate in minutes. Omit to use the server baseline; capability-specific time bounds still apply.",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Canonical action parameters: obtain this capability's executable input_schema from mode=capabilities. Follow its required fields, types, ranges and conditional requirements exactly; do not supply unadvertised fields or caller-owned mechanics.",
    )
    depends_on: list[str] = Field(default_factory=list)
    requires_success_of: list[str] = Field(
        default_factory=list,
        description="Intent IDs that must expose explicit success=true before this intent may execute.",
    )
    optional: bool = False


class CampaignBootstrapConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_count: int = Field(default=6, ge=3, le=20)
    faction_count: int = Field(default=3, ge=2, le=4)
    npcs_per_faction: int = Field(default=2, ge=1, le=3)
    resource_count: int = Field(default=6, ge=1, le=10)
    quest_count: int = Field(default=2, ge=1, le=4)


class CampaignSettingEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, min_length=1, max_length=1000)


class CampaignSettingBrief(BaseModel):
    """Creative setting content; generated IDs and mechanics remain server-owned."""

    model_config = ConfigDict(extra="forbid")

    locations: list[CampaignSettingEntry] = Field(default_factory=list, max_length=20)
    factions: list[CampaignSettingEntry] = Field(default_factory=list, max_length=4)
    npcs: list[CampaignSettingEntry] = Field(default_factory=list, max_length=12)


_SPATIAL_TERRAIN_CLIMATES = {
    "forest": "temperate",
    "plains": "temperate",
    "coast": "coastal",
    "highlands": "alpine",
    "wetlands": "coastal",
    "desert": "arid",
    "tundra": "arctic",
}


class CampaignSpatialBrief(BaseModel):
    """Typed spatial intent; Mapwright still owns generated physical geometry."""

    model_config = ConfigDict(extra="forbid")

    starting_terrain: Literal[
        "forest", "plains", "coast", "highlands", "wetlands", "desert", "tundra"
    ] = Field(
        description="Required terrain at the first (starting) location.",
    )
    starting_climate: Literal["temperate", "coastal", "alpine", "arid", "arctic"] = (
        Field(
            description="Required climate at the first (starting) location.",
        )
    )
    relationship_scale: Literal["nearby", "regional"] = Field(
        description=(
            "Use nearby for a compact local frontier whose generated locations and "
            "terrain routes are only a few miles apart; regional preserves the normal "
            "regional atlas scale."
        ),
    )

    @model_validator(mode="after")
    def validate_terrain_climate(self):
        expected = _SPATIAL_TERRAIN_CLIMATES[self.starting_terrain]
        if self.starting_climate != expected:
            raise ValueError(
                f"starting_climate must be {expected} for "
                f"starting_terrain={self.starting_terrain}"
            )
        return self


class CampaignBootstrapRequest(BaseModel):
    """Closed creative brief for first-time, validated world generation."""

    creature_profile: dict[str, Any] | None = Field(
        default=None, description="Play a creature. Supply a preset species or explicit anatomy, manipulators, terrain and diet.")
    wild_creature_profile: dict[str, Any] | None = Field(
        default=None, description="Observe independent wild individuals with this profile as a human player.")
    model_config = ConfigDict(extra="forbid")

    seed: str = Field(default="my-world", min_length=1, max_length=256)
    namespace: str = Field(default="bootstrap", pattern=r"^[a-z][a-z0-9_]{0,39}$")
    title: str | None = Field(default=None, min_length=1, max_length=120)
    premise: str | None = Field(default=None, min_length=1, max_length=2000)
    tone: str | None = Field(default=None, min_length=1, max_length=120)
    magic: str | None = Field(default=None, min_length=1, max_length=120)
    player_name: str | None = Field(default=None, min_length=1, max_length=120)
    player_concept: str | None = Field(default=None, min_length=1, max_length=500)
    origin: OriginProfile | None = None
    player_ancestry: str | None = Field(
        default=None,
        min_length=1,
        max_length=120,
        description=(
            "Setting-authentic ancestry/species identity for the starting character. "
            "It is persisted as authoritative character identity, but grants no rules "
            "effects unless installed mechanics explicitly reference it."
        ),
    )
    spatial_mode: Literal["original", "custom", "canonical"] = Field(
        default="original",
        description=(
            "Generate playable geography for any original or named fan-fiction setting, "
            "without a geography pack. All values use generated campaign geography; "
            "canonical is retained as a compatibility spelling, not certified map fidelity."
        ),
    )
    setting: CampaignSettingBrief | None = Field(
        default=None,
        description=(
            "Optional ChatGPT-authored setting locations, factions and NPCs, applied in "
            "generated order. The first location is the starting location. Supply at most "
            "config.location_count locations, config.faction_count factions and "
            "config.faction_count * config.npcs_per_faction NPCs. Unspecified entries "
            "are generated. No research, license declaration or geography pack is required."
        ),
    )
    spatial_brief: CampaignSpatialBrief | None = Field(
        default=None,
        description=(
            "Optional explicit starting terrain, compatible climate, and distance "
            "relationship scale. This is authoritative typed input; premise and setting "
            "prose are never mined for spatial facts."
        ),
    )
    config: CampaignBootstrapConfig = Field(default_factory=CampaignBootstrapConfig)
    enable_autonomous_items: bool = Field(
        default=True,
        description="Enable the explicit humanoid item policy for this new world: NPC needs and supply management on the world clock. Never automates the player or retrofits an existing save.",
    )
    enable_survival: bool = Field(
        default=True,
        description="Enable the bounded player hunger, thirst, fatigue and weather-exposure profile for the generated starting character. This is separate from NPC autonomous item management and never changes an existing save.",
    )
    enable_wildlife_stock: bool = Field(
        default=False, description="Add a finite, regenerating wild game resource to the starting region.",
    )
    enable_starter_farm: bool = Field(
        default=False,
        description="Add one character-owned starter crop plot to this new world. Seed and water remain finite market goods; no player inventory is granted and existing saves are never retrofitted.",
    )
    enable_institution_favor: bool = Field(
        default=False,
        description="Add one funded local institution favor to this new world. The accepting character must perform the real objective action; existing saves are never retrofitted.",
    )
    enable_starter_business_offer: bool = Field(
        default=False,
        description="Add a separate inactive local producer offered for purchase in this new world. Purchase costs existing money, transfers only that producer, and grants no stock or extra player funds. Existing saves and essential local production remain unchanged.",
    )

    @model_validator(mode="after")
    def validate_setting_counts(self):
        from world_engine.creature_setup import requested_start
        requested_start(self)
        if self.setting is not None:
            limits = {
                "locations": self.config.location_count,
                "factions": self.config.faction_count,
                "npcs": self.config.faction_count * self.config.npcs_per_faction,
            }
            for field, limit in limits.items():
                if len(getattr(self.setting, field)) > limit:
                    raise ValueError(
                        f"setting.{field} exceeds configured count {limit}; increase config or supply fewer entries"
                    )
        return self


class ResolveTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(default="default", pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    actor_kind: Literal["character"] | None = None
    actor_id: str | None = None
    player_text: str = Field(default="", max_length=20000)
    intents: list[TurnIntentRequest] = Field(default_factory=list, max_length=20)
    expected_revision: int | None = Field(default=None, ge=0)
    expected_catalog_hash: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        description="Copy catalog_hash from the current capabilities response. A changed contract rejects execution before gameplay mutation; refresh capabilities and rebuild the request.",
    )
    capability_ids: list[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,99}$")]
    ] | None = Field(
        default=None, min_length=1, max_length=16,
        description="For mode=capabilities only: request complete schemas for these exact advertised capability IDs. Omit for the full catalog or a schema-free index when the complete response is too large. catalog_hash always identifies the complete current contract.",
    )
    idempotency_key: str | None = None
    mode: Literal[
        "execute",
        "plan",
        "context_only",
        "capabilities",
        "campaigns",
        "new_game",
        "resume",
        "bootstrap",
    ] = Field(
        default="execute",
        description=(
            "Use campaigns/new_game/resume/bootstrap for the save lifecycle. After "
            "a ready resume or bootstrap, send its returned next_request exactly. "
            "For player-safe discovery use execute with an advertised discovery or "
            "options action. Narrative enforce rejects raw context_only/plan; "
            "never invent a scene-opening capability or disable enforcement."
        ),
    )
    save_slot_id: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_.:-]{1,100}$",
        description="For mode=bootstrap: the engine-returned empty slot is required. For mode=resume, omit to use the active save.",
    )
    save_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="For mode=new_game only: the player-facing name of the new save.",
    )
    max_context_chars: int = Field(default=14000, ge=2000, le=60000)
    include_archive: bool = False
    continue_on_error: bool = False
    retry_failed: bool = False
    location_id: str | None = None
    image_trigger_type: (
        Literal[
            "scene_start",
            "battle_start",
            "new_location",
            "event_choice",
            "character_reference",
            "npc_reference",
        ]
        | None
    ) = None
    image_summary: str | None = None
    choice_options: list[str] = Field(default_factory=list)
    decision_phase: Literal["before", "after"] = "before"
    major_consequence: bool = False
    narrative_mode_override: Literal["off", "shadow", "compare", "enforce"] | None = (
        None
    )
    narrative_hint: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional presentation-only inputs such as scene_function, speaker_id, speech_act, facts_to_reveal, information_to_withhold, subtext, and mechanically_supported_player_effects. These cannot overwrite authoritative state.",
    )

    campaign_setup: CampaignBootstrapRequest | None = Field(
        default=None,
        description="For mode=bootstrap only: a bounded creative brief used to generate, validate, dry-run, and atomically promote the first playable world and character.",
    )


class EventRequest(BaseModel):
    campaign_id: str = "default"
    event_type: str
    summary: str
    region: str | None = None
    actor_id: str | None = None
    target_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class VisualPreferencesRequest(BaseModel):
    campaign_id: str = "default"
    auto_images: bool = True
    scene_start: bool = True
    battle_start: bool = True
    new_location: bool = True
    event_choice: bool = True
    character_reference: bool = True
    major_npc_reference: bool = True
    art_style: str = "cinematic setting-authentic illustration"
    additional_instructions: str = "Show the current scene clearly, with readable composition, setting-authentic environmental detail, and strong environmental storytelling."
    negative_instructions: str = "UI overlays, text blocks, watermarks, or anachronistic elements not established by the World Bible."


class ImageCueRequest(BaseModel):
    campaign_id: str = "default"
    trigger_type: (
        Literal[
            "scene_start",
            "battle_start",
            "new_location",
            "event_choice",
            "character_reference",
            "npc_reference",
        ]
        | None
    ) = None
    location_id: str | None = None
    combat_id: str | None = None
    scene_key: str | None = None
    summary: str | None = None
    choice_options: list[str] = Field(default_factory=list)
    aspect_ratio: str | None = None
    force: bool = False
    decision_phase: Literal["before", "after"] = "before"
    entity_kind: Literal["character", "npc"] | None = None
    entity_id: str | None = None
    recover_current: bool = False

    @model_validator(mode="after")
    def _recovery_is_a_closed_selector(self):
        if self.recover_current:
            extras = self.model_fields_set - {"campaign_id", "recover_current"}
            if extras:
                raise ValueError("recover_current cannot be combined with cue inputs")
        elif self.trigger_type is None:
            raise ValueError("trigger_type is required unless recover_current is true")
        return self


class VisualProfileRequest(BaseModel):
    campaign_id: str = "default"
    entity_kind: Literal["character", "npc"]
    entity_id: str
    profile: dict[str, Any] = Field(
        default_factory=dict,
        description="Persistent visual descriptors used only as scene-image continuity inputs; this does not trigger a portrait.",
    )
    merge: bool = True


class VisualStateRequest(BaseModel):
    campaign_id: str = "default"
    scope_type: Literal["location", "scene", "combat"]
    scope_id: str
    state: dict[str, Any] = Field(
        default_factory=dict,
        description="Persistent visual continuity descriptors for a location, scene, or combat.",
    )
    merge: bool = True


class ImageRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = "default"
    trigger_type: Literal[
        "scene_start",
        "battle_start",
        "new_location",
        "event_choice",
        "character_reference",
        "npc_reference",
    ]
    scene_key: str
    title: str
    prompt: str
    aspect_ratio: str = "4:3"
    location_id: str | None = None
    combat_id: str | None = None
    image_ref: str | None = None
    cue_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Optional server-issued pending cue identifier; copy it unchanged when present.",
    )
    cue_token: str = Field(
        min_length=64,
        max_length=64,
        description="Opaque integrity token returned by buildImageCue; copy it unchanged.",
    )
    observed_title: str = Field(
        min_length=1,
        max_length=240,
        description="The title visibly returned by native ChatGPT image generation.",
    )
    observed_description: str | None = Field(
        default=None,
        max_length=1200,
        description="Optional visible description returned with the native generated image.",
    )
    status: str = Field(
        default="generated",
        max_length=40,
        description=(
            "Generation lifecycle. Completed records require a server-issued cue token and a matching "
            "native result title/description; World Engine still does not receive or certify image pixels."
        ),
    )
    visual_context: dict[str, Any] = Field(default_factory=dict)
    entity_kind: Literal["character", "npc"] | None = None
    entity_id: str | None = None
    set_as_primary_reference: bool = False


_IMAGE_CUE_TOKEN_FIELDS = (
    "campaign_id",
    "trigger_type",
    "scene_key",
    "title",
    "prompt",
    "aspect_ratio",
    "location_id",
    "combat_id",
    "visual_context",
    "entity_kind",
    "entity_id",
    "set_as_primary_reference",
)


def _image_cue_token(source: dict[str, Any], *, actor_id: str | None = None) -> str:
    """Bind a record request to the exact server-issued visual cue and actor."""

    configured = os.environ.get("WORLD_ENGINE_API_KEY", "").strip()
    if not configured:
        configured = str(load_json(PERSISTENT_CONFIG_PATH).get("api_key") or "").strip()
    if len(configured) < 24:
        raise HTTPException(
            status_code=503,
            detail="WORLD_ENGINE_API_KEY is missing or insecure; image recording is disabled",
        )
    canonical = {
        field: (
            bool(source.get(field))
            if field == "set_as_primary_reference"
            else source.get(field)
        )
        for field in _IMAGE_CUE_TOKEN_FIELDS
    }
    if actor_id is not None:
        canonical["issued_actor_id"] = actor_id
    encoded = json.dumps(
        canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hmac.new(configured.encode("utf-8"), encoded, hashlib.sha256).hexdigest()


def _normalized_subject_text(value: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", value.casefold()).split())


def _validate_observed_image_subject(req: ImageRecordRequest) -> None:
    """Reject an unrelated native image before it becomes campaign continuity."""

    from world_engine.action_errors import ActionContractError

    expected = ""
    if (
        req.trigger_type in {"character_reference", "npc_reference"}
        and req.entity_kind
        and req.entity_id
    ):
        expected = str(
            engine.get_actor(req.campaign_id, req.entity_kind, req.entity_id).get(
                "name"
            )
            or ""
        )
    elif req.location_id:
        expected = str(
            engine.get_location(req.campaign_id, req.location_id).get("name") or ""
        )
    elif req.combat_id:
        combat = engine.get_combat(req.campaign_id, req.combat_id)
        location_id = combat.get("location")
        if location_id:
            expected = str(
                engine.get_location(req.campaign_id, location_id).get("name") or ""
            )
    if not expected:
        expected = str(req.title).split("—", 1)[0].strip()

    observed = _normalized_subject_text(
        f"{req.observed_title} {req.observed_description or ''}"
    )
    anchor = _normalized_subject_text(expected)
    if not anchor or anchor not in observed:
        raise ActionContractError(
            "IMAGE_OBSERVED_SUBJECT_MISMATCH",
            stage="availability",
            field="observed_title",
        )


class PublishPresentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(default="default", min_length=1, max_length=100)
    presentation_id: str = Field(min_length=1, max_length=128)
    packet_id: str = Field(min_length=1, max_length=160)
    turn_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0)
    narration: str = Field(min_length=1, max_length=24000)
    choices: list[Annotated[str, StringConstraints(min_length=1, max_length=500)]] = (
        Field(default_factory=list, max_length=12)
    )
    image_generation_id: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Optional already-recorded image generation for this accepted turn. "
            "This stores provenance only; it does not provide image pixels or a render URL."
        ),
    )


def _public_error_code(_: Exception, fallback: str) -> str:
    """Return an endpoint-owned code; exception values are never public data."""
    return fallback


@app.exception_handler(KeyError)
async def key_error_handler(_, exc: KeyError):
    return JSONResponse(
        status_code=404,
        content={"detail": _public_error_code(exc, "RESOURCE_NOT_FOUND")},
    )


@app.exception_handler(ValueError)
async def value_error_handler(_, exc: ValueError):
    from world_engine.action_errors import ActionContractError

    if isinstance(exc, ActionContractError):
        return JSONResponse(
            status_code=409 if exc.stage == "revision" else 422,
            content={"detail": exc.public_detail()},
        )
    return JSONResponse(
        status_code=422, content={"detail": _public_error_code(exc, "REQUEST_REJECTED")}
    )


@app.get("/health", include_in_schema=False)
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "world-engine"}


@app.get("/action-schema.json", include_in_schema=False)
def public_action_schema(request: Request) -> JSONResponse:
    """Return the current GPT Action contract with an importable server URL."""

    endpoint = load_json(PERSISTENT_DATA_DIR / "permanent_endpoint.json")
    public_url = str(endpoint.get("public_url") or "").strip().rstrip("/")
    if not public_url.startswith("https://"):
        public_url = str(request.base_url).rstrip("/")
    schema = json.loads(json.dumps(app.openapi()))
    schema["servers"] = [{"url": public_url}]
    fingerprint_source = json.loads(json.dumps(schema))
    fingerprint_source.pop("x-world-engine-action-schema-sha256", None)
    schema["x-world-engine-action-schema-sha256"] = hashlib.sha256(
        json.dumps(
            fingerprint_source,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    return JSONResponse(schema)


@app.post(
    "/api/campaign",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def ensure_campaign(req: CampaignRequest) -> dict[str, Any]:
    """Create a campaign if absent and return its authoritative clock, weather and revision."""
    return _with_receipt(
        "ensureCampaign",
        req.campaign_id,
        lambda: engine.ensure_campaign(req.campaign_id, req.name, req.world_time),
    )


@app.get("/api/context", include_in_schema=False, dependencies=[Depends(require_key)])
def get_context(
    campaign_id: str = Query(default="default"),
    location: str | None = Query(default=None),
    event_limit: int = Query(default=12, ge=1, le=50),
    destination: str | None = Query(
        default=None,
        description="Optional destination; returns authoritative shortest route/travel time when the world graph is configured.",
    ),
    entity_limit: int = Query(
        default=40,
        ge=1,
        le=40,
        description="Maximum living characters+NPCs returned; truncation is reported.",
    ),
) -> dict[str, Any]:
    """Read authoritative scene/world context, including graph neighbors/LOD and optional route."""
    result = _with_receipt(
        "getWorldContext",
        campaign_id,
        lambda: engine.get_world_context(
            campaign_id, location, event_limit, destination, entity_limit
        ),
    )
    active_scene = result.get("active_scene") if isinstance(result, dict) else None
    cue = None
    trigger_type = None
    scene_location = (
        (active_scene or {}).get("location_id")
        if isinstance(active_scene, dict)
        else None
    )
    location_id = location or scene_location
    if (
        isinstance(active_scene, dict)
        and active_scene.get("id")
        and active_scene.get("location_id")
    ):
        trigger_type = "scene_start"
        cue = _safe_image_cue(
            campaign_id,
            trigger_type="scene_start",
            location_id=active_scene["location_id"],
            scene_key=f"scene:{active_scene['id']}",
        )
    elif location_id:
        trigger_type = "new_location"
        cue = _safe_image_cue(
            campaign_id, trigger_type="new_location", location_id=location_id
        )
    if isinstance(result, dict):
        return _attach_turn_directives(
            result,
            cue=cue,
            task="routine",
            trigger_type=trigger_type,
            context=_reasoning_context(result),
        )
    return result


@app.get(
    "/api/entity/{kind}/{entity_id}",
    include_in_schema=False,
    dependencies=[Depends(require_key)],
)
def get_entity(
    kind: Literal[
        "character",
        "npc",
        "faction",
        "location",
        "quest",
        "combat",
        "scene",
        "director",
    ],
    entity_id: str,
    campaign_id: str = "default",
) -> dict[str, Any]:
    """Read one authoritative character, NPC, faction, quest or combat record."""
    if kind == "character":
        return engine.get_character_sheet(campaign_id, entity_id)
    if kind == "npc":
        return engine.get_npc_sheet(campaign_id, entity_id)
    if kind == "faction":
        return engine.get_faction(campaign_id, entity_id)
    if kind == "location":
        return engine.get_location(campaign_id, entity_id)
    if kind == "quest":
        return engine.get_quest(campaign_id, entity_id)
    if kind == "scene":
        scene = engine.get_scene(campaign_id, entity_id)
        if not scene:
            raise KeyError(entity_id)
        return scene
    if kind == "director":
        return engine.get_director(campaign_id, entity_id)
    return engine.get_combat(campaign_id, entity_id)


@app.post(
    "/api/setup/character",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def save_character(req: CharacterRequest) -> dict[str, Any]:
    """Create/update a character. Intended for campaign setup or explicit authoritative edits."""
    return engine.upsert_character(
        req.campaign_id,
        req.character_id,
        req.name,
        level=req.level,
        hp=req.hp,
        max_hp=req.max_hp,
        ac=req.ac,
        location=req.location,
        abilities=req.abilities,
        proficiency_bonus=req.proficiency_bonus,
        conditions=req.conditions,
        resources=req.resources,
        inventory=req.inventory,
        notes=req.notes,
    )


@app.post(
    "/api/setup/npc",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def save_npc(req: NpcRequest) -> dict[str, Any]:
    """Create/update persistent NPC state including beliefs, goals, routine and memory."""
    return engine.upsert_npc(
        req.campaign_id,
        req.npc_id,
        req.name,
        hp=req.hp,
        max_hp=req.max_hp,
        ac=req.ac,
        location=req.location,
        faction_id=req.faction_id,
        attitude=req.attitude,
        stats=req.stats,
        conditions=req.conditions,
        beliefs=req.beliefs,
        goals=req.goals,
        routine=req.routine,
        memory=req.memory,
        importance=req.importance,
    )


@app.post(
    "/api/setup/faction",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def save_faction(req: FactionRequest) -> dict[str, Any]:
    """Create/update a faction's persistent goals, reputation, reserves and custom state."""
    return engine.upsert_faction(
        req.campaign_id,
        req.faction_id,
        req.name,
        region=req.region,
        reputation=req.reputation,
        reserve_score=req.reserve_score,
        goals=req.goals,
        state=req.state,
        leader_id=req.leader_id,
    )


@app.post(
    "/api/setup/location",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def save_location(req: LocationRequest) -> dict[str, Any]:
    """Create/update persistent location description, tags and structured state."""
    return engine.upsert_location(**req.model_dump())


@app.post(
    "/api/gameplay/hp",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def apply_hp(req: HpRequest) -> dict[str, Any]:
    """Apply persistent healing or damage from any source and ledger the reason."""
    return engine.apply_hp_delta(**req.model_dump())


@app.post(
    "/api/gameplay/move",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def move_actor(req: MoveRequest) -> dict[str, Any]:
    """Move a character/NPC to a new persistent location and ledger movement."""
    result = _with_receipt(
        "moveActor", req.campaign_id, lambda: engine.move_actor(**req.model_dump())
    )
    cue = (
        _safe_image_cue(
            req.campaign_id, trigger_type="new_location", location_id=req.location
        )
        if req.kind == "character"
        else None
    )
    return _attach_turn_directives(
        result, cue=cue, task="movement", trigger_type="new_location" if cue else None
    )


@app.post(
    "/api/npc/state",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def update_npc_state(req: NpcStateRequest) -> dict[str, Any]:
    """Apply bounded NPC attitude/belief/goal/memory deltas without overwriting unrelated memory."""
    return engine.update_npc_state(**req.model_dump())


@app.post(
    "/api/faction/adjust",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def adjust_faction(req: FactionAdjustRequest) -> dict[str, Any]:
    """Apply faction reputation/reserve/state/goal deltas without replacing unrelated faction state."""
    return engine.adjust_faction(**req.model_dump())


@app.post(
    "/api/world/state",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def set_world_state(req: WorldStateRequest) -> dict[str, Any]:
    """Persist one module/world variable under a bounded scope/key and ledger the mutation."""
    return engine.set_world_state(**req.model_dump())


@app.post(
    "/api/gameplay/check",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def resolve_check(req: CheckRequest) -> dict[str, Any]:
    """Resolve a bounded 5e-style d20 check. This does not mutate game state by itself."""
    result = _with_receipt(
        "resolveCheck",
        req.campaign_id,
        lambda: engine.resolve_check(
            req.modifier, req.dc, req.mode, campaign_id=req.campaign_id
        ),
    )
    return _attach_turn_directives(result, task="routine_check")


@app.post(
    "/api/gameplay/attack",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def resolve_attack(req: AttackRequest) -> dict[str, Any]:
    """Resolve a baseline 5e-style attack, apply persistent HP damage, and ledger the outcome."""
    result = _with_receipt(
        "resolveAttack",
        req.campaign_id,
        lambda: engine.resolve_attack(**req.model_dump()),
    )
    return _attach_turn_directives(result, task="combat")


@app.post(
    "/api/rules", dependencies=[Depends(require_operator_key)], include_in_schema=False
)
def run_rules_kernel(req: RulesKernelRequest) -> Any:
    """Execute one pre-authored deterministic gameplay operation."""
    result = _with_receipt(
        "runRulesKernel",
        req.campaign_id,
        lambda: engine.rules_dispatch(req.operation, req.campaign_id, req.payload),
    )
    return (
        _attach_turn_directives(result, task="rules")
        if isinstance(result, dict)
        else result
    )


@app.post(
    "/api/rules/admin",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def run_rules_kernel_admin(req: RulesKernelAdminRequest) -> Any:
    """Trusted local/operator route for rules authoring and configuration."""
    result = _with_receipt(
        "runRulesKernelAdmin",
        req.campaign_id,
        lambda: engine.rules_dispatch(req.operation, req.campaign_id, req.payload),
    )
    return (
        _attach_turn_directives(result, task="rules")
        if isinstance(result, dict)
        else result
    )


@app.post(
    "/api/gameplay/condition",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def set_condition(req: ConditionRequest) -> dict[str, Any]:
    """Add/remove a persistent condition on a character or NPC and log the change."""
    return engine.set_condition(**req.model_dump())


@app.post(
    "/api/gameplay/resources",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def update_resources(req: ResourceRequest) -> dict[str, Any]:
    """Mutate persistent character resources/inventory and log the change."""
    return engine.update_character_resources(**req.model_dump())


@app.post(
    "/api/social/relationship",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def adjust_relationship(req: RelationshipRequest) -> dict[str, Any]:
    """Adjust persistent directed trust/fear/respect/affection between two entities."""
    return engine.adjust_relationship(**req.model_dump())


@app.post(
    "/api/quest", dependencies=[Depends(require_operator_key)], include_in_schema=False
)
def save_quest(req: QuestRequest) -> dict[str, Any]:
    """Create/update a persistent quest, objectives and status."""
    return engine.upsert_quest(**req.model_dump())


@app.post(
    "/api/combat/start",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def start_combat(req: CombatStartRequest) -> dict[str, Any]:
    """Start/restart persistent combat and roll/store initiative."""
    result = _with_receipt(
        "startCombat", req.campaign_id, lambda: engine.start_combat(**req.model_dump())
    )
    cue = _safe_image_cue(
        req.campaign_id,
        trigger_type="battle_start",
        location_id=req.location,
        combat_id=req.combat_id,
    )
    return _attach_turn_directives(
        result, cue=cue, task="combat", trigger_type="battle_start"
    )


@app.post(
    "/api/combat/next",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def next_combat(req: CombatTurnRequest) -> dict[str, Any]:
    """Advance to the next persistent initiative turn, incrementing round when required."""
    result = _with_receipt(
        "nextCombatTurn",
        req.campaign_id,
        lambda: engine.next_turn(req.campaign_id, req.combat_id),
    )
    return _attach_turn_directives(result, task="combat")


@app.post(
    "/api/combat/end",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def end_combat(req: CombatEndRequest) -> dict[str, Any]:
    """End persistent combat and record the reason."""
    result = _with_receipt(
        "endCombat",
        req.campaign_id,
        lambda: engine.end_combat(req.campaign_id, req.combat_id, req.reason),
    )
    return _attach_turn_directives(result, task="routine")


@app.post(
    "/api/world/advance",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def advance_world(req: AdvanceWorldRequest) -> dict[str, Any]:
    """Advance authoritative world time and run configured off-screen simulation by default."""
    result = _with_receipt(
        "advanceWorld",
        req.campaign_id,
        lambda: engine.advance_world(**req.model_dump()),
    )
    task = "multi_system" if req.simulate and req.minutes >= 240 else "routine"
    return _attach_turn_directives(result, task=task)


@app.post(
    "/api/sim/configure",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def configure_simulation(req: SimulationConfigRequest) -> dict[str, Any]:
    """Configure one deterministic simulation object: seed, rule, resource stock, NPC need/action, or cascade reaction."""
    d = req.model_dump()
    kind = d.pop("kind")
    campaign_id = d.pop("campaign_id")
    if kind == "npc_life":
        operation = str(req.params.get("operation", ""))
        payload = dict(req.params.get("payload") or {})
        if not operation:
            raise ValueError("params.operation is required for kind=npc_life")
        return engine.npc_life_dispatch(operation, campaign_id, payload)
    if kind in {"world_system", "spatial3d"}:
        operation = str(req.params.get("operation", ""))
        payload = dict(req.params.get("payload") or {})
        if not operation:
            raise ValueError(
                "params.operation is required for world/spatial configuration"
            )
        return engine.world_systems_dispatch(operation, campaign_id, payload)
    if kind == "seed":
        if req.seed is None:
            raise ValueError("seed is required for kind=seed")
        return engine.set_simulation_seed(campaign_id, req.seed)
    if kind == "rule":
        if not req.object_id or not req.archetype:
            raise ValueError("object_id and archetype are required for kind=rule")
        return engine.save_simulation_rule(
            campaign_id,
            req.object_id,
            req.archetype,
            cadence=req.cadence,
            target=req.target,
            params=req.params,
            priority=req.priority,
            enabled=req.enabled,
        )
    if kind == "resource":
        if not req.object_id or not req.location_id or not req.item_id:
            raise ValueError(
                "object_id, location_id and item_id are required for kind=resource"
            )
        return engine.save_resource_node(
            campaign_id,
            req.object_id,
            req.location_id,
            req.item_id,
            qty=req.qty,
            qty_max=req.qty_max,
            regen_per_day=req.regen_per_day,
            season_mult=req.season_mult,
            metadata=req.metadata,
        )
    if kind == "need":
        if not req.npc_id or not req.need or req.value is None:
            raise ValueError("npc_id, need and value are required for kind=need")
        return engine.save_npc_need(
            campaign_id,
            req.npc_id,
            req.need,
            req.value,
            baseline=req.baseline,
            drift_per_day=req.drift_per_day,
            curve=req.curve,
        )
    if kind == "action":
        if not req.npc_id or not req.object_id:
            raise ValueError("npc_id and object_id are required for kind=action")
        return engine.save_npc_action(
            campaign_id,
            req.npc_id,
            req.object_id,
            location=req.location_id,
            base_utility=req.base_utility,
            considerations=req.considerations,
            effects=req.effects,
            requirements=req.requirements,
            cost_hours=req.cost_hours,
            tags=req.tags,
            enabled=req.enabled,
        )
    if kind == "reaction":
        if not req.object_id or not req.trigger_event_type:
            raise ValueError(
                "object_id and trigger_event_type are required for kind=reaction"
            )
        return engine.save_simulation_reaction(
            campaign_id,
            req.object_id,
            req.trigger_event_type,
            req.effects,
            selector=req.selector,
            probability=req.probability,
            repeat_policy=req.repeat_policy,
            repeat_limit=req.repeat_limit,
            priority=req.priority,
            enabled=req.enabled,
        )
    if kind == "link":
        if not req.from_id or not req.to_id or req.travel_hours is None:
            raise ValueError(
                "from_id, to_id and travel_hours are required for kind=link"
            )
        return engine.save_location_link(
            campaign_id,
            req.from_id,
            req.to_id,
            req.travel_hours,
            road_quality=req.road_quality,
            bidirectional=req.bidirectional,
            metadata=req.metadata,
        )
    if kind == "combat_position":
        if (
            not req.combat_id
            or not req.actor_kind
            or not req.actor_id
            or req.x is None
            or req.y is None
        ):
            raise ValueError(
                "combat_id, actor_kind, actor_id, x and y are required for kind=combat_position"
            )
        return engine.set_combat_position(
            campaign_id,
            req.combat_id,
            req.actor_kind,
            req.actor_id,
            req.x,
            req.y,
            cover=req.cover,
        )
    if kind == "combat_terrain":
        if not req.combat_id or req.x is None or req.y is None:
            raise ValueError("combat_id, x and y are required for kind=combat_terrain")
        return engine.set_combat_terrain(
            campaign_id,
            req.combat_id,
            req.x,
            req.y,
            kind=req.terrain_kind,
            blocks_los=req.blocks_los,
            difficult=req.difficult,
            hazard=req.hazard,
        )
    if kind == "item":
        if not req.object_id or not req.name:
            raise ValueError("object_id and name are required for kind=item")
        return engine.save_item_def(
            campaign_id,
            req.object_id,
            req.name,
            base_price=req.base_price,
            effect_dice=req.effect_dice,
            tags=req.tags,
            metadata=req.metadata,
        )
    if kind == "inventory":
        if not req.owner_kind or not req.owner_id or not req.item_id:
            raise ValueError(
                "owner_kind, owner_id and item_id are required for kind=inventory"
            )
        return engine.set_inventory_item(
            campaign_id,
            req.owner_kind,
            req.owner_id,
            req.item_id,
            req.qty,
            metadata=req.metadata,
        )
    if kind == "lifecycle":
        if not req.npc_id or req.birth_year is None:
            raise ValueError("npc_id and birth_year are required for kind=lifecycle")
        return engine.save_npc_lifecycle(
            campaign_id,
            req.npc_id,
            birth_year=req.birth_year,
            parents=req.parents,
            spouse_id=req.spouse_id,
            fertility=req.fertility,
            heir_id=req.heir_id,
            mortality=req.mortality,
            alive=req.alive,
        )
    if kind == "drama":
        return engine.set_drama_config(
            campaign_id,
            enabled=req.enabled,
            low_hp_threshold=req.low_hp_threshold,
            hardship_window_hours=req.hardship_window_hours,
            calm_boost=req.calm_boost,
            hardship_suppression=req.hardship_suppression,
            relief_boost=req.relief_boost,
        )
    if kind == "scene":
        if not req.scene_id:
            raise ValueError("scene_id is required for kind=scene")
        action = str(req.params.get("action", "start"))
        if action == "end":
            result = _with_receipt(
                "configureSimulation",
                campaign_id,
                lambda: engine.end_scene(
                    campaign_id,
                    req.scene_id,
                    foldback_state=req.params.get("foldback_state") or {},
                    reason=str(req.params.get("reason", "scene ended")),
                ),
            )
            return _attach_turn_directives(result, task="routine")
        if not req.location_id:
            raise ValueError("location_id is required to start a scene")
        result = _with_receipt(
            "configureSimulation",
            campaign_id,
            lambda: engine.start_scene(
                campaign_id,
                req.scene_id,
                req.location_id,
                scene_type=req.scene_type,
                radius_m=req.radius_m,
                entities=req.params.get("entities") or [],
                features=req.params.get("features") or [],
                state=req.params.get("state") or {},
            ),
        )
        cue = _safe_image_cue(
            campaign_id,
            trigger_type="scene_start",
            location_id=req.location_id,
            scene_key=f"scene:{req.scene_id}",
        )
        return _attach_turn_directives(
            result, cue=cue, task="routine", trigger_type="scene_start"
        )
    if kind == "scene_entity":
        if (
            not req.scene_id
            or not req.actor_kind
            or not req.actor_id
            or req.x is None
            or req.y is None
        ):
            raise ValueError(
                "scene_id, actor_kind, actor_id, x and y are required for kind=scene_entity"
            )
        return engine.set_scene_entity(
            campaign_id,
            req.scene_id,
            req.actor_kind,
            req.actor_id,
            x=req.x,
            y=req.y,
            z=req.z,
            zone=req.zone,
            stance=req.stance,
            state=req.params.get("state") or {},
        )
    if kind == "scene_feature":
        if not req.scene_id or not req.feature_id:
            raise ValueError(
                "scene_id and feature_id are required for kind=scene_feature"
            )
        return engine.set_scene_feature(
            campaign_id,
            req.scene_id,
            req.feature_id,
            kind=req.terrain_kind,
            x=req.x or 0,
            y=req.y or 0,
            z=req.z,
            blocks_los=req.blocks_los,
            difficult=req.difficult,
            persistent=req.persistent,
            state=req.params.get("state") or {},
        )
    if kind == "director":
        if (
            not req.object_id
            or not req.name
            or not req.source_kind
            or not req.source_id
        ):
            raise ValueError(
                "object_id, name, source_kind and source_id are required for kind=director"
            )
        return engine.save_director(
            campaign_id,
            req.object_id,
            req.name,
            director_kind=req.director_kind,
            scope_type=req.scope_type,
            scope_id=req.scope_id,
            source_kind=req.source_kind,
            source_id=req.source_id,
            authority=req.authority,
            priority=req.priority,
            weights=req.weights,
            policies=req.policies,
            enabled=req.enabled,
        )
    if kind == "ownership":
        if (
            not req.asset_kind
            or not req.asset_id
            or not req.owner_kind
            or not req.owner_id
        ):
            raise ValueError(
                "asset_kind, asset_id, owner_kind and owner_id are required for kind=ownership"
            )
        return engine.save_ownership(
            campaign_id,
            req.asset_kind,
            req.asset_id,
            req.owner_kind,
            req.owner_id,
            metadata=req.metadata,
        )
    if kind == "status":
        if not req.actor_kind or not req.actor_id:
            raise ValueError("actor_kind and actor_id are required for kind=status")
        return engine.set_actor_status(
            campaign_id,
            req.actor_kind,
            req.actor_id,
            req.status,
            reason=str(req.params.get("reason", "status changed")),
        )
    raise ValueError("unknown simulation config kind")


@app.post(
    "/api/authoring",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def author_world_content(
    req: AuthoringRequest,
) -> dict[str, Any] | list[dict[str, Any]]:
    """Authoring-time content pipeline: stage → validate → dry-run → promote, plus lazy materialisation briefs and reactive content gaps. The model proposes rows; runtime decisions remain deterministic."""
    if req.action == "stage":
        if not req.batch_id:
            raise ValueError("batch_id is required for action=stage")
        return engine.author_stage(
            req.campaign_id, req.batch_id, req.payload, mode=req.mode
        )
    if req.action == "validate":
        if not req.batch_id:
            raise ValueError("batch_id is required for action=validate")
        return engine.author_validate(req.campaign_id, req.batch_id)
    if req.action == "dry_run":
        if not req.batch_id:
            raise ValueError("batch_id is required for action=dry_run")
        return engine.author_dry_run(req.campaign_id, req.batch_id, days=req.days)
    if req.action == "promote":
        if not req.batch_id:
            raise ValueError("batch_id is required for action=promote")
        return engine.author_promote(req.campaign_id, req.batch_id)
    if req.action == "materialization_brief":
        if not req.location_id:
            raise ValueError("location_id is required for action=materialization_brief")
        return engine.author_materialization_brief(req.campaign_id, req.location_id)
    if req.action == "digest":
        return engine.author_world_digest(req.campaign_id)
    if req.action == "lock":
        if not req.object_kind or not req.object_id:
            raise ValueError("object_kind and object_id are required for action=lock")
        return engine.author_lock(
            req.campaign_id, req.object_kind, req.object_id, reason=req.reason
        )
    if req.action == "list_gaps":
        return engine.author_list_gaps(req.campaign_id, req.limit)
    if req.action == "log_gap":
        if not req.gap_key or not req.gap_kind or not req.summary:
            raise ValueError(
                "gap_key, gap_kind and summary are required for action=log_gap"
            )
        return engine.author_log_gap(
            req.campaign_id,
            req.gap_key,
            req.gap_kind,
            req.summary,
            scope_id=req.scope_id,
            context=req.context,
        )
    if req.action == "resolve_gap":
        if not req.gap_key:
            raise ValueError("gap_key is required for action=resolve_gap")
        return engine.author_resolve_gap(
            req.campaign_id, req.gap_key, status=req.status
        )
    raise ValueError("unknown authoring action")


def _bootstrap_profile(setup: CampaignBootstrapRequest) -> dict[str, str]:
    return {
        key: value
        for key in (
            "title",
            "premise",
            "tone",
            "magic",
            "player_name",
            "player_concept",
            "player_ancestry",
        )
        if isinstance((value := getattr(setup, key)), str) and value.strip()
    }


def _bootstrap_spatial_spec(setup: CampaignBootstrapRequest) -> dict[str, Any]:
    """Translate the optional public brief into the closed procedural seam."""

    return {
        "mode": "original",
        **(setup.spatial_brief.model_dump() if setup.spatial_brief is not None else {}),
    }


_SAVE_LIFECYCLE_MODES = frozenset({"campaigns", "new_game", "resume"})


def _context_only_next_request(campaign_id: str, actor_id: str) -> dict[str, Any]:
    """Return a player-safe read through execution, never raw canonical context.

    The private helper name is retained for existing internal callers. Narrative
    enforce accepts execute reads and rejects the historical context_only mode.
    """
    from world_engine.action_references import _active_actor_combat_ids_db

    capability = "player.interact"
    parameters: dict[str, Any] = {"action": "options"}
    with engine._db() as db:
        in_combat = _active_actor_combat_ids_db(engine, db, campaign_id, actor_id)
        from world_engine.creature_access import current, WILDERNESS
        creature = current(db, engine, campaign_id, actor_id)
    if creature:
        capability = WILDERNESS
    elif in_combat:
        capability = "player.discovery.interact"
        parameters = {"action": "actions", "capability_id": "combat.next", "limit": 8}

    return {
        "mode": "execute",
        "campaign_id": campaign_id,
        "actor_kind": "character",
        "actor_id": actor_id,
        "player_text": "",
        "intents": [{"capability": capability, "parameters": parameters}],
    }


def _save_slot_error(exc: Exception) -> HTTPException:
    """Translate local slot errors without exposing database implementation."""

    if getattr(exc, "code", None) == "SAVE_SLOT_IDEMPOTENCY_CONFLICT":
        return HTTPException(status_code=409, detail="SAVE_SLOT_IDEMPOTENCY_CONFLICT")
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="SAVE_SLOT_NOT_FOUND")
    if isinstance(exc, ValueError):
        return HTTPException(status_code=409, detail="SAVE_SLOT_NOT_RESUMABLE")
    return HTTPException(status_code=500, detail="SAVE_SLOT_OPERATION_FAILED")


def _campaigns_response() -> dict[str, Any]:
    """Return only bounded owner-safe save summaries, never campaign internals."""

    saves = engine.list_save_slots(include_archived=False, limit=50)
    return {
        "protocol_version": "WETP-1.0",
        "mode": "campaigns",
        "status": "ready",
        "saves": saves,
        "next_mode": "resume" if saves.get("active_slot_id") else "new_game",
    }


def _new_game_response(req: ResolveTurnRequest) -> dict[str, Any]:
    """Allocate and select an empty, isolated campaign timeline."""

    display_name = str(req.save_name or "New Game").strip() or "New Game"
    # `campaign_id` used to default to `default`; do not let that legacy default
    # silently recreate a shared slot. A deliberately supplied non-default hint is
    # normalized by the save kernel and remains only an allocation hint.
    hint = req.campaign_id if req.campaign_id != "default" else None
    try:
        slot = engine.create_save_slot(
            display_name,
            campaign_id_hint=hint,
            activate=True,
            idempotency_key=req.idempotency_key,
        )
    except Exception as exc:
        raise _save_slot_error(exc) from exc
    return {
        "protocol_version": "WETP-1.0",
        "mode": "new_game",
        "status": "slot_created",
        "campaign_id": slot["campaign_id"],
        "save_slot_id": slot["slot_id"],
        "save": slot,
        "next_mode": "bootstrap",
    }


def _resume_response(req: ResolveTurnRequest) -> dict[str, Any]:
    """Select an existing slot and expose only the bound player character."""

    try:
        slot = engine.resume_save_slot(req.save_slot_id, touch=True)
    except Exception as exc:
        raise _save_slot_error(exc) from exc
    character = slot.get("active_character")
    ready = isinstance(character, dict) and bool(character.get("id"))
    response: dict[str, Any] = {
        "protocol_version": "WETP-1.0",
        "mode": "resume",
        "status": "ready" if ready else "needs_bootstrap",
        "campaign_id": slot["campaign_id"],
        "save_slot_id": slot["slot_id"],
        "save": slot,
        "next_mode": "execute" if ready else "bootstrap",
    }
    if ready:
        actor_id = str(character["id"])
        response.update(
            {
                "actor_kind": "character",
                "actor_id": actor_id,
                "player_name": character.get("name"),
                "location_id": character.get("location"),
                "revision": slot["revision"],
                "next_request": _context_only_next_request(
                    str(slot["campaign_id"]), actor_id
                ),
            }
        )
    return response


def _bind_bootstrap_save_slot(
    req: ResolveTurnRequest, result: dict[str, Any]
) -> dict[str, Any]:
    """Bind a bootstrap's generated character to the selected save metadata."""

    setup = req.campaign_setup
    actor_id = str(result.get("actor_id") or "")
    if setup is None or not actor_id:
        raise HTTPException(status_code=500, detail="WORLD_BOOTSTRAP_CHARACTER_MISSING")
    try:
        if req.save_slot_id:
            slot = engine.bind_save_slot_character(req.save_slot_id, actor_id)
            # A selected slot may have been archived after the request was built;
            # resume/select is deliberately the kernel's authority for that case.
            slot = engine.select_save_slot(slot["slot_id"])
        else:
            slot = engine.ensure_save_slot_for_campaign(
                result["campaign_id"],
                display_name=setup.title or "World Engine Campaign",
                active_character_id=actor_id,
                activate=True,
            )
    except Exception as exc:
        raise _save_slot_error(exc) from exc
    result["save_slot_id"] = slot["slot_id"]
    result["save"] = slot
    return result


def _bootstrap_request_for_slot(req: ResolveTurnRequest) -> ResolveTurnRequest:
    """Resolve a selected slot into its authoritative campaign before bootstrap."""

    if not req.save_slot_id:
        return req
    try:
        slot = engine.select_save_slot(req.save_slot_id)
    except Exception as exc:
        raise _save_slot_error(exc) from exc
    # Old GPT instructions sent only campaign_id=default. When a modern caller
    # gives a selected slot, its slot is authoritative unless it explicitly
    # contradicts it with a non-legacy campaign ID.
    if (
        "campaign_id" in req.model_fields_set
        and req.campaign_id != "default"
        and req.campaign_id != slot["campaign_id"]
    ):
        raise HTTPException(status_code=422, detail="SAVE_SLOT_CAMPAIGN_MISMATCH")
    return req.model_copy(update={"campaign_id": slot["campaign_id"]})


def _existing_bootstrap_result(req: ResolveTurnRequest) -> dict[str, Any] | None:
    setup = req.campaign_setup
    if setup is None:
        return None
    bible_record = engine.get_world_bible(req.campaign_id)
    bible = bible_record.get("bible") if isinstance(bible_record, dict) else None
    if not isinstance(bible, dict) or not bible:
        return None
    profile = _bootstrap_profile(setup)
    expected = {
        "generation_seed": setup.seed,
        "generation_namespace": setup.namespace,
        "spatial_contract": WESPACE_VERSION,
        "spatial_mode": "original",
        **{key: value for key, value in profile.items() if key != "player_name"},
    }
    if any(str(bible.get(key, "")) != str(value) for key, value in expected.items()):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if bible.get("generation_config") != setup.config.model_dump():
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if bible.get("setting_spec") != (
        setup.setting.model_dump(exclude_none=True)
        if setup.setting is not None
        else None
    ):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if bible.get("spatial_brief") != (
        setup.spatial_brief.model_dump() if setup.spatial_brief is not None else None
    ):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    # Compare the original promoted input, not current policies (which may have
    # changed during play). A different toggle is not an idempotent retry.
    with engine._db() as db:
        source = db.execute(
            "SELECT payload_json FROM authoring_batches WHERE campaign_id=? "
            "AND mode='bootstrap' AND status='promoted' ORDER BY promoted_at DESC,id DESC LIMIT 1",
            (req.campaign_id,),
        ).fetchone()
    if source is None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    original_generation = (engine._loads(source["payload_json"]) or {}).get(
        "_generation"
    ) or {}
    from world_engine.creature_setup import requested_start
    if original_generation.get("creature_start") != requested_start(setup):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    original_items = original_generation.get("item_management_profile")
    original_survival = original_generation.get("survival_profile")
    original_starter_farm = original_generation.get("starter_farm_profile")
    if original_generation.get("wildlife_stock_profile") != ("wild_game_v1" if setup.enable_wildlife_stock else None):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    original_institution_favor = original_generation.get(
        "institution_favor_profile"
    )
    original_starter_business = original_generation.get("starter_business_profile")
    # The public toggle requests item autonomy, not a specific profile version.
    # A retry of an older supported save must not upgrade its generation input.
    if setup.enable_autonomous_items:
        try:
            normalize_item_profile(original_items)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=409, detail="CAMPAIGN_ALREADY_STARTED"
            ) from None
    elif original_items is not None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if setup.enable_survival and setup.creature_profile is None:
        try:
            normalize_survival_profile(original_survival)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=409, detail="CAMPAIGN_ALREADY_STARTED"
            ) from None
    elif original_survival is not None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if setup.enable_starter_farm:
        try:
            normalize_starter_farm_profile(original_starter_farm)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=409, detail="CAMPAIGN_ALREADY_STARTED"
            ) from None
    elif original_starter_farm is not None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if setup.enable_institution_favor:
        try:
            normalize_institution_favor_profile(original_institution_favor)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=409, detail="CAMPAIGN_ALREADY_STARTED"
            ) from None
    elif original_institution_favor is not None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if setup.enable_starter_business_offer:
        try:
            normalize_starter_business_profile(original_starter_business)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=409, detail="CAMPAIGN_ALREADY_STARTED"
            ) from None
    elif original_starter_business is not None:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    actor_id = f"{setup.namespace}__character_start"
    actor = engine.get_character_sheet(req.campaign_id, actor_id)
    if (actor.get("notes") or {}).get("origin") != (setup.origin.model_dump() if setup.origin else None):
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    if profile.get("player_name") and actor.get("name") != profile["player_name"]:
        raise HTTPException(status_code=409, detail="CAMPAIGN_ALREADY_STARTED")
    campaign = engine.get_campaign(req.campaign_id)
    return {
        "protocol_version": "WETP-1.0",
        "campaign_id": req.campaign_id,
        "mode": "bootstrap",
        "status": "ready",
        "idempotent_replay": True,
        "actor_kind": "character",
        "actor_id": actor_id,
        "player_name": actor.get("name"),
        "player_ancestry": (actor.get("notes") or {}).get("ancestry"),
        **({"origin": setup.origin.model_dump()} if setup.origin else {}),
        "location_id": actor.get("location"),
        "revision": int(campaign.get("revision", 0)),
        "next_mode": "execute",
        "next_request": _context_only_next_request(req.campaign_id, actor_id),
    }


_BOOTSTRAP_DIAGNOSTIC_LIMIT = 16
_BOOTSTRAP_VALIDATION_ROOTS = frozenset(
    {
        "_generation",
        "world_bible",
        "spatial",
        "items",
        "locations",
        "location_links",
        "factions",
        "archetypes",
        "npcs",
        "characters",
        "resource_nodes",
        "quests",
        "faction_relations",
        "climates",
        "recipes",
        "rules",
        "economy_markets",
        "economy_market_items",
        "economy_extractors",
        "economy_producers",
        "economy_routes",
        "economy_supply_links",
        "economy_inventories",
        "economy_balances",
        "settlement_profiles",
        "population_cohorts",
        "institution_favor_setups",
        "operators",
        "quest_templates",
        "agency_affordances",
        "agency_goals",
        "agency_personality_values",
        "politics_controls",
        "politics_claims",
        "politics_grievances",
        "incident_definitions",
        "employment_jobs",
    }
)
_BOOTSTRAP_DRY_RUN_CHECKS = frozenset(
    {
        "origin_installable",
        "population_band",
        "cascade_termination",
        "relationship_saturation",
        "event_budget",
        "runtime_records_installed",
    }
)


def _bootstrap_exception_response(exc: Exception, *, stage: str) -> HTTPException:
    """Distinguish save protection from failed setup without leaking inputs."""
    from world_engine.generated_opportunities import StartUnavailable

    if (stage == "generation" and isinstance(exc, StartUnavailable)
            and exc.reason in {"routes", "staffing", "employment", "supplies"}):
        return HTTPException(status_code=422, detail={
            "code": "WORLD_BOOTSTRAP_START_UNAVAILABLE",
            "stage": stage, "reason": exc.reason, "retryable": True,
            "recovery": {"action": "choose_another_seed_or_adjust_starting_options",
                         "mode": "bootstrap", "preserve_existing_save": True},
        })
    message = str(exc)
    if isinstance(exc, ValueError) and (
        message == "bootstrap generation requires a materially empty campaign"
        or message == "campaign revision changed after generated content was staged"
        or message.startswith("stale campaign revision: expected ")
    ):
        return HTTPException(status_code=409, detail="CAMPAIGN_NOT_EMPTY_OR_CHANGED")
    if stage == "generation" and isinstance(exc, ValueError) and any(
        message == f"generated terrain has no land cell for starting_terrain={terrain}"
        for terrain in _SPATIAL_TERRAIN_CLIMATES
    ):
        return HTTPException(status_code=422, detail={
            "code": "WORLD_BOOTSTRAP_STARTING_TERRAIN_UNAVAILABLE",
            "stage": stage,
            "retryable": True,
            "recovery": {
                "action": "choose_another_seed_or_starting_terrain",
                "mode": "bootstrap",
                "preserve_existing_save": True,
            },
        })
    return HTTPException(status_code=500, detail={
        "code": f"WORLD_BOOTSTRAP_{stage.upper()}_FAILED",
        "stage": stage,
        "retryable": False,
        "recovery": {
            "action": "repair_setup_or_update_engine_then_retry",
            "mode": "bootstrap",
            "preserve_existing_save": True,
        },
    })


def _bootstrap_failure_detail(
    code: str, *, stage: str, result: dict[str, Any]
) -> dict[str, Any]:
    """Return bounded bootstrap diagnostics without submitted values or traces."""

    issues: list[dict[str, str]] = []
    nested_validation = result.get("validation")
    validation = (
        nested_validation
        if isinstance(nested_validation, dict)
        else result
        if stage == "validation"
        else None
    )
    errors = validation.get("errors") if isinstance(validation, dict) else None
    seen_paths: set[str] = set()
    if isinstance(errors, list):
        for error in errors:
            path = error.get("path") if isinstance(error, dict) else None
            root = (
                path.split(".", 1)[0].split("[", 1)[0]
                if isinstance(path, str)
                else None
            )
            if (
                isinstance(path, str)
                and 1 <= len(path) <= 240
                and path.isascii()
                and all(char.isalnum() or char in "_.[]" for char in path)
                and root in _BOOTSTRAP_VALIDATION_ROOTS
                and path not in seen_paths
            ):
                seen_paths.add(path)
                issues.append({"code": "WORLD_BOOTSTRAP_FIELD_INVALID", "field": path})
                if len(issues) >= _BOOTSTRAP_DIAGNOSTIC_LIMIT:
                    break

    checks = result.get("checks")
    if isinstance(checks, list) and len(issues) < _BOOTSTRAP_DIAGNOSTIC_LIMIT:
        seen_checks: set[str] = set()
        for check in checks:
            name = check.get("name") if isinstance(check, dict) else None
            if (
                isinstance(check, dict)
                and check.get("passed") is False
                and isinstance(name, str)
                and name in _BOOTSTRAP_DRY_RUN_CHECKS
                and name not in seen_checks
            ):
                seen_checks.add(name)
                issues.append(
                    {"code": "WORLD_BOOTSTRAP_DRY_RUN_CHECK_FAILED", "check": name}
                )
                if len(issues) >= _BOOTSTRAP_DIAGNOSTIC_LIMIT:
                    break

    if not issues:
        issues.append(
            {
                "code": (
                    "WORLD_BOOTSTRAP_FIELD_INVALID"
                    if stage == "validation"
                    else "WORLD_BOOTSTRAP_DRY_RUN_CHECK_FAILED"
                )
            }
        )
    return {
        "code": code,
        "stage": stage,
        "retryable": True,
        "issues": issues,
        "recovery": {
            "action": "revise_campaign_setup_and_retry",
            "mode": "bootstrap",
            "requires": "valid_static_and_dry_run_gates",
        },
    }


def _bootstrap_campaign_locked(req: ResolveTurnRequest) -> dict[str, Any]:
    setup = req.campaign_setup
    if setup is None:
        raise HTTPException(status_code=422, detail="CAMPAIGN_SETUP_REQUIRED")
    engine.ensure_campaign(req.campaign_id, setup.title or "World Engine Campaign")
    existing = _existing_bootstrap_result(req)
    if existing is not None:
        return existing
    campaign = engine.get_campaign(req.campaign_id)
    current_revision = int(campaign.get("revision", 0))
    if (
        req.expected_revision is not None
        and int(req.expected_revision) != current_revision
    ):
        raise HTTPException(status_code=409, detail="REVISION_CONFLICT")
    config = setup.config.model_dump()
    profile = _bootstrap_profile(setup)
    civilization_profile = new_game_civilization()
    item_profile = new_game_items() if setup.enable_autonomous_items else None
    from world_engine.creature_setup import requested_start
    creature_start = requested_start(setup)
    survival_profile = new_game_survival() if setup.enable_survival and setup.creature_profile is None else None
    starter_farm_profile = (
        new_game_starter_farm() if setup.enable_starter_farm else None
    )
    institution_favor_profile = (
        new_game_institution_favor()
        if setup.enable_institution_favor
        else None
    )
    starter_business_profile = (
        new_game_starter_business() if setup.enable_starter_business_offer else None
    )
    request_digest = hashlib.sha256(
        json.dumps(
            {
                "campaign_id": req.campaign_id,
                "seed": setup.seed,
                "namespace": setup.namespace,
                "config": config,
                "profile": profile,
                **({"origin": setup.origin.model_dump()} if setup.origin else {}),
                **({"creature_start": creature_start} if creature_start else {}),
                "spatial_mode": "original",
                "spatial_brief": (
                    setup.spatial_brief.model_dump()
                    if setup.spatial_brief is not None
                    else None
                ),
                "setting_spec": setup.setting.model_dump(exclude_none=True)
                if setup.setting is not None
                else None,
                "living_world_profile": LIVING_WORLD_PROFILE_VERSION,
                "autonomous_items": setup.enable_autonomous_items,
                "survival": setup.enable_survival,
                "starter_farm": setup.enable_starter_farm,
                **({"wildlife_stock_profile": "wild_game_v1"} if setup.enable_wildlife_stock else {}),
                "institution_favor": setup.enable_institution_favor,
                "starter_business_offer": setup.enable_starter_business_offer,
                "civilization_profile": civilization_profile,
                "item_management_profile": item_profile,
                "survival_profile": survival_profile,
                "starter_farm_profile": starter_farm_profile,
                "institution_favor_profile": institution_favor_profile,
                "starter_business_profile": starter_business_profile,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()[:24]
    batch_id = f"chatgpt_bootstrap_{request_digest}"
    try:
        staged = engine.stage_generated_world(
            req.campaign_id,
            batch_id,
            setup.seed,
            config,
            namespace=setup.namespace,
            mode="bootstrap",
            expected_revision=current_revision,
            profile=profile,
            spatial_spec=_bootstrap_spatial_spec(setup),
            setting_spec=setup.setting.model_dump(exclude_none=True)
            if setup.setting is not None
            else None,
            demographic_profile=new_game_demographics(),
            creature_start=creature_start,
            employment_profile=new_game_employment(),
            civilization_profile=civilization_profile,
            item_management_profile=item_profile,
            survival_profile=survival_profile,
            starter_farm_profile=starter_farm_profile,
            wildlife_stock_profile="wild_game_v1" if setup.enable_wildlife_stock else None,
            institution_favor_profile=institution_favor_profile,
            starter_business_profile=starter_business_profile,
        )
    except (KeyError, TypeError, ValueError) as exc:
        ready = _existing_bootstrap_result(req)
        if ready is not None:
            return ready
        raise _bootstrap_exception_response(exc, stage="generation") from exc
    validation = engine.author_validate(req.campaign_id, batch_id)
    if not bool(validation.get("valid")):
        raise HTTPException(
            status_code=500,
            detail=_bootstrap_failure_detail(
                "WORLD_BOOTSTRAP_VALIDATION_FAILED",
                stage="validation",
                result=validation,
            ),
        )
    dry_run = engine.author_dry_run(req.campaign_id, batch_id, days=7, origin=setup.origin)
    if not bool(dry_run.get("passed")):
        failure_stage = (
            "validation"
            if dry_run.get("reason") == "static_validation_failed"
            else "dry_run"
        )
        raise HTTPException(
            status_code=500,
            detail=_bootstrap_failure_detail(
                "WORLD_BOOTSTRAP_DRY_RUN_FAILED",
                stage=failure_stage,
                result=dry_run,
            ),
        )
    try:
        engine.author_promote(req.campaign_id, batch_id, origin=setup.origin,
                              require_origin_rehearsal=True)
    except (KeyError, TypeError, ValueError) as exc:
        ready = _existing_bootstrap_result(req)
        if ready is not None:
            return ready
        raise _bootstrap_exception_response(exc, stage="promotion") from exc
    campaign = engine.get_campaign(req.campaign_id)
    manifest = staged.get("generation", {}).get("manifest", {})
    counts = manifest.get("counts") if isinstance(manifest, dict) else {}
    actor_id = f"{setup.namespace}__character_start"
    actor = engine.get_character_sheet(req.campaign_id, actor_id)
    return {
        "protocol_version": "WETP-1.0",
        "campaign_id": req.campaign_id,
        "mode": "bootstrap",
        "status": "ready",
        "idempotent_replay": False,
        "actor_kind": "character",
        "actor_id": actor_id,
        "player_name": actor.get("name"),
        "player_ancestry": (actor.get("notes") or {}).get("ancestry"),
        **({"origin": setup.origin.model_dump()} if setup.origin else {}),
        "location_id": actor.get("location"),
        "revision": int(campaign.get("revision", 0)),
        "world": {
            "title": campaign.get("name"),
            "tone": profile.get("tone"),
            "magic": profile.get("magic"),
            "counts": {
                key: int(counts.get(key, 0))
                for key in (
                    "locations",
                    "factions",
                    "npcs",
                    "characters",
                    "resource_nodes",
                    "quests",
                )
            },
        },
        "next_mode": "execute",
        "next_request": _context_only_next_request(req.campaign_id, actor_id),
    }


def _bootstrap_campaign(req: ResolveTurnRequest) -> dict[str, Any]:
    if not _BOOTSTRAP_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="WORLD_BOOTSTRAP_BUSY")
    try:
        effective_req = _bootstrap_request_for_slot(req)
        result = _bootstrap_campaign_locked(effective_req)
        return _bind_bootstrap_save_slot(effective_req, result)
    finally:
        _BOOTSTRAP_LOCK.release()


def _validate_public_turn_request(req: ResolveTurnRequest) -> None:
    if req.capability_ids is not None and req.mode != "capabilities":
        from world_engine.action_errors import ActionContractError

        raise ActionContractError(
            "ACTION_CAPABILITY_CATALOG_SELECTION_MODE_INVALID", field="capability_ids",
        )
    if req.mode in _SAVE_LIFECYCLE_MODES:
        if req.actor_kind is not None or req.actor_id is not None or req.intents:
            raise HTTPException(
                status_code=422,
                detail="SAVE_LIFECYCLE_ACTOR_AND_INTENTS_MUST_BE_EMPTY",
            )
        if req.player_text.strip():
            raise HTTPException(
                status_code=422,
                detail="SAVE_LIFECYCLE_PLAYER_TEXT_MUST_BE_EMPTY",
            )
        if req.campaign_setup is not None:
            raise HTTPException(
                status_code=422,
                detail="CAMPAIGN_SETUP_REQUIRES_BOOTSTRAP_MODE",
            )
        if req.mode == "campaigns" and (req.save_slot_id or req.save_name):
            raise HTTPException(
                status_code=422, detail="CAMPAIGNS_FIELDS_MUST_BE_EMPTY"
            )
        if req.mode == "new_game" and req.save_slot_id:
            raise HTTPException(status_code=422, detail="NEW_GAME_SLOT_MUST_BE_EMPTY")
        if req.mode == "resume" and req.save_name:
            raise HTTPException(status_code=422, detail="RESUME_SAVE_NAME_NOT_ALLOWED")
        return
    if req.mode == "bootstrap":
        if req.campaign_setup is None:
            raise HTTPException(status_code=422, detail="CAMPAIGN_SETUP_REQUIRED")
        if not req.save_slot_id:
            raise HTTPException(
                status_code=422, detail="SAVE_SLOT_REQUIRED_FOR_BOOTSTRAP"
            )
        if req.actor_kind is not None or req.actor_id is not None or req.intents:
            raise HTTPException(
                status_code=422, detail="BOOTSTRAP_ACTOR_AND_INTENTS_MUST_BE_EMPTY"
            )
        if req.save_name:
            raise HTTPException(
                status_code=422, detail="BOOTSTRAP_SAVE_NAME_NOT_ALLOWED"
            )
        return
    if req.save_slot_id or req.save_name:
        raise HTTPException(
            status_code=422, detail="SAVE_FIELDS_REQUIRE_SAVE_LIFECYCLE_MODE"
        )
    if req.campaign_setup is not None:
        raise HTTPException(
            status_code=422, detail="CAMPAIGN_SETUP_REQUIRES_BOOTSTRAP_MODE"
        )
    for intent in req.intents:
        explicit_capability = str(intent.capability or "").strip().lower()
        alias = str(intent.type or "").strip().lower()
        capability = explicit_capability or _PUBLIC_TURN_ALIAS_TO_CAPABILITY.get(
            alias, ""
        )
        if capability not in _PUBLIC_TURN_ALLOWED_CAPABILITIES:
            raise HTTPException(
                status_code=403, detail="PUBLIC_TURN_CAPABILITY_NOT_ALLOWED"
            )
        if capability == "rules.generic":
            operation = str(intent.parameters.get("operation") or "").strip().lower()
            if operation not in PUBLIC_RULES_GENERIC_OPERATIONS:
                raise HTTPException(
                    status_code=403, detail="PUBLIC_RULES_OPERATION_NOT_ALLOWED"
                )
    if req.actor_id and req.actor_kind != "character":
        raise HTTPException(status_code=422, detail="PUBLIC_TURN_CHARACTER_REQUIRED")
    try:
        configured_mode = str(
            engine.get_narrative_config(req.campaign_id).get("mode") or "off"
        )
    except (KeyError, ValueError):
        # `capabilities` is useful before the player's first save exists.  It
        # does not inspect or create a campaign, so the narrative guard is off.
        configured_mode = "off"
    if configured_mode == "enforce":
        if req.narrative_mode_override not in {None, "enforce"}:
            raise HTTPException(
                status_code=409, detail="NARRATIVE_ENFORCE_DOWNGRADE_REJECTED"
            )
        # Discovery returns filtered contracts only, not canonical scene data.
        # Enforce still blocks raw context/plan responses and caller downgrade.
        if req.mode not in {"execute", "capabilities"}:
            raise HTTPException(
                status_code=409, detail="NARRATIVE_ENFORCE_EXECUTE_REQUIRED"
            )


@app.post(
    "/api/turn",
    operation_id="resolveTurn",
    dependencies=[Depends(require_key)],
    responses={
        409: {"model": ActionErrorResponse},
        413: {"model": ActionErrorResponse},
        422: {"model": ActionErrorResponse},
    },
)
def resolve_turn(req: ResolveTurnRequest) -> dict[str, Any]:
    """Route one normalized player turn through the World Engine Turn Protocol (WETP-1.0).

    ChatGPT supplies bounded intent objects; the backend selects capabilities,
    compiles relevant context, executes deterministic providers, records
    idempotency/revisions, and returns an auditable result packet.
    """
    _validate_public_turn_request(req)
    if req.mode == "campaigns":
        return _campaigns_response()
    if req.mode == "new_game":
        return _new_game_response(req)
    if req.mode == "resume":
        return _resume_response(req)
    if req.mode == "bootstrap":
        # Receipt ownership must follow the selected slot's campaign, not the
        # legacy request default.  This also validates the slot before a
        # bootstrap receipt can be created.
        effective_req = _bootstrap_request_for_slot(req)
        return _with_receipt(
            "resolveTurn",
            effective_req.campaign_id,
            lambda: _bootstrap_campaign(effective_req),
        )
    intents = [item.model_dump(exclude_none=True) for item in req.intents]
    result = _with_receipt(
        "resolveTurn",
        req.campaign_id,
        lambda: engine.resolve_turn(
            req.campaign_id,
            actor_kind=req.actor_kind,
            actor_id=req.actor_id,
            raw_player_text=req.player_text,
            intents=intents,
            expected_revision=req.expected_revision,
            expected_catalog_hash=req.expected_catalog_hash,
            capability_ids=req.capability_ids,
            idempotency_key=req.idempotency_key,
            mode=req.mode,
            max_context_chars=req.max_context_chars,
            include_archive=req.include_archive,
            continue_on_error=req.continue_on_error,
            retry_failed=req.retry_failed,
            location_id=req.location_id,
            enforce_pbem=True,
            pbem_policy_enabled=_pbem_policy_enabled(),
        ),
    )
    if isinstance(result, dict) and req.mode == "execute" and req.actor_kind == "character" and req.actor_id:
        # Never rebuild narration, cues or private context for a former actor.
        from world_engine.turn_router import TurnRouter
        if result.get("succession_confirmed") or not TurnRouter(engine)._public_save_matches(req.campaign_id, req.actor_id):
            from world_engine.public_projection import ENFORCE_PUBLIC_TURN_FIELDS
            public = {key: result[key] for key in ENFORCE_PUBLIC_TURN_FIELDS if key in result}
            public["steps"] = [
                {key: step[key] for key in ("intent_id", "capability_id", "status", "error") if key in step}
                for step in result.get("steps", [])
            ]
            if result.get("succession_confirmed"):
                public["succession_confirmed"] = True
            public["recovery"] = {"action": "resume"}
            return public
    if (
        isinstance(result, dict)
        and req.mode == "execute"
        and req.actor_kind == "character"
        and req.actor_id
        and not result.get("idempotent_replay")
        and result.get("completed_intents")
        and (result.get("_engine_receipt", {}).get("revision_delta") or 0) > 0
    ):
        from world_engine.save_slots import SaveSlotKernel

        SaveSlotKernel(engine).record_public_play(req.campaign_id, req.actor_id)
    if (isinstance(result, dict) and req.mode in {"context_only", "plan", "execute"}
            and req.actor_kind == "character" and req.actor_id):
        from world_engine.creature_access import current, offers
        from world_engine.public_projection import ENFORCE_PUBLIC_TURN_FIELDS
        from world_engine.public_turn_contract import available_public_capabilities_db
        from world_engine.turn_router import TurnRouter
        with engine._db() as db:
            if TurnRouter._public_save_matches_db(db, req.campaign_id, req.actor_id):
                body = current(db, engine, req.campaign_id, req.actor_id)
                if body:
                    public = {key: result[key] for key in ENFORCE_PUBLIC_TURN_FIELDS if key in result}
                    public["creature"] = body
                    public["options"] = offers(body, available_public_capabilities_db(db, req.campaign_id))
                    public["steps"] = [
                        {k: step[k] for k in ("intent_id", "capability_id", "status", "error") if k in step}
                        for step in result.get("steps", [])
                    ]
                    public.update(dict(db.execute(
                        "SELECT world_time,revision FROM campaigns WHERE id=?", (req.campaign_id,)
                    ).fetchone()))
                    return public
    if isinstance(result, dict) and req.mode == "capabilities":
        result["engine_version"] = ENGINE_VERSION
        result["special_public_modes"] = {
            "campaigns": {
                "kind": "resolveTurn_mode",
                "is_capability": False,
                "actor_fields": "omit",
                "intents": "must_be_empty",
                "instruction": "List safe save-slot summaries before choosing Continue or New Game.",
            },
            "new_game": {
                "kind": "resolveTurn_mode",
                "is_capability": False,
                "request_field": "save_name",
                "actor_fields": "omit",
                "intents": "must_be_empty",
                "instruction": "Create and select an empty save slot, then call bootstrap with its returned campaign_id and save_slot_id.",
            },
            "resume": {
                "kind": "resolveTurn_mode",
                "is_capability": False,
                "request_field": "save_slot_id",
                "actor_fields": "omit",
                "intents": "must_be_empty",
                "instruction": "Resume the active save when save_slot_id is omitted, or select one returned by campaigns.",
            },
            "bootstrap": {
                "kind": "resolveTurn_mode",
                "is_capability": False,
                "request_field": "campaign_setup",
                "actor_fields": "omit",
                "intents": "must_be_empty",
                "instruction": (
                    "Call resolveTurn directly with mode=bootstrap and top-level "
                    "campaign_setup; never send campaign_setup as an intent or capability."
                ),
            },
        }
    capability_ids = (
        [x.get("capability_id", "") for x in result.get("capability_plan", [])]
        if isinstance(result, dict)
        else []
    )
    cue, trigger = (
        _infer_turn_image_cue(req, result)
        if isinstance(result, dict) and req.mode == "execute"
        else (None, None)
    )
    task = _turn_task(capability_ids, req.mode, req.major_consequence)
    narrative_packet: dict[str, Any] | None = None
    narrative_error: dict[str, Any] | None = None
    if isinstance(result, dict) and req.mode == "execute":
        try:
            narrative_packet = engine.build_narrative_packet(
                req.campaign_id,
                turn_result=result,
                task=task,
                trigger_type=trigger,
                actor_kind=req.actor_kind,
                actor_id=req.actor_id,
                intents=intents,
                raw_player_text=req.player_text,
                choice_options=req.choice_options,
                major_consequence=req.major_consequence,
                location_id=req.location_id,
                narrative_hint=req.narrative_hint,
                mode_override=req.narrative_mode_override,
            )
        except Exception as exc:
            configured_mode = str(req.narrative_mode_override or "")
            if not configured_mode:
                try:
                    configured_mode = str(
                        engine.get_narrative_config(req.campaign_id).get("mode")
                        or "off"
                    )
                except Exception:
                    configured_mode = "off"
            if configured_mode == "enforce":
                # Do not reflect exception text: build failures can contain
                # private packet inputs or database details.
                raise HTTPException(
                    status_code=500, detail="Narrative enforce mode failed closed."
                ) from exc
            narrative_error = {
                "mode": configured_mode,
                "code": "NARRATIVE_RUNTIME_FAILED",
                "baseline_preserved": True,
            }
    response = _attach_turn_directives(
        result,
        cue=cue,
        task=task,
        trigger_type=trigger,
        context={"capability_count": len(capability_ids)},
        choice_options=req.choice_options,
        major_consequence=req.major_consequence,
        narrative_packet=narrative_packet,
        narrative_error=narrative_error,
    )
    if req.mode == "capabilities":
        from world_engine.capability_catalog_delivery import (
            CapabilityCatalogTooLarge,
            deliver_capability_catalog,
        )

        try:
            return deliver_capability_catalog(response)
        except CapabilityCatalogTooLarge as exc:
            raise HTTPException(status_code=413, detail={
                "code": "CAPABILITY_CATALOG_RESPONSE_TOO_LARGE",
                "stage": "schema",
                "retryable": True,
                "field": "capability_ids",
                "recovery": {
                    "action": "request_fewer_capability_schemas",
                    "mode": "capabilities",
                    "field": "capability_ids",
                },
            }) from exc
    return response


@app.post(
    "/api/world/event",
    dependencies=[Depends(require_operator_key)],
    include_in_schema=False,
)
def commit_event(req: EventRequest) -> dict[str, Any]:
    """Commit a bounded narrative/world event to the persistent chronological ledger."""
    return engine.commit_event(
        req.campaign_id,
        req.event_type,
        req.summary,
        region=req.region,
        actor_id=req.actor_id,
        target_id=req.target_id,
        payload=req.payload,
    )


@app.post(
    "/api/visual/profile",
    operation_id="saveVisualProfile",
    dependencies=[Depends(require_key)],
)
def save_visual_profile(req: VisualProfileRequest) -> dict[str, Any]:
    """Persist authoritative appearance/gear descriptors and request a canonical identity reference when due."""
    profile = _with_receipt(
        "saveVisualProfile",
        req.campaign_id,
        lambda: engine.set_visual_profile(**req.model_dump()),
    )
    cue = None
    if req.entity_kind == "character":
        cue = _safe_image_cue(
            req.campaign_id,
            trigger_type="character_reference",
            entity_kind="character",
            entity_id=req.entity_id,
            scene_key=f"reference:character:{req.entity_id}",
        )
    else:
        try:
            npc = engine.get_npc(req.campaign_id, req.entity_id)
            if npc.get("importance") == "major":
                cue = _safe_image_cue(
                    req.campaign_id,
                    trigger_type="npc_reference",
                    entity_kind="npc",
                    entity_id=req.entity_id,
                    scene_key=f"reference:npc:{req.entity_id}",
                )
        except KeyError:
            cue = None
    return _attach_turn_directives(
        profile,
        cue=cue,
        task="character_creation"
        if req.entity_kind == "character"
        else "npc_introduction",
        trigger_type=cue.get("trigger_type") if cue else None,
    )


@app.get(
    "/api/visual/profile/{entity_kind}/{entity_id}",
    operation_id="getVisualProfile",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def get_visual_profile(
    entity_kind: Literal["character", "npc"],
    entity_id: str,
    campaign_id: str = "default",
) -> dict[str, Any]:
    """Read persistent appearance descriptors used by scene image generation."""
    return engine.get_visual_profile(campaign_id, entity_kind, entity_id)


@app.post(
    "/api/visual/state",
    operation_id="saveVisualState",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def save_visual_state(req: VisualStateRequest) -> dict[str, Any]:
    """Persist visual continuity for a location, scene, or combat without mutating gameplay facts."""
    return engine.set_visual_state(**req.model_dump())


@app.get(
    "/api/visual/state/{scope_type}/{scope_id}",
    operation_id="getVisualState",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def get_visual_state(
    scope_type: Literal["location", "scene", "combat"],
    scope_id: str,
    campaign_id: str = "default",
) -> dict[str, Any]:
    """Read persisted visual continuity state."""
    return engine.get_visual_state(campaign_id, scope_type, scope_id)


@app.get(
    "/api/visual/recent",
    operation_id="getRecentImageContext",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def get_recent_image_context(
    campaign_id: str = "default",
    location_id: str | None = None,
    limit: int = Query(default=5, ge=1, le=20),
) -> dict[str, Any]:
    """Read recent image/continuity context for visual consistency."""
    return engine.get_recent_image_context(campaign_id, location_id, limit)


@app.get(
    "/api/visual/preferences",
    operation_id="getVisualPreferences",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def get_visual_preferences(campaign_id: str = "default") -> dict[str, Any]:
    """Read campaign-level automatic image-generation preferences."""
    return engine.get_visual_preferences(campaign_id)


@app.post(
    "/api/visual/preferences",
    operation_id="setVisualPreferences",
    dependencies=[Depends(require_key)],
    include_in_schema=False,
)
def set_visual_preferences(req: VisualPreferencesRequest) -> dict[str, Any]:
    """Configure automatic image generation triggers and style guidance."""
    return engine.set_visual_preferences(**req.model_dump())


@app.post(
    "/api/visual/cue", operation_id="buildImageCue", dependencies=[Depends(require_key)]
)
def build_image_cue(req: ImageCueRequest) -> dict[str, Any]:
    """Build a prompt/package for ChatGPT native image generation at scene starts, battle starts, new locations, or event choices."""
    from world_engine.action_contracts import validate_action
    from world_engine.action_errors import ActionContractError
    from world_engine.action_references import resolve_action_references

    # This public Action has no caller-owned viewing principal. Use the saved
    # campaign's selected character, never a requested NPC or image subject.
    with engine._db() as db:
        row = db.execute(
            """SELECT active_character_id FROM save_slots
               WHERE campaign_id=? AND status='active'""",
            (req.campaign_id,),
        ).fetchone()
    if row is None or not row["active_character_id"]:
        raise ActionContractError(
            "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
        )
    actor_id = str(row["active_character_id"])
    if req.recover_current:
        if req.trigger_type is not None:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            )
        try:
            return _with_receipt(
                "buildImageCue",
                req.campaign_id,
                lambda: engine.recover_pending_image_cue(req.campaign_id, actor_id),
            )
        except (KeyError, ValueError) as exc:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            ) from exc
    if req.trigger_type is None:
        raise ActionContractError(
            "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
        )
    parameters = req.model_dump(exclude_none=True, exclude_unset=True)
    parameters.pop("campaign_id", None)
    parameters.pop("recover_current", None)
    if (
        req.trigger_type in {"scene_start", "new_location", "event_choice"}
        and "location_id" not in parameters
    ):
        parameters["location_id"] = engine.get_character(req.campaign_id, actor_id).get(
            "location"
        )
    parameters = validate_action("visual.cue", parameters)
    resolved = resolve_action_references(
        engine,
        req.campaign_id,
        actor_kind="character",
        actor_id=actor_id,
        capability_id="visual.cue",
        parameters=parameters,
    )
    result = _with_receipt(
        "buildImageCue",
        req.campaign_id,
        lambda: engine.build_image_cue(req.campaign_id, **resolved.parameters),
    )
    if result.get("should_generate"):
        result["cue_token"] = _image_cue_token(result, actor_id=actor_id)
    task = (
        "quest_branch"
        if req.trigger_type == "event_choice"
        else (
            "combat"
            if req.trigger_type == "battle_start"
            else (
                "character_creation"
                if req.trigger_type in {"character_reference", "npc_reference"}
                else "routine"
            )
        )
    )
    cue_core = {k: v for k, v in result.items() if not str(k).startswith("_")}
    result = _attach_turn_directives(
        result,
        cue=cue_core,
        task=task,
        trigger_type=req.trigger_type,
        choice_options=req.choice_options,
        major_consequence=req.trigger_type == "event_choice",
    )
    if (
        result.get("should_generate")
        and result.get("cue_token")
        and result.get("location_id")
    ):
        cache = engine.cache_pending_image_cue(
            req.campaign_id, actor_id, result, str(result["cue_token"])
        )
        result.update(cache)
    return result


@app.post(
    "/api/visual/record",
    operation_id="recordImageGeneration",
    dependencies=[Depends(require_key)],
)
def record_image_generation(req: ImageRecordRequest) -> dict[str, Any]:
    """Record that an image cue has already been served so repeated scenes do not spam duplicate images."""
    supplied = req.model_dump()
    with engine._db() as db:
        row = db.execute(
            """SELECT active_character_id FROM save_slots
               WHERE campaign_id=? AND status='active'""",
            (req.campaign_id,),
        ).fetchone()
    actor_id = str(row["active_character_id"] or "") if row is not None else ""
    expected_token = _image_cue_token(supplied, actor_id=actor_id or None)
    # During a rolling upgrade, an in-flight stateless cue may have been
    # issued before actor binding existed. It can still be recorded, but only
    # a current actor-bound token can consume a pending cache entry.
    legacy_token = _image_cue_token(supplied)
    if not (
        secrets.compare_digest(req.cue_token, expected_token)
        or secrets.compare_digest(req.cue_token, legacy_token)
    ):
        from world_engine.action_errors import ActionContractError

        raise ActionContractError(
            "IMAGE_CUE_TOKEN_INVALID", stage="schema", field="cue_token"
        )
    _validate_observed_image_subject(req)
    record = {
        key: value
        for key, value in supplied.items()
        if key not in {"cue_id", "cue_token", "observed_title", "observed_description"}
    }
    record.update(
        {
            "observed_title": req.observed_title,
            "observed_description": req.observed_description,
            "content_validation_verified": True,
        }
    )

    def record_and_consume() -> dict[str, Any]:
        result = engine.record_image_generation(**record)
        if actor_id and secrets.compare_digest(req.cue_token, expected_token):
            engine.consume_pending_image_cue(
                req.campaign_id,
                req.cue_token,
                actor_id=actor_id,
                cue_id=req.cue_id,
            )
        return result

    return _with_receipt("recordImageGeneration", req.campaign_id, record_and_consume)


@app.post(
    "/api/presentation",
    operation_id="publishPresentation",
    dependencies=[Depends(require_key)],
)
def publish_presentation(req: PublishPresentationRequest) -> dict[str, Any]:
    """Validate and durably publish exact accepted narration without mutating world state."""
    from world_engine.action_errors import ActionContractError

    try:
        return _with_receipt(
            "publishPresentation",
            req.campaign_id,
            lambda: engine.publish_presentation(
                req.campaign_id,
                req.presentation_id,
                req.packet_id,
                req.narration,
                expected_revision=req.expected_revision,
                turn_id=req.turn_id,
                choices=req.choices,
                image_generation_id=req.image_generation_id,
            ),
        )
    except (KeyError, ValueError) as exc:
        # Image identifiers are optional attachment details. A caller must not
        # learn whether an unavailable ID is absent or belongs to another
        # campaign/turn from the public presentation route.
        if str(exc.args[0] if exc.args else "") in {
            "IMAGE_GENERATION_NOT_FOUND",
            "PRESENTATION_IMAGE_CAMPAIGN_MISMATCH",
            "PRESENTATION_IMAGE_TURN_MISMATCH",
            "PRESENTATION_IMAGE_ACTOR_SCOPE_UNAVAILABLE",
        }:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            ) from exc
        raise


@app.get(
    "/api/presentation/latest",
    include_in_schema=False,
    dependencies=[Depends(require_key)],
)
def latest_accepted_presentation(
    campaign_id: str = Query(default="default", min_length=1, max_length=100),
) -> dict[str, Any]:
    """Trusted-backend read of the latest accepted public presentation only."""
    return engine.latest_accepted_presentation(campaign_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host=os.environ.get("WORLD_ENGINE_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )
