"""Timed, authored maintenance for persistent physical equipment units.

Maintenance owns reservations and jobs, but not inventory quantities or Rules
resources.  Starting a job reserves authored inputs; only settlement consumes
them and restores the unit.  All methods ending in ``_db`` participate in the
caller's transaction.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .action_errors import ActionContractError
from .public_visibility import is_publicly_visible

if TYPE_CHECKING:
    from .engine import WorldEngine


MAINTENANCE_SCHEMA_VERSION = "WE-EQUIPMENT-MAINTENANCE-1.0"
MAX_ACTIVE_JOBS = 64

MAINTENANCE_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS equipment_maintenance_jobs (
    campaign_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    unit_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('repair','recharge')),
    status TEXT NOT NULL CHECK(status IN ('active','interrupted','completed','cancelled')),
    location_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    service_kind TEXT NOT NULL,
    operator_id TEXT,
    duration_minutes INTEGER NOT NULL CHECK(duration_minutes > 0),
    remaining_minutes INTEGER NOT NULL CHECK(remaining_minutes >= 0),
    restore_amount INTEGER NOT NULL CHECK(restore_amount > 0),
    material_costs_json TEXT NOT NULL,
    rule_resource_costs_json TEXT NOT NULL,
    started_world_time TEXT NOT NULL,
    last_started_world_time TEXT,
    due_world_time TEXT,
    interruption_reason TEXT,
    completed_world_time TEXT,
    cancelled_world_time TEXT,
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,job_id),
    UNIQUE(campaign_id,request_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_equipment_maintenance_open_unit
    ON equipment_maintenance_jobs(campaign_id,unit_id)
    WHERE status IN ('active','interrupted');
CREATE INDEX IF NOT EXISTS idx_equipment_maintenance_due
    ON equipment_maintenance_jobs(campaign_id,status,due_world_time,job_id);
CREATE INDEX IF NOT EXISTS idx_equipment_maintenance_actor
    ON equipment_maintenance_jobs(campaign_id,actor_kind,actor_id,status,job_id);

CREATE TABLE IF NOT EXISTS equipment_material_reservations (
    campaign_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    owner_kind TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK(quantity > 0),
    PRIMARY KEY(campaign_id,job_id,item_id),
    FOREIGN KEY(campaign_id,job_id) REFERENCES equipment_maintenance_jobs(campaign_id,job_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_equipment_material_reservation_owner
    ON equipment_material_reservations(campaign_id,owner_kind,owner_id,item_id,job_id);

CREATE TABLE IF NOT EXISTS equipment_rule_resource_reservations (
    campaign_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    PRIMARY KEY(campaign_id,job_id,resource_key),
    FOREIGN KEY(campaign_id,job_id) REFERENCES equipment_maintenance_jobs(campaign_id,job_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_equipment_resource_reservation_actor
    ON equipment_rule_resource_reservations(campaign_id,actor_kind,actor_id,resource_key,job_id);

CREATE TABLE IF NOT EXISTS equipment_maintenance_executions (
    campaign_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('cancel','resume')),
    job_id TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,request_id),
    FOREIGN KEY(campaign_id,job_id) REFERENCES equipment_maintenance_jobs(campaign_id,job_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
'''


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("maintenance timestamps must be timezone-aware")
    return result.astimezone(timezone.utc)


def install_maintenance_schema_db(db: sqlite3.Connection) -> None:
    statement = ""
    for char in MAINTENANCE_SCHEMA:
        statement += char
        if char == ";" and sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete equipment maintenance schema")


def maintenance_reserved_quantity_db(
    db: sqlite3.Connection,
    campaign_id: str,
    owner_kind: str,
    owner_id: str,
    item_id: str,
    *,
    exclude_reservation_id: str | None = None,
) -> float:
    """Return stock reserved by open maintenance jobs for one owner/item."""

    sql = """SELECT COALESCE(SUM(r.quantity),0) AS quantity
             FROM equipment_material_reservations r
             JOIN equipment_maintenance_jobs j
               ON j.campaign_id=r.campaign_id AND j.job_id=r.job_id
             WHERE r.campaign_id=? AND r.owner_kind=? AND r.owner_id=?
               AND r.item_id=? AND j.status IN ('active','interrupted')"""
    params: list[Any] = [campaign_id, owner_kind, owner_id, item_id]
    if exclude_reservation_id is not None:
        sql += " AND r.job_id<>?"
        params.append(exclude_reservation_id)
    row = db.execute(sql, params).fetchone()
    return float(row["quantity"] if row else 0.0)


class EquipmentMaintenanceKernel:
    """Own explicit service-operated repair/recharge jobs and reservations."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine

    @staticmethod
    def unavailable(*, field: str | None = None) -> ActionContractError:
        return ActionContractError(
            "EQUIPMENT_MAINTENANCE_NOT_AVAILABLE",
            stage="feasibility",
            field=field,
        )

    def _job_db(
        self, db: sqlite3.Connection, campaign_id: str, job_id: str
    ) -> dict[str, Any] | None:
        row = db.execute(
            "SELECT * FROM equipment_maintenance_jobs WHERE campaign_id=? AND job_id=?",
            (campaign_id, job_id),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["material_costs"] = self.e._loads(result.pop("material_costs_json"))
        result["rule_resource_costs"] = self.e._loads(
            result.pop("rule_resource_costs_json")
        )
        raw_result = result.pop("result_json")
        result["result"] = self.e._loads(raw_result) if raw_result else None
        return result

    @staticmethod
    def _public_job(job: Mapping[str, Any]) -> dict[str, Any]:
        return {
            key: job.get(key)
            for key in (
                "job_id",
                "actor_kind",
                "actor_id",
                "unit_id",
                "item_id",
                "action",
                "status",
                "service_id",
                "service_kind",
                "duration_minutes",
                "remaining_minutes",
                "started_world_time",
                "due_world_time",
                "interruption_reason",
                "completed_world_time",
                "cancelled_world_time",
                "result",
            )
        }

    def _execution_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        request_id: str,
        digest: str,
    ) -> dict[str, Any] | None:
        row = db.execute(
            """SELECT request_digest,result_json FROM equipment_maintenance_executions
               WHERE campaign_id=? AND request_id=?""",
            (campaign_id, request_id),
        ).fetchone()
        if not row:
            return None
        if row["request_digest"] != digest:
            raise ActionContractError(
                "ACTION_IDEMPOTENCY_CONFLICT", stage="revision"
            )
        result = self.e._loads(row["result_json"])
        result["idempotent_replay"] = True
        return result

    def _save_execution_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        request_id: str,
        digest: str,
        operation: str,
        job_id: str,
        result: Mapping[str, Any],
    ) -> None:
        db.execute(
            """INSERT INTO equipment_maintenance_executions
               (campaign_id,request_id,request_digest,operation,job_id,result_json,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                campaign_id,
                request_id,
                digest,
                operation,
                job_id,
                self.e._dumps(dict(result)),
                self.e._now(),
            ),
        )

    def _world_time_db(self, db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return _utc(str(row["world_time"]))

    def _actor_unit_db(self, db, campaign_id, actor_kind, actor_id, unit_id):
        from .equipment import EquipmentKernel

        equipment = EquipmentKernel(self.e)
        actor = self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
        if str(actor.get("status", "alive")) != "alive" or int(actor.get("hp", 0)) <= 0:
            raise self.unavailable()
        unit = equipment._unit_db(db, campaign_id, unit_id)
        if not unit or unit["owner_kind"] != actor_kind or unit["owner_id"] != actor_id or unit["equipped"]:
            raise self.unavailable(field="unit_id")
        profile = equipment._profile_db(db, campaign_id, str(unit["item_id"]))
        actor_profile = equipment._actor_profile_db(db, campaign_id, actor_kind, actor_id)
        equipment._validate_compatibility(profile, actor_profile)
        return actor, unit, profile

    def _service_db(self, db, campaign_id, service_id, *, location_id, service_kind, include_job_id=None, require_public=False, public_actor_kind=None, public_actor_id=None):
        row = db.execute("SELECT * FROM town_services WHERE campaign_id=? AND id=?", (campaign_id, service_id)).fetchone()
        if not row or str(row["location_id"]) != location_id or str(row["kind"]) != service_kind:
            raise self.unavailable(field="service_id")
        service = dict(row)
        state = self.e._loads(service["state_json"])
        raw_capacity = state.get("maintenance_capacity") if isinstance(state, Mapping) else None
        if not isinstance(state, Mapping) or state.get("active") is not True or isinstance(raw_capacity, bool) or not isinstance(raw_capacity, (int, float)) or float(raw_capacity) != int(float(raw_capacity)) or not 1 <= int(float(raw_capacity)) <= 10_000:
            raise self.unavailable(field="service_id")
        if require_public and (not is_publicly_visible(state) or state.get("private") is True):
            raise self.unavailable(field="service_id")
        if require_public and str(state.get("access") or "").strip().lower() == "private_owner":
            if (
                public_actor_kind != "character"
                or not public_actor_id
                or str(state.get("owner_kind") or "").strip().lower()
                != "character"
                or str(state.get("owner_id") or "") != public_actor_id
            ):
                raise self.unavailable(field="service_id")
        operator_id = service.get("operator_id")
        if not isinstance(operator_id, str) or not operator_id:
            raise self.unavailable(field="service_id")
        operator = db.execute("SELECT status,hp,location FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, operator_id)).fetchone()
        if not operator or str(operator["status"]) != "alive" or int(operator["hp"]) <= 0 or str(operator["location"]) != location_id:
            raise self.unavailable(field="service_id")
        sql = "SELECT COUNT(*) AS n FROM equipment_maintenance_jobs WHERE campaign_id=? AND service_id=? AND status IN ('active','interrupted')"
        params = [campaign_id, service_id]
        if include_job_id is not None:
            sql += " AND job_id<>?"
            params.append(include_job_id)
        if int(db.execute(sql, params).fetchone()["n"]) >= int(float(raw_capacity)):
            raise self.unavailable(field="service_id")
        service["state"] = dict(state)
        service["capacity"] = int(float(raw_capacity))
        return service

    def start(self, campaign_id, request_id, actor_kind, actor_id, unit_id, action, service_id, *, public_actor_kind=None, public_actor_id=None, autonomous=False):
        """Open one maintenance job in a domain-owned transaction."""
        campaign_id = self.e._clean_id(campaign_id)
        with self.e._write_db() as db:
            return self.start_db(
                db, campaign_id, request_id, actor_kind, actor_id, unit_id,
                action, service_id, revision=None,
                when=self._world_time_db(db, campaign_id),
                autonomous=autonomous,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )

    def start_db(self, db, campaign_id, request_id, actor_kind, actor_id, unit_id, action, service_id, *, revision, when, autonomous=True, public_actor_kind=None, public_actor_id=None):
        """Open one job inside a caller transaction without advancing time."""
        from .equipment import EquipmentKernel, _bounded_id
        from .rules import RulesKernel

        equipment = EquipmentKernel(self.e)
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = equipment._actor_kind(actor_kind)
        actor_id, unit_id, service_id = map(self.e._clean_id, (actor_id, unit_id, service_id))
        if action not in {"repair", "recharge"}:
            raise ValueError("maintenance action must be repair or recharge")
        equipment._validate_control(actor_kind=actor_kind, actor_id=actor_id, autonomous=autonomous, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
        material = {"contract": MAINTENANCE_SCHEMA_VERSION, "operation": "start", "campaign_id": campaign_id, "actor_kind": actor_kind, "actor_id": actor_id, "unit_id": unit_id, "action": action, "service_id": service_id}
        request_digest = _digest(material)
        job_id = "equipment.maintenance." + hashlib.sha256(f"{campaign_id}:{request_id}".encode()).hexdigest()[:24]
        prior = db.execute("SELECT request_digest,result_json FROM equipment_maintenance_jobs WHERE campaign_id=? AND request_id=?", (campaign_id, request_id)).fetchone()
        if prior:
            if prior["request_digest"] != request_digest:
                raise ActionContractError("ACTION_IDEMPOTENCY_CONFLICT", stage="revision")
            result = self.e._loads(prior["result_json"])
            result["idempotent_replay"] = True
            return result
        actor, unit, profile = self._actor_unit_db(db, campaign_id, actor_kind, actor_id, unit_id)
        recipe = profile["maintenance_actions"].get(action)
        if not recipe:
            raise self.unavailable(field="action")
        maximum = profile["durability_max"] if action == "repair" else profile["charge_capacity"]
        current = unit["durability_remaining"] if action == "repair" else unit["charges_remaining"]
        if maximum is None or current is None or int(current) >= int(maximum):
            raise self.unavailable(field="unit_id")
        location_id = str(actor.get("location") or "")
        if not location_id:
            raise self.unavailable()
        service = self._service_db(db, campaign_id, service_id, location_id=location_id, service_kind=str(recipe["service_kind"]), require_public=public_actor_kind is not None, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
        for item_id, quantity in recipe["material_costs"].items():
            if float(equipment.physical_item_balance_db(db, campaign_id, actor_kind, actor_id, item_id)["available"]) + 1e-9 < float(quantity):
                raise self.unavailable()
        rules = RulesKernel(self.e)
        for resource_key, quantity in recipe["rule_resource_costs"].items():
            if int(rules.available_resource_db(db, campaign_id, actor_kind, actor_id, resource_key)["available"]) < int(quantity):
                raise self.unavailable()
        world_time = _utc(when)
        duration = int(recipe["duration_minutes"])
        due = world_time + timedelta(minutes=duration)
        now = self.e._now()
        event_revision = self.e._next_revision(db, campaign_id) if revision is None else int(revision)
        if event_revision < 0:
            raise ValueError("maintenance revision must be non-negative")
        result = {"campaign_id": campaign_id, "job_id": job_id, "operation": "start_maintenance", "actor_kind": actor_kind, "actor_id": actor_id, "unit_id": unit_id, "item_id": unit["item_id"], "action": action, "status": "active", "service_id": service_id, "duration_minutes": duration, "remaining_minutes": duration, "due_world_time": due.isoformat(), "revision": event_revision, "idempotent_replay": False}
        db.execute("""INSERT INTO equipment_maintenance_jobs(campaign_id,job_id,request_id,request_digest,actor_kind,actor_id,unit_id,item_id,action,status,location_id,service_id,service_kind,operator_id,duration_minutes,remaining_minutes,restore_amount,material_costs_json,rule_resource_costs_json,started_world_time,last_started_world_time,due_world_time,result_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'active',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (campaign_id, job_id, request_id, request_digest, actor_kind, actor_id, unit_id, unit["item_id"], action, location_id, service_id, recipe["service_kind"], service["operator_id"], duration, duration, int(recipe["restore_amount"]), self.e._dumps(recipe["material_costs"]), self.e._dumps(recipe["rule_resource_costs"]), world_time.isoformat(), world_time.isoformat(), due.isoformat(), self.e._dumps(result), now, now))
        for item_id, quantity in recipe["material_costs"].items():
            db.execute("INSERT INTO equipment_material_reservations(campaign_id,job_id,owner_kind,owner_id,item_id,quantity) VALUES(?,?,?,?,?,?)", (campaign_id, job_id, actor_kind, actor_id, item_id, float(quantity)))
        for resource_key, quantity in recipe["rule_resource_costs"].items():
            db.execute("INSERT INTO equipment_rule_resource_reservations(campaign_id,job_id,actor_kind,actor_id,resource_key,quantity) VALUES(?,?,?,?,?,?)", (campaign_id, job_id, actor_kind, actor_id, resource_key, int(quantity)))
        self.e._insert_event(db, campaign_id, event_revision, "equipment_maintenance_started", f"{actor['name']} left an item for maintenance", region=location_id, actor_id=actor_id, payload={"job_id": job_id, "unit_id": unit_id, "item_id": unit["item_id"], "action": action, "service_id": service_id, "due_world_time": due.isoformat()}, world_time_override=world_time.isoformat(), sensitivity="PRIVATE", scope_type="ENTITY", principal_kind=actor_kind, principal_id=actor_id)
        return result

    def active_for_actor_db(self, db, campaign_id, actor_kind, actor_id, *, limit=MAX_ACTIVE_JOBS):
        limit = max(1, min(int(limit), MAX_ACTIVE_JOBS))
        rows = db.execute("""SELECT * FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND actor_kind=? AND actor_id=?
              AND status IN ('active','interrupted')
            ORDER BY started_world_time,job_id LIMIT ?""",
            (campaign_id, actor_kind, actor_id, limit + 1)).fetchall()
        jobs = [self._public_job(self._job_db(db, campaign_id, str(row["job_id"]))) for row in rows[:limit]]
        return {"jobs": jobs, "truncated": len(rows) > limit, "limit": limit}

    def actor_busy_db(self, db, campaign_id, actor_kind, actor_id):
        """Offsite service work never consumes the owner's personal labor."""
        return False

    def unit_locked_db(self, db, campaign_id, unit_id):
        return bool(db.execute("""SELECT 1 FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND unit_id=? AND status IN ('active','interrupted')""",
            (campaign_id, unit_id)).fetchone())

    def _interrupt_job_db(self, db, job, when, reason, *, revision):
        if job["status"] != "active":
            return None
        point = _utc(when)
        last = _utc(str(job["last_started_world_time"]))
        elapsed = max(0.0, (point - last).total_seconds() / 60.0)
        remaining = max(1, math.ceil(int(job["remaining_minutes"]) - elapsed))
        db.execute("""UPDATE equipment_maintenance_jobs
            SET status='interrupted',remaining_minutes=?,last_started_world_time=NULL,
                due_world_time=NULL,interruption_reason=?,updated_at=?
            WHERE campaign_id=? AND job_id=?""",
            (remaining, str(reason)[:500], self.e._now(), job["campaign_id"], job["job_id"]))
        self.e._insert_event(db, job["campaign_id"], revision,
            "equipment_maintenance_interrupted", "Item maintenance was interrupted",
            region=job["location_id"], actor_id=job["actor_id"],
            payload={"job_id": job["job_id"], "unit_id": job["unit_id"], "reason": str(reason)[:500], "remaining_minutes": remaining},
            world_time_override=point.isoformat(), sensitivity="PRIVATE",
            scope_type="ENTITY", principal_kind=job["actor_kind"], principal_id=job["actor_id"])
        updated = self._job_db(db, job["campaign_id"], job["job_id"])
        return self._public_job(updated)

    def interrupt_maintenance_db(self, db, campaign_id, actor_kind, actor_id, when, reason, *, revision=None):
        """Interrupt this actor's active jobs without releasing reservations."""
        rows = db.execute("""SELECT job_id FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND status='active'
            ORDER BY job_id LIMIT ?""", (campaign_id, actor_kind, actor_id, MAX_ACTIVE_JOBS + 1)).fetchall()
        if len(rows) > MAX_ACTIVE_JOBS:
            raise RuntimeError("maintenance interruption exceeds bounded job limit")
        if not rows:
            return {"interrupted": [], "revision": revision}
        event_revision = int(revision) if revision is not None else self.e._next_revision(db, campaign_id)
        interrupted = []
        for row in rows:
            job = self._job_db(db, campaign_id, str(row["job_id"]))
            item = self._interrupt_job_db(db, job, when, reason, revision=event_revision)
            if item:
                interrupted.append(item)
        return {"interrupted": interrupted, "revision": event_revision}

    def cancel(self, campaign_id, request_id, actor_kind, actor_id, job_id, *, public_actor_kind=None, public_actor_id=None):
        from .equipment import EquipmentKernel, _bounded_id

        equipment = EquipmentKernel(self.e)
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = equipment._actor_kind(actor_kind)
        actor_id, job_id = map(self.e._clean_id, (actor_id, job_id))
        equipment._validate_control(actor_kind=actor_kind, actor_id=actor_id, autonomous=False, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
        digest = _digest({"contract": MAINTENANCE_SCHEMA_VERSION, "operation": "cancel", "campaign_id": campaign_id, "actor_kind": actor_kind, "actor_id": actor_id, "job_id": job_id})
        with self.e._write_db() as db:
            prior = self._execution_db(db, campaign_id, request_id, digest)
            if prior:
                return prior
            job = self._job_db(db, campaign_id, job_id)
            if not job or job["actor_kind"] != actor_kind or job["actor_id"] != actor_id or job["status"] not in {"active", "interrupted"}:
                raise self.unavailable(field="job_id")
            when = self._world_time_db(db, campaign_id).isoformat()
            db.execute("""UPDATE equipment_maintenance_jobs SET status='cancelled',
                due_world_time=NULL,last_started_world_time=NULL,cancelled_world_time=?,
                updated_at=? WHERE campaign_id=? AND job_id=?""",
                (when, self.e._now(), campaign_id, job_id))
            db.execute("DELETE FROM equipment_material_reservations WHERE campaign_id=? AND job_id=?", (campaign_id, job_id))
            db.execute("DELETE FROM equipment_rule_resource_reservations WHERE campaign_id=? AND job_id=?", (campaign_id, job_id))
            revision = self.e._next_revision(db, campaign_id)
            result = {"campaign_id": campaign_id, "revision": revision, "operation": "cancel_maintenance", "job_id": job_id, "unit_id": job["unit_id"], "status": "cancelled", "idempotent_replay": False}
            self._save_execution_db(db, campaign_id, request_id, digest, "cancel", job_id, result)
            self.e._insert_event(db, campaign_id, revision, "equipment_maintenance_cancelled", "Item maintenance was cancelled", region=job["location_id"], actor_id=actor_id, payload={"job_id": job_id, "unit_id": job["unit_id"]}, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind=actor_kind, principal_id=actor_id)
            return result

    def resume(self, campaign_id, request_id, actor_kind, actor_id, job_id, *, public_actor_kind=None, public_actor_id=None):
        from .equipment import EquipmentKernel, _bounded_id

        equipment = EquipmentKernel(self.e)
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = equipment._actor_kind(actor_kind)
        actor_id, job_id = map(self.e._clean_id, (actor_id, job_id))
        equipment._validate_control(actor_kind=actor_kind, actor_id=actor_id, autonomous=False, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
        digest = _digest({"contract": MAINTENANCE_SCHEMA_VERSION, "operation": "resume", "campaign_id": campaign_id, "actor_kind": actor_kind, "actor_id": actor_id, "job_id": job_id})
        with self.e._write_db() as db:
            prior = self._execution_db(db, campaign_id, request_id, digest)
            if prior:
                return prior
            job = self._job_db(db, campaign_id, job_id)
            if not job or job["actor_kind"] != actor_kind or job["actor_id"] != actor_id or job["status"] != "interrupted":
                raise self.unavailable(field="job_id")
            actor, unit, profile = self._actor_unit_db(db, campaign_id, actor_kind, actor_id, job["unit_id"])
            if str(actor.get("location") or "") != job["location_id"] or unit["item_id"] != job["item_id"]:
                raise self.unavailable(field="job_id")
            recipe = profile["maintenance_actions"].get(job["action"])
            expected = {
                "duration_minutes": int(job["duration_minutes"]),
                "restore_amount": int(job["restore_amount"]),
                "material_costs": job["material_costs"],
                "rule_resource_costs": job["rule_resource_costs"],
                "service_kind": job["service_kind"],
            }
            if recipe != expected:
                raise self.unavailable(field="job_id")
            service = self._service_db(db, campaign_id, job["service_id"], location_id=job["location_id"], service_kind=job["service_kind"], include_job_id=job_id, require_public=public_actor_kind is not None, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
            if service["operator_id"] != job["operator_id"]:
                raise self.unavailable(field="job_id")
            world_time = self._world_time_db(db, campaign_id)
            due = world_time + timedelta(minutes=int(job["remaining_minutes"]))
            db.execute("""UPDATE equipment_maintenance_jobs SET status='active',
                last_started_world_time=?,due_world_time=?,interruption_reason=NULL,updated_at=?
                WHERE campaign_id=? AND job_id=?""",
                (world_time.isoformat(), due.isoformat(), self.e._now(), campaign_id, job_id))
            revision = self.e._next_revision(db, campaign_id)
            result = {"campaign_id": campaign_id, "revision": revision, "operation": "resume_maintenance", "job_id": job_id, "unit_id": job["unit_id"], "status": "active", "remaining_minutes": int(job["remaining_minutes"]), "due_world_time": due.isoformat(), "idempotent_replay": False}
            self._save_execution_db(db, campaign_id, request_id, digest, "resume", job_id, result)
            self.e._insert_event(db, campaign_id, revision, "equipment_maintenance_resumed", "Item maintenance resumed", region=job["location_id"], actor_id=actor_id, payload={"job_id": job_id, "unit_id": job["unit_id"], "due_world_time": due.isoformat()}, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind=actor_kind, principal_id=actor_id)
            return result

    def snapshot_db(self, db, campaign_id, actor_kind, actor_id, *, limit=MAX_ACTIVE_JOBS, public_actor_kind=None, public_actor_id=None):
        """Return bounded owner-only jobs and currently valid local service options."""
        actor = self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
        active = self.active_for_actor_db(db, campaign_id, actor_kind, actor_id, limit=limit)
        location_id = str(actor.get("location") or "")
        services = []
        if location_id:
            rows = db.execute("""SELECT id,kind FROM town_services
                WHERE campaign_id=? AND location_id=? ORDER BY id""",
                (campaign_id, location_id))
            for row in rows:
                try:
                    service = self._service_db(db, campaign_id, str(row["id"]), location_id=location_id, service_kind=str(row["kind"]), require_public=True, public_actor_kind=public_actor_kind, public_actor_id=public_actor_id)
                except (ActionContractError, KeyError, TypeError, ValueError):
                    continue
                services.append({"service_id": service["id"], "service_kind": service["kind"], "capacity": service["capacity"]})
                if len(services) > limit:
                    break
        return {**active, "services": services[:limit], "services_truncated": len(services) > limit}

    def next_boundary_db(self, db, campaign_id, start_world_time, end_world_time):
        start, end = _utc(start_world_time), _utc(end_world_time)
        overdue = db.execute("""SELECT job_id FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND status='active' AND due_world_time<=?
            ORDER BY due_world_time,job_id LIMIT 1""",
            (campaign_id, start.isoformat())).fetchone()
        if overdue:
            raise RuntimeError("overdue maintenance must be drained before advancing")
        row = db.execute("""SELECT due_world_time FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND status='active' AND due_world_time>?
              AND due_world_time<=? ORDER BY due_world_time,job_id LIMIT 1""",
            (campaign_id, start.isoformat(), end.isoformat())).fetchone()
        return str(row["due_world_time"]) if row else None

    def _settle_db(self, db, job, *, revision, when):
        from .economy import EconomyKernel
        from .equipment import EquipmentKernel
        from .rules import RulesKernel

        equipment = EquipmentKernel(self.e)
        try:
            _actor, unit, profile = self._actor_unit_db(db, job["campaign_id"], job["actor_kind"], job["actor_id"], job["unit_id"])
            if unit["item_id"] != job["item_id"]:
                raise self.unavailable()
            recipe = profile["maintenance_actions"].get(job["action"])
            expected = {"duration_minutes": int(job["duration_minutes"]), "restore_amount": int(job["restore_amount"]), "material_costs": job["material_costs"], "rule_resource_costs": job["rule_resource_costs"], "service_kind": job["service_kind"]}
            if recipe != expected:
                raise self.unavailable()
            service = self._service_db(db, job["campaign_id"], job["service_id"], location_id=job["location_id"], service_kind=job["service_kind"], include_job_id=job["job_id"])
            if service["operator_id"] != job["operator_id"]:
                raise self.unavailable()
            material_rows = db.execute("""SELECT item_id,quantity FROM equipment_material_reservations
                WHERE campaign_id=? AND job_id=? ORDER BY item_id""",
                (job["campaign_id"], job["job_id"])).fetchall()
            actual_materials = {str(row["item_id"]): float(row["quantity"]) for row in material_rows}
            if actual_materials != {str(key): float(value) for key, value in job["material_costs"].items()}:
                raise self.unavailable()
            resource_rows = db.execute("""SELECT resource_key,quantity FROM equipment_rule_resource_reservations
                WHERE campaign_id=? AND job_id=? ORDER BY resource_key""",
                (job["campaign_id"], job["job_id"])).fetchall()
            actual_resources = {str(row["resource_key"]): int(row["quantity"]) for row in resource_rows}
            if actual_resources != {str(key): int(value) for key, value in job["rule_resource_costs"].items()}:
                raise self.unavailable()
            for item_id, quantity in actual_materials.items():
                balance = equipment.physical_item_balance_db(db, job["campaign_id"], job["actor_kind"], job["actor_id"], item_id, exclude_reservation_id=job["job_id"])
                if float(balance["available"]) + 1e-9 < quantity:
                    raise self.unavailable()
            rules = RulesKernel(self.e)
            for resource_key, quantity in actual_resources.items():
                balance = rules.available_resource_db(db, job["campaign_id"], job["actor_kind"], job["actor_id"], resource_key, exclude_reservation_id=job["job_id"])
                if int(balance["available"]) < quantity:
                    raise self.unavailable()
            maximum = profile["durability_max"] if job["action"] == "repair" else profile["charge_capacity"]
            current = unit["durability_remaining"] if job["action"] == "repair" else unit["charges_remaining"]
            if maximum is None or current is None or int(current) >= int(maximum):
                raise self.unavailable()
        except (ActionContractError, KeyError, TypeError, ValueError):
            return {"status": "interrupted", "job": self._interrupt_job_db(db, job, when, "maintenance prerequisites changed", revision=revision)}

        db.execute("DELETE FROM equipment_material_reservations WHERE campaign_id=? AND job_id=?", (job["campaign_id"], job["job_id"]))
        db.execute("DELETE FROM equipment_rule_resource_reservations WHERE campaign_id=? AND job_id=?", (job["campaign_id"], job["job_id"]))
        economy = EconomyKernel(self.e)
        for item_id, quantity in actual_materials.items():
            economy._adjust_inventory_db(db, job["campaign_id"], job["actor_kind"], job["actor_id"], item_id, -quantity)
        consumed_resources = rules.consume_maintenance_resources_db(db, job["campaign_id"], job["actor_kind"], job["actor_id"], actual_resources)
        restored = min(int(maximum), int(current) + int(job["restore_amount"]))
        column = "durability_remaining" if job["action"] == "repair" else "charges_remaining"
        db.execute(f"UPDATE equipment_units SET {column}=?,updated_at=? WHERE campaign_id=? AND unit_id=?", (restored, self.e._now(), job["campaign_id"], job["unit_id"]))
        result = {"job_id": job["job_id"], "unit_id": job["unit_id"], "item_id": job["item_id"], "action": job["action"], "status": "completed", "restored": restored - int(current), "value": restored, "materials_consumed": actual_materials, "resources_consumed": consumed_resources}
        point = _utc(when).isoformat()
        db.execute("""UPDATE equipment_maintenance_jobs SET status='completed',
            remaining_minutes=0,due_world_time=NULL,last_started_world_time=NULL,
            completed_world_time=?,result_json=?,updated_at=?
            WHERE campaign_id=? AND job_id=?""",
            (point, self.e._dumps(result), self.e._now(), job["campaign_id"], job["job_id"]))
        self.e._insert_event(db, job["campaign_id"], revision, "equipment_maintenance_completed", "Item maintenance completed", region=job["location_id"], actor_id=job["actor_id"], payload=result, world_time_override=point, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind=job["actor_kind"], principal_id=job["actor_id"])
        return result

    def step_db(self, db, campaign_id, revision, start_world_time, end_world_time):
        start, end = _utc(start_world_time), _utc(end_world_time)
        rows = db.execute("""SELECT job_id FROM equipment_maintenance_jobs
            WHERE campaign_id=? AND status='active' AND due_world_time>?
              AND due_world_time<=? ORDER BY due_world_time,job_id LIMIT ?""",
            (campaign_id, start.isoformat(), end.isoformat(), MAX_ACTIVE_JOBS + 1)).fetchall()
        settled = []
        for row in rows[:MAX_ACTIVE_JOBS]:
            job = self._job_db(db, campaign_id, str(row["job_id"]))
            settled.append(self._settle_db(db, job, revision=int(revision), when=str(job["due_world_time"])))
        return {"settled": settled, "count": len(settled), "truncated": len(rows) > MAX_ACTIVE_JOBS, "cap": MAX_ACTIVE_JOBS}


__all__ = [
    "MAINTENANCE_SCHEMA_VERSION",
    "EquipmentMaintenanceKernel",
    "install_maintenance_schema_db",
    "maintenance_reserved_quantity_db",
]
