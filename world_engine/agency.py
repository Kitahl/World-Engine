from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .agency_decisions import NpcSurvivalDecisions, creature_exclusion_db
from .institutions import InstitutionKernel
from .mechanisms import MechanismKernel
from .npc_life import EMPLOYMENT_RESERVE_OPERATOR, NpcLifeKernel
from .organizations import OrganizationKernel
from .politics import PoliticsKernel
from .public_infrastructure import public_local_infrastructure_db

if TYPE_CHECKING:
    from .engine import WorldEngine


AGENCY_CONTRACT_VERSION = "AGENCY-1.0"
PUBLIC_AFFORDANCE_CONTRACT_VERSION = "AGENCY-PUBLIC-AFFORDANCE-1.0"
PUBLIC_AFFORDANCE_PROFILE = "procedural_investigation_v1"
AGENCY_SCHEMA_STAGE = 23
MAX_AFFORDANCES = 256
MAX_PLAN_DEPTH = 8
MAX_PLAN_EXPANDED = 512
MAX_RECALL = 20
MAX_ACTIVE_ACTORS = 256
MAX_EVENTS_PER_ACTOR_STEP = 100
MAX_GOALS_PER_ACTOR_STEP = 32
MAX_PROVIDER_FAILURES_PER_ACTOR_STEP = 8
MAX_EMPLOYMENT_GOALS_PER_STEP = 16
MAX_INSTITUTION_MISSION_POLICIES = 64
EMPLOYMENT_WEALTH_NEED_THRESHOLD = 60.0
MAX_JSON_BYTES = 64_000
MAX_PUBLIC_AFFORDANCE_MINUTES = 30 * 24 * 60

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_KIND_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
_ACTOR_TABLES = {"character": "characters", "npc": "npcs"}
_SOURCE_TABLES = {
    "character": ("characters", "id"),
    "npc": ("npcs", "id"),
    "location": ("locations", "id"),
    "faction": ("factions", "id"),
    "quest": ("quests", "id"),
    "item": ("item_defs", "id"),
    "market": ("economy_markets", "id"),
    "shipment": ("economy_shipments", "id"),
    "producer": ("economy_producers", "id"),
    "extractor": ("economy_extractors", "id"),
    "route": ("economy_routes", "id"),
    "settlement": ("settlement_profiles", "location_id"),
    "population_cohort": ("population_cohorts", "id"),
    "service": ("services", "id"),
    "homestead": ("homesteads", "id"),
    "job": ("npc_jobs", "id"),
}
_VISIBILITIES = {"public", "actor", "private", "undiscovered"}
_BELIEF_STATUSES = {"believes", "doubts", "rejects", "unknown"}
_GOAL_STATUSES = {"active", "completed", "abandoned", "blocked"}
_PLAN_STATUSES = {"active", "completed", "failed", "replanned", "abandoned"}
_STEP_STATUSES = {"pending", "completed", "failed", "skipped"}
_EMOTION_TYPES = {
    "joy",
    "satisfaction",
    "hope",
    "distress",
    "fear",
    "anger",
    "gratitude",
    "sadness",
}


class PublicAffordanceError(ValueError):
    """Closed denial for the actor-bound public affordance surface."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


AGENCY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS agency_affordances (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'stored',
    operator_id TEXT NOT NULL,
    source_kind TEXT NOT NULL DEFAULT 'global',
    source_id TEXT,
    location_id TEXT,
    visibility TEXT NOT NULL DEFAULT 'public'
        CHECK(visibility IN ('public','actor','private','undiscovered')),
    actor_kinds_json TEXT NOT NULL DEFAULT '["character","npc"]',
    bindings_json TEXT NOT NULL DEFAULT '{}',
    permission_json TEXT NOT NULL DEFAULT '{}',
    belief_requirements_json TEXT NOT NULL DEFAULT '[]',
    base_utility REAL NOT NULL DEFAULT 0,
    value_modifiers_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,operator_id)
        REFERENCES mechanism_operators(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agency_affordances_source
    ON agency_affordances(campaign_id,source_kind,source_id,enabled,id);
CREATE INDEX IF NOT EXISTS idx_agency_affordances_location
    ON agency_affordances(campaign_id,location_id,visibility,enabled,id);

CREATE TABLE IF NOT EXISTS agency_institution_mission_policies (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    objective_id TEXT NOT NULL,
    source_event_type TEXT NOT NULL,
    source_region TEXT NOT NULL,
    template_id TEXT NOT NULL,
    currency_key TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount > 0),
    max_attempts INTEGER NOT NULL CHECK(max_attempts BETWEEN 1 AND 32),
    base_utility REAL NOT NULL DEFAULT 0 CHECK(base_utility BETWEEN -1000 AND 1000),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    operator_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,operator_id),
    FOREIGN KEY(campaign_id,faction_id) REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,faction_id,role_id) REFERENCES organization_roles(campaign_id,faction_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,template_id) REFERENCES institution_mission_templates(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,operator_id) REFERENCES mechanism_operators(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_agency_institution_mission_policy_role
    ON agency_institution_mission_policies(campaign_id,faction_id,role_id,enabled,id);

CREATE TABLE IF NOT EXISTS agency_goals (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    desired_state_json TEXT NOT NULL,
    initial_state_json TEXT NOT NULL DEFAULT '{}',
    priority REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active','completed','abandoned','blocked')),
    source_kind TEXT NOT NULL DEFAULT 'authored',
    source_id TEXT,
    visibility TEXT NOT NULL DEFAULT 'private'
        CHECK(visibility IN ('public','private')),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agency_goals_actor
    ON agency_goals(campaign_id,actor_kind,actor_id,status,priority DESC,id);

CREATE TABLE IF NOT EXISTS agency_plans (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    goal_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active','completed','failed','replanned','abandoned')),
    current_step INTEGER NOT NULL DEFAULT 0 CHECK(current_step >= 0),
    replan_count INTEGER NOT NULL DEFAULT 0 CHECK(replan_count BETWEEN 0 AND 100),
    plan_digest TEXT NOT NULL,
    planner_json TEXT NOT NULL DEFAULT '{}',
    created_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,goal_id)
        REFERENCES agency_goals(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agency_plans_actor
    ON agency_plans(campaign_id,actor_kind,actor_id,status,goal_id,id);

CREATE TABLE IF NOT EXISTS agency_plan_steps (
    campaign_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    step_index INTEGER NOT NULL CHECK(step_index >= 0),
    affordance_id TEXT NOT NULL,
    operator_id TEXT NOT NULL,
    bindings_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','completed','failed','skipped')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 100),
    execution_id TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,plan_id,step_index),
    FOREIGN KEY(campaign_id,plan_id)
        REFERENCES agency_plans(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,operator_id)
        REFERENCES mechanism_operators(campaign_id,id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS agency_personality_values (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    value_key TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0 CHECK(weight BETWEEN -10 AND 10),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id,value_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agency_emotions (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    event_id INTEGER NOT NULL,
    emotion_type TEXT NOT NULL
        CHECK(emotion_type IN ('joy','satisfaction','hope','distress','fear','anger','gratitude','sadness')),
    valence REAL NOT NULL CHECK(valence BETWEEN -1 AND 1),
    arousal REAL NOT NULL CHECK(arousal BETWEEN 0 AND 1),
    intensity REAL NOT NULL CHECK(intensity BETWEEN 0 AND 1),
    decay_per_day REAL NOT NULL DEFAULT 0.1 CHECK(decay_per_day BETWEEN 0 AND 1),
    appraisal_json TEXT NOT NULL DEFAULT '{}',
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_world_time TEXT NOT NULL,
    last_updated_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id,event_id,emotion_type),
    FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agency_emotions_actor
    ON agency_emotions(campaign_id,actor_kind,actor_id,active,intensity DESC,event_id DESC);

CREATE TABLE IF NOT EXISTS agency_memories (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    event_id INTEGER NOT NULL,
    importance REAL NOT NULL CHECK(importance BETWEEN 0 AND 1),
    decay_per_day REAL NOT NULL DEFAULT 0.002 CHECK(decay_per_day BETWEEN 0 AND 1),
    appraisal_json TEXT NOT NULL DEFAULT '{}',
    created_world_time TEXT NOT NULL,
    last_recalled_world_time TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id,event_id),
    FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agency_memories_actor
    ON agency_memories(campaign_id,actor_kind,actor_id,importance DESC,event_id DESC);

CREATE TABLE IF NOT EXISTS agency_actor_state (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    last_appraised_event_id INTEGER NOT NULL DEFAULT 0 CHECK(last_appraised_event_id >= 0),
    last_step_world_time TEXT,
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
"""


_REQUIRED_COLUMNS = {
    "agency_affordances": {
        "campaign_id",
        "id",
        "operator_id",
        "bindings_json",
        "belief_requirements_json",
        "visibility",
    },
    "agency_goals": {
        "campaign_id",
        "id",
        "actor_kind",
        "actor_id",
        "desired_state_json",
    },
    "agency_plans": {"campaign_id", "id", "goal_id", "plan_digest", "status"},
    "agency_plan_steps": {
        "campaign_id",
        "plan_id",
        "step_index",
        "operator_id",
        "bindings_json",
    },
    "agency_personality_values": {
        "campaign_id",
        "actor_kind",
        "actor_id",
        "value_key",
        "weight",
    },
    "agency_emotions": {
        "campaign_id",
        "actor_kind",
        "actor_id",
        "event_id",
        "emotion_type",
        "intensity",
    },
    "agency_memories": {
        "campaign_id",
        "actor_kind",
        "actor_id",
        "event_id",
        "importance",
    },
    "agency_actor_state": {
        "campaign_id",
        "actor_kind",
        "actor_id",
        "last_appraised_event_id",
    },
}


def prepare_agency_schema_db(db: sqlite3.Connection) -> None:
    """Install the additive agency schema without claiming PRAGMA user_version."""

    statement = ""
    for char in AGENCY_SCHEMA:
        statement += char
        if char == ";" and sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ""
    if statement.strip():
        if not sqlite3.complete_statement(statement):
            raise sqlite3.OperationalError("incomplete agency schema statement")
        db.execute(statement)
    for table, required in _REQUIRED_COLUMNS.items():
        columns = {
            str(row[1]) for row in db.execute(f"PRAGMA table_info({table})").fetchall()
        }
        missing = required - columns
        if missing:
            raise RuntimeError(
                f"incompatible {table} schema; missing columns: {sorted(missing)}"
            )


def _validate_id(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not _ID_RE.fullmatch(text):
        raise ValueError(f"{field} must match {_ID_RE.pattern}")
    return text


def _validate_kind(value: Any, field: str) -> str:
    text = str(value or "").strip().lower()
    if not _KIND_RE.fullmatch(text):
        raise ValueError(f"{field} must match {_KIND_RE.pattern}")
    return text


def _finite(value: Any, field: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    if not minimum <= number <= maximum:
        raise ValueError(f"{field} must be between {minimum:g} and {maximum:g}")
    return number


def _json_safe(value: Any, field: str, *, depth: int = 0) -> Any:
    if depth > 12:
        raise ValueError(f"{field} is too deeply nested")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, Mapping):
        if len(value) > 256:
            raise ValueError(f"{field} has too many keys")
        return {
            str(key)[:200]: _json_safe(child, f"{field}.{key}", depth=depth + 1)
            for key, child in value.items()
        }
    if isinstance(value, (list, tuple)):
        if len(value) > 512:
            raise ValueError(f"{field} has too many items")
        return [
            _json_safe(child, f"{field}[{index}]", depth=depth + 1)
            for index, child in enumerate(value)
        ]
    raise ValueError(f"{field} contains an unsupported value")


def _canonical(value: Any) -> str:
    safe = _json_safe(value, "value")
    encoded = json.dumps(
        safe, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError("JSON value is too large")
    return encoded


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    parsed = (
        value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class AgencyKernel:
    """Deterministic actor agency over MOP operators and authoritative beliefs.

    Affordances contain references and bindings only. Mechanical preconditions,
    planning effects, costs, and runtime effects remain owned by MOP and its
    domain delegates. The optional executor is deliberately transaction-aware:
    scheduler calls already own the SQLite write transaction.
    """

    def __init__(
        self,
        engine: WorldEngine,
        *,
        operator_executor_db: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.e = engine
        self.operator_executor_db = operator_executor_db
        self._providers: dict[str, Callable[..., Iterable[Mapping[str, Any]]]] = {
            "employment": self._employment_affordance_provider_db,
            "institution_mission": self._institution_mission_affordance_provider_db,
            "organization_office": self._organization_office_affordance_provider_db,
            "stored": self._stored_affordance_provider_db,
        }

    def _organization_office_affordance_provider_db(
        self, db, campaign_id, actor_kind, actor_id, *, world_time=None
    ):
        # Reading policy-bound candidates never creates or accepts an offer.
        if actor_kind != "npc" or not self._table_exists_db(db, "organization_office_policies"):
            return []
        from .organization_offices import OrganizationOfficeKernel

        return OrganizationOfficeKernel(self.e).office_affordances_db(
            db, campaign_id, actor_kind, actor_id, world_time=world_time
        )

    def register_affordance_provider(
        self,
        name: str,
        provider: Callable[..., Iterable[Mapping[str, Any]]],
    ) -> None:
        provider_name = _validate_kind(name, "provider name")
        if provider_name == "stored":
            raise ValueError("the stored affordance provider cannot be replaced")
        if not callable(provider):
            raise TypeError("provider must be callable")
        self._providers[provider_name] = provider

    @staticmethod
    def _loads(value: str | None, fallback: Any) -> Any:
        if not value:
            return fallback
        try:
            return json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("stored agency JSON is invalid") from exc

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str
    ) -> sqlite3.Row:
        actor_kind = str(actor_kind).lower()
        table = _ACTOR_TABLES.get(actor_kind)
        if not table:
            raise ValueError("actor_kind must be character or npc")
        row = db.execute(
            f"SELECT * FROM {table} WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if not row:
            raise KeyError(f"unknown {actor_kind}: {actor_id}")
        return row

    @staticmethod
    def _actor_alive(actor: Mapping[str, Any] | sqlite3.Row) -> bool:
        return str(actor["status"]) == "alive" and int(actor["hp"]) > 0

    @staticmethod
    def _actor_key(actor_kind: str, actor_id: str) -> str:
        return f"{actor_kind}:{actor_id}"

    @staticmethod
    def _table_exists_db(db: sqlite3.Connection, table: str) -> bool:
        return (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            is not None
        )

    def _source_exists_db(
        self, db: sqlite3.Connection, campaign_id: str, kind: str, source_id: str | None
    ) -> bool:
        if kind == "global":
            return source_id in {None, "global"}
        if not source_id:
            return False
        table_spec = _SOURCE_TABLES.get(kind)
        if not table_spec or not self._table_exists_db(db, table_spec[0]):
            return False
        table, key = table_spec
        return (
            db.execute(
                f"SELECT 1 FROM {table} WHERE campaign_id=? AND {key}=?",
                (campaign_id, source_id),
            ).fetchone()
            is not None
        )

    def _source_location_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        kind: str,
        source_id: str | None,
    ) -> str | None:
        if not source_id:
            return None
        if kind in {"character", "npc"}:
            row = db.execute(
                f"SELECT location FROM {_ACTOR_TABLES[kind]} WHERE campaign_id=? AND id=?",
                (campaign_id, source_id),
            ).fetchone()
            return str(row["location"]) if row else None
        if kind == "location":
            return (
                source_id
                if self._source_exists_db(db, campaign_id, kind, source_id)
                else None
            )
        if kind in {"market", "producer", "extractor"}:
            table = _SOURCE_TABLES[kind][0]
            if not self._table_exists_db(db, table):
                return None
            row = db.execute(
                f"SELECT location_id FROM {table} WHERE campaign_id=? AND id=?",
                (campaign_id, source_id),
            ).fetchone()
            return str(row["location_id"]) if row else None
        if kind in {"service", "homestead"}:
            table = _SOURCE_TABLES[kind][0]
            row = db.execute(
                f"SELECT location_id FROM {table} WHERE campaign_id=? AND id=?",
                (campaign_id, source_id),
            ).fetchone()
            return str(row["location_id"]) if row else None
        if kind == "settlement":
            return (
                source_id
                if self._source_exists_db(db, campaign_id, kind, source_id)
                else None
            )
        if kind == "population_cohort" and self._table_exists_db(
            db, "population_cohorts"
        ):
            row = db.execute(
                "SELECT location_id FROM population_cohorts WHERE campaign_id=? AND id=?",
                (campaign_id, source_id),
            ).fetchone()
            return str(row["location_id"]) if row else None
        return None

    def _normalize_belief_requirements(self, values: Any) -> list[dict[str, Any]]:
        if not isinstance(values, list):
            raise TypeError("belief_requirements must be a list")
        if len(values) > 64:
            raise ValueError("belief_requirements has too many items")
        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(values):
            if not isinstance(raw, Mapping):
                raise TypeError(f"belief_requirements[{index}] must be an object")
            allowed = {
                "fact_id",
                "statuses",
                "min_confidence",
                "value",
                "utility_weight",
            }
            unknown = set(raw) - allowed
            if unknown:
                raise ValueError(
                    f"belief_requirements[{index}] has unknown keys: {sorted(unknown)}"
                )
            fact_id = _validate_id(
                raw.get("fact_id"), f"belief_requirements[{index}].fact_id"
            )
            statuses = raw.get("statuses", ["believes"])
            if not isinstance(statuses, list) or not statuses:
                raise ValueError(
                    f"belief_requirements[{index}].statuses must be a non-empty list"
                )
            clean_statuses = sorted({str(item).lower() for item in statuses})
            if any(item not in _BELIEF_STATUSES for item in clean_statuses):
                raise ValueError(f"belief_requirements[{index}].statuses is invalid")
            item: dict[str, Any] = {
                "fact_id": fact_id,
                "statuses": clean_statuses,
                "min_confidence": _finite(
                    raw.get("min_confidence", 0.5),
                    f"belief_requirements[{index}].min_confidence",
                    minimum=0,
                    maximum=1,
                ),
                "utility_weight": _finite(
                    raw.get("utility_weight", 0),
                    f"belief_requirements[{index}].utility_weight",
                    minimum=-100,
                    maximum=100,
                ),
            }
            if "value" in raw:
                item["value"] = _json_safe(
                    raw["value"], f"belief_requirements[{index}].value"
                )
            normalized.append(item)
        return normalized

    def _normalize_permission(self, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise TypeError("permission must be an object")
        allowed = {
            "actor_keys",
            "faction_id",
            "requires_owned_by_actor",
            "owner_kind",
            "owner_id",
            "relationship_target_id",
            "minimum_trust",
            "max_travel_hours",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"permission has unknown keys: {sorted(unknown)}")
        result = dict(_json_safe(value, "permission"))
        if "actor_keys" in result:
            if not isinstance(result["actor_keys"], list):
                raise ValueError("permission.actor_keys must be a list")
            result["actor_keys"] = sorted(
                {
                    _validate_id(item, "permission.actor_keys")
                    for item in result["actor_keys"]
                }
            )
        if "faction_id" in result:
            result["faction_id"] = _validate_id(
                result["faction_id"], "permission.faction_id"
            )
        if "owner_kind" in result:
            result["owner_kind"] = _validate_kind(
                result["owner_kind"], "permission.owner_kind"
            )
        if "owner_id" in result:
            result["owner_id"] = _validate_id(result["owner_id"], "permission.owner_id")
        if "relationship_target_id" in result:
            result["relationship_target_id"] = _validate_id(
                result["relationship_target_id"], "permission.relationship_target_id"
            )
        if "minimum_trust" in result:
            result["minimum_trust"] = _finite(
                result["minimum_trust"],
                "permission.minimum_trust",
                minimum=-100,
                maximum=100,
            )
        if "max_travel_hours" in result:
            result["max_travel_hours"] = _finite(
                result["max_travel_hours"],
                "permission.max_travel_hours",
                minimum=0,
                maximum=100_000,
            )
        result["requires_owned_by_actor"] = bool(
            result.get("requires_owned_by_actor", False)
        )
        return result

    def _save_affordance_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        affordance_id: str,
        operator_id: str,
        *,
        provider: str = "stored",
        source_kind: str = "global",
        source_id: str | None = None,
        location_id: str | None = None,
        visibility: str = "public",
        actor_kinds: Iterable[str] = ("character", "npc"),
        bindings: Mapping[str, Any] | None = None,
        permission: Mapping[str, Any] | None = None,
        belief_requirements: list[Mapping[str, Any]] | None = None,
        base_utility: float = 0,
        value_modifiers: Mapping[str, Any] | None = None,
        enabled: bool = True,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        affordance_id = _validate_id(affordance_id, "affordance_id")
        operator_id = _validate_id(operator_id, "operator_id")
        provider = _validate_kind(provider, "provider")
        source_kind = _validate_kind(source_kind, "source_kind")
        source_id = (
            _validate_id(source_id, "source_id") if source_id is not None else None
        )
        location_id = (
            _validate_id(location_id, "location_id")
            if location_id is not None
            else None
        )
        visibility = str(visibility).strip().lower()
        if visibility not in _VISIBILITIES:
            raise ValueError(f"visibility must be one of {sorted(_VISIBILITIES)}")
        kinds = sorted({str(item).strip().lower() for item in actor_kinds})
        if not kinds or any(item not in _ACTOR_TABLES for item in kinds):
            raise ValueError("actor_kinds must contain character and/or npc")
        if not db.execute(
            "SELECT 1 FROM mechanism_operators WHERE campaign_id=? AND id=? AND enabled=1",
            (campaign_id, operator_id),
        ).fetchone():
            raise KeyError(f"unknown or disabled mechanism operator: {operator_id}")
        if not self._source_exists_db(db, campaign_id, source_kind, source_id):
            raise KeyError(f"unknown affordance source: {source_kind}:{source_id}")
        if location_id and not self._source_exists_db(
            db, campaign_id, "location", location_id
        ):
            raise KeyError(f"unknown location: {location_id}")
        clean_bindings = _json_safe(dict(bindings or {}), "bindings")
        clean_permission = self._normalize_permission(permission)
        clean_beliefs = self._normalize_belief_requirements(
            list(belief_requirements or [])
        )
        utility = _finite(base_utility, "base_utility", minimum=-1_000, maximum=1_000)
        clean_modifiers = _json_safe(dict(value_modifiers or {}), "value_modifiers")
        for key, value in clean_modifiers.items():
            _validate_kind(key, "value modifier key")
            clean_modifiers[key] = _finite(
                value, f"value_modifiers.{key}", minimum=-100, maximum=100
            )
        clean_metadata = _json_safe(dict(metadata or {}), "metadata")
        now = self.e._now()
        db.execute(
            """INSERT INTO agency_affordances(
                   campaign_id,id,provider,operator_id,source_kind,source_id,location_id,visibility,
                   actor_kinds_json,bindings_json,permission_json,belief_requirements_json,
                   base_utility,value_modifiers_json,enabled,metadata_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,id) DO UPDATE SET
                   provider=excluded.provider,operator_id=excluded.operator_id,
                   source_kind=excluded.source_kind,source_id=excluded.source_id,
                   location_id=excluded.location_id,visibility=excluded.visibility,
                   actor_kinds_json=excluded.actor_kinds_json,bindings_json=excluded.bindings_json,
                   permission_json=excluded.permission_json,
                   belief_requirements_json=excluded.belief_requirements_json,
                   base_utility=excluded.base_utility,value_modifiers_json=excluded.value_modifiers_json,
                   enabled=excluded.enabled,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
            (
                campaign_id,
                affordance_id,
                provider,
                operator_id,
                source_kind,
                source_id,
                location_id,
                visibility,
                self.e._dumps(kinds),
                self.e._dumps(clean_bindings),
                self.e._dumps(clean_permission),
                self.e._dumps(clean_beliefs),
                utility,
                self.e._dumps(clean_modifiers),
                int(bool(enabled)),
                self.e._dumps(clean_metadata),
                now,
            ),
        )
        return self._decode_affordance(
            db.execute(
                "SELECT * FROM agency_affordances WHERE campaign_id=? AND id=?",
                (campaign_id, affordance_id),
            ).fetchone()
        )

    def save_affordance(
        self, campaign_id: str, affordance_id: str, operator_id: str, **kwargs: Any
    ) -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            result = self._save_affordance_db(
                db, campaign_id, affordance_id, operator_id, **kwargs
            )
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_affordance_saved",
                f"Affordance saved: {affordance_id}",
                actor_id=affordance_id,
                payload={"affordance_id": affordance_id, "operator_id": operator_id},
            )
        return {**result, "revision": revision, "event_id": event_id}

    def remove_affordance(self, campaign_id: str, affordance_id: str) -> dict[str, Any]:
        affordance_id = _validate_id(affordance_id, "affordance_id")
        with self.e._write_db() as db:
            cursor = db.execute(
                "DELETE FROM agency_affordances WHERE campaign_id=? AND id=?",
                (campaign_id, affordance_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"unknown affordance: {affordance_id}")
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_affordance_removed",
                f"Affordance removed: {affordance_id}",
                actor_id=affordance_id,
            )
        return {
            "campaign_id": campaign_id,
            "id": affordance_id,
            "revision": revision,
            "event_id": event_id,
        }

    def _decode_affordance(
        self, row: sqlite3.Row | Mapping[str, Any]
    ) -> dict[str, Any]:
        result = dict(row)
        for field in (
            "actor_kinds",
            "bindings",
            "permission",
            "belief_requirements",
            "value_modifiers",
            "metadata",
        ):
            result[field] = self._loads(
                result.pop(field + "_json"),
                [] if field in {"actor_kinds", "belief_requirements"} else {},
            )
        result["enabled"] = bool(result["enabled"])
        result["base_utility"] = _finite(
            result["base_utility"], "stored base_utility", minimum=-1_000, maximum=1_000
        )
        return result

    def _stored_affordance_provider_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> Iterable[Mapping[str, Any]]:
        from .item_management import _OWNER as consumption_owner

        # Keep completed episodes for receipts and registration replay. Their
        # affordances and other actors' episodes cannot fill the live window.
        owner_sql = """COALESCE(json_extract(
            CASE WHEN json_valid(a.metadata_json) THEN a.metadata_json ELSE '{}' END,
            '$.owner'
        ),'')"""
        rows = db.execute(
            f"""SELECT a.* FROM agency_goals g
                JOIN agency_affordances a ON a.campaign_id=g.campaign_id
                  AND a.id >= 'item.consume.' || g.source_id || '.affordance.'
                  AND a.id <  'item.consume.' || g.source_id || '.affordance/'
                WHERE g.campaign_id=? AND g.actor_kind=? AND g.actor_id=?
                  AND g.source_kind='item_management' AND g.status='active'
                  AND a.enabled=1 AND {owner_sql}=?
                ORDER BY a.id LIMIT ?""",
            (campaign_id, actor_kind, actor_id, consumption_owner, MAX_AFFORDANCES),
        ).fetchall()
        if len(rows) < MAX_AFFORDANCES:
            rows.extend(db.execute(
                f"""SELECT a.* FROM agency_affordances a
                    WHERE a.campaign_id=? AND a.enabled=1 AND {owner_sql}!=?
                    ORDER BY a.id LIMIT ?""",
                (campaign_id, consumption_owner, MAX_AFFORDANCES - len(rows)),
            ).fetchall())
        return [self._decode_affordance(row) for row in rows]

    def _employment_affordance_provider_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        world_time: str | None = None,
    ) -> Iterable[Mapping[str, Any]]:
        if actor_kind != "npc" or self._creature_bound_db(db, campaign_id, actor_id):
            return []
        if not db.execute(
            "SELECT 1 FROM mechanism_operators WHERE campaign_id=? AND id=? AND enabled=1",
            (campaign_id, EMPLOYMENT_RESERVE_OPERATOR),
        ).fetchone():
            return []
        actor_key = self._actor_key(actor_kind, actor_id)
        effective_world_time = (
            _utc(world_time).isoformat()
            if world_time is not None
            else self._world_time_db(db, campaign_id)
        )
        life = NpcLifeKernel(self.e)
        candidates: list[dict[str, Any]] = []
        for job in life._employment_candidates_db(
            db, campaign_id, limit=MAX_AFFORDANCES
        ):
            advertisement = job.get("advertisement")
            if not isinstance(advertisement, Mapping):
                continue
            if set(advertisement) - {"visibility", "actor_keys"}:
                continue
            visibility = str(advertisement.get("visibility") or "private").lower()
            raw_keys = advertisement.get("actor_keys", [])
            if not isinstance(raw_keys, list):
                continue
            try:
                advertised_keys = {
                    _validate_id(value, "employment advertisement actor key")
                    for value in raw_keys
                }
            except (TypeError, ValueError):
                continue
            advertised = visibility == "public" or (
                visibility == "actor" and actor_key in advertised_keys
            )
            if not advertised:
                continue
            try:
                checked = life._reserve_job_preflight_db(
                    db,
                    campaign_id,
                    str(job["id"]),
                    actor_id,
                    world_time=effective_world_time,
                )
            except (KeyError, TypeError, ValueError):
                continue
            if checked.get("already_active") or checked.get("terms") is None:
                continue
            terms = checked["terms"]
            job_id = str(job["id"])
            candidates.append(
                {
                    "id": f"employment:reserve:{_digest({'job_id': job_id})[:24]}",
                    "operator_id": EMPLOYMENT_RESERVE_OPERATOR,
                    "source_kind": "job",
                    "source_id": job_id,
                    "location_id": str(job["location_id"]),
                    # Job records and reservation mechanics remain private even
                    # when an advertisement is publicly knowable in-world.
                    "visibility": "actor",
                    "actor_kinds": ["npc"],
                    "bindings": {"job": {"kind": "job", "id": job_id}},
                    "permission": {
                        "actor_keys": [actor_key],
                        "max_travel_hours": float(terms["max_commute_hours"]),
                    },
                    "base_utility": float(job["priority"]),
                    "metadata": {"employment": True},
                }
            )
        return candidates

    @staticmethod
    def _institution_mission_operator_id(campaign_id: str, policy_id: str) -> str:
        return "imop_" + _digest({"campaign_id": campaign_id, "policy_id": policy_id})[:24]

    @staticmethod
    def _institution_mission_goal_key(policy_id: str) -> str:
        return f"institution_mission.{policy_id}"

    def register_institution_mission_policy_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy_id: str,
        *,
        faction_id: str,
        role_id: str,
        objective_id: str,
        source_event_type: str,
        source_region: str,
        template_id: str,
        currency_key: str,
        amount: float,
        max_attempts: int,
        base_utility: float,
    ) -> dict[str, Any]:
        """Preauthorize one role-bound, faction-funded mission policy.

        The corresponding typed organization objective must explicitly request
        this policy's planning key; registering a policy never creates a goal.
        """
        policy_id = _validate_id(policy_id, "policy_id")
        faction_id = _validate_id(faction_id, "faction_id")
        role_id = _validate_id(role_id, "role_id")
        objective_id = _validate_id(objective_id, "objective_id")
        source_event_type = _validate_id(source_event_type, "source_event_type")
        source_region = _validate_id(source_region, "source_region")
        template_id = _validate_id(template_id, "template_id")
        currency_key = _validate_id(currency_key, "currency_key")
        if isinstance(amount, bool):
            raise TypeError("amount must be numeric")
        amount = _finite(amount, "amount", minimum=0.000000001, maximum=1_000_000_000)
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
            raise TypeError("max_attempts must be an integer")
        if not 1 <= max_attempts <= 32:
            raise ValueError("max_attempts must be 1..32")
        base_utility = _finite(base_utility, "base_utility", minimum=-1_000, maximum=1_000)
        if not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, source_region)).fetchone():
            raise KeyError("institution mission source_region must be an existing location")
        profile = db.execute(
            "SELECT state_json FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if not profile:
            raise KeyError("institution mission policy requires an organization profile")
        if not db.execute(
            "SELECT 1 FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone():
            raise KeyError("institution mission policy references an unknown organization role")
        if not db.execute(
            "SELECT 1 FROM institution_mission_templates WHERE campaign_id=? AND id=? AND active=1",
            (campaign_id, template_id),
        ).fetchone():
            raise KeyError("institution mission policy requires an active preauthorized template")
        state = self._loads(profile["state_json"], {})
        goal_key = self._institution_mission_goal_key(policy_id)
        objectives = state.get("agency_objectives") if isinstance(state, Mapping) else None
        if not isinstance(objectives, list) or not any(
            isinstance(item, Mapping)
            and str(item.get("id")) == objective_id
            and str(item.get("role_id")) == role_id
            and dict(item.get("desired_state") or {}).get(goal_key) is True
            for item in objectives
        ):
            raise ValueError("institution mission policy requires its typed role objective planning key")
        operator_id = self._institution_mission_operator_id(campaign_id, policy_id)
        target = {
            "faction_id": faction_id, "role_id": role_id, "objective_id": objective_id,
            "source_event_type": source_event_type, "source_region": source_region,
            "template_id": template_id, "currency_key": currency_key, "amount": amount,
            "max_attempts": max_attempts, "base_utility": base_utility, "operator_id": operator_id,
        }
        existing = db.execute(
            "SELECT * FROM agency_institution_mission_policies WHERE campaign_id=? AND id=?",
            (campaign_id, policy_id),
        ).fetchone()
        if existing:
            if any(existing[key] != value for key, value in target.items()):
                raise ValueError("institution mission policy is immutable")
            return dict(existing)
        count = int(db.execute(
            "SELECT COUNT(*) n FROM agency_institution_mission_policies WHERE campaign_id=?", (campaign_id,)
        ).fetchone()["n"])
        if count >= MAX_INSTITUTION_MISSION_POLICIES:
            raise ValueError("institution mission policy limit reached")
        operator = MechanismKernel(self.e)._save_operator_db(
            db,
            campaign_id,
            {
                "id": operator_id,
                "name": "Publish authorized public mission",
                "source_kind": "faction",
                "source_id": faction_id,
                "bindings": {"actor": {"kind": "npc"}},
                "effects": [{"op": "institution.mission.propose", "binding": "actor", "policy_id": policy_id}],
                "planning_effects": {goal_key: {"set": True}},
                "base_utility": base_utility,
                "cost_hours": 0,
                "tags": ["institution_mission"],
                "metadata": {"institution_mission_policy_id": policy_id},
            },
        )
        db.execute(
            """INSERT INTO agency_institution_mission_policies(
                   campaign_id,id,faction_id,role_id,objective_id,source_event_type,source_region,
                   template_id,currency_key,amount,max_attempts,base_utility,enabled,operator_id,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
            (campaign_id, policy_id, faction_id, role_id, objective_id, source_event_type,
             source_region, template_id, currency_key, amount, max_attempts, base_utility,
             operator["id"], self.e._now()),
        )
        return dict(db.execute(
            "SELECT * FROM agency_institution_mission_policies WHERE campaign_id=? AND id=?",
            (campaign_id, policy_id),
        ).fetchone())

    def _institution_mission_policy_db(
        self, db: sqlite3.Connection, campaign_id: str, policy_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM agency_institution_mission_policies WHERE campaign_id=? AND id=? AND enabled=1",
            (campaign_id, policy_id),
        ).fetchone()
        if not row:
            raise KeyError("unknown or disabled institution mission policy")
        return row

    def _institution_mission_actor_allowed_db(
        self, db: sqlite3.Connection, campaign_id: str, policy: sqlite3.Row, actor_id: str
    ) -> tuple[bool, str]:
        row = db.execute(
            """SELECT n.status,n.hp,n.location,n.faction_id,
                      r.holder_kind,r.holder_id,m.eligible_role_ids_json
               FROM npcs n JOIN organization_roles r
                 ON r.campaign_id=n.campaign_id AND r.holder_kind='npc' AND r.holder_id=n.id
               JOIN organization_memberships m ON m.campaign_id=n.campaign_id
                 AND m.faction_id=r.faction_id AND m.actor_kind='npc' AND m.actor_id=n.id AND m.status='active'
               WHERE n.campaign_id=? AND n.id=? AND r.faction_id=? AND r.id=?""",
            (campaign_id, actor_id, policy["faction_id"], policy["role_id"]),
        ).fetchone()
        if not row or str(row["status"]) != "alive" or int(row["hp"]) <= 0:
            return False, "actor_not_authorized"
        if str(row["faction_id"] or "") != str(policy["faction_id"]):
            return False, "actor_faction_not_authorized"
        eligible = self._loads(row["eligible_role_ids_json"], [])
        if not isinstance(eligible, list) or str(policy["role_id"]) not in eligible:
            return False, "actor_role_not_eligible"
        if str(row["location"]) != str(policy["source_region"]):
            return False, "actor_not_at_condition_region"
        return True, "ok"

    def _institution_mission_source_event_db(
        self, db: sqlite3.Connection, campaign_id: str, policy: sqlite3.Row, world_time: str
    ) -> sqlite3.Row | None:
        return db.execute(
            """SELECT e.* FROM events e
               WHERE e.campaign_id=? AND e.event_type=? AND e.region=?
                 AND e.sensitivity='PUBLIC' AND e.scope_type='WORLD' AND e.world_time<=?
                 AND NOT EXISTS (
                   SELECT 1 FROM institution_mission_proposals p
                   WHERE p.campaign_id=e.campaign_id AND p.template_id=? AND p.source_event_id=e.id
                 )
               ORDER BY e.id LIMIT 1""",
            (campaign_id, policy["source_event_type"], policy["source_region"], world_time, policy["template_id"]),
        ).fetchone()

    def _organization_mission_goal_active_db(
        self, db: sqlite3.Connection, campaign_id: str, policy: sqlite3.Row, actor_id: str
    ) -> bool:
        goal_key = self._institution_mission_goal_key(str(policy["id"]))
        rows = db.execute(
            """SELECT desired_state_json,metadata_json FROM agency_goals
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active' AND source_kind='organization'""",
            (campaign_id, actor_id),
        ).fetchall()
        for row in rows:
            desired = self._loads(row["desired_state_json"], {})
            metadata = self._loads(row["metadata_json"], {})
            origin = metadata.get("organization_origin") if isinstance(metadata, Mapping) else None
            if (
                isinstance(origin, Mapping)
                and str(origin.get("faction_id")) == str(policy["faction_id"])
                and str(origin.get("role_id")) == str(policy["role_id"])
                and str(origin.get("objective_id")) == str(policy["objective_id"])
                and isinstance(desired, Mapping)
                and desired.get(goal_key) is True
            ):
                return True
        return False

    def _institution_mission_affordance_provider_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, *, world_time: str | None = None
    ) -> Iterable[Mapping[str, Any]]:
        if actor_kind != "npc" or not self._table_exists_db(db, "agency_institution_mission_policies") or not self._table_exists_db(db, "institution_mission_proposals"):
            return []
        effective_time = _utc(world_time).isoformat() if world_time is not None else self._world_time_db(db, campaign_id)
        rows = db.execute(
            """SELECT * FROM agency_institution_mission_policies WHERE campaign_id=? AND enabled=1
               ORDER BY id LIMIT ?""",
            (campaign_id, MAX_INSTITUTION_MISSION_POLICIES),
        ).fetchall()
        candidates: list[dict[str, Any]] = []
        for policy in rows:
            allowed, _reason = self._institution_mission_actor_allowed_db(db, campaign_id, policy, actor_id)
            if not allowed or not self._organization_mission_goal_active_db(db, campaign_id, policy, actor_id):
                continue
            source = self._institution_mission_source_event_db(db, campaign_id, policy, effective_time)
            if not source:
                continue
            candidates.append({
                "id": "institution_mission:" + _digest({"policy": policy["id"], "source": int(source["id"])})[:24],
                "operator_id": str(policy["operator_id"]), "source_kind": "faction", "source_id": str(policy["faction_id"]),
                "location_id": str(policy["source_region"]), "visibility": "private", "actor_kinds": ["npc"],
                # Agency plans persist the candidate bindings and MOP accepts
                # only those persisted values. The policy operator requires
                # its acting NPC, so omitting this binding would leave a
                # plausible-looking plan that can never execute.
                "bindings": {"actor": {"kind": "npc", "id": actor_id}},
                "permission": {"actor_keys": [self._actor_key("npc", actor_id)], "faction_id": str(policy["faction_id"]), "max_travel_hours": 0},
                "base_utility": float(policy["base_utility"]), "metadata": {"institution_mission_policy_id": str(policy["id"]), "source_event_id": int(source["id"])},
            })
        return candidates

    def _institution_mission_effect_db(
        self, db: sqlite3.Connection, campaign_id: str, effect: Mapping[str, Any], bindings: Mapping[str, Any], *, phase: str, revision: int | None, world_time: str
    ) -> dict[str, Any]:
        if phase not in {"preflight", "apply"}:
            raise ValueError("invalid institution mission effect phase")
        actor = bindings.get(str(effect.get("binding") or ""))
        if not isinstance(actor, Mapping) or str(actor.get("kind")) != "npc":
            return {"passed": False, "reason_code": "invalid_actor"} if phase == "preflight" else (_ for _ in ()).throw(ValueError("institution mission requires an NPC actor binding"))
        policy = self._institution_mission_policy_db(db, campaign_id, _validate_id(effect.get("policy_id"), "policy_id"))
        actor_id = _validate_id(actor.get("id"), "actor_id")
        allowed, reason = self._institution_mission_actor_allowed_db(db, campaign_id, policy, actor_id)
        source = self._institution_mission_source_event_db(db, campaign_id, policy, world_time)
        if not allowed or source is None:
            code = reason if not allowed else "condition_missing"
            if phase == "preflight":
                return {"passed": False, "reason_code": code}
            raise ValueError(code)
        available = PoliticsKernel(self.e).available_resource_db(
            db, campaign_id, "currency", str(policy["currency_key"]), "faction", str(policy["faction_id"])
        )
        if available + 1e-9 < float(policy["amount"]):
            if phase == "preflight":
                return {"passed": False, "reason_code": "unfunded_patron"}
            raise ValueError("unfunded_patron")
        if phase == "preflight":
            return {"passed": True, "reason_code": "ok"}
        if revision is None:
            raise ValueError("institution mission apply requires a revision")
        proposal_id = "imp_" + _digest({"campaign": campaign_id, "policy": policy["id"], "source": int(source["id"])})[:24]
        proposal = InstitutionKernel(self.e).propose_mission_db(
            db, campaign_id, proposal_id, template_id=str(policy["template_id"]), source_event_id=int(source["id"]),
            patron_kind="faction", patron_id=str(policy["faction_id"]), currency_key=str(policy["currency_key"]), amount=float(policy["amount"]),
            bindings={"patron": f"faction:{policy['faction_id']}"}, revision=revision, when=world_time, max_attempts=int(policy["max_attempts"]),
        )
        return {"applied": True, "result": {"policy_id": str(policy["id"]), "proposal_id": proposal["id"], "source_event_id": int(source["id"]), "created": bool(proposal["created"])}}

    def _shortest_hours_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: str | None,
        goal: str | None,
        maximum: float,
    ) -> float | None:
        if not start or not goal:
            return None
        if start == goal:
            return 0.0
        rows = db.execute(
            "SELECT from_id,to_id,travel_hours FROM location_links WHERE campaign_id=? ORDER BY from_id,to_id",
            (campaign_id,),
        ).fetchall()
        adjacency: dict[str, list[tuple[str, float]]] = {}
        for row in rows:
            hours = _finite(
                row["travel_hours"], "stored travel_hours", minimum=0, maximum=100_000
            )
            adjacency.setdefault(str(row["from_id"]), []).append(
                (str(row["to_id"]), hours)
            )
        queue: list[tuple[float, str]] = [(0.0, start)]
        best = {start: 0.0}
        while queue:
            distance, node = heapq.heappop(queue)
            if distance != best.get(node) or distance > maximum:
                continue
            if node == goal:
                return distance
            for target, weight in adjacency.get(node, []):
                candidate = distance + weight
                if candidate <= maximum and candidate < best.get(target, math.inf):
                    best[target] = candidate
                    heapq.heappush(queue, (candidate, target))
        return None

    def _permission_allowed_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        actor: sqlite3.Row,
        candidate: Mapping[str, Any],
    ) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        permission = dict(candidate.get("permission") or {})
        actor_key = self._actor_key(actor_kind, actor_id)
        allowed_keys = set(permission.get("actor_keys") or [])
        if (
            allowed_keys
            and actor_key not in allowed_keys
            and actor_id not in allowed_keys
        ):
            reasons.append("actor is not permitted")
        faction_id = permission.get("faction_id")
        if faction_id and str(dict(actor).get("faction_id", "")) != str(faction_id):
            reasons.append("actor faction is not permitted")
        source_kind = str(candidate.get("source_kind") or "global")
        source_id = candidate.get("source_id")
        ownership = None
        if source_id and self._table_exists_db(db, "ownership"):
            ownership = db.execute(
                "SELECT owner_kind,owner_id FROM ownership WHERE campaign_id=? AND asset_kind=? AND asset_id=?",
                (campaign_id, source_kind, source_id),
            ).fetchone()
        if permission.get("requires_owned_by_actor") and (
            not ownership
            or ownership["owner_kind"] != actor_kind
            or ownership["owner_id"] != actor_id
        ):
            reasons.append("actor does not own the source")
        if permission.get("owner_kind") or permission.get("owner_id"):
            if not ownership:
                reasons.append("source has no required owner")
            elif (
                permission.get("owner_kind")
                and ownership["owner_kind"] != permission["owner_kind"]
            ):
                reasons.append("source owner kind does not match")
            elif (
                permission.get("owner_id")
                and ownership["owner_id"] != permission["owner_id"]
            ):
                reasons.append("source owner does not match")
        relationship_target = permission.get("relationship_target_id")
        if relationship_target:
            relation = db.execute(
                "SELECT trust FROM relationships WHERE campaign_id=? AND source_id=? AND target_id=?",
                (campaign_id, actor_id, relationship_target),
            ).fetchone()
            minimum = float(permission.get("minimum_trust", 0))
            if not relation or float(relation["trust"]) < minimum:
                reasons.append("relationship permission is not satisfied")
        return not reasons, reasons

    def _visibility_allowed_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        candidate: Mapping[str, Any],
    ) -> bool:
        visibility = str(candidate.get("visibility") or "private")
        if visibility == "public":
            return True
        source_kind = str(candidate.get("source_kind") or "global")
        source_id = candidate.get("source_id")
        permission = dict(candidate.get("permission") or {})
        actor_key = self._actor_key(actor_kind, actor_id)
        explicitly_allowed = actor_key in set(
            permission.get("actor_keys") or []
        ) or actor_id in set(permission.get("actor_keys") or [])
        if visibility == "actor":
            return explicitly_allowed or (
                source_kind == actor_kind and source_id == actor_id
            )
        if visibility == "private":
            return explicitly_allowed or bool(permission.get("requires_owned_by_actor"))
        if visibility == "undiscovered":
            if explicitly_allowed:
                return True
            if not source_id or not self._table_exists_db(db, "discoverables"):
                return False
            return (
                db.execute(
                    "SELECT 1 FROM discoverables WHERE campaign_id=? AND id=? AND revealed=1",
                    (campaign_id, source_id),
                ).fetchone()
                is not None
            )
        return False

    def _beliefs_eligible_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        requirements: list[Mapping[str, Any]],
    ) -> tuple[bool, float, list[str]]:
        believer_key = self._actor_key(actor_kind, actor_id)
        utility = 0.0
        reasons: list[str] = []
        for requirement in requirements:
            fact_id = str(requirement["fact_id"])
            row = db.execute(
                """SELECT belief_value_json,confidence,status FROM we4_beliefs
                   WHERE campaign_id=? AND believer_key=? AND fact_id=?""",
                (campaign_id, believer_key, fact_id),
            ).fetchone()
            if not row:
                reasons.append(f"missing belief: {fact_id}")
                continue
            confidence = _finite(
                row["confidence"], "stored belief confidence", minimum=0, maximum=1
            )
            if str(row["status"]) not in set(
                requirement.get("statuses") or ["believes"]
            ):
                reasons.append(f"belief status not allowed: {fact_id}")
                continue
            if confidence < float(requirement.get("min_confidence", 0.5)):
                reasons.append(f"belief confidence too low: {fact_id}")
                continue
            if "value" in requirement:
                stored = self._loads(row["belief_value_json"], None)
                if _canonical(stored) != _canonical(requirement["value"]):
                    reasons.append(f"belief value does not match: {fact_id}")
                    continue
            utility += confidence * float(requirement.get("utility_weight", 0))
        return not reasons, utility, reasons

    def _personality_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str
    ) -> dict[str, float]:
        rows = db.execute(
            """SELECT value_key,weight FROM agency_personality_values
               WHERE campaign_id=? AND actor_kind=? AND actor_id=? ORDER BY value_key""",
            (campaign_id, actor_kind, actor_id),
        ).fetchall()
        return {
            str(row["value_key"]): _finite(
                row["weight"], "stored personality weight", minimum=-10, maximum=10
            )
            for row in rows
        }

    def _evaluate_candidate_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        candidate: Mapping[str, Any],
        *,
        world_time: str | None = None,
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_kind, actor_id)
        reasons: list[str] = []
        if str(actor["status"]) != "alive":
            reasons.append("actor is not alive")
        if actor_kind not in set(candidate.get("actor_kinds") or []):
            reasons.append("actor kind is not supported")
        source_kind = str(candidate.get("source_kind") or "global")
        source_id = candidate.get("source_id")
        if not self._source_exists_db(db, campaign_id, source_kind, source_id):
            reasons.append("affordance source no longer exists")
        if not self._visibility_allowed_db(
            db, campaign_id, actor_kind, actor_id, candidate
        ):
            reasons.append("affordance is not visible")
        permitted, permission_reasons = self._permission_allowed_db(
            db, campaign_id, actor_kind, actor_id, actor, candidate
        )
        if not permitted:
            reasons.extend(permission_reasons)
        target_location = candidate.get("location_id") or self._source_location_db(
            db, campaign_id, source_kind, source_id
        )
        travel_hours = 0.0
        if target_location and str(target_location) != str(actor["location"]):
            maximum = float(
                (candidate.get("permission") or {}).get("max_travel_hours", 0)
            )
            distance = self._shortest_hours_db(
                db, campaign_id, str(actor["location"]), str(target_location), maximum
            )
            if distance is None:
                reasons.append("affordance location is not reachable")
            else:
                travel_hours = distance
        beliefs_ok, belief_utility, belief_reasons = self._beliefs_eligible_db(
            db,
            campaign_id,
            actor_kind,
            actor_id,
            list(candidate.get("belief_requirements") or []),
        )
        if not beliefs_ok:
            reasons.extend(belief_reasons)
        operator_id = str(candidate.get("operator_id") or "")
        try:
            mechanism = MechanismKernel(self.e)
            operator = mechanism._get_operator_db(db, campaign_id, operator_id)
            bindings = dict(candidate.get("bindings") or {})
            bindings["actor"] = {"kind": actor_kind, "id": actor_id}
            _context, mop_evaluation = mechanism._evaluate_db(
                db,
                campaign_id,
                operator,
                bindings,
                world_time=world_time,
            )
            if not mop_evaluation["eligible"]:
                reasons.append("mechanism preconditions are not satisfied")
        except (KeyError, PermissionError, ValueError) as exc:
            reasons.append(f"mechanism validation failed: {type(exc).__name__}")
            operator = None
        utility = float(candidate.get("base_utility", 0)) + belief_utility
        if operator is not None:
            utility += float(operator.get("base_utility", 0))
        personality = self._personality_db(db, campaign_id, actor_kind, actor_id)
        for value_key, multiplier in dict(
            candidate.get("value_modifiers") or {}
        ).items():
            utility += personality.get(value_key, 0.0) * float(multiplier)
        utility -= travel_hours
        return {
            "eligible": not reasons,
            "reasons": sorted(set(reasons)),
            "utility": round(utility, 8),
            "travel_hours": round(travel_hours, 8),
            "operator": operator,
        }

    def _normalize_provider_candidate(
        self,
        name: str,
        raw: Mapping[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise TypeError(f"agency provider {name} returned a non-object")
        candidate = dict(raw)
        candidate["id"] = _validate_id(
            candidate.get("id"), f"agency provider {name} id"
        )
        candidate["operator_id"] = _validate_id(
            candidate.get("operator_id"), f"agency provider {name} operator_id"
        )
        candidate.setdefault("provider", name)
        candidate.setdefault("source_kind", "global")
        candidate.setdefault("source_id", None)
        candidate.setdefault("location_id", None)
        candidate.setdefault("visibility", "private")
        candidate.setdefault("actor_kinds", ["character", "npc"])
        candidate.setdefault("bindings", {})
        candidate.setdefault("permission", {})
        candidate.setdefault("belief_requirements", [])
        candidate.setdefault("base_utility", 0.0)
        candidate.setdefault("value_modifiers", {})
        candidate.setdefault("metadata", {})
        candidate["provider"] = _validate_kind(candidate["provider"], "provider")
        candidate["source_kind"] = _validate_kind(
            candidate["source_kind"], "source_kind"
        )
        if candidate["source_id"] is not None:
            candidate["source_id"] = _validate_id(candidate["source_id"], "source_id")
        if candidate["location_id"] is not None:
            candidate["location_id"] = _validate_id(
                candidate["location_id"], "location_id"
            )
        candidate["visibility"] = str(candidate["visibility"]).strip().lower()
        if candidate["visibility"] not in _VISIBILITIES:
            raise ValueError("provider affordance has invalid visibility")
        kinds = sorted({str(item).strip().lower() for item in candidate["actor_kinds"]})
        if not kinds or any(item not in _ACTOR_TABLES for item in kinds):
            raise ValueError("provider affordance has invalid actor_kinds")
        candidate["actor_kinds"] = kinds
        candidate["bindings"] = _json_safe(candidate["bindings"], "provider bindings")
        candidate["permission"] = self._normalize_permission(candidate["permission"])
        candidate["belief_requirements"] = self._normalize_belief_requirements(
            candidate["belief_requirements"]
        )
        candidate["base_utility"] = _finite(
            candidate["base_utility"],
            "provider base_utility",
            minimum=-1_000,
            maximum=1_000,
        )
        candidate["value_modifiers"] = _json_safe(
            candidate["value_modifiers"], "provider value_modifiers"
        )
        for value_key, multiplier in candidate["value_modifiers"].items():
            _validate_kind(value_key, "provider value modifier key")
            candidate["value_modifiers"][value_key] = _finite(
                multiplier,
                f"provider value modifier {value_key}",
                minimum=-100,
                maximum=100,
            )
        candidate["metadata"] = _json_safe(candidate["metadata"], "provider metadata")
        return candidate

    def _provider_candidates_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        provider_failures: list[dict[str, str]] | None = None,
        world_time: str | None = None,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        provider_names = [
            "stored",
            *sorted(name for name in self._providers if name != "stored"),
        ]
        for name in provider_names:
            provider = self._providers[name]
            local: list[dict[str, Any]] = []
            local_ids: set[str] = set()
            try:
                if (
                    getattr(provider, "__self__", None) is self
                    and getattr(provider, "__func__", None)
                    in {
                        AgencyKernel._employment_affordance_provider_db,
                        AgencyKernel._institution_mission_affordance_provider_db,
                    }
                ):
                    provided = provider(
                        db,
                        campaign_id,
                        actor_kind,
                        actor_id,
                        world_time=world_time,
                    )
                else:
                    provided = provider(db, campaign_id, actor_kind, actor_id)
                for raw in provided:
                    candidate = self._normalize_provider_candidate(name, raw)
                    candidate_id = str(candidate["id"])
                    if candidate_id in seen or candidate_id in local_ids:
                        raise ValueError(
                            f"duplicate affordance id from providers: {candidate_id}"
                        )
                    local_ids.add(candidate_id)
                    local.append(candidate)
                    if len(candidates) + len(local) > MAX_AFFORDANCES:
                        raise ValueError("too many affordances returned by providers")
            except Exception as exc:
                if name == "stored":
                    raise
                if (
                    provider_failures is not None
                    and len(provider_failures) < MAX_PROVIDER_FAILURES_PER_ACTOR_STEP
                ):
                    provider_failures.append(
                        {
                            "provider": name,
                            "code": "provider_failed",
                            "error_type": type(exc).__name__,
                        }
                    )
                continue
            candidates.extend(local)
            seen.update(local_ids)
        return candidates

    def _discover_affordances_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        include_private: bool = True,
        provider_failures: list[dict[str, str]] | None = None,
        world_time: str | None = None,
    ) -> list[dict[str, Any]]:
        self._actor_db(db, campaign_id, actor_kind, actor_id)
        available: list[dict[str, Any]] = []
        for candidate in self._provider_candidates_db(
            db,
            campaign_id,
            actor_kind,
            actor_id,
            provider_failures=provider_failures,
            world_time=world_time,
        ):
            if not include_private and candidate.get("visibility") != "public":
                continue
            evaluation = self._evaluate_candidate_db(
                db,
                campaign_id,
                actor_kind,
                actor_id,
                candidate,
                world_time=world_time,
            )
            if not evaluation["eligible"]:
                continue
            bindings = dict(candidate.get("bindings") or {})
            bindings["actor"] = {"kind": actor_kind, "id": actor_id}
            available.append(
                {
                    **candidate,
                    "bindings": bindings,
                    "utility": evaluation["utility"],
                    "travel_hours": evaluation["travel_hours"],
                    "operator": evaluation["operator"],
                }
            )
        available.sort(key=lambda item: (-float(item["utility"]), str(item["id"])))
        return available

    def discover_affordances(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> list[dict[str, Any]]:
        with self.e._db() as db:
            values = self._discover_affordances_db(
                db, campaign_id, actor_kind, actor_id
            )
        return [self._private_affordance_projection(item) for item in values]

    @staticmethod
    def _public_affordance_profile_ok(
        candidate: Mapping[str, Any], operator: Mapping[str, Any]
    ) -> bool:
        """Admit only the generated investigation transition reviewed for players.

        Public visibility is not execution authority. In particular, this
        rejects generic MOP bindings, costs, emits, expression-derived effect
        values, and world-state scope overrides even when an author happened to
        make the surrounding affordance visible.
        """

        metadata = candidate.get("metadata")
        namespace = (
            str(metadata.get("generated_namespace") or "")
            if isinstance(metadata, Mapping)
            else ""
        )
        if not namespace or not _ID_RE.fullmatch(namespace):
            return False
        if not re.fullmatch(
            rf"{re.escape(namespace)}__affordance_investigate_[0-9]{{2}}",
            str(candidate.get("id") or ""),
        ):
            return False
        try:
            candidate_utility = float(candidate.get("base_utility"))
        except (TypeError, ValueError):
            return False
        if (
            candidate.get("visibility") != "public"
            or str(candidate.get("source_kind") or "") != "location"
            or not candidate.get("source_id")
            or str(candidate.get("source_id")) != str(candidate.get("location_id"))
            or dict(candidate.get("bindings") or {})
            or sorted(candidate.get("actor_kinds") or []) != ["character", "npc"]
            or dict(candidate.get("permission") or {})
            != {"max_travel_hours": 24.0, "requires_owned_by_actor": False}
            or list(candidate.get("belief_requirements") or [])
            or dict(candidate.get("value_modifiers") or {})
            != {"curiosity": 0.2, "duty": 0.1}
            or set(metadata) != {"generated_namespace"}
            or not 0.1 <= candidate_utility <= 0.4
            or not math.isclose(
                candidate_utility, round(candidate_utility, 2), abs_tol=1e-12
            )
        ):
            return False

        operator_metadata = operator.get("metadata")
        if not isinstance(operator_metadata, Mapping) or str(
            operator_metadata.get("generated_namespace") or ""
        ) != namespace:
            return False
        if (
            str(operator.get("id") or "") != f"{namespace}__operator_investigate"
            or str(operator.get("name") or "") != "Investigate local concerns"
            or str(operator.get("source_kind") or "global") != "global"
            or operator.get("source_id") is not None
            or list(operator.get("preconditions") or [])
            or list(operator.get("costs") or [])
            or list(operator.get("emits") or [])
            or list(operator.get("considerations") or [])
            or dict(operator.get("planning_preconditions") or {})
            or dict(operator.get("planning_effects") or {})
            != {f"{namespace}_investigated": True}
        ):
            return False
        binding_specs = operator.get("bindings")
        if not isinstance(binding_specs, Mapping) or set(binding_specs) != {"actor"}:
            return False
        actor_spec = binding_specs.get("actor")
        if not isinstance(actor_spec, Mapping) or set(actor_spec) != {"required", "kinds"}:
            return False
        if actor_spec.get("required") is not True or sorted(actor_spec.get("kinds") or []) != [
            "character",
            "npc",
        ]:
            return False
        effects = operator.get("effects")
        if not isinstance(effects, list) or len(effects) != 1:
            return False
        effect = effects[0]
        return bool(
            isinstance(effect, Mapping)
            and set(effect) == {"op", "key", "value", "reason"}
            and effect.get("op") == "world_state.set"
            and effect.get("key") == f"{namespace}_investigated"
            and effect.get("value") is True
            and effect.get("reason") == "procedural agency investigation"
        )

    def _public_affordance_quote_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        affordance_id: str,
    ) -> dict[str, Any]:
        """Resolve a player affordance without returning private diagnostics."""

        if str(actor_kind).lower() != "character":
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_CHARACTER_REQUIRED")
        try:
            affordance_id = _validate_id(affordance_id, "affordance_id")
        except (TypeError, ValueError) as exc:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_ID_INVALID") from exc
        actor = self._actor_db(db, campaign_id, "character", actor_id)
        if not self._actor_alive(actor):
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        row = db.execute(
            """SELECT * FROM agency_affordances
               WHERE campaign_id=? AND id=? AND enabled=1 AND provider='stored'""",
            (campaign_id, affordance_id),
        ).fetchone()
        if row is None:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        candidate = self._normalize_provider_candidate(
            "stored", self._decode_affordance(row)
        )
        if candidate.get("visibility") not in {"public", "actor"}:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        evaluation = self._evaluate_candidate_db(
            db, campaign_id, "character", actor_id, candidate
        )
        target_location = candidate.get("location_id") or self._source_location_db(
            db,
            campaign_id,
            str(candidate.get("source_kind") or "global"),
            candidate.get("source_id"),
        )
        operator = evaluation.get("operator")
        if (
            not evaluation.get("eligible")
            or target_location is None
            or str(target_location) != str(actor["location"])
            or not isinstance(operator, Mapping)
            or not self._public_affordance_profile_ok(candidate, operator)
        ):
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        cost_hours = operator.get("cost_hours")
        if isinstance(cost_hours, bool):
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        try:
            hours = float(cost_hours)
        except (TypeError, ValueError) as exc:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE") from exc
        minutes = int(math.ceil(hours * 60)) if math.isfinite(hours) else -1
        if not 0 <= minutes <= MAX_PUBLIC_AFFORDANCE_MINUTES:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
        return {
            "affordance_id": affordance_id,
            "operator_id": str(operator["id"]),
            "cost_minutes": minutes,
            "profile": PUBLIC_AFFORDANCE_PROFILE,
        }

    def public_affordance_quote(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        affordance_id: str,
    ) -> dict[str, Any]:
        with self.e._db() as db:
            return self._public_affordance_quote_db(
                db, campaign_id, actor_kind, actor_id, affordance_id
            )

    def _public_investigation_discovery_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        """Return bounded public infrastructure observed at the actor's location.

        Investigation is a read model, not a second authority. It exposes only
        active public records and never promotes aggregate needs into facts or
        invents buildings that have no construction receipt.
        """

        actor = self._actor_db(db, campaign_id, "character", actor_id)
        location_id = str(actor["location"] or "")
        if not location_id:
            return {
                "contract_version": "WE-INVESTIGATION-RESULT-1.0",
                "location_id": None,
                "markets": [],
                "services": [],
                "discovered_count": 0,
                "observed_count": 0,
                "outcome": "no_new_discoveries",
            }
        location = db.execute(
            "SELECT name FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        infrastructure = public_local_infrastructure_db(
            self.e, db, campaign_id, location_id
        )
        markets = infrastructure["markets"]
        services = infrastructure["services"]
        return {
            "contract_version": "WE-INVESTIGATION-RESULT-1.0",
            "location_id": location_id,
            "location_name": str(location["name"]) if location is not None else location_id,
            "markets": markets,
            "services": services,
            # These same public records are already exposed in player_scene.
            # Re-reading a directory is not a knowledge acquisition or discovery.
            "discovered_count": 0,
            "observed_count": len(markets) + len(services),
            "outcome": "no_new_discoveries",
        }

    def execute_public_affordance(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        affordance_id: str,
        *,
        server_execution_key: str,
    ) -> dict[str, Any]:
        if not isinstance(server_execution_key, str) or not server_execution_key:
            raise PublicAffordanceError("PUBLIC_AFFORDANCE_SERVER_KEY_REQUIRED")
        from .action_references import interaction_block_db

        with self.e._write_db() as db:
            if interaction_block_db(self.e, db, campaign_id, actor_id, "agency.affordance.execute"):
                raise PublicAffordanceError("PUBLIC_AFFORDANCE_NOT_AVAILABLE")
            quote = self._public_affordance_quote_db(
                db, campaign_id, actor_kind, actor_id, affordance_id
            )
            execution = MechanismKernel(self.e).execute_operator_db(
                db,
                campaign_id,
                quote["operator_id"],
                bindings={"actor": {"kind": "character", "id": actor_id}},
                idempotency_key=server_execution_key,
                execution_scope="public_affordance",
            )
            discovery = self._public_investigation_discovery_db(
                db, campaign_id, actor_id
            )
        return {
            "contract_version": PUBLIC_AFFORDANCE_CONTRACT_VERSION,
            "success": True,
            "affordance_id": quote["affordance_id"],
            "cost_minutes": quote["cost_minutes"],
            "profile": quote["profile"],
            "executed": bool(execution.get("executed")),
            "idempotent_replay": bool(execution.get("idempotent_replay")),
            "discovery": discovery,
        }

    def evaluate_affordance(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        affordance_id: str,
    ) -> dict[str, Any]:
        affordance_id = _validate_id(affordance_id, "affordance_id")
        with self.e._db() as db:
            candidate = next(
                (
                    item
                    for item in self._provider_candidates_db(
                        db, campaign_id, actor_kind, actor_id
                    )
                    if item["id"] == affordance_id
                ),
                None,
            )
            if candidate is None:
                raise KeyError(f"unknown affordance: {affordance_id}")
            result = self._evaluate_candidate_db(
                db, campaign_id, actor_kind, actor_id, candidate
            )
        return {
            "campaign_id": campaign_id,
            "actor": {"kind": actor_kind, "id": actor_id},
            "affordance_id": affordance_id,
            "eligible": result["eligible"],
            "reasons": result["reasons"],
            "utility": result["utility"],
            "travel_hours": result["travel_hours"],
        }

    @staticmethod
    def _private_affordance_projection(item: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": item["id"],
            "operator_id": item["operator_id"],
            "source": {"kind": item.get("source_kind"), "id": item.get("source_id")},
            "location_id": item.get("location_id"),
            "visibility": item.get("visibility"),
            "bindings": _json_safe(item.get("bindings") or {}, "bindings"),
            "utility": float(item.get("utility", 0)),
            "travel_hours": float(item.get("travel_hours", 0)),
            "metadata": _json_safe(item.get("metadata") or {}, "metadata"),
        }

    def _world_time_db(self, db: sqlite3.Connection, campaign_id: str) -> str:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return str(row["world_time"])

    def _save_goal_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal_id: str,
        actor_kind: str,
        actor_id: str,
        desired_state: Mapping[str, Any],
        *,
        description: str = "",
        initial_state: Mapping[str, Any] | None = None,
        priority: float = 0,
        status: str = "active",
        source_kind: str = "authored",
        source_id: str | None = None,
        visibility: str = "private",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        goal_id = _validate_id(goal_id, "goal_id")
        actor_kind = str(actor_kind).lower()
        actor_id = _validate_id(actor_id, "actor_id")
        self._actor_db(db, campaign_id, actor_kind, actor_id)
        desired = _json_safe(dict(desired_state), "desired_state")
        if not desired:
            raise ValueError("desired_state must not be empty")
        initial = _json_safe(dict(initial_state or {}), "initial_state")
        priority_value = _finite(priority, "priority", minimum=-1_000, maximum=1_000)
        status = str(status).lower()
        if status not in _GOAL_STATUSES:
            raise ValueError(f"invalid goal status: {status}")
        source_kind = _validate_kind(source_kind, "source_kind")
        source_id = (
            _validate_id(source_id, "source_id") if source_id is not None else None
        )
        visibility = str(visibility).lower()
        if visibility not in {"public", "private"}:
            raise ValueError("goal visibility must be public or private")
        now = self.e._now()
        world_time = self._world_time_db(db, campaign_id)
        db.execute(
            """INSERT INTO agency_goals(
                   campaign_id,id,actor_kind,actor_id,description,desired_state_json,initial_state_json,
                   priority,status,source_kind,source_id,visibility,metadata_json,created_world_time,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,id) DO UPDATE SET
                   actor_kind=excluded.actor_kind,actor_id=excluded.actor_id,description=excluded.description,
                   desired_state_json=excluded.desired_state_json,initial_state_json=excluded.initial_state_json,
                   priority=excluded.priority,status=excluded.status,source_kind=excluded.source_kind,
                   source_id=excluded.source_id,visibility=excluded.visibility,
                   metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
            (
                campaign_id,
                goal_id,
                actor_kind,
                actor_id,
                str(description)[:1_000],
                self.e._dumps(desired),
                self.e._dumps(initial),
                priority_value,
                status,
                source_kind,
                source_id,
                visibility,
                self.e._dumps(_json_safe(dict(metadata or {}), "metadata")),
                world_time,
                now,
            ),
        )
        return self._decode_goal(
            db.execute(
                "SELECT * FROM agency_goals WHERE campaign_id=? AND id=?",
                (campaign_id, goal_id),
            ).fetchone()
        )

    def save_goal(
        self,
        campaign_id: str,
        goal_id: str,
        actor_kind: str,
        actor_id: str,
        desired_state: Mapping[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        with self.e._write_db() as db:
            goal = self._save_goal_db(
                db, campaign_id, goal_id, actor_kind, actor_id, desired_state, **kwargs
            )
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_goal_saved",
                f"Agency goal saved: {goal_id}",
                actor_id=actor_id,
                payload={"goal_id": goal_id, "actor_kind": actor_kind},
            )
        return {**goal, "revision": revision, "event_id": event_id}

    def _decode_goal(self, row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        result = dict(row)
        for field in ("desired_state", "initial_state", "metadata"):
            result[field] = self._loads(result.pop(field + "_json"), {})
        result["priority"] = _finite(
            result["priority"], "stored goal priority", minimum=-1_000, maximum=1_000
        )
        return result

    def _belief_state_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str
    ) -> dict[str, Any]:
        rows = db.execute(
            """SELECT fact_id,belief_value_json,confidence,status FROM we4_beliefs
               WHERE campaign_id=? AND believer_key=? ORDER BY fact_id""",
            (campaign_id, self._actor_key(actor_kind, actor_id)),
        ).fetchall()
        state: dict[str, Any] = {}
        for row in rows:
            confidence = _finite(
                row["confidence"], "stored belief confidence", minimum=0, maximum=1
            )
            if row["status"] != "believes" or confidence < 0.5:
                continue
            value = self._loads(row["belief_value_json"], None)
            state[str(row["fact_id"])] = value
            state[f"belief:{row['fact_id']}"] = value
        return state

    def _planning_state_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal: Mapping[str, Any],
        *,
        world_time: str | None = None,
    ) -> dict[str, Any]:
        actor_kind, actor_id = str(goal["actor_kind"]), str(goal["actor_id"])
        state = self._belief_state_db(db, campaign_id, actor_kind, actor_id)
        # Trusted authoring may supply non-epistemic symbolic state. It never
        # replaces a structured belief with a legacy or world-fact value.
        known_fact_ids = {
            str(fact["fact_id"])
            for fact in db.execute(
                "SELECT fact_id FROM we4_facts WHERE campaign_id=?", (campaign_id,)
            ).fetchall()
        }
        for key, value in dict(goal["initial_state"]).items():
            fact_key = key.split(":", 1)[1] if key.startswith("belief:") else key
            if actor_kind == "npc" and fact_key in known_fact_ids and key not in state:
                continue
            if key not in state:
                state[key] = value
        employment_key_used = "employment_reserved" in goal["desired_state"] or (
            "employment_reserved" in goal["initial_state"]
        )
        if actor_kind == "npc" and employment_key_used:
            effective_world_time = (
                _utc(world_time).isoformat()
                if world_time is not None
                else self._world_time_db(db, campaign_id)
            )
            state["employment_reserved"] = (
                db.execute(
                    """SELECT 1 FROM npc_job_reservations r
                       JOIN npc_jobs j
                         ON j.campaign_id=r.campaign_id AND j.id=r.job_id
                       WHERE r.campaign_id=? AND r.npc_id=? AND r.status='active'
                         AND (r.expires_world_time IS NULL OR r.expires_world_time>?)
                         AND json_type(j.metadata_json,'$.employment_terms')='object'
                       LIMIT 1""",
                    (campaign_id, actor_id, effective_world_time),
                ).fetchone()
                is not None
            )
        return state

    @staticmethod
    def _planning_input_signatures(
        goal: Mapping[str, Any],
        state: Mapping[str, Any],
        available: Iterable[Mapping[str, Any]],
    ) -> tuple[str, str]:
        goal_signature = _digest(
            {
                "desired_state": dict(goal["desired_state"]),
                "initial_state": dict(goal["initial_state"]),
            }
        )
        # Only inputs consumed by the bounded planner participate. Wall-clock
        # timestamps, revisions, emotions, and unrelated event cursors must not
        # make a backed-off goal look newly reachable every boundary.
        actions = []
        for candidate in available:
            operator = candidate.get("operator") or {}
            effects = dict(operator.get("planning_effects") or {})
            if not effects:
                continue
            actions.append(
                {
                    "id": str(candidate["id"]),
                    "operator_id": str(candidate["operator_id"]),
                    "bindings": dict(candidate.get("bindings") or {}),
                    "preconditions": dict(operator.get("planning_preconditions") or {}),
                    "effects": effects,
                    "cost": max(0.0, float(operator.get("cost_hours", 0))),
                }
            )
        actions.sort(key=lambda item: item["id"])
        # Backward-chain from the desired state. An eligible action unrelated
        # to this goal must not reset its retry backoff; a newly available
        # direct action or prerequisite chain must reset it immediately.
        relevant_state_keys = set(dict(goal["desired_state"]))
        relevant_action_ids: set[str] = set()
        for _ in range(MAX_PLAN_DEPTH):
            changed = False
            for action in actions:
                if action["id"] in relevant_action_ids:
                    continue
                if not relevant_state_keys.intersection(action["effects"]):
                    continue
                relevant_action_ids.add(action["id"])
                before = len(relevant_state_keys)
                relevant_state_keys.update(action["preconditions"])
                changed = changed or len(relevant_state_keys) != before
            if not changed:
                break
        relevant_actions = [
            action for action in actions if action["id"] in relevant_action_ids
        ]
        relevant_state = {
            key: state[key] for key in sorted(relevant_state_keys) if key in state
        }
        opportunity_signature = _digest(
            {"state": relevant_state, "actions": relevant_actions}
        )
        return goal_signature, opportunity_signature

    def _set_goal_activation_metadata_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal_id: str,
        activation: Mapping[str, Any],
    ) -> None:
        row = db.execute(
            "SELECT metadata_json FROM agency_goals WHERE campaign_id=? AND id=?",
            (campaign_id, goal_id),
        ).fetchone()
        if not row:
            raise KeyError(f"unknown agency goal: {goal_id}")
        metadata = self._loads(row["metadata_json"], {})
        if not isinstance(metadata, Mapping):
            metadata = {}
        merged = dict(metadata)
        merged["scheduler_activation"] = _json_safe(
            dict(activation), "scheduler activation"
        )
        db.execute(
            "UPDATE agency_goals SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(merged), self.e._now(), campaign_id, goal_id),
        )

    def _create_plan_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal_id: str,
        *,
        replan_count: int = 0,
        world_time: str | None = None,
        available: Iterable[Mapping[str, Any]] | None = None,
        planning_state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM agency_goals WHERE campaign_id=? AND id=?",
            (campaign_id, goal_id),
        ).fetchone()
        if not row:
            raise KeyError(f"unknown agency goal: {goal_id}")
        goal = self._decode_goal(row)
        if goal["status"] != "active":
            raise ValueError("only an active goal can be planned")
        actor_kind, actor_id = str(goal["actor_kind"]), str(goal["actor_id"])
        state = (
            dict(planning_state)
            if planning_state is not None
            else self._planning_state_db(db, campaign_id, goal, world_time=world_time)
        )
        available_values = (
            list(available)
            if available is not None
            else self._discover_affordances_db(
                db, campaign_id, actor_kind, actor_id, world_time=world_time
            )
        )
        planning_actions: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        for raw_candidate in available_values:
            candidate = dict(raw_candidate)
            operator = candidate.get("operator") or {}
            effects = dict(operator.get("planning_effects") or {})
            if not effects:
                continue
            action = {
                "id": candidate["id"],
                "preconditions": dict(operator.get("planning_preconditions") or {}),
                "effects": effects,
                "cost": max(0.0, float(operator.get("cost_hours", 0))),
            }
            planning_actions.append(action)
            by_id[str(candidate["id"])] = candidate
        result = NpcLifeKernel.plan(
            state,
            dict(goal["desired_state"]),
            planning_actions,
            max_depth=MAX_PLAN_DEPTH,
            max_expanded=MAX_PLAN_EXPANDED,
        )
        if not result.get("found"):
            raise ValueError("no eligible bounded plan satisfies the goal")
        plan_affordances = [str(item) for item in result.get("plan") or []]
        effective_replan_count = min(100, max(0, int(replan_count)))
        material = {
            "actor": [actor_kind, actor_id],
            "goal_id": goal_id,
            "state": state,
            "desired": goal["desired_state"],
            "affordances": [
                {
                    "id": item,
                    "operator_id": by_id[item]["operator_id"],
                    "bindings": by_id[item]["bindings"],
                }
                for item in plan_affordances
            ],
            "replan_count": effective_replan_count,
        }
        while True:
            material["replan_count"] = effective_replan_count
            plan_digest = _digest(material)
            plan_id = _validate_id(f"plan:{goal_id}:{plan_digest[:20]}", "plan_id")
            existing = db.execute(
                "SELECT * FROM agency_plans WHERE campaign_id=? AND id=?",
                (campaign_id, plan_id),
            ).fetchone()
            if not existing:
                break
            if str(existing["status"]) == "active":
                return self._decode_plan_db(db, existing)
            if effective_replan_count >= 100:
                raise ValueError("agency plan retry limit reached")
            effective_replan_count = min(
                100, max(effective_replan_count + 1, int(existing["replan_count"]) + 1)
            )
        db.execute(
            """UPDATE agency_plans SET status='replanned',updated_at=?
               WHERE campaign_id=? AND goal_id=? AND status='active'""",
            (self.e._now(), campaign_id, goal_id),
        )
        created_world_time = (
            _utc(world_time).isoformat()
            if world_time is not None
            else self._world_time_db(db, campaign_id)
        )
        now = self.e._now()
        db.execute(
            """INSERT INTO agency_plans(
                   campaign_id,id,actor_kind,actor_id,goal_id,status,current_step,replan_count,
                   plan_digest,planner_json,created_world_time,updated_at)
               VALUES(?,?,?,?,?,'active',0,?,?,?,?,?)""",
            (
                campaign_id,
                plan_id,
                actor_kind,
                actor_id,
                goal_id,
                effective_replan_count,
                plan_digest,
                self.e._dumps(
                    {
                        "planner": "bounded_goap",
                        "expanded": int(result.get("expanded", 0)),
                        "depth": int(result.get("depth", len(plan_affordances))),
                        "cost": float(result.get("cost", 0)),
                    }
                ),
                created_world_time,
                now,
            ),
        )
        for index, affordance_id in enumerate(plan_affordances):
            candidate = by_id[affordance_id]
            db.execute(
                """INSERT INTO agency_plan_steps(
                       campaign_id,plan_id,step_index,affordance_id,operator_id,bindings_json,
                       status,attempts,execution_id,last_error,updated_at)
                   VALUES(?,?,?,?,?,?,'pending',0,NULL,NULL,?)""",
                (
                    campaign_id,
                    plan_id,
                    index,
                    affordance_id,
                    candidate["operator_id"],
                    self.e._dumps(candidate["bindings"]),
                    now,
                ),
            )
        return self._decode_plan_db(
            db,
            db.execute(
                "SELECT * FROM agency_plans WHERE campaign_id=? AND id=?",
                (campaign_id, plan_id),
            ).fetchone(),
        )

    def create_plan(self, campaign_id: str, goal_id: str) -> dict[str, Any]:
        with self.e._write_db() as db:
            plan = self._create_plan_db(db, campaign_id, goal_id)
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_plan_created",
                f"Agency plan created: {plan['id']}",
                actor_id=plan["actor_id"],
                payload={
                    "plan_id": plan["id"],
                    "goal_id": goal_id,
                    "step_count": len(plan["steps"]),
                },
            )
        return {**plan, "revision": revision, "event_id": event_id}

    def _decode_plan_db(
        self, db: sqlite3.Connection, row: sqlite3.Row | Mapping[str, Any]
    ) -> dict[str, Any]:
        result = dict(row)
        result["planner"] = self._loads(result.pop("planner_json"), {})
        steps = db.execute(
            """SELECT * FROM agency_plan_steps WHERE campaign_id=? AND plan_id=?
               ORDER BY step_index""",
            (result["campaign_id"], result["id"]),
        ).fetchall()
        result["steps"] = []
        for raw in steps:
            step = dict(raw)
            step["bindings"] = self._loads(step.pop("bindings_json"), {})
            result["steps"].append(step)
        return result

    def replan(self, campaign_id: str, plan_id: str) -> dict[str, Any]:
        plan_id = _validate_id(plan_id, "plan_id")
        with self.e._write_db() as db:
            row = db.execute(
                "SELECT * FROM agency_plans WHERE campaign_id=? AND id=?",
                (campaign_id, plan_id),
            ).fetchone()
            if not row:
                raise KeyError(f"unknown plan: {plan_id}")
            count = min(100, int(row["replan_count"]) + 1)
            db.execute(
                "UPDATE agency_plans SET status='replanned',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, plan_id),
            )
            db.execute(
                """UPDATE agency_plan_steps SET status='skipped',updated_at=?
                   WHERE campaign_id=? AND plan_id=? AND status='pending'""",
                (self.e._now(), campaign_id, plan_id),
            )
            plan = self._create_plan_db(
                db, campaign_id, str(row["goal_id"]), replan_count=count
            )
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_plan_replanned",
                f"Agency plan replaced: {plan_id}",
                actor_id=plan["actor_id"],
                payload={"old_plan_id": plan_id, "new_plan_id": plan["id"]},
            )
        return {**plan, "revision": revision, "event_id": event_id}

    def _resolve_executor(self) -> Callable[..., dict[str, Any]] | None:
        if self.operator_executor_db is not None:
            return self.operator_executor_db
        candidate = getattr(MechanismKernel(self.e), "execute_operator_db", None)
        return candidate if callable(candidate) else None

    def _time_bearing_step_busy_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        operator_id: str,
        world_time: str | None,
    ) -> dict[str, str] | None:
        operator = db.execute(
            "SELECT cost_hours FROM mechanism_operators WHERE campaign_id=? AND id=?",
            (campaign_id, operator_id),
        ).fetchone()
        if not operator or float(operator["cost_hours"]) <= 0:
            return None
        boundary = _utc(world_time or self._world_time_db(db, campaign_id))
        return self._npc_action_busy_db(db, campaign_id, npc_id, boundary)

    def _npc_action_busy_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, boundary: datetime
    ) -> dict[str, str] | None:
        decision = db.execute(
            "SELECT committed_until FROM sim_agent_state WHERE campaign_id=? AND npc_id=?",
            (campaign_id, npc_id),
        ).fetchone()
        if decision and decision["committed_until"]:
            try:
                committed_until = _utc(str(decision["committed_until"]))
            except (TypeError, ValueError):
                return {
                    "reason": "invalid_sim_commitment",
                    "busy_until": str(decision["committed_until"]),
                }
            if committed_until > boundary:
                return {
                    "reason": "sim_commitment",
                    "busy_until": committed_until.isoformat(),
                }
        busy_through = NpcLifeKernel(self.e)._employment_busy_through_db(
            db, campaign_id, npc_id
        )
        if busy_through is not None:
            try:
                occupied_until = _utc(busy_through)
            except (TypeError, ValueError):
                return {
                    "reason": "invalid_employment_occupancy",
                    "busy_until": str(busy_through),
                }
            if occupied_until > boundary:
                return {
                    "reason": "employment_occupancy",
                    "busy_until": occupied_until.isoformat(),
                }
        activity_busy_through = NpcLifeKernel(self.e)._npc_activity_busy_through_db(
            db, campaign_id, npc_id
        )
        if activity_busy_through is not None:
            activity_until = _utc(activity_busy_through)
            if activity_until > boundary:
                return {
                    "reason": "agency_activity",
                    "busy_until": activity_until.isoformat(),
                }
        return None

    def _record_time_bearing_activity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        operator_id: str,
        world_time: str | None,
    ) -> str | None:
        if actor_kind != "npc":
            return None
        operator = db.execute(
            "SELECT cost_hours FROM mechanism_operators WHERE campaign_id=? AND id=?",
            (campaign_id, operator_id),
        ).fetchone()
        cost_hours = float(operator["cost_hours"]) if operator else 0.0
        if cost_hours <= 0:
            return None
        boundary = _utc(world_time or self._world_time_db(db, campaign_id))
        committed_until = boundary + timedelta(hours=cost_hours)
        state_row = db.execute(
            """SELECT state_json FROM agency_actor_state
               WHERE campaign_id=? AND actor_kind=? AND actor_id=?""",
            (campaign_id, actor_kind, actor_id),
        ).fetchone()
        state = self._loads(state_row["state_json"], {}) if state_row else {}
        if not isinstance(state, Mapping):
            raise TypeError("stored Agency actor state must be an object")
        updated_state = dict(state)
        existing = updated_state.get("activity_committed_until")
        if existing is not None:
            committed_until = max(committed_until, _utc(str(existing)))
        updated_state["activity_committed_until"] = committed_until.isoformat()
        db.execute(
            """INSERT INTO agency_actor_state(
                   campaign_id,actor_kind,actor_id,last_appraised_event_id,last_step_world_time,state_json,updated_at)
               VALUES(?,?,?,0,NULL,?,?)
               ON CONFLICT(campaign_id,actor_kind,actor_id) DO UPDATE SET
                   state_json=excluded.state_json,updated_at=excluded.updated_at""",
            (
                campaign_id,
                actor_kind,
                actor_id,
                self.e._dumps(updated_state),
                self.e._now(),
            ),
        )
        return committed_until.isoformat()

    def _execute_next_step_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        plan_id: str,
        revision: int,
        *,
        world_time: str | None = None,
        provider_failures: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM agency_plans WHERE campaign_id=? AND id=?",
            (campaign_id, plan_id),
        ).fetchone()
        if not row:
            raise KeyError(f"unknown plan: {plan_id}")
        if row["status"] != "active":
            raise ValueError("plan is not active")
        survival = (
            NpcSurvivalDecisions(self)
            if row["actor_kind"] == "npc" and str(row["goal_id"]).startswith("item.consume.")
            else None
        )
        survival_boundary = (
            _utc(world_time or self._world_time_db(db, campaign_id)) if survival else None
        )
        step = db.execute(
            """SELECT * FROM agency_plan_steps WHERE campaign_id=? AND plan_id=? AND status='pending'
               ORDER BY step_index LIMIT 1""",
            (campaign_id, plan_id),
        ).fetchone()
        if not step:
            db.execute(
                "UPDATE agency_plans SET status='completed',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, plan_id),
            )
            db.execute(
                "UPDATE agency_goals SET status='completed',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, row["goal_id"]),
            )
            return {"status": "completed", "plan_id": plan_id, "execution_id": None}
        if str(row["actor_kind"]) == "npc":
            actor = self._actor_db(
                db, campaign_id, str(row["actor_kind"]), str(row["actor_id"])
            )
            if survival and survival_boundary and not survival.review_goal_db(
                db, campaign_id, actor, row["goal_id"], survival_boundary,
            ):
                return {
                    "status": "decision_abandoned", "plan_id": plan_id,
                    "execution_id": None,
                }
            # Zero HP can be temporary. Preserve the active plan and pending
            # step so recovery resumes it; non-alive statuses retain the
            # historical missing-affordance failure/replan contract below.
            if str(actor["status"]) == "alive" and not self._actor_alive(actor):
                return {
                    "status": "deferred_incapacitated",
                    "plan_id": plan_id,
                    "execution_id": None,
                }
            busy = self._time_bearing_step_busy_db(
                db,
                campaign_id,
                str(row["actor_id"]),
                str(step["operator_id"]),
                world_time,
            )
            if busy is not None:
                return {
                    "status": "deferred_busy",
                    "plan_id": plan_id,
                    "execution_id": None,
                    **busy,
                }
        available = {
            item["id"]: item
            for item in self._discover_affordances_db(
                db,
                campaign_id,
                str(row["actor_kind"]),
                str(row["actor_id"]),
                provider_failures=provider_failures,
                world_time=world_time,
            )
        }
        if step["affordance_id"] not in available:
            db.execute(
                "UPDATE agency_plans SET status='failed',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, plan_id),
            )
            db.execute(
                """UPDATE agency_plan_steps SET status='failed',attempts=attempts+1,
                   last_error='affordance no longer eligible',updated_at=?
                   WHERE campaign_id=? AND plan_id=? AND step_index=?""",
                (self.e._now(), campaign_id, plan_id, step["step_index"]),
            )
            outcome = {"status": "needs_replan", "plan_id": plan_id, "execution_id": None}
            if survival and survival_boundary and survival.record_outcome_db(
                db, campaign_id, row["actor_id"], row["goal_id"], survival_boundary, outcome,
            ):
                outcome["status"] = "decision_abandoned"
            return outcome
        executor = self._resolve_executor()
        if executor is None:
            return {
                "status": "blocked_executor",
                "plan_id": plan_id,
                "execution_id": None,
            }
        bindings = self._loads(step["bindings_json"], {})
        key = _validate_id(f"plan:{plan_id}:{step['step_index']}", "idempotency_key")
        activity_committed_until = None
        db.execute("SAVEPOINT agency_operator_execution")
        try:
            execution = executor(
                db=db,
                campaign_id=campaign_id,
                operator_id=str(step["operator_id"]),
                bindings=bindings,
                revision=int(revision),
                idempotency_key=key,
                world_time=world_time,
                execution_scope="agency",
                step_identity=f"{plan_id}:{step['step_index']}",
            )
            if not isinstance(execution, Mapping) or not execution.get(
                "executed", False
            ):
                raise ValueError("operator executor did not return an executed result")
            activity_committed_until = self._record_time_bearing_activity_db(
                db,
                campaign_id,
                str(row["actor_kind"]),
                str(row["actor_id"]),
                str(step["operator_id"]),
                world_time,
            )
            db.execute("RELEASE SAVEPOINT agency_operator_execution")
        except Exception as exc:  # noqa: BLE001 - trusted executor failures must roll back the savepoint
            db.execute("ROLLBACK TO SAVEPOINT agency_operator_execution")
            db.execute("RELEASE SAVEPOINT agency_operator_execution")
            db.execute(
                """UPDATE agency_plan_steps SET status='failed',attempts=attempts+1,last_error=?,updated_at=?
                   WHERE campaign_id=? AND plan_id=? AND step_index=?""",
                (
                    type(exc).__name__,
                    self.e._now(),
                    campaign_id,
                    plan_id,
                    step["step_index"],
                ),
            )
            db.execute(
                "UPDATE agency_plans SET status='failed',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, plan_id),
            )
            outcome = {
                "status": "failed",
                "plan_id": plan_id,
                "execution_id": None,
                "error": type(exc).__name__,
            }
            if survival and survival_boundary:
                survival.record_outcome_db(
                    db, campaign_id, row["actor_id"], row["goal_id"], survival_boundary, outcome,
                )
            return outcome
        execution_id = str(execution.get("execution_id") or "") or None
        now = self.e._now()
        db.execute(
            """UPDATE agency_plan_steps SET status='completed',attempts=attempts+1,
               execution_id=?,last_error=NULL,updated_at=?
               WHERE campaign_id=? AND plan_id=? AND step_index=?""",
            (execution_id, now, campaign_id, plan_id, step["step_index"]),
        )
        next_index = int(step["step_index"]) + 1
        pending = db.execute(
            "SELECT 1 FROM agency_plan_steps WHERE campaign_id=? AND plan_id=? AND status='pending' LIMIT 1",
            (campaign_id, plan_id),
        ).fetchone()
        status = "active" if pending else "completed"
        db.execute(
            "UPDATE agency_plans SET current_step=?,status=?,updated_at=? WHERE campaign_id=? AND id=?",
            (next_index, status, now, campaign_id, plan_id),
        )
        if status == "completed":
            db.execute(
                "UPDATE agency_goals SET status='completed',updated_at=? WHERE campaign_id=? AND id=?",
                (now, campaign_id, row["goal_id"]),
            )
        result = {
            "status": status,
            "plan_id": plan_id,
            "step_index": int(step["step_index"]),
            "operator_id": str(step["operator_id"]),
            "execution_id": execution_id,
        }
        if activity_committed_until is not None:
            result["activity_committed_until"] = activity_committed_until
        if survival and survival_boundary:
            survival.record_outcome_db(
                db, campaign_id, row["actor_id"], row["goal_id"], survival_boundary, result,
            )
        return result

    def execute_next_step(self, campaign_id: str, plan_id: str) -> dict[str, Any]:
        plan_id = _validate_id(plan_id, "plan_id")
        if self._resolve_executor() is None:
            raise RuntimeError(
                "agency plan execution requires a transaction-aware MOP executor"
            )
        with self.e._write_db() as db:
            revision = self.e._next_revision(db, campaign_id)
            result = self._execute_next_step_db(
                db,
                campaign_id,
                plan_id,
                revision,
                world_time=self._world_time_db(db, campaign_id),
            )
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_plan_step",
                f"Agency plan step: {result['status']}",
                actor_id=plan_id,
                payload={key: value for key, value in result.items() if key != "error"},
            )
        return {**result, "revision": revision}

    def set_personality_value(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        value_key: str,
        weight: float,
        *,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        actor_kind = str(actor_kind).lower()
        actor_id = _validate_id(actor_id, "actor_id")
        value_key = _validate_kind(value_key, "value_key")
        weight_value = _finite(weight, "weight", minimum=-10, maximum=10)
        with self.e._write_db() as db:
            self._actor_db(db, campaign_id, actor_kind, actor_id)
            db.execute(
                """INSERT INTO agency_personality_values(
                       campaign_id,actor_kind,actor_id,value_key,weight,metadata_json,updated_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,actor_kind,actor_id,value_key) DO UPDATE SET
                       weight=excluded.weight,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    actor_kind,
                    actor_id,
                    value_key,
                    weight_value,
                    self.e._dumps(_json_safe(dict(metadata or {}), "metadata")),
                    self.e._now(),
                ),
            )
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "agency_personality_value",
                f"Personality value updated: {value_key}",
                actor_id=actor_id,
                payload={"actor_kind": actor_kind, "value_key": value_key},
            )
        return {
            "campaign_id": campaign_id,
            "actor": {"kind": actor_kind, "id": actor_id},
            "value_key": value_key,
            "weight": weight_value,
            "revision": revision,
        }

    def _event_perceived_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        actor: sqlite3.Row,
        event: sqlite3.Row,
    ) -> bool:
        actor_key = self._actor_key(actor_kind, actor_id)
        sensitivity = str(event["sensitivity"] or "PUBLIC").upper()
        scope_type = str(event["scope_type"] or "WORLD").upper()
        if scope_type == "ENTITY":
            if (
                str(event["principal_kind"] or "").lower() != actor_kind
                or str(event["principal_id"] or "") != actor_id
            ):
                return False
        elif scope_type != "WORLD":
            return False
        if sensitivity != "PUBLIC" and scope_type != "ENTITY":
            return False
        if str(event["actor_id"] or "") in {actor_id, actor_key} or str(
            event["target_id"] or ""
        ) in {
            actor_id,
            actor_key,
        }:
            return True
        payload = self._loads(event["payload_json"], {})
        if not isinstance(payload, Mapping) or payload.get("perceivable") is False:
            return False
        visible_to = (
            {str(item) for item in payload.get("visible_to", [])}
            if isinstance(payload.get("visible_to", []), list)
            else set()
        )
        if actor_key in visible_to or actor_id in visible_to:
            return True
        visibility = str(payload.get("visibility", "local")).lower()
        if visibility in {"private", "secret", "none"}:
            return False
        if visibility == "public" and event["region"] is None:
            return True
        return event["region"] is not None and str(event["region"]) == str(
            actor["location"]
        )

    def _goal_appraisal_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        event_type: str,
    ) -> tuple[float, list[str]]:
        rows = db.execute(
            """SELECT id,desired_state_json FROM agency_goals
               WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND status='active'
               ORDER BY priority DESC,id LIMIT 32""",
            (campaign_id, actor_kind, actor_id),
        ).fetchall()
        score = 0.0
        matches: list[str] = []
        for row in rows:
            desired = self._loads(row["desired_state_json"], {})
            positive = (
                {str(item) for item in desired.get("success_event_types", [])}
                if isinstance(desired, Mapping)
                else set()
            )
            negative = (
                {str(item) for item in desired.get("failure_event_types", [])}
                if isinstance(desired, Mapping)
                else set()
            )
            if event_type in positive:
                score += 0.45
                matches.append(str(row["id"]))
            if event_type in negative:
                score -= 0.55
                matches.append(str(row["id"]))
        return max(-1.0, min(1.0, score)), matches

    def _appraise_event_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        event_id: int,
        *,
        when: str | datetime | None = None,
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_kind, actor_id)
        event = db.execute(
            "SELECT * FROM events WHERE campaign_id=? AND id=?",
            (campaign_id, int(event_id)),
        ).fetchone()
        if not event:
            raise KeyError(f"unknown event: {event_id}")
        return self._appraise_event_row_db(
            db, campaign_id, actor_kind, actor_id, actor, event, when=when
        )

    def _appraise_event_row_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        actor: sqlite3.Row,
        event: sqlite3.Row,
        *,
        when: str | datetime | None = None,
    ) -> dict[str, Any]:
        """Appraise rows already loaded and scoped by the internal caller.

        Public/direct appraisal retains the validating lookup wrapper above.
        These rows are short-lived transaction snapshots, never a cache across
        actors, callbacks, or world-time boundaries.
        """
        event_id = int(event["id"])
        if not self._event_perceived_db(
            db, campaign_id, actor_kind, actor_id, actor, event
        ):
            return {
                "perceived": False,
                "already_appraised": False,
                "event_id": int(event_id),
                "emotion": None,
                "memory_created": False,
            }
        existing = db.execute(
            """SELECT emotion_type,valence,intensity FROM agency_emotions
               WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND event_id=?
               ORDER BY intensity DESC,emotion_type LIMIT 1""",
            (campaign_id, actor_kind, actor_id, int(event_id)),
        ).fetchone()
        if existing:
            return {
                "perceived": True,
                "already_appraised": True,
                "event_id": int(event_id),
                "emotion": {
                    "type": str(existing["emotion_type"]),
                    "valence": float(existing["valence"]),
                    "intensity": float(existing["intensity"]),
                },
                "memory_created": False,
            }
        payload = self._loads(event["payload_json"], {})
        event_type = str(event["event_type"]).lower()
        positive_tokens = (
            "success",
            "help",
            "gain",
            "birth",
            "rescue",
            "gift",
            "victory",
        )
        negative_tokens = (
            "death",
            "loss",
            "damage",
            "fail",
            "threat",
            "attack",
            "shortage",
        )
        lexical = 0.0
        if any(token in event_type for token in positive_tokens):
            lexical += 0.35
        if any(token in event_type for token in negative_tokens):
            lexical -= 0.45
        payload_valence = 0.0
        if isinstance(payload, Mapping) and "valence" in payload:
            payload_valence = _finite(
                payload["valence"], "event payload valence", minimum=-1, maximum=1
            )
        goal_score, goal_matches = self._goal_appraisal_db(
            db, campaign_id, actor_kind, actor_id, str(event["event_type"])
        )
        relationship_score = 0.0
        related_id = str(event["target_id"] or event["actor_id"] or "")
        if related_id and related_id not in {
            actor_id,
            self._actor_key(actor_kind, actor_id),
        }:
            relation = db.execute(
                """SELECT trust,affection,fear FROM relationships
                   WHERE campaign_id=? AND source_id=? AND target_id=?""",
                (campaign_id, actor_id, related_id.split(":", 1)[-1]),
            ).fetchone()
            if relation:
                affinity = (
                    float(relation["trust"])
                    + float(relation["affection"])
                    - float(relation["fear"])
                ) / 300.0
                relationship_score = max(
                    -0.35, min(0.35, affinity * (lexical or payload_valence or -0.25))
                )
        personality = self._personality_db(db, campaign_id, actor_kind, actor_id)
        sensitivity = max(
            0.25, min(2.0, 1.0 + personality.get("emotional_sensitivity", 0) / 10.0)
        )
        loss_aversion = max(
            0.5, min(2.0, 1.0 + personality.get("loss_aversion", 0) / 10.0)
        )
        valence = max(
            -1.0, min(1.0, lexical + payload_valence + goal_score + relationship_score)
        )
        if valence < 0:
            valence = max(-1.0, valence * loss_aversion)
        direct = str(event["actor_id"] or "") in {
            actor_id,
            self._actor_key(actor_kind, actor_id),
        } or str(event["target_id"] or "") in {
            actor_id,
            self._actor_key(actor_kind, actor_id),
        }
        relevance = min(
            1.0,
            0.35
            + (0.35 if direct else 0)
            + min(0.3, abs(goal_score) + abs(relationship_score)),
        )
        intensity = min(1.0, abs(valence) * relevance * sensitivity)
        if intensity <= 1e-9:
            return {
                "perceived": True,
                "already_appraised": False,
                "event_id": int(event_id),
                "emotion": None,
                "memory_created": False,
            }
        if valence >= 0:
            emotion_type = "satisfaction" if goal_score > 0 else "joy"
        elif "death" in event_type or "loss" in event_type:
            emotion_type = "sadness"
        elif "attack" in event_type or "damage" in event_type:
            emotion_type = "anger" if relationship_score < 0 else "fear"
        else:
            emotion_type = "distress"
        if emotion_type not in _EMOTION_TYPES:
            raise AssertionError("unreachable emotion type")
        event_time = _utc(when or event["world_time"]).isoformat()
        appraisal = {
            "goal_matches": goal_matches,
            "goal_score": round(goal_score, 8),
            "relationship_score": round(relationship_score, 8),
            "relevance": round(relevance, 8),
        }
        now = self.e._now()
        db.execute(
            """INSERT INTO agency_emotions(
                   campaign_id,actor_kind,actor_id,event_id,emotion_type,valence,arousal,intensity,
                   decay_per_day,appraisal_json,active,created_world_time,last_updated_world_time,updated_at)
               VALUES(?,?,?,?,?,?,?,?,0.1,?,1,?,?,?)
               ON CONFLICT(campaign_id,actor_kind,actor_id,event_id,emotion_type) DO UPDATE SET
                   valence=excluded.valence,arousal=excluded.arousal,intensity=excluded.intensity,
                   appraisal_json=excluded.appraisal_json,active=1,
                   last_updated_world_time=excluded.last_updated_world_time,updated_at=excluded.updated_at""",
            (
                campaign_id,
                actor_kind,
                actor_id,
                int(event_id),
                emotion_type,
                round(valence, 12),
                round(min(1.0, intensity + (0.15 if direct else 0)), 12),
                round(intensity, 12),
                self.e._dumps(appraisal),
                event_time,
                event_time,
                now,
            ),
        )
        importance = min(1.0, relevance * 0.6 + intensity * 0.4)
        memory_created = importance >= 0.25
        if memory_created:
            db.execute(
                """INSERT INTO agency_memories(
                       campaign_id,actor_kind,actor_id,event_id,importance,decay_per_day,
                       appraisal_json,created_world_time,last_recalled_world_time,updated_at)
                   VALUES(?,?,?,?,?,0.002,?,?,NULL,?)
                   ON CONFLICT(campaign_id,actor_kind,actor_id,event_id) DO UPDATE SET
                       importance=MAX(agency_memories.importance,excluded.importance),
                       appraisal_json=excluded.appraisal_json,updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    actor_kind,
                    actor_id,
                    int(event_id),
                    round(importance, 12),
                    self.e._dumps(
                        {
                            **appraisal,
                            "emotion_type": emotion_type,
                            "valence": round(valence, 8),
                        }
                    ),
                    event_time,
                    now,
                ),
            )
        return {
            "perceived": True,
            "already_appraised": False,
            "event_id": int(event_id),
            "emotion": {
                "type": emotion_type,
                "valence": round(valence, 8),
                "intensity": round(intensity, 8),
            },
            "memory_created": memory_created,
        }

    def appraise_event(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        event_id: int,
    ) -> dict[str, Any]:
        with self.e._write_db() as db:
            result = self._appraise_event_db(
                db, campaign_id, actor_kind, actor_id, int(event_id)
            )
        return result

    def _decay_emotions_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        when: str | datetime,
    ) -> int:
        boundary = _utc(when)
        rows = db.execute(
            """SELECT * FROM agency_emotions
               WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND active=1
               ORDER BY event_id,emotion_type""",
            (campaign_id, actor_kind, actor_id),
        ).fetchall()
        changed = 0
        for row in rows:
            previous = _utc(str(row["last_updated_world_time"]))
            if boundary < previous:
                raise ValueError(
                    "agency emotion decay cannot move backwards in world time"
                )
            days = (boundary - previous).total_seconds() / 86_400.0
            old = _finite(
                row["intensity"], "stored emotion intensity", minimum=0, maximum=1
            )
            rate = _finite(
                row["decay_per_day"], "stored emotion decay", minimum=0, maximum=1
            )
            value = max(0.0, old - rate * days)
            active = int(value > 1e-9)
            if days > 0:
                db.execute(
                    """UPDATE agency_emotions SET intensity=?,active=?,last_updated_world_time=?,updated_at=?
                       WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND event_id=? AND emotion_type=?""",
                    (
                        round(value, 12),
                        active,
                        boundary.isoformat(),
                        self.e._now(),
                        campaign_id,
                        actor_kind,
                        actor_id,
                        row["event_id"],
                        row["emotion_type"],
                    ),
                )
                changed += 1
        return changed

    def _recall_memories_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        limit: int = 8,
        when: str | datetime | None = None,
        mark_recalled: bool = False,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), MAX_RECALL))
        boundary = _utc(when or self._world_time_db(db, campaign_id))
        rows = db.execute(
            """SELECT m.*,e.event_type,e.world_time FROM agency_memories m
               JOIN events e ON e.id=m.event_id AND e.campaign_id=m.campaign_id
               WHERE m.campaign_id=? AND m.actor_kind=? AND m.actor_id=?
               ORDER BY m.importance DESC,m.event_id DESC LIMIT 200""",
            (campaign_id, actor_kind, actor_id),
        ).fetchall()
        ranked: list[dict[str, Any]] = []
        for row in rows:
            age_days = max(
                0.0,
                (boundary - _utc(str(row["created_world_time"]))).total_seconds()
                / 86_400.0,
            )
            importance = _finite(
                row["importance"], "stored memory importance", minimum=0, maximum=1
            )
            decay = _finite(
                row["decay_per_day"], "stored memory decay", minimum=0, maximum=1
            )
            salience = max(0.0, importance - decay * age_days)
            if salience <= 0:
                continue
            ranked.append(
                {
                    "event_id": int(row["event_id"]),
                    "event_type": str(row["event_type"]),
                    "event_world_time": str(row["world_time"]),
                    "importance": round(importance, 8),
                    "salience": round(salience, 8),
                    "appraisal": self._loads(row["appraisal_json"], {}),
                }
            )
        ranked.sort(key=lambda item: (-float(item["salience"]), -int(item["event_id"])))
        result = ranked[:limit]
        if mark_recalled and result:
            db.executemany(
                """UPDATE agency_memories SET last_recalled_world_time=?,updated_at=?
                   WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND event_id=?""",
                [
                    (
                        boundary.isoformat(),
                        self.e._now(),
                        campaign_id,
                        actor_kind,
                        actor_id,
                        item["event_id"],
                    )
                    for item in result
                ],
            )
        return result

    def recall_memories(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        with self.e._write_db() as db:
            self._actor_db(db, campaign_id, actor_kind, actor_id)
            return self._recall_memories_db(
                db, campaign_id, actor_kind, actor_id, limit=limit, mark_recalled=True
            )

    def legacy_goal_candidates(
        self, campaign_id: str, npc_id: str
    ) -> list[dict[str, Any]]:
        """Expose legacy strings only as non-authoritative migration suggestions."""

        with self.e._db() as db:
            npc = self._actor_db(db, campaign_id, "npc", npc_id)
            values = self._loads(npc["goals_json"], [])
        return [
            {
                "legacy_value": str(value),
                "authoritative": False,
                "requires_structured_goal": True,
            }
            for value in values[:32]
        ]

    def legacy_action_candidates(
        self, campaign_id: str, npc_id: str
    ) -> list[dict[str, Any]]:
        """Return legacy actions only after a saved MOP adapter exists."""

        with self.e._db() as db:
            self._actor_db(db, campaign_id, "npc", npc_id)
            rows = db.execute(
                """SELECT id,source_id,metadata_json FROM mechanism_operators
                   WHERE campaign_id=? AND source_kind='npc' AND source_id=? AND enabled=1 ORDER BY id""",
                (campaign_id, npc_id),
            ).fetchall()
            result = []
            for row in rows:
                metadata = self._loads(row["metadata_json"], {})
                if metadata.get("adapter") != "npc_action_v440":
                    continue
                result.append(
                    {
                        "legacy_action_id": metadata.get("legacy_action_id"),
                        "operator_id": row["id"],
                        "authoritative": False,
                        "mop_required": True,
                    }
                )
            return result

    def _synthesize_employment_goals_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        boundary: datetime,
        emit: Callable[..., Any],
    ) -> int:
        if not db.execute(
            "SELECT 1 FROM mechanism_operators WHERE campaign_id=? AND id=? AND enabled=1",
            (campaign_id, EMPLOYMENT_RESERVE_OPERATOR),
        ).fetchone():
            return 0
        effective_world_time = boundary.isoformat()
        creature_clause = creature_exclusion_db(db, "n.id")
        candidate_sql = f"""
            FROM npc_needs needs
            JOIN npcs n ON n.campaign_id=needs.campaign_id AND n.id=needs.npc_id
            WHERE needs.campaign_id=? AND needs.need='wealth' AND needs.value>=?
              AND n.status='alive' AND n.hp>0
              AND {creature_clause}
              AND NOT EXISTS (
                SELECT 1 FROM agency_actor_state s
                WHERE s.campaign_id=needs.campaign_id AND s.actor_kind='npc'
                  AND s.actor_id=needs.npc_id
                  AND json_extract(
                      CASE WHEN json_valid(s.state_json) THEN s.state_json ELSE '{{}}' END,
                      '$.survival_decision.status'
                  )='chosen'
              )
              AND NOT EXISTS (
                SELECT 1 FROM agency_goals g
                WHERE g.campaign_id=needs.campaign_id AND g.actor_kind='npc'
                  AND g.actor_id=needs.npc_id AND g.source_kind='need'
                  AND g.source_id='wealth' AND g.status='active'
              )
              AND NOT EXISTS (
                SELECT 1 FROM npc_job_reservations r
                JOIN npc_jobs j
                  ON j.campaign_id=r.campaign_id AND j.id=r.job_id
                WHERE r.campaign_id=needs.campaign_id AND r.npc_id=needs.npc_id
                  AND r.status='active'
                  AND (r.expires_world_time IS NULL OR r.expires_world_time>?)
                  AND json_type(j.metadata_json,'$.employment_terms')='object'
              )
        """
        parameters = (
            campaign_id,
            EMPLOYMENT_WEALTH_NEED_THRESHOLD,
            *((campaign_id,) if creature_clause != "1" else ()),
            effective_world_time,
        )
        candidate_count = int(
            db.execute(f"SELECT COUNT(*) AS n {candidate_sql}", parameters).fetchone()[
                "n"
            ]
        )
        rows: list[sqlite3.Row] = []
        if candidate_count:
            # This advances through consecutive bounded windows for a stable
            # eligible set. An adversarially changing set is intentionally not
            # claimed to have a stronger fairness guarantee.
            offset = (
                boundary.date().toordinal() * MAX_EMPLOYMENT_GOALS_PER_STEP
            ) % candidate_count
            rows.extend(
                db.execute(
                    f"""SELECT needs.npc_id,needs.value,n.location {candidate_sql}
                        ORDER BY needs.value DESC,needs.npc_id LIMIT ? OFFSET ?""",
                    (*parameters, MAX_EMPLOYMENT_GOALS_PER_STEP, offset),
                ).fetchall()
            )
            remaining = MAX_EMPLOYMENT_GOALS_PER_STEP - len(rows)
            if remaining and offset:
                rows.extend(
                    db.execute(
                        f"""SELECT needs.npc_id,needs.value,n.location {candidate_sql}
                            ORDER BY needs.value DESC,needs.npc_id LIMIT ?""",
                        (*parameters, remaining),
                    ).fetchall()
                )
        created = 0
        synthetic_claims: dict[str, int] = {}
        available_slots: dict[str, int] = {}
        for row in rows:
            npc_id = str(row["npc_id"])
            try:
                raw_opportunities = self._employment_affordance_provider_db(
                    db,
                    campaign_id,
                    "npc",
                    npc_id,
                    world_time=effective_world_time,
                )
                opportunities = []
                for raw in raw_opportunities:
                    candidate = self._normalize_provider_candidate("employment", raw)
                    evaluation = self._evaluate_candidate_db(
                        db,
                        campaign_id,
                        "npc",
                        npc_id,
                        candidate,
                        world_time=effective_world_time,
                    )
                    if evaluation["eligible"]:
                        opportunities.append(candidate)
            except (KeyError, TypeError, ValueError, sqlite3.Error):
                continue
            if not opportunities:
                continue
            selected_job_id = None
            for opportunity in opportunities:
                job_id = str(opportunity["source_id"])
                if job_id not in available_slots:
                    job = db.execute(
                        "SELECT capacity FROM npc_jobs WHERE campaign_id=? AND id=?",
                        (campaign_id, job_id),
                    ).fetchone()
                    active = int(
                        db.execute(
                            """SELECT COUNT(*) AS n FROM npc_job_reservations
                               WHERE campaign_id=? AND job_id=? AND status='active'
                                 AND (expires_world_time IS NULL OR expires_world_time>?)""",
                            (campaign_id, job_id, effective_world_time),
                        ).fetchone()["n"]
                    )
                    available_slots[job_id] = max(0, int(job["capacity"]) - active)
                if synthetic_claims.get(job_id, 0) < available_slots[job_id]:
                    selected_job_id = job_id
                    break
            if selected_job_id is None:
                continue
            goal_id = f"employment:wealth:{_digest({'actor_kind': 'npc', 'actor_id': npc_id})[:24]}"
            self._save_goal_db(
                db,
                campaign_id,
                goal_id,
                "npc",
                npc_id,
                {"employment_reserved": True},
                description="Obtain available paid employment",
                initial_state={"employment_reserved": False},
                priority=float(row["value"]),
                source_kind="need",
                source_id="wealth",
                visibility="private",
                metadata={"synthesized": True, "need": "wealth"},
            )
            synthetic_claims[selected_job_id] = (
                synthetic_claims.get(selected_job_id, 0) + 1
            )
            created += 1
            emit(
                "agency_goal_synthesized",
                f"{npc_id} formed a goal from wealth pressure",
                {
                    "actor_kind": "npc",
                    "actor_id": npc_id,
                    "goal_id": goal_id,
                    "source_kind": "need",
                    "source_id": "wealth",
                    "perceivable": False,
                },
                str(row["location"]),
                boundary,
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="npc",
                principal_id=npc_id,
            )
        return created

    @staticmethod
    def _creature_bound_db(
        db: sqlite3.Connection, campaign_id: str, npc_id: str
    ) -> bool:
        clause = creature_exclusion_db(db, "?")
        return clause != "1" and not bool(
            db.execute(f"SELECT {clause}", (campaign_id, npc_id)).fetchone()[0]
        )

    def _actor_rows_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> list[tuple[str, str]]:
        creature_clause = creature_exclusion_db(db, "e.actor_id")
        rows = db.execute(
            f"""WITH eligible(actor_kind,actor_id) AS (
                   SELECT actor_kind,actor_id FROM agency_actor_state WHERE campaign_id=?
                   UNION SELECT actor_kind,actor_id FROM agency_goals WHERE campaign_id=? AND status='active'
                   UNION SELECT actor_kind,actor_id FROM agency_plans WHERE campaign_id=? AND status='active'
                   UNION SELECT actor_kind,actor_id FROM agency_emotions WHERE campaign_id=? AND active=1
                   UNION SELECT actor_kind,actor_id FROM agency_personality_values WHERE campaign_id=?
               )
               SELECT e.actor_kind,e.actor_id
               FROM eligible e
               LEFT JOIN agency_actor_state s
                 ON s.campaign_id=? AND s.actor_kind=e.actor_kind AND s.actor_id=e.actor_id
               WHERE e.actor_kind!='npc' OR {creature_clause}
               ORDER BY CASE WHEN s.last_step_world_time IS NULL THEN 0 ELSE 1 END,
                        s.last_step_world_time,e.actor_kind,e.actor_id
               LIMIT ?""",
            (
                campaign_id,
                campaign_id,
                campaign_id,
                campaign_id,
                campaign_id,
                campaign_id,
                *((campaign_id,) if creature_clause != "1" else ()),
                MAX_ACTIVE_ACTORS,
            ),
        ).fetchall()
        return [(str(row["actor_kind"]), str(row["actor_id"])) for row in rows]

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        existing = db.execute(
            """SELECT 1 FROM agency_goals WHERE campaign_id=? AND status='active'
               UNION ALL SELECT 1 FROM agency_emotions WHERE campaign_id=? AND active=1
               UNION ALL SELECT 1 FROM agency_personality_values WHERE campaign_id=?
               LIMIT 1""",
            (campaign_id, campaign_id, campaign_id),
        ).fetchone()
        if existing is not None:
            return True
        if OrganizationKernel(self.e).has_agency_objective_activity_db(db, campaign_id):
            return True
        if NpcSurvivalDecisions(self).has_activity_db(db, campaign_id):
            return True
        creature_clause = creature_exclusion_db(db, "n.id")
        high_wealth_need = db.execute(
            f"""SELECT 1 FROM npc_needs needs JOIN npcs n
                 ON n.campaign_id=needs.campaign_id AND n.id=needs.npc_id
               WHERE needs.campaign_id=? AND needs.need='wealth' AND needs.value>=?
                 AND n.status='alive' AND n.hp>0 AND {creature_clause} LIMIT 1""",
            (campaign_id, EMPLOYMENT_WEALTH_NEED_THRESHOLD,
             *((campaign_id,) if creature_clause != "1" else ())),
        ).fetchone()
        return high_wealth_need is not None and NpcLifeKernel(
            self.e
        ).has_job_activity_db(db, campaign_id)

    def step_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: str | datetime,
        emit: Callable[..., Any],
    ) -> dict[str, int]:
        boundary = _utc(when)
        tally = {
            "actors": 0,
            "events_appraised": 0,
            "emotions_decayed": 0,
            "memories_created": 0,
            "plans_created": 0,
            "plan_attempts": 0,
            "plan_attempts_blocked": 0,
            "plan_attempts_deferred": 0,
            "provider_failures": 0,
            "goals_synthesized": 0,
            "plan_steps": 0,
            "plans_replanned": 0,
            "plans_requiring_replan": 0,
            "blocked_executor": 0,
        }
        organization_tally = OrganizationKernel(self.e).synthesize_agency_goals_db(
            db, campaign_id, boundary, revision, emit
        )
        tally["goals_synthesized"] = organization_tally["created"]
        survival_decisions = NpcSurvivalDecisions(self)
        tally["goals_synthesized"] += survival_decisions.step_db(
            db, campaign_id, boundary
        )
        tally["goals_synthesized"] += self._synthesize_employment_goals_db(
            db, campaign_id, boundary, emit
        )
        max_event_row = db.execute(
            "SELECT COALESCE(MAX(id),0) AS id FROM events WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        maximum_event_id = int(max_event_row["id"])
        for actor_kind, actor_id in self._actor_rows_db(db, campaign_id):
            actor = self._actor_db(db, campaign_id, actor_kind, actor_id)
            provider_failures: list[dict[str, str]] = []
            tally["actors"] += 1
            state = db.execute(
                """SELECT * FROM agency_actor_state
                   WHERE campaign_id=? AND actor_kind=? AND actor_id=?""",
                (campaign_id, actor_kind, actor_id),
            ).fetchone()
            if state and state["last_step_world_time"]:
                last_boundary = _utc(str(state["last_step_world_time"]))
                if last_boundary == boundary:
                    continue
                if last_boundary > boundary:
                    raise ValueError(
                        "agency steps must be applied in chronological order"
                    )
            cursor = int(state["last_appraised_event_id"]) if state else 0
            events = db.execute(
                """SELECT * FROM events WHERE campaign_id=? AND id>? AND id<=? AND world_time<=?
                   ORDER BY id LIMIT ?""",
                (
                    campaign_id,
                    cursor,
                    maximum_event_id,
                    boundary.isoformat(),
                    MAX_EVENTS_PER_ACTOR_STEP,
                ),
            ).fetchall()
            last_seen = cursor
            prefetched_rows_current = True
            for event in events:
                if prefetched_rows_current:
                    appraisal = self._appraise_event_row_db(
                        db,
                        campaign_id,
                        actor_kind,
                        actor_id,
                        actor,
                        event,
                        when=event["world_time"],
                    )
                else:
                    appraisal = self._appraise_event_db(
                        db,
                        campaign_id,
                        actor_kind,
                        actor_id,
                        int(event["id"]),
                        when=event["world_time"],
                    )
                last_seen = int(event["id"])
                if (
                    not appraisal["perceived"]
                    or appraisal["already_appraised"]
                    or not appraisal["emotion"]
                ):
                    continue
                tally["events_appraised"] += 1
                tally["memories_created"] += int(bool(appraisal["memory_created"]))
                emit(
                    "agency_appraisal",
                    f"{actor_id} appraised event {event['id']}",
                    {
                        "actor_kind": actor_kind,
                        "actor_id": actor_id,
                        "source_event_id": int(event["id"]),
                        "emotion_type": appraisal["emotion"]["type"],
                        "perceivable": False,
                    },
                    str(actor["location"]),
                    boundary,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind=actor_kind,
                    principal_id=actor_id,
                    causal_parent_event_id=int(event["id"]),
                )
                # A caller-supplied emitter may change actor/event state. Do
                # not reuse the batch snapshots after handing control to it.
                prefetched_rows_current = False
            # Decay after appraisal so catch-up to this boundary also ages
            # newly perceived events. Linear decay preserves chunk invariance.
            tally["emotions_decayed"] += self._decay_emotions_db(
                db, campaign_id, actor_kind, actor_id, boundary
            )
            db.execute(
                """INSERT INTO agency_actor_state(
                       campaign_id,actor_kind,actor_id,last_appraised_event_id,last_step_world_time,state_json,updated_at)
                   VALUES(?,?,?,?,?,'{}',?)
                   ON CONFLICT(campaign_id,actor_kind,actor_id) DO UPDATE SET
                       last_appraised_event_id=MAX(agency_actor_state.last_appraised_event_id,excluded.last_appraised_event_id),
                       last_step_world_time=excluded.last_step_world_time,updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    actor_kind,
                    actor_id,
                    last_seen,
                    boundary.isoformat(),
                    self.e._now(),
                ),
            )
            plan = db.execute(
                """SELECT id FROM agency_plans
                   WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND status='active'
                   ORDER BY created_world_time,id LIMIT 1""",
                (campaign_id, actor_kind, actor_id),
            ).fetchone()
            if not plan and actor_kind == "npc" and self._actor_alive(actor):
                goals = db.execute(
                    """SELECT * FROM agency_goals
                       WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active'
                       ORDER BY
                         CASE WHEN
                           json_type(
                             CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                             '$.scheduler_activation.last_attempt_world_time'
                           ) = 'text'
                           AND julianday(json_extract(
                             CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                             '$.scheduler_activation.last_attempt_world_time'
                           )) IS NOT NULL
                         THEN 1 ELSE 0 END,
                         CASE WHEN
                           json_type(
                             CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                             '$.scheduler_activation.last_attempt_world_time'
                           ) = 'text'
                         THEN julianday(json_extract(
                           CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                           '$.scheduler_activation.last_attempt_world_time'
                         )) END,
                         priority DESC,id
                       LIMIT ?""",
                    (campaign_id, actor_id, MAX_GOALS_PER_ACTOR_STEP),
                ).fetchall()
                available: list[dict[str, Any]] | None = None
                for goal_row in goals:
                    goal = self._decode_goal(goal_row)
                    if available is None:
                        available = self._discover_affordances_db(
                            db,
                            campaign_id,
                            actor_kind,
                            actor_id,
                            provider_failures=provider_failures,
                            world_time=boundary.isoformat(),
                        )
                    planning_state = self._planning_state_db(
                        db,
                        campaign_id,
                        goal,
                        world_time=boundary.isoformat(),
                    )
                    goal_signature, opportunity_signature = (
                        self._planning_input_signatures(goal, planning_state, available)
                    )
                    metadata = goal.get("metadata") or {}
                    prior = (
                        metadata.get("scheduler_activation")
                        if isinstance(metadata, Mapping)
                        else None
                    )
                    prior = prior if isinstance(prior, Mapping) else {}
                    signatures_changed = bool(prior) and (
                        prior.get("goal_signature") != goal_signature
                        or prior.get("opportunity_signature") != opportunity_signature
                    )
                    retry_due = True
                    retry_at = prior.get("next_retry_world_time")
                    if prior and not signatures_changed and retry_at:
                        try:
                            retry_due = boundary >= _utc(str(retry_at))
                        except (TypeError, ValueError):
                            retry_due = True
                    if not retry_due:
                        tally["plan_attempts_deferred"] += 1
                        continue

                    tally["plan_attempts"] += 1
                    try:
                        prior_attempts = int(prior.get("attempt_count", 0) or 0)
                    except (TypeError, ValueError, OverflowError):
                        prior_attempts = 0
                    prior_attempts = min(100, max(0, prior_attempts))
                    attempt_count = (
                        1 if signatures_changed else min(100, prior_attempts + 1)
                    )
                    try:
                        created = self._create_plan_db(
                            db,
                            campaign_id,
                            str(goal["id"]),
                            replan_count=max(0, attempt_count - 1),
                            world_time=boundary.isoformat(),
                            available=available,
                            planning_state=planning_state,
                        )
                    except (KeyError, ValueError) as exc:
                        if str(goal["id"]).startswith("item.consume.") and (
                            survival_decisions.abandon_goal_db(
                                db, campaign_id, actor_id, str(goal["id"]), boundary,
                                "no_eligible_bounded_plan",
                            )
                        ):
                            tally["plan_attempts_blocked"] += 1
                            break
                        backoff_days = min(7, 2 ** min(3, max(0, attempt_count - 1)))
                        next_retry = boundary + timedelta(days=backoff_days)
                        reason = {
                            "code": "no_eligible_bounded_plan",
                            "detail": str(exc)[:500],
                        }
                        self._set_goal_activation_metadata_db(
                            db,
                            campaign_id,
                            str(goal["id"]),
                            {
                                "attempt_count": attempt_count,
                                "last_attempt_world_time": boundary.isoformat(),
                                "next_retry_world_time": next_retry.isoformat(),
                                "goal_signature": goal_signature,
                                "opportunity_signature": opportunity_signature,
                                "blocked_reason": reason,
                            },
                        )
                        tally["plan_attempts_blocked"] += 1
                        emit(
                            "agency_goal_plan_blocked",
                            f"{actor_id} could not plan goal {goal['id']}",
                            {
                                "actor_kind": actor_kind,
                                "actor_id": actor_id,
                                "goal_id": goal["id"],
                                "reason": reason,
                                "attempt_count": attempt_count,
                                "next_retry_world_time": next_retry.isoformat(),
                                "backoff_days": backoff_days,
                                "perceivable": False,
                            },
                            str(actor["location"]),
                            boundary,
                            sensitivity="PRIVATE",
                            scope_type="ENTITY",
                            principal_kind=actor_kind,
                            principal_id=actor_id,
                        )
                        break
                    else:
                        self._set_goal_activation_metadata_db(
                            db,
                            campaign_id,
                            str(goal["id"]),
                            {
                                "attempt_count": attempt_count,
                                "last_attempt_world_time": boundary.isoformat(),
                                "next_retry_world_time": None,
                                "goal_signature": goal_signature,
                                "opportunity_signature": opportunity_signature,
                                "blocked_reason": None,
                                "last_result": "planned",
                                "plan_id": created["id"],
                            },
                        )
                        plan = {"id": created["id"]}
                        tally["plans_created"] += 1
                        emit(
                            "agency_plan_created",
                            f"{actor_id} created plan {created['id']}",
                            {
                                "actor_kind": actor_kind,
                                "actor_id": actor_id,
                                "goal_id": goal["id"],
                                "plan_id": created["id"],
                                "step_count": len(created["steps"]),
                                "perceivable": False,
                            },
                            str(actor["location"]),
                            boundary,
                            sensitivity="PRIVATE",
                            scope_type="ENTITY",
                            principal_kind=actor_kind,
                            principal_id=actor_id,
                        )
                        break
            if plan:
                outcome = self._execute_next_step_db(
                    db,
                    campaign_id,
                    str(plan["id"]),
                    int(revision),
                    world_time=boundary.isoformat(),
                    provider_failures=provider_failures,
                )
                if outcome["status"] == "blocked_executor":
                    tally["blocked_executor"] += 1
                elif outcome["status"] == "needs_replan":
                    old = db.execute(
                        "SELECT goal_id,replan_count FROM agency_plans WHERE campaign_id=? AND id=?",
                        (campaign_id, plan["id"]),
                    ).fetchone()
                    try:
                        replacement = self._create_plan_db(
                            db,
                            campaign_id,
                            str(old["goal_id"]),
                            replan_count=min(100, int(old["replan_count"]) + 1),
                            world_time=boundary.isoformat(),
                        )
                    except (KeyError, ValueError):
                        tally["plans_requiring_replan"] += 1
                    else:
                        tally["plans_replanned"] += 1
                        emit(
                            "agency_plan_replanned",
                            f"{actor_id} replanned {plan['id']}",
                            {
                                "old_plan_id": plan["id"],
                                "new_plan_id": replacement["id"],
                                "perceivable": False,
                            },
                            str(actor["location"]),
                            boundary,
                            sensitivity="PRIVATE",
                            scope_type="ENTITY",
                            principal_kind=actor_kind,
                            principal_id=actor_id,
                        )
                elif outcome["status"] != "failed" and "step_index" in outcome:
                    tally["plan_steps"] += 1
                    emit(
                        "agency_plan_step",
                        f"{actor_id} advanced plan {plan['id']}",
                        {
                            **{
                                key: value
                                for key, value in outcome.items()
                                if key != "error"
                            },
                            "perceivable": False,
                        },
                        str(actor["location"]),
                        boundary,
                        sensitivity="PRIVATE",
                        scope_type="ENTITY",
                        principal_kind=actor_kind,
                        principal_id=actor_id,
                    )
            emitted_providers: set[str] = set()
            for failure in provider_failures:
                provider_name = str(failure["provider"])
                if provider_name in emitted_providers:
                    continue
                emitted_providers.add(provider_name)
                tally["provider_failures"] += 1
                emit(
                    "agency_provider_failed",
                    f"Optional Agency provider {provider_name} failed validation",
                    {
                        "actor_kind": actor_kind,
                        "actor_id": actor_id,
                        "provider": provider_name,
                        "code": failure["code"],
                        "error_type": failure["error_type"],
                        "perceivable": False,
                    },
                    str(actor["location"]),
                    boundary,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind=actor_kind,
                    principal_id=actor_id,
                )
        return tally

    def _private_snapshot_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_kind, actor_id)
        goals = [
            self._decode_goal(row)
            for row in db.execute(
                """SELECT * FROM agency_goals WHERE campaign_id=? AND actor_kind=? AND actor_id=?
                   ORDER BY status,priority DESC,id LIMIT 50""",
                (campaign_id, actor_kind, actor_id),
            ).fetchall()
        ]
        plans = [
            self._decode_plan_db(db, row)
            for row in db.execute(
                """SELECT * FROM agency_plans WHERE campaign_id=? AND actor_kind=? AND actor_id=?
                   ORDER BY created_world_time DESC,id DESC LIMIT 20""",
                (campaign_id, actor_kind, actor_id),
            ).fetchall()
        ]
        emotions = []
        for row in db.execute(
            """SELECT event_id,emotion_type,valence,arousal,intensity,active,appraisal_json
               FROM agency_emotions WHERE campaign_id=? AND actor_kind=? AND actor_id=?
               ORDER BY active DESC,intensity DESC,event_id DESC LIMIT 20""",
            (campaign_id, actor_kind, actor_id),
        ).fetchall():
            item = dict(row)
            item["active"] = bool(item["active"])
            item["appraisal"] = self._loads(item.pop("appraisal_json"), {})
            emotions.append(item)
        return {
            "contract_version": AGENCY_CONTRACT_VERSION,
            "actor": {
                "kind": actor_kind,
                "id": actor_id,
                "location": actor["location"],
            },
            "affordances": [
                self._private_affordance_projection(item)
                for item in self._discover_affordances_db(
                    db, campaign_id, actor_kind, actor_id
                )
            ],
            "goals": goals,
            "plans": plans,
            "survival_decision": (
                NpcSurvivalDecisions(self).read_db(db, campaign_id, actor_id)
                if actor_kind == "npc" else {}
            ),
            "personality_values": self._personality_db(
                db, campaign_id, actor_kind, actor_id
            ),
            "emotions": emotions,
            "memories": self._recall_memories_db(
                db, campaign_id, actor_kind, actor_id, limit=8, mark_recalled=False
            ),
        }

    def private_snapshot(
        self, campaign_id: str, actor_kind: str, actor_id: str
    ) -> dict[str, Any]:
        with self.e._db() as db:
            return self._private_snapshot_db(db, campaign_id, actor_kind, actor_id)

    def public_snapshot_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> dict[str, Any]:
        """Return a closed projection; cognition, goals, plans and memory are absent."""

        actor = self._actor_db(db, campaign_id, actor_kind, actor_id)
        affordances = self._discover_affordances_db(
            db, campaign_id, actor_kind, actor_id, include_private=False
        )
        public_affordances: list[dict[str, Any]] = []
        for item in affordances:
            projected = {
                "id": item["id"],
                "operator_id": item["operator_id"],
                "location_id": item.get("location_id"),
            }
            if actor_kind == "character":
                try:
                    quote = self._public_affordance_quote_db(
                        db, campaign_id, actor_kind, actor_id, str(item["id"])
                    )
                except PublicAffordanceError:
                    continue
                projected.update(
                    {
                        "capability": "agency.affordance.execute",
                        "parameters": {"affordance_id": item["id"]},
                        "cost_minutes": quote["cost_minutes"],
                        "execution_profile": quote["profile"],
                        "description": "Survey known local services; no new discoveries are promised.",
                        "discovery_policy": "public_directory_only",
                    }
                )
            public_affordances.append(projected)
        result = {
            "contract_version": AGENCY_CONTRACT_VERSION,
            "actor": {
                "kind": actor_kind,
                "id": actor_id,
                "location": actor["location"],
            },
            "available_affordances": public_affordances,
        }
        _canonical(result)
        return result

    def public_snapshot(
        self, campaign_id: str, actor_kind: str, actor_id: str
    ) -> dict[str, Any]:
        with self.e._db() as db:
            return self.public_snapshot_db(db, campaign_id, actor_kind, actor_id)

    def dispatch(
        self, operation: str, campaign_id: str, payload: Mapping[str, Any] | None = None
    ) -> Any:
        data = dict(payload or {})
        if operation == "save_affordance":
            return self.save_affordance(campaign_id, **data)
        if operation == "remove_affordance":
            return self.remove_affordance(campaign_id, **data)
        if operation == "discover_affordances":
            return self.discover_affordances(campaign_id, **data)
        if operation == "evaluate_affordance":
            return self.evaluate_affordance(campaign_id, **data)
        if operation == "save_goal":
            return self.save_goal(campaign_id, **data)
        if operation == "create_plan":
            return self.create_plan(campaign_id, **data)
        if operation == "replan":
            return self.replan(campaign_id, **data)
        if operation == "execute_next_step":
            return self.execute_next_step(campaign_id, **data)
        if operation == "set_personality_value":
            return self.set_personality_value(campaign_id, **data)
        if operation == "appraise_event":
            return self.appraise_event(campaign_id, **data)
        if operation == "recall_memories":
            return self.recall_memories(campaign_id, **data)
        if operation == "legacy_goal_candidates":
            return self.legacy_goal_candidates(campaign_id, **data)
        if operation == "legacy_action_candidates":
            return self.legacy_action_candidates(campaign_id, **data)
        if operation == "private_snapshot":
            return self.private_snapshot(campaign_id, **data)
        if operation == "public_snapshot":
            return self.public_snapshot(campaign_id, **data)
        raise KeyError(f"unknown agency operation: {operation}")
