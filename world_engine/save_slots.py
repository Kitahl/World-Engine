from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .engine import WorldEngine


SAVE_SLOT_SCHEMA_STAGE = 25
SAVE_SLOT_CONTRACT_VERSION = "WESAVE-1.0"
MAX_SLOT_LIST = 100
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


SAVE_SLOT_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS save_slots (
    slot_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    active_character_id TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active','archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_played_at TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_save_slots_status_recent
    ON save_slots(status,last_played_at DESC,updated_at DESC,slot_id);

CREATE TABLE IF NOT EXISTS save_slot_selection (
    singleton_id INTEGER PRIMARY KEY CHECK(singleton_id=1),
    active_slot_id TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(active_slot_id) REFERENCES save_slots(slot_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS save_slot_create_requests (
    idempotency_key TEXT PRIMARY KEY,
    request_digest TEXT NOT NULL,
    slot_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(slot_id) REFERENCES save_slots(slot_id) ON DELETE CASCADE
);
'''


def install_save_slot_schema_db(db: sqlite3.Connection) -> None:
    """Install the additive save-slot schema inside the caller's transaction."""

    statement = ""
    for char in SAVE_SLOT_SCHEMA:
        statement += char
        if char == ";" and sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ""
    if statement.strip():
        if not sqlite3.complete_statement(statement):
            raise sqlite3.OperationalError("incomplete save-slot schema statement")
        db.execute(statement)


class SaveSlotIdempotencyConflict(ValueError):
    code = "SAVE_SLOT_IDEMPOTENCY_CONFLICT"

    def __init__(self) -> None:
        super().__init__(
            "SAVE_SLOT_IDEMPOTENCY_CONFLICT: idempotency key was already used "
            "for a different new-game request"
        )


class SaveSlotKernel:
    """User-facing lifecycle for isolated campaign timelines.

    A slot is intentionally small metadata around an authoritative campaign. It
    does not duplicate world state, expose event history, or weaken campaign
    foreign-key isolation. All state-changing operations use one immediate
    transaction, including campaign creation and default-domain seeding.
    """

    def __init__(self, engine: WorldEngine):
        self.engine = engine

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def normalize_slug(value: str, *, fallback: str = "new_game") -> str:
        """Return a stable, server-owned ID stem from an ordinary display name."""

        raw = unicodedata.normalize("NFKD", str(value or ""))
        ascii_value = raw.encode("ascii", "ignore").decode("ascii").lower()
        slug = re.sub(r"[^a-z0-9]+", "_", ascii_value).strip("_")
        fallback_slug = re.sub(r"[^a-z0-9]+", "_", fallback.lower()).strip("_")
        return (slug or fallback_slug or "new_game")[:72].rstrip("_")

    @staticmethod
    def _clean_display_name(value: str) -> str:
        cleaned = " ".join(str(value or "").split()).strip()
        if not cleaned:
            raise ValueError("display_name must not be empty")
        return cleaned[:200]

    @staticmethod
    def _clean_slot_id(value: str) -> str:
        value = str(value).strip()
        if not _ID_RE.fullmatch(value):
            raise ValueError(
                "IDs must be 1-100 characters using letters, digits, _, ., :, or -"
            )
        return value

    @staticmethod
    def _character_summary(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": str(row["id"]),
            "name": str(row["name"])[:200],
            "level": int(row["level"]),
            "status": str(row["status"]),
            "location": str(row["location"])[:200],
        }

    @classmethod
    def _summary_db(cls, db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        character = None
        if row["active_character_id"]:
            character = db.execute(
                """SELECT id,name,level,status,location FROM characters
                   WHERE campaign_id=? AND id=?""",
                (row["campaign_id"], row["active_character_id"]),
            ).fetchone()
        character_count = int(
            db.execute(
                "SELECT COUNT(*) FROM characters WHERE campaign_id=?",
                (row["campaign_id"],),
            ).fetchone()[0]
        )
        return {
            "slot_version": SAVE_SLOT_CONTRACT_VERSION,
            "slot_id": str(row["slot_id"]),
            "campaign_id": str(row["campaign_id"]),
            "display_name": str(row["display_name"])[:200],
            "status": str(row["status"]),
            "world_time": str(row["world_time"]),
            "revision": int(row["revision"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "last_played_at": (
                str(row["last_played_at"]) if row["last_played_at"] else None
            ),
            "started": character_count > 0,
            "character_count": min(character_count, 10_000),
            "active_character": cls._character_summary(character),
        }

    @staticmethod
    def _slot_row_db(db: sqlite3.Connection, slot_id: str) -> sqlite3.Row:
        row = db.execute(
            """SELECT s.*,c.world_time,c.revision
               FROM save_slots s JOIN campaigns c ON c.id=s.campaign_id
               WHERE s.slot_id=?""",
            (slot_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown save slot: {slot_id}")
        return row

    @staticmethod
    def _allocate_ids_db(
        db: sqlite3.Connection, display_name: str, campaign_id_hint: str | None
    ) -> tuple[str, str]:
        stem = SaveSlotKernel.normalize_slug(campaign_id_hint or display_name)
        for ordinal in range(1, 10_001):
            suffix = "" if ordinal == 1 else f"_{ordinal}"
            campaign_id = f"{stem[: max(1, 96 - len(suffix))]}{suffix}"
            slot_id = f"slot:{campaign_id}"
            exists = db.execute(
                """SELECT 1 FROM campaigns WHERE id=?
                   UNION ALL SELECT 1 FROM save_slots WHERE slot_id=? LIMIT 1""",
                (campaign_id, slot_id),
            ).fetchone()
            if exists is None:
                return campaign_id, slot_id
        raise RuntimeError("could not allocate a unique save-slot ID")

    def create_slot(
        self,
        display_name: str,
        *,
        campaign_id_hint: str | None = None,
        world_time: str | None = None,
        activate: bool = True,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create an empty campaign and its save slot in one transaction."""

        display_name = self._clean_display_name(display_name)
        world_time = world_time or datetime(
            1492, 1, 1, 8, 0, tzinfo=timezone.utc
        ).isoformat()
        datetime.fromisoformat(world_time)
        if idempotency_key is not None:
            idempotency_key = self._clean_slot_id(idempotency_key)
        request_digest = hashlib.sha256(
            json.dumps(
                {
                    "activate": bool(activate),
                    "campaign_id_stem": self.normalize_slug(
                        campaign_id_hint or display_name
                    ),
                    "display_name": display_name,
                    "world_time": world_time,
                },
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        now = self._now()
        with self.engine._write_db() as db:
            if idempotency_key is not None:
                replay = db.execute(
                    """SELECT request_digest,slot_id FROM save_slot_create_requests
                       WHERE idempotency_key=?""",
                    (idempotency_key,),
                ).fetchone()
                if replay is not None:
                    if replay["request_digest"] != request_digest:
                        raise SaveSlotIdempotencyConflict()
                    slot_id = str(replay["slot_id"])
                    row = self._slot_row_db(db, slot_id)
                    if activate and str(row["status"]) == "active":
                        db.execute(
                            """INSERT INTO save_slot_selection(singleton_id,active_slot_id,updated_at)
                               VALUES(1,?,?)
                               ON CONFLICT(singleton_id) DO UPDATE SET
                                   active_slot_id=excluded.active_slot_id,
                                   updated_at=excluded.updated_at""",
                            (slot_id, now),
                        )
                    selected = db.execute(
                        """SELECT 1 FROM save_slot_selection
                           WHERE singleton_id=1 AND active_slot_id=?""",
                        (slot_id,),
                    ).fetchone()
                    result = self._summary_db(db, row)
                    result["selected"] = selected is not None
                    result["idempotent_replay"] = True
                    return result
            campaign_id, slot_id = self._allocate_ids_db(
                db, display_name, campaign_id_hint
            )
            self.engine._ensure_campaign_db(
                db,
                campaign_id,
                name=display_name,
                world_time=world_time,
                now=now,
            )
            db.execute(
                """INSERT INTO save_slots(
                       slot_id,campaign_id,display_name,active_character_id,status,
                       created_at,updated_at,last_played_at,metadata_json)
                   VALUES(?,?,?,NULL,'active',?,?,NULL,'{}')""",
                (slot_id, campaign_id, display_name, now, now),
            )
            if idempotency_key is not None:
                db.execute(
                    """INSERT INTO save_slot_create_requests(
                           idempotency_key,request_digest,slot_id,created_at)
                       VALUES(?,?,?,?)""",
                    (idempotency_key, request_digest, slot_id, now),
                )
            if activate:
                db.execute(
                    """INSERT INTO save_slot_selection(singleton_id,active_slot_id,updated_at)
                       VALUES(1,?,?)
                       ON CONFLICT(singleton_id) DO UPDATE SET
                           active_slot_id=excluded.active_slot_id,
                           updated_at=excluded.updated_at""",
                    (slot_id, now),
                )
            row = self._slot_row_db(db, slot_id)
            result = self._summary_db(db, row)
        result["selected"] = bool(activate)
        result["idempotent_replay"] = False
        return result

    def ensure_slot_for_campaign(
        self,
        campaign_id: str,
        *,
        display_name: str | None = None,
        active_character_id: str | None = None,
        activate: bool = False,
    ) -> dict[str, Any]:
        """Attach additive slot metadata to an existing legacy campaign."""

        campaign_id = self.engine._clean_id(campaign_id)
        now = self._now()
        with self.engine._write_db() as db:
            campaign = db.execute(
                "SELECT id,name FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if campaign is None:
                raise KeyError(f"unknown campaign: {campaign_id}")
            row = db.execute(
                "SELECT slot_id FROM save_slots WHERE campaign_id=?", (campaign_id,)
            ).fetchone()
            if row is None:
                base = f"slot:{campaign_id}"
                slot_id = base
                ordinal = 2
                while db.execute(
                    "SELECT 1 FROM save_slots WHERE slot_id=?", (slot_id,)
                ).fetchone():
                    suffix = f"_{ordinal}"
                    slot_id = f"{base[:100-len(suffix)]}{suffix}"
                    ordinal += 1
                clean_name = self._clean_display_name(display_name or campaign["name"])
                db.execute(
                    """INSERT INTO save_slots(
                           slot_id,campaign_id,display_name,active_character_id,status,
                           created_at,updated_at,last_played_at,metadata_json)
                       VALUES(?,?,?,NULL,'active',?,?,NULL,'{}')""",
                    (slot_id, campaign_id, clean_name, now, now),
                )
            else:
                slot_id = str(row["slot_id"])
            if active_character_id is not None:
                self._bind_character_db(db, slot_id, active_character_id, now)
            if activate:
                self._select_db(db, slot_id, now)
            result = self._summary_db(db, self._slot_row_db(db, slot_id))
        result["selected"] = bool(activate)
        return result

    def list_slots(
        self, *, include_archived: bool = False, limit: int = 50
    ) -> dict[str, Any]:
        """Return bounded owner-safe summaries; never events, notes, or settings."""

        limit = max(1, min(int(limit), MAX_SLOT_LIST))
        with self.engine._db() as db:
            selected = db.execute(
                "SELECT active_slot_id FROM save_slot_selection WHERE singleton_id=1"
            ).fetchone()
            active_slot_id = (
                str(selected["active_slot_id"])
                if selected is not None and selected["active_slot_id"]
                else None
            )
            predicate = "" if include_archived else "WHERE s.status='active'"
            rows = db.execute(
                f"""SELECT s.*,c.world_time,c.revision
                    FROM save_slots s JOIN campaigns c ON c.id=s.campaign_id
                    {predicate}
                    ORDER BY (s.slot_id=?) DESC,
                             COALESCE(s.last_played_at,s.updated_at) DESC,
                             s.slot_id
                    LIMIT ?""",
                (active_slot_id, limit + 1),
            ).fetchall()
            truncated = len(rows) > limit
            slots = [self._summary_db(db, row) for row in rows[:limit]]
        return {
            "slot_version": SAVE_SLOT_CONTRACT_VERSION,
            "active_slot_id": active_slot_id,
            "slots": slots,
            "count": len(slots),
            "truncated": truncated,
        }

    def get_active_slot(self) -> dict[str, Any] | None:
        with self.engine._db() as db:
            selected = db.execute(
                "SELECT active_slot_id FROM save_slot_selection WHERE singleton_id=1"
            ).fetchone()
            if selected is None or not selected["active_slot_id"]:
                return None
            row = self._slot_row_db(db, str(selected["active_slot_id"]))
            return self._summary_db(db, row)

    @staticmethod
    def _select_db(db: sqlite3.Connection, slot_id: str, now: str) -> None:
        row = SaveSlotKernel._slot_row_db(db, slot_id)
        if row["status"] != "active":
            raise ValueError("cannot select an archived save slot")
        db.execute(
            """INSERT INTO save_slot_selection(singleton_id,active_slot_id,updated_at)
               VALUES(1,?,?)
               ON CONFLICT(singleton_id) DO UPDATE SET
                   active_slot_id=excluded.active_slot_id,
                   updated_at=excluded.updated_at""",
            (slot_id, now),
        )

    def select_slot(self, slot_id: str) -> dict[str, Any]:
        slot_id = self._clean_slot_id(slot_id)
        now = self._now()
        with self.engine._write_db() as db:
            self._select_db(db, slot_id, now)
            result = self._summary_db(db, self._slot_row_db(db, slot_id))
        result["selected"] = True
        return result

    @staticmethod
    def _bind_character_db(
        db: sqlite3.Connection, slot_id: str, character_id: str, now: str
    ) -> None:
        row = SaveSlotKernel._slot_row_db(db, slot_id)
        character_id = SaveSlotKernel._clean_slot_id(character_id)
        character = db.execute(
            "SELECT 1 FROM characters WHERE campaign_id=? AND id=?",
            (row["campaign_id"], character_id),
        ).fetchone()
        if character is None:
            raise KeyError(
                f"character {character_id!r} does not belong to save slot {slot_id!r}"
            )
        db.execute(
            """UPDATE save_slots
               SET active_character_id=?,updated_at=? WHERE slot_id=?
               AND (active_character_id IS NULL OR active_character_id<>?)""",
            (character_id, now, slot_id, character_id),
        )

    def bind_character(self, slot_id: str, character_id: str) -> dict[str, Any]:
        slot_id = self._clean_slot_id(slot_id)
        now = self._now()
        with self.engine._write_db() as db:
            self._bind_character_db(db, slot_id, character_id, now)
            return self._summary_db(db, self._slot_row_db(db, slot_id))

    def touch(self, slot_id: str) -> dict[str, Any]:
        slot_id = self._clean_slot_id(slot_id)
        now = self._now()
        with self.engine._write_db() as db:
            self._slot_row_db(db, slot_id)
            db.execute(
                """UPDATE save_slots SET last_played_at=?,updated_at=?
                   WHERE slot_id=?""",
                (now, now, slot_id),
            )
            return self._summary_db(db, self._slot_row_db(db, slot_id))

    def record_public_play(self, campaign_id: str, character_id: str) -> None:
        """Touch only the matching active save after a committed public action.

        This does not select a save, create one, change its character, or advance
        campaign time. Callers must exclude reads, denied actions and replays.
        """
        now = self._now()
        with self.engine._write_db() as db:
            db.execute(
                """UPDATE save_slots SET last_played_at=?,updated_at=?
                   WHERE campaign_id=? AND active_character_id=? AND status='active'""",
                (now, now, campaign_id, character_id),
            )

    def resume_metadata(
        self, slot_id: str | None = None, *, touch: bool = True
    ) -> dict[str, Any]:
        """Select and return the minimal data needed to resume a game."""

        now = self._now()
        with self.engine._write_db() as db:
            if slot_id is None:
                selected = db.execute(
                    "SELECT active_slot_id FROM save_slot_selection WHERE singleton_id=1"
                ).fetchone()
                if selected is None or not selected["active_slot_id"]:
                    raise KeyError("no active save slot")
                slot_id = str(selected["active_slot_id"])
            else:
                slot_id = self._clean_slot_id(slot_id)
                self._select_db(db, slot_id, now)
            row = self._slot_row_db(db, slot_id)
            if row["status"] != "active":
                raise ValueError("cannot resume an archived save slot")
            if touch:
                db.execute(
                    """UPDATE save_slots SET last_played_at=?,updated_at=?
                       WHERE slot_id=?""",
                    (now, now, slot_id),
                )
                row = self._slot_row_db(db, slot_id)
            result = self._summary_db(db, row)
        result["selected"] = True
        result["ready_to_play"] = result["active_character"] is not None
        return result

    def set_archived(self, slot_id: str, *, archived: bool = True) -> dict[str, Any]:
        """Archive or restore slot metadata without deleting its campaign."""

        slot_id = self._clean_slot_id(slot_id)
        now = self._now()
        status = "archived" if archived else "active"
        with self.engine._write_db() as db:
            self._slot_row_db(db, slot_id)
            db.execute(
                "UPDATE save_slots SET status=?,updated_at=? WHERE slot_id=?",
                (status, now, slot_id),
            )
            selected = db.execute(
                "SELECT active_slot_id FROM save_slot_selection WHERE singleton_id=1"
            ).fetchone()
            if archived and selected is not None and selected["active_slot_id"] == slot_id:
                replacement = db.execute(
                    """SELECT slot_id FROM save_slots
                       WHERE status='active' AND slot_id<>?
                       ORDER BY COALESCE(last_played_at,updated_at) DESC,slot_id
                       LIMIT 1""",
                    (slot_id,),
                ).fetchone()
                replacement_id = str(replacement["slot_id"]) if replacement else None
                db.execute(
                    """UPDATE save_slot_selection SET active_slot_id=?,updated_at=?
                       WHERE singleton_id=1""",
                    (replacement_id, now),
                )
            result = self._summary_db(db, self._slot_row_db(db, slot_id))
        return result
