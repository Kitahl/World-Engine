"""Player-safe application of earned, authored character advancement.

The public caller chooses only whether to inspect or apply the next earned
level.  Class, level, rules version, grants, and resources are all derived
from the canonical progression and rules ledgers in one transaction.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .action_errors import ActionContractError
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .rules import RulesKernel
from .world_systems import WorldSystemsKernel


PLAYER_ADVANCEMENT_VERSION = "WE-PLAYER-ADVANCEMENT-1.0"
PLAYER_ADVANCEMENT_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_advancement_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action = 'advance'),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,actor_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""


class PlayerAdvancementError(ValueError):
    """Stable error at the earned-advancement public boundary."""


def _json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, validate_default=True, allow_inf_nan=False
    )


class _AdvancementOptions(_ContractModel):
    action: Literal["options"]


class _AdvancementStatus(_ContractModel):
    action: Literal["status"]


class _AdvancementApply(_ContractModel):
    action: Literal["advance"]


AdvancementContract = Annotated[
    _AdvancementOptions | _AdvancementStatus | _AdvancementApply,
    Field(discriminator="action"),
]


class PlayerAdvancementKernel:
    """Expose one pending, fully authored next level to its selected actor."""

    _FIELDS = {
        "options": frozenset(),
        "status": frozenset(),
        "advance": frozenset(),
    }
    _MAX_ADVANCEMENT_ROWS = 32
    _MAX_GRANT_OBJECTS = 64
    _MAX_RESOURCE_KEYS = 64
    _MAX_ACTIVITIES = 64

    def __init__(self, engine: Any):
        self.e = engine
        self.rules = RulesKernel(engine)
        self.world = WorldSystemsKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for line in PLAYER_ADVANCEMENT_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():  # pragma: no cover - static schema guard
            raise RuntimeError("incomplete player advancement schema statement")

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(value)
        except (AttributeError, TypeError, ValueError) as exc:
            raise PlayerAdvancementError(
                f"{field} must be a canonical identifier"
            ) from exc

    def _validate_payload(
        self, payload: Mapping[str, Any]
    ) -> tuple[str, str | None]:
        if not isinstance(payload, Mapping):
            raise TypeError("advancement parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if action not in self._FIELDS or set(values) != self._FIELDS.get(action):
            raise PlayerAdvancementError("advancement parameters are not exact")
        if execution_key is not None and (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise PlayerAdvancementError(
                "_server_execution_key must be bounded non-empty text"
            )
        return str(action), execution_key

    @staticmethod
    def _require_selected_save_db(
        db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> None:
        # Direct-engine campaigns without saves remain supported.  Once saves
        # exist, authority follows the globally selected active slot.
        if db.execute("SELECT 1 FROM save_slots LIMIT 1").fetchone() is None:
            return
        selected = db.execute(
            """SELECT s.campaign_id,s.active_character_id,s.status
                 FROM save_slot_selection AS selection
                 JOIN save_slots AS s ON s.slot_id=selection.active_slot_id
                 WHERE selection.singleton_id=1"""
        ).fetchone()
        if (
            selected is None
            or str(selected["status"]) != "active"
            or str(selected["campaign_id"]) != campaign_id
            or str(selected["active_character_id"] or "") != actor_id
        ):
            raise PermissionError(
                "PLAYER_ADVANCEMENT_ACTOR_NOT_SELECTED_SAVE_CHARACTER"
            )

    def _require_actor_ready_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        actor = self.e._get_character_db(db, campaign_id, actor_id)
        if str(actor.get("status")) != "alive" or int(actor.get("hp", 0)) <= 0:
            raise PlayerAdvancementError(
                "only a living capable character may advance"
            )
        self._require_selected_save_db(db, campaign_id, actor_id)
        for row in db.execute(
            "SELECT participants_json FROM combats WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ):
            participants = self.e._loads(row["participants_json"] or "[]")
            if any(
                isinstance(item, Mapping)
                and item.get("kind") == "character"
                and item.get("id") == actor_id
                for item in participants
            ):
                raise PlayerAdvancementError(
                    "character advancement is not available during active combat"
                )
        return actor

    def _normalize_advancement_rows(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        rows: Sequence[sqlite3.Row],
    ) -> dict[str, Any]:
        if len(rows) > self._MAX_ADVANCEMENT_ROWS:
            raise PlayerAdvancementError("authored advancement is too large")
        object_ids: list[str] = []
        resource_keys: list[str] = []
        for row in rows:
            grants = self.e._loads(row["grant_objects_json"])
            resources = self.e._loads(row["resources_json"])
            if (
                not isinstance(grants, list)
                or not all(isinstance(value, str) for value in grants)
                or not isinstance(resources, dict)
            ):
                raise PlayerAdvancementError("authored advancement is malformed")
            for object_id in grants:
                object_id = self._id(object_id, "grant object")
                if object_id not in object_ids:
                    object_ids.append(object_id)
            for key, raw_spec in resources.items():
                resource_key = self._id(key, "resource key")
                spec = (
                    {
                        "max": raw_spec,
                        "current": raw_spec,
                        "recovery": "long_rest",
                    }
                    if type(raw_spec) is int
                    else raw_spec
                )
                if not isinstance(spec, Mapping):
                    raise PlayerAdvancementError(
                        "authored advancement resource is malformed"
                    )
                maximum = spec.get("max", 0)
                current = spec.get("current", maximum)
                recovery = spec.get("recovery", "long_rest")
                recovery_amount = spec.get("recovery_amount")
                if (
                    type(maximum) is not int
                    or type(current) is not int
                    or maximum < 0
                    or current < 0
                    or current > maximum
                    or recovery not in self.rules.RECOVERY
                    or (
                        recovery_amount is not None
                        and (type(recovery_amount) is not int or recovery_amount < 0)
                    )
                ):
                    raise PlayerAdvancementError(
                        "authored advancement resource is malformed"
                    )
                if resource_key not in resource_keys:
                    resource_keys.append(resource_key)
        if len(object_ids) > self._MAX_GRANT_OBJECTS:
            raise PlayerAdvancementError("authored advancement has too many grants")
        if len(resource_keys) > self._MAX_RESOURCE_KEYS:
            raise PlayerAdvancementError("authored advancement has too many resources")

        objects: list[dict[str, Any]] = []
        if object_ids:
            placeholders = ",".join("?" for _ in object_ids)
            object_rows = db.execute(
                f"""SELECT id,name,object_kind FROM rule_objects
                      WHERE campaign_id=? AND id IN ({placeholders})""",
                (campaign_id, *object_ids),
            ).fetchall()
            by_id = {str(row["id"]): row for row in object_rows}
            if set(by_id) != set(object_ids):
                raise PlayerAdvancementError(
                    "authored advancement grant is unavailable"
                )
            for row in object_rows:
                name = str(row["name"])
                if (
                    not name.strip()
                    or len(name) > 200
                    or str(row["object_kind"]) not in self.rules.OBJECT_KINDS
                ):
                    raise PlayerAdvancementError(
                        "authored advancement grant is malformed"
                    )
            objects = [
                {
                    "object_id": object_id,
                    "name": str(by_id[object_id]["name"]),
                    "object_kind": str(by_id[object_id]["object_kind"]),
                }
                for object_id in object_ids
            ]

        activities: list[dict[str, Any]] = []
        if object_ids:
            placeholders = ",".join("?" for _ in object_ids)
            activity_rows = db.execute(
                f"""SELECT id,object_id,name,activity_type,activation
                      FROM rule_activities
                      WHERE campaign_id=? AND enabled=1
                        AND object_id IN ({placeholders})
                      ORDER BY id LIMIT ?""",
                (campaign_id, *object_ids, self._MAX_ACTIVITIES + 1),
            ).fetchall()
            if len(activity_rows) > self._MAX_ACTIVITIES:
                raise PlayerAdvancementError(
                    "authored advancement has too many activities"
                )
            for row in activity_rows:
                name = str(row["name"])
                if (
                    self._id(row["id"], "activity") != str(row["id"])
                    or str(row["object_id"]) not in object_ids
                    or not name.strip()
                    or len(name) > 200
                    or str(row["activity_type"]) not in self.rules.ACTIVITY_TYPES
                    or str(row["activation"]) not in self.rules.ACTIVATIONS
                ):
                    raise PlayerAdvancementError(
                        "authored advancement activity is malformed"
                    )
            activities = [
                {
                    "activity_id": str(row["id"]),
                    "object_id": str(row["object_id"]),
                    "name": str(row["name"]),
                    "activity_type": str(row["activity_type"]),
                    "activation": str(row["activation"]),
                }
                for row in activity_rows
            ]
        return {
            "grant_objects": objects,
            "resource_keys": resource_keys,
            "activities": activities,
        }

    def _status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        *,
        action: str,
    ) -> dict[str, Any]:
        actor = self._require_actor_ready_db(db, campaign_id, actor_id)
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if campaign is None:
            raise KeyError("unknown campaign")
        config = self.rules._config_db(db, campaign_id, create=False)
        current_level = int(actor["level"])
        next_level = current_level + 1 if current_level < 20 else None
        progression_row = db.execute(
            """SELECT * FROM character_progression
               WHERE campaign_id=? AND character_id=?""",
            (campaign_id, actor_id),
        ).fetchone()
        if progression_row is None:
            progression = {
                "configured": False,
                "current_level": current_level,
                "pending_level": None,
                "class_id": None,
            }
            return self._status_result(
                campaign,
                action,
                progression,
                "progression_not_configured",
                current_class=None,
                current_level=current_level,
                next_level=next_level,
                pending_level=None,
                rules_version=str(config["rules_version"]),
            )

        progression = self.world._progression_report(actor, progression_row)
        progression = {"configured": True, **progression}
        raw_class_id = progression_row["class_id"]
        try:
            class_id = (
                self._id(raw_class_id, "progression class")
                if raw_class_id is not None
                else None
            )
        except PlayerAdvancementError:
            class_id = None
        progression["class_id"] = class_id
        pending_level = (
            int(progression_row["pending_level"])
            if progression_row["pending_level"] is not None
            else None
        )
        if next_level is None:
            return self._status_result(
                campaign,
                action,
                progression,
                "maximum_level_reached",
                current_class=class_id,
                current_level=current_level,
                next_level=None,
                pending_level=pending_level,
                rules_version=str(config["rules_version"]),
            )
        if pending_level is None or pending_level < next_level:
            return self._status_result(
                campaign,
                action,
                progression,
                "no_pending_advancement",
                current_class=class_id,
                current_level=current_level,
                next_level=next_level,
                pending_level=pending_level,
                rules_version=str(config["rules_version"]),
            )
        if class_id is None:
            return self._status_result(
                campaign,
                action,
                progression,
                "progression_class_not_configured",
                current_class=None,
                current_level=current_level,
                next_level=next_level,
                pending_level=pending_level,
                rules_version=str(config["rules_version"]),
            )
        rows = db.execute(
            """SELECT * FROM rule_advancements
               WHERE campaign_id=? AND class_id=? AND level=?
                 AND rules_version IN (?, 'both')
               ORDER BY id LIMIT ?""",
            (
                campaign_id,
                class_id,
                next_level,
                config["rules_version"],
                self._MAX_ADVANCEMENT_ROWS + 1,
            ),
        ).fetchall()
        if not rows:
            return self._status_result(
                campaign,
                action,
                progression,
                "advancement_not_authored",
                current_class=class_id,
                current_level=current_level,
                next_level=next_level,
                pending_level=pending_level,
                rules_version=str(config["rules_version"]),
            )
        try:
            outcome = self._normalize_advancement_rows(db, campaign_id, rows)
        except (KeyError, TypeError, ValueError, PlayerAdvancementError):
            return self._status_result(
                campaign,
                action,
                progression,
                "advancement_definition_unavailable",
                current_class=class_id,
                current_level=current_level,
                next_level=next_level,
                pending_level=pending_level,
                rules_version=str(config["rules_version"]),
            )
        return self._status_result(
            campaign,
            action,
            progression,
            None,
            current_class=class_id,
            current_level=current_level,
            next_level=next_level,
            pending_level=pending_level,
            rules_version=str(config["rules_version"]),
            advancement={
                "class_id": class_id,
                "level": next_level,
                "rules_version": str(config["rules_version"]),
                **outcome,
                "execute": {
                    "capability": "player.advancement.interact",
                    "parameters": {"action": "advance"},
                },
            },
        )

    @staticmethod
    def _status_result(
        campaign: sqlite3.Row,
        action: str,
        progression: Mapping[str, Any],
        unavailable_reason: str | None,
        *,
        current_class: str | None,
        current_level: int,
        next_level: int | None,
        pending_level: int | None,
        rules_version: str,
        advancement: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "version": PLAYER_ADVANCEMENT_VERSION,
            "action": action,
            "available": advancement is not None,
            "progression": dict(progression),
            "entitlement": {
                "available": advancement is not None,
                "current_class": current_class,
                "current_level": current_level,
                "next_level": next_level,
                "pending_level": pending_level,
                "current_rules_version": rules_version,
                "unavailable_reason": unavailable_reason,
            },
            "advancement": dict(advancement) if advancement is not None else None,
            "unavailable_reason": unavailable_reason,
            "duration_minutes": 0,
            "revision": int(campaign["revision"]),
            "world_time": str(campaign["world_time"]),
        }

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, _execution_key = self._validate_payload(parameters)
        status = self._status_db(
            db, campaign_id, actor_id, action=action
        )
        if action == "advance" and not status["available"]:
            raise PlayerAdvancementError("advancement is not currently available")
        return {"action": action}

    def quote_duration(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> int:
        self._id(campaign_id, "campaign_id")
        self._id(actor_id, "actor_id")
        self._validate_payload(parameters)
        return 0

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise PlayerAdvancementError(
                "advancement actions require a controlled character"
            )
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, execution_key = self._validate_payload(payload)
        if action in {"options", "status"}:
            with self.e._db() as db:
                return self._status_db(db, campaign_id, actor_id, action=action)
        if not isinstance(execution_key, str) or not execution_key.strip():
            raise PlayerAdvancementError(
                "advancement mutation requires a bounded server execution key"
            )
        command_id = "player-advancement:" + _digest(execution_key)
        request_digest = _digest(
            {"actor_kind": actor_kind, "actor_id": actor_id, "action": action}
        )
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json
                   FROM player_advancement_commands
                   WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise PlayerAdvancementError(
                        "PLAYER_ADVANCEMENT_IDEMPOTENCY_CONFLICT"
                    )
                result = self.e._loads(prior["result_json"])
                result["idempotent_replay"] = True
                return result

            status = self._status_db(db, campaign_id, actor_id, action="advance")
            available = status.get("advancement")
            if not status["available"] or not isinstance(available, Mapping):
                raise PlayerAdvancementError("advancement is not currently available")
            applied = self.rules.apply_advancement_db(
                db,
                campaign_id,
                "character",
                actor_id,
                str(available["class_id"]),
                int(available["level"]),
            )
            after_actor = self.e._get_character_db(db, campaign_id, actor_id)
            after_row = db.execute(
                """SELECT * FROM character_progression
                   WHERE campaign_id=? AND character_id=?""",
                (campaign_id, actor_id),
            ).fetchone()
            campaign = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            result = {
                "version": PLAYER_ADVANCEMENT_VERSION,
                "action": "advance",
                "success": True,
                "advancement": {
                    "class_id": str(applied["class_id"]),
                    "level": int(applied["level"]),
                    "rules_version": str(available["rules_version"]),
                    "granted_objects": list(available["grant_objects"]),
                    "resources": list(available["resource_keys"]),
                    "newly_available_activities": list(available["activities"]),
                },
                "progression": {
                    "configured": True,
                    **self.world._progression_report(after_actor, after_row),
                },
                "duration_minutes": 0,
                "revision": int(campaign["revision"]),
                "world_time": str(campaign["world_time"]),
                "idempotent_replay": False,
            }
            db.execute(
                """INSERT INTO player_advancement_commands(
                       campaign_id,command_id,request_digest,actor_id,action,
                       result_json,revision,world_time,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    command_id,
                    request_digest,
                    actor_id,
                    action,
                    _json(result),
                    int(campaign["revision"]),
                    str(campaign["world_time"]),
                    self.e._now(),
                ),
            )
            return result

    def project_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        return self.dispatch(
            campaign_id,
            actor_kind="character",
            actor_id=actor_id,
            payload={"action": "options"},
        )


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("advancement actions require a controlled character")


def _resolve_advancement(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    try:
        with engine._db() as db:
            return PlayerAdvancementKernel(engine).validate_references_db(
                db, campaign_id, actor_id, parameters
            )
    except (KeyError, PermissionError, TypeError, ValueError) as exc:
        raise ActionContractError(
            "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
        ) from exc


def _quote_advancement(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    return PlayerAdvancementKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )


def _execute_advancement(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    return PlayerAdvancementKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_advancement(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str
) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    return PlayerAdvancementKernel(engine).project_for_actor(campaign_id, actor_id)


ADVANCEMENT_PROVIDER = PublicActionProvider(
    capability_id="player.advancement.interact",
    version="5.7.0",
    domain="rules",
    mode="SIMULATED",
    contract_type=AdvancementContract,
    reference_resolver_name="player.advancement.resolve",
    time_quote_name="player.advancement.quote",
    executor_name="player.advancement.execute",
    context_projection_name="player.advancement.project",
    reference_resolver=_resolve_advancement,
    time_quote=_quote_advancement,
    executor=_execute_advancement,
    context_projector=_project_advancement,
    discovery=DiscoveryProjection(
        description=(
            "Inspect or apply the selected character's next earned, fully authored "
            "class advancement."
        ),
        discovery=(
            "Use options or status. advance accepts no XP, class, level, grant, "
            "resource, or activity input; every outcome is server-derived from the "
            "pending progression entitlement and active authored rules version."
        ),
        projection=(
            "Return only the selected character's progression status and the bounded "
            "public names and kinds of grants and activities in the exact next level."
        ),
        time=(
            "Reading and applying an already earned advancement consumes no world time."
        ),
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=889,
    write_domains=(
        "characters",
        "character_progression",
        "events",
        "player_advancement_commands",
        "rule_actor_objects",
        "rule_resources",
        "rules_config",
    ),
    metadata={"discovery_entry_actions": ("options",)},
)


__all__ = [
    "ADVANCEMENT_PROVIDER",
    "AdvancementContract",
    "PLAYER_ADVANCEMENT_SCHEMA",
    "PLAYER_ADVANCEMENT_VERSION",
    "PlayerAdvancementError",
    "PlayerAdvancementKernel",
]
