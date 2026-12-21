"""Bounded, opt-in NPC consumable policies on the canonical world clock.

Policies only register episodes through ItemManagement -> Agency -> MOP. They
never mutate inventory/needs directly and never authorize player automation,
trade, transfer, or equipment use.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import sys
from collections.abc import Mapping
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .item_management import ItemManagementKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


ITEM_POLICY_VERSION = "WE-ITEM-POLICY-1.0"
MAX_POLICIES_PER_BOUNDARY = 64
MAX_CADENCE_DAYS = 31
MAX_COOLDOWN_MINUTES = 60 * 24 * 365

ITEM_POLICY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS item_actor_profiles (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    body_tags_json TEXT NOT NULL DEFAULT '[]',
    slot_capacities_json TEXT NOT NULL DEFAULT '{}',
    manipulators_json TEXT NOT NULL DEFAULT '{}',
    diet_json TEXT NOT NULL DEFAULT '{}',
    carrying_capacity_kg REAL CHECK(carrying_capacity_kg IS NULL OR carrying_capacity_kg >= 0),
    carrying_capacity_l REAL CHECK(carrying_capacity_l IS NULL OR carrying_capacity_l >= 0),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    profile_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS item_need_policies (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    need TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    cadence_days INTEGER NOT NULL CHECK(cadence_days BETWEEN 1 AND 31),
    trigger_at REAL NOT NULL CHECK(trigger_at BETWEEN 0 AND 100),
    reset_below REAL NOT NULL CHECK(reset_below BETWEEN 0 AND 100),
    cooldown_minutes INTEGER NOT NULL DEFAULT 0 CHECK(cooldown_minutes BETWEEN 0 AND 525600),
    next_due_world_time TEXT NOT NULL,
    cooldown_until_world_time TEXT,
    armed INTEGER NOT NULL DEFAULT 1 CHECK(armed IN (0,1)),
    generation INTEGER NOT NULL DEFAULT 0 CHECK(generation >= 0),
    options_json TEXT NOT NULL DEFAULT '[]',
    policy_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,npc_id,need),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_item_need_policies_due
    ON item_need_policies(campaign_id,enabled,next_due_world_time,id);
CREATE TABLE IF NOT EXISTS item_policy_episodes (
    campaign_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    generation INTEGER NOT NULL,
    npc_id TEXT NOT NULL,
    need TEXT NOT NULL,
    request_id TEXT NOT NULL,
    goal_id TEXT,
    status TEXT NOT NULL CHECK(status IN ('pending','registered','deferred_incapacitated','blocked_stock','blocked_profile','suppressed_existing_consumption','completed','cancelled')),
    blocked_code TEXT,
    need_value REAL NOT NULL CHECK(need_value BETWEEN 0 AND 100),
    created_world_time TEXT NOT NULL,
    resolved_world_time TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,policy_id,generation),
    UNIQUE(campaign_id,request_id),
    FOREIGN KEY(campaign_id,policy_id) REFERENCES item_need_policies(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_item_policy_episodes_policy
    ON item_policy_episodes(campaign_id,policy_id,generation DESC);
"""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("item policy timestamps must be timezone-aware")
    return result.astimezone(timezone.utc)


def prepare_item_policy_schema_db(db: sqlite3.Connection) -> None:
    """Install additive policy/profile tables without claiming schema ownership."""
    statement = ""
    for char in ITEM_POLICY_SCHEMA:
        statement += char
        if char == ";" and sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete item policy schema statement")
    columns = {str(row["name"]) for row in db.execute("PRAGMA table_info(item_actor_profiles)").fetchall()}
    if "carrying_capacity_kg" not in columns:
        db.execute("ALTER TABLE item_actor_profiles ADD COLUMN carrying_capacity_kg REAL")
    if "carrying_capacity_l" not in columns:
        db.execute("ALTER TABLE item_actor_profiles ADD COLUMN carrying_capacity_l REAL")


class ItemPolicyKernel:
    """Internal scheduler for explicit one-NPC/one-need consumable policies."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine
        self.items = ItemManagementKernel(engine)

    @staticmethod
    def _strings(value: Any, field: str, maximum: int) -> list[str]:
        if not isinstance(value, list) or len(value) > maximum:
            raise ValueError(f"{field} must contain 0-{maximum} identifiers")
        output: list[str] = []
        for index, item in enumerate(value):
            if not isinstance(item, str) or not item or len(item) > 80:
                raise ValueError(f"{field}[{index}] must be a short identifier")
            output.append(item)
        if len(set(output)) != len(output):
            raise ValueError(f"{field} must not contain duplicates")
        return sorted(output)

    @staticmethod
    def _counts(value: Any, field: str) -> dict[str, int]:
        if not isinstance(value, Mapping) or len(value) > 32:
            raise ValueError(f"{field} must be an object of at most 32 counts")
        output: dict[str, int] = {}
        for key, count in value.items():
            if not isinstance(key, str) or not key or len(key) > 80:
                raise ValueError(f"{field} keys must be short identifiers")
            if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 16:
                raise ValueError(f"{field} values must be integers 0..16")
            output[key] = count
        return dict(sorted(output.items()))

    def _profile(self, *, body_tags: Any, slot_capacities: Any, manipulators: Any, diet: Any, carrying_capacity_kg: Any = None, carrying_capacity_l: Any = None) -> dict[str, Any]:
        if not isinstance(diet, Mapping) or set(diet) != {"accepted_item_tags"}:
            raise ValueError("diet must contain exactly accepted_item_tags")
        accepted = self._strings(diet["accepted_item_tags"], "diet.accepted_item_tags", 32)
        if not accepted:
            raise ValueError("diet.accepted_item_tags must not be empty")
        if carrying_capacity_kg is None:
            capacity = None
        elif isinstance(carrying_capacity_kg, bool) or not isinstance(carrying_capacity_kg, (int, float)) or not math.isfinite(float(carrying_capacity_kg)) or float(carrying_capacity_kg) < 0:
            raise ValueError("carrying_capacity_kg must be null or a finite non-negative number")
        else:
            capacity = float(carrying_capacity_kg)
        result = {"body_tags": self._strings(body_tags, "body_tags", 32),
                "slot_capacities": self._counts(slot_capacities, "slot_capacities"),
                "manipulators": self._counts(manipulators, "manipulators"),
                "diet": {"accepted_item_tags": accepted}, "carrying_capacity_kg": capacity}
        # Preserve the exact digest of profiles written before volume limits.
        if carrying_capacity_l is not None:
            if type(carrying_capacity_l) not in (float, int) or not 0 <= carrying_capacity_l <= sys.float_info.max:
                raise ValueError("carrying_capacity_l must be null or a finite non-negative number")
            result["carrying_capacity_l"] = float(carrying_capacity_l)
        return result

    def get_item_actor_profile_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any] | None:
        row = db.execute("SELECT * FROM item_actor_profiles WHERE campaign_id=? AND actor_kind=? AND actor_id=?", (campaign_id, actor_kind, actor_id)).fetchone()
        if row is None:
            return None
        try:
            profile = self._profile(body_tags=self.e._loads(row["body_tags_json"]), slot_capacities=self.e._loads(row["slot_capacities_json"]), manipulators=self.e._loads(row["manipulators_json"]), diet=self.e._loads(row["diet_json"]), carrying_capacity_kg=row["carrying_capacity_kg"], carrying_capacity_l=row["carrying_capacity_l"])
        except (TypeError, ValueError) as exc:
            raise ValueError("stored item actor profile is invalid") from exc
        if _digest(profile) != str(row["profile_digest"]):
            # The nullable capacity field is an additive migration.  Existing
            # profiles were digested before it existed, so NULL retains the
            # old digest shape until an explicit profile write upgrades it.
            legacy = {key: value for key, value in profile.items() if key != "carrying_capacity_kg"}
            if profile["carrying_capacity_kg"] is not None or _digest(legacy) != str(row["profile_digest"]):
                raise ValueError("stored item actor profile integrity mismatch")
        return {"actor_kind": str(row["actor_kind"]), "actor_id": str(row["actor_id"]), "enabled": bool(row["enabled"]), **profile}

    def configure_actor_profile(self, campaign_id: str, actor_kind: str, actor_id: str, *, body_tags: list[str], slot_capacities: Mapping[str, int], manipulators: Mapping[str, int], diet: Mapping[str, Any], carrying_capacity_kg: float | None = None, carrying_capacity_l: float | None = None, enabled: bool = True, _db: sqlite3.Connection | None = None) -> dict[str, Any]:
        if actor_kind not in {"character", "npc"}:
            raise ValueError("actor_kind must be character or npc")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        campaign_id = self.items.mechanisms._validate_id(campaign_id, "campaign_id")
        actor_id = self.items.mechanisms._validate_id(actor_id, "actor_id")
        profile = self._profile(body_tags=body_tags, slot_capacities=slot_capacities, manipulators=manipulators, diet=diet, carrying_capacity_kg=carrying_capacity_kg, carrying_capacity_l=carrying_capacity_l)
        table = "npcs" if actor_kind == "npc" else "characters"
        with (nullcontext(_db) if _db is not None else self.e._write_db()) as db:
            if db.execute(f"SELECT 1 FROM {table} WHERE campaign_id=? AND id=?", (campaign_id, actor_id)).fetchone() is None:
                raise KeyError(f"unknown {actor_kind}: {actor_id}")
            now = self.e._now()
            db.execute("""INSERT INTO item_actor_profiles(campaign_id,actor_kind,actor_id,body_tags_json,slot_capacities_json,manipulators_json,diet_json,carrying_capacity_kg,carrying_capacity_l,enabled,profile_digest,created_at,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,actor_kind,actor_id) DO UPDATE SET
                          body_tags_json=excluded.body_tags_json,slot_capacities_json=excluded.slot_capacities_json,manipulators_json=excluded.manipulators_json,diet_json=excluded.diet_json,carrying_capacity_kg=excluded.carrying_capacity_kg,carrying_capacity_l=excluded.carrying_capacity_l,enabled=excluded.enabled,profile_digest=excluded.profile_digest,updated_at=excluded.updated_at""",
                       (campaign_id, actor_kind, actor_id, self.e._dumps(profile["body_tags"]), self.e._dumps(profile["slot_capacities"]), self.e._dumps(profile["manipulators"]), self.e._dumps(profile["diet"]), profile["carrying_capacity_kg"], profile.get("carrying_capacity_l"), int(enabled), _digest(profile), now, now))
            return self.get_item_actor_profile_db(db, campaign_id, actor_kind, actor_id) or {}

    def configure_actor_profile_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, **kwargs: Any) -> dict[str, Any]:
        """Write an explicit profile inside a caller-owned world transaction."""
        return self.configure_actor_profile(campaign_id, actor_kind, actor_id, _db=db, **kwargs)

    def _policy(self, policy_id: Any, npc_id: Any, need: Any, *, options: Any, cadence_days: Any, trigger_at: Any, reset_below: Any, cooldown_minutes: Any) -> dict[str, Any]:
        policy_id = self.items.mechanisms._validate_id(policy_id, "policy_id")
        npc_id = self.items.mechanisms._validate_id(npc_id, "npc_id")
        need = self.items.mechanisms._validate_id(need, "need")
        if isinstance(cadence_days, bool) or not isinstance(cadence_days, int) or not 1 <= cadence_days <= MAX_CADENCE_DAYS:
            raise ValueError(f"cadence_days must be 1-{MAX_CADENCE_DAYS}")
        if isinstance(cooldown_minutes, bool) or not isinstance(cooldown_minutes, int) or not 0 <= cooldown_minutes <= MAX_COOLDOWN_MINUTES:
            raise ValueError(f"cooldown_minutes must be 0-{MAX_COOLDOWN_MINUTES}")
        for field, value in (("trigger_at", trigger_at), ("reset_below", reset_below)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= float(value) <= 100:
                raise ValueError(f"{field} must be a finite number 0..100")
        trigger, reset = float(trigger_at), float(reset_below)
        if reset >= trigger:
            raise ValueError("reset_below must be less than trigger_at for hysteresis")
        normalized = self.items._normalize_options(options)
        if any(str(option["need"]) != need for option in normalized):
            raise ValueError("every policy option must serve the policy need")
        if any(float(option["min_need"]) > trigger for option in normalized):
            raise ValueError("option min_need must not exceed trigger_at")
        return {"id": policy_id, "npc_id": npc_id, "need": need, "cadence_days": cadence_days,
                "trigger_at": trigger, "reset_below": reset, "cooldown_minutes": cooldown_minutes,
                "options": normalized}

    @staticmethod
    def _policy_document(policy: Mapping[str, Any]) -> dict[str, Any]:
        return {"contract": ITEM_POLICY_VERSION, **dict(policy)}

    def _decode_policy(self, row: sqlite3.Row) -> dict[str, Any]:
        policy = {"id": str(row["id"]), "npc_id": str(row["npc_id"]), "need": str(row["need"]),
                  "cadence_days": int(row["cadence_days"]), "trigger_at": float(row["trigger_at"]),
                  "reset_below": float(row["reset_below"]), "cooldown_minutes": int(row["cooldown_minutes"]),
                  "options": self.items._normalize_options(self.e._loads(row["options_json"]))}
        if _digest(self._policy_document(policy)) != str(row["policy_digest"]):
            raise ValueError("stored item policy integrity mismatch")
        return {"campaign_id": str(row["campaign_id"]), **policy, "enabled": bool(row["enabled"]),
                "next_due_world_time": str(row["next_due_world_time"]), "cooldown_until_world_time": row["cooldown_until_world_time"],
                "armed": bool(row["armed"]), "generation": int(row["generation"])}

    def _cancel_policy_db(self, db: sqlite3.Connection, campaign_id: str, policy_id: str, *, reason: str) -> int:
        now = self.e._now()
        goals = db.execute("""SELECT goal_id FROM item_policy_episodes WHERE campaign_id=? AND policy_id=? AND status='registered'""", (campaign_id, policy_id)).fetchall()
        for row in goals:
            if row["goal_id"]:
                db.execute("UPDATE agency_plans SET status='abandoned',updated_at=? WHERE campaign_id=? AND goal_id=? AND status='active'", (now, campaign_id, row["goal_id"]))
                db.execute("UPDATE agency_goals SET status='abandoned',updated_at=? WHERE campaign_id=? AND id=? AND status='active'", (now, campaign_id, row["goal_id"]))
        return int(db.execute("""UPDATE item_policy_episodes SET status='cancelled',blocked_code=?,resolved_world_time=?,updated_at=?
                                WHERE campaign_id=? AND policy_id=? AND status IN ('pending','registered','deferred_incapacitated','blocked_stock','blocked_profile')""", (reason, now, now, campaign_id, policy_id)).rowcount)

    def configure(self, campaign_id: str, policy_id: str, npc_id: str, *, need: str, options: list[Mapping[str, Any]], cadence_days: int = 1, trigger_at: float = 70, reset_below: float = 40, cooldown_minutes: int = 0, enabled: bool = True, _db: sqlite3.Connection | None = None) -> dict[str, Any]:
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        campaign_id = self.items.mechanisms._validate_id(campaign_id, "campaign_id")
        policy = self._policy(policy_id, npc_id, need, options=options, cadence_days=cadence_days, trigger_at=trigger_at, reset_below=reset_below, cooldown_minutes=cooldown_minutes)
        digest = _digest(self._policy_document(policy))
        with (nullcontext(_db) if _db is not None else self.e._write_db()) as db:
            campaign = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if campaign is None:
                raise KeyError(f"unknown campaign: {campaign_id}")
            if db.execute("SELECT 1 FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, policy["npc_id"])).fetchone() is None:
                raise KeyError(f"unknown npc: {policy['npc_id']}")
            if self.get_item_actor_profile_db(db, campaign_id, "npc", policy["npc_id"]) is None:
                raise ValueError("NPC item policy requires an explicit actor profile")
            if db.execute("SELECT 1 FROM npc_needs WHERE campaign_id=? AND npc_id=? AND need=?", (campaign_id, policy["npc_id"], policy["need"])).fetchone() is None:
                raise KeyError(f"unknown npc need: {policy['npc_id']}/{policy['need']}")
            for option in policy["options"]:
                if db.execute("SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, option["item_id"])).fetchone() is None:
                    raise KeyError(f"unknown item: {option['item_id']}")
            old = db.execute("SELECT * FROM item_need_policies WHERE campaign_id=? AND id=?", (campaign_id, policy["id"])).fetchone()
            if old is not None and str(old["policy_digest"]) == digest and bool(old["enabled"]) == enabled:
                return self._decode_policy(old)
            now = self.e._now()
            if old is not None:
                self._cancel_policy_db(db, campaign_id, policy["id"], reason="policy_reconfigured")
            generation = int(old["generation"]) + 1 if old is not None else 0
            next_due = (_utc(str(campaign["world_time"])) + timedelta(days=policy["cadence_days"])).isoformat()
            db.execute("""INSERT INTO item_need_policies(campaign_id,id,npc_id,need,enabled,cadence_days,trigger_at,reset_below,cooldown_minutes,next_due_world_time,cooldown_until_world_time,armed,generation,options_json,policy_digest,created_at,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?,?,NULL,1,?,?,?, ?,?)
                          ON CONFLICT(campaign_id,id) DO UPDATE SET npc_id=excluded.npc_id,need=excluded.need,enabled=excluded.enabled,cadence_days=excluded.cadence_days,trigger_at=excluded.trigger_at,reset_below=excluded.reset_below,cooldown_minutes=excluded.cooldown_minutes,next_due_world_time=excluded.next_due_world_time,cooldown_until_world_time=NULL,armed=1,generation=excluded.generation,options_json=excluded.options_json,policy_digest=excluded.policy_digest,updated_at=excluded.updated_at""",
                       (campaign_id, policy["id"], policy["npc_id"], policy["need"], int(enabled), policy["cadence_days"], policy["trigger_at"], policy["reset_below"], policy["cooldown_minutes"], next_due, generation, self.e._dumps(policy["options"]), digest, now, now))
            return self._decode_policy(db.execute("SELECT * FROM item_need_policies WHERE campaign_id=? AND id=?", (campaign_id, policy["id"])).fetchone())

    def configure_db(self, db: sqlite3.Connection, campaign_id: str, policy_id: str, npc_id: str, **kwargs: Any) -> dict[str, Any]:
        """Configure a policy inside a caller-owned transaction."""
        return self.configure(campaign_id, policy_id, npc_id, _db=db, **kwargs)

    def cancel(self, campaign_id: str, policy_id: str, *, reason: str = "cancelled") -> dict[str, Any]:
        campaign_id = self.items.mechanisms._validate_id(campaign_id, "campaign_id")
        policy_id = self.items.mechanisms._validate_id(policy_id, "policy_id")
        if not isinstance(reason, str) or not 1 <= len(reason) <= 120:
            raise ValueError("reason must be 1-120 characters")
        with self.e._write_db() as db:
            if db.execute("SELECT 1 FROM item_need_policies WHERE campaign_id=? AND id=?", (campaign_id, policy_id)).fetchone() is None:
                raise KeyError(f"unknown item policy: {policy_id}")
            cancelled = self._cancel_policy_db(db, campaign_id, policy_id, reason=reason)
            db.execute("UPDATE item_need_policies SET enabled=0,updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, policy_id))
            return {"campaign_id": campaign_id, "id": policy_id, "enabled": False, "cancelled_episodes": cancelled}

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        return db.execute("SELECT 1 FROM item_need_policies WHERE campaign_id=? AND enabled=1 LIMIT 1", (campaign_id,)).fetchone() is not None

    def next_boundary_db(self, db: sqlite3.Connection, campaign_id: str, start: datetime, end: datetime) -> datetime | None:
        start, end = _utc(start), _utc(end)
        if end <= start:
            return None
        row = db.execute("SELECT MIN(next_due_world_time) AS due FROM item_need_policies WHERE campaign_id=? AND enabled=1", (campaign_id,)).fetchone()
        if row is None or row["due"] is None:
            return None
        due = _utc(str(row["due"]))
        if due <= start:
            raise ValueError("ITEM_POLICY_OVERDUE_REQUIRES_RECONCILIATION")
        return due if due <= end else None

    def _profile_options_db(self, db: sqlite3.Connection, campaign_id: str, npc_id: str, options: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        profile = self.get_item_actor_profile_db(db, campaign_id, "npc", npc_id)
        if profile is None or not profile["enabled"] or int(profile["manipulators"].get("mouth", 0)) < 1:
            return [], "profile_unavailable"
        accepted = set(profile["diet"]["accepted_item_tags"])
        diet_options: list[dict[str, Any]] = []
        stock_options: list[dict[str, Any]] = []
        for option in options:
            item = db.execute("SELECT tags_json FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, option["item_id"])).fetchone()
            tags = self.e._loads(item["tags_json"]) if item is not None else []
            if not isinstance(tags, list) or not accepted.intersection(str(tag) for tag in tags):
                continue
            diet_options.append(option)
            stock = db.execute("SELECT qty FROM inventories WHERE campaign_id=? AND owner_kind='npc' AND owner_id=? AND item_id=?", (campaign_id, npc_id, option["item_id"])).fetchone()
            if stock is not None and float(stock["qty"]) >= float(option["quantity"]):
                stock_options.append(option)
        if not diet_options:
            return [], "diet_ineligible"
        return (stock_options, None if stock_options else "stock_unavailable")

    def _set_episode_db(self, db: sqlite3.Connection, campaign_id: str, policy: Mapping[str, Any], generation: int, status: str, need_value: float, event_time: datetime, *, blocked_code: str | None = None, goal_id: str | None = None) -> sqlite3.Row:
        request_id = f"item-policy:{policy['id']}:{generation}"
        now = self.e._now()
        db.execute("""INSERT INTO item_policy_episodes(campaign_id,policy_id,generation,npc_id,need,request_id,goal_id,status,blocked_code,need_value,created_world_time,resolved_world_time,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,?)
                      ON CONFLICT(campaign_id,policy_id,generation) DO UPDATE SET goal_id=COALESCE(excluded.goal_id,item_policy_episodes.goal_id),status=excluded.status,blocked_code=excluded.blocked_code,need_value=excluded.need_value,resolved_world_time=CASE WHEN excluded.status IN ('completed','cancelled') THEN excluded.created_world_time ELSE item_policy_episodes.resolved_world_time END,updated_at=excluded.updated_at""",
                   (campaign_id, policy["id"], generation, policy["npc_id"], policy["need"], request_id, goal_id, status, blocked_code, need_value, event_time.isoformat(), now))
        return db.execute("SELECT * FROM item_policy_episodes WHERE campaign_id=? AND policy_id=? AND generation=?", (campaign_id, policy["id"], generation)).fetchone()

    def _refresh_registered_db(self, db: sqlite3.Connection, campaign_id: str, episode: sqlite3.Row, event_time: datetime) -> str:
        if str(episode["status"]) != "registered" or not episode["goal_id"]:
            return str(episode["status"])
        goal = db.execute("SELECT status FROM agency_goals WHERE campaign_id=? AND id=?", (campaign_id, episode["goal_id"])).fetchone()
        if goal is None or str(goal["status"]) in {"abandoned", "blocked"}:
            db.execute("UPDATE item_policy_episodes SET status='cancelled',blocked_code='agency_goal_cancelled',resolved_world_time=?,updated_at=? WHERE campaign_id=? AND policy_id=? AND generation=?", (event_time.isoformat(), self.e._now(), campaign_id, episode["policy_id"], episode["generation"]))
            return "cancelled"
        if str(goal["status"]) == "completed":
            db.execute("UPDATE item_policy_episodes SET status='completed',blocked_code=NULL,resolved_world_time=?,updated_at=? WHERE campaign_id=? AND policy_id=? AND generation=?", (event_time.isoformat(), self.e._now(), campaign_id, episode["policy_id"], episode["generation"]))
            return "completed"
        return "registered"

    def _attempt_episode_db(self, db: sqlite3.Connection, campaign_id: str, policy: Mapping[str, Any], npc: sqlite3.Row, *, generation: int, need_value: float, event_time: datetime) -> str:
        if str(npc["status"]) != "alive" or int(npc["hp"]) <= 0:
            self._set_episode_db(db, campaign_id, policy, generation, "deferred_incapacitated", need_value, event_time, blocked_code="actor_incapacitated")
            return "deferred_incapacitated"
        prior = db.execute("""SELECT 1 FROM agency_goals WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active' AND source_kind='item_management' LIMIT 1""", (campaign_id, policy["npc_id"])).fetchone()
        if prior is not None:
            self._set_episode_db(db, campaign_id, policy, generation, "suppressed_existing_consumption", need_value, event_time, blocked_code="active_consumption_goal")
            return "suppressed_existing_consumption"
        options, blocked = self._profile_options_db(db, campaign_id, policy["npc_id"], policy["options"])
        if not options:
            status = "blocked_stock" if blocked == "stock_unavailable" else "blocked_profile"
            self._set_episode_db(db, campaign_id, policy, generation, status, need_value, event_time, blocked_code=blocked)
            return status
        try:
            goal = self.items.request_consumption_db(db, campaign_id, f"item-policy:{policy['id']}:{generation}", policy["npc_id"], options=options)
        except (KeyError, TypeError, ValueError):
            self._set_episode_db(db, campaign_id, policy, generation, "cancelled", need_value, event_time, blocked_code="registration_rejected")
            return "cancelled"
        self._set_episode_db(db, campaign_id, policy, generation, "registered", need_value, event_time, goal_id=str(goal["id"]))
        return "registered"

    def advance_db(self, db: sqlite3.Connection, campaign_id: str, event_time: datetime, *, revision: int, limit: int = MAX_POLICIES_PER_BOUNDARY) -> dict[str, Any]:
        """Refresh a bounded due set after daily need drift and before Agency."""
        event_time = _utc(event_time)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("revision must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_POLICIES_PER_BOUNDARY:
            raise ValueError(f"limit must be 1-{MAX_POLICIES_PER_BOUNDARY}")
        rows = db.execute("""SELECT * FROM item_need_policies WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?
                           ORDER BY next_due_world_time,id LIMIT ?""", (campaign_id, event_time.isoformat(), limit + 1)).fetchall()
        tally = {"examined": 0, "registered": 0, "rearmed": 0, "completed": 0, "cancelled": 0,
                 "deferred_incapacitated": 0, "blocked_stock": 0, "blocked_profile": 0,
                 "suppressed": 0, "disabled_dead": 0, "remaining_due": max(0, len(rows) - limit)}
        for row in rows[:limit]:
            policy = self._decode_policy(row)
            if _utc(policy["next_due_world_time"]) != event_time:
                raise ValueError("ITEM_POLICY_OVERDUE_REQUIRES_RECONCILIATION")
            tally["examined"] += 1
            db.execute("UPDATE item_need_policies SET next_due_world_time=?,updated_at=? WHERE campaign_id=? AND id=?", ((event_time + timedelta(days=policy["cadence_days"])).isoformat(), self.e._now(), campaign_id, policy["id"]))
            npc = db.execute("SELECT status,hp FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, policy["npc_id"])).fetchone()
            if npc is None or str(npc["status"]) == "dead":
                self._cancel_policy_db(db, campaign_id, policy["id"], reason="actor_dead")
                db.execute("UPDATE item_need_policies SET enabled=0,updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, policy["id"]))
                tally["disabled_dead"] += 1
                continue
            need = db.execute("SELECT value FROM npc_needs WHERE campaign_id=? AND npc_id=? AND need=?", (campaign_id, policy["npc_id"], policy["need"])).fetchone()
            if need is None:
                self._cancel_policy_db(db, campaign_id, policy["id"], reason="need_removed")
                db.execute("UPDATE item_need_policies SET enabled=0,updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, policy["id"]))
                tally["cancelled"] += 1
                continue
            value = float(need["value"])
            episode = db.execute("SELECT * FROM item_policy_episodes WHERE campaign_id=? AND policy_id=? ORDER BY generation DESC LIMIT 1", (campaign_id, policy["id"])).fetchone()
            status = self._refresh_registered_db(db, campaign_id, episode, event_time) if episode is not None else None
            if status == "completed":
                tally["completed"] += 1
            elif status == "cancelled":
                tally["cancelled"] += 1
            cooldown = policy["cooldown_until_world_time"]
            can_rearm = cooldown is None or _utc(str(cooldown)) <= event_time
            if not policy["armed"] and value <= policy["reset_below"] and can_rearm:
                db.execute("UPDATE item_need_policies SET armed=1,updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, policy["id"]))
                policy["armed"] = True
                tally["rearmed"] += 1
            # Stock/profile/incapacity refreshes reuse the exact same episode
            # identity. They never create a daily stream of new blocked goals.
            if (episode is not None and status in {"blocked_stock", "blocked_profile", "deferred_incapacitated"}
                    and value >= policy["trigger_at"]):
                status = self._attempt_episode_db(db, campaign_id, policy, npc, generation=int(episode["generation"]), need_value=value, event_time=event_time)
            elif policy["armed"] and value >= policy["trigger_at"]:
                generation = int(policy["generation"]) + 1
                cooldown_until = (event_time + timedelta(minutes=policy["cooldown_minutes"])).isoformat()
                db.execute("UPDATE item_need_policies SET armed=0,generation=?,cooldown_until_world_time=?,updated_at=? WHERE campaign_id=? AND id=?", (generation, cooldown_until, self.e._now(), campaign_id, policy["id"]))
                status = self._attempt_episode_db(db, campaign_id, policy, npc, generation=generation, need_value=value, event_time=event_time)
            if status == "registered":
                tally["registered"] += 1
            elif status == "deferred_incapacitated":
                tally["deferred_incapacitated"] += 1
            elif status == "blocked_stock":
                tally["blocked_stock"] += 1
            elif status == "blocked_profile":
                tally["blocked_profile"] += 1
            elif status == "suppressed_existing_consumption":
                tally["suppressed"] += 1
        if len(rows) > limit:
            tally["remaining_due"] = int(db.execute("SELECT COUNT(*) FROM item_need_policies WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?", (campaign_id, event_time.isoformat())).fetchone()[0])
        return {"event_time": event_time.isoformat(), **tally}

    def after_agency_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        event_time: datetime,
        *,
        revision: int,
        limit: int = MAX_POLICIES_PER_BOUNDARY,
    ) -> dict[str, Any]:
        """Reconcile completed policy episodes after Agency at the same boundary.

        This deliberately performs no new policy registration or consumption
        request.  It observes the committed agency result and only re-arms a
        hysteresis excursion when the authoritative persisted need is actually
        below its reset threshold.  The caller drains a positive
        ``remaining_due`` at the same timestamp under its transaction cap.
        """
        event_time = _utc(event_time)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("revision must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_POLICIES_PER_BOUNDARY:
            raise ValueError(f"limit must be 1-{MAX_POLICIES_PER_BOUNDARY}")
        rows = db.execute(
            """SELECT ep.*, p.reset_below,p.cooldown_until_world_time,p.armed
                 FROM item_policy_episodes AS ep
                 JOIN item_need_policies AS p
                   ON p.campaign_id=ep.campaign_id AND p.id=ep.policy_id
                 JOIN agency_goals AS g
                   ON g.campaign_id=ep.campaign_id AND g.id=ep.goal_id
                WHERE ep.campaign_id=? AND p.enabled=1 AND ep.status='registered'
                  AND g.status IN ('completed','abandoned','blocked')
                ORDER BY ep.created_world_time,ep.policy_id,ep.generation LIMIT ?""",
            (campaign_id, limit + 1),
        ).fetchall()
        tally = {"examined": 0, "completed": 0, "rearmed": 0, "cancelled": 0,
                 "remaining_due": max(0, len(rows) - limit)}
        for episode in rows[:limit]:
            tally["examined"] += 1
            status = self._refresh_registered_db(db, campaign_id, episode, event_time)
            if status == "cancelled":
                tally["cancelled"] += 1
                continue
            if status != "completed":
                continue
            tally["completed"] += 1
            need = db.execute(
                "SELECT value FROM npc_needs WHERE campaign_id=? AND npc_id=? AND need=?",
                (campaign_id, episode["npc_id"], episode["need"]),
            ).fetchone()
            cooldown = episode["cooldown_until_world_time"]
            cooled = cooldown is None or _utc(str(cooldown)) <= event_time
            if need is None or int(episode["armed"]) or not cooled:
                continue
            if float(need["value"]) <= float(episode["reset_below"]):
                db.execute(
                    "UPDATE item_need_policies SET armed=1,updated_at=? WHERE campaign_id=? AND id=?",
                    (self.e._now(), campaign_id, episode["policy_id"]),
                )
                tally["rearmed"] += 1
        if len(rows) > limit:
            tally["remaining_due"] = int(db.execute(
            """SELECT COUNT(*) FROM item_policy_episodes AS ep
                     JOIN item_need_policies AS p ON p.campaign_id=ep.campaign_id AND p.id=ep.policy_id
                     JOIN agency_goals AS g ON g.campaign_id=ep.campaign_id AND g.id=ep.goal_id
                    WHERE ep.campaign_id=? AND p.enabled=1 AND ep.status='registered'
                      AND g.status IN ('completed','abandoned','blocked')""",
                (campaign_id,),
            ).fetchone()[0])
        return {"event_time": event_time.isoformat(), **tally}

    def dispatch(self, operation: str, campaign_id: str, payload: Mapping[str, Any] | None = None) -> Any:
        data = dict(payload or {})
        operation = str(operation or "").strip().lower()
        if operation == "configure_actor_profile":
            return self.configure_actor_profile(campaign_id, **data)
        if operation == "configure":
            return self.configure(campaign_id, **data)
        if operation == "cancel":
            return self.cancel(campaign_id, **data)
        raise KeyError(f"unknown item policy operation: {operation}")


__all__ = ["ITEM_POLICY_VERSION", "ITEM_POLICY_SCHEMA", "ItemPolicyKernel", "prepare_item_policy_schema_db"]
