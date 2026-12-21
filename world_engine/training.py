"""Receipt-backed elapsed teaching over existing Rules and balance authorities.

This module owns only offerings, enrollment time, and settlement receipts.  It
does not create facts, wallets, skills, XP, or an alternate progression ledger.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .economy import EconomyKernel
from .politics import PoliticsKernel
from .public_visibility import public_visibility_sql
from .rules import RulesKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


UTC = timezone.utc
MAX_SESSIONS_PER_STEP = 256
MAX_ATTEMPTS = 32
MAX_REQUIRED_MINUTES = 60 * 24 * 365
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


TRAINING_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS institution_teaching_offerings (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    educator_id TEXT NOT NULL,
    provider_faction_id TEXT,
    location_id TEXT NOT NULL,
    rule_object_id TEXT NOT NULL,
    knowledge_fact_id TEXT,
    required_minutes INTEGER NOT NULL CHECK(required_minutes > 0),
    session_minutes INTEGER NOT NULL CHECK(session_minutes > 0),
    currency_key TEXT NOT NULL,
    price REAL NOT NULL CHECK(price >= 0),
    waiver_policy_id TEXT,
    waiver_source_id TEXT,
    waiver_reason TEXT,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,educator_id) REFERENCES npcs(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,provider_faction_id) REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,rule_object_id) REFERENCES rule_objects(campaign_id,id) ON DELETE RESTRICT,
    CHECK(session_minutes <= required_minutes),
    CHECK(
      (waiver_policy_id IS NULL AND waiver_source_id IS NULL AND waiver_reason IS NULL)
      OR
      (waiver_policy_id IS NOT NULL AND waiver_source_id IS NOT NULL AND waiver_reason IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS institution_teaching_enrollments (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    offering_id TEXT NOT NULL,
    student_kind TEXT NOT NULL CHECK(student_kind='character'),
    student_id TEXT NOT NULL,
    educator_kind TEXT NOT NULL CHECK(educator_kind='npc'),
    educator_id TEXT NOT NULL,
    provider_faction_id TEXT,
    location_id TEXT NOT NULL,
    offering_rule_object_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','retrying','completed','blocked','cancelled')),
    required_minutes INTEGER NOT NULL CHECK(required_minutes > 0),
    completed_minutes INTEGER NOT NULL DEFAULT 0 CHECK(completed_minutes >= 0),
    session_minutes INTEGER NOT NULL CHECK(session_minutes > 0),
    next_due_world_time TEXT,
    next_retry_world_time TEXT,
    payment_mode TEXT NOT NULL CHECK(payment_mode IN ('paid','waived')),
    commitment_id TEXT,
    currency_key TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount >= 0),
    waiver_policy_id TEXT,
    waiver_source_id TEXT,
    waiver_reason TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
    max_attempts INTEGER NOT NULL CHECK(max_attempts >= 1),
    terminal_receipt_id TEXT,
    created_world_time TEXT NOT NULL,
    updated_world_time TEXT NOT NULL,
    revision INTEGER NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,commitment_id),
    FOREIGN KEY(campaign_id,offering_id) REFERENCES institution_teaching_offerings(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,student_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,educator_id) REFERENCES npcs(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,provider_faction_id) REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,offering_rule_object_id) REFERENCES rule_objects(campaign_id,id) ON DELETE RESTRICT,
    CHECK(completed_minutes <= required_minutes),
    CHECK(
      (payment_mode='paid' AND amount > 0 AND commitment_id IS NOT NULL
       AND waiver_policy_id IS NULL AND waiver_source_id IS NULL AND waiver_reason IS NULL)
      OR
      (payment_mode='waived' AND commitment_id IS NULL
       AND waiver_policy_id IS NOT NULL AND waiver_source_id IS NOT NULL AND waiver_reason IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_teaching_one_student_active
    ON institution_teaching_enrollments(campaign_id,student_kind,student_id)
    WHERE status IN ('active','retrying');
CREATE UNIQUE INDEX IF NOT EXISTS idx_teaching_one_educator_active
    ON institution_teaching_enrollments(campaign_id,educator_kind,educator_id)
    WHERE status IN ('active','retrying');
CREATE INDEX IF NOT EXISTS idx_teaching_due
    ON institution_teaching_enrollments(campaign_id,status,next_due_world_time,next_retry_world_time,id);

CREATE TABLE IF NOT EXISTS institution_teaching_session_receipts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    enrollment_id TEXT NOT NULL,
    scheduled_world_time TEXT NOT NULL,
    processed_world_time TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('progressed','failed','cancelled')),
    applied_minutes INTEGER NOT NULL DEFAULT 0 CHECK(applied_minutes >= 0),
    failure_code TEXT,
    attempt_number INTEGER NOT NULL DEFAULT 0 CHECK(attempt_number >= 0),
    revision INTEGER NOT NULL,
    result_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,enrollment_id,scheduled_world_time),
    FOREIGN KEY(campaign_id,enrollment_id) REFERENCES institution_teaching_enrollments(campaign_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS institution_teaching_terminal_receipts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    enrollment_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('completed','refunded','cancelled')),
    session_receipt_id TEXT,
    amount REAL NOT NULL CHECK(amount >= 0),
    currency_key TEXT NOT NULL,
    rule_object_id TEXT NOT NULL,
    grant_created INTEGER NOT NULL DEFAULT 0 CHECK(grant_created IN (0,1)),
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    result_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,enrollment_id),
    FOREIGN KEY(campaign_id,enrollment_id) REFERENCES institution_teaching_enrollments(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,session_receipt_id) REFERENCES institution_teaching_session_receipts(campaign_id,id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS institution_teaching_command_receipts (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    command_kind TEXT NOT NULL CHECK(command_kind IN ('start','cancel')),
    enrollment_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,enrollment_id) REFERENCES institution_teaching_enrollments(campaign_id,id) ON DELETE CASCADE
);
"""


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class TrainingKernel:
    """Elapsed teaching adapter; Rules, Politics, and Economy retain authority."""

    def __init__(self, engine: WorldEngine):
        self.e = engine
        self.politics = PoliticsKernel(engine)
        self.economy = EconomyKernel(engine)
        self.rules = RulesKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for char in TRAINING_SCHEMA:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                if statement.strip():
                    db.execute(statement)
                statement = ""
        if statement.strip():
            raise sqlite3.OperationalError("incomplete training schema statement")

    @staticmethod
    def _id(value: Any, field: str) -> str:
        if isinstance(value, bool) or not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        text = value.strip()
        if not _ID_RE.fullmatch(text):
            raise ValueError(f"{field} is invalid")
        return text

    @staticmethod
    def _minutes(value: Any, field: str, *, maximum: int = MAX_REQUIRED_MINUTES) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{field} must be an integer")
        if not 1 <= value <= maximum:
            raise ValueError(f"{field} must be 1..{maximum}")
        return value

    @staticmethod
    def _attempts(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("max_attempts must be an integer")
        if not 1 <= value <= MAX_ATTEMPTS:
            raise ValueError(f"max_attempts must be 1..{MAX_ATTEMPTS}")
        return value

    @staticmethod
    def _price(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("price must be numeric")
        price = float(value)
        if not math.isfinite(price) or price < 0 or price > EconomyKernel.MAX_PRICE:
            raise ValueError(
                "price must be finite, non-negative, and within the economy cap"
            )
        return price

    @staticmethod
    def _participant(value: Any, expected_kind: str, field: str) -> tuple[str, str]:
        if isinstance(value, str):
            return expected_kind, TrainingKernel._id(value, f"{field}_id")
        if not isinstance(value, Mapping):
            raise TypeError(f"{field} must be an actor reference")
        kind = str(value.get("kind") or value.get("type") or "").lower()
        actor_id = value.get("id", value.get("entity_id"))
        if kind != expected_kind:
            raise ValueError(f"{field} must be a {expected_kind}")
        return kind, TrainingKernel._id(actor_id, f"{field}_id")

    @staticmethod
    def _policy(
        policy_id: Any, source_id: Any, reason: Any, *, allow_none: bool = True
    ) -> tuple[str | None, str | None, str | None]:
        supplied = (policy_id is not None, source_id is not None, reason is not None)
        if not any(supplied):
            if allow_none:
                return None, None, None
            raise ValueError("waiver requires policy_id, source_id, and reason")
        if not all(supplied):
            raise ValueError("waiver policy_id, source_id, and reason are all-or-none")
        pid = TrainingKernel._id(policy_id, "waiver_policy_id")
        sid = TrainingKernel._id(source_id, "waiver_source_id")
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or len(reason.strip()) > 500
        ):
            raise ValueError("waiver_reason must be bounded non-empty text")
        return pid, sid, reason.strip()

    @staticmethod
    def _require_campaign_db(db: sqlite3.Connection, campaign_id: str) -> None:
        if not db.execute(
            "SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone():
            raise KeyError(f"unknown campaign: {campaign_id}")

    def _validate_knowledge_fact_db(
        self, db: sqlite3.Connection, campaign_id: str, educator_id: str, fact_id: str
    ) -> None:
        """Accept only an existing guarded transfer or exact public observation."""
        fact = db.execute(
            "SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=? AND status<>'retracted'",
            (campaign_id, fact_id),
        ).fetchone()
        if fact is None:
            raise ValueError("knowledge_fact_id is not an active authored fact")
        transferred = db.execute(
            """SELECT 1 FROM we4_information_transfers
               WHERE campaign_id=? AND fact_id=? AND receiver_key=? LIMIT 1""",
            (campaign_id, fact_id, f"npc:{educator_id}"),
        ).fetchone()
        observed = None
        if fact["source_event_id"] is not None:
            observed = db.execute(
                """SELECT 1 FROM events WHERE campaign_id=? AND id=?
                     AND sensitivity='PUBLIC' AND scope_type='WORLD' LIMIT 1""",
                (campaign_id, fact["source_event_id"]),
            ).fetchone()
        if transferred is None and observed is None:
            raise PermissionError(
                "teaching knowledge requires a guarded transfer or PUBLIC/WORLD observation"
            )

    def _validate_offering_authority_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        offering: Mapping[str, Any],
        *,
        live: bool,
    ) -> tuple[sqlite3.Row, sqlite3.Row]:
        educator = db.execute(
            "SELECT * FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, offering["educator_id"]),
        ).fetchone()
        if educator is None:
            raise KeyError("unknown teaching educator")
        if live and (str(educator["status"]) != "alive" or int(educator["hp"]) <= 0):
            raise ValueError("teaching educator must be alive and capable")
        location = db.execute(
            "SELECT * FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, offering["location_id"]),
        ).fetchone()
        if location is None:
            raise KeyError("unknown teaching location")
        if str(educator["location"]) != str(offering["location_id"]):
            raise ValueError("teaching educator is not at the authorized location")
        if offering.get("provider_faction_id") is not None:
            faction = db.execute(
                "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                (campaign_id, offering["provider_faction_id"]),
            ).fetchone()
            if faction is None:
                raise KeyError("unknown teaching provider faction")
            if str(educator["faction_id"] or "") != str(
                offering["provider_faction_id"]
            ):
                raise ValueError(
                    "educator is not backed by the offering's provider faction"
                )
        obj = db.execute(
            "SELECT * FROM rule_objects WHERE campaign_id=? AND id=?",
            (campaign_id, offering["rule_object_id"]),
        ).fetchone()
        if obj is None:
            raise KeyError("unknown teaching rule object")
        if not db.execute(
            """SELECT 1 FROM rule_actor_objects
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND object_id=?""",
            (campaign_id, offering["educator_id"], offering["rule_object_id"]),
        ).fetchone():
            raise PermissionError(
                "educator does not own the authored teaching rule object"
            )
        fact_id = offering.get("knowledge_fact_id")
        if fact_id:
            self._validate_knowledge_fact_db(
                db, campaign_id, str(offering["educator_id"]), str(fact_id)
            )
        return educator, obj

    def _save_offering_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        offering_id: str,
        *,
        educator_id: str,
        location_id: str,
        rule_object_id: str,
        required_minutes: int,
        session_minutes: int,
        currency_key: str = "gold",
        price: float,
        provider_faction_id: str | None = None,
        knowledge_fact_id: str | None = None,
        waiver_policy_id: str | None = None,
        waiver_source_id: str | None = None,
        waiver_reason: str | None = None,
        active: bool = True,
        metadata: Mapping[str, Any] | None = None,
        when: datetime | str | None = None,
    ) -> dict[str, Any]:
        self._require_campaign_db(db, campaign_id)
        offering_id = self._id(offering_id, "offering_id")
        educator_id = self._id(educator_id, "educator_id")
        location_id = self._id(location_id, "location_id")
        rule_object_id = self._id(rule_object_id, "rule_object_id")
        currency_key = self._id(currency_key, "currency_key")
        provider_faction_id = (
            self._id(provider_faction_id, "provider_faction_id")
            if provider_faction_id is not None
            else None
        )
        knowledge_fact_id = (
            self._id(knowledge_fact_id, "knowledge_fact_id")
            if knowledge_fact_id is not None
            else None
        )
        required_minutes = self._minutes(required_minutes, "required_minutes")
        session_minutes = self._minutes(session_minutes, "session_minutes")
        if session_minutes > required_minutes:
            raise ValueError("session_minutes cannot exceed required_minutes")
        price = self._price(price)
        policy = self._policy(waiver_policy_id, waiver_source_id, waiver_reason)
        if metadata is not None and not isinstance(metadata, Mapping):
            raise TypeError("metadata must be an object")
        metadata_json = self.e._dumps(dict(metadata or {}))
        # Validate against a mapping before persistence so an UPSERT cannot
        # temporarily authorize an invalid educator/object/location tuple.
        material = {
            "educator_id": educator_id,
            "provider_faction_id": provider_faction_id,
            "location_id": location_id,
            "rule_object_id": rule_object_id,
            "knowledge_fact_id": knowledge_fact_id,
        }
        self._validate_offering_authority_db(db, campaign_id, material, live=True)
        now = self.e._now()
        created_at = _utc(when).isoformat() if when is not None else now
        db.execute(
            """INSERT INTO institution_teaching_offerings(
                   campaign_id,id,educator_id,provider_faction_id,location_id,rule_object_id,
                   knowledge_fact_id,required_minutes,session_minutes,currency_key,price,
                   waiver_policy_id,waiver_source_id,waiver_reason,active,metadata_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,id) DO UPDATE SET
                   educator_id=excluded.educator_id,provider_faction_id=excluded.provider_faction_id,
                   location_id=excluded.location_id,rule_object_id=excluded.rule_object_id,
                   knowledge_fact_id=excluded.knowledge_fact_id,required_minutes=excluded.required_minutes,
                   session_minutes=excluded.session_minutes,currency_key=excluded.currency_key,
                   price=excluded.price,waiver_policy_id=excluded.waiver_policy_id,
                   waiver_source_id=excluded.waiver_source_id,waiver_reason=excluded.waiver_reason,
                   active=excluded.active,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
            (
                campaign_id,
                offering_id,
                educator_id,
                provider_faction_id,
                location_id,
                rule_object_id,
                knowledge_fact_id,
                required_minutes,
                session_minutes,
                currency_key,
                price,
                *policy,
                int(bool(active)),
                metadata_json,
                created_at,
                now,
            ),
        )
        return self.get_offering_db(db, campaign_id, offering_id)

    def save_offering(
        self, campaign_id: str, offering_id: str, **kwargs: Any
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        with self.e._write_db() as db:
            return self._save_offering_db(db, campaign_id, offering_id, **kwargs)

    def get_offering_db(
        self, db: sqlite3.Connection, campaign_id: str, offering_id: str
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM institution_teaching_offerings WHERE campaign_id=? AND id=?",
            (campaign_id, offering_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown teaching offering")
        result = dict(row)
        result["active"] = bool(result["active"])
        result["metadata"] = self.e._loads(result.pop("metadata_json"))
        return result

    def get_offering(self, campaign_id: str, offering_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self.get_offering_db(db, campaign_id, offering_id)

    @staticmethod
    def project_offering(offering: Mapping[str, Any]) -> dict[str, Any]:
        """Return the public catalogue view without policy/provenance internals."""
        return {
            "id": str(offering["id"]),
            "educator": {"kind": "npc", "id": str(offering["educator_id"])},
            "provider_faction_id": offering.get("provider_faction_id"),
            "location_id": str(offering["location_id"]),
            "rule_object_id": str(offering["rule_object_id"]),
            "required_minutes": int(offering["required_minutes"]),
            "session_minutes": int(offering["session_minutes"]),
            "currency_key": str(offering["currency_key"]),
            "price": float(offering["price"]),
            "waiver_available": bool(offering.get("waiver_policy_id")),
            "active": bool(offering["active"]),
        }

    def public_offering_educator_db(
        self, db: sqlite3.Connection, campaign_id: str, student_id: str, offering_id: str
    ) -> str:
        """Bind the offering to a visible educator at the student's location."""
        row = db.execute(
            f"""SELECT o.educator_id FROM institution_teaching_offerings o
                 JOIN npcs n ON n.campaign_id=o.campaign_id AND n.id=o.educator_id
                 JOIN characters c ON c.campaign_id=o.campaign_id AND c.id=?
                 WHERE o.campaign_id=? AND o.id=? AND o.active=1
                   AND o.location_id=c.location AND n.location=o.location_id
                   AND n.status='alive' AND n.hp>0
                   AND {public_visibility_sql('n.stats_json')}""",
            (student_id, campaign_id, offering_id),
        ).fetchone()
        if row is None:
            raise KeyError("teaching offering is unavailable")
        return str(row["educator_id"])

    def available_offerings_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        student_id: str,
        *,
        when: datetime | str,
    ) -> list[dict[str, Any]]:
        """List currently actionable public offerings for one explicit student."""
        student_id = self._id(student_id, "student_id")
        boundary = _utc(when)
        student = db.execute(
            "SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, student_id),
        ).fetchone()
        if student is None:
            raise KeyError("unknown teaching student")
        if str(student["status"]) != "alive" or int(student["hp"]) <= 0:
            return []
        if db.execute(
            """SELECT 1 FROM institution_teaching_enrollments
               WHERE campaign_id=? AND student_kind='character' AND student_id=?
                 AND status IN ('active','retrying') LIMIT 1""",
            (campaign_id, student_id),
        ).fetchone():
            return []
        rows = db.execute(
            f"""SELECT o.* FROM institution_teaching_offerings o
               JOIN npcs n ON n.campaign_id=o.campaign_id AND n.id=o.educator_id
               JOIN rule_actor_objects owned
                 ON owned.campaign_id=o.campaign_id AND owned.actor_kind='npc'
                AND owned.actor_id=o.educator_id AND owned.object_id=o.rule_object_id
               LEFT JOIN rule_actor_objects learned
                 ON learned.campaign_id=o.campaign_id AND learned.actor_kind='character'
                AND learned.actor_id=? AND learned.object_id=o.rule_object_id
               WHERE o.campaign_id=? AND o.active=1 AND o.location_id=?
                 AND n.status='alive' AND n.hp>0 AND n.location=o.location_id
                 AND {public_visibility_sql('n.stats_json')}
                 AND (o.price>0 OR o.waiver_policy_id IS NOT NULL)
                 AND learned.object_id IS NULL
               ORDER BY o.id""",
            (student_id, campaign_id, student["location"]),
        ).fetchall()
        from .npc_life import NpcLifeKernel

        life = NpcLifeKernel(self.e)
        result: list[dict[str, Any]] = []
        for row in rows:
            offering = dict(row)
            try:
                self._validate_offering_authority_db(
                    db, campaign_id, offering, live=True
                )
                busy = life._npc_activity_busy_through_db(
                    db, campaign_id, str(offering["educator_id"]), exclude_training=True
                )
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            if busy is not None and _utc(busy) > boundary:
                continue
            if db.execute(
                """SELECT 1 FROM institution_teaching_enrollments
                   WHERE campaign_id=? AND educator_kind='npc' AND educator_id=?
                     AND status IN ('active','retrying') LIMIT 1""",
                (campaign_id, offering["educator_id"]),
            ).fetchone():
                continue
            result.append(self.project_offering(offering))
        return result

    def _decode_enrollment(
        self, row: sqlite3.Row | Mapping[str, Any]
    ) -> dict[str, Any]:
        result = dict(row)
        result["metadata"] = self.e._loads(result.pop("metadata_json"))
        result["student"] = {"kind": result["student_kind"], "id": result["student_id"]}
        result["educator"] = {
            "kind": result["educator_kind"],
            "id": result["educator_id"],
        }
        return result

    @staticmethod
    def project_enrollment(enrollment: Mapping[str, Any]) -> dict[str, Any]:
        """Return action state without escrow IDs, policy sources, or metadata."""
        return {
            "id": str(enrollment["id"]),
            "offering_id": str(enrollment["offering_id"]),
            "student": {"kind": "character", "id": str(enrollment["student_id"])},
            "educator": {"kind": "npc", "id": str(enrollment["educator_id"])},
            "provider_faction_id": enrollment.get("provider_faction_id"),
            "location_id": str(enrollment["location_id"]),
            "rule_object_id": str(enrollment["offering_rule_object_id"]),
            "status": str(enrollment["status"]),
            "required_minutes": int(enrollment["required_minutes"]),
            "completed_minutes": int(enrollment["completed_minutes"]),
            "session_minutes": int(enrollment["session_minutes"]),
            "next_due_world_time": enrollment.get("next_due_world_time"),
            "next_retry_world_time": enrollment.get("next_retry_world_time"),
            "payment_mode": str(enrollment["payment_mode"]),
            "currency_key": str(enrollment["currency_key"]),
            "amount": float(enrollment["amount"]),
            "attempt_count": int(enrollment["attempt_count"]),
            "max_attempts": int(enrollment["max_attempts"]),
            "terminal_receipt_id": enrollment.get("terminal_receipt_id"),
            "created_world_time": str(enrollment["created_world_time"]),
            "updated_world_time": str(enrollment["updated_world_time"]),
            "revision": int(enrollment["revision"]),
            "waiver_authorized": str(enrollment["payment_mode"]) == "waived",
        }

    def get_db(
        self, db: sqlite3.Connection, campaign_id: str, enrollment_id: str
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM institution_teaching_enrollments WHERE campaign_id=? AND id=?",
            (campaign_id, enrollment_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown teaching enrollment")
        return self._decode_enrollment(row)

    def get(self, campaign_id: str, enrollment_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self.get_db(db, campaign_id, enrollment_id)

    def _command_replay_db(
        self, db: sqlite3.Connection, campaign_id: str, command_id: str, digest: str
    ) -> dict[str, Any] | None:
        row = db.execute(
            """SELECT request_digest,result_json FROM institution_teaching_command_receipts
               WHERE campaign_id=? AND command_id=?""",
            (campaign_id, command_id),
        ).fetchone()
        if row is None:
            return None
        if str(row["request_digest"]) != digest:
            raise ValueError("teaching command idempotency conflict")
        result = self.e._loads(row["result_json"])
        result["idempotent_replay"] = True
        return result

    def _write_command_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        command_id: str,
        kind: str,
        enrollment_id: str,
        digest: str,
        result: Mapping[str, Any],
        revision: int,
        when: datetime,
    ) -> None:
        db.execute(
            """INSERT INTO institution_teaching_command_receipts(
                   campaign_id,command_id,command_kind,enrollment_id,request_digest,result_json,
                   revision,world_time,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                command_id,
                kind,
                enrollment_id,
                digest,
                self.e._dumps(dict(result)),
                int(revision),
                when.isoformat(),
                self.e._now(),
            ),
        )

    def _payment_mode(
        self, offering: Mapping[str, Any], payment: Any, waiver: Any
    ) -> tuple[str, str | None, str | None, str | None]:
        waiver_requested = bool(waiver)
        if isinstance(payment, Mapping):
            if payment.get("mode") == "waived":
                waiver_requested = True
            supplied_currency = payment.get("currency_key")
            if supplied_currency is not None and str(supplied_currency) != str(
                offering["currency_key"]
            ):
                raise ValueError("payment currency does not match the offering")
            supplied_amount = payment.get("amount")
            if supplied_amount is not None and self._price(supplied_amount) != float(
                offering["price"]
            ):
                raise ValueError("payment amount does not match the offering")
        elif payment not in (None, True, "paid", "waived"):
            raise ValueError("payment must be an exact paid/waived selection")
        elif payment == "waived":
            waiver_requested = True
        if waiver_requested:
            if payment in (True, "paid") or (
                isinstance(payment, Mapping) and payment.get("mode", "paid") == "paid"
            ):
                raise ValueError("payment and waiver are mutually exclusive")
            policy = self._policy(
                offering.get("waiver_policy_id"),
                offering.get("waiver_source_id"),
                offering.get("waiver_reason"),
                allow_none=False,
            )
            if isinstance(waiver, Mapping):
                supplied = self._policy(
                    waiver.get("policy_id", waiver.get("waiver_policy_id")),
                    waiver.get("source_id", waiver.get("waiver_source_id")),
                    waiver.get("reason", waiver.get("waiver_reason")),
                    allow_none=False,
                )
                if supplied != policy:
                    raise ValueError(
                        "waiver does not match the authored offering policy"
                    )
            return "waived", *policy
        if float(offering["price"]) <= 0:
            raise ValueError(
                "zero price is not a waiver; an explicit authored waiver is required"
            )
        return "paid", None, None, None

    def start_teaching_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        *,
        student: Any,
        educator: Any,
        offering_id: str,
        payment: Any = None,
        waiver: Any = None,
        revision: int,
        when: datetime | str,
        emit: Callable[..., Any] | None = None,
        enrollment_id: str | None = None,
        command_id: str | None = None,
        max_attempts: int = 3,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._require_campaign_db(db, campaign_id)
        student_kind, student_id = self._participant(student, "character", "student")
        educator_kind, educator_id = self._participant(educator, "npc", "educator")
        offering_id = self._id(offering_id, "offering_id")
        max_attempts = self._attempts(max_attempts)
        when_dt = _utc(when)
        if metadata is not None and not isinstance(metadata, Mapping):
            raise TypeError("metadata must be an object")
        offering_row = db.execute(
            """SELECT * FROM institution_teaching_offerings
               WHERE campaign_id=? AND id=? AND active=1""",
            (campaign_id, offering_id),
        ).fetchone()
        if offering_row is None:
            raise KeyError("unknown or inactive teaching offering")
        offering = dict(offering_row)
        if str(offering["educator_id"]) != educator_id:
            raise ValueError("educator does not match the teaching offering")
        mode, waiver_policy_id, waiver_source_id, waiver_reason = self._payment_mode(
            offering, payment, waiver
        )
        request = {
            "student": [student_kind, student_id],
            "educator": [educator_kind, educator_id],
            "offering_id": offering_id,
            "payment_mode": mode,
            "max_attempts": max_attempts,
            "metadata": dict(metadata or {}),
        }
        request_digest = _digest(request)
        enrollment_id = self._id(
            enrollment_id
            or ("teach_" + _digest([campaign_id, request, when_dt.isoformat()])[:32]),
            "enrollment_id",
        )
        command_id = self._id(command_id or ("start:" + enrollment_id), "command_id")
        replay = self._command_replay_db(db, campaign_id, command_id, request_digest)
        if replay is not None:
            return replay
        if db.execute(
            "SELECT 1 FROM institution_teaching_enrollments WHERE campaign_id=? AND id=?",
            (campaign_id, enrollment_id),
        ).fetchone():
            raise ValueError("enrollment_id already exists")
        student_row = db.execute(
            "SELECT * FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, student_id),
        ).fetchone()
        if (
            student_row is None
            or str(student_row["status"]) != "alive"
            or int(student_row["hp"]) <= 0
        ):
            raise ValueError("teaching student must be an alive, capable character")
        self._validate_offering_authority_db(db, campaign_id, offering, live=True)
        if str(student_row["location"]) != str(offering["location_id"]):
            raise ValueError(
                "student and educator must share the authorized teaching location"
            )
        if db.execute(
            """SELECT 1 FROM rule_actor_objects
               WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND object_id=?""",
            (campaign_id, student_id, offering["rule_object_id"]),
        ).fetchone():
            raise ValueError("student already owns the teaching outcome")
        if db.execute(
            """SELECT 1 FROM institution_teaching_enrollments
               WHERE campaign_id=? AND status IN ('active','retrying')
                 AND ((student_kind='character' AND student_id=?)
                   OR (educator_kind='npc' AND educator_id=?)) LIMIT 1""",
            (campaign_id, student_id, educator_id),
        ).fetchone():
            raise ValueError("student or educator already has active teaching")
        from .npc_life import NpcLifeKernel

        busy = NpcLifeKernel(self.e)._npc_activity_busy_through_db(
            db, campaign_id, educator_id, exclude_training=True
        )
        if busy is not None and _utc(busy) > when_dt:
            raise ValueError(
                "teaching educator is occupied by another time-bearing activity"
            )
        amount = float(offering["price"])
        commitment_id = None
        if mode == "paid":
            commitment_id = (
                "itc_" + _digest([campaign_id, enrollment_id, "payment"])[:32]
            )
            self.politics.reserve_db(
                db,
                campaign_id,
                commitment_id,
                actor_kind="character",
                actor_id=student_id,
                resource_kind="currency",
                resource_key=str(offering["currency_key"]),
                amount=amount,
                purpose_kind="institution_teaching",
                purpose_id=enrollment_id,
                revision=int(revision),
                when=when_dt,
                metadata={"enrollment_id": enrollment_id, "offering_id": offering_id},
            )
        next_due = when_dt + timedelta(minutes=int(offering["session_minutes"]))
        db.execute(
            """INSERT INTO institution_teaching_enrollments(
                   campaign_id,id,offering_id,student_kind,student_id,educator_kind,educator_id,
                   provider_faction_id,location_id,offering_rule_object_id,status,required_minutes,
                   completed_minutes,session_minutes,next_due_world_time,next_retry_world_time,
                   payment_mode,commitment_id,currency_key,amount,waiver_policy_id,waiver_source_id,
                   waiver_reason,attempt_count,max_attempts,terminal_receipt_id,created_world_time,
                   updated_world_time,revision,metadata_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,'active',?,?,?, ?,NULL,?,?,?,?,?,?,?,0,?,NULL,?,?,?,?)""",
            (
                campaign_id,
                enrollment_id,
                offering_id,
                student_kind,
                student_id,
                educator_kind,
                educator_id,
                offering["provider_faction_id"],
                offering["location_id"],
                offering["rule_object_id"],
                int(offering["required_minutes"]),
                0,
                int(offering["session_minutes"]),
                next_due.isoformat(),
                mode,
                commitment_id,
                offering["currency_key"],
                amount,
                waiver_policy_id,
                waiver_source_id,
                waiver_reason,
                max_attempts,
                when_dt.isoformat(),
                when_dt.isoformat(),
                int(revision),
                self.e._dumps(dict(metadata or {})),
            ),
        )
        result = {**self.get_db(db, campaign_id, enrollment_id), "created": True}
        self._write_command_db(
            db,
            campaign_id,
            command_id,
            "start",
            enrollment_id,
            request_digest,
            result,
            int(revision),
            when_dt,
        )
        self._emit(
            db,
            campaign_id,
            int(revision),
            when_dt,
            emit,
            "institution_teaching_started",
            f"Teaching enrollment started: {enrollment_id}",
            {
                "enrollment_id": enrollment_id,
                "offering_id": offering_id,
                "student_id": student_id,
                "educator_id": educator_id,
                "payment_mode": mode,
            },
            actor_id=student_id,
            region=str(offering["location_id"]),
        )
        return result

    def _validate_commitment_db(
        self, db: sqlite3.Connection, campaign_id: str, enrollment: Mapping[str, Any]
    ) -> dict[str, Any]:
        commitment = self.politics.get_commitment_db(
            db, campaign_id, str(enrollment["commitment_id"])
        )
        expected = {
            "actor_kind": "character",
            "actor_id": str(enrollment["student_id"]),
            "resource_kind": "currency",
            "resource_key": str(enrollment["currency_key"]),
            "purpose_kind": "institution_teaching",
            "purpose_id": str(enrollment["id"]),
        }
        if any(str(commitment.get(key)) != value for key, value in expected.items()):
            raise ValueError("teaching commitment does not match its enrollment")
        if not bool(dict(commitment.get("metadata") or {}).get("escrowed")):
            raise ValueError("teaching commitment is not escrowed")
        if abs(float(commitment["amount"]) - float(enrollment["amount"])) > 1e-9:
            raise ValueError("teaching commitment amount does not match its enrollment")
        return commitment

    def _live_session_failure_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        enrollment: Mapping[str, Any],
        boundary: datetime,
    ) -> tuple[str, bool] | None:
        student = db.execute(
            "SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, enrollment["student_id"]),
        ).fetchone()
        educator = db.execute(
            "SELECT status,hp,location,faction_id FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, enrollment["educator_id"]),
        ).fetchone()
        if student is None or educator is None:
            return "participant_missing", True
        if str(student["status"]) == "dead":
            return "student_dead", True
        if str(educator["status"]) == "dead":
            return "educator_dead", True
        if str(student["status"]) != "alive" or int(student["hp"]) <= 0:
            return "student_incapacitated", False
        if str(educator["status"]) != "alive" or int(educator["hp"]) <= 0:
            return "educator_incapacitated", False
        if str(student["location"]) != str(enrollment["location_id"]):
            return "student_not_present", False
        if str(educator["location"]) != str(enrollment["location_id"]):
            return "educator_not_present", False
        offering_row = db.execute(
            "SELECT * FROM institution_teaching_offerings WHERE campaign_id=? AND id=? AND active=1",
            (campaign_id, enrollment["offering_id"]),
        ).fetchone()
        if offering_row is None:
            return "offering_inactive", False
        offering = dict(offering_row)
        frozen = (
            str(offering["educator_id"]) == str(enrollment["educator_id"])
            and str(offering["location_id"]) == str(enrollment["location_id"])
            and str(offering["rule_object_id"])
            == str(enrollment["offering_rule_object_id"])
            and str(offering["provider_faction_id"] or "")
            == str(enrollment["provider_faction_id"] or "")
            and int(offering["required_minutes"]) == int(enrollment["required_minutes"])
            and int(offering["session_minutes"]) == int(enrollment["session_minutes"])
            and str(offering["currency_key"]) == str(enrollment["currency_key"])
            and abs(float(offering["price"]) - float(enrollment["amount"])) <= 1e-9
        )
        if not frozen:
            return "offering_changed", False
        try:
            self._validate_offering_authority_db(db, campaign_id, offering, live=True)
        except (KeyError, PermissionError, TypeError, ValueError):
            return "offering_unauthorized", False
        from .npc_life import NpcLifeKernel

        busy = NpcLifeKernel(self.e)._npc_activity_busy_through_db(
            db, campaign_id, str(enrollment["educator_id"]), exclude_training=True
        )
        if busy is not None and _utc(busy) > boundary:
            return "educator_occupied", False
        if str(enrollment["payment_mode"]) == "paid":
            try:
                commitment = self._validate_commitment_db(db, campaign_id, enrollment)
            except (KeyError, TypeError, ValueError):
                return "funding_invalid", False
            remaining = (
                float(commitment["amount"])
                - float(commitment["consumed"])
                - float(commitment["released"])
            )
            if str(commitment["status"]) != "reserved" or remaining + 1e-9 < float(
                enrollment["amount"]
            ):
                return "funding_unavailable", False
        else:
            try:
                current = self._policy(
                    enrollment["waiver_policy_id"],
                    enrollment["waiver_source_id"],
                    enrollment["waiver_reason"],
                    allow_none=False,
                )
                authored = self._policy(
                    offering["waiver_policy_id"],
                    offering["waiver_source_id"],
                    offering["waiver_reason"],
                    allow_none=False,
                )
            except (TypeError, ValueError):
                return "waiver_invalid", False
            if current != authored or enrollment["commitment_id"] is not None:
                return "waiver_invalid", False
        return None

    def _session_receipt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        enrollment_id: str,
        scheduled: datetime,
        processed: datetime,
        status: str,
        applied: int,
        failure_code: str | None,
        attempt_number: int,
        revision: int,
    ) -> str:
        receipt_id = (
            "its_" + _digest([campaign_id, enrollment_id, scheduled.isoformat()])[:32]
        )
        material = {
            "enrollment_id": enrollment_id,
            "scheduled_world_time": scheduled.isoformat(),
            "processed_world_time": processed.isoformat(),
            "status": status,
            "applied_minutes": applied,
            "failure_code": failure_code,
            "attempt_number": attempt_number,
        }
        db.execute(
            """INSERT INTO institution_teaching_session_receipts(
                   campaign_id,id,enrollment_id,scheduled_world_time,processed_world_time,status,
                   applied_minutes,failure_code,attempt_number,revision,result_digest,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                receipt_id,
                enrollment_id,
                scheduled.isoformat(),
                processed.isoformat(),
                status,
                int(applied),
                failure_code,
                int(attempt_number),
                int(revision),
                _digest(material),
                self.e._now(),
            ),
        )
        return receipt_id

    def _terminal_cancel_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        enrollment: Mapping[str, Any],
        *,
        status: str,
        session_receipt_id: str | None,
        revision: int,
        when: datetime,
    ) -> tuple[str, bool]:
        prior = db.execute(
            "SELECT * FROM institution_teaching_terminal_receipts WHERE campaign_id=? AND enrollment_id=?",
            (campaign_id, enrollment["id"]),
        ).fetchone()
        if prior is not None:
            return str(prior["id"]), False
        refunded = False
        kind = "cancelled"
        if str(enrollment["payment_mode"]) == "paid":
            commitment = self._validate_commitment_db(db, campaign_id, enrollment)
            if str(commitment["status"]) == "reserved":
                self.politics.release_commitment_db(
                    db,
                    campaign_id,
                    str(enrollment["commitment_id"]),
                    float(enrollment["amount"]),
                )
                refunded = True
            elif not (
                str(commitment["status"]) == "released"
                and float(commitment["released"]) + 1e-9 >= float(enrollment["amount"])
            ):
                raise ValueError("paid teaching escrow cannot be safely refunded")
            kind = "refunded"
        receipt_id = "itt_" + _digest([campaign_id, enrollment["id"], kind])[:32]
        material = {
            "enrollment_id": enrollment["id"],
            "kind": kind,
            "amount": float(enrollment["amount"]),
            "status": status,
        }
        db.execute(
            """INSERT INTO institution_teaching_terminal_receipts(
                   campaign_id,id,enrollment_id,kind,session_receipt_id,amount,currency_key,
                   rule_object_id,grant_created,revision,world_time,result_digest,created_at)
               VALUES(?,?,?,?,?,?,?,?,0,?,?,?,?)""",
            (
                campaign_id,
                receipt_id,
                enrollment["id"],
                kind,
                session_receipt_id,
                float(enrollment["amount"]),
                enrollment["currency_key"],
                enrollment["offering_rule_object_id"],
                int(revision),
                when.isoformat(),
                _digest(material),
                self.e._now(),
            ),
        )
        db.execute(
            """UPDATE institution_teaching_enrollments SET status=?,next_due_world_time=NULL,
                   next_retry_world_time=NULL,terminal_receipt_id=?,updated_world_time=?,revision=?
               WHERE campaign_id=? AND id=?""",
            (
                status,
                receipt_id,
                when.isoformat(),
                int(revision),
                campaign_id,
                enrollment["id"],
            ),
        )
        return receipt_id, refunded

    def _complete_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        enrollment: Mapping[str, Any],
        *,
        session_receipt_id: str,
        revision: int,
        when: datetime,
    ) -> tuple[str, bool, bool]:
        if db.execute(
            "SELECT 1 FROM institution_teaching_terminal_receipts WHERE campaign_id=? AND enrollment_id=?",
            (campaign_id, enrollment["id"]),
        ).fetchone():
            raise ValueError("teaching enrollment already has a terminal receipt")
        receipt_id = "itt_" + _digest([campaign_id, enrollment["id"], "completed"])[:32]
        # The unique terminal receipt is inserted before all external-authority
        # mutations.  The surrounding SAVEPOINT makes any later failure roll
        # back the receipt, released escrow, transfer, and Rules grant together.
        material = {
            "enrollment_id": enrollment["id"],
            "kind": "completed",
            "amount": float(enrollment["amount"]),
            "rule_object_id": enrollment["offering_rule_object_id"],
        }
        db.execute(
            """INSERT INTO institution_teaching_terminal_receipts(
                   campaign_id,id,enrollment_id,kind,session_receipt_id,amount,currency_key,
                   rule_object_id,grant_created,revision,world_time,result_digest,created_at)
               VALUES(?,?,?,'completed',?,?,?,?,0,?,?,?,?)""",
            (
                campaign_id,
                receipt_id,
                enrollment["id"],
                session_receipt_id,
                float(enrollment["amount"]),
                enrollment["currency_key"],
                enrollment["offering_rule_object_id"],
                int(revision),
                when.isoformat(),
                _digest(material),
                self.e._now(),
            ),
        )
        paid = False
        if str(enrollment["payment_mode"]) == "paid":
            commitment = self._validate_commitment_db(db, campaign_id, enrollment)
            remaining = (
                float(commitment["amount"])
                - float(commitment["consumed"])
                - float(commitment["released"])
            )
            if str(commitment["status"]) != "reserved" or remaining + 1e-9 < float(
                enrollment["amount"]
            ):
                raise ValueError("teaching funding is not reserved")
            self.politics.release_commitment_db(
                db,
                campaign_id,
                str(enrollment["commitment_id"]),
                float(enrollment["amount"]),
            )
            self.economy._transfer_balance_db(
                db,
                campaign_id,
                "character",
                str(enrollment["student_id"]),
                "npc",
                str(enrollment["educator_id"]),
                str(enrollment["currency_key"]),
                float(enrollment["amount"]),
            )
            paid = True
        grant = self.rules.grant_object_db(
            db,
            campaign_id,
            "character",
            str(enrollment["student_id"]),
            str(enrollment["offering_rule_object_id"]),
            source="institution_teaching",
            metadata={
                "enrollment_id": enrollment["id"],
                "offering_id": enrollment["offering_id"],
            },
            revision=int(revision),
            when=when,
            preserve_existing=True,
        )
        db.execute(
            "UPDATE institution_teaching_terminal_receipts SET grant_created=? WHERE campaign_id=? AND id=?",
            (int(bool(grant.get("created"))), campaign_id, receipt_id),
        )
        db.execute(
            """UPDATE institution_teaching_enrollments SET status='completed',
                   completed_minutes=required_minutes,next_due_world_time=NULL,next_retry_world_time=NULL,
                   terminal_receipt_id=?,updated_world_time=?,revision=? WHERE campaign_id=? AND id=?""",
            (
                receipt_id,
                when.isoformat(),
                int(revision),
                campaign_id,
                enrollment["id"],
            ),
        )
        return receipt_id, paid, bool(grant.get("created"))

    def cancel_teaching_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        enrollment_id: str,
        *,
        reason: str,
        revision: int,
        when: datetime | str,
        emit: Callable[..., Any] | None = None,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        enrollment_id = self._id(enrollment_id, "enrollment_id")
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or len(reason.strip()) > 500
        ):
            raise ValueError("cancellation reason must be bounded non-empty text")
        when_dt = _utc(when)
        command_id = self._id(command_id or ("cancel:" + enrollment_id), "command_id")
        request_digest = _digest(
            {"enrollment_id": enrollment_id, "reason": reason.strip()}
        )
        replay = self._command_replay_db(db, campaign_id, command_id, request_digest)
        if replay is not None:
            return replay
        enrollment = self.get_db(db, campaign_id, enrollment_id)
        if enrollment["status"] == "completed":
            raise ValueError("completed teaching cannot be cancelled")
        if enrollment["status"] in {"cancelled", "blocked"}:
            result = {**enrollment, "cancelled": False}
        else:
            receipt_id, refunded = self._terminal_cancel_db(
                db,
                campaign_id,
                enrollment,
                status="cancelled",
                session_receipt_id=None,
                revision=int(revision),
                when=when_dt,
            )
            result = {
                **self.get_db(db, campaign_id, enrollment_id),
                "cancelled": True,
                "refunded": refunded,
                "terminal_receipt_id": receipt_id,
            }
            self._emit(
                db,
                campaign_id,
                int(revision),
                when_dt,
                emit,
                "institution_teaching_cancelled",
                f"Teaching enrollment cancelled: {enrollment_id}",
                {
                    "enrollment_id": enrollment_id,
                    "reason": reason.strip(),
                    "refunded": refunded,
                },
                actor_id=str(enrollment["student_id"]),
                region=str(enrollment["location_id"]),
            )
        self._write_command_db(
            db,
            campaign_id,
            command_id,
            "cancel",
            enrollment_id,
            request_digest,
            result,
            int(revision),
            when_dt,
        )
        return result

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        return (
            db.execute(
                """SELECT 1 FROM institution_teaching_enrollments
               WHERE campaign_id=? AND status IN ('active','retrying') LIMIT 1""",
                (campaign_id,),
            ).fetchone()
            is not None
        )

    def due_boundaries_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: datetime | str,
        end: datetime | str,
    ) -> list[datetime]:
        start_dt, end_dt = _utc(start), _utc(end)
        if end_dt <= start_dt:
            return []
        rows = db.execute(
            """SELECT DISTINCT CASE WHEN status='retrying' THEN next_retry_world_time
                                      ELSE next_due_world_time END AS due
               FROM institution_teaching_enrollments
               WHERE campaign_id=? AND status IN ('active','retrying')
                 AND CASE WHEN status='retrying' THEN next_retry_world_time
                          ELSE next_due_world_time END > ?
                 AND CASE WHEN status='retrying' THEN next_retry_world_time
                          ELSE next_due_world_time END <= ?
               ORDER BY due""",
            (campaign_id, start_dt.isoformat(), end_dt.isoformat()),
        ).fetchall()
        return [_utc(str(row["due"])) for row in rows if row["due"] is not None]

    def _training_busy_through_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str
    ) -> str | None:
        row = db.execute(
            """SELECT MAX(CASE WHEN status='retrying' THEN next_retry_world_time
                                ELSE next_due_world_time END) AS busy
               FROM institution_teaching_enrollments
               WHERE campaign_id=? AND educator_kind='npc' AND educator_id=?
                 AND status IN ('active','retrying')""",
            (campaign_id, npc_id),
        ).fetchone()
        return str(row["busy"]) if row and row["busy"] is not None else None

    def _student_training_busy_through_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> str | None:
        """Return the current enrolled interval boundary for a character student."""
        if actor_kind != "character":
            return None
        row = db.execute(
            """SELECT MAX(CASE WHEN status='retrying' THEN next_retry_world_time
                                ELSE next_due_world_time END) AS busy
               FROM institution_teaching_enrollments
               WHERE campaign_id=? AND student_kind='character' AND student_id=?
                 AND status IN ('active','retrying')""",
            (campaign_id, actor_id),
        ).fetchone()
        return str(row["busy"]) if row and row["busy"] is not None else None

    def _actor_training_busy_through_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> str | None:
        if actor_kind == "character":
            return self._student_training_busy_through_db(
                db, campaign_id, actor_kind, actor_id
            )
        if actor_kind == "npc":
            return self._training_busy_through_db(db, campaign_id, actor_id)
        return None

    def _next_due_state_db(
        self, db: sqlite3.Connection, campaign_id: str, boundary: datetime
    ) -> tuple[int, str | None]:
        row = db.execute(
            """SELECT
                 SUM(CASE WHEN (CASE WHEN status='retrying' THEN next_retry_world_time
                                     ELSE next_due_world_time END) <= ? THEN 1 ELSE 0 END) AS remaining,
                 MIN(CASE WHEN status='retrying' THEN next_retry_world_time
                          ELSE next_due_world_time END) AS next_due
               FROM institution_teaching_enrollments
               WHERE campaign_id=? AND status IN ('active','retrying')""",
            (boundary.isoformat(), campaign_id),
        ).fetchone()
        return int(row["remaining"] or 0), (
            str(row["next_due"]) if row["next_due"] is not None else None
        )

    def step_sessions_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: datetime | str,
        *,
        emit: Callable[..., Any] | None = None,
        limit: int = MAX_SESSIONS_PER_STEP,
    ) -> dict[str, Any]:
        boundary = _utc(when)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= MAX_SESSIONS_PER_STEP
        ):
            raise ValueError(f"limit must be 1..{MAX_SESSIONS_PER_STEP}")
        tally: dict[str, Any] = {
            "attempted": 0,
            "progressed": 0,
            "progress_minutes": 0,
            "completed": 0,
            "failed": 0,
            "blocked": 0,
            "cancelled": 0,
            "refunded": 0,
            "payments": 0,
            "grants": 0,
            "replayed": 0,
            "remaining_due": 0,
            "next_due_world_time": None,
        }
        rows = db.execute(
            """SELECT *,CASE WHEN status='retrying' THEN next_retry_world_time
                              ELSE next_due_world_time END AS scheduled
               FROM institution_teaching_enrollments
               WHERE campaign_id=? AND status IN ('active','retrying')
                 AND CASE WHEN status='retrying' THEN next_retry_world_time
                          ELSE next_due_world_time END <= ?
               ORDER BY scheduled,id LIMIT ?""",
            (campaign_id, boundary.isoformat(), limit),
        ).fetchall()
        for raw in rows:
            enrollment = dict(raw)
            scheduled = _utc(str(enrollment.pop("scheduled")))
            tally["attempted"] += 1
            prior = db.execute(
                """SELECT 1 FROM institution_teaching_session_receipts
                   WHERE campaign_id=? AND enrollment_id=? AND scheduled_world_time=?""",
                (campaign_id, enrollment["id"], scheduled.isoformat()),
            ).fetchone()
            if prior is not None:
                # This should only be reachable after a caller replayed a stale
                # snapshot. Move no state and surface the invariant explicitly.
                tally["replayed"] += 1
                continue
            failure = self._live_session_failure_db(
                db, campaign_id, enrollment, scheduled
            )
            if failure is None:
                db.execute("SAVEPOINT institution_teaching_session")
                try:
                    applied = min(
                        int(enrollment["session_minutes"]),
                        int(enrollment["required_minutes"])
                        - int(enrollment["completed_minutes"]),
                    )
                    receipt_id = self._session_receipt_db(
                        db,
                        campaign_id,
                        str(enrollment["id"]),
                        scheduled,
                        boundary,
                        "progressed",
                        applied,
                        None,
                        int(enrollment["attempt_count"]),
                        int(revision),
                    )
                    completed = int(enrollment["completed_minutes"]) + applied
                    db.execute(
                        """UPDATE institution_teaching_enrollments SET completed_minutes=?,status='active',
                               next_due_world_time=?,next_retry_world_time=NULL,
                               updated_world_time=?,revision=? WHERE campaign_id=? AND id=?""",
                        (
                            completed,
                            (
                                scheduled
                                + timedelta(minutes=int(enrollment["session_minutes"]))
                            ).isoformat(),
                            boundary.isoformat(),
                            int(revision),
                            campaign_id,
                            enrollment["id"],
                        ),
                    )
                    paid = granted = False
                    terminal_id = None
                    if completed == int(enrollment["required_minutes"]):
                        terminal_id, paid, granted = self._complete_db(
                            db,
                            campaign_id,
                            {**enrollment, "completed_minutes": completed},
                            session_receipt_id=receipt_id,
                            revision=int(revision),
                            when=boundary,
                        )
                    db.execute("RELEASE SAVEPOINT institution_teaching_session")
                except (
                    KeyError,
                    PermissionError,
                    RuntimeError,
                    TypeError,
                    ValueError,
                    sqlite3.DatabaseError,
                ) as exc:
                    db.execute("ROLLBACK TO SAVEPOINT institution_teaching_session")
                    db.execute("RELEASE SAVEPOINT institution_teaching_session")
                    failure = (f"settlement_failed:{type(exc).__name__}", False)
                else:
                    tally["progressed"] += 1
                    tally["progress_minutes"] += applied
                    tally["completed"] += int(terminal_id is not None)
                    tally["payments"] += int(paid)
                    tally["grants"] += int(granted)
                    self._emit(
                        db,
                        campaign_id,
                        int(revision),
                        boundary,
                        emit,
                        "institution_teaching_completed"
                        if terminal_id
                        else "institution_teaching_session",
                        (
                            f"Teaching completed: {enrollment['id']}"
                            if terminal_id
                            else f"Teaching session progressed: {enrollment['id']}"
                        ),
                        {
                            "enrollment_id": enrollment["id"],
                            "session_receipt_id": receipt_id,
                            "applied_minutes": applied,
                            "completed_minutes": completed,
                            "terminal_receipt_id": terminal_id,
                        },
                        actor_id=str(enrollment["student_id"]),
                        region=str(enrollment["location_id"]),
                    )
                    continue
            code, permanent = failure
            attempt = int(enrollment["attempt_count"]) + 1
            failure_receipt = self._session_receipt_db(
                db,
                campaign_id,
                str(enrollment["id"]),
                scheduled,
                boundary,
                "cancelled" if permanent else "failed",
                0,
                code,
                attempt,
                int(revision),
            )
            tally["failed"] += 1
            terminal = permanent or attempt >= int(enrollment["max_attempts"])
            if terminal:
                terminal_status = "cancelled" if permanent else "blocked"
                terminal_id, refunded = self._terminal_cancel_db(
                    db,
                    campaign_id,
                    {**enrollment, "attempt_count": attempt},
                    status=terminal_status,
                    session_receipt_id=failure_receipt,
                    revision=int(revision),
                    when=boundary,
                )
                db.execute(
                    "UPDATE institution_teaching_enrollments SET attempt_count=? WHERE campaign_id=? AND id=?",
                    (attempt, campaign_id, enrollment["id"]),
                )
                tally[terminal_status] += 1
                tally["refunded"] += int(refunded)
                self._emit(
                    db,
                    campaign_id,
                    int(revision),
                    boundary,
                    emit,
                    "institution_teaching_cancelled"
                    if permanent
                    else "institution_teaching_blocked",
                    f"Teaching stopped: {enrollment['id']}",
                    {
                        "enrollment_id": enrollment["id"],
                        "failure_code": code,
                        "attempt_count": attempt,
                        "terminal_receipt_id": terminal_id,
                        "refunded": refunded,
                    },
                    actor_id=str(enrollment["student_id"]),
                    region=str(enrollment["location_id"]),
                )
            else:
                retry = boundary + timedelta(minutes=int(enrollment["session_minutes"]))
                db.execute(
                    """UPDATE institution_teaching_enrollments SET status='retrying',attempt_count=?,
                           next_due_world_time=NULL,next_retry_world_time=?,updated_world_time=?,revision=?
                       WHERE campaign_id=? AND id=?""",
                    (
                        attempt,
                        retry.isoformat(),
                        boundary.isoformat(),
                        int(revision),
                        campaign_id,
                        enrollment["id"],
                    ),
                )
        remaining, next_due = self._next_due_state_db(db, campaign_id, boundary)
        tally["remaining_due"] = remaining
        tally["next_due_world_time"] = next_due
        return tally

    def _emit(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: datetime,
        emit: Callable[..., Any] | None,
        event_type: str,
        summary: str,
        payload: dict[str, Any],
        *,
        actor_id: str | None,
        region: str | None,
    ) -> int:
        if emit:
            value = emit(
                event_type,
                summary,
                payload,
                region,
                when,
                sensitivity="PUBLIC",
                scope_type="WORLD",
            )
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        return self.e._insert_event(
            db,
            campaign_id,
            revision,
            event_type,
            summary,
            actor_id=actor_id,
            region=region,
            payload=payload,
            world_time_override=when.isoformat(),
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )
