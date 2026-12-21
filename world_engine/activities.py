"""Durable, interruptible player activities on the canonical simulation clock.

Phase one deliberately supports explicit waiting only.  Movement mutates location
before TurnRouter applies elapsed time, so treating it as interruptible here would
manufacture travel progress that the spatial model does not yet own.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .agency import AgencyKernel
from .rules import RulesKernel
from .simulation import SimulationKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


ACTIVITY_CONTRACT_VERSION = "WE-ACTIVITY-1.0"
INTERRUPT_FLAG = "interrupts_activity"
MAX_INTERRUPT_EVENTS_PER_BOUNDARY = 256

ACTIVITY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_activities (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    activity_type TEXT NOT NULL CHECK(activity_type IN ('wait')),
    status TEXT NOT NULL CHECK(status IN ('active','interrupted','completed','cancelled')),
    requested_minutes INTEGER NOT NULL CHECK(requested_minutes >= 0),
    applied_minutes INTEGER NOT NULL DEFAULT 0 CHECK(applied_minutes >= 0),
    remaining_minutes INTEGER NOT NULL CHECK(remaining_minutes >= 0),
    started_world_time TEXT NOT NULL,
    last_world_time TEXT NOT NULL,
    completed_world_time TEXT,
    cancelled_world_time TEXT,
    interrupt_event_id INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
    FOREIGN KEY(interrupt_event_id) REFERENCES events(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_player_activities_actor_pending
    ON player_activities(campaign_id,actor_kind,actor_id)
    WHERE status IN ('active','interrupted');
CREATE INDEX IF NOT EXISTS idx_player_activities_actor_history
    ON player_activities(campaign_id,actor_kind,actor_id,updated_at DESC,id);

CREATE TABLE IF NOT EXISTS player_activity_executions (
    campaign_id TEXT NOT NULL,
    execution_key TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,execution_key),
    FOREIGN KEY(campaign_id,activity_id)
        REFERENCES player_activities(campaign_id,id) ON DELETE CASCADE
);
"""


class ActivityError(ValueError):
    """Stable activity validation failure safe to expose to a player caller."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ActivityKernel:
    """Own wait progress and receipts; SimulationKernel remains clock authority."""

    def __init__(self, engine: WorldEngine):
        self.e = engine

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        statement = ""
        for line in ACTIVITY_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise RuntimeError("incomplete activity schema statement")

    @staticmethod
    def _digest(value: Mapping[str, Any]) -> str:
        encoded = json.dumps(
            dict(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _actor_row_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        allow_incapacitated: bool = False,
    ) -> sqlite3.Row:
        if actor_kind != "character":
            raise ActivityError(
                "ACTIVITY_PLAYER_CHARACTER_REQUIRED",
                "Interruptible public waits require a character actor.",
            )
        row = db.execute(
            "SELECT * FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None:
            raise ActivityError("ACTIVITY_ACTOR_NOT_FOUND", "The wait actor does not exist.")
        if (
            str(row["status"]) != "alive" or int(row["hp"]) <= 0
        ) and not allow_incapacitated:
            raise ActivityError(
                "ACTIVITY_ACTOR_INCAPACITATED",
                "An incapacitated character cannot begin or resume a wait.",
            )
        return row

    def _row_public(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "contract_version": ACTIVITY_CONTRACT_VERSION,
            "id": str(row["id"]),
            "actor": {"kind": str(row["actor_kind"]), "id": str(row["actor_id"])},
            "activity_type": str(row["activity_type"]),
            "status": str(row["status"]),
            "requested_minutes": int(row["requested_minutes"]),
            "applied_minutes": int(row["applied_minutes"]),
            "remaining_minutes": int(row["remaining_minutes"]),
            "started_world_time": str(row["started_world_time"]),
            "last_world_time": str(row["last_world_time"]),
            "completed_world_time": row["completed_world_time"],
            "cancelled_world_time": row["cancelled_world_time"],
            "interrupt_event_id": row["interrupt_event_id"],
        }

    def get_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        activity_id: str,
        *,
        actor_kind: str | None = None,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM player_activities WHERE campaign_id=? AND id=?",
            (campaign_id, activity_id),
        ).fetchone()
        if row is None:
            raise ActivityError("ACTIVITY_NOT_FOUND", "The activity does not exist.")
        if actor_kind is not None and str(row["actor_kind"]) != actor_kind:
            raise ActivityError("ACTIVITY_ACTOR_MISMATCH", "The activity belongs to another actor.")
        if actor_id is not None and str(row["actor_id"]) != actor_id:
            raise ActivityError("ACTIVITY_ACTOR_MISMATCH", "The activity belongs to another actor.")
        return self._row_public(row)

    def _interrupt_at_boundary_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        event_floor: int,
        boundary: datetime,
    ) -> dict[str, Any] | None:
        if actor_kind != "character":
            return None
        # A boundary event may itself incapacitate the character. Perception of
        # that event must interrupt and preserve the consequence, not roll the
        # whole transaction back through the start/resume capability guard.
        actor = db.execute(
            "SELECT * FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if actor is None:
            return None
        actor_key = f"{actor_kind}:{actor_id}"
        actor_location = str(actor["location"])
        # The explicit flag distinguishes actionable interruption from routine
        # hourly economy/weather telemetry.  Visibility is then evaluated using
        # the same canonical predicate used by actor cognition.  The SQL below
        # is a candidate prefilter for that predicate, not a second authority:
        # it prevents remote/public floods from consuming the bounded result
        # window before canonical perception gets a chance to run.
        rows = db.execute(
            """SELECT * FROM events
               WHERE campaign_id=? AND id>? AND world_time=?
                 AND json_extract(payload_json,'$.interrupts_activity')=1
                 AND (
                    (scope_type='WORLD' AND sensitivity='PUBLIC')
                    OR (
                        scope_type='ENTITY'
                        AND lower(principal_kind)=?
                        AND principal_id=?
                    )
                 )
                 AND (
                    actor_id IN (?,?) OR target_id IN (?,?)
                    OR (
                        json_type(payload_json)='object'
                        AND COALESCE(
                            json_type(payload_json,'$.perceivable'),'')!='false'
                        AND (
                            EXISTS (
                                SELECT 1
                                  FROM json_each(payload_json,'$.visible_to') AS visible
                                 WHERE json_type(payload_json,'$.visible_to')='array'
                                   AND CASE visible.type
                                         WHEN 'true' THEN 'True'
                                         WHEN 'false' THEN 'False'
                                         WHEN 'null' THEN 'None'
                                         ELSE CAST(visible.value AS TEXT)
                                       END IN (?,?)
                            )
                            OR (
                                CASE
                                    WHEN json_type(
                                        payload_json,'$.visibility') IS NULL
                                        THEN 'local'
                                    WHEN json_type(
                                        payload_json,'$.visibility')='null'
                                        THEN 'none'
                                    WHEN json_type(
                                        payload_json,'$.visibility')='true'
                                        THEN 'true'
                                    WHEN json_type(
                                        payload_json,'$.visibility')='false'
                                        THEN 'false'
                                    ELSE lower(CAST(json_extract(
                                        payload_json,'$.visibility') AS TEXT))
                                END
                                    NOT IN ('private','secret','none')
                                AND (
                                    (
                                        CASE
                                            WHEN json_type(
                                                payload_json,'$.visibility') IS NULL
                                                THEN 'local'
                                            WHEN json_type(
                                                payload_json,'$.visibility')='null'
                                                THEN 'none'
                                            WHEN json_type(
                                                payload_json,'$.visibility')='true'
                                                THEN 'true'
                                            WHEN json_type(
                                                payload_json,'$.visibility')='false'
                                                THEN 'false'
                                            ELSE lower(CAST(json_extract(
                                                payload_json,'$.visibility') AS TEXT))
                                        END='public'
                                        AND region IS NULL
                                    )
                                    OR (region IS NOT NULL AND CAST(region AS TEXT)=?)
                                )
                            )
                        )
                    )
                 )
               ORDER BY id
               LIMIT ?""",
            (
                campaign_id,
                event_floor,
                boundary.isoformat(),
                actor_kind,
                actor_id,
                actor_id,
                actor_key,
                actor_id,
                actor_key,
                actor_id,
                actor_key,
                actor_location,
                MAX_INTERRUPT_EVENTS_PER_BOUNDARY + 1,
            ),
        ).fetchall()
        perception = AgencyKernel(self.e)
        for event in rows[:MAX_INTERRUPT_EVENTS_PER_BOUNDARY]:
            if perception._event_perceived_db(
                db, campaign_id, actor_kind, actor_id, actor, event
            ):
                sensitivity = str(event["sensitivity"] or "PUBLIC").upper()
                scope_type = str(event["scope_type"] or "WORLD").upper()
                # An exact ENTITY principal may receive its private notification;
                # all other non-public records were rejected by the predicate.
                return {
                    "event_id": int(event["id"]),
                    "event_type": str(event["event_type"]),
                    "world_time": str(event["world_time"]),
                    "region": event["region"],
                    "visibility": (
                        "actor_private" if scope_type == "ENTITY" and sensitivity != "PUBLIC"
                        else "public"
                    ),
                }
        if len(rows) > MAX_INTERRUPT_EVENTS_PER_BOUNDARY:
            # Do not silently advance past a potentially visible event merely
            # because a malformed/custom producer flooded one timestamp.
            raise RuntimeError("ACTIVITY_INTERRUPT_SCAN_LIMIT_EXCEEDED")
        return None

    def advance_wait_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        minutes: int,
        *,
        execution_key: str,
        activity_id: str | None = None,
        reason: str = "elapsed time",
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        execution_key = self.e._clean_id(execution_key)
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= 1440:
            raise ActivityError(
                "ACTIVITY_WAIT_OUT_OF_RANGE", "Wait minutes must be an integer from 0 to 1440."
            )
        requested_activity_id = (
            self.e._clean_id(activity_id) if activity_id is not None else None
        )
        request = {
            "actor_kind": actor_kind,
            "actor_id": actor_id,
            "activity_id": requested_activity_id,
            "minutes": minutes,
            "reason": str(reason),
        }
        request_digest = self._digest(request)
        receipt = db.execute(
            """SELECT request_digest,result_json FROM player_activity_executions
               WHERE campaign_id=? AND execution_key=?""",
            (campaign_id, execution_key),
        ).fetchone()
        if receipt is not None:
            if str(receipt["request_digest"]) != request_digest:
                raise ActivityError(
                    "ACTIVITY_IDEMPOTENCY_CONFLICT",
                    "The activity execution key was already used for another request.",
                )
            result = json.loads(str(receipt["result_json"]))
            result["idempotent_replay"] = True
            return result

        # Combat owns the participating character's temporal state even when
        # the caller has not enabled PBEM policy evaluation.  Reuse the public
        # reference resolver's participant scan against *this* write
        # transaction so a newly-started combat cannot race a long wait.  A
        # zero-minute cancellation remains available: it advances no world
        # clock and may be needed to retire an interrupted wait.
        if actor_kind == "character" and minutes > 0:
            from .action_references import _active_actor_combat_ids_db

            if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
                raise ActivityError(
                    "ACTIVITY_WAIT_NOT_ALLOWED_IN_COMBAT",
                    "Waiting is not allowed while this character is in active combat.",
                )

        pending = db.execute(
            """SELECT * FROM player_activities
               WHERE campaign_id=? AND actor_kind=? AND actor_id=?
                 AND status IN ('active','interrupted')""",
            (campaign_id, actor_kind, actor_id),
        ).fetchone()
        if requested_activity_id is not None:
            activity_id = requested_activity_id
            if pending is None or str(pending["id"]) != requested_activity_id:
                raise ActivityError(
                    "ACTIVITY_NOT_RESUMABLE", "The requested activity is not pending for this actor."
                )
        elif pending is not None:
            raise ActivityError(
                "ACTIVITY_PENDING_EXPLICIT_RESUME_REQUIRED",
                "This actor has an interrupted wait; resume it with its activity ID or cancel it.",
            )

        # Starting/resuming requires capacity, but cancellation must remain
        # available after the interrupting consequence incapacitates the actor.
        self._actor_row_db(
            db,
            campaign_id,
            actor_kind,
            actor_id,
            allow_incapacitated=pending is not None and minutes == 0,
        )

        campaign = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if campaign is None:
            raise ActivityError("ACTIVITY_CAMPAIGN_NOT_FOUND", "The campaign does not exist.")
        start_time = str(campaign["world_time"])
        now = self.e._now()

        # An explicit zero-minute call naming the pending wait is cancellation,
        # not a save-lifecycle mode and not a silent replacement activity.
        if pending is not None and minutes == 0:
            db.execute(
                """UPDATE player_activities
                   SET status='cancelled',cancelled_world_time=?,last_world_time=?,
                       interrupt_event_id=NULL,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (start_time, start_time, now, campaign_id, pending["id"]),
            )
            row = db.execute(
                "SELECT * FROM player_activities WHERE campaign_id=? AND id=?",
                (campaign_id, pending["id"]),
            ).fetchone()
            activity = self._row_public(row)
            world = dict(
                db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            )
            world["settings"] = self.e._loads(world.pop("settings_json"))
            world["simulation"] = None
            world["rules_time_update"] = RulesKernel(self.e)._expire_world_time_db(
                db, campaign_id
            )
            result = {
                **world,
                "activity": activity,
                "interruption": None,
                "idempotent_replay": False,
                "interruptible_activity_types": ["wait"],
                "known_limitations": [
                    "canonical-route movement remains atomic and is not interruptible",
                    "fixed NPC routine postings are compacted at the request end and are not intermediate interruption boundaries",
                ],
            }
            db.execute(
                """INSERT INTO player_activity_executions(
                       campaign_id,execution_key,activity_id,request_digest,result_json,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (
                    campaign_id,
                    execution_key,
                    pending["id"],
                    request_digest,
                    json.dumps(
                        result, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                    ),
                    now,
                ),
            )
            return result

        if pending is None:
            stable = self._digest(
                {
                    "campaign_id": campaign_id,
                    "actor_kind": actor_kind,
                    "actor_id": actor_id,
                    "execution_key": execution_key,
                }
            )[:24]
            activity_id = f"wait_{stable}"
            status = "completed" if minutes == 0 else "active"
            db.execute(
                """INSERT INTO player_activities(
                       campaign_id,id,actor_kind,actor_id,activity_type,status,
                       requested_minutes,applied_minutes,remaining_minutes,
                       started_world_time,last_world_time,completed_world_time,
                       cancelled_world_time,interrupt_event_id,metadata_json,
                       created_at,updated_at)
                   VALUES(?,?,?,?,'wait',?,?,0,?,?,?,?,NULL,NULL,'{}',?,?)""",
                (
                    campaign_id,
                    activity_id,
                    actor_kind,
                    actor_id,
                    status,
                    minutes,
                    minutes,
                    start_time,
                    start_time,
                    start_time if minutes == 0 else None,
                    now,
                    now,
                ),
            )
            pending = db.execute(
                "SELECT * FROM player_activities WHERE campaign_id=? AND id=?",
                (campaign_id, activity_id),
            ).fetchone()
        else:
            activity_id = str(pending["id"])
            if str(pending["status"]) != "interrupted":
                raise ActivityError(
                    "ACTIVITY_NOT_RESUMABLE", "Only an interrupted wait can be resumed."
                )
            if minutes != int(pending["remaining_minutes"]):
                raise ActivityError(
                    "ACTIVITY_RESIDUAL_REQUIRED",
                    f"Resume requires exactly {int(pending['remaining_minutes'])} minutes.",
                )
            db.execute(
                """UPDATE player_activities
                   SET status='active',interrupt_event_id=NULL,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (now, campaign_id, activity_id),
            )

        event_floor = int(
            db.execute(
                "SELECT COALESCE(MAX(id),0) AS id FROM events WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()["id"]
        )

        interruption: dict[str, Any] | None = None
        if minutes:
            def stop_predicate(
                stop_db: sqlite3.Connection,
                stop_campaign_id: str,
                boundary: datetime,
                _revision: int,
            ) -> dict[str, Any] | None:
                return self._interrupt_at_boundary_db(
                    stop_db,
                    stop_campaign_id,
                    actor_kind,
                    actor_id,
                    event_floor,
                    boundary,
                )

            world = SimulationKernel(self.e).advance_db(
                db,
                campaign_id,
                minutes,
                reason=reason,
                stop_predicate=stop_predicate,
            )
            interruption = world.pop("simulation_stop", None)
        else:
            world = dict(db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone())
            world["settings"] = self.e._loads(world.pop("settings_json"))
            world["simulation"] = None

        world["rules_time_update"] = RulesKernel(self.e)._expire_world_time_db(
            db, campaign_id
        )

        finish_time = str(world["world_time"])
        elapsed_seconds = (
            datetime.fromisoformat(finish_time) - datetime.fromisoformat(start_time)
        ).total_seconds()
        if elapsed_seconds < 0 or elapsed_seconds % 60:
            raise RuntimeError("ACTIVITY_CLOCK_INVALID")
        applied_now = int(elapsed_seconds // 60)
        if applied_now > int(pending["remaining_minutes"]):
            raise RuntimeError("ACTIVITY_CLOCK_OVERSPENT")
        total_applied = int(pending["applied_minutes"]) + applied_now
        remaining = int(pending["remaining_minutes"]) - applied_now
        status = "interrupted" if interruption is not None and remaining > 0 else "completed"
        db.execute(
            """UPDATE player_activities
               SET status=?,applied_minutes=?,remaining_minutes=?,last_world_time=?,
                   completed_world_time=?,interrupt_event_id=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (
                status,
                total_applied,
                remaining,
                finish_time,
                finish_time if status == "completed" else None,
                interruption.get("event_id") if interruption else None,
                self.e._now(),
                campaign_id,
                activity_id,
            ),
        )
        row = db.execute(
            "SELECT * FROM player_activities WHERE campaign_id=? AND id=?",
            (campaign_id, activity_id),
        ).fetchone()
        activity = self._row_public(row)
        result = {
            **world,
            "activity": activity,
            "interruption": interruption,
            "idempotent_replay": False,
            "interruptible_activity_types": ["wait"],
            "known_limitations": [
                "canonical-route movement remains atomic and is not interruptible",
                "fixed NPC routine postings are compacted at the request end and are not intermediate interruption boundaries",
            ],
        }
        if status == "interrupted":
            result["next_intent"] = {
                "type": "advance_time",
                "parameters": {"minutes": remaining, "activity_id": activity_id},
            }
        encoded_result = json.dumps(
            result, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        db.execute(
            """INSERT INTO player_activity_executions(
                   campaign_id,execution_key,activity_id,request_digest,result_json,created_at)
               VALUES(?,?,?,?,?,?)""",
            (
                campaign_id,
                execution_key,
                activity_id,
                request_digest,
                encoded_result,
                self.e._now(),
            ),
        )
        return result

    def cancel_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        activity_id: str | None = None,
    ) -> dict[str, Any]:
        self._actor_row_db(
            db, campaign_id, actor_kind, actor_id, allow_incapacitated=True
        )
        params: list[Any] = [campaign_id, actor_kind, actor_id]
        sql = (
            "SELECT * FROM player_activities WHERE campaign_id=? AND actor_kind=? "
            "AND actor_id=? AND status IN ('active','interrupted')"
        )
        if activity_id is not None:
            sql += " AND id=?"
            params.append(self.e._clean_id(activity_id))
        row = db.execute(sql, params).fetchone()
        if row is None:
            raise ActivityError("ACTIVITY_NOT_CANCELLABLE", "No matching pending activity exists.")
        world_time = str(
            db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()[
                "world_time"
            ]
        )
        db.execute(
            """UPDATE player_activities
               SET status='cancelled',cancelled_world_time=?,last_world_time=?,
                   interrupt_event_id=NULL,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (world_time, world_time, self.e._now(), campaign_id, row["id"]),
        )
        return self.get_db(
            db,
            campaign_id,
            str(row["id"]),
            actor_kind=actor_kind,
            actor_id=actor_id,
        )
