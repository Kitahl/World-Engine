"""Explicit, receipt-backed character shifts over public NPC job postings.

NPC employment remains the autonomous-population system.  This adapter reuses
its authored job terms and the character ActivityKernel, but owns separate
character reservations because ``npc_job_reservations`` is foreign-keyed to
NPCs and its settlement code pays NPC owners only.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .activities import ActivityKernel
from .economy import EconomyKernel
from .npc_life import NpcLifeKernel
from .work_contracts import KEY, contract_db, finish_db

if TYPE_CHECKING:
    from .engine import WorldEngine


PLAYER_JOB_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_job_shifts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','interrupted','payment_due','completed','cancelled')),
    started_world_time TEXT NOT NULL,
    completed_world_time TEXT,
    cancelled_world_time TEXT,
    activity_id TEXT,
    employer_kind TEXT NOT NULL,
    employer_id TEXT NOT NULL,
    currency_key TEXT NOT NULL,
    wage_amount REAL NOT NULL CHECK(wage_amount >= 0),
    wage_mode TEXT NOT NULL CHECK(wage_mode='completed_shift'),
    shift_minutes INTEGER NOT NULL CHECK(shift_minutes BETWEEN 1 AND 720),
    blocked_reason TEXT,
    request_digest TEXT NOT NULL,
    start_result_json TEXT,
    final_result_json TEXT,
    contract_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,job_id) REFERENCES npc_jobs(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_player_job_one_active_character
    ON player_job_shifts(campaign_id,character_id)
    WHERE status IN ('active','interrupted');
CREATE INDEX IF NOT EXISTS idx_player_job_active_job
    ON player_job_shifts(campaign_id,job_id,status);
CREATE TABLE IF NOT EXISTS player_job_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    action TEXT NOT NULL,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""

_MAX_OFFERS = 50


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class PlayerJobKernel:
    """Turn an explicitly accepted public posting into one bounded paid shift."""

    def __init__(self, engine: WorldEngine):
        self.e = engine
        self.life = NpcLifeKernel(engine)
        self.economy = EconomyKernel(engine)
        self.activities = ActivityKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for char in PLAYER_JOB_SCHEMA:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                if statement.strip():
                    db.execute(statement)
                statement = ""
        if statement.strip():
            raise sqlite3.OperationalError("incomplete player job schema statement")
        if not any(row[1] == "contract_json" for row in db.execute("PRAGMA table_info(player_job_shifts)")):
            db.execute("ALTER TABLE player_job_shifts ADD COLUMN contract_json TEXT")

    def _character_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign character")
        return row

    @staticmethod
    def _require_capable(character: Mapping[str, Any]) -> None:
        if str(character["status"]) != "alive" or int(character["hp"]) <= 0:
            raise ValueError("only a living capable character may work a shift")

    @staticmethod
    def _combat_active_db(
        db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> bool:
        return db.execute(
            """SELECT 1 FROM combat_positions p
               JOIN combats c ON c.campaign_id=p.campaign_id AND c.id=p.combat_id
               WHERE p.campaign_id=? AND p.actor_kind='character' AND p.actor_id=?
                 AND c.status='active' LIMIT 1""",
            (campaign_id, character_id),
        ).fetchone() is not None

    @staticmethod
    def _world_time_db(db: sqlite3.Connection, campaign_id: str) -> str:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign")
        return str(row["world_time"])

    @staticmethod
    def _active_counts_db(
        db: sqlite3.Connection, campaign_id: str, job_id: str, when: str
    ) -> tuple[int, int]:
        npc_count = int(
            db.execute(
                """SELECT COUNT(*) AS n FROM npc_job_reservations
                   WHERE campaign_id=? AND job_id=? AND status='active'
                     AND (expires_world_time IS NULL OR expires_world_time>?)""",
                (campaign_id, job_id, when),
            ).fetchone()["n"]
        )
        player_count = int(
            db.execute(
                """SELECT COUNT(*) AS n FROM player_job_shifts
                   WHERE campaign_id=? AND job_id=? AND status IN ('active','interrupted')""",
                (campaign_id, job_id),
            ).fetchone()["n"]
        )
        return npc_count, player_count

    def _term_id(self, cid, actor, job):
        return "work:" + _digest([cid, actor, job["id"], job["location_id"], job["kind"],
                                  job["title"], self.e._loads(job["metadata_json"])])[:40]

    def _offer_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character: Mapping[str, Any],
        job: Mapping[str, Any],
        when: str,
    ) -> dict[str, Any] | None:
        if str(job["status"]) not in {"open", "active"}:
            return None
        if not job["location_id"] or str(job["location_id"]) != str(character["location"]):
            return None
        try:
            metadata = self.e._loads(job["metadata_json"])
            advertisement = self.life._normalized_job_advertisement(
                metadata.get("advertisement") if isinstance(metadata, dict) else None
            )
            if advertisement != {"visibility": "public"} or metadata.get("employee_character", character["id"]) != character["id"]:
                return None
            terms = self.life._employment_terms_db(job)
            if terms is None or str(terms["wage_mode"]) != "completed_shift":
                return None
            if self.e._loads(job["requirements_json"]) or self.e._loads(job["effects_json"]):
                return None
            self.life._validate_employer_db(db, campaign_id, terms)
            if (terms["employer_kind"], terms["employer_id"]) == ("character", character["id"]):
                return None
            extra = {}
            if KEY in metadata:
                extra = {"contract": contract_db(self, db, campaign_id, job, terms, metadata[KEY]),
                         "term_id": self._term_id(campaign_id, character["id"], job)}
        except (KeyError, TypeError, ValueError):
            return None
        npc_count, player_count = self._active_counts_db(
            db, campaign_id, str(job["id"]), when
        )
        available = max(0, int(job["capacity"]) - npc_count - player_count)
        if available <= 0:
            return None
        wage = float(terms["wage_amount"])
        if self.economy._balance_db(
            db,
            campaign_id,
            str(terms["employer_kind"]),
            str(terms["employer_id"]),
            str(terms["currency_key"]),
        ) + 1e-9 < wage:
            return None
        return {
            "job_id": str(job["id"]),
            "title": str(job["title"]),
            "kind": str(job["kind"]),
            "location_id": str(job["location_id"]),
            "shift_minutes": int(terms["shift_minutes"]),
            "payment": {
                "currency_key": str(terms["currency_key"]),
                "amount": wage,
            },
            "available_slots": available,
            **extra,
            "_terms": terms,
        }

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        action: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, str]:
        """Resolve only actor-visible local identities; capacity/funding are feasibility."""
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        self._character_db(db, campaign_id, character_id)
        if action in {"work_shift", "accept_work_terms"}:
            job_id = self.e._clean_id(str(parameters.get("job_id") or ""))
            row = db.execute(
                "SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?",
                (campaign_id, job_id),
            ).fetchone()
            visible = False
            if row is not None and str(row["location_id"] or "") == str(
                self._character_db(db, campaign_id, character_id)["location"]
            ):
                try:
                    metadata = self.e._loads(row["metadata_json"])
                    advertisement = self.life._normalized_job_advertisement(
                        metadata.get("advertisement")
                        if isinstance(metadata, dict) else None
                    )
                    visible = (
                        advertisement == {"visibility": "public"}
                        and metadata.get("employee_character", character_id) == character_id
                        and (
                            (terms := self.life._employment_terms_db(row)) is not None
                            and str(terms["wage_mode"]) == "completed_shift"
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    visible = False
            if not visible:
                raise KeyError("work job reference is unavailable")
            if action == "accept_work_terms":
                offer = self._offer_db(db, campaign_id, self._character_db(db, campaign_id, character_id),
                                       row, self._world_time_db(db, campaign_id))
                if not offer or "term_id" not in offer or parameters.get("term_id") != offer["term_id"]:
                    raise KeyError("work contract is unavailable")
            elif KEY in metadata:
                raise KeyError("work contract requires exact terms")
            return {"job_id": job_id}
        if action in {"resume_work_shift", "get_work_shift", "cancel_work_shift"}:
            shift_id = self.e._clean_id(str(parameters.get("shift_id") or ""))
            self._shift_row_db(db, campaign_id, shift_id, character_id)
            return {"shift_id": shift_id}
        if action == "work_offers":
            return {}
        raise ValueError("unknown player work action")

    def quote_duration(
        self,
        campaign_id: str,
        character_id: str,
        parameters: Mapping[str, Any],
    ) -> int:
        """Quote kernel-owned minutes without performing feasibility or payment checks."""
        action = str(parameters.get("action") or "")
        with self.e._db() as db:
            resolved = self.validate_references_db(
                db, campaign_id, character_id, action, parameters
            )
            if action in {"work_shift", "accept_work_terms"}:
                job = db.execute(
                    "SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?",
                    (campaign_id, resolved["job_id"]),
                ).fetchone()
                terms = self.life._employment_terms_db(job)
                if terms is None:
                    raise ValueError("work job has no paid employment terms")
                return int(terms["shift_minutes"])
            if action == "resume_work_shift":
                shift = self._shift_row_db(
                    db, campaign_id, resolved["shift_id"], character_id
                )
                if not shift["activity_id"] or str(shift["status"]) != "interrupted":
                    return 0
                activity = self.activities.get_db(
                    db, campaign_id, str(shift["activity_id"]),
                    actor_kind="character", actor_id=character_id,
                )
                return int(activity["remaining_minutes"])
            return 0

    @staticmethod
    def _public_offer(offer: Mapping[str, Any]) -> dict[str, Any]:
        return {key: offer[key] for key in (
            "job_id", "title", "kind", "location_id", "shift_minutes",
            "payment", "available_slots", "term_id", "contract",
        ) if key in offer}

    def quote_offers_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        when: datetime | str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List local, explicitly public, funded full-shift offers only."""
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_OFFERS:
            raise ValueError("limit must be an integer from 1 to 50")
        when_text = _utc(when).isoformat()
        character = self._character_db(db, campaign_id, character_id)
        if str(character["status"]) != "alive" or int(character["hp"]) <= 0:
            return []
        if self._combat_active_db(db, campaign_id, character_id):
            return []
        if db.execute(
            """SELECT 1 FROM player_job_shifts WHERE campaign_id=? AND character_id=?
               AND status IN ('active','interrupted') LIMIT 1""",
            (campaign_id, character_id),
        ).fetchone():
            return []
        rows = db.execute(
            """SELECT * FROM npc_jobs WHERE campaign_id=? AND status IN ('open','active')
               AND location_id=? ORDER BY priority DESC,id LIMIT ?""",
            (campaign_id, character["location"], limit * 4),
        ).fetchall()
        offers: list[dict[str, Any]] = []
        for row in rows:
            offer = self._offer_db(db, campaign_id, character, row, when_text)
            if offer is not None:
                offers.append(self._public_offer(offer))
                if len(offers) >= limit:
                    break
        return offers

    def _shift_row_db(
        self, db: sqlite3.Connection, campaign_id: str, shift_id: str,
        character_id: str,
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT * FROM player_job_shifts
               WHERE campaign_id=? AND id=? AND character_id=?""",
            (campaign_id, shift_id, character_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown character work shift")
        return row

    def _project_shift_db(
        self, db: sqlite3.Connection, row: Mapping[str, Any]
    ) -> dict[str, Any]:
        job = db.execute(
            "SELECT title,kind,location_id FROM npc_jobs WHERE campaign_id=? AND id=?",
            (row["campaign_id"], row["job_id"]),
        ).fetchone()
        status = str(row["status"])
        if status == "cancelled" and row["blocked_reason"] in {"failed", "dismissed"}:
            status = row["blocked_reason"]
        snapshot = self.e._loads(row["contract_json"]) if row["contract_json"] else {}
        return {
            **{k: snapshot[k] for k in ("contract", "term_id") if k in snapshot},
            "shift_id": str(row["id"]),
            "job_id": str(row["job_id"]),
            "title": str(job["title"]) if job else "",
            "kind": str(job["kind"]) if job else "",
            "location_id": str(job["location_id"]) if job and job["location_id"] else None,
            "status": status,
            "started_world_time": str(row["started_world_time"]),
            "completed_world_time": row["completed_world_time"],
            "cancelled_world_time": row["cancelled_world_time"],
            "shift_minutes": int(row["shift_minutes"]),
            "payment": {
                "currency_key": str(row["currency_key"]),
                "amount": float(row["wage_amount"]),
                "paid": str(row["status"]) == "completed",
            },
            "activity_id": row["activity_id"],
            "blocked_reason": row["blocked_reason"],
        }

    def get_shift_db(
        self, db: sqlite3.Connection, campaign_id: str, shift_id: str,
        character_id: str,
    ) -> dict[str, Any]:
        row = self._shift_row_db(
            db, self.e._clean_id(campaign_id), self.e._clean_id(shift_id),
            self.e._clean_id(character_id),
        )
        return self._project_shift_db(db, row)

    def _refresh_job_status_db(
        self, db: sqlite3.Connection, campaign_id: str, job_id: str, when: str
    ) -> None:
        npc_count, player_count = self._active_counts_db(db, campaign_id, job_id, when)
        db.execute(
            """UPDATE npc_jobs SET status=?,updated_at=? WHERE campaign_id=? AND id=?
               AND status NOT IN ('completed','cancelled')""",
            ("active" if npc_count + player_count else "open", self.e._now(), campaign_id, job_id),
        )

    @staticmethod
    def _activity_projection(result: Mapping[str, Any]) -> dict[str, Any]:
        activity = result["activity"]
        return {key: activity[key] for key in (
            "id", "status", "requested_minutes", "applied_minutes", "remaining_minutes",
            "started_world_time", "last_world_time", "completed_world_time",
        )}

    def _after_activity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        shift_id: str,
        character_id: str,
        activity_result: Mapping[str, Any],
        *,
        applied_this_call: int,
    ) -> dict[str, Any]:
        activity = activity_result["activity"]
        now = str(activity_result["world_time"])
        next_status = "interrupted" if activity["status"] == "interrupted" else "active"
        db.execute(
            """UPDATE player_job_shifts SET status=?,activity_id=?,blocked_reason=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (
                next_status,
                activity["id"],
                "activity_interrupted" if next_status == "interrupted" else None,
                self.e._now(), campaign_id, shift_id,
            ),
        )
        if next_status == "interrupted":
            row = self._shift_row_db(db, campaign_id, shift_id, character_id)
            return {
                "shift": self._project_shift_db(db, row),
                "activity": self._activity_projection(activity_result),
                "interruption": activity_result.get("interruption"),
                "applied_minutes": int(applied_this_call),
            }
        return self._settle_completed_activity_db(
            db, campaign_id, shift_id, character_id, now,
            activity_projection=self._activity_projection(activity_result),
            applied_minutes=applied_this_call,
        )

    def _settle_completed_activity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        shift_id: str,
        character_id: str,
        when: str,
        *,
        activity_projection: Mapping[str, Any] | None = None,
        applied_minutes: int = 0,
    ) -> dict[str, Any]:
        row = self._shift_row_db(db, campaign_id, shift_id, character_id)
        if str(row["status"]) == "completed" and row["final_result_json"]:
            return self.e._loads(row["final_result_json"])
        character = self._character_db(db, campaign_id, character_id)
        job = db.execute(
            "SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?",
            (campaign_id, row["job_id"]),
        ).fetchone()
        blocked = None
        if str(character["status"]) != "alive" or int(character["hp"]) <= 0:
            blocked = "actor_incapacitated"
        elif job is None or str(job["status"]) in {"cancelled", "completed"}:
            blocked = "job_unavailable"
        elif str(character["location"]) != str(job["location_id"]):
            blocked = "actor_moved"
        elif self._combat_active_db(db, campaign_id, character_id):
            blocked = "combat_active"
        if row["status"] == "payment_due":
            # Both ordinary and contract shifts already completed the work.
            # Collection only retries the original transfer, even after travel or closure.
            blocked = None
        elif row["contract_json"]:
            if blocked == "job_unavailable":
                blocked = "dismissed"
            elif blocked is None:
                snapshot = self.e._loads(row["contract_json"])
                if self._term_id(campaign_id, character_id, job) != snapshot["term_id"]:
                    blocked = "dismissed"
                else:
                    blocked = finish_db(self, db, row, job, snapshot, when)
        if blocked is not None:
            db.execute(
                """UPDATE player_job_shifts SET status='cancelled',cancelled_world_time=?,
                   blocked_reason=?,updated_at=? WHERE campaign_id=? AND id=?""",
                (when, blocked, self.e._now(), campaign_id, shift_id),
            )
            self._refresh_job_status_db(db, campaign_id, str(row["job_id"]), when)
            if blocked in {"failed", "dismissed"}:
                self.e._insert_event(
                    db, campaign_id, self.e._next_revision(db, campaign_id),
                    "player_employment_" + blocked, "The work contract ended without pay.",
                    actor_id=character_id, payload={"shift_id": shift_id, "outcome": blocked},
                    sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character",
                    principal_id=character_id, world_time_override=when,
                )
            current = self._shift_row_db(db, campaign_id, shift_id, character_id)
            return {
                "shift": self._project_shift_db(db, current),
                "activity": dict(activity_projection or {}),
                "interruption": None,
                "applied_minutes": int(applied_minutes),
            }
        balance = self.economy._balance_db(
            db, campaign_id, str(row["employer_kind"]), str(row["employer_id"]),
            str(row["currency_key"]),
        )
        if balance + 1e-9 < float(row["wage_amount"]):
            db.execute(
                """UPDATE player_job_shifts SET status='payment_due',completed_world_time=COALESCE(completed_world_time,?),
                   blocked_reason='insufficient_funds',updated_at=? WHERE campaign_id=? AND id=?""",
                (when, self.e._now(), campaign_id, shift_id),
            )
            self._refresh_job_status_db(db, campaign_id, str(row["job_id"]), when)
            current = self._shift_row_db(db, campaign_id, shift_id, character_id)
            result = {
                "shift": self._project_shift_db(db, current),
                "activity": dict(activity_projection or {}),
                "interruption": None,
                "applied_minutes": int(applied_minutes),
            }
            db.execute(
                "UPDATE player_job_shifts SET final_result_json=? WHERE campaign_id=? AND id=?",
                (self.e._dumps(result), campaign_id, shift_id),
            )
            return result
        self.economy._transfer_balance_db(
            db, campaign_id, str(row["employer_kind"]), str(row["employer_id"]),
            "character", character_id, str(row["currency_key"]), float(row["wage_amount"]),
        )
        revision = self.e._next_revision(db, campaign_id)
        db.execute(
            """UPDATE player_job_shifts SET status='completed',completed_world_time=COALESCE(completed_world_time,?),
               blocked_reason=NULL,updated_at=? WHERE campaign_id=? AND id=?""",
            (when, self.e._now(), campaign_id, shift_id),
        )
        self._refresh_job_status_db(db, campaign_id, str(row["job_id"]), when)
        current = self._shift_row_db(db, campaign_id, shift_id, character_id)
        result = {
            "shift": self._project_shift_db(db, current),
            "activity": dict(activity_projection or {}),
            "interruption": None,
            "applied_minutes": int(applied_minutes),
        }
        db.execute(
            "UPDATE player_job_shifts SET final_result_json=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(result), campaign_id, shift_id),
        )
        self.e._insert_event(
            db, campaign_id, revision, "player_employment_payment",
            f"Employment payment for {current['job_id']}",
            region=job["location_id"], actor_id=character_id,
            payload={
                "shift_id": shift_id, "job_id": str(row["job_id"]),
                "amount": float(row["wage_amount"]),
                "currency_key": str(row["currency_key"]),
            },
            sensitivity="PRIVATE", scope_type="ENTITY",
            principal_kind="character", principal_id=character_id,
            world_time_override=when,
        )
        return result

    def execute_shift_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        job_id: str,
        character_id: str,
        *,
        execution_key: str,
        revision: int,
        term_id: str | None = None,
    ) -> dict[str, Any]:
        """Explicitly accept and attempt one full shift; no caller sets time or pay."""
        if not db.in_transaction:
            raise RuntimeError("player work shift requires an outer transaction")
        campaign_id = self.e._clean_id(campaign_id)
        job_id = self.e._clean_id(job_id)
        character_id = self.e._clean_id(character_id)
        execution_key = self.e._clean_id(execution_key)
        shift_id = "player-shift:" + _digest(
            {"campaign_id": campaign_id, "execution_key": execution_key}
        )[:40]
        request_digest = _digest({"job_id": job_id, "character_id": character_id,
                                  **({"term_id": term_id} if term_id else {})})
        prior = db.execute(
            "SELECT request_digest,start_result_json FROM player_job_shifts WHERE campaign_id=? AND id=?",
            (campaign_id, shift_id),
        ).fetchone()
        if prior is not None:
            if str(prior["request_digest"]) != request_digest:
                raise ValueError("PLAYER_JOB_IDEMPOTENCY_CONFLICT")
            if prior["start_result_json"]:
                return self.e._loads(prior["start_result_json"])
        when = self._world_time_db(db, campaign_id)
        character = self._character_db(db, campaign_id, character_id)
        self._require_capable(character)
        if self._combat_active_db(db, campaign_id, character_id):
            raise ValueError("character cannot begin work during active combat")
        if db.execute(
            """SELECT 1 FROM player_job_shifts WHERE campaign_id=? AND character_id=?
               AND status IN ('active','interrupted') LIMIT 1""",
            (campaign_id, character_id),
        ).fetchone():
            raise ValueError("character already has an active work shift")
        job = db.execute(
            "SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)
        ).fetchone()
        offer = self._offer_db(db, campaign_id, character, job, when) if job else None
        if offer is None or offer.get("term_id") != term_id:
            raise ValueError("job is not a local public funded player offer")
        terms = offer["_terms"]
        now = self.e._now()
        db.execute(
            """INSERT INTO player_job_shifts(
                   campaign_id,id,job_id,character_id,status,started_world_time,
                   employer_kind,employer_id,currency_key,wage_amount,wage_mode,shift_minutes,
                   request_digest,created_at,updated_at)
               VALUES(?,?,?,?, 'active', ?,?,?,?,?,?,?,?, ?,?)""",
            (
                campaign_id, shift_id, job_id, character_id, when,
                terms["employer_kind"], terms["employer_id"], terms["currency_key"],
                terms["wage_amount"], terms["wage_mode"], terms["shift_minutes"],
                request_digest, now, now,
            ),
        )
        if term_id:
            snapshot = {"term_id": term_id, "contract": offer["contract"],
                        "mentor_id": self.e._loads(job["metadata_json"])[KEY].get("mentor_id")}
            db.execute("UPDATE player_job_shifts SET contract_json=? WHERE campaign_id=? AND id=?",
                       (self.e._dumps(snapshot), campaign_id, shift_id))
        db.execute(
            "UPDATE npc_jobs SET status='active',updated_at=? WHERE campaign_id=? AND id=?",
            (now, campaign_id, job_id),
        )
        self.e._insert_event(
            db, campaign_id, int(revision), "player_employment_started",
            f"Work shift started for {job_id}", region=job["location_id"], actor_id=character_id,
            payload={"shift_id": shift_id, "job_id": job_id, "minutes": int(terms["shift_minutes"])},
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character",
            principal_id=character_id, world_time_override=when,
        )
        activity_result = self.activities.advance_wait_db(
            db, campaign_id, "character", character_id, int(terms["shift_minutes"]),
            execution_key="player-work:" + _digest(execution_key)[:40],
            reason=f"Working shift: {job['title']}",
        )
        result = self._after_activity_db(
            db, campaign_id, shift_id, character_id, activity_result,
            applied_this_call=int(activity_result["activity"]["applied_minutes"]),
        )
        db.execute(
            "UPDATE player_job_shifts SET start_result_json=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(result), campaign_id, shift_id),
        )
        return result

    def resume_shift_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        shift_id: str,
        character_id: str,
        *,
        execution_key: str,
        revision: int,
    ) -> dict[str, Any]:
        """Resume exactly the residual activity, or retry a completed shift's pay."""
        del revision  # Activity/payment revisions are allocated by their owning kernels.
        campaign_id = self.e._clean_id(campaign_id)
        shift_id = self.e._clean_id(shift_id)
        character_id = self.e._clean_id(character_id)
        execution_key = self.e._clean_id(execution_key)
        row = self._shift_row_db(db, campaign_id, shift_id, character_id)
        status = str(row["status"])
        if status == "completed":
            raise ValueError("completed work shift is not resumable")
        if status == "payment_due":
            return self._settle_completed_activity_db(
                db, campaign_id, shift_id, character_id,
                self._world_time_db(db, campaign_id),
                applied_minutes=0,
            )
        if status != "interrupted" or not row["activity_id"]:
            raise ValueError("work shift is not resumable")
        character = self._character_db(db, campaign_id, character_id)
        self._require_capable(character)
        job = db.execute(
            "SELECT location_id FROM npc_jobs WHERE campaign_id=? AND id=?",
            (campaign_id, row["job_id"]),
        ).fetchone()
        if job is None or str(character["location"]) != str(job["location_id"]):
            raise ValueError("work shift cannot resume away from its job location")
        if self._combat_active_db(db, campaign_id, character_id):
            raise ValueError("work shift cannot resume during active combat")
        activity = self.activities.get_db(
            db, campaign_id, str(row["activity_id"]),
            actor_kind="character", actor_id=character_id,
        )
        result = self.activities.advance_wait_db(
            db, campaign_id, "character", character_id, int(activity["remaining_minutes"]),
            execution_key="player-work:" + _digest(execution_key)[:40],
            activity_id=str(row["activity_id"]), reason=f"Resuming work shift {shift_id}",
        )
        applied_this_call = (
            int(result["activity"]["applied_minutes"])
            - int(activity["applied_minutes"])
        )
        return self._after_activity_db(
            db, campaign_id, shift_id, character_id, result,
            applied_this_call=applied_this_call,
        )

    def cancel_shift_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        shift_id: str,
        character_id: str,
        *,
        revision: int,
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        shift_id = self.e._clean_id(shift_id)
        character_id = self.e._clean_id(character_id)
        row = self._shift_row_db(db, campaign_id, shift_id, character_id)
        if str(row["status"]) not in {"active", "interrupted"}:
            raise ValueError("work shift cannot be cancelled after work completion")
        if row["activity_id"]:
            activity = self.activities.get_db(
                db, campaign_id, str(row["activity_id"]),
                actor_kind="character", actor_id=character_id,
            )
            if activity["status"] in {"active", "interrupted"}:
                self.activities.cancel_db(
                    db, campaign_id, "character", character_id,
                    activity_id=str(row["activity_id"]),
                )
        when = self._world_time_db(db, campaign_id)
        db.execute(
            """UPDATE player_job_shifts SET status='cancelled',cancelled_world_time=?,
               blocked_reason='player_cancelled',updated_at=? WHERE campaign_id=? AND id=?""",
            (when, self.e._now(), campaign_id, shift_id),
        )
        self._refresh_job_status_db(db, campaign_id, str(row["job_id"]), when)
        self.e._insert_event(
            db, campaign_id, int(revision), "player_employment_cancelled",
            f"Work shift cancelled: {shift_id}", actor_id=character_id,
            payload={"shift_id": shift_id, "job_id": str(row["job_id"])},
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character",
            principal_id=character_id, world_time_override=when,
        )
        return self._project_shift_db(
            db, self._shift_row_db(db, campaign_id, shift_id, character_id)
        )
