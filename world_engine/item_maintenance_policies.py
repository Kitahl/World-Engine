"""Explicit recurring NPC preferences for canonical equipment maintenance.

Policies select only existing owned, damaged/depleted, unequipped units and an
existing valid service at the NPC's current location.  EquipmentMaintenanceKernel
owns reservations, service capacity, job state, resource costs, and completion.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .action_errors import ActionContractError
from .equipment import EquipmentKernel
from .equipment_maintenance import EquipmentMaintenanceKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


ITEM_MAINTENANCE_POLICY_VERSION = "WE-ITEM-MAINTENANCE-POLICY-1.0"
MAX_POLICY_CANDIDATES = 32
MAX_POLICIES_PER_BOUNDARY = 64
MAX_LOCAL_SERVICES = 64
MAX_CADENCE_HOURS = 168


class _PolicyBlocked(Exception):
    """Expected bounded scheduling blocker safe to persist privately."""


ITEM_MAINTENANCE_POLICY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS item_maintenance_policies (
    campaign_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    cadence_hours INTEGER NOT NULL CHECK(cadence_hours BETWEEN 1 AND 168),
    next_due_world_time TEXT NOT NULL,
    last_processed_world_time TEXT,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
    last_decision TEXT,
    last_receipt_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,policy_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_item_maintenance_policy_due
    ON item_maintenance_policies(campaign_id,enabled,next_due_world_time,policy_id);
CREATE INDEX IF NOT EXISTS idx_item_maintenance_policy_npc
    ON item_maintenance_policies(campaign_id,npc_id,enabled,policy_id);
"""


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("item maintenance policy timestamps must be timezone-aware")
    return result.astimezone(timezone.utc)


class ItemMaintenancePolicyKernel:
    """Schedule finite, opt-in NPC maintenance decisions."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine
        self.equipment = EquipmentKernel(engine)
        self.maintenance = EquipmentMaintenanceKernel(engine)

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        statement = ""
        for line in ITEM_MAINTENANCE_POLICY_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise sqlite3.OperationalError(
                "incomplete item maintenance policy schema"
            )

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    def _world_time_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> datetime:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return _utc(str(row["world_time"]))

    @staticmethod
    def _next_hour_after(value: datetime) -> datetime:
        value = _utc(value)
        return value.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    def _normalize_candidates_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        raw: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
            raise TypeError("candidates must be an array")
        if not 1 <= len(raw) <= MAX_POLICY_CANDIDATES:
            raise ValueError(
                f"candidates must contain 1..{MAX_POLICY_CANDIDATES} entries"
            )
        result: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for index, value in enumerate(raw):
            if not isinstance(value, Mapping):
                raise TypeError(f"candidates.{index} must be an object")
            if set(value) != {"item_id", "action", "trigger_below"}:
                raise ValueError(
                    f"candidates.{index} must contain exactly item_id, action, and trigger_below"
                )
            item_id = self._id(value["item_id"], f"candidates.{index}.item_id")
            action = value["action"]
            if action not in {"repair", "recharge"}:
                raise ValueError(
                    f"candidates.{index}.action must be repair or recharge"
                )
            trigger = value["trigger_below"]
            if isinstance(trigger, bool) or not isinstance(trigger, int):
                raise TypeError(
                    f"candidates.{index}.trigger_below must be an integer"
                )
            if not 1 <= trigger <= 1_000_000:
                raise ValueError(
                    f"candidates.{index}.trigger_below must be in 1..1000000"
                )
            key = (item_id, str(action))
            if key in seen:
                raise ValueError("maintenance policy candidates must be unique")
            seen.add(key)
            profile = self.equipment._profile_db(db, campaign_id, item_id)
            recipe = profile["maintenance_actions"].get(action)
            maximum = (
                profile["durability_max"]
                if action == "repair"
                else profile["charge_capacity"]
            )
            if not recipe or maximum is None or trigger > int(maximum):
                raise ValueError(
                    f"candidates.{index} is not supported by its authored equipment profile"
                )
            result.append(
                {
                    "item_id": item_id,
                    "action": str(action),
                    "trigger_below": trigger,
                }
            )
        return result

    def _decode_policy(self, row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["enabled"] = bool(result["enabled"])
        result["candidates"] = self.e._loads(result.pop("candidates_json"))
        result["last_receipt"] = self.e._loads(
            result.pop("last_receipt_json") or "{}"
        )
        return result

    def configure_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy_id: str,
        npc_id: str,
        *,
        candidates: Sequence[Mapping[str, Any]],
        cadence_hours: int,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Store one explicit NPC preference inside a caller transaction."""

        campaign_id = self._id(campaign_id, "campaign_id")
        policy_id = self._id(policy_id, "policy_id")
        npc_id = self._id(npc_id, "npc_id")
        if isinstance(cadence_hours, bool) or not isinstance(cadence_hours, int):
            raise TypeError("cadence_hours must be an integer")
        if not 1 <= cadence_hours <= MAX_CADENCE_HOURS:
            raise ValueError("cadence_hours must be in 1..168")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        self.install_schema_db(db)
        if db.execute(
            "SELECT 1 FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone() is None:
            raise KeyError(f"unknown NPC: {npc_id}")
        normalized = self._normalize_candidates_db(db, campaign_id, candidates)
        candidates_json = self.e._dumps(normalized)
        old = db.execute(
            """SELECT * FROM item_maintenance_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        expected = {
            "npc_id": npc_id,
            "candidates_json": candidates_json,
            "cadence_hours": cadence_hours,
            "enabled": int(enabled),
        }
        if old is not None and all(old[key] == value for key, value in expected.items()):
            result = self._decode_policy(old)
            result["idempotent_replay"] = True
            result["changed"] = False
            return result
        if old is not None and db.execute(
            """SELECT 1 FROM equipment_maintenance_jobs
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?
                 AND status IN ('active','interrupted') LIMIT 1""",
            (campaign_id, str(old["npc_id"])),
        ).fetchone():
            raise ValueError(
                "cannot change a maintenance policy while its NPC has open maintenance"
            )
        world_time = self._world_time_db(db, campaign_id)
        next_due = world_time + timedelta(hours=cadence_hours)
        db.execute(
            """INSERT INTO item_maintenance_policies(
                   campaign_id,policy_id,npc_id,candidates_json,cadence_hours,
                   next_due_world_time,enabled,last_receipt_json,updated_at)
               VALUES(?,?,?,?,?,?,?,'{}',?)
               ON CONFLICT(campaign_id,policy_id) DO UPDATE SET
                   npc_id=excluded.npc_id,
                   candidates_json=excluded.candidates_json,
                   cadence_hours=excluded.cadence_hours,
                   next_due_world_time=excluded.next_due_world_time,
                   last_processed_world_time=NULL,
                   enabled=excluded.enabled,
                   attempt_count=0,
                   last_decision=NULL,
                   last_receipt_json='{}',
                   updated_at=excluded.updated_at""",
            (
                campaign_id,
                policy_id,
                npc_id,
                candidates_json,
                cadence_hours,
                next_due.isoformat(),
                int(enabled),
                self.e._now(),
            ),
        )
        row = db.execute(
            """SELECT * FROM item_maintenance_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        assert row is not None
        result = self._decode_policy(row)
        result["idempotent_replay"] = False
        result["changed"] = True
        return result

    def configure(
        self,
        campaign_id: str,
        policy_id: str,
        npc_id: str,
        *,
        candidates: Sequence[Mapping[str, Any]],
        cadence_hours: int,
        enabled: bool = True,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        policy_id = self._id(policy_id, "policy_id")
        npc_id = self._id(npc_id, "npc_id")
        with self.e._write_db() as db:
            result = self.configure_db(
                db,
                campaign_id,
                policy_id,
                npc_id,
                candidates=candidates,
                cadence_hours=cadence_hours,
                enabled=enabled,
            )
            if result["changed"]:
                revision = self.e._next_revision(db, campaign_id)
                when = self._world_time_db(db, campaign_id)
                self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    "item_maintenance_policy_configured",
                    "Recurring NPC item maintenance preference configured",
                    region=None,
                    actor_id=npc_id,
                    payload={
                        "policy_id": policy_id,
                        "enabled": enabled,
                        "candidate_count": len(result["candidates"]),
                        "version": ITEM_MAINTENANCE_POLICY_VERSION,
                    },
                    world_time_override=when.isoformat(),
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="npc",
                    principal_id=npc_id,
                )
                result["revision"] = revision
            return result

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        return db.execute(
            """SELECT 1 FROM item_maintenance_policies
               WHERE campaign_id=? AND enabled=1 LIMIT 1""",
            (campaign_id,),
        ).fetchone() is not None

    def next_boundary_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: datetime,
        end: datetime | None = None,
    ) -> datetime | None:
        row = db.execute(
            """SELECT MIN(next_due_world_time) AS due
               FROM item_maintenance_policies
               WHERE campaign_id=? AND enabled=1""",
            (campaign_id,),
        ).fetchone()
        if row is None or row["due"] is None:
            return None
        start = _utc(start)
        due = _utc(str(row["due"]))
        candidate = due if due > start else self._next_hour_after(start)
        return candidate if end is None or candidate <= _utc(end) else None

    def _open_job_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str
    ) -> sqlite3.Row | None:
        return db.execute(
            """SELECT job_id,status,unit_id,item_id,action,service_id
               FROM equipment_maintenance_jobs
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?
                 AND status IN ('active','interrupted')
               ORDER BY started_world_time,job_id LIMIT 1""",
            (campaign_id, npc_id),
        ).fetchone()

    def _eligible_unit_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        candidates: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
        for candidate in candidates:
            item_id = str(candidate["item_id"])
            action = str(candidate["action"])
            try:
                profile = self.equipment._profile_db(db, campaign_id, item_id)
            except ActionContractError:
                continue
            recipe = profile["maintenance_actions"].get(action)
            maximum = (
                profile["durability_max"]
                if action == "repair"
                else profile["charge_capacity"]
            )
            if recipe is None or maximum is None:
                continue
            column = (
                "durability_remaining"
                if action == "repair"
                else "charges_remaining"
            )
            row = db.execute(
                f"""SELECT * FROM equipment_units u
                    WHERE u.campaign_id=? AND u.owner_kind='npc'
                      AND u.owner_id=? AND u.item_id=? AND u.equipped=0
                      AND u.{column} IS NOT NULL AND u.{column}<?
                      AND NOT EXISTS(
                          SELECT 1 FROM equipment_maintenance_jobs j
                          WHERE j.campaign_id=u.campaign_id
                            AND j.unit_id=u.unit_id
                            AND j.status IN ('active','interrupted')
                      )
                    ORDER BY u.{column},u.unit_id LIMIT 1""",
                (
                    campaign_id,
                    npc_id,
                    item_id,
                    int(candidate["trigger_below"]),
                ),
            ).fetchone()
            if row is not None:
                return dict(candidate), dict(row), dict(recipe)
        return None

    def _valid_service_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        service_kind: str,
    ) -> str | None:
        rows = db.execute(
            """SELECT id FROM town_services
               WHERE campaign_id=? AND location_id=? AND kind=?
               ORDER BY id LIMIT ?""",
            (campaign_id, location_id, service_kind, MAX_LOCAL_SERVICES + 1),
        ).fetchall()
        for row in rows[:MAX_LOCAL_SERVICES]:
            try:
                self.maintenance._service_db(
                    db,
                    campaign_id,
                    str(row["id"]),
                    location_id=location_id,
                    service_kind=service_kind,
                    require_public=False,
                )
            except ActionContractError:
                continue
            return str(row["id"])
        if len(rows) > MAX_LOCAL_SERVICES:
            raise _PolicyBlocked("local maintenance service search exceeded its bound")
        return None

    @staticmethod
    def _maintenance_blocker(exc: Exception) -> str:
        if isinstance(exc, ActionContractError):
            if exc.field == "service_id":
                return "service_or_capacity_unavailable"
            if exc.field in {"unit_id", "action"}:
                return "eligible_unit_changed"
            return "maintenance_prerequisites_unavailable"
        text = str(exc).lower()
        if isinstance(exc, _PolicyBlocked) and "service search exceeded" in text:
            return "service_search_bounded"
        if "npc" in text or "actor" in text:
            return "actor_unavailable"
        return "maintenance_prerequisites_unavailable"

    def _process_policy_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy: sqlite3.Row,
        revision: int,
        when: datetime,
    ) -> tuple[str, dict[str, Any]]:
        npc_id = str(policy["npc_id"])
        actor = db.execute(
            """SELECT location,status,hp FROM npcs
               WHERE campaign_id=? AND id=?""",
            (campaign_id, npc_id),
        ).fetchone()
        if (
            actor is None
            or str(actor["status"]) != "alive"
            or float(actor["hp"]) <= 0
            or not actor["location"]
        ):
            return "actor_unavailable", {"decision": "actor_unavailable"}
        try:
            self.equipment._assert_out_of_combat_db(
                db, campaign_id, "npc", npc_id
            )
        except ActionContractError:
            return "actor_unavailable", {"decision": "actor_unavailable"}
        open_job = self._open_job_db(db, campaign_id, npc_id)
        if open_job is not None:
            return "maintenance_in_progress", {
                "decision": "maintenance_in_progress",
                "job_id": str(open_job["job_id"]),
                "status": str(open_job["status"]),
            }
        candidates = self.e._loads(policy["candidates_json"] or "[]")
        selected = self._eligible_unit_db(
            db, campaign_id, npc_id, candidates
        )
        if selected is None:
            return "no_eligible_unit", {"decision": "no_eligible_unit"}
        candidate, unit, recipe = selected
        service_id = self._valid_service_db(
            db,
            campaign_id,
            str(actor["location"]),
            str(recipe["service_kind"]),
        )
        if service_id is None:
            return "service_or_capacity_unavailable", {
                "decision": "service_or_capacity_unavailable"
            }
        attempt = int(policy["attempt_count"]) + 1
        token = hashlib.sha256(
            f"{campaign_id}:{policy['policy_id']}:{attempt}".encode("utf-8")
        ).hexdigest()[:24]
        request_id = f"item.maintenance.policy.{token}"
        result = self.maintenance.start_db(
            db,
            campaign_id,
            request_id,
            "npc",
            npc_id,
            str(unit["unit_id"]),
            str(candidate["action"]),
            service_id,
            revision=int(revision),
            when=when,
            autonomous=True,
        )
        return "started", {
            "decision": "started",
            "job_id": result["job_id"],
            "unit_id": result["unit_id"],
            "item_id": result["item_id"],
            "action": result["action"],
            "service_id": result["service_id"],
            "due_world_time": result["due_world_time"],
        }

    def step_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: datetime,
        *,
        limit: int = MAX_POLICIES_PER_BOUNDARY,
    ) -> dict[str, int]:
        when = _utc(when)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("maintenance policy limit must be an integer")
        if not 1 <= limit <= MAX_POLICIES_PER_BOUNDARY:
            raise ValueError(
                f"maintenance policy limit must be in 1..{MAX_POLICIES_PER_BOUNDARY}"
            )
        rows = db.execute(
            """SELECT * FROM item_maintenance_policies
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?
               ORDER BY next_due_world_time,last_processed_world_time,policy_id
               LIMIT ?""",
            (campaign_id, when.isoformat(), limit),
        ).fetchall()
        tally = {
            "policies_processed": 0,
            "jobs_started": 0,
            "jobs_waiting": 0,
            "no_eligible_unit": 0,
            "blocked": 0,
            "deferred": 0,
        }
        for policy in rows:
            savepoint = "item_maintenance_policy"
            decision: str
            receipt: dict[str, Any]
            try:
                db.execute(f"SAVEPOINT {savepoint}")
                decision, receipt = self._process_policy_db(
                    db, campaign_id, policy, int(revision), when
                )
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
            except (ActionContractError, _PolicyBlocked) as exc:
                db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
                decision = self._maintenance_blocker(exc)
                receipt = {"decision": decision}
            attempt = int(policy["attempt_count"]) + 1
            receipt = {
                **receipt,
                "policy_id": str(policy["policy_id"]),
                "world_time": when.isoformat(),
                "attempt": attempt,
            }
            next_due = when + timedelta(hours=int(policy["cadence_hours"]))
            db.execute(
                """UPDATE item_maintenance_policies
                   SET attempt_count=?,last_decision=?,last_receipt_json=?,
                       last_processed_world_time=?,next_due_world_time=?,updated_at=?
                   WHERE campaign_id=? AND policy_id=?""",
                (
                    attempt,
                    decision,
                    self.e._dumps(receipt),
                    when.isoformat(),
                    next_due.isoformat(),
                    self.e._now(),
                    campaign_id,
                    str(policy["policy_id"]),
                ),
            )
            tally["policies_processed"] += 1
            if decision == "started":
                tally["jobs_started"] += 1
            elif decision == "maintenance_in_progress":
                tally["jobs_waiting"] += 1
            elif decision == "no_eligible_unit":
                tally["no_eligible_unit"] += 1
            else:
                tally["blocked"] += 1

        deferred_to = self._next_hour_after(when)
        cursor = db.execute(
            """UPDATE item_maintenance_policies
               SET next_due_world_time=?,updated_at=?
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?""",
            (
                deferred_to.isoformat(),
                self.e._now(),
                campaign_id,
                when.isoformat(),
            ),
        )
        tally["deferred"] = max(0, int(cursor.rowcount))
        return tally

    def snapshot_db(
        self, db: sqlite3.Connection, campaign_id: str, *, limit: int = 128
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 128:
            raise ValueError("maintenance policy snapshot limit must be in 1..128")
        rows = db.execute(
            """SELECT * FROM item_maintenance_policies
               WHERE campaign_id=? ORDER BY policy_id LIMIT ?""",
            (campaign_id, limit + 1),
        ).fetchall()
        return {
            "version": ITEM_MAINTENANCE_POLICY_VERSION,
            "campaign_id": campaign_id,
            "policies": [self._decode_policy(row) for row in rows[:limit]],
            "truncated": len(rows) > limit,
            "limit": limit,
        }

    def snapshot(self, campaign_id: str, *, limit: int = 128) -> dict[str, Any]:
        with self.e._db() as db:
            return self.snapshot_db(db, campaign_id, limit=limit)

    def dispatch(
        self,
        operation: str,
        campaign_id: str,
        payload: Mapping[str, Any] | None = None,
    ) -> Any:
        operation = str(operation or "").strip().lower()
        params = dict(payload or {})
        if operation in {"configure", "configure_policy"}:
            policy_id = params.pop("policy_id", params.pop("id", None))
            npc_id = params.pop("npc_id", None)
            if policy_id is None or npc_id is None:
                raise ValueError("configure requires policy_id and npc_id")
            return self.configure(
                campaign_id, str(policy_id), str(npc_id), **params
            )
        if operation == "snapshot":
            return self.snapshot(campaign_id, **params)
        raise ValueError(f"unknown item maintenance policy operation: {operation}")


__all__ = [
    "ITEM_MAINTENANCE_POLICY_VERSION",
    "ItemMaintenancePolicyKernel",
    "MAX_POLICIES_PER_BOUNDARY",
]
