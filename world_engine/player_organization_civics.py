"""Association donations and lawful approval of local civic service projects."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .action_errors import ActionContractError
from .civic_policy import CivicPolicyKernel
from .civic_projects import CivicProjectKernel
from .economy import EconomyKernel
from .player_organizations import PlayerOrganizationError, PlayerOrganizationKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .simulation import SimulationKernel
from .state_formation import STATE_ACTIONS, StateFormationKernel

PLAYER_ORGANIZATION_CIVIC_VERSION = "WE-PLAYER-ORGANIZATION-CIVICS-1.0"
CIVIC_DONATION_MINUTES = 5

PLAYER_ORGANIZATION_CIVIC_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_organization_civic_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('donate_money','donate_item')),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,actor_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES factions(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_player_organization_civic_location
    ON player_organization_civic_commands(campaign_id,location_id,world_time);
CREATE TABLE IF NOT EXISTS player_civic_project_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_civic_policy_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_civic_endorsements (
    campaign_id TEXT NOT NULL, faction_id TEXT NOT NULL, location_id TEXT NOT NULL,
    bill_digest TEXT NOT NULL, npc_id TEXT NOT NULL, revision INTEGER NOT NULL,
    PRIMARY KEY(campaign_id,faction_id,location_id,bill_digest,npc_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_civic_petitions (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    bill_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id,location_id,bill_digest,actor_id),
    FOREIGN KEY(campaign_id,actor_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,faction_id) REFERENCES factions(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);
"""


class PlayerOrganizationCivicError(ValueError):
    """Stable error at the player-to-civic-ledger boundary."""


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_default=True, allow_inf_nan=False)


class _CivicOptions(_ContractModel):
    action: Literal["options"]


class _CivicDonateMoney(_ContractModel):
    action: Literal["donate_money"]
    faction_id: Identifier
    currency_key: Identifier
    amount: Annotated[float, Field(gt=0, le=1_000_000_000)]


class _CivicDonateItem(_ContractModel):
    action: Literal["donate_item"]
    faction_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)]


class _CivicApproveProject(_ContractModel):
    action: Literal["approve_project"]
    faction_id: Identifier
    candidate_id: Identifier


class _CivicPolicy(_ContractModel):
    action: Literal["enact_law", "negotiate", "petition", "campaign", "establish_state", "accept_dependency", "recognize_rivalry"]
    faction_id: Identifier
    candidate_id: Identifier


OrganizationCivicContract = Annotated[
    _CivicOptions | _CivicDonateMoney | _CivicDonateItem | _CivicApproveProject | _CivicPolicy,
    Field(discriminator="action"),
]


class PlayerOrganizationCivicKernel:
    """Resolve civic interactions through existing association and settlement owners."""

    _FIELDS: ClassVar[dict[str, frozenset[str]]] = {
        "options": frozenset(),
        "donate_money": frozenset({"faction_id", "currency_key", "amount"}),
        "donate_item": frozenset({"faction_id", "item_id", "qty"}),
        "approve_project": frozenset({"faction_id", "candidate_id"}),
        "enact_law": frozenset({"faction_id", "candidate_id"}),
        "negotiate": frozenset({"faction_id", "candidate_id"}),
        "campaign": frozenset({"faction_id", "candidate_id"}),
        "petition": frozenset({"faction_id", "candidate_id"}),
        **dict.fromkeys(STATE_ACTIONS, frozenset({"faction_id", "candidate_id"})),
    }

    def __init__(self, engine: Any):
        self.e = engine
        self.organizations = PlayerOrganizationKernel(engine)
        self.economy = EconomyKernel(engine)
        self.projects = CivicProjectKernel(engine)
        self.policies = CivicPolicyKernel(engine)
        self.states = StateFormationKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for line in PLAYER_ORGANIZATION_CIVIC_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():  # pragma: no cover - static schema guard
            raise RuntimeError("incomplete player organization civic schema statement")

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerOrganizationCivicError(f"{field} must be a canonical identifier") from exc

    @staticmethod
    def _positive(value: Any, field: str, maximum: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PlayerOrganizationCivicError(f"{field} must be a positive finite number")
        result = float(value)
        if not math.isfinite(result) or not 0 < result <= maximum:
            raise PlayerOrganizationCivicError(f"{field} must be a positive finite number")
        return result

    def _validate_payload(self, payload: Mapping[str, Any]) -> tuple[str, dict[str, Any], str | None]:
        if not isinstance(payload, Mapping):
            raise TypeError("organization civic parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if action not in self._FIELDS:
            raise PlayerOrganizationCivicError("organization civic action is not supported")
        if set(values) != self._FIELDS[action]:
            raise PlayerOrganizationCivicError("organization civic parameters are not exact")
        if action != "options":
            values["faction_id"] = self._id(values["faction_id"], "faction_id")
        if action == "donate_money":
            values["currency_key"] = self._id(values["currency_key"], "currency_key")
            values["amount"] = self._positive(values["amount"], "amount", 1_000_000_000)
        if action == "donate_item":
            values["item_id"] = self._id(values["item_id"], "item_id")
            values["qty"] = self._positive(values["qty"], "qty", 1_000_000)
        if "candidate_id" in values:
            values["candidate_id"] = self._id(values["candidate_id"], "candidate_id")
        if execution_key is not None and (
            not isinstance(execution_key, str) or not execution_key.strip() or len(execution_key) > 512
        ):
            raise PlayerOrganizationCivicError("_server_execution_key must be bounded non-empty text")
        return action, values, execution_key

    def _recipient_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        faction_id: str,
    ) -> tuple[sqlite3.Row, dict[str, Any], str, str]:
        """Authorize only an association leader at its founded, controlled home."""
        actor = self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        _profile, scope = self.organizations._require_leader_db(db, campaign_id, faction_id, actor_id)
        location_id = str(actor["location"])
        if location_id != str(scope["location_id"]):
            raise PlayerOrganizationCivicError("civic contribution is only available at the association home settlement")
        location = db.execute(
            "SELECT id FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)
        ).fetchone()
        control = db.execute(
            """SELECT controller_faction_id,control,occupation_state
                 FROM politics_territorial_control
                 WHERE campaign_id=? AND location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        if (
            location is None
            or control is None
            or not control["controller_faction_id"]
            or str(control["occupation_state"]) != "controlled"
            or float(control["control"]) <= 0
        ):
            raise PlayerOrganizationCivicError("no accountable local civic ledger is available")
        # The controller must still name an actual faction.  The controller is
        # never caller-selected or projected as a donation target.
        controller = db.execute(
            "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, str(control["controller_faction_id"])),
        ).fetchone()
        if controller is None:
            raise PlayerOrganizationCivicError("no accountable local civic ledger is available")
        return actor, scope, location_id, str(control["controller_faction_id"])

    def _require_donation_item_db(self, db, campaign_id, values):
        if not self.organizations._public_stock_db(
            db, campaign_id, "faction", values["faction_id"], values["item_id"]
        ).fetchone():
            raise PlayerOrganizationCivicError("civic contribution item is unavailable")

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, _key = self._validate_payload(parameters)
        if action == "options":
            self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        elif action == "approve_project":
            self._project_db(db, campaign_id, actor_id, values)
        elif action in {"enact_law", "negotiate", "petition", "campaign"} | STATE_ACTIONS:
            self._policy_db(db, campaign_id, actor_id, action, values)
        else:
            self._recipient_db(db, campaign_id, actor_id, str(values["faction_id"]))
            if action == "donate_item":
                self._require_donation_item_db(db, campaign_id, values)
        return {"action": action, **values}

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
        # Planning stays read-only; executable mutations revalidate after the
        # server-owned elapsed interval within their write transaction.
        action, _values, _key = self._validate_payload(parameters)
        self._id(campaign_id, "campaign_id")
        self._id(actor_id, "actor_id")
        return 30 if action == "campaign" else CIVIC_DONATION_MINUTES if action in {"donate_money", "donate_item"} else 0

    def _project_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, values: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], datetime]:
        actor = self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        when = datetime.fromisoformat(self.organizations._world_time_db(db, campaign_id))
        for offer, scope, candidate in self.projects.candidates_db(db, campaign_id, actor_id, str(actor["location"]), when):
            if (offer["faction_id"], offer["candidate_id"]) == (values["faction_id"], values["candidate_id"]):
                return offer, scope, candidate, when
        raise PlayerOrganizationCivicError("civic project is unavailable")

    def _policy_db(self, db, campaign_id, actor_id, action, values):
        actor = self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        when = datetime.fromisoformat(self.organizations._world_time_db(db, campaign_id))
        provider = self.states if action in STATE_ACTIONS else self.policies
        for offer, details in provider.offers_db(db, campaign_id, actor_id, str(actor["location"]), when):
            if (offer["action"], offer["faction_id"], offer["candidate_id"]) == (action, values["faction_id"], values["candidate_id"]):
                return offer, details, when
        raise PlayerOrganizationCivicError("civic policy is unavailable")

    def _approve_project_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, values: Mapping[str, Any], command_id: str,
    ) -> dict[str, Any]:
        offer, scope, candidate, when = self._project_db(db, campaign_id, actor_id, values)
        revision = self.e._next_revision(db, campaign_id)

        def emit(event_type, summary, event_payload, region, event_time, **visibility):
            if event_type == "settlement_founding_started":
                summary = "A new settlement founding project started."
                event_payload = {"project_id": event_payload["project_id"], "location_id": region}
            self.e._insert_event(
                db, campaign_id, revision, event_type, summary, region=region, actor_id=actor_id,
                payload=event_payload, world_time_override=event_time.isoformat(), **visibility,
            )

        domain = scope["domain"]
        decision_key = command_id if domain == "settlement" else f"civic:{command_id[-40:]}"
        result = self.projects.civilization._adapter(domain).execute_db(
            db, campaign_id, scope, candidate, revision=revision, when=when, decision_key=decision_key, emit=emit,
        )
        if candidate["kind"] in {"found_settlement", "build_road"}:
            # The Politics context also projects project names at the source.
            # The founding contract keeps the actual destination for completion.
            db.execute(
                "UPDATE politics_projects SET name=? WHERE campaign_id=? AND id=?",
                (offer["name"], campaign_id, result["project_id"]),
            )
        if result["status"] == "adopted":
            outcome = {"status": "adopted", "adoption_id": result["adoption_id"], "producer_count": result["producer_count"]}
        elif result["status"] == "formed":
            outcome = {"status": "formed", "organization_id": result["organization"]["faction_id"]}
        elif domain == "research":
            arguments = candidate["arguments"]
            program_id = arguments["metadata"]["civilization_research"]["program_id"]
            program = next(row for row in scope["policy"]["programs"] if self.e._clean_id(row["id"]) == program_id)
            if str(program.get("visibility", "private")).lower() == "private":
                db.execute("UPDATE politics_projects SET name=? WHERE campaign_id=? AND id=?",
                           ("Local research project", campaign_id, arguments["project_id"]))
            outcome = {"project_id": arguments["project_id"], "project_status": "active"}
        else:
            outcome = {"project_id": result["project_id"], "project_status": result["project_status"]}
        if "reconstruction" in offer:
            project_id = result["project_id"]
            metadata = self.e._loads(db.execute("SELECT metadata_json FROM politics_projects WHERE campaign_id=? AND id=?",
                                               (campaign_id, project_id)).fetchone()[0])
            metadata["civic_reconstruction"] = offer["reconstruction"]
            db.execute("UPDATE politics_projects SET name=?,metadata_json=? WHERE campaign_id=? AND id=?",
                       (offer["name"], self.e._dumps(metadata), campaign_id, project_id))
            outcome["reconstruction"] = offer["reconstruction"]
        return {
            "version": PLAYER_ORGANIZATION_CIVIC_VERSION,
            "action": "approve_project",
            "success": True,
            "faction_id": offer["faction_id"],
            "location_id": offer["location_id"],
            "candidate_id": offer["candidate_id"],
            **outcome,
            "duration_minutes": 0,
            "revision": revision,
        }

    def _options_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> dict[str, Any]:
        actor = self.organizations._require_actor_ready_db(db, campaign_id, actor_id)
        rows = db.execute(
            """SELECT m.faction_id
                 FROM organization_memberships AS m
                 JOIN organization_roles AS r
                   ON r.campaign_id=m.campaign_id AND r.faction_id=m.faction_id
                  AND r.id='founder' AND r.holder_kind='character' AND r.holder_id=m.actor_id
                 WHERE m.campaign_id=? AND m.actor_kind='character' AND m.actor_id=?
                   AND m.status='active'
                 ORDER BY m.faction_id LIMIT 32""",
            (campaign_id, actor_id),
        ).fetchall()
        associations: list[dict[str, Any]] = []
        for row in rows:
            faction_id = str(row["faction_id"])
            try:
                profile, scope = self.organizations._require_leader_db(db, campaign_id, faction_id, actor_id)
            except (KeyError, PermissionError, PlayerOrganizationError):
                continue
            if str(scope["location_id"]) != str(actor["location"]):
                continue
            associations.append({"faction_id": faction_id, "name": str(profile["faction_name"])})
        civic_available = False
        if associations:
            try:
                self._recipient_db(db, campaign_id, actor_id, str(associations[0]["faction_id"]))
                civic_available = True
            except (KeyError, PermissionError, PlayerOrganizationError, PlayerOrganizationCivicError):
                pass
        when = datetime.fromisoformat(self.organizations._world_time_db(db, campaign_id))
        projects = [offer for offer, _scope, _candidate in self.projects.candidates_db(
            db, campaign_id, actor_id, str(actor["location"]), when,
        )]
        policies = [offer for offer, _details in self.policies.offers_db(
            db, campaign_id, actor_id, str(actor["location"]), when,
        )]
        policies.extend(offer for offer, _details in self.states.offers_db(db, campaign_id, actor_id, str(actor["location"]), when))
        return {
            "version": PLAYER_ORGANIZATION_CIVIC_VERSION,
            "action": "options",
            "available": civic_available or bool(projects) or bool(policies),
            "associations": associations if civic_available else [],
            **({"projects": projects} if projects else {}),
            **({"policies": policies} if policies else {}),
            "duration_minutes": 0,
        }

    def _store_receipt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        command_id: str,
        request_digest: str,
        actor_id: str,
        faction_id: str,
        location_id: str,
        action: str,
        result: Mapping[str, Any],
    ) -> None:
        campaign = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        db.execute(
            """INSERT INTO player_organization_civic_commands(
                   campaign_id,command_id,request_digest,actor_id,faction_id,location_id,
                   action,result_json,revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id, command_id, request_digest, actor_id, faction_id, location_id,
                action, _json(dict(result)), int(campaign["revision"]), str(campaign["world_time"]), self.e._now(),
            ),
        )

    def _donate_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        action: str,
        values: Mapping[str, Any],
        command_id: str,
    ) -> dict[str, Any]:
        faction_id = str(values["faction_id"])
        _actor, _scope, location_id, controller_faction_id = self._recipient_db(
            db, campaign_id, actor_id, faction_id
        )
        # Time, all cascades, the revalidation, and the eventual transfer are
        # one transaction.  A changed actor/leader/control state rolls the
        # elapsed time back instead of donating to a new authority silently.
        campaign = SimulationKernel(self.e).advance_db(
            db, campaign_id, CIVIC_DONATION_MINUTES,
            reason="A player-led association delivered resources to its home settlement.",
        )
        _actor, _scope, after_location, after_controller_faction_id = self._recipient_db(
            db, campaign_id, actor_id, faction_id
        )
        if (
            after_location != location_id
            or after_controller_faction_id != controller_faction_id
        ):
            raise PlayerOrganizationCivicError("local civic recipient changed during contribution")
        revision = int(campaign["revision"])
        if action == "donate_money":
            self.economy._transfer_balance_db(
                db, campaign_id, "faction", faction_id, "location", location_id,
                str(values["currency_key"]), float(values["amount"]),
            )
            contribution = {"kind": "currency", "key": str(values["currency_key"]), "amount": float(values["amount"])}
        else:
            self._require_donation_item_db(db, campaign_id, values)
            self.economy._adjust_inventory_db(
                db, campaign_id, "faction", faction_id, str(values["item_id"]), -float(values["qty"])
            )
            self.economy._adjust_inventory_db(
                db, campaign_id, "location", location_id, str(values["item_id"]), float(values["qty"])
            )
            contribution = {"kind": "item", "item_id": str(values["item_id"]), "qty": float(values["qty"])}
        self.e._insert_event(
            db, campaign_id, revision, "civic_donation",
            "A local association donated resources to the settlement.",
            region=location_id, actor_id=actor_id,
            payload={"faction_id": faction_id, "location_id": location_id, "contribution": contribution},
            world_time_override=str(campaign["world_time"]),
            sensitivity="PUBLIC",
        )
        return {
            "version": PLAYER_ORGANIZATION_CIVIC_VERSION,
            "action": action,
            "success": True,
            "faction_id": faction_id,
            "location_id": location_id,
            "contribution": contribution,
            "duration_minutes": CIVIC_DONATION_MINUTES,
            "revision": revision,
        }

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character":
            raise PlayerOrganizationCivicError("organization civic actions require actor_kind=character")
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, execution_key = self._validate_payload(payload)
        if action == "options":
            with self.e._db() as db:
                return self._options_db(db, campaign_id, actor_id)
        if not isinstance(execution_key, str) or not execution_key.strip():
            raise PlayerOrganizationCivicError("organization civic mutations require a bounded server execution key")
        command_id = "player-organization-civic:" + _digest(execution_key)
        request_digest = _digest({"actor_kind": actor_kind, "actor_id": actor_id, "action": action, "parameters": values})
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json FROM player_organization_civic_commands WHERE campaign_id=? AND command_id=?
                   UNION ALL
                   SELECT request_digest,result_json FROM player_civic_project_commands WHERE campaign_id=? AND command_id=?
                   UNION ALL
                   SELECT request_digest,result_json FROM player_civic_policy_commands WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id, campaign_id, command_id, campaign_id, command_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise PlayerOrganizationCivicError("PLAYER_ORGANIZATION_CIVIC_IDEMPOTENCY_CONFLICT")
                return self.e._loads(prior["result_json"])
            if action == "approve_project":
                result = self._approve_project_db(db, campaign_id, actor_id, values, command_id)
                db.execute(
                    "INSERT INTO player_civic_project_commands(campaign_id,command_id,request_digest,result_json) VALUES(?,?,?,?)",
                    (campaign_id, command_id, request_digest, _json(result)),
                )
                return result
            if action in {"enact_law", "negotiate", "petition", "campaign"} | STATE_ACTIONS:
                offer, details, when = self._policy_db(db, campaign_id, actor_id, action, values)
                if action == "campaign":
                    SimulationKernel(self.e).advance_db(db, campaign_id, 30, reason="Canvass for a local bill")
                    offer, details, when = self._policy_db(db, campaign_id, actor_id, action, values)
                revision = self.e._next_revision(db, campaign_id)
                provider = self.states if action in STATE_ACTIONS else self.policies
                outcome = provider.execute_db(db, campaign_id, actor_id, offer, details, command_id, when, revision)
                result = {"version": PLAYER_ORGANIZATION_CIVIC_VERSION, "success": True, "action": action,
                          **values, "location_id": offer["location_id"], "duration_minutes": 30 if action == "campaign" else 0,
                          "revision": revision, **outcome}
                db.execute(
                    "INSERT INTO player_civic_policy_commands(campaign_id,command_id,request_digest,result_json) VALUES(?,?,?,?)",
                    (campaign_id, command_id, request_digest, _json(result)),
                )
                return result
            # Resolve before advancing time, then execute performs the required
            # after-time revalidation before touching either ledger.
            self.validate_references_db(db, campaign_id, actor_id, {"action": action, **values})
            result = self._donate_db(db, campaign_id, actor_id, action, values, command_id)
            self._store_receipt_db(
                db, campaign_id, command_id, request_digest, actor_id,
                str(values["faction_id"]), str(result["location_id"]), action, result,
            )
            return result


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("organization civic actions require a controlled character")


def _resolve_civic(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    try:
        with engine._db() as db:
            return PlayerOrganizationCivicKernel(engine).validate_references_db(db, campaign_id, actor_id, parameters)
    except (KeyError, PermissionError, PlayerOrganizationError, PlayerOrganizationCivicError) as exc:
        # The public reference stage deliberately does not distinguish a
        # private, foreign, stale, or currently unavailable civic target.
        raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE", stage="availability") from exc


def _quote_civic(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    return PlayerOrganizationCivicKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_civic(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    return PlayerOrganizationCivicKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_civic(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return _execute_civic(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


ORGANIZATION_CIVIC_PROVIDER = PublicActionProvider(
    capability_id="player.organization_civic.interact",
    version="5.7.0",
    domain="organizations",
    mode="SIMULATED",
    contract_type=OrganizationCivicContract,
    reference_resolver_name="player.organization_civic.resolve",
    time_quote_name="player.organization_civic.quote",
    executor_name="player.organization_civic.execute",
    context_projection_name="player.organization_civic.project",
    reference_resolver=_resolve_civic,
    time_quote=_quote_civic,
    executor=_execute_civic,
    context_projector=_project_civic,
    discovery=DiscoveryProjection(
        description="Donate association resources, file a local petition, or use the local polity office to approve projects, laws and treaty responses.",
        discovery="Use options at your current settlement. For an offered project or policy, copy its action, faction_id and candidate_id.",
        projection="Show eligible donations and petitions, plus the local officeholder's construction, development, law and treaty choices.",
        time="Campaigning takes 30 minutes. Options and office decisions take zero minutes. Each accepted donation advances five minutes and revalidates authority before transfer.",
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=891,
    write_domains=("events", "inventories", "owner_balances", "player_organization_civic_commands",
                   "player_civic_project_commands", "politics_commitments", "politics_projects", "world_time",
                   "player_civic_policy_commands", "player_civic_petitions", "player_civic_endorsements", "justice_jurisdiction_policies", "politics_proposals", "politics_territorial_control",
                   "politics_wars", "politics_treaties", "politics_treaty_parties", "politics_treaty_clauses", "politics_obligations",
                   "civilization_adoptions", "economy_producers", "politics_action_receipts", "factions",
                   "organization_profiles", "organization_memberships", "organization_roles", "faction_relations"),
)


__all__ = [
    "CIVIC_DONATION_MINUTES",
    "ORGANIZATION_CIVIC_PROVIDER",
    "PLAYER_ORGANIZATION_CIVIC_VERSION",
    "OrganizationCivicContract",
    "PlayerOrganizationCivicError",
    "PlayerOrganizationCivicKernel",
]
