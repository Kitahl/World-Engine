"""Consent-bound incumbent appointment into one existing polity office."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .action_errors import ActionContractError
from .mechanisms import MechanismKernel
from .organizations import OrganizationKernel
from .player_organizations import PlayerOrganizationError, PlayerOrganizationKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider

ORGANIZATION_OFFICE_VERSION = "WE-ORGANIZATION-OFFICE-1.0"
MAX_OFFICE_POLICIES = 64
MAX_OFFICE_OPTIONS = 16

ORGANIZATION_OFFICE_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS organization_office_policies (
 campaign_id TEXT NOT NULL,id TEXT NOT NULL,faction_id TEXT NOT NULL,
 role_id TEXT NOT NULL,objective_id TEXT NOT NULL,recipient_id TEXT NOT NULL,
 source_event_type TEXT NOT NULL,source_region TEXT NOT NULL,
 terms_json TEXT NOT NULL,terms_digest TEXT NOT NULL,
 offer_lifetime_hours INTEGER NOT NULL CHECK(offer_lifetime_hours BETWEEN 1 AND 8760),
 base_utility REAL NOT NULL CHECK(base_utility BETWEEN -1000 AND 1000),
 enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),operator_id TEXT NOT NULL,
 updated_at TEXT NOT NULL,PRIMARY KEY(campaign_id,id),UNIQUE(campaign_id,operator_id),
 FOREIGN KEY(campaign_id,faction_id) REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE,
 FOREIGN KEY(campaign_id,faction_id,role_id) REFERENCES organization_roles(campaign_id,faction_id,id) ON DELETE CASCADE,
 FOREIGN KEY(campaign_id,recipient_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,operator_id) REFERENCES mechanism_operators(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_organization_office_policy_role
 ON organization_office_policies(campaign_id,faction_id,role_id,enabled,id);
CREATE TABLE IF NOT EXISTS organization_office_offers (
 campaign_id TEXT NOT NULL,offer_id TEXT NOT NULL,policy_id TEXT NOT NULL,
 faction_id TEXT NOT NULL,role_id TEXT NOT NULL,
 proposer_kind TEXT NOT NULL CHECK(proposer_kind='npc'),proposer_id TEXT NOT NULL,
 recipient_kind TEXT NOT NULL CHECK(recipient_kind='character'),recipient_id TEXT NOT NULL,
 transition TEXT NOT NULL CHECK(transition='incumbent_appointment'),
 terms_json TEXT NOT NULL,terms_digest TEXT NOT NULL,
 expected_holder_kind TEXT NOT NULL CHECK(expected_holder_kind='npc'),expected_holder_id TEXT NOT NULL,
 expected_profile_contract TEXT NOT NULL,source_kind TEXT NOT NULL CHECK(source_kind='event'),
 source_id TEXT NOT NULL,source_event_id INTEGER NOT NULL,source_region TEXT NOT NULL,
 expires_world_time TEXT,visibility TEXT NOT NULL CHECK(visibility='private'),
 status TEXT NOT NULL CHECK(status IN ('offered','accepted','refused','cancelled','expired')),
 created_world_time TEXT NOT NULL,responded_world_time TEXT,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,offer_id),UNIQUE(campaign_id,policy_id,source_event_id),
 FOREIGN KEY(campaign_id,policy_id) REFERENCES organization_office_policies(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,faction_id,role_id) REFERENCES organization_roles(campaign_id,faction_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,recipient_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(source_event_id) REFERENCES events(id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_organization_office_one_live_offer
 ON organization_office_offers(campaign_id,faction_id,role_id,recipient_id) WHERE status='offered';
CREATE INDEX IF NOT EXISTS idx_organization_office_recipient
 ON organization_office_offers(campaign_id,recipient_id,status,expires_world_time,offer_id);
CREATE TABLE IF NOT EXISTS organization_office_response_receipts (
 campaign_id TEXT NOT NULL,command_id TEXT NOT NULL,request_digest TEXT NOT NULL,
 offer_id TEXT NOT NULL,recipient_id TEXT NOT NULL,response TEXT NOT NULL CHECK(response IN ('accept','refuse')),
 result_json TEXT NOT NULL,revision INTEGER NOT NULL,world_time TEXT NOT NULL,created_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,command_id),UNIQUE(campaign_id,offer_id),
 FOREIGN KEY(campaign_id,offer_id) REFERENCES organization_office_offers(campaign_id,offer_id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,recipient_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS organization_office_vacancy_offers (
 campaign_id TEXT NOT NULL,offer_id TEXT NOT NULL,vacancy_id TEXT NOT NULL,
 policy_id TEXT NOT NULL,faction_id TEXT NOT NULL,role_id TEXT NOT NULL,
 former_holder_id TEXT NOT NULL,recipient_id TEXT NOT NULL,
 terms_json TEXT NOT NULL,terms_digest TEXT NOT NULL,source_event_id INTEGER NOT NULL,
 source_region TEXT NOT NULL,expires_world_time TEXT,visibility TEXT NOT NULL
   CHECK(visibility='private'),status TEXT NOT NULL
   CHECK(status IN ('offered','accepted','refused','cancelled','expired')),
 created_world_time TEXT NOT NULL,responded_world_time TEXT,revision INTEGER NOT NULL,
 updated_at TEXT NOT NULL,PRIMARY KEY(campaign_id,offer_id),
 UNIQUE(campaign_id,vacancy_id),
 FOREIGN KEY(campaign_id,vacancy_id) REFERENCES political_vacancies(campaign_id,vacancy_id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,policy_id) REFERENCES organization_office_policies(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,faction_id,role_id) REFERENCES organization_roles(campaign_id,faction_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,recipient_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(source_event_id) REFERENCES events(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_organization_office_vacancy_recipient
 ON organization_office_vacancy_offers(campaign_id,recipient_id,status,expires_world_time,offer_id);
CREATE TABLE IF NOT EXISTS organization_office_vacancy_response_receipts (
 campaign_id TEXT NOT NULL,command_id TEXT NOT NULL,request_digest TEXT NOT NULL,
 offer_id TEXT NOT NULL,recipient_id TEXT NOT NULL,response TEXT NOT NULL
   CHECK(response IN ('accept','refuse')),result_json TEXT NOT NULL,
 revision INTEGER NOT NULL,world_time TEXT NOT NULL,created_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,command_id),UNIQUE(campaign_id,offer_id),
 FOREIGN KEY(campaign_id,offer_id) REFERENCES organization_office_vacancy_offers(campaign_id,offer_id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,recipient_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT
);
"""


class OrganizationOfficeError(ValueError):
    """Stable closed error at the office consent boundary."""


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError("office world time must include a timezone")
    return parsed.astimezone(timezone.utc)


Identifier = Annotated[str, StringConstraints(
    min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")]


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True,
                              validate_default=True, allow_inf_nan=False)


class _OfficeOptions(_ContractModel):
    action: Literal["options"]


class _OfficeRespond(_ContractModel):
    action: Literal["respond"]
    offer_id: Identifier
    response: Literal["accept", "refuse"]


OrganizationOfficeContract = Annotated[
    _OfficeOptions | _OfficeRespond, Field(discriminator="action")]


class OrganizationOfficeKernel:
    """Private NPC proposals and explicit character consent for one office."""

    _FIELDS = {"options": frozenset(),
               "respond": frozenset({"offer_id", "response"})}

    def __init__(self, engine: Any):
        self.e = engine
        self.organizations = OrganizationKernel(engine)
        self.player_organizations = PlayerOrganizationKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for line in ORGANIZATION_OFFICE_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql, statement = statement.strip(), ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise RuntimeError("incomplete organization office schema statement")
        policy_columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(organization_office_policies)")
        }
        if "vacancy_succession_enabled" not in policy_columns:
            db.execute(
                "ALTER TABLE organization_office_policies ADD COLUMN "
                "vacancy_succession_enabled INTEGER NOT NULL DEFAULT 0 "
                "CHECK(vacancy_succession_enabled IN (0,1))"
            )

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    @staticmethod
    def _goal_key(policy_id: str) -> str:
        return f"organization.office.propose.{policy_id}"

    @staticmethod
    def _operator_id(campaign_id: str, policy_id: str) -> str:
        return "ooop_" + _digest({"campaign_id": campaign_id,
                                  "policy_id": policy_id})[:24]

    def _profile_contract_db(self, db: sqlite3.Connection, campaign_id: str,
                             faction_id: str, role_id: str):
        profile = db.execute(
            """SELECT * FROM organization_profiles WHERE campaign_id=? AND faction_id=?
               AND kind='polity' AND status='active'""", (campaign_id, faction_id)).fetchone()
        if profile is None:
            raise ValueError("office policy requires an active polity")
        state = self.e._loads(profile["state_json"] or "{}")
        polity = state.get("civilization_polity") if isinstance(state, Mapping) else None
        if (not isinstance(polity, Mapping)
                or polity.get("contract") != "WE-CIV-POLITY-1.0"
                or str(polity.get("government_role_id") or "") != role_id):
            raise ValueError("office policy requires the exact polity government role")
        role = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id)).fetchone()
        role_state = self.e._loads(role["state_json"] or "{}") if role else {}
        if (role is None or not isinstance(role_state, Mapping)
                or role_state.get("government") is not True
                or not bool(role["succession_enabled"])):
            raise ValueError("office role must be succession-enabled government")
        return profile, polity, role

    def _typed_objective_db(self, profile, policy_id: str, role_id: str,
                            objective_id: str) -> None:
        state = self.e._loads(profile["state_json"] or "{}")
        objectives = state.get("agency_objectives") if isinstance(state, Mapping) else None
        goal_key = self._goal_key(policy_id)
        if not isinstance(objectives, list) or not any(
            isinstance(item, Mapping) and str(item.get("id") or "") == objective_id
            and str(item.get("role_id") or "") == role_id
            and isinstance(item.get("desired_state"), Mapping)
            and item["desired_state"].get(goal_key) is True for item in objectives
        ):
            raise ValueError("office policy requires its typed role objective planning key")

    def register_policy_db(self, db: sqlite3.Connection, campaign_id: str,
                           policy_id: str, *, faction_id: str, role_id: str,
                           objective_id: str, recipient_id: str,
                           source_event_type: str, source_region: str,
                           terms_summary: str, offer_lifetime_hours: int,
                           base_utility: float,
                           vacancy_succession_enabled: bool = False) -> dict[str, Any]:
        """Install immutable authority; never create a goal or an offer."""
        ids = [campaign_id, policy_id, faction_id, role_id, objective_id,
               recipient_id, source_event_type, source_region]
        fields = ["campaign_id", "policy_id", "faction_id", "role_id",
                  "objective_id", "recipient_id", "source_event_type", "source_region"]
        (campaign_id, policy_id, faction_id, role_id, objective_id, recipient_id,
         source_event_type, source_region) = [self._id(v, f) for v, f in zip(ids, fields)]
        if not isinstance(terms_summary, str) or not terms_summary.strip() or len(terms_summary.strip()) > 500:
            raise ValueError("terms_summary must be bounded non-empty text")
        if isinstance(offer_lifetime_hours, bool) or not isinstance(offer_lifetime_hours, int) or not 1 <= offer_lifetime_hours <= 8760:
            raise ValueError("offer_lifetime_hours must be an integer from 1 to 8760")
        if isinstance(base_utility, bool) or not isinstance(base_utility, (int, float)) or not -1000 <= float(base_utility) <= 1000:
            raise ValueError("base_utility must be numeric between -1000 and 1000")
        if not isinstance(vacancy_succession_enabled, bool):
            raise TypeError("vacancy_succession_enabled must be boolean")
        base_utility = float(base_utility)
        profile, polity, _role = self._profile_contract_db(db, campaign_id, faction_id, role_id)
        self._typed_objective_db(profile, policy_id, role_id, objective_id)
        if str(polity.get("founding_location_id") or "") != source_region:
            raise ValueError("source_region must be the authored polity location")
        if db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                      (campaign_id, source_region)).fetchone() is None:
            raise KeyError("unknown source_region")
        if db.execute("SELECT 1 FROM characters WHERE campaign_id=? AND id=? AND status='alive' AND hp>0",
                      (campaign_id, recipient_id)).fetchone() is None:
            raise ValueError("recipient must be a living capable character")
        terms = {"summary": terms_summary.strip(),
                 "grants": ["membership", "government_role", "faction_leadership"],
                 "excludes": ["assets", "territory", "forces", "orders", "command_mode"]}
        terms_json, terms_digest = _json(terms), _digest(terms)
        operator_id = self._operator_id(campaign_id, policy_id)
        target = {"faction_id": faction_id, "role_id": role_id,
                  "objective_id": objective_id, "recipient_id": recipient_id,
                  "source_event_type": source_event_type, "source_region": source_region,
                  "terms_json": terms_json, "terms_digest": terms_digest,
                  "offer_lifetime_hours": offer_lifetime_hours,
                  "base_utility": base_utility, "operator_id": operator_id,
                  "vacancy_succession_enabled": int(vacancy_succession_enabled)}
        existing = db.execute("SELECT * FROM organization_office_policies WHERE campaign_id=? AND id=?",
                              (campaign_id, policy_id)).fetchone()
        if existing:
            if any(existing[k] != v for k, v in target.items()):
                raise ValueError("organization office policy is immutable")
            return dict(existing)
        if int(db.execute("SELECT COUNT(*) FROM organization_office_policies WHERE campaign_id=?",
                          (campaign_id,)).fetchone()[0]) >= MAX_OFFICE_POLICIES:
            raise ValueError("organization office policy limit reached")
        operator = MechanismKernel(self.e)._save_operator_db(db, campaign_id, {
            "id": operator_id, "name": "Offer targeted incumbent appointment",
            "source_kind": "faction", "source_id": faction_id,
            "bindings": {"actor": {"kind": "npc"}},
            "effects": [{"op": "organization.office.propose", "binding": "actor",
                         "policy_id": policy_id}],
            "planning_effects": {self._goal_key(policy_id): {"set": True}},
            "base_utility": base_utility, "cost_hours": 0,
            "tags": ["organization_office"],
            "metadata": {"organization_office_policy_id": policy_id}})
        db.execute("""INSERT INTO organization_office_policies(
          campaign_id,id,faction_id,role_id,objective_id,recipient_id,source_event_type,
          source_region,terms_json,terms_digest,offer_lifetime_hours,base_utility,
          enabled,operator_id,updated_at,vacancy_succession_enabled)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)""",
          (campaign_id, policy_id, faction_id, role_id, objective_id, recipient_id,
           source_event_type, source_region, terms_json, terms_digest,
           offer_lifetime_hours, base_utility, operator["id"], self.e._now(),
           int(vacancy_succession_enabled)))
        return dict(db.execute("SELECT * FROM organization_office_policies WHERE campaign_id=? AND id=?",
                               (campaign_id, policy_id)).fetchone())

    def _active_goal_db(self, db, campaign_id, policy, actor_id) -> bool:
        goal_key = self._goal_key(str(policy["id"]))
        for row in db.execute("""SELECT desired_state_json,metadata_json FROM agency_goals
          WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active'
            AND source_kind='organization'""", (campaign_id, actor_id)):
            desired = self.e._loads(row["desired_state_json"] or "{}")
            metadata = self.e._loads(row["metadata_json"] or "{}")
            origin = metadata.get("organization_origin") if isinstance(metadata, Mapping) else None
            if (isinstance(origin, Mapping)
                    and str(origin.get("faction_id") or "") == str(policy["faction_id"])
                    and str(origin.get("role_id") or "") == str(policy["role_id"])
                    and str(origin.get("objective_id") or "") == str(policy["objective_id"])
                    and isinstance(desired, Mapping) and desired.get(goal_key) is True):
                return True
        return False

    def _source_event_db(self, db, campaign_id, policy, world_time):
        return db.execute("""SELECT e.* FROM events e WHERE e.campaign_id=?
          AND e.event_type=? AND e.region=? AND e.sensitivity='PUBLIC'
          AND e.scope_type='WORLD' AND e.world_time<=? AND NOT EXISTS(
            SELECT 1 FROM organization_office_offers o
            WHERE o.campaign_id=e.campaign_id AND o.policy_id=? AND o.source_event_id=e.id)
          ORDER BY e.id LIMIT 1""",
          (campaign_id, policy["source_event_type"], policy["source_region"],
           world_time, policy["id"])).fetchone()

    def _policy_context_db(self, db, campaign_id, policy, actor_id, world_time):
        profile, _polity, role = self._profile_contract_db(
            db, campaign_id, str(policy["faction_id"]), str(policy["role_id"]))
        self._typed_objective_db(profile, str(policy["id"]), str(policy["role_id"]),
                                 str(policy["objective_id"]))
        if str(role["holder_kind"] or "") != "npc" or str(role["holder_id"] or "") != actor_id:
            raise ValueError("office actor is not current incumbent")
        actor = db.execute("SELECT status,hp,location,faction_id FROM npcs WHERE campaign_id=? AND id=?",
                           (campaign_id, actor_id)).fetchone()
        if (not actor or str(actor["status"]) != "alive" or int(actor["hp"]) <= 0
                or str(actor["faction_id"] or "") != str(policy["faction_id"])
                or str(actor["location"] or "") != str(policy["source_region"])):
            raise ValueError("office actor is not living local faction incumbent")
        faction = db.execute("SELECT leader_id FROM factions WHERE campaign_id=? AND id=?",
                             (campaign_id, policy["faction_id"])).fetchone()
        if not faction or str(faction["leader_id"] or "") != actor_id:
            raise ValueError("office actor is not current faction leader")
        membership = db.execute("""SELECT eligible_role_ids_json FROM organization_memberships
          WHERE campaign_id=? AND faction_id=? AND actor_kind='npc' AND actor_id=? AND status='active'""",
          (campaign_id, policy["faction_id"], actor_id)).fetchone()
        eligible = self.e._loads(membership["eligible_role_ids_json"] or "[]") if membership else []
        if not isinstance(eligible, list) or str(policy["role_id"]) not in eligible:
            raise ValueError("office actor lacks role eligibility")
        recipient = db.execute("SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
                               (campaign_id, policy["recipient_id"])).fetchone()
        if (not recipient or str(recipient["status"]) != "alive" or int(recipient["hp"]) <= 0
                or str(recipient["location"] or "") != str(policy["source_region"])):
            raise ValueError("office recipient is not living and local")
        if db.execute("""SELECT 1 FROM politics_territorial_control WHERE campaign_id=?
          AND location_id=? AND controller_faction_id=? AND occupation_state='controlled'
          AND control>0""", (campaign_id, policy["source_region"],
                              policy["faction_id"])).fetchone() is None:
            raise ValueError("office polity lacks uncontested local control")
        if not self._active_goal_db(db, campaign_id, policy, actor_id):
            raise ValueError("office policy has no active authored role objective")
        if db.execute("""SELECT 1 FROM organization_office_offers WHERE campaign_id=?
          AND faction_id=? AND role_id=? AND recipient_id=? AND status='offered'
          AND (expires_world_time IS NULL OR expires_world_time>?)""",
          (campaign_id, policy["faction_id"], policy["role_id"],
           policy["recipient_id"], world_time)).fetchone():
            raise ValueError("a live office offer already exists")
        source = self._source_event_db(db, campaign_id, policy, world_time)
        if source is None:
            raise ValueError("office source condition unavailable")
        return role, source

    def office_affordances_db(self, db: sqlite3.Connection, campaign_id: str,
                              actor_kind: str, actor_id: str, *,
                              world_time: str | None = None) -> Iterable[Mapping[str, Any]]:
        if actor_kind != "npc":
            return []
        campaign = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not campaign:
            return []
        effective = _utc(world_time or str(campaign["world_time"])).isoformat()
        candidates = []
        for policy in db.execute("""SELECT * FROM organization_office_policies
          WHERE campaign_id=? AND enabled=1 ORDER BY id LIMIT ?""",
          (campaign_id, MAX_OFFICE_POLICIES)).fetchall():
            try:
                _role, source = self._policy_context_db(db, campaign_id, policy, actor_id, effective)
            except (KeyError, TypeError, ValueError):
                continue
            candidates.append({
                "id": "organization_office:" + _digest(
                    {"policy": policy["id"], "source": int(source["id"])})[:24],
                "operator_id": str(policy["operator_id"]), "source_kind": "faction",
                "source_id": str(policy["faction_id"]),
                "location_id": str(policy["source_region"]), "visibility": "private",
                "actor_kinds": ["npc"],
                "bindings": {"actor": {"kind": "npc", "id": actor_id}},
                "permission": {"actor_keys": [f"npc:{actor_id}"],
                               "faction_id": str(policy["faction_id"]),
                               "max_travel_hours": 0},
                "base_utility": float(policy["base_utility"]),
                "metadata": {"organization_office_policy_id": str(policy["id"]),
                             "source_event_id": int(source["id"])}})
        return candidates

    def office_effect_db(self, db: sqlite3.Connection, campaign_id: str,
                         effect: Mapping[str, Any], bindings: Mapping[str, Any], *,
                         phase: str, revision: int | None, world_time: str) -> dict[str, Any]:
        if phase not in {"preflight", "apply"}:
            raise ValueError("invalid organization office effect phase")
        actor = bindings.get(str(effect.get("binding") or ""))
        if not isinstance(actor, Mapping) or str(actor.get("kind") or "") != "npc":
            if phase == "preflight":
                return {"passed": False, "reason_code": "invalid_actor"}
            raise ValueError("office proposal requires NPC actor binding")
        try:
            actor_id = self._id(actor.get("id"), "actor_id")
            policy_id = self._id(effect.get("policy_id"), "policy_id")
            policy = db.execute("""SELECT * FROM organization_office_policies
              WHERE campaign_id=? AND id=? AND enabled=1""",
              (campaign_id, policy_id)).fetchone()
            if not policy:
                raise KeyError("unknown office policy")
            _role, source = self._policy_context_db(
                db, campaign_id, policy, actor_id, _utc(world_time).isoformat())
        except (KeyError, TypeError, ValueError) as exc:
            if phase == "preflight":
                return {"passed": False, "reason_code": "office_not_authorized"}
            raise ValueError("office_not_authorized") from exc
        if phase == "preflight":
            return {"passed": True, "reason_code": "ok"}
        if revision is None:
            raise ValueError("office apply requires revision")
        when = _utc(world_time)
        db.execute("""UPDATE organization_office_offers SET status='expired',updated_at=?
          WHERE campaign_id=? AND faction_id=? AND role_id=? AND recipient_id=?
          AND status='offered' AND expires_world_time IS NOT NULL AND expires_world_time<=?""",
          (self.e._now(), campaign_id, policy["faction_id"], policy["role_id"],
           policy["recipient_id"], when.isoformat()))
        offer_id = "ofo_" + _digest({"campaign": campaign_id, "policy": policy["id"],
                                     "source": int(source["id"]), "incumbent": actor_id})[:32]
        expires = (when + timedelta(hours=int(policy["offer_lifetime_hours"]))).isoformat()
        db.execute("""INSERT INTO organization_office_offers(
          campaign_id,offer_id,policy_id,faction_id,role_id,proposer_kind,proposer_id,
          recipient_kind,recipient_id,transition,terms_json,terms_digest,
          expected_holder_kind,expected_holder_id,expected_profile_contract,source_kind,
          source_id,source_event_id,source_region,expires_world_time,visibility,status,
          created_world_time,responded_world_time,revision,updated_at)
          VALUES(?,?,?,?,?,'npc',?,'character',?,'incumbent_appointment',?,?,'npc',?,
          'WE-CIV-POLITY-1.0','event',?,?,?,?,'private','offered',?,NULL,?,?)""",
          (campaign_id, offer_id, policy["id"], policy["faction_id"], policy["role_id"],
           actor_id, policy["recipient_id"], policy["terms_json"], policy["terms_digest"],
           actor_id, str(source["id"]), int(source["id"]), policy["source_region"], expires,
           when.isoformat(), int(revision), self.e._now()))
        self.e._insert_event(db, campaign_id, int(revision), "organization_office_offered",
          "A private polity office appointment was offered.",
          region=str(policy["source_region"]), actor_id=actor_id,
          target_id=str(policy["recipient_id"]),
          payload={"offer_id": offer_id, "faction_id": str(policy["faction_id"]),
                   "role_id": str(policy["role_id"]), "perceivable": True},
          world_time_override=when.isoformat(), sensitivity="PRIVATE", scope_type="ENTITY",
          principal_kind="character", principal_id=str(policy["recipient_id"]),
          causal_parent_event_id=int(source["id"]))
        return {"applied": True, "result": {"policy_id": str(policy["id"]),
                "offer_id": offer_id, "source_event_id": int(source["id"]), "created": True}}

    def _eligible_vacancy_policies_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        role_id: str, source_region: str, former_holder_id: str, world_time: str,
        *, limit: int, policy_id: str | None = None,
    ) -> list[sqlite3.Row]:
        """Find eligible policies before applying the succession candidate limit."""
        columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(organization_office_policies)")
        }
        if "vacancy_succession_enabled" not in columns:
            return []
        return db.execute(
            """SELECT p.*, source.id AS source_event_id
               FROM organization_office_policies AS p
               JOIN organization_roles AS r ON r.campaign_id=p.campaign_id
                 AND r.faction_id=p.faction_id AND r.id=p.role_id
               JOIN factions AS f ON f.campaign_id=p.campaign_id AND f.id=p.faction_id
               JOIN characters AS c ON c.campaign_id=p.campaign_id AND c.id=p.recipient_id
               JOIN events AS source ON source.id=(
                   SELECT e.id FROM events AS e WHERE e.campaign_id=p.campaign_id
                     AND e.event_type=p.source_event_type AND e.region=p.source_region
                     AND e.actor_id=? AND e.sensitivity='PUBLIC' AND e.scope_type='WORLD'
                     AND e.world_time<=? ORDER BY e.id LIMIT 1)
               WHERE p.campaign_id=? AND p.faction_id=? AND p.role_id=?
                 AND p.enabled=1 AND p.vacancy_succession_enabled=1
                 AND p.source_region=? AND (? IS NULL OR p.id=?)
                 AND r.holder_kind IS NULL AND r.holder_id IS NULL AND f.leader_id IS NULL
                 AND c.status='alive' AND c.hp>0 AND c.location=p.source_region
                 AND EXISTS(SELECT 1 FROM politics_territorial_control AS t
                   WHERE t.campaign_id=p.campaign_id AND t.location_id=p.source_region
                     AND t.controller_faction_id=p.faction_id
                     AND t.occupation_state='controlled' AND t.control>0)
               ORDER BY p.id LIMIT ?""",
            (former_holder_id, world_time, campaign_id, faction_id, role_id,
             source_region, policy_id, policy_id, limit),
        ).fetchall()

    def _create_vacancy_offer_db(
        self, db: sqlite3.Connection, campaign_id: str, vacancy_id: str,
        policy: sqlite3.Row, *, former_holder_id: str, revision: int,
        world_time: str,
    ) -> dict[str, Any] | None:
        """Create a private consent offer from an explicit trusted contingency."""
        when = _utc(world_time)
        vacancy = db.execute(
            """SELECT * FROM political_vacancies WHERE campaign_id=? AND vacancy_id=?
               AND status='offered' AND former_holder_kind='npc'
               AND former_holder_id=? AND faction_id=? AND role_id=?""",
            (campaign_id, vacancy_id, former_holder_id, policy["faction_id"],
             policy["role_id"]),
        ).fetchone()
        if vacancy is None:
            raise ValueError("office vacancy is not available")
        _profile, polity, _role = self._profile_contract_db(
            db, campaign_id, str(policy["faction_id"]), str(policy["role_id"])
        )
        eligible = self._eligible_vacancy_policies_db(
            db, campaign_id, str(policy["faction_id"]), str(policy["role_id"]),
            str(polity.get("founding_location_id") or ""), former_holder_id,
            when.isoformat(), limit=1, policy_id=str(policy["id"]),
        )
        if not eligible:
            return None
        policy = eligible[0]
        source_event_id = int(policy["source_event_id"])
        offer_id = "ofv_" + _digest({"campaign": campaign_id,
                                      "vacancy": vacancy_id,
                                      "policy": str(policy["id"])})[:32]
        expires = (when + timedelta(
            hours=int(policy["offer_lifetime_hours"])
        )).isoformat()
        db.execute(
            """INSERT INTO organization_office_vacancy_offers(
               campaign_id,offer_id,vacancy_id,policy_id,faction_id,role_id,
               former_holder_id,recipient_id,terms_json,terms_digest,
               source_event_id,source_region,expires_world_time,visibility,status,
               created_world_time,responded_world_time,revision,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'private','offered',?,NULL,?,?)""",
            (campaign_id, offer_id, vacancy_id, policy["id"], policy["faction_id"],
             policy["role_id"], former_holder_id, policy["recipient_id"],
             policy["terms_json"], policy["terms_digest"], source_event_id,
             policy["source_region"], expires, when.isoformat(), revision,
             self.e._now()),
        )
        self.e._insert_event(
            db, campaign_id, revision, "organization_office_vacancy_offered",
            "A private polity vacancy appointment was offered.",
            region=str(policy["source_region"]), actor_id=former_holder_id,
            target_id=str(policy["recipient_id"]),
            payload={"offer_id": offer_id, "vacancy_id": vacancy_id,
                     "faction_id": str(policy["faction_id"]),
                     "role_id": str(policy["role_id"]), "perceivable": True},
            world_time_override=when.isoformat(), sensitivity="PRIVATE",
            scope_type="ENTITY", principal_kind="character",
            principal_id=str(policy["recipient_id"]),
            causal_parent_event_id=source_event_id,
        )
        return dict(db.execute(
            """SELECT * FROM organization_office_vacancy_offers
               WHERE campaign_id=? AND offer_id=?""", (campaign_id, offer_id)
        ).fetchone())

    def _vacancy_offer_db(self, db: sqlite3.Connection, campaign_id: str,
                          actor_id: str, offer_id: str,
                          world_time: str) -> sqlite3.Row:
        row = db.execute(
            """SELECT o.*,p.enabled,p.vacancy_succession_enabled,p.source_event_type
               FROM organization_office_vacancy_offers AS o
               JOIN organization_office_policies AS p ON p.campaign_id=o.campaign_id
                 AND p.id=o.policy_id
               WHERE o.campaign_id=? AND o.offer_id=? AND o.recipient_id=?
                 AND o.status='offered' AND p.enabled=1
                 AND p.vacancy_succession_enabled=1
                 AND (o.expires_world_time IS NULL OR o.expires_world_time>?)""",
            (campaign_id, offer_id, actor_id, world_time),
        ).fetchone()
        if row is None:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        terms = self.e._loads(row["terms_json"] or "{}")
        if (not isinstance(terms, Mapping)
                or _digest(dict(terms)) != str(row["terms_digest"])):
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        return row

    def _revalidate_vacancy_offer_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str,
        offer: sqlite3.Row, world_time: str,
    ) -> tuple[sqlite3.Row, sqlite3.Row]:
        _profile, _polity, role = self._profile_contract_db(
            db, campaign_id, str(offer["faction_id"]), str(offer["role_id"])
        )
        faction = db.execute(
            "SELECT leader_id,name FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, offer["faction_id"]),
        ).fetchone()
        vacancy = db.execute(
            """SELECT status,office_offer_id FROM political_vacancies
               WHERE campaign_id=? AND vacancy_id=?""",
            (campaign_id, offer["vacancy_id"]),
        ).fetchone()
        recipient = db.execute(
            "SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        source = db.execute(
            """SELECT 1 FROM events WHERE campaign_id=? AND id=? AND event_type=?
               AND region=? AND sensitivity='PUBLIC' AND scope_type='WORLD'
               AND world_time<=?""",
            (campaign_id, int(offer["source_event_id"]),
             offer["source_event_type"], offer["source_region"], world_time),
        ).fetchone()
        control = db.execute(
            """SELECT 1 FROM politics_territorial_control WHERE campaign_id=?
               AND location_id=? AND controller_faction_id=?
               AND occupation_state='controlled' AND control>0""",
            (campaign_id, offer["source_region"], offer["faction_id"]),
        ).fetchone()
        if (role["holder_kind"] is not None or role["holder_id"] is not None
                or faction is None or faction["leader_id"] is not None
                or vacancy is None or str(vacancy["status"]) != "offered"
                or str(vacancy["office_offer_id"] or "") != str(offer["offer_id"])
                or recipient is None or str(recipient["status"]) != "alive"
                or int(recipient["hp"]) <= 0
                or str(recipient["location"] or "") != str(offer["source_region"])
                or source is None or control is None):
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        return role, faction

    def _response_context_db(self, db: sqlite3.Connection, campaign_id: str,
                             actor_id: str, offer_id: str,
                             world_time: str):
        try:
            offer = self._offer_db(
                db, campaign_id, actor_id, offer_id, world_time)
            role, faction = self._revalidate_offer_db(
                db, campaign_id, actor_id, offer, world_time)
            return "incumbent_appointment", offer, role, faction
        except OrganizationOfficeError:
            offer = self._vacancy_offer_db(
                db, campaign_id, actor_id, offer_id, world_time)
            role, faction = self._revalidate_vacancy_offer_db(
                db, campaign_id, actor_id, offer, world_time)
            return "vacancy_succession", offer, role, faction

    def _dispatch_vacancy_response_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str,
        offer: sqlite3.Row, role: sqlite3.Row, response: str, *,
        command_id: str, request_digest: str, world_time: str,
    ) -> dict[str, Any]:
        revision = self.e._next_revision(db, campaign_id)
        appointment = None
        if response == "accept":
            membership = db.execute(
                """SELECT * FROM organization_memberships WHERE campaign_id=?
                   AND faction_id=? AND actor_kind='character' AND actor_id=?""",
                (campaign_id, offer["faction_id"], actor_id),
            ).fetchone()
            if membership and str(membership["status"]) == "active":
                eligible = self.e._loads(membership["eligible_role_ids_json"] or "[]")
                state = self.e._loads(membership["state_json"] or "{}")
                visibility = str(membership["visibility"])
            else:
                eligible, state, visibility = [], {}, "private"
            if not isinstance(eligible, list) or not isinstance(state, Mapping):
                raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
            eligible = sorted({*(str(item) for item in eligible), str(offer["role_id"])})
            next_state = dict(state)
            next_state["organization_office_acceptance"] = {
                "offer_id": str(offer["offer_id"]),
                "transition": "vacancy_succession",
                "vacancy_id": str(offer["vacancy_id"]),
            }
            self.organizations._set_membership_db(
                db, campaign_id, str(offer["faction_id"]), "character", actor_id,
                eligible_role_ids=eligible, visibility=visibility, state=next_state,
                revision=revision, world_time=world_time,
            )
        from .political_succession import PoliticalSuccessionKernel
        appointment = PoliticalSuccessionKernel(self.e).complete_character_response_db(
            db, campaign_id, str(offer["vacancy_id"]), actor_id,
            accepted=response == "accept", revision=revision,
            world_time=world_time,
        )
        updated = db.execute(
            """UPDATE organization_office_vacancy_offers SET status=?,
               responded_world_time=?,revision=?,updated_at=?
               WHERE campaign_id=? AND offer_id=? AND status='offered'""",
            ("accepted" if response == "accept" else "refused", world_time,
             revision, self.e._now(), campaign_id, offer["offer_id"]),
        )
        if updated.rowcount != 1:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        profile = db.execute(
            """SELECT visibility FROM organization_profiles
               WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, offer["faction_id"]),
        ).fetchone()
        public = (response == "accept" and profile is not None
                  and str(profile["visibility"]) == "public")
        event_options = ({"sensitivity": "PUBLIC", "scope_type": "WORLD"}
            if public else {"sensitivity": "PRIVATE", "scope_type": "ENTITY",
                            "principal_kind": "character", "principal_id": actor_id})
        self.e._insert_event(
            db, campaign_id, revision,
            "organization_office_accepted" if response == "accept"
            else "organization_office_refused",
            (f"{actor_id} accepted a vacant polity office."
             if response == "accept"
             else "A private vacant polity office was refused."),
            region=str(offer["source_region"]), actor_id=actor_id,
            target_id=str(offer["former_holder_id"]),
            payload={"offer_id": str(offer["offer_id"]),
                     "vacancy_id": str(offer["vacancy_id"]),
                     "faction_id": str(offer["faction_id"]),
                     "role_id": str(offer["role_id"]), "response": response,
                     "transition": "vacancy_succession", "perceivable": True},
            world_time_override=world_time, **event_options,
        )
        result = {"version": ORGANIZATION_OFFICE_VERSION, "action": "respond",
                  "offer_id": str(offer["offer_id"]), "response": response,
                  "status": "accepted" if response == "accept" else "refused",
                  "transition": "vacancy_succession",
                  "vacancy_id": str(offer["vacancy_id"]),
                  "faction_id": str(offer["faction_id"]),
                  "role_id": str(role["id"]), "duration_minutes": 0,
                  "revision": revision,
                  **({"appointment": appointment} if appointment else {})}
        db.execute(
            """INSERT INTO organization_office_vacancy_response_receipts(
               campaign_id,command_id,request_digest,offer_id,recipient_id,response,
               result_json,revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, command_id, request_digest, offer["offer_id"], actor_id,
             response, _json(result), revision, world_time, self.e._now()),
        )
        return result

    def _validate_payload(self, payload: Mapping[str, Any]):
        if not isinstance(payload, Mapping):
            raise TypeError("organization office parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if action not in self._FIELDS or set(values) != self._FIELDS[action]:
            raise OrganizationOfficeError("organization office parameters are not exact")
        if action == "respond":
            values["offer_id"] = self._id(values["offer_id"], "offer_id")
            if values["response"] not in {"accept", "refuse"}:
                raise OrganizationOfficeError("response must be accept or refuse")
        if execution_key is not None and (not isinstance(execution_key, str)
                or not execution_key.strip() or len(execution_key) > 512):
            raise OrganizationOfficeError("_server_execution_key must be bounded non-empty text")
        return str(action), values, execution_key

    def _offer_db(self, db, campaign_id, actor_id, offer_id, world_time):
        row = db.execute("""SELECT o.*,p.source_event_type,p.objective_id,p.enabled
          FROM organization_office_offers o JOIN organization_office_policies p
            ON p.campaign_id=o.campaign_id AND p.id=o.policy_id
          WHERE o.campaign_id=? AND o.offer_id=? AND o.recipient_kind='character'
            AND o.recipient_id=? AND o.status='offered' AND p.enabled=1
            AND (o.expires_world_time IS NULL OR o.expires_world_time>?)""",
          (campaign_id, offer_id, actor_id, world_time)).fetchone()
        if not row:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        try:
            terms = self.e._loads(row["terms_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE") from exc
        if (not isinstance(terms, Mapping) or _digest(dict(terms)) != str(row["terms_digest"])
                or str(row["visibility"]) != "private"
                or str(row["transition"]) != "incumbent_appointment"):
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        return row

    def _revalidate_offer_db(self, db, campaign_id, actor_id, offer, world_time):
        profile, _polity, role = self._profile_contract_db(
            db, campaign_id, str(offer["faction_id"]), str(offer["role_id"]))
        self._typed_objective_db(profile, str(offer["policy_id"]),
                                 str(offer["role_id"]), str(offer["objective_id"]))
        incumbent = str(offer["expected_holder_id"])
        if str(role["holder_kind"] or "") != "npc" or str(role["holder_id"] or "") != incumbent:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        proposer = db.execute("SELECT status,hp,location FROM npcs WHERE campaign_id=? AND id=?",
                              (campaign_id, incumbent)).fetchone()
        recipient = db.execute("SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
                               (campaign_id, actor_id)).fetchone()
        if (not proposer or not recipient or str(proposer["status"]) != "alive"
                or int(proposer["hp"]) <= 0 or str(recipient["status"]) != "alive"
                or int(recipient["hp"]) <= 0
                or str(proposer["location"] or "") != str(offer["source_region"])
                or str(recipient["location"] or "") != str(offer["source_region"])):
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        faction = db.execute("SELECT leader_id,name FROM factions WHERE campaign_id=? AND id=?",
                             (campaign_id, offer["faction_id"])).fetchone()
        if not faction or str(faction["leader_id"] or "") != incumbent:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        membership = db.execute("""SELECT eligible_role_ids_json FROM organization_memberships
          WHERE campaign_id=? AND faction_id=? AND actor_kind='npc' AND actor_id=?
            AND status='active'""", (campaign_id, offer["faction_id"], incumbent)).fetchone()
        eligible = self.e._loads(membership["eligible_role_ids_json"] or "[]") if membership else []
        if not isinstance(eligible, list) or str(offer["role_id"]) not in eligible:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        if db.execute("""SELECT 1 FROM politics_territorial_control WHERE campaign_id=?
          AND location_id=? AND controller_faction_id=? AND occupation_state='controlled'
          AND control>0""", (campaign_id, offer["source_region"],
                              offer["faction_id"])).fetchone() is None:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        if db.execute("""SELECT 1 FROM events WHERE campaign_id=? AND id=? AND event_type=?
          AND region=? AND sensitivity='PUBLIC' AND scope_type='WORLD' AND world_time<=?""",
          (campaign_id, int(offer["source_event_id"]), offer["source_event_type"],
           offer["source_region"], world_time)).fetchone() is None:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        live_count = int(db.execute("""SELECT COUNT(*) FROM organization_office_offers
          WHERE campaign_id=? AND faction_id=? AND role_id=? AND recipient_id=?
            AND status='offered' AND (expires_world_time IS NULL OR expires_world_time>?)""",
          (campaign_id, offer["faction_id"], offer["role_id"], actor_id,
           world_time)).fetchone()[0])
        if live_count != 1:
            raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
        return role, faction

    def _options_db(self, db, campaign_id, actor_id):
        self.player_organizations._require_actor_ready_db(db, campaign_id, actor_id)
        campaign = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not campaign:
            raise KeyError("unknown campaign")
        world_time = _utc(str(campaign["world_time"])).isoformat()
        rows = db.execute("""SELECT offer_id FROM organization_office_offers
          WHERE campaign_id=? AND recipient_kind='character' AND recipient_id=?
            AND status='offered' AND (expires_world_time IS NULL OR expires_world_time>?)
          ORDER BY created_world_time,offer_id LIMIT ?""",
          (campaign_id, actor_id, world_time, MAX_OFFICE_OPTIONS + 1)).fetchall()
        vacancy_rows = db.execute("""SELECT offer_id FROM organization_office_vacancy_offers
          WHERE campaign_id=? AND recipient_id=? AND status='offered'
            AND (expires_world_time IS NULL OR expires_world_time>?)
          ORDER BY created_world_time,offer_id LIMIT ?""",
          (campaign_id, actor_id, world_time, MAX_OFFICE_OPTIONS + 1)).fetchall()
        offers = []
        for candidate in rows[:MAX_OFFICE_OPTIONS]:
            try:
                offer = self._offer_db(db, campaign_id, actor_id,
                                       str(candidate["offer_id"]), world_time)
                role, faction = self._revalidate_offer_db(db, campaign_id, actor_id,
                                                          offer, world_time)
                terms = self.e._loads(offer["terms_json"])
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            offers.append({"offer_id": str(offer["offer_id"]),
                "faction": {"id": str(offer["faction_id"]), "name": str(faction["name"])},
                "role": {"id": str(offer["role_id"]), "title": str(role["title"])},
                "transition": "incumbent_appointment",
                "terms_summary": str(terms["summary"]),
                "expires_world_time": offer["expires_world_time"],
                "responses": ["accept", "refuse"]})
        for candidate in vacancy_rows:
            try:
                offer = self._vacancy_offer_db(
                    db, campaign_id, actor_id, str(candidate["offer_id"]), world_time)
                role, faction = self._revalidate_vacancy_offer_db(
                    db, campaign_id, actor_id, offer, world_time)
                terms = self.e._loads(offer["terms_json"])
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            offers.append({"offer_id": str(offer["offer_id"]),
                "faction": {"id": str(offer["faction_id"]), "name": str(faction["name"])},
                "role": {"id": str(offer["role_id"]), "title": str(role["title"])},
                "transition": "vacancy_succession",
                "vacancy_status": "offered",
                "terms_summary": str(terms["summary"]),
                "expires_world_time": offer["expires_world_time"],
                "responses": ["accept", "refuse"]})
        offers.sort(key=lambda item: (str(item["expires_world_time"] or ""),
                                      str(item["offer_id"])))
        offers = offers[:MAX_OFFICE_OPTIONS]
        return {"version": ORGANIZATION_OFFICE_VERSION, "action": "options",
                "available": bool(offers), "offers": offers,
                "truncated": len(rows) + len(vacancy_rows) > MAX_OFFICE_OPTIONS,
                "duration_minutes": 0}

    def validate_references_db(self, db, campaign_id: str, actor_id: str,
                               parameters: Mapping[str, Any]) -> dict[str, Any]:
        campaign_id, actor_id = self._id(campaign_id, "campaign_id"), self._id(actor_id, "actor_id")
        action, values, _key = self._validate_payload(parameters)
        self.player_organizations._require_actor_ready_db(db, campaign_id, actor_id)
        if action == "respond":
            campaign = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if not campaign:
                raise KeyError("unknown campaign")
            world_time = _utc(str(campaign["world_time"])).isoformat()
            self._response_context_db(
                db, campaign_id, actor_id, values["offer_id"], world_time)
        return {"action": action, **values}

    def quote_duration(self, campaign_id: str, actor_id: str,
                       parameters: Mapping[str, Any]) -> int:
        self._id(campaign_id, "campaign_id")
        self._id(actor_id, "actor_id")
        self._validate_payload(parameters)
        return 0

    def options(self, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
        if actor_kind != "character":
            raise OrganizationOfficeError("organization office requires actor_kind=character")
        with self.e._db() as db:
            return self._options_db(db, campaign_id, actor_id)

    def respond(self, campaign_id: str, actor_kind: str, actor_id: str, *,
                offer_id: str, response: str,
                _server_execution_key: str) -> dict[str, Any]:
        return self.dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id,
            payload={"action": "respond", "offer_id": offer_id, "response": response,
                     "_server_execution_key": _server_execution_key})

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str,
                 payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character":
            raise OrganizationOfficeError("organization office requires actor_kind=character")
        campaign_id, actor_id = self._id(campaign_id, "campaign_id"), self._id(actor_id, "actor_id")
        action, values, execution_key = self._validate_payload(payload)
        if action == "options":
            with self.e._db() as db:
                return self._options_db(db, campaign_id, actor_id)
        if not execution_key:
            raise OrganizationOfficeError("office responses require a server execution key")
        command_id = "office-response:" + _digest(execution_key)[:40]
        request_digest = _digest({"actor_kind": actor_kind, "actor_id": actor_id,
                                  "action": action, "parameters": values})
        with self.e._write_db() as db:
            prior = db.execute("""SELECT request_digest,result_json
              FROM organization_office_response_receipts
              WHERE campaign_id=? AND command_id=?""",
              (campaign_id, command_id)).fetchone()
            vacancy_prior = db.execute("""SELECT request_digest,result_json
              FROM organization_office_vacancy_response_receipts
              WHERE campaign_id=? AND command_id=?""",
              (campaign_id, command_id)).fetchone()
            if prior is not None and vacancy_prior is not None:
                raise OrganizationOfficeError("ORGANIZATION_OFFICE_IDEMPOTENCY_CONFLICT")
            prior = prior or vacancy_prior
            if prior:
                if str(prior["request_digest"]) != request_digest:
                    raise OrganizationOfficeError("ORGANIZATION_OFFICE_IDEMPOTENCY_CONFLICT")
                return self.e._loads(prior["result_json"])
            self.player_organizations._require_actor_ready_db(db, campaign_id, actor_id)
            campaign = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if not campaign:
                raise KeyError("unknown campaign")
            world_time = _utc(str(campaign["world_time"])).isoformat()
            transition, offer, role, _faction = self._response_context_db(
                db, campaign_id, actor_id, values["offer_id"], world_time)
            response = str(values["response"])
            if transition == "vacancy_succession":
                return self._dispatch_vacancy_response_db(
                    db, campaign_id, actor_id, offer, role, response,
                    command_id=command_id, request_digest=request_digest,
                    world_time=world_time,
                )
            revision = self.e._next_revision(db, campaign_id)
            appointment = None
            if response == "accept":
                membership = db.execute("""SELECT * FROM organization_memberships
                  WHERE campaign_id=? AND faction_id=? AND actor_kind='character' AND actor_id=?""",
                  (campaign_id, offer["faction_id"], actor_id)).fetchone()
                if membership and str(membership["status"]) == "active":
                    eligible = self.e._loads(membership["eligible_role_ids_json"] or "[]")
                    state = self.e._loads(membership["state_json"] or "{}")
                    visibility = str(membership["visibility"])
                else:
                    eligible, state, visibility = [], {}, "private"
                if not isinstance(eligible, list) or not isinstance(state, Mapping):
                    raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
                eligible = sorted({*(str(item) for item in eligible), str(offer["role_id"])})
                next_state = dict(state)
                next_state["organization_office_acceptance"] = {
                    "offer_id": str(offer["offer_id"]),
                    "transition": "incumbent_appointment"}
                self.organizations._set_membership_db(
                    db, campaign_id, str(offer["faction_id"]), "character", actor_id,
                    eligible_role_ids=eligible, visibility=visibility, state=next_state,
                    revision=revision, world_time=world_time)
                appointment = self.organizations._transfer_government_role_db(
                    db, campaign_id, str(offer["faction_id"]), str(offer["role_id"]),
                    actor_id, expected_incumbent_id=str(offer["expected_holder_id"]),
                    revision=revision, world_time=world_time)
            updated = db.execute("""UPDATE organization_office_offers
              SET status=?,responded_world_time=?,revision=?,updated_at=?
              WHERE campaign_id=? AND offer_id=? AND status='offered'""",
              ("accepted" if response == "accept" else "refused", world_time,
               revision, self.e._now(), campaign_id, offer["offer_id"]))
            if updated.rowcount != 1:
                raise OrganizationOfficeError("ORGANIZATION_OFFICE_NOT_AVAILABLE")
            profile = db.execute("""SELECT visibility FROM organization_profiles
              WHERE campaign_id=? AND faction_id=?""",
              (campaign_id, offer["faction_id"])).fetchone()
            public = response == "accept" and profile and str(profile["visibility"]) == "public"
            event_options = ({"sensitivity": "PUBLIC", "scope_type": "WORLD"}
                if public else {"sensitivity": "PRIVATE", "scope_type": "ENTITY",
                                "principal_kind": "character", "principal_id": actor_id})
            self.e._insert_event(db, campaign_id, revision,
                "organization_office_accepted" if response == "accept" else "organization_office_refused",
                (f"{actor_id} accepted a polity office appointment." if response == "accept"
                 else "A private polity office appointment was refused."),
                region=str(offer["source_region"]), actor_id=actor_id,
                target_id=str(offer["expected_holder_id"]),
                payload={"offer_id": str(offer["offer_id"]),
                         "faction_id": str(offer["faction_id"]),
                         "role_id": str(offer["role_id"]), "response": response,
                         "perceivable": True}, world_time_override=world_time,
                **event_options)
            result = {"version": ORGANIZATION_OFFICE_VERSION, "action": "respond",
                      "offer_id": str(offer["offer_id"]), "response": response,
                      "status": "accepted" if response == "accept" else "refused",
                      "faction_id": str(offer["faction_id"]), "role_id": str(role["id"]),
                      "duration_minutes": 0, "revision": revision,
                      **({"appointment": appointment} if appointment else {})}
            db.execute("""INSERT INTO organization_office_response_receipts(
              campaign_id,command_id,request_digest,offer_id,recipient_id,response,
              result_json,revision,world_time,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
              (campaign_id, command_id, request_digest, offer["offer_id"], actor_id,
               response, _json(result), revision, world_time, self.e._now()))
            return result


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("organization office actions require a controlled character")


def _resolve_office(engine: Any, campaign_id: str, actor_kind: str, actor_id: str,
                    parameters: Mapping[str, Any]) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    try:
        with engine._db() as db:
            return OrganizationOfficeKernel(engine).validate_references_db(
                db, campaign_id, actor_id, parameters)
    except (KeyError, PermissionError, TypeError, ValueError,
            PlayerOrganizationError, OrganizationOfficeError) as exc:
        raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE",
                                  stage="availability") from exc


def _quote_office(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str,
                  parameters: Mapping[str, Any]) -> int:
    return OrganizationOfficeKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_office(engine: Any, campaign_id: str, actor_kind: str, actor_id: str,
                    parameters: Mapping[str, Any]) -> dict[str, Any]:
    return OrganizationOfficeKernel(engine).dispatch(
        campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_office(engine: Any, campaign_id: str, actor_kind: str,
                    actor_id: str) -> dict[str, Any]:
    return _execute_office(engine, campaign_id, actor_kind, actor_id,
                           {"action": "options"})


ORGANIZATION_OFFICE_PROVIDER = PublicActionProvider(
    capability_id="player.organization_office.interact", version="5.7.0",
    domain="organizations", mode="SIMULATED", contract_type=OrganizationOfficeContract,
    reference_resolver_name="player.organization_office.resolve",
    time_quote_name="player.organization_office.quote",
    executor_name="player.organization_office.execute",
    context_projection_name="player.organization_office.project",
    reference_resolver=_resolve_office, time_quote=_quote_office,
    executor=_execute_office, context_projector=_project_office,
    discovery=DiscoveryProjection(
        description="Inspect and answer a private targeted polity appointment or authored vacancy offer.",
        discovery=("Use options. respond accepts only a returned offer_id and accept or refuse. "
                   "Players cannot create offers, nominate candidates, choose terms, or assert elections."),
        projection=("Return only the selected character's live private offers with bounded polity, "
                    "role, transition, expiry, and terms summary fields."),
        time="Reading or answering an already-local office offer takes no artificial world time."),
    combat_availability="unavailable", time_application="provider",
    context_tiers=("HOT", "WARM"), priority=891,
    write_domains=("agency_goals", "agency_plans", "events", "factions",
                   "organization_memberships", "organization_office_offers",
                   "organization_office_response_receipts",
                   "organization_office_vacancy_offers",
                   "organization_office_vacancy_response_receipts",
                   "organization_roles", "political_vacancies"))


__all__ = ["ORGANIZATION_OFFICE_PROVIDER", "ORGANIZATION_OFFICE_SCHEMA",
           "ORGANIZATION_OFFICE_VERSION", "OrganizationOfficeContract",
           "OrganizationOfficeError", "OrganizationOfficeKernel"]
