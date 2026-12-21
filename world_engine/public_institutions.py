"""Actor-bound public institution commands, not an authoring or wallet API."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from .institutions import InstitutionKernel
from .player_jobs import PlayerJobKernel
from .training import TrainingKernel

PUBLIC_INSTITUTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS institution_public_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('accept_mission','cancel_mission','abandon_mission','refuse_mission','negotiate_mission','start_teaching','cancel_teaching')),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,actor_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""

ACTION_FIELDS = {
    "mission_offers": frozenset(),
    "accept_mission": frozenset({"mission_id"}),
    "mission_status": frozenset({"mission_id"}),
    "cancel_mission": frozenset({"mission_id"}),
    "abandon_mission": frozenset({"mission_id"}),
    "refuse_mission": frozenset({"mission_id"}),
    "negotiate_mission": frozenset({"mission_id", "term_id"}),
    "training_offerings": frozenset(),
    "start_teaching": frozenset({"offering_id", "payment_mode"}),
    "cancel_teaching": frozenset({"enrollment_id"}),
    "get_teaching": frozenset({"enrollment_id"}),
    "work_offers": frozenset(),
    "work_shift": frozenset({"job_id"}),
    "accept_work_terms": frozenset({"job_id", "term_id"}),
    "resume_work_shift": frozenset({"shift_id"}),
    "get_work_shift": frozenset({"shift_id"}),
    "cancel_work_shift": frozenset({"shift_id"}),
}
READ_ACTIONS = frozenset({
    "mission_offers", "mission_status", "training_offerings", "get_teaching",
    "work_offers", "get_work_shift",
})
PLAYER_JOB_ACTIONS = frozenset({
    "work_offers", "work_shift", "accept_work_terms", "resume_work_shift",
    "get_work_shift", "cancel_work_shift",
})


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


class PublicInstitutionKernel:
    def __init__(self, engine):
        self.e = engine
        self.missions = InstitutionKernel(engine)
        self.player_jobs = PlayerJobKernel(engine)
        self.training = TrainingKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        """Install the command store, widening its persisted action CHECK safely."""

        existing = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='institution_public_commands'"
        ).fetchone()
        schema_sql = str(existing["sql"] or "") if existing is not None else ""
        if existing is not None and "'negotiate_mission'" not in schema_sql:
            legacy = "institution_public_commands_legacy"
            suffix = 1
            while db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (legacy,)
            ).fetchone():
                suffix += 1
                legacy = f"institution_public_commands_legacy_{suffix}"
            db.execute(f'ALTER TABLE institution_public_commands RENAME TO "{legacy}"')
            PublicInstitutionKernel._execute_schema_db(db)
            db.execute(
                f"""INSERT INTO institution_public_commands(
                           campaign_id,command_id,request_digest,actor_id,action,
                           result_json,revision,world_time)
                       SELECT campaign_id,command_id,request_digest,actor_id,action,
                              result_json,revision,world_time
                         FROM \"{legacy}\""""
            )
            db.execute(f'DROP TABLE "{legacy}"')
            return
        PublicInstitutionKernel._execute_schema_db(db)

    @staticmethod
    def _execute_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for char in PUBLIC_INSTITUTION_SCHEMA:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                if statement.strip():
                    db.execute(statement)
                statement = ""
        if statement.strip():
            raise sqlite3.OperationalError("incomplete public institution schema statement")

    def quote_duration(self, campaign_id, actor_kind, actor_id, params):
        """Return provider-owned action time without running feasibility checks."""
        if actor_kind != "character":
            raise ValueError("institution interaction requires actor_kind=character")
        if not isinstance(params, Mapping):
            raise TypeError("institution parameters must be an object")
        if str(params.get("action") or "") not in PLAYER_JOB_ACTIONS:
            return 0
        return self.player_jobs.quote_duration(campaign_id, actor_id, params)

    def validate_references_db(self, db, campaign_id, actor_id, action, params):
        """Check current public target identity separately from feasibility."""
        if action == "start_teaching":
            return {"educator_id": self.training.public_offering_educator_db(
                db, campaign_id, actor_id, params["offering_id"]
            )}
        if action not in PLAYER_JOB_ACTIONS:
            return {}
        return self.player_jobs.validate_references_db(
            db, campaign_id, actor_id, action, params
        )

    @staticmethod
    def _id(value, field):
        return InstitutionKernel._id(value, field)

    def interact(self, campaign_id, action, actor_kind, actor_id, params):
        if actor_kind != "character":
            raise ValueError("institution interaction requires actor_kind=character")
        if action not in ACTION_FIELDS:
            raise ValueError("unknown public institution action")
        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        if not isinstance(params, Mapping):
            raise TypeError("institution parameters must be an object")
        values = dict(params)
        if values.pop("action", action) != action:
            raise ValueError("institution action mismatch")
        execution_key = values.pop("_server_execution_key", None)
        if set(values) - ACTION_FIELDS[action]:
            raise ValueError("unsupported institution parameters")
        for key in ACTION_FIELDS[action] - {"payment_mode"}:
            values[key] = self._id(values.get(key), key)
        if action == "start_teaching":
            values.setdefault("payment_mode", "paid")
            if values["payment_mode"] not in ("paid", "waived"):
                raise ValueError("payment_mode must be paid or waived")
        if action in PLAYER_JOB_ACTIONS:
            if action in READ_ACTIONS:
                with self.e._db() as db:
                    self._actor(db, campaign_id, actor_id)
                    when = self._when(db, campaign_id)
                    if action == "work_offers":
                        return {
                            "action": action,
                            "offers": self.player_jobs.quote_offers_db(
                                db, campaign_id, actor_id, when, limit=20,
                            ),
                        }
                    return {
                        "action": action,
                        "shift": self.player_jobs.get_shift_db(
                            db, campaign_id, values["shift_id"], actor_id,
                        ),
                    }
            if not isinstance(execution_key, str) or not execution_key.strip() or len(execution_key) > 512:
                raise ValueError("institution mutations require a bounded server execution key")
            return self._player_job_mutation(
                campaign_id, actor_id, action, values, execution_key
            )
        if action in READ_ACTIONS:
            with self.e._db() as db:
                actor = self._actor(db, campaign_id, actor_id)
                when = self._when(db, campaign_id)
                if action == "mission_offers":
                    return {
                        "action": action,
                        "missions": self.missions.available_missions_db(db, campaign_id, actor_id, when, limit=50),
                        "active_missions": self.missions.active_missions_db(db, campaign_id, actor_id),
                    }
                if action == "mission_status":
                    return {"action": action, "mission": self.missions.project_mission_db(
                        db, campaign_id, values["mission_id"], character_id=actor_id,
                    )}
                if action == "training_offerings":
                    return {"action": action, "offerings": self.training.available_offerings_db(
                        db, campaign_id, actor["id"], when=when,
                    )}
                enrollment = self._owned_enrollment(db, campaign_id, actor_id, values["enrollment_id"])
                return {"action": action, "enrollment": self.training.project_enrollment(enrollment)}

        if not isinstance(execution_key, str) or not execution_key.strip() or len(execution_key) > 512:
            raise ValueError("institution mutations require a bounded server execution key")
        command_id = "public:" + _digest(execution_key)
        request_digest = _digest({"actor_kind": actor_kind, "actor_id": actor_id,
                                  "action": action, "parameters": values})
        with self.e._write_db() as db:
            prior = db.execute(
                "SELECT request_digest,result_json FROM institution_public_commands WHERE campaign_id=? AND command_id=?",
                (campaign_id, command_id),
            ).fetchone()
            if prior:
                if prior["request_digest"] != request_digest:
                    raise ValueError("INSTITUTION_IDEMPOTENCY_CONFLICT")
                return json.loads(prior["result_json"])
            self._actor(db, campaign_id, actor_id)
            when = self._when(db, campaign_id)
            if action in {"refuse_mission", "negotiate_mission", "abandon_mission"}:
                self._require_active_save_binding_db(db, campaign_id, actor_id)
            if action in {"cancel_mission", "abandon_mission"}:
                mission = self.missions.project_mission_db(
                    db, campaign_id, values["mission_id"], character_id=actor_id,
                )
                quest = db.execute(
                    "SELECT status FROM quests WHERE campaign_id=? AND id=?",
                    (campaign_id, mission["quest_id"]),
                ).fetchone()
                if mission["status"] != "accepted" or quest is None or str(quest["status"]) != "active":
                    raise ValueError("only an active accepted mission may be cancelled")
            revision = self.e._next_revision(db, campaign_id)
            if action == "accept_mission":
                self.missions.accept_public_mission_db(
                    db, campaign_id, values["mission_id"], character_id=actor_id,
                    revision=revision, when=when,
                )
                result = {"action": action, "mission": self.missions.project_mission_db(
                    db, campaign_id, values["mission_id"], character_id=actor_id,
                )}
            elif action in {"cancel_mission", "abandon_mission"}:
                self.missions.cancel_mission_db(
                    db, campaign_id, values["mission_id"], revision=revision, when=when,
                )
                result = {"action": action, "mission": self.missions.project_mission_db(
                    db, campaign_id, values["mission_id"], character_id=actor_id,
                )}
            elif action in {"refuse_mission", "negotiate_mission"}:
                result = {"action": action, **self.missions.choose_public_mission_db(
                    db, campaign_id, values["mission_id"], actor_id, term_id=values.get("term_id"),
                )}
            elif action == "start_teaching":
                offering = self.validate_references_db(db, campaign_id, actor_id, action, values)
                enrollment = self.training.start_teaching_db(
                    db, campaign_id, student={"kind": "character", "id": actor_id},
                    educator={"kind": "npc", "id": offering["educator_id"]},
                    offering_id=values["offering_id"],
                    payment="paid" if values["payment_mode"] == "paid" else None,
                    waiver=True if values["payment_mode"] == "waived" else None,
                    revision=revision, when=when,
                    enrollment_id="teaching:" + _digest({"campaign": campaign_id, "command": command_id})[:40],
                    command_id=command_id,
                )
                result = {"action": action, "enrollment": self.training.project_enrollment(enrollment)}
            else:
                self._owned_enrollment(db, campaign_id, actor_id, values["enrollment_id"])
                enrollment = self.training.cancel_teaching_db(
                    db, campaign_id, values["enrollment_id"], reason="student cancelled lesson",
                    revision=revision, when=when, command_id=command_id,
                )
                result = {"action": action, "enrollment": self.training.project_enrollment(enrollment)}
            result["revision"] = revision
            db.execute(
                "INSERT INTO institution_public_commands(campaign_id,command_id,request_digest,actor_id,action,result_json,revision,world_time) VALUES(?,?,?,?,?,?,?,?)",
                (campaign_id, command_id, request_digest, actor_id, action, _json(result), revision, when.isoformat()),
            )
            return result

    def _player_job_mutation(
        self, campaign_id, actor_id, action, values, execution_key,
    ):
        """Use the player-job receipt table, avoiding the legacy action CHECK."""
        command_id = "player-job:" + _digest(execution_key)
        request_digest = _digest({
            "actor_id": actor_id, "action": action, "parameters": values,
        })
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json FROM player_job_commands
                   WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id),
            ).fetchone()
            if prior:
                if prior["request_digest"] != request_digest:
                    raise ValueError("PLAYER_JOB_IDEMPOTENCY_CONFLICT")
                return json.loads(prior["result_json"])
            self._actor(db, campaign_id, actor_id)
            self._require_active_save_binding_db(db, campaign_id, actor_id)
            self.player_jobs.validate_references_db(
                db, campaign_id, actor_id, action, values
            )
            revision = self.e._next_revision(db, campaign_id)
            if action in {"work_shift", "accept_work_terms"}:
                result = self.player_jobs.execute_shift_db(
                    db, campaign_id, values["job_id"], actor_id,
                    execution_key=command_id, revision=revision, term_id=values.get("term_id"),
                )
            elif action == "resume_work_shift":
                result = self.player_jobs.resume_shift_db(
                    db, campaign_id, values["shift_id"], actor_id,
                    execution_key=command_id, revision=revision,
                )
            else:
                result = {
                    "shift": self.player_jobs.cancel_shift_db(
                        db, campaign_id, values["shift_id"], actor_id,
                        revision=revision,
                    ),
                    "applied_minutes": 0,
                }
            result = {"action": action, **result}
            current = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            result["revision"] = int(current["revision"])
            db.execute(
                """INSERT INTO player_job_commands(
                       campaign_id,command_id,request_digest,character_id,action,
                       result_json,revision,world_time,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id, command_id, request_digest, actor_id, action,
                    _json(result), int(current["revision"]), str(current["world_time"]),
                    self.e._now(),
                ),
            )
            return result

    @staticmethod
    def _require_active_save_binding_db(db, campaign_id, actor_id):
        """Bind mutations to the selected character when the campaign has a slot."""
        slot = db.execute(
            """SELECT active_character_id FROM save_slots
               WHERE campaign_id=? AND status='active'""",
            (campaign_id,),
        ).fetchone()
        if slot is not None and str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PUBLIC_JOB_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")

    @staticmethod
    def _actor(db, campaign_id, actor_id):
        row = db.execute("SELECT * FROM characters WHERE campaign_id=? AND id=?", (campaign_id, actor_id)).fetchone()
        if not row:
            raise KeyError("unknown campaign character")
        return row

    @staticmethod
    def _when(db, campaign_id):
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError("unknown campaign")
        return datetime.fromisoformat(row["world_time"])

    def _owned_enrollment(self, db, campaign_id, actor_id, enrollment_id):
        row = db.execute(
            "SELECT 1 FROM institution_teaching_enrollments WHERE campaign_id=? AND id=? AND student_kind='character' AND student_id=?",
            (campaign_id, enrollment_id, actor_id),
        ).fetchone()
        if not row:
            raise KeyError("unknown character enrollment")
        return self.training.get_db(db, campaign_id, enrollment_id)
