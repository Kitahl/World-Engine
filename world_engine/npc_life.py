from __future__ import annotations

import hashlib
import heapq
import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .business_operating_costs import BUSINESS_EMPLOYMENT_PRODUCER_KEY
from .economy import EconomyKernel


UTC = timezone.utc
EMPLOYMENT_WAGE_MODES = {"completed_shift", "pro_rata"}
EMPLOYMENT_WORK_OPERATOR = "employment.work.v1"
EMPLOYMENT_RESERVE_OPERATOR = "employment.reserve.v1"
MAX_JOB_SETTLEMENTS_PER_STEP = 256
MAX_SHIFT_MINUTES = 720
MAX_EMPLOYMENT_METADATA_BYTES = 16_000
MAX_NPC_MEMORIES = 500

NPC_LIFE_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS npc_thoughts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    cause TEXT NOT NULL,
    mood_delta REAL NOT NULL DEFAULT 0,
    source_event_id INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    created_world_time TEXT NOT NULL,
    expires_world_time TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_npc_thoughts_active ON npc_thoughts(campaign_id,npc_id,active,expires_world_time);

CREATE TABLE IF NOT EXISTS npc_archetype_profiles (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    needs_json TEXT NOT NULL DEFAULT '{}',
    actions_json TEXT NOT NULL DEFAULT '[]',
    planning_actions_json TEXT NOT NULL DEFAULT '[]',
    routine_json TEXT NOT NULL DEFAULT '{}',
    traits_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS npc_jobs (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    location_id TEXT,
    priority REAL NOT NULL DEFAULT 0,
    capacity INTEGER NOT NULL DEFAULT 1 CHECK(capacity >= 1),
    requirements_json TEXT NOT NULL DEFAULT '{}',
    effects_json TEXT NOT NULL DEFAULT '[]',
    source_event_id INTEGER,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','active','completed','cancelled')),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_npc_jobs_open ON npc_jobs(campaign_id,status,priority DESC,id);

CREATE TABLE IF NOT EXISTS npc_job_reservations (
    campaign_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    reserved_world_time TEXT NOT NULL,
    expires_world_time TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','released','completed','expired')),
    last_settled_world_time TEXT,
    last_work_minutes INTEGER NOT NULL DEFAULT 0 CHECK(last_work_minutes BETWEEN 0 AND 720),
    remaining_commute_minutes INTEGER CHECK(remaining_commute_minutes IS NULL OR remaining_commute_minutes >= 0),
    unpaid_work_minutes INTEGER NOT NULL DEFAULT 0 CHECK(unpaid_work_minutes >= 0),
    occupied_through_world_time TEXT,
    last_payment_execution_id TEXT,
    blocked_code TEXT,
    commute_origin_id TEXT,
    commute_target_id TEXT,
    commute_route_signature TEXT,
    total_work_minutes INTEGER NOT NULL DEFAULT 0 CHECK(total_work_minutes >= 0),
    paid_amount REAL NOT NULL DEFAULT 0 CHECK(paid_amount >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,job_id,npc_id),
    FOREIGN KEY(campaign_id,job_id) REFERENCES npc_jobs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_job_reservations_active ON npc_job_reservations(campaign_id,job_id,status);
CREATE INDEX IF NOT EXISTS idx_job_reservations_worker_active ON npc_job_reservations(campaign_id,npc_id,status,job_id);
'''

EMPLOYMENT_RESERVATION_COLUMNS = {
    "last_settled_world_time": "TEXT",
    "last_work_minutes": "INTEGER NOT NULL DEFAULT 0 CHECK(last_work_minutes BETWEEN 0 AND 720)",
    "remaining_commute_minutes": "INTEGER CHECK(remaining_commute_minutes IS NULL OR remaining_commute_minutes >= 0)",
    "unpaid_work_minutes": "INTEGER NOT NULL DEFAULT 0 CHECK(unpaid_work_minutes >= 0)",
    "occupied_through_world_time": "TEXT",
    "last_payment_execution_id": "TEXT",
    "blocked_code": "TEXT",
    "commute_origin_id": "TEXT",
    "commute_target_id": "TEXT",
    "commute_route_signature": "TEXT",
    "total_work_minutes": "INTEGER NOT NULL DEFAULT 0 CHECK(total_work_minutes >= 0)",
    "paid_amount": "REAL NOT NULL DEFAULT 0 CHECK(paid_amount >= 0)",
}

CANONICAL_NEEDS: dict[str, dict[str, Any]] = {
    "hunger": {"baseline": 20, "drift_per_day": 0.18, "curve": "urgent"},
    "fatigue": {"baseline": 20, "drift_per_day": 0.14, "curve": "urgent"},
    "recreation": {"baseline": 25, "drift_per_day": 0.07, "curve": "quadratic"},
    "social": {"baseline": 25, "drift_per_day": 0.06, "curve": "quadratic"},
    "safety": {"baseline": 15, "drift_per_day": 0.02, "curve": "threshold"},
    "comfort": {"baseline": 20, "drift_per_day": 0.03, "curve": "quadratic"},
    "health": {"baseline": 10, "drift_per_day": 0, "curve": "urgent"},
    "wealth": {"baseline": 30, "drift_per_day": 0.03, "curve": "quadratic"},
    "purpose": {"baseline": 25, "drift_per_day": 0.03, "curve": "quadratic"},
    "belonging": {"baseline": 25, "drift_per_day": 0.04, "curve": "quadratic"},
}


class NpcLifeKernel:
    def __init__(self, engine: Any):
        self.e = engine

    @staticmethod
    def _utc(value: str, field: str = "world_time") -> datetime:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
        if parsed.tzinfo is None:
            raise ValueError(f"{field} must include a timezone")
        return parsed.astimezone(UTC)

    @staticmethod
    def _number(value: Any, field: str, *, minimum: float = 0.0) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a number") from exc
        if not math.isfinite(number) or number < minimum:
            raise ValueError(f"{field} must be finite and >= {minimum:g}")
        return number

    @staticmethod
    def _integer(value: Any, field: str, *, minimum: int = 0, maximum: int | None = None) -> int:
        if isinstance(value, bool):
            raise ValueError(f"{field} must be an integer")
        try:
            integer = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be an integer") from exc
        if integer != value or integer < minimum or (maximum is not None and integer > maximum):
            suffix = f" and <= {maximum}" if maximum is not None else ""
            raise ValueError(f"{field} must be >= {minimum}{suffix}")
        return integer

    def install_schema_db(self, db) -> None:
        """Install the additive NPC-life schema without committing the caller's transaction."""
        before_version = int(db.execute("PRAGMA user_version").fetchone()[0])
        statement = ""
        deferred: list[str] = []
        for line in NPC_LIFE_SCHEMA.splitlines(keepends=True):
            statement += line
            if not sqlite3.complete_statement(statement):
                continue
            sql = statement.strip()
            statement = ""
            if not sql:
                continue
            try:
                db.execute(sql)
            except sqlite3.OperationalError as exc:
                if "idx_job_reservations_worker_active" in sql and "no such column" in str(exc):
                    deferred.append(sql)
                else:
                    raise
        if statement.strip():
            raise RuntimeError("incomplete NPC life schema statement")
        present = {str(row[1]) for row in db.execute("PRAGMA table_info(npc_job_reservations)")}
        for name, declaration in EMPLOYMENT_RESERVATION_COLUMNS.items():
            if name not in present:
                db.execute(f"ALTER TABLE npc_job_reservations ADD COLUMN {name} {declaration}")
        for sql in deferred:
            db.execute(sql)
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_job_reservations_worker_active "
            "ON npc_job_reservations(campaign_id,npc_id,status,job_id)"
        )
        if int(db.execute("PRAGMA user_version").fetchone()[0]) != before_version:
            raise RuntimeError("NPC life schema installation changed user_version")

    def _normalized_employment_terms(self, value: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise ValueError("employment_terms must be an object")
        allowed = {
            "employer_kind", "employer_id", "currency_key", "wage_amount",
            "shift_minutes", "wage_mode", "max_commute_hours",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"employment_terms contains unsupported fields: {sorted(unknown)}")
        employer_kind = str(value.get("employer_kind") or "")
        if employer_kind not in EconomyKernel.OWNER_KINDS:
            raise ValueError("employer_kind must be a supported economy owner kind")
        employer_id = self.e._clean_id(str(value.get("employer_id") or ""))
        currency_key = self.e._clean_id(str(value.get("currency_key") or ""))
        wage = self._number(value.get("wage_amount"), "wage_amount")
        shift = self._integer(value.get("shift_minutes"), "shift_minutes", minimum=1, maximum=MAX_SHIFT_MINUTES)
        mode = str(value.get("wage_mode") or "")
        if mode not in EMPLOYMENT_WAGE_MODES:
            raise ValueError(f"wage_mode must be one of {sorted(EMPLOYMENT_WAGE_MODES)}")
        commute_hours = self._number(value.get("max_commute_hours", 2.0), "max_commute_hours")
        if commute_hours > 30 * 24:
            raise ValueError("max_commute_hours must be <= 720")
        return {
            "employer_kind": employer_kind,
            "employer_id": employer_id,
            "currency_key": currency_key,
            "wage_amount": wage,
            "shift_minutes": shift,
            "wage_mode": mode,
            "max_commute_hours": commute_hours,
        }

    def _employment_terms_db(self, job: Mapping[str, Any]) -> dict[str, Any] | None:
        metadata = self.e._loads(job["metadata_json"])
        if not isinstance(metadata, dict) or "employment_terms" not in metadata:
            return None
        return self._normalized_employment_terms(metadata["employment_terms"])

    def _validate_employer_db(self, db, campaign_id: str, terms: Mapping[str, Any]) -> None:
        EconomyKernel(self.e)._validate_owner_db(
            db, campaign_id, str(terms["employer_kind"]), str(terms["employer_id"]),
        )
        if terms["employer_kind"] == "faction":
            from .organizations import OrganizationKernel
            employer_id = str(terms["employer_id"])
            if db.execute(
                "SELECT 1 FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
                (campaign_id, employer_id),
            ).fetchone():
                OrganizationKernel(self.e).validate_faction_employment_terms_db(
                    db, campaign_id, employer_id, terms,
                )

    def _normalized_job_advertisement(self, value: Any) -> dict[str, Any]:
        if value is None:
            return {"visibility": "actor", "actor_keys": []}
        if not isinstance(value, Mapping):
            raise ValueError("job advertisement must be an object")
        visibility = str(value.get("visibility") or "")
        if visibility == "public":
            if set(value) != {"visibility"}:
                raise ValueError("public job advertisement accepts only visibility")
            return {"visibility": "public"}
        if visibility != "actor" or set(value) - {"visibility", "actor_keys"}:
            raise ValueError("job advertisement must be public or actor-scoped")
        keys = value.get("actor_keys")
        if not isinstance(keys, list) or any(not isinstance(key, str) or not key or len(key) > 220 for key in keys):
            raise ValueError("actor job advertisement requires bounded actor_keys")
        return {"visibility": "actor", "actor_keys": sorted(set(keys))}

    def _world_time_db(self, db, campaign_id: str) -> str:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return str(row["world_time"])

    def add_thought(self, campaign_id: str, npc_id: str, thought_id: str, cause: str, *, mood_delta: float = 0,
                    tags: list[str] | None = None, expires_world_time: str | None = None,
                    source_event_id: int | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        self.e.get_npc(campaign_id, npc_id)
        thought_id = self.e._clean_id(thought_id)
        with self.e._write_db() as db:
            wt = self._world_time_db(db, campaign_id)
            db.execute(
                """INSERT INTO npc_thoughts(campaign_id,id,npc_id,cause,mood_delta,source_event_id,tags_json,created_world_time,expires_world_time,active,metadata_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,1,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET cause=excluded.cause,mood_delta=excluded.mood_delta,source_event_id=excluded.source_event_id,tags_json=excluded.tags_json,expires_world_time=excluded.expires_world_time,active=1,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                (campaign_id, thought_id, npc_id, str(cause)[:500], float(mood_delta), source_event_id,
                 self.e._dumps(sorted(set(tags or []))), wt, expires_world_time, self.e._dumps(metadata or {}), self.e._now()),
            )
            rev = self.e._next_revision(db, campaign_id)
            self.e._insert_event(db, campaign_id, rev, "npc_thought", str(cause)[:500], actor_id=npc_id,
                                 payload={"thought_id": thought_id, "mood_delta": float(mood_delta), "tags": sorted(set(tags or []))})
        return self.get_thought(campaign_id, thought_id)

    def get_thought(self, campaign_id: str, thought_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            row = db.execute("SELECT * FROM npc_thoughts WHERE campaign_id=? AND id=?", (campaign_id, thought_id)).fetchone()
        if not row:
            raise KeyError(f"unknown thought: {thought_id}")
        d = dict(row); d["active"] = bool(d["active"]); d["tags"] = self.e._loads(d.pop("tags_json")); d["metadata"] = self.e._loads(d.pop("metadata_json")); return d

    def mood(self, campaign_id: str, npc_id: str) -> dict[str, Any]:
        self.e.get_npc(campaign_id, npc_id)
        with self.e._write_db() as db:
            wt = self._world_time_db(db, campaign_id)
            db.execute("UPDATE npc_thoughts SET active=0,updated_at=? WHERE campaign_id=? AND npc_id=? AND active=1 AND expires_world_time IS NOT NULL AND expires_world_time<=?",
                       (self.e._now(), campaign_id, npc_id, wt))
            rows = db.execute("SELECT * FROM npc_thoughts WHERE campaign_id=? AND npc_id=? AND active=1 ORDER BY created_world_time,id", (campaign_id, npc_id)).fetchall()
            total = sum(float(r["mood_delta"]) for r in rows)
        return {"campaign_id": campaign_id, "npc_id": npc_id, "mood": max(-100.0, min(100.0, total)),
                "thoughts": [{"id": r["id"], "cause": r["cause"], "mood_delta": float(r["mood_delta"])} for r in rows]}

    def _cognition_snapshot_db(self, db, campaign_id: str, npc_id: str) -> dict[str, Any]:
        npc_row=db.execute("SELECT * FROM npcs WHERE campaign_id=? AND id=?",(campaign_id,npc_id)).fetchone()
        if not npc_row: raise KeyError(f"unknown npc: {npc_id}")
        wt=self._world_time_db(db,campaign_id)
        db.execute("UPDATE npc_thoughts SET active=0,updated_at=? WHERE campaign_id=? AND npc_id=? AND active=1 AND expires_world_time IS NOT NULL AND expires_world_time<=?",(self.e._now(),campaign_id,npc_id,wt))
        thoughts=db.execute("SELECT * FROM npc_thoughts WHERE campaign_id=? AND npc_id=? AND active=1 ORDER BY created_world_time DESC,id DESC LIMIT 8",(campaign_id,npc_id)).fetchall()
        needs=db.execute("SELECT need,value,baseline,drift_per_day,curve FROM npc_needs WHERE campaign_id=? AND npc_id=? ORDER BY value DESC,need LIMIT 10",(campaign_id,npc_id)).fetchall()
        state=db.execute("SELECT * FROM sim_agent_state WHERE campaign_id=? AND npc_id=?",(campaign_id,npc_id)).fetchone()
        job=db.execute("""SELECT j.id,j.kind,j.title,j.priority,r.status FROM npc_job_reservations r JOIN npc_jobs j ON j.campaign_id=r.campaign_id AND j.id=r.job_id WHERE r.campaign_id=? AND r.npc_id=? AND r.status='active' ORDER BY j.priority DESC,j.id LIMIT 1""",(campaign_id,npc_id)).fetchone()
        beliefs=self.e._loads(npc_row["beliefs_json"]); goals=self.e._loads(npc_row["goals_json"]); memory=self.e._loads(npc_row["memory_json"])
        mood=max(-100.0,min(100.0,sum(float(r["mood_delta"]) for r in thoughts)))
        motives=[]
        for n in needs[:5]:
            urgency=max(0.0,min(100.0,float(n["value"])))
            motives.append({"source":"need","key":n["need"],"weight":round(urgency,3),"reason":f"{n['need']} pressure is {urgency:.0f}/100"})
        for i,g in enumerate(goals[:4]):
            motives.append({"source":"goal","key":str(g),"weight":round(85-i*5,3),"reason":f"active goal: {g}"})
        for i,b in enumerate(beliefs[:3]):
            motives.append({"source":"belief","key":str(b),"weight":round(45-i*3,3),"reason":f"belief influencing interpretation: {b}"})
        if job: motives.append({"source":"job","key":job["id"],"weight":70.0+min(20.0,float(job["priority"])),"reason":f"reserved duty: {job['title']}"})
        for t in thoughts[:3]:
            motives.append({"source":"thought","key":t["id"],"weight":min(80.0,30.0+abs(float(t["mood_delta"]))),"reason":t["cause"]})
        motives.sort(key=lambda x:(-float(x["weight"]),str(x["source"]),str(x["key"])))
        return {"npc_id":npc_id,"name":npc_row["name"],"importance":npc_row["importance"] if "importance" in npc_row.keys() else "minor","beliefs":beliefs[:8],"goals":goals[:8],"recent_memory":memory[-6:],"mood":mood,"thoughts":[{"id":r["id"],"cause":r["cause"],"mood_delta":float(r["mood_delta"]),"tags":self.e._loads(r["tags_json"])} for r in thoughts],"needs":[{"need":r["need"],"value":float(r["value"]),"curve":r["curve"]} for r in needs],"last_decision":{"action_id":state["last_action"],"score":float(state["last_score"]),"committed_until":state["committed_until"]} if state else None,"active_job":dict(job) if job else None,"dominant_motives":motives[:6]}

    def cognition_snapshot(self, campaign_id: str, npc_id: str) -> dict[str, Any]:
        with self.e._write_db() as db:
            data=self._cognition_snapshot_db(db,campaign_id,npc_id)
        return {"campaign_id":campaign_id,**data}

    def append_memory_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str,
        memory: Mapping[str, Any] | str,
    ) -> None:
        """Append to the canonical NPC memory list inside the caller's transaction."""
        row = db.execute(
            "SELECT memory_json FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown npc: {npc_id}")
        try:
            current = self.e._loads(row["memory_json"] or "[]")
        except (TypeError, ValueError):
            current = []
        if not isinstance(current, list):
            current = []
        entry: Any = dict(memory) if isinstance(memory, Mapping) else str(memory)
        if len(self.e._dumps(entry).encode("utf-8")) > 4_000:
            raise ValueError("NPC memory entry is too large")
        current.append(entry)
        db.execute(
            "UPDATE npcs SET memory_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(current[-MAX_NPC_MEMORIES:]), self.e._now(), campaign_id, npc_id),
        )

    def seed_needs(self, campaign_id: str, npc_id: str, *, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        self.e.get_npc(campaign_id, npc_id)
        spec = {k: dict(v) for k, v in CANONICAL_NEEDS.items()}
        for k, v in (overrides or {}).items():
            spec.setdefault(k, {}).update(v if isinstance(v, dict) else {"baseline": float(v)})
        for need, cfg in sorted(spec.items()):
            self.e.save_npc_need(campaign_id, npc_id, need, float(cfg.get("value", cfg.get("baseline", 25))),
                                 baseline=float(cfg.get("baseline", 25)), drift_per_day=float(cfg.get("drift_per_day", 0)), curve=str(cfg.get("curve", "quadratic")))
        return {"campaign_id": campaign_id, "npc_id": npc_id, "needs": sorted(spec)}

    def save_archetype(self, campaign_id: str, archetype_id: str, name: str, *, needs: dict[str, Any] | None = None,
                       actions: list[dict[str, Any]] | None = None, planning_actions: list[dict[str, Any]] | None = None,
                       routine: dict[str, Any] | None = None, traits: dict[str, Any] | None = None) -> dict[str, Any]:
        archetype_id = self.e._clean_id(archetype_id)
        with self.e._write_db() as db:
            db.execute("""INSERT INTO npc_archetype_profiles(campaign_id,id,name,needs_json,actions_json,planning_actions_json,routine_json,traits_json,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,needs_json=excluded.needs_json,actions_json=excluded.actions_json,planning_actions_json=excluded.planning_actions_json,routine_json=excluded.routine_json,traits_json=excluded.traits_json,updated_at=excluded.updated_at""",
                       (campaign_id, archetype_id, name, self.e._dumps(needs or {}), self.e._dumps(actions or []), self.e._dumps(planning_actions or []), self.e._dumps(routine or {}), self.e._dumps(traits or {}), self.e._now()))
        return self.get_archetype(campaign_id, archetype_id)

    def get_archetype(self, campaign_id: str, archetype_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            r = db.execute("SELECT * FROM npc_archetype_profiles WHERE campaign_id=? AND id=?", (campaign_id, archetype_id)).fetchone()
        if not r: raise KeyError(f"unknown archetype: {archetype_id}")
        d = dict(r)
        for k in ("needs", "actions", "planning_actions", "routine", "traits"): d[k] = self.e._loads(d.pop(k+"_json"))
        return d

    def apply_archetype(self, campaign_id: str, npc_id: str, archetype_id: str, *, deviations: dict[str, Any] | None = None) -> dict[str, Any]:
        a = self.get_archetype(campaign_id, archetype_id)
        self.e.get_npc(campaign_id, npc_id)
        self.seed_needs(campaign_id, npc_id, overrides={**a["needs"], **((deviations or {}).get("needs") or {})})
        for action in a["actions"]:
            aid = str(action["id"])
            self.e.save_npc_action(campaign_id, npc_id, aid, location=action.get("location"), base_utility=float(action.get("base_utility", 0)),
                                   considerations=action.get("considerations") or [], effects=action.get("effects") or [], requirements=action.get("requirements") or {},
                                   cost_hours=float(action.get("cost_hours", 8)), tags=action.get("tags") or [], enabled=bool(action.get("enabled", True)))
        with self.e._write_db() as db:
            db.execute("UPDATE npcs SET archetype_id=?,routine_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                       (archetype_id, self.e._dumps({**a["routine"], **((deviations or {}).get("routine") or {})}), self.e._now(), campaign_id, npc_id))
        return {"campaign_id": campaign_id, "npc_id": npc_id, "archetype_id": archetype_id, "actions_installed": len(a["actions"]), "needs_installed": len(a["needs"])}

    def _save_employment_terms_db(
        self, db, campaign_id: str, job_id: str, terms: Mapping[str, Any],
    ) -> dict[str, Any]:
        normalized = self._normalized_employment_terms(terms)
        job = db.execute("SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)).fetchone()
        if not job:
            raise KeyError(f"unknown job: {job_id}")
        if not job["location_id"]:
            raise ValueError("paid employment requires a job location")
        if self.e._loads(job["requirements_json"]) or self.e._loads(job["effects_json"]):
            raise ValueError("paid employment v1 requires empty legacy requirements and effects")
        if not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, job["location_id"])).fetchone():
            raise KeyError(f"unknown location: {job['location_id']}")
        self._validate_employer_db(db, campaign_id, normalized)
        metadata = self.e._loads(job["metadata_json"])
        if not isinstance(metadata, dict):
            raise ValueError("job metadata must be an object")
        metadata["advertisement"] = self._normalized_job_advertisement(metadata.get("advertisement"))
        existing = self._normalized_employment_terms(metadata["employment_terms"]) if "employment_terms" in metadata else None
        active = db.execute(
            "SELECT 1 FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active' LIMIT 1",
            (campaign_id, job_id),
        ).fetchone()
        active = active or self._active_player_job_shifts_db(
            db, campaign_id, job_id
        ) > 0
        if active and existing != normalized:
            raise ValueError("employment terms cannot change while a reservation is active")
        metadata["employment_terms"] = normalized
        encoded = self.e._dumps(metadata)
        if len(encoded.encode("utf-8")) > MAX_EMPLOYMENT_METADATA_BYTES:
            raise ValueError("job metadata is too large")
        db.execute(
            "UPDATE npc_jobs SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (encoded, self.e._now(), campaign_id, job_id),
        )
        return normalized

    def save_employment_terms(
        self, campaign_id: str, job_id: str, *, employer_kind: str,
        employer_id: str, wage_amount: float, currency_key: str = "gp",
        shift_minutes: int = 480, max_commute_hours: float = 2.0,
        wage_mode: str,
    ) -> dict[str, Any]:
        with self.e._write_db() as db:
            self._save_employment_terms_db(db, campaign_id, job_id, {
                "employer_kind": employer_kind, "employer_id": employer_id,
                "wage_amount": wage_amount, "currency_key": currency_key,
                "shift_minutes": shift_minutes, "max_commute_hours": max_commute_hours,
                "wage_mode": wage_mode,
            })
        return self.get_job(campaign_id, job_id)

    def _expire_due_jobs_db(self, db, campaign_id: str, world_time: str) -> int:
        due = [(str(row["job_id"]), str(row["npc_id"])) for row in db.execute(
            """SELECT job_id,npc_id FROM npc_job_reservations WHERE campaign_id=? AND status='active'
               AND expires_world_time IS NOT NULL AND expires_world_time<=? ORDER BY job_id,npc_id""",
            (campaign_id, world_time),
        ).fetchall()]
        if not due:
            return 0
        now = self.e._now()
        db.execute(
            """UPDATE npc_job_reservations SET status='expired',occupied_through_world_time=NULL,
                      blocked_code='reservation_expired',updated_at=? WHERE campaign_id=? AND status='active'
                 AND expires_world_time IS NOT NULL AND expires_world_time<=?""",
            (now, campaign_id, world_time),
        )
        for job_id in sorted({job for job, _ in due}):
            if (
                not db.execute("SELECT 1 FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active' LIMIT 1", (campaign_id, job_id)).fetchone()
                and self._active_player_job_shifts_db(db, campaign_id, job_id) == 0
            ):
                db.execute("""UPDATE npc_jobs SET status='open',updated_at=? WHERE campaign_id=? AND id=?
                              AND status NOT IN ('completed','cancelled')""", (now, campaign_id, job_id))
        return len(due)

    def _require_business_duty_agreement_db(
        self, db, campaign_id: str, job, npc_id: str, *, accepting: bool = False,
    ) -> None:
        metadata = self.e._loads(job["metadata_json"])
        if not isinstance(metadata, dict) or not {
            "companion_duty", BUSINESS_EMPLOYMENT_PRODUCER_KEY,
        }.issubset(metadata):
            return
        consent = metadata["companion_duty"]
        producer_id = metadata[BUSINESS_EMPLOYMENT_PRODUCER_KEY]
        if (
            not isinstance(consent, dict) or consent.get("npc_id") != npc_id
            or not isinstance(consent.get("character_id"), str)
            or not isinstance(producer_id, str)
            or consent.get(BUSINESS_EMPLOYMENT_PRODUCER_KEY) != producer_id
        ):
            raise ValueError("business duty requires a companion agreement")
        installed = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_companion_contracts'"
        ).fetchone()
        if not installed or not db.execute(
            """SELECT 1 FROM player_companion_contracts
               WHERE campaign_id=? AND npc_id=? AND character_id=?
                 AND status='paused' AND pause_reason=? AND duty_job_id=?
                 AND CASE WHEN json_valid(duty_terms_json)
                          THEN json_extract(duty_terms_json,?) END=?""",
            (
                campaign_id, npc_id, consent["character_id"],
                "companion_duty_accepting" if accepting else "companion_duty", job["id"],
                f"$.{BUSINESS_EMPLOYMENT_PRODUCER_KEY}", producer_id,
            ),
        ).fetchone():
            raise ValueError("business duty requires a companion agreement")

    def _reserve_job_preflight_db(
        self, db, campaign_id: str, job_id: str, npc_id: str, *,
        world_time: str, reviewing_companion_duty: bool = False,
    ) -> dict[str, Any]:
        self._utc(world_time)
        job = db.execute("SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)).fetchone()
        if not job or job["status"] not in ("open", "active"):
            raise ValueError("job is not reservable")
        if self.e._loads(job["metadata_json"]).get("employee_character"):
            raise ValueError("job is reserved for its appointed employee")
        npc = db.execute("SELECT id,hp,status,location FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone()
        if not npc:
            raise KeyError(f"unknown npc: {npc_id}")
        if npc["status"] != "alive" or int(npc["hp"]) <= 0:
            raise ValueError("only a living NPC can reserve a job")
        existing = db.execute("SELECT * FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND npc_id=?", (campaign_id, job_id, npc_id)).fetchone()
        existing_active = bool(existing and existing["status"] == "active" and (existing["expires_world_time"] is None or existing["expires_world_time"] > world_time))
        active_count = int(db.execute(
            """SELECT COUNT(*) AS n FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active'
                 AND (expires_world_time IS NULL OR expires_world_time>?)""", (campaign_id, job_id, world_time),
        ).fetchone()["n"])
        active_count += self._active_player_job_shifts_db(db, campaign_id, job_id)
        if not existing_active and active_count >= int(job["capacity"]):
            raise ValueError("job capacity exhausted")
        terms = self._employment_terms_db(job)
        if terms is not None:
            if not reviewing_companion_duty:
                self._require_business_duty_agreement_db(db, campaign_id, job, npc_id, accepting=True)
            if self.e._loads(job["requirements_json"]) or self.e._loads(job["effects_json"]):
                raise ValueError("paid employment v1 requires empty legacy requirements and effects")
            if not job["location_id"]:
                raise ValueError("paid employment requires a job location")
            self._validate_employer_db(db, campaign_id, terms)
            other = db.execute(
                """SELECT 1 FROM npc_job_reservations r JOIN npc_jobs j ON j.campaign_id=r.campaign_id AND j.id=r.job_id
                   WHERE r.campaign_id=? AND r.npc_id=? AND r.job_id<>? AND r.status='active'
                     AND (r.expires_world_time IS NULL OR r.expires_world_time>?)
                     AND json_type(j.metadata_json,'$.employment_terms')='object' LIMIT 1""",
                (campaign_id, npc_id, job_id, world_time),
            ).fetchone()
            if other:
                raise ValueError("NPC already has an active paid job")
        return {"job": job, "npc": npc, "reservation": existing, "terms": terms, "already_active": existing_active}

    def _employment_reserve_preflight_db(self, *args, **kwargs) -> dict[str, Any]:
        return self._reserve_job_preflight_db(*args, **kwargs)

    def _reserve_job_db(self, db, campaign_id: str, job_id: str, npc_id: str, *, expires_world_time: str | None = None, world_time: str) -> dict[str, Any]:
        if expires_world_time is not None:
            self._utc(expires_world_time, "expires_world_time")
            if expires_world_time <= world_time:
                raise ValueError("expires_world_time must be after reservation time")
        checked = self._reserve_job_preflight_db(db, campaign_id, job_id, npc_id, world_time=world_time)
        self._expire_due_jobs_db(db, campaign_id, world_time)
        if checked["already_active"]:
            return {"job_id": job_id, "npc_id": npc_id, "status": "active", "already_active": True}
        remaining_commute: int | None = 0
        job, npc, terms = checked["job"], checked["npc"], checked["terms"]
        commute_origin: str | None = None
        commute_target: str | None = None
        route_signature: str | None = None
        if terms is not None and str(npc["location"]) != str(job["location_id"]):
            route = self.e._route_locations_db(db, campaign_id, str(npc["location"]), str(job["location_id"]))
            if route["reachable"]:
                remaining_commute = int(math.ceil(float(route["travel_hours"]) * 60.0))
                if remaining_commute > int(math.floor(float(terms["max_commute_hours"]) * 60.0)):
                    remaining_commute = None
                else:
                    commute_origin = str(npc["location"])
                    commute_target = str(job["location_id"])
                    route_signature = hashlib.sha256(self.e._dumps(route).encode("utf-8")).hexdigest()
            else:
                remaining_commute = None
        db.execute(
            """INSERT INTO npc_job_reservations(campaign_id,job_id,npc_id,reserved_world_time,expires_world_time,status,
                   last_settled_world_time,last_work_minutes,remaining_commute_minutes,unpaid_work_minutes,
                   occupied_through_world_time,last_payment_execution_id,blocked_code,
                   commute_origin_id,commute_target_id,commute_route_signature,
                   total_work_minutes,paid_amount,updated_at)
               VALUES(?,?,?,?,?,'active',NULL,0,?,0,NULL,NULL,NULL,?,?,?,0,0,?)
               ON CONFLICT(campaign_id,job_id,npc_id) DO UPDATE SET reserved_world_time=excluded.reserved_world_time,
                   expires_world_time=excluded.expires_world_time,status='active',last_settled_world_time=NULL,
                   last_work_minutes=0,remaining_commute_minutes=excluded.remaining_commute_minutes,
                   unpaid_work_minutes=0,occupied_through_world_time=NULL,last_payment_execution_id=NULL,
                   blocked_code=NULL,commute_origin_id=excluded.commute_origin_id,
                   commute_target_id=excluded.commute_target_id,
                   commute_route_signature=excluded.commute_route_signature,
                   total_work_minutes=0,paid_amount=0,updated_at=excluded.updated_at""",
            (campaign_id, job_id, npc_id, world_time, expires_world_time, remaining_commute,
             commute_origin, commute_target, route_signature, self.e._now()),
        )
        db.execute("UPDATE npc_jobs SET status='active',updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, job_id))
        return {"job_id": job_id, "npc_id": npc_id, "status": "active", "already_active": False}

    def _release_job_db(self, db, campaign_id: str, job_id: str, npc_id: str, *, completed: bool, reason: str | None = None) -> str:
        status = "completed" if completed else "released"
        db.execute("""UPDATE npc_job_reservations SET status=?,occupied_through_world_time=NULL,blocked_code=?,updated_at=?
                      WHERE campaign_id=? AND job_id=? AND npc_id=?""", (status, reason, self.e._now(), campaign_id, job_id, npc_id))
        active = db.execute("SELECT 1 FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active' LIMIT 1", (campaign_id, job_id)).fetchone()
        player_active = self._active_player_job_shifts_db(db, campaign_id, job_id)
        if completed:
            db.execute("UPDATE npc_jobs SET status='completed',updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), campaign_id, job_id))
        elif not active and player_active == 0:
            db.execute("""UPDATE npc_jobs SET status='open',updated_at=? WHERE campaign_id=? AND id=?
                          AND status NOT IN ('completed','cancelled')""", (self.e._now(), campaign_id, job_id))
        return status

    def _release_active_jobs_for_npc_db(self, db, campaign_id: str, npc_id: str, *, reason: str, world_time: str) -> int:
        self._utc(world_time)
        jobs = [str(row["job_id"]) for row in db.execute(
            "SELECT job_id FROM npc_job_reservations WHERE campaign_id=? AND npc_id=? AND status='active' ORDER BY job_id",
            (campaign_id, npc_id),
        ).fetchall()]
        for job_id in jobs:
            self._release_job_db(db, campaign_id, job_id, npc_id, completed=False, reason=str(reason)[:100])
        return len(jobs)

    def _employment_busy_through_db(self, db, campaign_id: str, npc_id: str) -> str | None:
        row = db.execute(
            """SELECT MAX(occupied_through_world_time) AS busy FROM npc_job_reservations r
               JOIN npc_jobs j ON j.campaign_id=r.campaign_id AND j.id=r.job_id
               WHERE r.campaign_id=? AND r.npc_id=? AND r.status='active'
                 AND json_type(j.metadata_json,'$.employment_terms')='object'""", (campaign_id, npc_id),
        ).fetchone()
        return str(row["busy"]) if row and row["busy"] is not None else None

    def _npc_activity_busy_through_db(
        self, db, campaign_id: str, npc_id: str, *, exclude_employment: bool = False,
        exclude_training: bool = False,
    ) -> str | None:
        candidates: list[str] = []
        decision = db.execute("SELECT committed_until FROM sim_agent_state WHERE campaign_id=? AND npc_id=?", (campaign_id, npc_id)).fetchone()
        if decision and decision["committed_until"]:
            candidates.append(str(decision["committed_until"]))
        agency = db.execute("""SELECT state_json FROM agency_actor_state WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?""", (campaign_id, npc_id)).fetchone()
        if agency:
            try:
                state = self.e._loads(agency["state_json"])
            except (TypeError, ValueError):
                state = {}
            if isinstance(state, dict) and state.get("activity_committed_until"):
                candidates.append(str(state["activity_committed_until"]))
        if not exclude_employment:
            employment = self._employment_busy_through_db(db, campaign_id, npc_id)
            if employment:
                candidates.append(employment)
        if not exclude_training:
            # Training asks this central helper about every *other* activity
            # with exclude_training=True. Keeping that escape hatch prevents
            # the teaching availability check from recursing into itself.
            try:
                from .training import TrainingKernel

                training = TrainingKernel(self.e)._training_busy_through_db(
                    db, campaign_id, npc_id
                )
            except sqlite3.OperationalError as exc:
                # Old databases may call this helper before the new schema is
                # installed. Ignore only the missing-table compatibility case.
                if "no such table" not in str(exc).lower():
                    raise
                training = None
            if training:
                candidates.append(training)
        valid: list[datetime] = []
        for value in candidates:
            try:
                valid.append(self._utc(value))
            except ValueError:
                continue
        return max(valid).isoformat() if valid else None

    def has_job_activity_db(self, db, campaign_id: str) -> bool:
        jobs = bool(db.execute("""SELECT 1 FROM npc_jobs WHERE campaign_id=? AND status IN ('open','active')
                                  AND json_type(metadata_json,'$.employment_terms')='object' LIMIT 1""", (campaign_id,)).fetchone())
        return jobs or self.has_companion_autonomy_activity_db(db, campaign_id)

    @staticmethod
    def has_companion_autonomy_activity_db(db, campaign_id: str) -> bool:
        """Activate the daily owner only for explicitly opted-in contracts."""
        table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_companion_contracts'"
        ).fetchone()
        if table is None:
            return False
        columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(player_companion_contracts)")
        }
        if not {"status", "consent_terms_json"}.issubset(columns):
            return False
        return bool(db.execute(
            """SELECT 1 FROM player_companion_contracts
               WHERE campaign_id=? AND status IN ('active','paused')
                 AND consent_terms_json IS NOT NULL
                 AND json_type(consent_terms_json)='object'
                 AND json_extract(consent_terms_json,'$.version')=1
               LIMIT 1""",
            (campaign_id,),
        ).fetchone())

    @staticmethod
    def _active_player_job_shifts_db(db, campaign_id: str, job_id: str) -> int:
        """Count character reservations when the optional player adapter is installed."""
        installed = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_job_shifts'"
        ).fetchone()
        if not installed:
            return 0
        return int(
            db.execute(
                """SELECT COUNT(*) AS n FROM player_job_shifts
                   WHERE campaign_id=? AND job_id=? AND status IN ('active','interrupted')""",
                (campaign_id, job_id),
            ).fetchone()["n"]
        )

    def _employment_candidates_db(self, db, campaign_id: str, *, limit: int = 128) -> list[dict[str, Any]]:
        rows = db.execute(
            """SELECT * FROM npc_jobs WHERE campaign_id=? AND status IN ('open','active')
                 AND json_type(metadata_json,'$.employment_terms')='object'
                 AND NOT (
                     json_type(metadata_json,'$.companion_duty') IS NOT NULL
                     AND json_type(metadata_json,?) IS NOT NULL
                 )
               ORDER BY priority DESC,id LIMIT ?""",
            (campaign_id, f"$.{BUSINESS_EMPLOYMENT_PRODUCER_KEY}",
             max(1, min(int(limit), MAX_JOB_SETTLEMENTS_PER_STEP))),
        ).fetchall()
        out: list[dict[str, Any]] = []
        economy = EconomyKernel(self.e)
        for job in rows:
            try:
                terms = self._employment_terms_db(job)
                if self.e._loads(job["requirements_json"]) or self.e._loads(job["effects_json"]):
                    continue
                if terms is None or not job["location_id"] or not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, job["location_id"])).fetchone():
                    continue
                self._validate_employer_db(db, campaign_id, terms)
                requirements = self.e._loads(job["requirements_json"])
                metadata = self.e._loads(job["metadata_json"])
                advertisement = self._normalized_job_advertisement(
                    metadata.get("advertisement") if isinstance(metadata, dict) else None
                )
            except (KeyError, TypeError, ValueError):
                continue
            out.append({"id": str(job["id"]), "location_id": str(job["location_id"]),
                        "priority": float(job["priority"]),
                        "requirements": requirements if isinstance(requirements, dict) else {},
                        "advertisement": dict(advertisement)})
        return out

    def _create_job_db(
        self, db, campaign_id: str, job_id: str, kind: str, title: str, *,
        location_id: str | None = None, priority: float = 0, capacity: int = 1,
        requirements: dict[str, Any] | None = None, effects: list[dict[str, Any]] | None = None,
        source_event_id: int | None = None, metadata: dict[str, Any] | None = None,
        world_time: str,
    ) -> str:
        job_id = self.e._clean_id(job_id)
        if isinstance(capacity, bool) or not isinstance(capacity, int):
            raise ValueError("capacity must be an integer")
        capacity = self._integer(capacity, "capacity", minimum=1)
        try:
            priority_value = float(priority)
        except (TypeError, ValueError) as exc:
            raise ValueError("priority must be finite") from exc
        if not math.isfinite(priority_value):
            raise ValueError("priority must be finite")
        if not isinstance(requirements or {}, dict):
            raise ValueError("requirements must be an object")
        if not isinstance(effects or [], list):
            raise ValueError("effects must be a list")
        if not isinstance(metadata or {}, dict):
            raise ValueError("metadata must be an object")
        if location_id is not None:
            location_id = self.e._clean_id(location_id)
            if not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)).fetchone():
                raise KeyError(f"unknown location: {location_id}")
        self._utc(str(world_time))
        requirements_json = self.e._dumps(requirements or {})
        effects_json = self.e._dumps(effects or [])
        metadata_json = self.e._dumps(metadata or {})
        if any(len(value.encode("utf-8")) > MAX_EMPLOYMENT_METADATA_BYTES for value in (requirements_json, effects_json, metadata_json)):
            raise ValueError("job JSON field is too large")
        existing = db.execute("SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)).fetchone()
        active_count = int(db.execute(
            "SELECT COUNT(*) AS n FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active'",
            (campaign_id, job_id),
        ).fetchone()["n"])
        if capacity < active_count:
            raise ValueError("capacity cannot be below active reservations")
        if existing and active_count:
            old_metadata = self.e._loads(existing["metadata_json"])
            new_metadata = metadata or {}
            old_paid = isinstance(old_metadata, dict) and "employment_terms" in old_metadata
            new_paid = "employment_terms" in new_metadata
            if old_paid or new_paid:
                unchanged = (
                    str(existing["kind"]) == str(kind)
                    and str(existing["title"]) == str(title)
                    and existing["location_id"] == location_id
                    and float(existing["priority"]) == priority_value
                    and int(existing["capacity"]) == capacity
                    and str(existing["requirements_json"]) == requirements_json
                    and str(existing["effects_json"]) == effects_json
                    and existing["source_event_id"] == source_event_id
                    and str(existing["metadata_json"]) == metadata_json
                )
                if not unchanged:
                    raise ValueError("active paid job cannot be changed through create_job")
                return job_id
        status = "active" if active_count else "open"
        db.execute("""INSERT INTO npc_jobs(campaign_id,id,kind,title,location_id,priority,capacity,requirements_json,effects_json,source_event_id,status,metadata_json,created_world_time,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,id) DO UPDATE SET kind=excluded.kind,title=excluded.title,location_id=excluded.location_id,priority=excluded.priority,capacity=excluded.capacity,requirements_json=excluded.requirements_json,effects_json=excluded.effects_json,source_event_id=excluded.source_event_id,status=excluded.status,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                   (campaign_id, job_id, str(kind), str(title), location_id, priority_value, capacity,
                    requirements_json, effects_json, source_event_id, status,
                    metadata_json, str(world_time), self.e._now()))
        return job_id

    def create_job(self, campaign_id: str, job_id: str, kind: str, title: str, *, location_id: str | None = None,
                   priority: float = 0, capacity: int = 1, requirements: dict[str, Any] | None = None,
                   effects: list[dict[str, Any]] | None = None, source_event_id: int | None = None,
                   metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.e._write_db() as db:
            wt = self._world_time_db(db, campaign_id)
            job_id = self._create_job_db(
                db, campaign_id, job_id, kind, title, location_id=location_id,
                priority=priority, capacity=capacity, requirements=requirements,
                effects=effects, source_event_id=source_event_id, metadata=metadata,
                world_time=wt,
            )
        return self.get_job(campaign_id, job_id)

    def get_job(self, campaign_id: str, job_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            r = db.execute("SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)).fetchone()
            if not r: raise KeyError(f"unknown job: {job_id}")
            active = db.execute("SELECT COUNT(*) n FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND status='active'", (campaign_id, job_id)).fetchone()["n"]
        d=dict(r); d["requirements"]=self.e._loads(d.pop("requirements_json")); d["effects"]=self.e._loads(d.pop("effects_json")); d["metadata"]=self.e._loads(d.pop("metadata_json")); d["active_reservations"]=int(active); d["slots_available"]=max(0,int(d["capacity"])-int(active)); return d

    def reserve_job(self, campaign_id: str, job_id: str, npc_id: str, *, expires_world_time: str | None = None) -> dict[str, Any]:
        with self.e._write_db() as db:
            wt = self._world_time_db(db, campaign_id)
            result = self._reserve_job_db(
                db, campaign_id, job_id, npc_id,
                expires_world_time=expires_world_time, world_time=wt,
            )
        return {"campaign_id": campaign_id, **result}

    def release_job(self, campaign_id: str, job_id: str, npc_id: str, *, completed: bool=False) -> dict[str, Any]:
        with self.e._write_db() as db:
            status = self._release_job_db(db, campaign_id, job_id, npc_id, completed=completed)
        return {"campaign_id": campaign_id, "job_id": job_id, "npc_id": npc_id, "status": status}

    def _employment_preflight_db(self, db, campaign_id: str, job_id: str, npc_id: str, world_time: str) -> dict[str, Any]:
        self._utc(world_time)
        job = db.execute("SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)).fetchone()
        if not job:
            raise KeyError(f"unknown job: {job_id}")
        npc = db.execute("SELECT id,hp,status,location FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone()
        if not npc:
            raise KeyError(f"unknown npc: {npc_id}")
        reservation = db.execute("SELECT * FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND npc_id=?", (campaign_id, job_id, npc_id)).fetchone()
        if not reservation:
            raise ValueError("NPC has no reservation for this job")
        terms = self._employment_terms_db(job)
        if terms is None:
            raise ValueError("job has no paid employment terms")
        if self.e._loads(job["requirements_json"]) or self.e._loads(job["effects_json"]):
            raise ValueError("paid employment v1 requires empty legacy requirements and effects")
        if not job["location_id"] or not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, job["location_id"])).fetchone():
            raise ValueError("paid employment job has no valid location")
        self._validate_employer_db(db, campaign_id, terms)
        return {"job": job, "npc": npc, "reservation": reservation, "terms": terms}

    def _blocked_settlement_db(self, db, campaign_id: str, job_id: str, npc_id: str, world_time: str, code: str) -> dict[str, Any]:
        current = db.execute(
            """SELECT COALESCE(last_settled_world_time,reserved_world_time) AS checked
               FROM npc_job_reservations WHERE campaign_id=? AND job_id=? AND npc_id=?""",
            (campaign_id, job_id, npc_id),
        ).fetchone()
        if current and self._utc(world_time) <= self._utc(str(current["checked"])):
            return {"status": "no_elapsed", "job_id": job_id, "npc_id": npc_id, "blocked_code": None,
                    "work_minutes": 0, "payment_amount": 0.0, "moved": False}
        db.execute(
            """UPDATE npc_job_reservations SET last_settled_world_time=?,occupied_through_world_time=NULL,
                      blocked_code=?,updated_at=? WHERE campaign_id=? AND job_id=? AND npc_id=?""",
            (world_time, code, self.e._now(), campaign_id, job_id, npc_id),
        )
        return {"status": "blocked", "job_id": job_id, "npc_id": npc_id, "blocked_code": code,
                "work_minutes": 0, "payment_amount": 0.0, "moved": False}

    def _settle_job_db(
        self, db, campaign_id: str, job_id: str, npc_id: str, revision: int,
        world_time: str, execution_id: str,
    ) -> dict[str, Any]:
        """Settle elapsed commute/work in UTC-day chunks without advancing time."""
        checked = self._employment_preflight_db(db, campaign_id, job_id, npc_id, world_time)
        job, npc, reservation, terms = checked["job"], checked["npc"], checked["reservation"], checked["terms"]
        start_text = str(reservation["last_settled_world_time"] or reservation["reserved_world_time"])
        start, boundary = self._utc(start_text), self._utc(world_time)
        if reservation["expires_world_time"] is not None:
            boundary = min(boundary, self._utc(str(reservation["expires_world_time"]), "expires_world_time"))
        settlement_world_time = boundary.isoformat()
        if boundary <= start:
            return {"status": "no_elapsed", "job_id": job_id, "npc_id": npc_id, "blocked_code": None,
                    "work_minutes": 0, "payment_amount": 0.0, "moved": False}
        if reservation["status"] != "active" or job["status"] not in ("open", "active"):
            return {"status": "inactive", "job_id": job_id, "npc_id": npc_id, "blocked_code": None,
                    "work_minutes": 0, "payment_amount": 0.0, "moved": False}
        if npc["status"] == "dead":
            self._release_job_db(db, campaign_id, job_id, npc_id, completed=False, reason="actor_dead")
            return {"status": "released", "job_id": job_id, "npc_id": npc_id, "blocked_code": "actor_dead",
                    "work_minutes": 0, "payment_amount": 0.0, "moved": False}
        try:
            self._require_business_duty_agreement_db(db, campaign_id, job, npc_id)
        except ValueError:
            return self._blocked_settlement_db(
                db, campaign_id, job_id, npc_id, settlement_world_time, "agreement_unavailable",
            )
        if int(npc["hp"]) <= 0 or npc["status"] != "alive":
            return self._blocked_settlement_db(db, campaign_id, job_id, npc_id, settlement_world_time, "actor_incapacitated")
        other_busy = self._npc_activity_busy_through_db(
            db, campaign_id, npc_id, exclude_employment=True,
        )
        effective_start = start
        if other_busy:
            effective_start = max(effective_start, self._utc(other_busy))
        if effective_start >= boundary:
            return self._blocked_settlement_db(db, campaign_id, job_id, npc_id, settlement_world_time, "other_activity")
        elapsed = max(0, int((boundary - effective_start).total_seconds() // 60))
        if elapsed <= 0:
            return {"status": "no_elapsed", "job_id": job_id, "npc_id": npc_id, "blocked_code": None,
                    "work_minutes": 0, "payment_amount": 0.0, "moved": False}
        location = str(job["location_id"])
        remaining = reservation["remaining_commute_minutes"]
        if str(npc["location"]) == location:
            remaining = 0
            route_signature = None
            commute_origin = None
            commute_target = None
        else:
            route = self.e._route_locations_db(db, campaign_id, str(npc["location"]), location)
            max_minutes = int(math.floor(float(terms["max_commute_hours"]) * 60.0))
            if not route["reachable"]:
                return self._blocked_settlement_db(db, campaign_id, job_id, npc_id, settlement_world_time, "commute_unreachable")
            route_minutes = int(math.ceil(float(route["travel_hours"]) * 60.0))
            if route_minutes > max_minutes:
                return self._blocked_settlement_db(db, campaign_id, job_id, npc_id, settlement_world_time, "commute_too_long")
            route_signature = hashlib.sha256(self.e._dumps(route).encode("utf-8")).hexdigest()
            commute_origin = str(npc["location"])
            commute_target = location
            if (
                remaining is None
                or reservation["commute_origin_id"] != commute_origin
                or reservation["commute_target_id"] != commute_target
                or reservation["commute_route_signature"] != route_signature
            ):
                remaining = route_minutes
        remaining = int(remaining)
        commute_used = min(elapsed, remaining)
        next_remaining = remaining - commute_used
        work_elapsed = elapsed - commute_used if next_remaining == 0 else 0
        prior_settled = reservation["last_settled_world_time"]
        shift = int(terms["shift_minutes"])
        prior_day = self._utc(str(prior_settled)).date() if prior_settled else None
        prior_daily = int(reservation["last_work_minutes"])
        work_minutes = 0
        usage_by_day: dict[Any, int] = {}
        cursor = effective_start + timedelta(minutes=commute_used)
        work_end = cursor + timedelta(minutes=work_elapsed)
        while cursor < work_end:
            midnight = datetime.combine(cursor.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
            segment_end = min(work_end, midnight)
            segment_minutes = max(0, int((segment_end - cursor).total_seconds() // 60))
            used = usage_by_day.get(cursor.date(), prior_daily if cursor.date() == prior_day else 0)
            earned = min(segment_minutes, max(0, shift - used))
            usage_by_day[cursor.date()] = used + earned
            work_minutes += earned
            cursor = segment_end
        next_daily = usage_by_day.get(boundary.date(), prior_daily if boundary.date() == prior_day else 0)
        if boundary.time() == datetime.min.time():
            next_daily = 0
        carried = int(reservation["unpaid_work_minutes"])
        wage = float(terms["wage_amount"])
        old_total_work = int(reservation["total_work_minutes"])
        old_paid = float(reservation["paid_amount"])
        next_total_work = old_total_work + work_minutes
        if terms["wage_mode"] == "completed_shift":
            accumulated = carried + work_minutes
            next_carried = accumulated % shift
            target_paid = round(wage * (next_total_work // shift), 9)
        else:
            next_carried = 0
            target_paid = round(wage * next_total_work / shift, 9)
        payment = round(max(0.0, target_paid - old_paid), 9)
        next_paid = round(old_paid + payment, 9)
        economy = EconomyKernel(self.e)
        if payment > 0 and economy._balance_db(
            db, campaign_id, terms["employer_kind"], terms["employer_id"], terms["currency_key"],
        ) + 1e-9 < payment:
            return self._blocked_settlement_db(db, campaign_id, job_id, npc_id, settlement_world_time, "insufficient_funds")
        moved = False
        if remaining > 0 and next_remaining == 0:
            self.e._move_actor_db(
                db, campaign_id, "npc", npc_id, location, reason=f"commuted to job {job_id}",
                revision=revision, world_time=settlement_world_time, operator_id=EMPLOYMENT_WORK_OPERATOR,
                execution_id=execution_id,
            )
            moved = True
        if payment > 0:
            economy._transfer_balance_db(
                db, campaign_id, terms["employer_kind"], terms["employer_id"],
                "npc", npc_id, terms["currency_key"], payment,
            )
        occupied = settlement_world_time if commute_used > 0 or work_minutes > 0 else None
        db.execute(
            """UPDATE npc_job_reservations SET last_settled_world_time=?,last_work_minutes=?,
                      remaining_commute_minutes=?,unpaid_work_minutes=?,occupied_through_world_time=?,
                      last_payment_execution_id=CASE WHEN ?>0 THEN ? ELSE last_payment_execution_id END,
                      blocked_code=NULL,commute_origin_id=?,commute_target_id=?,
                      commute_route_signature=?,total_work_minutes=?,paid_amount=?,updated_at=?
               WHERE campaign_id=? AND job_id=? AND npc_id=?""",
            (settlement_world_time, next_daily, next_remaining, next_carried, occupied, payment, execution_id,
             commute_origin if next_remaining else None, commute_target if next_remaining else None,
             route_signature if next_remaining else None, next_total_work, next_paid,
             self.e._now(), campaign_id, job_id, npc_id),
        )
        if payment > 0:
            self.e._insert_event(
                db, campaign_id, revision, "employment_payment", f"Employment payment for {job['title']}",
                region=location, actor_id=npc_id,
                payload={"job_id": job_id, "npc_id": npc_id, "amount": payment,
                         "currency_key": terms["currency_key"], "execution_id": execution_id},
                world_time_override=settlement_world_time, sensitivity="PRIVATE", scope_type="ENTITY",
                principal_kind="npc", principal_id=npc_id,
            )
        return {"status": "settled", "job_id": job_id, "npc_id": npc_id, "blocked_code": None,
                "work_minutes": work_minutes, "payment_amount": payment,
                "moved": moved}

    def _ensure_employment_operators_db(self, db, campaign_id: str) -> None:
        from .mechanisms import MechanismKernel
        kernel = MechanismKernel(self.e)
        documents = (
            (EMPLOYMENT_RESERVE_OPERATOR, "Reserve paid employment", "employment.reserve"),
            (EMPLOYMENT_WORK_OPERATOR, "Settle elapsed paid employment", "employment.work"),
        )
        for operator_id, name, effect_op in documents:
            document = {
                "id": operator_id, "name": name, "source_kind": "system", "source_id": "employment",
                "bindings": {"actor": {"required": True, "kinds": ["npc"]},
                             "job": {"required": True, "kinds": ["job"]}},
                "preconditions": [], "effects": [{"op": effect_op, "binding": "actor", "job_id": "$job.id"}],
                "planning_effects": {"employment_reserved": True} if effect_op == "employment.reserve" else {},
                "tags": ["employment", "system"], "metadata": {"private": True},
            }
            expected = kernel.validate_operator_document(document)
            existing = db.execute(
                "SELECT operator_digest FROM mechanism_operators WHERE campaign_id=? AND id=?",
                (campaign_id, operator_id),
            ).fetchone()
            if existing:
                if str(existing["operator_digest"]) != expected["operator_digest"]:
                    raise RuntimeError(f"employment system operator collision: {operator_id}")
            else:
                kernel._save_operator_db(db, campaign_id, expected)

    def step_jobs_db(self, db, campaign_id: str, revision: int, when: datetime, *, emit=None) -> dict[str, int]:
        from .mechanisms import MechanismKernel
        boundary = self._utc(when.isoformat() if isinstance(when, datetime) else str(when))
        world_time = boundary.isoformat()
        tally = {"attempted": 0, "settled": 0, "work_minutes": 0, "payments": 0, "blocked": 0,
                 "replayed": 0, "released": 0, "expired": 0}
        self._ensure_employment_operators_db(db, campaign_id)
        dead = db.execute(
            """SELECT DISTINCT r.npc_id FROM npc_job_reservations r JOIN npcs n
                 ON n.campaign_id=r.campaign_id AND n.id=r.npc_id
               WHERE r.campaign_id=? AND r.status='active' AND n.status='dead'
               ORDER BY r.npc_id LIMIT ?""", (campaign_id, MAX_JOB_SETTLEMENTS_PER_STEP),
        ).fetchall()
        for row in dead:
            tally["released"] += self._release_active_jobs_for_npc_db(
                db, campaign_id, str(row["npc_id"]), reason="actor_dead", world_time=world_time,
            )
        rows = db.execute(
            """SELECT r.job_id,r.npc_id FROM npc_job_reservations r JOIN npc_jobs j
                 ON j.campaign_id=r.campaign_id AND j.id=r.job_id
               WHERE r.campaign_id=? AND r.status='active' AND j.status IN ('open','active')
                 AND json_type(j.metadata_json,'$.employment_terms')='object'
               ORDER BY COALESCE(r.last_settled_world_time,r.reserved_world_time),r.job_id,r.npc_id LIMIT ?""",
            (campaign_id, MAX_JOB_SETTLEMENTS_PER_STEP),
        ).fetchall()
        mechanism = MechanismKernel(self.e)
        for row in rows:
            job_id, npc_id = str(row["job_id"]), str(row["npc_id"])
            identity = f"job:{job_id}:npc:{npc_id}:at:{world_time}"
            replay_key = "work:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]
            result = mechanism.execute_operator_db(
                db, campaign_id, EMPLOYMENT_WORK_OPERATOR,
                bindings={"actor": {"kind": "npc", "id": npc_id}, "job": {"kind": "job", "id": job_id}},
                idempotency_key=replay_key, revision=revision, world_time=world_time,
                execution_scope="employment", step_identity=identity,
            )
            tally["attempted"] += 1
            if result.get("idempotent_replay"):
                tally["replayed"] += 1
                continue
            effect = (result.get("effect_results") or [{}])[0]
            domain = effect.get("result", effect) if isinstance(effect, dict) else None
            if isinstance(domain, dict):
                tally["settled"] += int(domain.get("status") == "settled")
                tally["work_minutes"] += int(domain.get("work_minutes", 0))
                tally["payments"] += int(float(domain.get("payment_amount", 0)) > 0)
                tally["blocked"] += int(domain.get("status") == "blocked")
        tally["expired"] = self._expire_due_jobs_db(db, campaign_id, world_time)
        # Companion autonomy is evaluated at an existing elapsed-world boundary.
        # The companion kernel owns the opt-in consent policy and contract state;
        # this scheduler supplies only the transaction, revision, and world time.
        from .player_companions import PlayerCompanionKernel

        companion_tally = PlayerCompanionKernel(self.e).review_autonomy_db(
            db, campaign_id, revision=revision, world_time=world_time,
        )
        tally["companion_reviews"] = int(companion_tally["reviewed"])
        tally["companion_withdrawals"] = int(companion_tally["withdrew"])
        return tally

    @staticmethod
    def _preconditions_met(state: dict[str, Any], req: dict[str, Any]) -> bool:
        for key, want in req.items():
            have = state.get(key, 0)
            if isinstance(want, dict):
                if "ge" in want and not (float(have) >= float(want["ge"])): return False
                if "gt" in want and not (float(have) > float(want["gt"])): return False
                if "le" in want and not (float(have) <= float(want["le"])): return False
                if "lt" in want and not (float(have) < float(want["lt"])): return False
                if "eq" in want and have != want["eq"]: return False
            elif have != want: return False
        return True

    @staticmethod
    def _apply_effects(state: dict[str, Any], effects: dict[str, Any]) -> dict[str, Any]:
        nxt = dict(state)
        for key, effect in effects.items():
            if isinstance(effect, dict):
                if "set" in effect: nxt[key] = effect["set"]
                elif "delta" in effect: nxt[key] = float(nxt.get(key,0)) + float(effect["delta"])
            else: nxt[key] = effect
        return nxt

    @staticmethod
    def _goal_met(state: dict[str, Any], goal: dict[str, Any]) -> bool:
        return NpcLifeKernel._preconditions_met(state, goal)

    @staticmethod
    def plan(start: dict[str, Any], goal: dict[str, Any], actions: list[dict[str, Any]], *, max_depth: int=5, max_expanded: int=256) -> dict[str, Any]:
        max_depth=max(1,min(int(max_depth),12)); max_expanded=max(1,min(int(max_expanded),4096))
        def freeze(s): return tuple(sorted((str(k), json.dumps(v,sort_keys=True,separators=(",",":"))) for k,v in s.items()))
        q=[(0.0,0,(),freeze(start),dict(start))]; best={freeze(start):0.0}; expanded=0
        ordered=sorted(actions,key=lambda a:str(a.get("id","")))
        while q and expanded<max_expanded:
            cost,depth,path,key,state=heapq.heappop(q); expanded+=1
            if NpcLifeKernel._goal_met(state,goal): return {"found":True,"plan":list(path),"cost":cost,"expanded":expanded,"depth":depth}
            if depth>=max_depth: continue
            for a in ordered:
                if not NpcLifeKernel._preconditions_met(state,a.get("preconditions") or {}): continue
                nxt=NpcLifeKernel._apply_effects(state,a.get("effects") or {}); nk=freeze(nxt); nc=cost+float(a.get("cost",1))
                if nc>=best.get(nk,float("inf")): continue
                best[nk]=nc; heapq.heappush(q,(nc,depth+1,path+(str(a.get("id","")),),nk,nxt))
        return {"found":False,"plan":[],"cost":None,"expanded":expanded,"depth":None,"reason":"budget_exhausted_or_unreachable"}

    def dispatch(self, operation: str, campaign_id: str, payload: dict[str, Any] | None=None) -> Any:
        d=dict(payload or {})
        if operation=="add_thought": return self.add_thought(campaign_id,**d)
        if operation=="mood": return self.mood(campaign_id,**d)
        if operation=="cognition_snapshot": return self.cognition_snapshot(campaign_id,**d)
        if operation=="seed_needs": return self.seed_needs(campaign_id,**d)
        if operation=="save_archetype": return self.save_archetype(campaign_id,**d)
        if operation=="apply_archetype": return self.apply_archetype(campaign_id,**d)
        if operation=="create_job": return self.create_job(campaign_id,**d)
        if operation=="save_employment_terms": return self.save_employment_terms(campaign_id,**d)
        if operation=="get_job": return self.get_job(campaign_id,**d)
        if operation=="reserve_job": return self.reserve_job(campaign_id,**d)
        if operation=="release_job": return self.release_job(campaign_id,**d)
        if operation=="plan": return self.plan(**d)
        raise ValueError(f"unknown npc life operation: {operation}")
