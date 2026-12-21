"""Player sovereign commands over the existing civilization polity adapter.

This module owns no force, resource, route, war, raid, loss, or territory
ledger.  A controlled character may select only a currently eligible candidate
from an explicitly player-commanded polity policy.  The civilization polity
adapter derives every argument, revalidates it, and delegates mutation to the
canonical Politics authority.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .action_errors import ActionContractError
from .civilization import CivilizationKernel
from .civilization_polities import POLITY_CONTRACT, CivilizationPolityKernel
from .player_organizations import PlayerOrganizationError, PlayerOrganizationKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .warfare_logistics import LOGISTICS_KEY, WarfareLogisticsKernel


PLAYER_ORGANIZATION_WARFARE_VERSION = "WE-PLAYER-ORGANIZATION-WARFARE-1.0"
PLAYER_ORGANIZATION_WARFARE_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_organization_warfare_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('take_command','release_command','issue_order')),
    candidate_id TEXT,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,actor_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,scope_id)
        REFERENCES civilization_scopes(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_player_organization_warfare_scope
    ON player_organization_warfare_commands(campaign_id,scope_id,world_time);
"""


class PlayerOrganizationWarfareError(ValueError):
    """Stable error at the character-to-sovereign-command boundary."""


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


Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, validate_default=True, allow_inf_nan=False
    )


class _WarfareOptions(_ContractModel):
    action: Literal["options"]


class _WarfareIssueOrder(_ContractModel):
    action: Literal["issue_order"]
    scope_id: Identifier
    candidate_id: Identifier


class _WarfareTakeCommand(_ContractModel):
    action: Literal["take_command"]
    scope_id: Identifier


class _WarfareReleaseCommand(_ContractModel):
    action: Literal["release_command"]
    scope_id: Identifier


OrganizationWarfareContract = Annotated[
    _WarfareOptions
    | _WarfareTakeCommand
    | _WarfareReleaseCommand
    | _WarfareIssueOrder,
    Field(discriminator="action"),
]


class PlayerOrganizationWarfareKernel:
    """Authorize a real sovereign and execute one policy-derived order."""

    _FIELDS = {
        "options": frozenset(),
        "take_command": frozenset({"scope_id"}),
        "release_command": frozenset({"scope_id"}),
        "issue_order": frozenset({"scope_id", "candidate_id"}),
    }
    _DETAIL_FIELDS = {
        "polity.force.mobilize": (
            "force_id", "name", "location_id", "source_cohort_id", "manpower",
            "force_type", "readiness", "morale", "currency_key",
            "currency_cost", "supply_item_id", "supply_qty",
        ),
        "polity.force.deploy": (
            "force_id", "destination_location_id", "route_id", "supply_cost",
        ),
        "polity.war.declare": (
            "war_id", "defender_faction_id", "casus_belli_kind",
            "casus_belli_id", "goals", "force_id", "minimum_force_manpower",
            "currency_key", "minimum_treasury",
        ),
        "polity.raid.plan": (
            "raid_id", "target_faction_id", "force_id", "origin_location_id",
            "target_location_id", "route_id", "supply_item_id", "supply_qty",
        ),
        "polity.raid.resolve": (
            "raid_id", "war_id", "attacker_force_id", "defender_force_id",
            "target_location_id", "due_world_time",
        ),
        "polity.raid.defend": ("raid_id", "war_id", "attacker_force_id", "defender_force_id",
                              "target_location_id", "due_world_time"),
        "polity.siege.plan": ("raid_id", "force_id", "target_location_id", "route_id", "supply_item_id", "supply_qty"),
        "polity.force.resupply": ("force_id", "location_id", "resource_key", "amount"),
        "polity.force.equip": ("force_id", "location_id", "resource_key", "amount"),
        "polity.force.pay": ("force_id", "location_id", "resource_key", "amount", "paid_through"),
        "polity.territory.garrison": ("war_id", "force_id", "location_id", "control", "supply_qty"),
        "polity.territory.occupy": (
            "war_id", "force_id", "location_id", "control",
        ),
    }

    def __init__(self, engine: Any):
        self.e = engine
        self.organizations = PlayerOrganizationKernel(engine)
        self.polities = CivilizationPolityKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for line in PLAYER_ORGANIZATION_WARFARE_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():  # pragma: no cover - static schema guard
            raise RuntimeError("incomplete player organization warfare schema statement")

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerOrganizationWarfareError(
                f"{field} must be a canonical identifier"
            ) from exc

    def _validate_payload(
        self, payload: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any], str | None]:
        if not isinstance(payload, Mapping):
            raise TypeError("organization warfare parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if action not in self._FIELDS:
            raise PlayerOrganizationWarfareError(
                "organization warfare action is not supported"
            )
        if set(values) != self._FIELDS[action]:
            raise PlayerOrganizationWarfareError(
                "organization warfare parameters are not exact"
            )
        if action in {"take_command", "release_command", "issue_order"}:
            values["scope_id"] = self._id(values["scope_id"], "scope_id")
        if action == "issue_order":
            values["candidate_id"] = self._id(
                values["candidate_id"], "candidate_id"
            )
        if execution_key is not None and (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise PlayerOrganizationWarfareError(
                "_server_execution_key must be bounded non-empty text"
            )
        return str(action), values, execution_key

    def _scope_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        scope_id: str,
    ) -> tuple[dict[str, Any], str, str, str]:
        """Require selected-character sovereignty, not generic group leadership."""
        self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        row = db.execute(
            """SELECT s.*,p.state_json AS profile_state_json
                 FROM civilization_scopes AS s
                 JOIN organization_profiles AS p
                   ON p.campaign_id=s.campaign_id AND p.faction_id=s.faction_id
                  AND p.kind='polity' AND p.status='active'
                 JOIN factions AS f
                   ON f.campaign_id=s.campaign_id AND f.id=s.faction_id
                  AND f.leader_id=?
                 WHERE s.campaign_id=? AND s.id=? AND s.domain='strategy' AND s.enabled=1""",
            (actor_id, campaign_id, scope_id),
        ).fetchone()
        if row is None:
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        faction_id = str(row["faction_id"])
        profile_state = self.e._loads(row["profile_state_json"] or "{}")
        polity_state = (
            profile_state.get("civilization_polity")
            if isinstance(profile_state, Mapping)
            else None
        )
        if (
            not isinstance(polity_state, Mapping)
            or polity_state.get("contract") != POLITY_CONTRACT
        ):
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        role_id = polity_state.get("government_role_id")
        if role_id is not None:
            role_id = self._id(role_id, "government_role_id")
        government = db.execute(
            """SELECT 1 FROM organization_roles AS r
                 JOIN organization_memberships AS m
                   ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
                  AND m.actor_kind='character' AND m.actor_id=r.holder_id
                  AND m.status='active'
                 WHERE r.campaign_id=? AND r.faction_id=?
                   AND (? IS NULL OR r.id=?)
                   AND r.holder_kind='character' AND r.holder_id=?
                   AND json_valid(r.state_json)
                   AND json_extract(r.state_json,'$.government')=1
                 LIMIT 1""",
            (campaign_id, faction_id, role_id, role_id, actor_id),
        ).fetchone()
        if government is None:
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        try:
            policy = self.e._loads(row["policy_json"])
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise PlayerOrganizationWarfareError(
                "sovereign command policy is invalid"
            ) from exc
        if (
            not isinstance(policy, Mapping)
            or set(policy) != {"polity"}
            or not isinstance(policy.get("polity"), Mapping)
            or _digest(dict(policy)) != str(row["policy_digest"])
        ):
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        location_id = str(row["location_id"])
        control = db.execute(
            """SELECT 1 FROM politics_territorial_control
                 WHERE campaign_id=? AND location_id=?
                   AND controller_faction_id=? AND occupation_state='controlled'
                   AND control>0""",
            (campaign_id, location_id, faction_id),
        ).fetchone()
        if control is None:
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        scope = {
            "id": str(row["id"]),
            "domain": "strategy",
            "faction_id": faction_id,
            "location_id": location_id,
            "policy": dict(policy["polity"]),
        }
        command_mode = scope["policy"].get("command_mode", "autonomous")
        if command_mode not in {"autonomous", "player"}:
            raise PlayerOrganizationWarfareError(
                "sovereign command is not available"
            )
        return scope, faction_id, str(row["generation"]), str(command_mode)

    @classmethod
    def _has_military_policy(cls, scope: Mapping[str, Any]) -> bool:
        allowed = scope["policy"].get("allowed_kinds")
        return (
            isinstance(allowed, list)
            and any(kind in cls._DETAIL_FIELDS for kind in allowed)
        )

    @classmethod
    def _public_candidate(cls, candidate: Mapping[str, Any]) -> dict[str, Any]:
        kind = str(candidate["kind"])
        arguments = candidate["arguments"]
        allowed = cls._DETAIL_FIELDS.get(kind, ())
        details = {
            key: arguments[key]
            for key in allowed
            if key in arguments
        }
        if kind == "polity.siege.plan":
            details["siege_hours"] = arguments["metadata"]["civilization_polity"]["siege_hours"]
        if kind == "polity.force.mobilize" and LOGISTICS_KEY in arguments.get("metadata", {}):
            terms = arguments["metadata"][LOGISTICS_KEY]["terms"]
            details.update(daily_rations=terms["daily_rations"], daily_pay=terms["daily_pay"],
                           pay_currency=terms["currency_key"])
        labels = {
            "polity.force.mobilize": "Mobilize an authored force",
            "polity.force.deploy": "Deploy an owned force",
            "polity.war.declare": "Declare an authorized war",
            "polity.raid.plan": "Plan a supplied raid",
            "polity.raid.resolve": "Resolve a due aggregate battle",
            "polity.raid.defend": "Defend against a due offensive",
            "polity.siege.plan": "Start a supplied siege",
            "polity.force.resupply": "Resupply the force",
            "polity.force.equip": "Issue equipment to the force",
            "polity.force.pay": "Pay the force",
            "polity.territory.garrison": "Support the occupation garrison",
            "polity.territory.occupy": "Occupy an eligible war-goal location",
        }
        return {
            "candidate_id": str(candidate["id"]),
            "kind": kind,
            "label": labels.get(kind, "Issue an authored sovereign order"),
            "score": float(candidate["score"]),
            "details": details,
            "duration_minutes": 0,
        }

    def _force_status_db(self, db, campaign_id, faction_id, when):
        logistics = WarfareLogisticsKernel(self.e)
        output = []
        for row in db.execute(
            """SELECT * FROM politics_forces WHERE campaign_id=? AND faction_id=?
                 AND status NOT IN ('destroyed','demobilized') ORDER BY id LIMIT 16""",
            (campaign_id, faction_id),
        ):
            _, state = logistics.force_state(row)
            force = {key: row[key] for key in ("name", "location_id", "status", "manpower", "readiness", "morale",
                                              "supply_remaining", "supply_item_id")}
            force["force_id"] = row["id"]
            if state is not None:
                paid = state.get("paid_through")
                force.update(equipped=bool(state.get("equipped")),
                             paid_through=paid if paid and datetime.fromisoformat(paid) > when else None,
                             daily_rations=logistics.ration_need_db(db, campaign_id, row, state, when))
            output.append(force)
        return output

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        rows = db.execute(
            """SELECT DISTINCT s.id
                 FROM civilization_scopes AS s
                 JOIN organization_profiles AS p
                   ON p.campaign_id=s.campaign_id AND p.faction_id=s.faction_id
                  AND p.kind='polity' AND p.status='active'
                 JOIN factions AS f
                   ON f.campaign_id=s.campaign_id AND f.id=s.faction_id
                  AND f.leader_id=?
                 JOIN organization_roles AS r
                   ON r.campaign_id=s.campaign_id AND r.faction_id=s.faction_id
                  AND r.holder_kind='character' AND r.holder_id=?
                 JOIN organization_memberships AS m
                   ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
                  AND m.actor_kind='character' AND m.actor_id=r.holder_id
                  AND m.status='active'
                 WHERE s.campaign_id=? AND s.domain='strategy' AND s.enabled=1
                   AND json_valid(r.state_json)
                   AND json_extract(r.state_json,'$.government')=1
                 ORDER BY s.id LIMIT 17""",
            (actor_id, actor_id, campaign_id),
        ).fetchall()
        campaign = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if campaign is None:
            raise KeyError("unknown campaign")
        scopes: list[dict[str, Any]] = []
        for row in rows[:16]:
            try:
                scope, faction_id, generation, command_mode = self._scope_db(
                    db, campaign_id, actor_id, str(row["id"])
                )
                if command_mode == "player":
                    candidates = self.polities.propose_player_db(
                        db, campaign_id, scope, str(campaign["world_time"])
                    )
                    available_actions = ["release_command"]
                    if candidates:
                        available_actions.append("issue_order")
                else:
                    # Run the autonomous proposal path as a read-only closed
                    # policy validation before offering the mode transition.
                    self.polities.propose_db(
                        db, campaign_id, scope, str(campaign["world_time"])
                    )
                    candidates = []
                    available_actions = (
                        ["take_command"]
                        if self._has_military_policy(scope)
                        else []
                    )
            except (
                KeyError,
                PermissionError,
                TypeError,
                ValueError,
                PlayerOrganizationError,
                PlayerOrganizationWarfareError,
            ):
                continue
            scopes.append(
                {
                    "scope_id": scope["id"],
                    "faction_id": faction_id,
                    "location_id": scope["location_id"],
                    "generation": int(generation),
                    "command_mode": command_mode,
                    "available_actions": available_actions,
                    "candidates": [self._public_candidate(item) for item in candidates],
                    "forces": self._force_status_db(db, campaign_id, faction_id, datetime.fromisoformat(campaign["world_time"])),
                }
            )
        return {
            "version": PLAYER_ORGANIZATION_WARFARE_VERSION,
            "action": "options",
            "available": any(item["available_actions"] for item in scopes),
            "scopes": scopes,
            "truncated": len(rows) > 16,
            "duration_minutes": 0,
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
        action, values, _key = self._validate_payload(parameters)
        if action == "options":
            self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
            return {"action": action}
        scope, _faction_id, _generation, command_mode = self._scope_db(
            db, campaign_id, actor_id, str(values["scope_id"])
        )
        campaign = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if campaign is None:
            raise KeyError("unknown campaign")
        if action == "take_command":
            if command_mode != "autonomous" or not self._has_military_policy(scope):
                raise PlayerOrganizationWarfareError(
                    "sovereign command mode is not available"
                )
            self.polities.propose_db(
                db, campaign_id, scope, str(campaign["world_time"])
            )
        elif action == "release_command":
            if command_mode != "player":
                raise PlayerOrganizationWarfareError(
                    "sovereign command mode is not available"
                )
            self.polities.propose_player_db(
                db, campaign_id, scope, str(campaign["world_time"])
            )
        else:
            if command_mode != "player":
                raise PlayerOrganizationWarfareError(
                    "sovereign command candidate is not available"
                )
            candidates = self.polities.propose_player_db(
                db, campaign_id, scope, str(campaign["world_time"])
            )
            if not any(item["id"] == values["candidate_id"] for item in candidates):
                raise PlayerOrganizationWarfareError(
                    "sovereign command candidate is not available"
                )
        # Reference resolution must preserve the public contract shape because
        # the router forwards the resolved object to quote and execution.
        return {"action": action, **values}

    def quote_duration(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> int:
        self._id(campaign_id, "campaign_id")
        self._id(actor_id, "actor_id")
        self._validate_payload(parameters)
        return 0

    def _store_receipt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        command_id: str,
        request_digest: str,
        actor_id: str,
        faction_id: str,
        scope_id: str,
        action: str,
        candidate_id: str | None,
        result: Mapping[str, Any],
    ) -> None:
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        db.execute(
            """INSERT INTO player_organization_warfare_commands(
                   campaign_id,command_id,request_digest,actor_id,faction_id,
                   scope_id,action,candidate_id,result_json,revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                command_id,
                request_digest,
                actor_id,
                faction_id,
                scope_id,
                action,
                candidate_id,
                _json(dict(result)),
                int(campaign["revision"]),
                str(campaign["world_time"]),
                self.e._now(),
            ),
        )

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character":
            raise PlayerOrganizationWarfareError(
                "organization warfare actions require actor_kind=character"
            )
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, execution_key = self._validate_payload(payload)
        if action == "options":
            with self.e._db() as db:
                return self._options_db(db, campaign_id, actor_id)
        if not isinstance(execution_key, str) or not execution_key.strip():
            raise PlayerOrganizationWarfareError(
                "organization warfare mutations require a bounded server execution key"
            )
        # Keep the server-owned key short enough for Politics' nested
        # ``civilization:<decision>:<operation>`` receipt identifiers.
        command_id = "player-war:" + _digest(execution_key)[:40]
        request_digest = _digest(
            {
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "action": action,
                "parameters": values,
            }
        )
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json
                     FROM player_organization_warfare_commands
                     WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise PlayerOrganizationWarfareError(
                        "PLAYER_ORGANIZATION_WARFARE_IDEMPOTENCY_CONFLICT"
                    )
                return self.e._loads(prior["result_json"])
            scope, faction_id, _generation, command_mode = self._scope_db(
                db, campaign_id, actor_id, str(values["scope_id"])
            )
            campaign = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            revision = self.e._next_revision(db, campaign_id)

            if action in {"take_command", "release_command"}:
                expected = "autonomous" if action == "take_command" else "player"
                desired = "player" if action == "take_command" else "autonomous"
                if command_mode != expected or (
                    action == "take_command" and not self._has_military_policy(scope)
                ):
                    raise PlayerOrganizationWarfareError(
                        "sovereign command mode is not available"
                    )
                if command_mode == "autonomous":
                    self.polities.propose_db(
                        db, campaign_id, scope, str(campaign["world_time"])
                    )
                else:
                    self.polities.propose_player_db(
                        db, campaign_id, scope, str(campaign["world_time"])
                    )
                settings = db.execute(
                    """SELECT cadence_minutes,enabled FROM civilization_scopes
                         WHERE campaign_id=? AND id=?""",
                    (campaign_id, str(scope["id"])),
                ).fetchone()
                if settings is None:
                    raise PlayerOrganizationWarfareError(
                        "sovereign command mode is not available"
                    )
                next_policy = dict(scope["policy"])
                next_policy["command_mode"] = desired
                configured = CivilizationKernel(self.e).configure_scope_db(
                    db,
                    campaign_id,
                    {
                        "id": scope["id"],
                        "domain": scope["domain"],
                        "faction_id": scope["faction_id"],
                        "location_id": scope["location_id"],
                        "policy": {"polity": next_policy},
                        "cadence_minutes": int(settings["cadence_minutes"]),
                        "enabled": bool(settings["enabled"]),
                    },
                    revision=revision,
                    when=datetime.fromisoformat(str(campaign["world_time"])),
                )
                result = {
                    "version": PLAYER_ORGANIZATION_WARFARE_VERSION,
                    "action": action,
                    "success": True,
                    "scope_id": scope["id"],
                    "faction_id": faction_id,
                    "command_mode": desired,
                    "duration_minutes": 0,
                    "revision": revision,
                    "configuration": configured,
                }
                self._store_receipt_db(
                    db,
                    campaign_id,
                    command_id,
                    request_digest,
                    actor_id,
                    faction_id,
                    str(scope["id"]),
                    action,
                    None,
                    result,
                )
                return result

            if command_mode != "player":
                raise PlayerOrganizationWarfareError(
                    "sovereign command candidate is not available"
                )
            candidates = self.polities.propose_player_db(
                db, campaign_id, scope, str(campaign["world_time"])
            )
            candidate = next(
                (
                    item
                    for item in candidates
                    if item["id"] == values["candidate_id"]
                ),
                None,
            )
            if candidate is None:
                raise PlayerOrganizationWarfareError(
                    "sovereign command candidate is not available"
                )

            def persist_emit(
                event_type: str,
                summary: str,
                event_payload: dict[str, Any],
                location: str | None,
                event_when,
                **event_options: Any,
            ) -> None:
                self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    event_type,
                    summary,
                    region=location,
                    payload=event_payload,
                    world_time_override=event_when.isoformat(),
                    **event_options,
                )

            result = self.polities.execute_player_db(
                db,
                campaign_id,
                scope,
                candidate,
                revision=revision,
                when=str(campaign["world_time"]),
                decision_key=command_id,
                emit=persist_emit,
            )
            result = {
                "version": PLAYER_ORGANIZATION_WARFARE_VERSION,
                "action": action,
                "success": True,
                "scope_id": scope["id"],
                "faction_id": faction_id,
                "candidate_id": str(candidate["id"]),
                "duration_minutes": 0,
                "revision": revision,
                "command": result,
            }
            self._store_receipt_db(
                db,
                campaign_id,
                command_id,
                request_digest,
                actor_id,
                faction_id,
                str(scope["id"]),
                action,
                str(candidate["id"]),
                result,
            )
            return result


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("organization warfare actions require a controlled character")


def _resolve_warfare(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    try:
        with engine._db() as db:
            return PlayerOrganizationWarfareKernel(engine).validate_references_db(
                db, campaign_id, actor_id, parameters
            )
    except (
        KeyError,
        PermissionError,
        TypeError,
        ValueError,
        PlayerOrganizationError,
        PlayerOrganizationWarfareError,
    ) as exc:
        raise ActionContractError(
            "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
        ) from exc


def _quote_warfare(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    return PlayerOrganizationWarfareKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )


def _execute_warfare(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    return PlayerOrganizationWarfareKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_warfare(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str
) -> dict[str, Any]:
    return _execute_warfare(
        engine, campaign_id, actor_kind, actor_id, {"action": "options"}
    )


ORGANIZATION_WARFARE_PROVIDER = PublicActionProvider(
    capability_id="player.organization_warfare.interact",
    version="5.7.0",
    domain="organizations",
    mode="SIMULATED",
    contract_type=OrganizationWarfareContract,
    reference_resolver_name="player.organization_warfare.resolve",
    time_quote_name="player.organization_warfare.quote",
    executor_name="player.organization_warfare.execute",
    context_projection_name="player.organization_warfare.project",
    reference_resolver=_resolve_warfare,
    time_quote=_quote_warfare,
    executor=_execute_warfare,
    context_projector=_project_warfare,
    discovery=DiscoveryProjection(
        description=(
            "A controlled sovereign may issue one currently eligible military "
            "order from an explicitly player-commanded polity policy."
        ),
        discovery=(
            "Use options. An already lawful character sovereign may take or release "
            "an authored scope's command mode; issue_order accepts exactly one "
            "returned scope_id and candidate_id. Force composition, costs, routes, "
            "war grounds, timing, losses, outcomes, and control are server-derived."
        ),
        projection=(
            "Return only the selected character's actual sovereign polity scopes, "
            "available command-mode actions, and currently eligible player-mode "
            "candidates. Association or resource leadership alone grants no "
            "military authority."
        ),
        time=(
            "Issuing an order adds no artificial command time. Existing route "
            "travel and scheduled eligibility govern later battle resolution."
        ),
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=892,
    write_domains=(
        "civilization_scopes",
        "events",
        "owner_balances",
        "inventories",
        "population_cohorts",
        "politics_action_receipts",
        "politics_commitments",
        "politics_control_events",
        "politics_force_losses",
        "politics_forces",
        "politics_raids",
        "politics_war_participants",
        "politics_wars",
        "politics_territorial_control",
        "player_organization_warfare_commands",
    ),
)


__all__ = [
    "ORGANIZATION_WARFARE_PROVIDER",
    "OrganizationWarfareContract",
    "PLAYER_ORGANIZATION_WARFARE_SCHEMA",
    "PLAYER_ORGANIZATION_WARFARE_VERSION",
    "PlayerOrganizationWarfareError",
    "PlayerOrganizationWarfareKernel",
]
