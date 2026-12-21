"""Explicit-consent NPC companion contracts with bounded combat opt-in.

This adapter models voluntary following, exact authored non-combat paid duty,
and an optional exact authored player-side combat role. It never grants NPC
actions, equipment, tactical targets, damage values, or enemy control: the
Rules and NPC combat kernels remain the only combat mechanics owners.
"""
from __future__ import annotations

import hashlib
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .business_operating_costs import BUSINESS_EMPLOYMENT_PRODUCER_KEY
from .economy import EconomyKernel
from .npc_life import EMPLOYMENT_RESERVE_OPERATOR, NpcLifeKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .public_visibility import is_publicly_visible, public_visibility_sql
from .simulation import SimulationKernel
from .party_logistics import (
    LOGISTICS_ACTIONS, LOGISTICS_MINUTES, PartyLogisticsError, PartyLogisticsKernel,
    accepted_party_terms_db, carried_supplies_db, install_party_logistics_db,
    offers_for_npc, public_party_terms, record_party_breach_db,
)

PLAYER_COMPANION_VERSION = "WE-PLAYER-COMPANIONS-1.3"
COMPANION_AUTONOMY_POLICY_VERSION = 1
RECRUIT_MINUTES = 5
DUTY_AGREEMENT_MINUTES = 5
COMBAT_ROLE_AGREEMENT_MINUTES = 5
MAX_ACTIVE_COMPANIONS = 4
MAX_FOLLOW_ROUTE_LEGS = 256
_FOLLOWING_STATUSES = frozenset({"active", "paused"})
_DUTY_BOUNDARY = "noncombat"
_DUTY_METADATA_FIELDS = {"advertisement", "companion_duty", "employment_terms"}
_DUTY_OFFER_FIELDS = {
    "job_id", "title", "kind", "location_id", "boundary", "payment",
    "shift_minutes", "wage_mode",
}
_COMBAT_ROLE = "player_side"
_COMBAT_CONSENT_VERSION = 1
_MAX_PUBLIC_COMBAT_COMPANIONS = 4
_MAX_PUBLIC_COMBAT_OPPONENTS = 8
_PUBLIC_DUTY_BLOCKERS = frozenset({
    "actor_dead", "actor_incapacitated", "commute_too_long",
    "commute_unreachable", "insufficient_funds", "other_activity",
    "reservation_expired",
})

_CONTRACT_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_companion_contracts (
    campaign_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','paused','dismissed')),
    pause_reason TEXT,
    fee_amount REAL NOT NULL CHECK(fee_amount >= 0),
    fee_currency TEXT NOT NULL,
    accepted_world_time TEXT NOT NULL,
    ended_world_time TEXT,
    duty_job_id TEXT,
    duty_terms_json TEXT,
    combat_role TEXT,
    combat_terms_json TEXT,
    consent_terms_json TEXT,
    last_autonomy_review_world_time TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,npc_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
)
"""

_COMMAND_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_companion_commands (
    campaign_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('recruit','dismiss','accept_duty','end_duty','accept_combat_role','end_combat_role','negotiate_terms','share_supply','return_supply')),
    npc_id TEXT NOT NULL,
    job_id TEXT,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,character_id,command_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
)
"""

_INDEX_SCHEMA = """
CREATE INDEX IF NOT EXISTS idx_player_companion_contracts_character
ON player_companion_contracts(campaign_id,character_id,status,npc_id)
"""


class PlayerCompanionError(ValueError):
    """Stable player-safe companion failure."""


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
]


class _CompanionRead(_ContractModel):
    action: Literal["options", "status"]


class _CompanionRecruitOrDismiss(_ContractModel):
    action: Literal["recruit", "dismiss", "end_duty", "accept_combat_role", "end_combat_role"]
    npc_id: Identifier


class _CompanionDutyOptions(_ContractModel):
    action: Literal["duty_options"]
    npc_id: Identifier


class _CompanionAcceptDuty(_ContractModel):
    action: Literal["accept_duty"]
    npc_id: Identifier
    job_id: Identifier


class _CompanionLogisticsTerms(_ContractModel):
    action: Literal["negotiate_terms"]
    npc_id: Identifier
    term_id: Identifier


class _CompanionSupplies(_ContractModel):
    action: Literal["share_supply", "return_supply"]
    npc_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=EconomyKernel.MAX_QUANTITY)]


CompanionContract = Annotated[
    _CompanionRead | _CompanionRecruitOrDismiss | _CompanionDutyOptions | _CompanionAcceptDuty
    | _CompanionLogisticsTerms | _CompanionSupplies,
    Field(discriminator="action"),
]


class PlayerCompanionKernel:
    """A small actor-bound contract adapter over canonical NPC records."""

    def __init__(self, engine: Any) -> None:
        self.e = engine
        self.economy = EconomyKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        db.execute(_CONTRACT_SCHEMA)
        columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(player_companion_contracts)")
        }
        if "duty_job_id" not in columns:
            db.execute("ALTER TABLE player_companion_contracts ADD COLUMN duty_job_id TEXT")
        if "duty_terms_json" not in columns:
            db.execute("ALTER TABLE player_companion_contracts ADD COLUMN duty_terms_json TEXT")
        if "combat_role" not in columns:
            db.execute("ALTER TABLE player_companion_contracts ADD COLUMN combat_role TEXT")
        if "combat_terms_json" not in columns:
            db.execute("ALTER TABLE player_companion_contracts ADD COLUMN combat_terms_json TEXT")
        if "consent_terms_json" not in columns:
            db.execute("ALTER TABLE player_companion_contracts ADD COLUMN consent_terms_json TEXT")
        if "last_autonomy_review_world_time" not in columns:
            db.execute(
                "ALTER TABLE player_companion_contracts ADD COLUMN last_autonomy_review_world_time TEXT"
            )

        existing = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='player_companion_commands'"
        ).fetchone()
        schema_sql = str(existing["sql"] or "") if existing is not None else ""
        command_columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(player_companion_commands)")
        } if existing is not None else set()
        if existing is not None and (
            "'accept_duty'" not in schema_sql
            or "'end_duty'" not in schema_sql
            or "'accept_combat_role'" not in schema_sql
            or "'end_combat_role'" not in schema_sql
            or "'negotiate_terms'" not in schema_sql
            or "job_id" not in command_columns
        ):
            legacy_job_id = "job_id" if "job_id" in command_columns else "NULL"
            db.execute(
                "ALTER TABLE player_companion_commands RENAME TO player_companion_commands_legacy"
            )
            db.execute(_COMMAND_SCHEMA)
            db.execute(
                f"""INSERT INTO player_companion_commands(
                       campaign_id,character_id,command_id,request_digest,action,npc_id,job_id,
                       result_json,revision,world_time,created_at)
                   SELECT campaign_id,character_id,command_id,request_digest,action,npc_id,{legacy_job_id},
                          result_json,revision,world_time,created_at
                     FROM player_companion_commands_legacy"""
            )
            db.execute("DROP TABLE player_companion_commands_legacy")
        else:
            db.execute(_COMMAND_SCHEMA)
        db.execute(_INDEX_SCHEMA)
        install_party_logistics_db(db)

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise PlayerCompanionError(f"{field} is unavailable")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerCompanionError(f"{field} is unavailable") from exc

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> sqlite3.Row:
        actor_id = self._id(actor_id, "actor")
        row = db.execute(
            "SELECT id,location,status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if (
            row is None
            or str(row["status"] or "") != "alive"
            or int(row["hp"] or 0) <= 0
            or not str(row["location"] or "")
        ):
            raise PlayerCompanionError("companion action is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_COMPANION_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return row

    def _in_combat_db(
        self, db: sqlite3.Connection, campaign_id: str, kind: str, actor_id: str
    ) -> bool:
        for row in db.execute(
            "SELECT participants_json FROM combats WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ):
            participants = self.e._loads(row["participants_json"] or "[]")
            if any(
                isinstance(item, Mapping)
                and item.get("kind") == kind
                and item.get("id") == actor_id
                for item in participants
            ):
                return True
        return False

    def _offer(self, npc: Mapping[str, Any]) -> dict[str, Any] | None:
        """Return only an exact, authored, freely offered agreement."""
        try:
            stats = self.e._loads(npc["stats_json"] or "{}")
        except (KeyError, TypeError, ValueError):
            return None
        if not is_publicly_visible(stats):
            return None
        raw = stats.get("companion_offer")
        if not isinstance(raw, Mapping):
            return None
        version = raw.get("version")
        if type(version) is not int or version not in {1, 2, 3}:
            return None
        expected = {"version", "willing", "fee", "currency_key"}
        if version in {2, 3}:
            expected.add("autonomy_policy")
        if version == 3:
            expected.add("combat_consent")
        if set(raw) != expected:
            return None
        if raw["willing"] is not True:
            return None
        fee = raw["fee"]
        if isinstance(fee, bool):
            return None
        try:
            amount = float(fee)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(amount) or amount < 0:
            return None
        currency = raw["currency_key"]
        if not isinstance(currency, str):
            return None
        try:
            if self.e._clean_id(currency) != currency:
                return None
        except (TypeError, ValueError):
            return None
        policy = None
        if version in {2, 3}:
            value = raw["autonomy_policy"]
            if not isinstance(value, Mapping) or set(value) != {
                "version", "review_interval_hours", "join_min_score", "stay_min_score",
            }:
                return None
            if type(value["version"]) is not int or value["version"] != COMPANION_AUTONOMY_POLICY_VERSION:
                return None
            interval = value["review_interval_hours"]
            join_min = value["join_min_score"]
            stay_min = value["stay_min_score"]
            if (
                type(interval) is not int or not 24 <= interval <= 720 or interval % 24 != 0
                or type(join_min) is not int or not -300 <= join_min <= 300
                or type(stay_min) is not int or not -300 <= stay_min <= 300
            ):
                return None
            policy = {
                "version": COMPANION_AUTONOMY_POLICY_VERSION,
                "review_interval_hours": interval,
                "join_min_score": join_min,
                "stay_min_score": stay_min,
            }
        combat_consent = None
        if version == 3:
            value = raw["combat_consent"]
            if (
                not isinstance(value, Mapping)
                or dict(value) != {
                    "version": _COMBAT_CONSENT_VERSION,
                    "role": _COMBAT_ROLE,
                }
            ):
                return None
            combat_consent = {
                "version": _COMBAT_CONSENT_VERSION,
                "role": _COMBAT_ROLE,
            }
        return {
            "fee": amount,
            "currency_key": currency,
            "offer_version": version,
            "autonomy_policy": policy,
            "combat_consent": combat_consent,
        }

    @staticmethod
    def _utc(value: str) -> datetime:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("companion world time must include a timezone")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _project_consent_terms(policy: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if policy is None:
            return None
        return {
            "version": int(policy["version"]),
            "review_interval_hours": int(policy["review_interval_hours"]),
            "join_min_score": int(policy["join_min_score"]),
            "stay_min_score": int(policy["stay_min_score"]),
            "formula": "relationship_need_memory_v1",
        }

    @staticmethod
    def _combat_terms(value: Any) -> dict[str, Any] | None:
        """Decode only the exact opt-in recorded by the companion agreement."""
        if not isinstance(value, Mapping) or dict(value) != {
            "version": _COMBAT_CONSENT_VERSION,
            "role": _COMBAT_ROLE,
        }:
            return None
        return {"version": _COMBAT_CONSENT_VERSION, "role": _COMBAT_ROLE}

    def _has_supported_combat_action_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str,
    ) -> bool:
        """Use the controller's read-only owned-action eligibility predicate.

        ``NpcCombatKernel._candidates_db`` reads and decodes only canonical
        rule activities and actor-object ownership. It does not roll, consume
        resources, mutate turn state, or reveal an action inventory here.
        """
        from .npc_combat import NpcCombatKernel

        return bool(NpcCombatKernel(self.e)._candidates_db(db, campaign_id, npc_id))

    def _autonomy_state_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, character_id: str,
    ) -> tuple[int, str]:
        relation = db.execute(
            """SELECT trust,fear,respect,affection FROM relationships
               WHERE campaign_id=? AND source_id=? AND target_id=?""",
            (campaign_id, npc_id, character_id),
        ).fetchone()
        values = {
            key: int(relation[key]) if relation is not None else 0
            for key in ("trust", "fear", "respect", "affection")
        }
        needs = {
            str(row["need"]): max(0.0, min(100.0, float(row["value"])))
            for row in db.execute(
                """SELECT need,value FROM npc_needs
                   WHERE campaign_id=? AND npc_id=?
                     AND need IN ('social','belonging','safety')""",
                (campaign_id, npc_id),
            )
        }
        pressure = max((needs.get(key, 0.0) for key in ("social", "belonging", "safety")), default=0.0)
        npc = db.execute(
            "SELECT memory_json FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone()
        try:
            memories = self.e._loads(npc["memory_json"] or "[]") if npc is not None else []
        except (TypeError, ValueError):
            memories = []
        supportive = adverse = 0
        if isinstance(memories, list):
            for memory in memories[-100:]:
                if (
                    not isinstance(memory, Mapping)
                    or set(memory) != {
                        "kind", "version", "character_id", "approach", "reaction",
                        "valence", "world_time", "event_id",
                    }
                    or memory.get("kind") != "player_social_attempt"
                    or memory.get("version") != 1
                    or memory.get("character_id") != character_id
                ):
                    continue
                valence = memory.get("valence")
                if type(valence) is int and valence == 1:
                    supportive += 1
                elif type(valence) is int and valence == -1:
                    adverse += 1
        supportive = min(6, supportive)
        adverse = min(6, adverse)
        penalties = {
            "adverse_history": adverse * 10,
            "mistrust": max(0, -values["trust"]),
            "fear": max(0, values["fear"]) // 2,
            "pressured": int(round(pressure / 4)),
        }
        score = (
            values["trust"]
            + round(values["respect"] / 2)
            + round(values["affection"] / 4)
            - penalties["fear"]
            - penalties["pressured"]
            - penalties["adverse_history"]
            + supportive * 5
        )
        largest_penalty = max(penalties, key=lambda key: (penalties[key], key))
        reason = largest_penalty if penalties[largest_penalty] > 0 else "independent_interest"
        return max(-300, min(300, int(score))), reason

    def _willingness_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str,
        character_id: str, policy: Mapping[str, Any] | None, *, threshold: str,
    ) -> tuple[bool, str | None]:
        if policy is None:
            return True, None
        score, reason = self._autonomy_state_db(db, campaign_id, npc_id, character_id)
        return score >= int(policy[threshold]), (None if score >= int(policy[threshold]) else reason)

    def _local_npc_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        location_id: str,
    ) -> sqlite3.Row:
        npc_id = self._id(npc_id, "npc")
        row = db.execute(
            """SELECT id,name,location,status,hp,stats_json FROM npcs
               WHERE campaign_id=? AND id=?""",
            (campaign_id, npc_id),
        ).fetchone()
        if (
            row is None
            or str(row["location"] or "") != location_id
            or str(row["status"] or "") != "alive"
            or int(row["hp"] or 0) <= 0
        ):
            raise PlayerCompanionError("companion is unavailable")
        return row

    @staticmethod
    def _contract_row_db(
        db: sqlite3.Connection, campaign_id: str, npc_id: str
    ) -> sqlite3.Row | None:
        return db.execute(
            "SELECT * FROM player_companion_contracts WHERE campaign_id=? AND npc_id=?",
            (campaign_id, npc_id),
        ).fetchone()

    @staticmethod
    def _following_count_db(
        db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> int:
        return int(db.execute(
            """SELECT COUNT(*) FROM player_companion_contracts
               WHERE campaign_id=? AND character_id=? AND status IN ('active','paused')""",
            (campaign_id, actor_id),
        ).fetchone()[0])

    def _recruitable_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any], sqlite3.Row | None]:
        actor = self._actor_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            raise PlayerCompanionError("companion action is unavailable")
        npc = self._local_npc_db(db, campaign_id, npc_id, str(actor["location"]))
        if self._in_combat_db(db, campaign_id, "npc", str(npc["id"])):
            raise PlayerCompanionError("companion is unavailable")
        offer = self._offer(npc)
        if offer is None:
            raise PlayerCompanionError("companion is unavailable")
        willing, _reason = self._willingness_db(
            db, campaign_id, str(npc["id"]), actor_id,
            offer["autonomy_policy"], threshold="join_min_score",
        )
        if not willing:
            raise PlayerCompanionError("companion is currently unwilling")
        contract = self._contract_row_db(db, campaign_id, str(npc["id"]))
        if contract is not None and str(contract["status"]) == "active":
            raise PlayerCompanionError("companion is unavailable")
        if contract is not None and str(contract["status"]) == "paused":
            if str(contract["character_id"]) != actor_id:
                raise PlayerCompanionError("companion is unavailable")
        elif self._following_count_db(db, campaign_id, actor_id) >= MAX_ACTIVE_COMPANIONS:
            raise PlayerCompanionError("companion limit reached")
        return npc, offer, contract

    def _project_contract(self, row: Mapping[str, Any]) -> dict[str, Any]:
        result = {
            "npc_id": str(row["npc_id"]),
            "status": str(row["status"]),
            "pause_reason": str(row["pause_reason"]) if row["pause_reason"] else None,
            "fee": float(row["fee_amount"]),
            "currency_key": str(row["fee_currency"]),
            "accepted_world_time": str(row["accepted_world_time"]),
        }
        if row["duty_job_id"]:
            result["duty_job_id"] = str(row["duty_job_id"])
        if str(row["combat_role"] or "") == _COMBAT_ROLE:
            try:
                combat_terms = self._combat_terms(self.e._loads(row["combat_terms_json"] or "{}"))
            except (TypeError, ValueError):
                combat_terms = None
            if combat_terms is not None:
                result["combat_role"] = _COMBAT_ROLE
                result["combat_consent"] = combat_terms
        try:
            raw_policy = row["consent_terms_json"]
        except (IndexError, KeyError):
            raw_policy = None
        if raw_policy:
            try:
                policy = self.e._loads(raw_policy)
            except (TypeError, ValueError):
                policy = None
            if isinstance(policy, Mapping):
                result["consent_terms"] = self._project_consent_terms(policy)
        return result

    def _project_contract_db(
        self, db: sqlite3.Connection, campaign_id: str, row: Mapping[str, Any],
    ) -> dict[str, Any]:
        result = self._project_contract(row)
        logistics = accepted_party_terms_db(self.e, db, campaign_id, row)
        if logistics is not None:
            score, _reason = self._autonomy_state_db(db, campaign_id, str(row["npc_id"]), str(row["character_id"]))
            result["logistics"] = public_party_terms(logistics)
            result["loyalty"] = "steady" if score >= logistics["min_score"] else "strained"
        supplies = carried_supplies_db(db, campaign_id, str(row["character_id"]), str(row["npc_id"]))
        if supplies:
            result["carried_supplies"] = supplies
        if "combat_role" in result:
            result["combat_role_ready"] = self._has_supported_combat_action_db(
                db, campaign_id, str(row["npc_id"]),
            )
        job_id = str(row["duty_job_id"] or "")
        if not job_id:
            return result
        reservation = db.execute(
            """SELECT status,blocked_code,reserved_world_time,last_settled_world_time,
                      total_work_minutes,paid_amount
                 FROM npc_job_reservations
                WHERE campaign_id=? AND job_id=? AND npc_id=?""",
            (campaign_id, job_id, str(row["npc_id"])),
        ).fetchone()
        try:
            snapshot = self.e._loads(row["duty_terms_json"] or "{}")
        except (TypeError, ValueError):
            snapshot = None
        if (
            not isinstance(snapshot, Mapping)
            or set(snapshot) not in (
                _DUTY_OFFER_FIELDS, _DUTY_OFFER_FIELDS | {BUSINESS_EMPLOYMENT_PRODUCER_KEY},
            )
            or reservation is None
        ):
            result["duty"] = {"job_id": job_id, "status": "unavailable"}
            return result
        blocker = str(reservation["blocked_code"] or "")
        result["duty"] = {
            **dict(snapshot),
            "status": str(reservation["status"]),
            "blocked_code": blocker if blocker in _PUBLIC_DUTY_BLOCKERS else None,
            "reserved_world_time": str(reservation["reserved_world_time"]),
            "last_settled_world_time": (
                str(reservation["last_settled_world_time"])
                if reservation["last_settled_world_time"] else None
            ),
            "total_work_minutes": int(reservation["total_work_minutes"]),
            "paid_amount": float(reservation["paid_amount"]),
        }
        return result

    def _owned_contract_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
        *, require_active: bool = False,
    ) -> sqlite3.Row:
        self._actor_db(db, campaign_id, actor_id)
        row = self._contract_row_db(db, campaign_id, npc_id)
        allowed = {"active"} if require_active else _FOLLOWING_STATUSES
        if (
            row is None
            or str(row["character_id"]) != actor_id
            or str(row["status"]) not in allowed
        ):
            raise PlayerCompanionError("companion is unavailable")
        return row

    def _combat_role_offer_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
    ) -> tuple[sqlite3.Row, sqlite3.Row, dict[str, Any], dict[str, Any]]:
        """Return an exact current combat-role offer, never a combat command."""
        actor = self._actor_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            raise PlayerCompanionError("companion combat role is unavailable")
        contract = self._owned_contract_db(
            db, campaign_id, actor_id, npc_id, require_active=True,
        )
        if contract["duty_job_id"] or str(contract["combat_role"] or "") == _COMBAT_ROLE:
            raise PlayerCompanionError("companion combat role is unavailable")
        npc = self._local_npc_db(db, campaign_id, npc_id, str(actor["location"]))
        if self._in_combat_db(db, campaign_id, "npc", npc_id):
            raise PlayerCompanionError("companion combat role is unavailable")
        offer = self._offer(npc)
        try:
            terms = self._combat_terms(self.e._loads(contract["combat_terms_json"] or "{}"))
        except (TypeError, ValueError):
            terms = None
        if terms is None or offer is None or offer.get("combat_consent") != terms:
            raise PlayerCompanionError("companion combat role is unavailable")
        if not self._has_supported_combat_action_db(db, campaign_id, npc_id):
            raise PlayerCompanionError("companion combat role is unavailable")
        willing, _reason = self._willingness_db(
            db, campaign_id, npc_id, actor_id, offer["autonomy_policy"],
            threshold="join_min_score",
        )
        if not willing:
            raise PlayerCompanionError("companion is currently unwilling")
        from .justice import JusticeKernel

        if JusticeKernel(self.e).actor_restrictions_db(
            db, campaign_id, actor_kind="npc", actor_id=npc_id,
        )["in_custody"]:
            raise PlayerCompanionError("companion combat role is unavailable")
        return actor, npc, dict(contract), terms

    def _combat_start_eligibility_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str,
        row: Mapping[str, Any], location_id: str,
    ) -> tuple[sqlite3.Row | None, str | None]:
        """Recheck a role at a combat-start boundary with a safe reason band."""
        npc_id = str(row["npc_id"])
        if str(row["status"] or "") != "active" or str(row["combat_role"] or "") != _COMBAT_ROLE:
            return None, "consent_unavailable"
        if row["duty_job_id"]:
            return None, "on_duty"
        try:
            terms = self._combat_terms(self.e._loads(row["combat_terms_json"] or "{}"))
        except (TypeError, ValueError):
            terms = None
        if terms is None:
            return None, "consent_unavailable"
        npc = db.execute(
            "SELECT id,name,location,status,hp,stats_json FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone()
        if npc is None or str(npc["status"] or "") != "alive" or int(npc["hp"] or 0) <= 0:
            return None, "not_capable"
        if str(npc["location"] or "") != location_id:
            return None, "not_local"
        offer = self._offer(npc)
        if offer is None or offer.get("combat_consent") != terms:
            return None, "consent_unavailable"
        willing, _reason = self._willingness_db(
            db, campaign_id, npc_id, actor_id, offer["autonomy_policy"],
            threshold="stay_min_score",
        )
        if not willing:
            return None, "consent_unavailable"
        if self._in_combat_db(db, campaign_id, "npc", npc_id):
            return None, "already_in_combat"
        from .justice import JusticeKernel

        if JusticeKernel(self.e).actor_restrictions_db(
            db, campaign_id, actor_kind="npc", actor_id=npc_id,
        )["in_custody"]:
            return None, "in_custody"
        if not self._has_supported_combat_action_db(db, campaign_id, npc_id):
            return None, "no_supported_owned_action"
        return npc, None

    def _duty_offer_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
        job_id: str,
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            raise PlayerCompanionError("companion action is unavailable")
        contract = self._owned_contract_db(
            db, campaign_id, actor_id, npc_id, require_active=True,
        )
        if contract["duty_job_id"]:
            raise PlayerCompanionError("companion duty is unavailable")
        logistics = accepted_party_terms_db(self.e, db, campaign_id, contract)
        if logistics and logistics["duty_job_ids"] is not None and job_id not in logistics["duty_job_ids"]:
            raise PlayerCompanionError("companion duty is outside the agreed boundaries")
        npc = self._local_npc_db(db, campaign_id, npc_id, str(actor["location"]))
        if self._offer(npc) is None or self._in_combat_db(db, campaign_id, "npc", npc_id):
            raise PlayerCompanionError("companion duty is unavailable")
        job = db.execute(
            "SELECT * FROM npc_jobs WHERE campaign_id=? AND id=?",
            (campaign_id, job_id),
        ).fetchone()
        if job is None or str(job["location_id"] or "") != str(actor["location"]):
            raise PlayerCompanionError("companion duty is unavailable")
        try:
            metadata = self.e._loads(job["metadata_json"] or "{}")
            if not isinstance(metadata, Mapping) or set(metadata) not in (
                _DUTY_METADATA_FIELDS, _DUTY_METADATA_FIELDS | {BUSINESS_EMPLOYMENT_PRODUCER_KEY},
            ):
                raise ValueError("unbound duty")
            expected_consent = {
                "version": 1,
                "character_id": actor_id,
                "npc_id": npc_id,
                "boundary": _DUTY_BOUNDARY,
            }
            producer_id = None
            if BUSINESS_EMPLOYMENT_PRODUCER_KEY in metadata:
                producer_id = self._id(metadata[BUSINESS_EMPLOYMENT_PRODUCER_KEY], "producer")
                if metadata[BUSINESS_EMPLOYMENT_PRODUCER_KEY] != producer_id:
                    raise ValueError("unbound duty")
                expected_consent[BUSINESS_EMPLOYMENT_PRODUCER_KEY] = producer_id
            consent = metadata["companion_duty"]
            if (
                not isinstance(consent, Mapping)
                or type(consent.get("version")) is not int
                or dict(consent) != expected_consent
            ):
                raise ValueError("unbound duty")
            advertisement = NpcLifeKernel(self.e)._normalized_job_advertisement(
                metadata["advertisement"]
            )
            if advertisement != {
                "visibility": "actor", "actor_keys": [f"npc:{npc_id}"]
            }:
                raise ValueError("unbound duty")
            life = NpcLifeKernel(self.e)
            terms = life._employment_terms_db(job)
            if (
                terms is None
                or str(terms["employer_kind"]) != "character"
                or str(terms["employer_id"]) != actor_id
                or self.e._loads(job["requirements_json"] or "{}")
                or self.e._loads(job["effects_json"] or "[]")
            ):
                raise ValueError("unbound duty")
            if producer_id is not None:
                from .player_business import PlayerBusinessKernel

                business = PlayerBusinessKernel(self.e)._status_db(
                    db, campaign_id, producer_id, actor_id,
                )
                if (
                    not business["available"] or business["owner_kind"] != "character"
                    or business["owner_id"] != actor_id
                ):
                    raise ValueError("unavailable duty business")
            checked = life._reserve_job_preflight_db(
                db, campaign_id, job_id, npc_id,
                reviewing_companion_duty=True,
                world_time=str(db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]),
            )
            # A reservation that predates this companion command has its own
            # lifecycle/authority. Never adopt it, because end/dismiss would
            # then release work this agreement did not create.
            if checked.get("already_active"):
                raise ValueError("preexisting reservation")
            if self.economy._balance_db(
                db, campaign_id, "character", actor_id, str(terms["currency_key"]),
            ) + 1e-9 < float(terms["wage_amount"]):
                raise ValueError("unfunded duty")
            title = str(job["title"] or "").strip()
            kind = str(job["kind"] or "").strip()
            if (
                not title or len(title) > 120
                or not kind or len(kind) > 100
                or any(ord(char) < 32 for char in title + kind)
            ):
                raise ValueError("unbounded duty")
        except (KeyError, PermissionError, TypeError, ValueError):
            raise PlayerCompanionError("companion duty is unavailable") from None
        offer = {
            "job_id": job_id,
            "title": title,
            "kind": kind,
            "location_id": str(job["location_id"]),
            "boundary": _DUTY_BOUNDARY,
            "payment": {
                "amount": float(terms["wage_amount"]),
                "currency_key": str(terms["currency_key"]),
            },
            "shift_minutes": int(terms["shift_minutes"]),
            "wage_mode": str(terms["wage_mode"]),
        }
        if producer_id is not None:
            offer[BUSINESS_EMPLOYMENT_PRODUCER_KEY] = producer_id
        return offer

    def _duty_options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
    ) -> dict[str, Any]:
        self._owned_contract_db(db, campaign_id, actor_id, npc_id, require_active=True)
        rows = db.execute(
            """SELECT id FROM npc_jobs
               WHERE campaign_id=? AND status IN ('open','active')
                 AND json_extract(metadata_json,'$.companion_duty.version')=1
                 AND json_extract(metadata_json,'$.companion_duty.character_id')=?
                 AND json_extract(metadata_json,'$.companion_duty.npc_id')=?
                 AND json_extract(metadata_json,'$.companion_duty.boundary')=?
               ORDER BY priority DESC,id""",
            (campaign_id, actor_id, npc_id, _DUTY_BOUNDARY),
        )
        offers: list[dict[str, Any]] = []
        for row in rows:
            try:
                offers.append(self._duty_offer_db(
                    db, campaign_id, actor_id, npc_id, str(row["id"]),
                ))
            except PlayerCompanionError:
                continue
            # Eligibility is the disclosure boundary. Cap only after the
            # complete safe check so invalid prefix rows cannot hide a later
            # offer and the truncation flag describes eligible offers.
            if len(offers) > 50:
                break
        return {
            "version": PLAYER_COMPANION_VERSION,
            "action": "duty_options",
            "npc_id": npc_id,
            "offers": offers[:50],
            "offers_truncated": len(offers) > 50,
            "limits": "Only exact authored non-combat paid duties are available; duties grant no combat control or profit share.",
        }

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            raise PlayerCompanionError("companion action is unavailable")
        rows = db.execute(
            f"""SELECT id,name,location,status,hp,stats_json FROM npcs
               WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
                 AND {public_visibility_sql("stats_json")}
               ORDER BY name,id LIMIT 51""",
            (campaign_id, str(actor["location"])),
        ).fetchall()
        offers = []
        for npc in rows[:50]:
            offer = self._offer(npc)
            contract = self._contract_row_db(db, campaign_id, str(npc["id"]))
            if offer is None or (
                contract is not None
                and str(contract["status"]) in _FOLLOWING_STATUSES
                and (
                    str(contract["character_id"]) != actor_id
                    or str(contract["status"]) == "active"
                )
            ):
                continue
            available, reason = self._willingness_db(
                db, campaign_id, str(npc["id"]), actor_id,
                offer["autonomy_policy"], threshold="join_min_score",
            )
            combat_consent = offer["combat_consent"]
            if combat_consent is not None and not self._has_supported_combat_action_db(
                db, campaign_id, str(npc["id"]),
            ):
                combat_consent = None
            offers.append({
                "npc_id": str(npc["id"]), "name": str(npc["name"]),
                "fee": offer["fee"], "currency_key": offer["currency_key"],
                "available": available,
                "reason_band": reason,
                "consent_terms": self._project_consent_terms(offer["autonomy_policy"]),
                "combat_consent": combat_consent,
                "resumes_paused_contract": bool(
                    contract is not None and str(contract["status"]) == "paused"
                ),
            })
        return {
            "version": PLAYER_COMPANION_VERSION,
            "action": "options",
            "location_id": str(actor["location"]),
            "offers": offers,
            "offers_truncated": len(rows) > 50,
            "maximum_following": MAX_ACTIVE_COMPANIONS,
            "following_count": self._following_count_db(db, campaign_id, actor_id),
            "limits": "Companions follow only by explicit authored consent. Exact authored paid duties pause following. A version-3 offer may separately permit an NPC-owned player-side combat role; it never grants tactics, gear, target selection, or enemy control.",
        }

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id, actor_id = self._id(campaign_id, "campaign"), self._id(actor_id, "actor")
        with self.e._db() as db:
            return self._options_db(db, campaign_id, actor_id)

    def status_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id, actor_id = self._id(campaign_id, "campaign"), self._id(actor_id, "actor")
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            rows = db.execute(
                """SELECT * FROM player_companion_contracts WHERE campaign_id=? AND character_id=?
                   AND status IN ('active','paused') ORDER BY npc_id""",
                (campaign_id, actor_id),
            ).fetchall()
            withdrawals = db.execute(
                """SELECT npc_id,pause_reason,ended_world_time,consent_terms_json
                   FROM player_companion_contracts
                   WHERE campaign_id=? AND character_id=? AND status='dismissed'
                     AND pause_reason LIKE 'npc_withdrew:%'
                   ORDER BY ended_world_time DESC,npc_id LIMIT 20""",
                (campaign_id, actor_id),
            ).fetchall()
            return {
                "version": PLAYER_COMPANION_VERSION, "action": "status",
                "companions": [
                    self._project_contract_db(db, campaign_id, row) for row in rows
                ],
                "recent_withdrawals": [
                    {
                        "npc_id": str(row["npc_id"]),
                        "reason_band": str(row["pause_reason"]).split(":", 1)[1],
                        "ended_world_time": str(row["ended_world_time"]),
                    }
                    for row in withdrawals
                ],
                "logistics_actions": self._logistics_choices_db(db, campaign_id, actor_id, str(actor["location"])),
                "recent_breaches": [
                    {"npc_id": row["npc_id"], "world_time": row["world_time"],
                     "retained_supplies": self.e._loads(row["supplies_json"])}
                    for row in db.execute(
                        """SELECT npc_id,world_time,supplies_json FROM party_logistics_breaches
                           WHERE campaign_id=? AND character_id=? ORDER BY revision DESC LIMIT 20""", (campaign_id, actor_id),
                    )
                ],
                "maximum_following": MAX_ACTIVE_COMPANIONS,
            }

    def _logistics_target_db(self, db, campaign_id, actor_id, parameters):
        actor = self._actor_db(db, campaign_id, actor_id)
        npc_id = self._id(parameters.get("npc_id"), "npc")
        npc = self._local_npc_db(db, campaign_id, npc_id, str(actor["location"]))
        contract = self._contract_row_db(db, campaign_id, npc_id)
        action = parameters["action"]
        if (not contract or contract["character_id"] != actor_id
                or not is_publicly_visible(self.e._loads(npc["stats_json"]))
                or self._in_combat_db(db, campaign_id, "character", actor_id)
                or self._in_combat_db(db, campaign_id, "npc", npc_id)
                or action != "return_supply" and (contract["status"] != "active" or self._offer(npc) is None)):
            raise PlayerCompanionError("companion logistics are unavailable")
        try:
            terms = PartyLogisticsKernel(self.e).target_db(db, campaign_id, actor_id, npc, contract, parameters)
        except PartyLogisticsError as exc:
            raise PlayerCompanionError(str(exc)) from exc
        if action == "share_supply":
            score, _reason = self._autonomy_state_db(db, campaign_id, npc_id, actor_id)
            if score < terms["min_score"]:
                raise PlayerCompanionError("companion supplies are unavailable")
        return actor, npc, contract, terms

    def _logistics_choices_db(self, db, campaign_id, actor_id, location_id):
        choices = []

        def add(label, action, npc_id, **fields):
            params = {"action": action, "npc_id": npc_id, **fields}
            try:
                self._logistics_target_db(db, campaign_id, actor_id, params)
            except (PlayerCompanionError, PermissionError):
                return
            choices.append({"label": label, "capability": "player.companions.interact", "parameters": params})

        for npc in db.execute(
            f"""SELECT n.id,n.name,n.stats_json FROM npcs n JOIN player_companion_contracts c
                 ON c.campaign_id=n.campaign_id AND c.npc_id=n.id
               WHERE n.campaign_id=? AND c.character_id=? AND n.location=? AND n.status='alive' AND n.hp>0
                 AND (c.status IN ('active','paused') OR EXISTS (
                       SELECT 1 FROM party_carried_supplies s WHERE s.campaign_id=c.campaign_id
                       AND s.character_id=c.character_id AND s.npc_id=c.npc_id AND s.qty>0))
                 AND {public_visibility_sql('n.stats_json')} ORDER BY n.name,n.id""", (campaign_id, actor_id, location_id),
        ):
            npc_id, name = npc["id"], npc["name"]
            for terms in offers_for_npc(self.e, npc).values():
                boundary = public_party_terms(terms)["duty_scope"]
                items = ", ".join(terms["carry_items"]) or "none"
                crew = f" · crew aboard {terms['crew_ship_id']}" if terms.get("crew_ship_id") else ""
                add(f"Discuss terms · {name} · {terms['wage']:g} {terms['currency_key']} up front"
                    f" · {terms['share_bps'] / 100:g}% of local sales · duties {boundary}"
                    f" · carries up to {terms['carry_limit']:g} units ({items}){crew}",
                    "negotiate_terms", npc_id, term_id=terms["term_id"])
            contract = self._contract_row_db(db, campaign_id, npc_id)
            accepted = accepted_party_terms_db(self.e, db, campaign_id, contract)
            if accepted:
                for item in accepted["carry_items"]:
                    add(f"Share 1 {item} · {name}", "share_supply", npc_id, item_id=item, qty=1.0)
            for supply in carried_supplies_db(db, campaign_id, actor_id, npc_id):
                qty = min(supply["qty"], 1.0)
                add(f"Retrieve {qty:g} {supply['item_id']} · {name}", "return_supply", npc_id,
                    item_id=supply["item_id"], qty=qty)
        return choices

    def duty_options_for_actor(
        self, campaign_id: str, actor_id: str, npc_id: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        npc_id = self._id(npc_id, "npc")
        with self.e._db() as db:
            return self._duty_options_db(db, campaign_id, actor_id, npc_id)

    def augment_public_combat_participants_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        controlled_actor_id: str,
        location: str,
        participants: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Add only server-derived opted-in companions to a new public combat.

        The caller's party/opposition selection is validated by the public
        combat authority owner. This method only stamps its frozen sides and
        appends exact role-bearing companions; it does not accept tactics,
        mechanics, or a requested companion list from the caller.
        """
        actor_id = self._id(controlled_actor_id, "actor")
        location_id = self._id(location, "location")
        actor = self._actor_db(db, campaign_id, actor_id)
        if str(actor["location"] or "") != location_id:
            raise PlayerCompanionError("companion combat is unavailable")
        stamped: list[dict[str, Any]] = []
        present: set[tuple[str, str]] = set()
        for item in participants:
            if not isinstance(item, Mapping):
                raise PlayerCompanionError("companion combat is unavailable")
            kind = str(item.get("kind") or "")
            participant_id = self._id(item.get("id"), "participant")
            if kind == "character":
                side = "player" if participant_id == actor_id else "opposition"
            elif kind == "npc":
                side = "opposition"
            else:
                raise PlayerCompanionError("companion combat is unavailable")
            key = (kind, participant_id)
            if key in present:
                raise PlayerCompanionError("companion combat is unavailable")
            present.add(key)
            stamped.append({"kind": kind, "id": participant_id, "public_side": side})

        rows = db.execute(
            """SELECT * FROM player_companion_contracts
               WHERE campaign_id=? AND character_id=? AND status='active'
                 AND combat_role=? ORDER BY npc_id LIMIT ?""",
            (campaign_id, actor_id, _COMBAT_ROLE, _MAX_PUBLIC_COMBAT_COMPANIONS + 1),
        ).fetchall()
        joined: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []
        for row in rows:
            npc_id = str(row["npc_id"])
            npc, reason = self._combat_start_eligibility_db(
                db, campaign_id, actor_id, row, location_id,
            )
            if npc is None:
                skipped.append({"npc_id": npc_id, "status": "skipped", "reason": str(reason)})
                continue
            if ("npc", npc_id) in present:
                # A public caller may never select a companion. The combat
                # owner treats this as invalid; retaining the safe report here
                # makes a direct internal caller auditable without changing
                # allegiance from the frozen default opposition stamp.
                skipped.append({"npc_id": npc_id, "status": "skipped", "reason": "caller_selected"})
                continue
            if len(joined) >= _MAX_PUBLIC_COMBAT_COMPANIONS:
                skipped.append({"npc_id": npc_id, "status": "skipped", "reason": "party_cap"})
                continue
            present.add(("npc", npc_id))
            stamped.append({
                "kind": "npc", "id": npc_id, "name": str(npc["name"]),
                "public_side": "player", "companion_contract_id": npc_id,
            })
            joined.append({"npc_id": npc_id, "status": "joined"})
        return {
            "participants": stamped,
            "joined_companions": joined,
            "skipped_companions": skipped,
        }

    def public_combat_party_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        controlled_actor_id: str,
        combat: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Read frozen public sides; loss of eligibility never changes allegiance."""
        actor_id = self._id(controlled_actor_id, "actor")
        participants = combat.get("participants")
        if not isinstance(participants, list):
            raise PlayerCompanionError("companion combat is unavailable")
        # Compatible legacy public duels predate frozen side annotations.
        unmarked = all(
            isinstance(item, Mapping) and "public_side" not in item
            for item in participants
        )
        if unmarked and len(participants) == 2:
            character_ids = [str(item.get("id") or "") for item in participants
                             if isinstance(item, Mapping) and item.get("kind") == "character"]
            npc_ids = [str(item.get("id") or "") for item in participants
                       if isinstance(item, Mapping) and item.get("kind") == "npc"]
            if character_ids == [actor_id] and len(npc_ids) == 1:
                return {
                    "character_id": actor_id,
                    "companion_npc_ids": (),
                    "party": frozenset({("character", actor_id)}),
                    "opponents": ({"kind": "npc", "id": npc_ids[0]},),
                    "skipped_companions": (),
                    "legacy_duel": True,
                }
        party: set[tuple[str, str]] = set()
        opponents: list[dict[str, str]] = []
        companion_ids: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in participants:
            if not isinstance(item, Mapping):
                raise PlayerCompanionError("companion combat is unavailable")
            kind = str(item.get("kind") or "")
            participant_id = self._id(item.get("id"), "participant")
            side = str(item.get("public_side") or "")
            if side == "player":
                party.add((kind, participant_id))
                if kind == "npc":
                    companion_ids.append(participant_id)
                    row = self._contract_row_db(db, campaign_id, participant_id)
                    if (
                        row is None or str(row["character_id"] or "") != actor_id
                        or str(row["combat_role"] or "") != _COMBAT_ROLE
                    ):
                        skipped.append({"npc_id": participant_id, "status": "skipped", "reason": "role_inactive"})
            elif side == "opposition" and kind == "npc":
                opponents.append({"kind": kind, "id": participant_id})
            else:
                raise PlayerCompanionError("companion combat is unavailable")
        if party != {("character", actor_id)} | {("npc", npc_id) for npc_id in companion_ids}:
            raise PlayerCompanionError("companion combat is unavailable")
        if len(companion_ids) > _MAX_PUBLIC_COMBAT_COMPANIONS or not opponents or len(opponents) > _MAX_PUBLIC_COMBAT_OPPONENTS:
            raise PlayerCompanionError("companion combat is unavailable")
        return {
            "character_id": actor_id,
            "companion_npc_ids": tuple(companion_ids),
            "party": frozenset(party),
            "opponents": tuple(opponents),
            "skipped_companions": tuple(skipped),
            "legacy_duel": False,
        }

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        if action == "options":
            self._options_db(db, campaign_id, actor_id)
            return {"action": action}
        if action == "status":
            self._actor_db(db, campaign_id, actor_id)
            return {"action": action}
        npc_id = self._id(parameters.get("npc_id"), "npc")
        if action in LOGISTICS_ACTIONS:
            self._logistics_target_db(db, campaign_id, actor_id, parameters)
            return dict(parameters)
        if action == "duty_options":
            self._duty_options_db(db, campaign_id, actor_id, npc_id)
            return {"action": action, "npc_id": npc_id}
        if action == "accept_duty":
            job_id = self._id(parameters.get("job_id"), "job")
            self._duty_offer_db(db, campaign_id, actor_id, npc_id, job_id)
            return {"action": action, "npc_id": npc_id, "job_id": job_id}
        if action == "accept_combat_role":
            self._combat_role_offer_db(db, campaign_id, actor_id, npc_id)
            return {"action": action, "npc_id": npc_id}
        if action == "end_combat_role":
            self._actor_db(db, campaign_id, actor_id)
            if self._in_combat_db(db, campaign_id, "character", actor_id):
                raise PlayerCompanionError("companion combat role is unavailable")
            row = self._owned_contract_db(db, campaign_id, actor_id, npc_id, require_active=True)
            if str(row["combat_role"] or "") != _COMBAT_ROLE:
                raise PlayerCompanionError("companion combat role is unavailable")
            return {"action": action, "npc_id": npc_id}
        if action == "end_duty":
            row = self._owned_contract_db(db, campaign_id, actor_id, npc_id)
            if not row["duty_job_id"]:
                raise PlayerCompanionError("companion duty is unavailable")
            return {"action": action, "npc_id": npc_id}
        if action == "recruit":
            self._recruitable_db(db, campaign_id, actor_id, npc_id)
            return {"action": action, "npc_id": npc_id}
        if action == "dismiss":
            self._actor_db(db, campaign_id, actor_id)
            if self._in_combat_db(db, campaign_id, "character", actor_id):
                raise PlayerCompanionError("companion action is unavailable")
            row = self._contract_row_db(db, campaign_id, npc_id)
            if row is None or str(row["character_id"]) != actor_id or str(row["status"]) not in _FOLLOWING_STATUSES:
                raise PlayerCompanionError("companion is unavailable")
            return {"action": action, "npc_id": npc_id}
        raise PlayerCompanionError("companion action is unavailable")

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
        if str(parameters.get("action") or "") in {
            "options", "status", "duty_options", "dismiss", "end_duty", "end_combat_role"
        }:
            return 0
        with self.e._db() as db:
            self.validate_references_db(db, campaign_id, actor_id, parameters)
        if str(parameters.get("action") or "") in LOGISTICS_ACTIONS:
            return LOGISTICS_MINUTES
        if str(parameters.get("action") or "") == "accept_combat_role":
            return COMBAT_ROLE_AGREEMENT_MINUTES
        return RECRUIT_MINUTES

    def _digest(self, value: Mapping[str, Any]) -> str:
        return hashlib.sha256(self.e._dumps(dict(value)).encode()).hexdigest()

    def _receipt_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, command_id: str, digest: str
    ) -> dict[str, Any] | None:
        row = db.execute(
            """SELECT request_digest,result_json FROM player_companion_commands
               WHERE campaign_id=? AND character_id=? AND command_id=?""",
            (campaign_id, actor_id, command_id),
        ).fetchone()
        if row is None:
            return None
        if str(row["request_digest"]) != digest:
            raise PlayerCompanionError("PLAYER_COMPANION_IDEMPOTENCY_CONFLICT")
        result = self.e._loads(row["result_json"] or "{}")
        if not isinstance(result, dict):
            raise PlayerCompanionError("companion receipt is invalid")
        return result

    def _record_receipt_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, command_id: str,
        digest: str, action: str, npc_id: str, result: Mapping[str, Any], revision: int, when: str,
        *, job_id: str | None = None,
    ) -> None:
        db.execute(
            """INSERT INTO player_companion_commands(
                   campaign_id,character_id,command_id,request_digest,action,npc_id,job_id,result_json,revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, actor_id, command_id, digest, action, npc_id, job_id,
             self.e._dumps(dict(result)), revision, when, self.e._now()),
        )

    def _set_contract_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
        *, status: str, pause_reason: str | None, offer: Mapping[str, Any], when: str,
    ) -> None:
        db.execute(
            """INSERT INTO player_companion_contracts(
                   campaign_id,npc_id,character_id,status,pause_reason,fee_amount,fee_currency,
                   accepted_world_time,ended_world_time,combat_role,combat_terms_json,
                   consent_terms_json,last_autonomy_review_world_time,updated_at)
               VALUES(?,?,?,?,?,?,?,?,NULL,NULL,?,?,NULL,?)
               ON CONFLICT(campaign_id,npc_id) DO UPDATE SET
                   character_id=excluded.character_id,status=excluded.status,pause_reason=excluded.pause_reason,
                   fee_amount=excluded.fee_amount,fee_currency=excluded.fee_currency,
                   accepted_world_time=excluded.accepted_world_time,ended_world_time=NULL,
                   duty_job_id=NULL,duty_terms_json=NULL,combat_role=NULL,combat_terms_json=NULL,
                   consent_terms_json=excluded.consent_terms_json,
                   last_autonomy_review_world_time=NULL,updated_at=excluded.updated_at""",
            (campaign_id, npc_id, actor_id, status, pause_reason, float(offer["fee"]),
             str(offer["currency_key"]), when,
             self.e._dumps(offer["combat_consent"]) if offer["combat_consent"] is not None else None,
             self.e._dumps(offer["autonomy_policy"]) if offer["autonomy_policy"] is not None else None,
             self.e._now()),
        )

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character":
            raise PlayerCompanionError("companion action is unavailable")
        campaign_id, actor_id = self._id(campaign_id, "campaign"), self._id(actor_id, "actor")
        values = dict(payload)
        action = str(values.pop("action", ""))
        command_id = values.pop("_server_execution_key", None)
        if action == "options" and not values:
            return self.options_for_actor(campaign_id, actor_id)
        if action == "status" and not values:
            return self.status_for_actor(campaign_id, actor_id)
        if action == "duty_options" and set(values) == {"npc_id"}:
            return self.duty_options_for_actor(campaign_id, actor_id, values["npc_id"])
        if action in LOGISTICS_ACTIONS:
            expected = {"npc_id", "term_id"} if action == "negotiate_terms" else {"npc_id", "item_id", "qty"}
            if set(values) != expected:
                raise PlayerCompanionError("companion parameters are not exact")
            return self._dispatch_logistics(campaign_id, actor_id, self._id(command_id, "server execution key"),
                                            {"action": action, **values})
        expected = {"npc_id", "job_id"} if action == "accept_duty" else {"npc_id"}
        if action not in {"recruit", "dismiss", "accept_duty", "end_duty", "accept_combat_role", "end_combat_role"} or set(values) != expected:
            raise PlayerCompanionError("companion parameters are not exact")
        if not isinstance(command_id, str) or not command_id:
            raise PlayerCompanionError("companion mutation requires a server execution key")
        command_id, npc_id = self._id(command_id, "server execution key"), self._id(values["npc_id"], "npc")
        job_id = self._id(values["job_id"], "job") if action == "accept_duty" else None
        digest_values = {"action": action, "npc_id": npc_id}
        if job_id is not None:
            digest_values["job_id"] = job_id
        digest = self._digest(digest_values)
        with self.e._write_db() as db:
            prior = self._receipt_db(db, campaign_id, actor_id, command_id, digest)
            if prior is not None:
                return prior
            if action == "accept_combat_role":
                actor, npc, contract, terms = self._combat_role_offer_db(
                    db, campaign_id, actor_id, npc_id,
                )
                source = str(actor["location"])
                campaign = SimulationKernel(self.e).advance_db(
                    db, campaign_id, COMBAT_ROLE_AGREEMENT_MINUTES,
                    reason="A character and companion agreed a bounded combat role.",
                )
                actor, npc, renewed_contract, renewed_terms = self._combat_role_offer_db(
                    db, campaign_id, actor_id, npc_id,
                )
                if (
                    str(actor["location"] or "") != source
                    or str(npc["location"] or "") != source
                    or renewed_terms != terms
                    or renewed_contract["accepted_world_time"] != contract["accepted_world_time"]
                ):
                    raise PlayerCompanionError("companion combat role is unavailable")
                when, revision = str(campaign["world_time"]), int(campaign["revision"])
                db.execute(
                    """UPDATE player_companion_contracts
                       SET combat_role=?,combat_terms_json=?,updated_at=?
                       WHERE campaign_id=? AND npc_id=? AND character_id=?
                         AND status='active' AND duty_job_id IS NULL""",
                    (_COMBAT_ROLE, self.e._dumps(terms), self.e._now(),
                     campaign_id, npc_id, actor_id),
                )
                event_id = self.e._insert_event(
                    db, campaign_id, revision, "player_companion_combat_role_accepted",
                    "A companion accepted a bounded player-side combat role.",
                    region=source, actor_id=actor_id, target_id=npc_id,
                    payload={"role": _COMBAT_ROLE, "perceivable": False},
                    sensitivity="PRIVATE", scope_type="ENTITY",
                    principal_kind="character", principal_id=actor_id,
                )
                result = {
                    "version": PLAYER_COMPANION_VERSION, "action": action,
                    "success": True, "npc_id": npc_id, "role": _COMBAT_ROLE,
                    "duration_minutes": COMBAT_ROLE_AGREEMENT_MINUTES,
                    "revision": revision, "event_id": event_id,
                    "limits": "The companion uses only its own authored actions on server-owned turns. This grants no player targeting, damage, gear, or enemy control.",
                }
                self._record_receipt_db(
                    db, campaign_id, actor_id, command_id, digest, action, npc_id,
                    result, revision, when,
                )
                return result

            if action == "end_combat_role":
                self.validate_references_db(
                    db, campaign_id, actor_id, {"action": action, "npc_id": npc_id},
                )
                revision = self.e._next_revision(db, campaign_id)
                when = str(db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"])
                db.execute(
                    """UPDATE player_companion_contracts
                       SET combat_role=NULL,combat_terms_json=NULL,updated_at=?
                       WHERE campaign_id=? AND npc_id=? AND character_id=? AND status='active'""",
                    (self.e._now(), campaign_id, npc_id, actor_id),
                )
                event_id = self.e._insert_event(
                    db, campaign_id, revision, "player_companion_combat_role_ended",
                    "A companion ended a bounded player-side combat role.",
                    actor_id=actor_id, target_id=npc_id, payload={"perceivable": False},
                    sensitivity="PRIVATE", scope_type="ENTITY",
                    principal_kind="character", principal_id=actor_id,
                )
                result = {
                    "version": PLAYER_COMPANION_VERSION, "action": action,
                    "success": True, "npc_id": npc_id, "revision": revision,
                    "event_id": event_id,
                }
                self._record_receipt_db(
                    db, campaign_id, actor_id, command_id, digest, action, npc_id,
                    result, revision, when,
                )
                return result
            if action == "accept_duty":
                assert job_id is not None
                offer = self._duty_offer_db(db, campaign_id, actor_id, npc_id, job_id)
                source = str(offer["location_id"])
                campaign = SimulationKernel(self.e).advance_db(
                    db, campaign_id, DUTY_AGREEMENT_MINUTES,
                    reason="A character and companion agreed exact paid duty terms.",
                )
                actor = self._actor_db(db, campaign_id, actor_id)
                renewed_offer = self._duty_offer_db(db, campaign_id, actor_id, npc_id, job_id)
                if str(actor["location"]) != source or renewed_offer != offer:
                    raise PlayerCompanionError("companion duty is unavailable")
                when, revision = str(campaign["world_time"]), int(campaign["revision"])
                from .mechanisms import MechanismKernel

                # NPC Life requires this agreement for linked business jobs.
                # A failed reservation rolls back the agreement and elapsed time.
                db.execute(
                    """UPDATE player_companion_contracts
                       SET status='paused',pause_reason='companion_duty_accepting',duty_job_id=?,
                           duty_terms_json=?,combat_role=NULL,combat_terms_json=NULL,updated_at=?
                       WHERE campaign_id=? AND npc_id=? AND character_id=? AND status='active'""",
                    (job_id, self.e._dumps(offer), self.e._now(), campaign_id, npc_id, actor_id),
                )
                life = NpcLifeKernel(self.e)
                life._ensure_employment_operators_db(db, campaign_id)
                MechanismKernel(self.e).execute_operator_db(
                    db, campaign_id, EMPLOYMENT_RESERVE_OPERATOR,
                    bindings={
                        "actor": {"kind": "npc", "id": npc_id},
                        "job": {"kind": "job", "id": job_id},
                    },
                    idempotency_key="duty:" + self._digest({
                        "campaign_id": campaign_id,
                        "character_id": actor_id,
                        "command_id": command_id,
                        "request": digest_values,
                    })[:40],
                    revision=revision,
                    world_time=when,
                    execution_scope="companion-duty",
                    step_identity=f"companion-duty:{npc_id}:{job_id}",
                )
                db.execute(
                    """UPDATE player_companion_contracts SET pause_reason='companion_duty'
                       WHERE campaign_id=? AND npc_id=? AND character_id=?
                         AND pause_reason='companion_duty_accepting' AND duty_job_id=?""",
                    (campaign_id, npc_id, actor_id, job_id),
                )
                event_id = self.e._insert_event(
                    db, campaign_id, revision, "player_companion_duty_accepted",
                    "A character and companion entered a paid non-combat duty agreement.",
                    region=source, actor_id=actor_id, target_id=npc_id,
                    payload={"job_id": job_id, "perceivable": False},
                    sensitivity="PRIVATE", scope_type="ENTITY",
                    principal_kind="character", principal_id=actor_id,
                )
                result = {
                    "version": PLAYER_COMPANION_VERSION, "action": action,
                    "success": True, "npc_id": npc_id, "duty": offer,
                    "duration_minutes": DUTY_AGREEMENT_MINUTES,
                    "revision": revision, "event_id": event_id,
                    "limits": "Paid non-combat duty pauses following; it grants no combat control or profit share.",
                }
                self._record_receipt_db(
                    db, campaign_id, actor_id, command_id, digest, action, npc_id,
                    result, revision, when, job_id=job_id,
                )
                return result

            if action == "end_duty":
                row = self._owned_contract_db(db, campaign_id, actor_id, npc_id)
                linked_job_id = str(row["duty_job_id"] or "")
                if not linked_job_id:
                    raise PlayerCompanionError("companion duty is unavailable")
                when = str(db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"])
                reservation = db.execute(
                    """SELECT status FROM npc_job_reservations
                       WHERE campaign_id=? AND job_id=? AND npc_id=?""",
                    (campaign_id, linked_job_id, npc_id),
                ).fetchone()
                released = bool(reservation is not None and reservation["status"] == "active")
                if released:
                    NpcLifeKernel(self.e)._release_job_db(
                        db, campaign_id, linked_job_id, npc_id, completed=False,
                        reason="companion_duty_ended",
                    )
                status, pause_reason = self._restored_follow_state_db(
                    db, campaign_id, actor_id, npc_id,
                )
                revision = self.e._next_revision(db, campaign_id)
                db.execute(
                    """UPDATE player_companion_contracts
                       SET status=?,pause_reason=?,duty_job_id=NULL,duty_terms_json=NULL,updated_at=?
                       WHERE campaign_id=? AND npc_id=? AND character_id=?""",
                    (status, pause_reason, self.e._now(), campaign_id, npc_id, actor_id),
                )
                event_id = self.e._insert_event(
                    db, campaign_id, revision, "player_companion_duty_ended",
                    "A character and companion ended a paid duty agreement.",
                    actor_id=actor_id, target_id=npc_id,
                    payload={"perceivable": False}, sensitivity="PRIVATE",
                    scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
                )
                result = {
                    "version": PLAYER_COMPANION_VERSION, "action": action,
                    "success": True, "npc_id": npc_id, "job_id": linked_job_id,
                    "reservation_released": released, "following_status": status,
                    "pause_reason": pause_reason, "revision": revision, "event_id": event_id,
                }
                self._record_receipt_db(
                    db, campaign_id, actor_id, command_id, digest, action, npc_id,
                    result, revision, when, job_id=linked_job_id,
                )
                return result

            if action == "dismiss":
                self.validate_references_db(db, campaign_id, actor_id, {"action": action, "npc_id": npc_id})
                row = self._contract_row_db(db, campaign_id, npc_id)
                linked_job_id = str(row["duty_job_id"] or "") if row is not None else ""
                if linked_job_id:
                    reservation = db.execute(
                        """SELECT status FROM npc_job_reservations
                           WHERE campaign_id=? AND job_id=? AND npc_id=?""",
                        (campaign_id, linked_job_id, npc_id),
                    ).fetchone()
                    if reservation is not None and reservation["status"] == "active":
                        NpcLifeKernel(self.e)._release_job_db(
                            db, campaign_id, linked_job_id, npc_id, completed=False,
                            reason="companion_dismissed",
                        )
                revision = self.e._next_revision(db, campaign_id)
                when = str(db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"])
                db.execute(
                    """UPDATE player_companion_contracts SET status='dismissed',pause_reason=NULL,
                       duty_job_id=NULL,duty_terms_json=NULL,combat_role=NULL,combat_terms_json=NULL,
                       ended_world_time=?,updated_at=?
                       WHERE campaign_id=? AND npc_id=?""",
                    (when, self.e._now(), campaign_id, npc_id),
                )
                event_id = self.e._insert_event(
                    db, campaign_id, revision, "player_companion_dismissed", "A character ended a companion agreement.",
                    actor_id=actor_id, target_id=npc_id, payload={"perceivable": False},
                    sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
                )
                result = {"version": PLAYER_COMPANION_VERSION, "action": "dismiss", "success": True,
                          "npc_id": npc_id, "fee_refunded": 0.0, "revision": revision, "event_id": event_id,
                          "limits": "Dismissal ends following and does not refund a joining fee."}
                self._record_receipt_db(db, campaign_id, actor_id, command_id, digest, action, npc_id, result, revision, when)
                return result

            npc, offer, old = self._recruitable_db(db, campaign_id, actor_id, npc_id)
            source = str(npc["location"])
            resuming = old is not None and str(old["character_id"]) == actor_id and str(old["status"]) == "paused"
            campaign = SimulationKernel(self.e).advance_db(
                db, campaign_id, RECRUIT_MINUTES, reason="A character discussed a companion agreement."
            )
            actor = self._actor_db(db, campaign_id, actor_id)
            npc, renewed_offer, renewed_contract = self._recruitable_db(db, campaign_id, actor_id, npc_id)
            still_resuming = renewed_contract is not None and str(renewed_contract["status"]) == "paused"
            if (
                str(actor["location"]) != source
                or str(npc["location"]) != source
                or renewed_offer != offer
                or still_resuming != resuming
                or (resuming and renewed_contract["accepted_world_time"] != old["accepted_world_time"])
            ):
                raise PlayerCompanionError("companion is unavailable")
            when, revision = str(campaign["world_time"]), int(campaign["revision"])
            charged = 0.0 if resuming else float(offer["fee"])
            if charged:
                self.economy._transfer_balance_db(
                    db, campaign_id, "character", actor_id, "npc", npc_id,
                    str(offer["currency_key"]), charged,
                )
            self.e._canonize_materialized_npc_db(db, campaign_id, npc_id, "gameplay companion agreement")
            self._set_contract_db(db, campaign_id, actor_id, npc_id, status="active", pause_reason=None, offer=offer, when=when)
            combat_consent = offer["combat_consent"]
            if combat_consent is not None and not self._has_supported_combat_action_db(
                db, campaign_id, npc_id,
            ):
                combat_consent = None
            event_id = self.e._insert_event(
                db, campaign_id, revision, "player_companion_recruited", "A character entered a voluntary companion agreement.",
                region=source, actor_id=actor_id, target_id=npc_id,
                payload={"fee": charged, "currency_key": str(offer["currency_key"]), "perceivable": False},
                sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
            )
            result = {"version": PLAYER_COMPANION_VERSION, "action": "recruit", "success": True,
                      "npc_id": npc_id, "resumed": resuming, "fee_paid": charged,
                      "currency_key": str(offer["currency_key"]), "duration_minutes": RECRUIT_MINUTES,
                      "consent_terms": self._project_consent_terms(offer["autonomy_policy"]),
                      "combat_consent": combat_consent,
                      "revision": revision, "event_id": event_id,
                      "limits": "This is voluntary following only. A version-2/3 authored consent policy may permit later NPC withdrawal; version-1 agreements retain prior behavior. A role is disclosed only when the NPC currently has a controller-supported owned action; it still grants no tactics, wages, supply sharing, or travel-speed parity."}
            self._record_receipt_db(db, campaign_id, actor_id, command_id, digest, action, npc_id, result, revision, when)
            return result

    def _dispatch_logistics(self, campaign_id, actor_id, command_id, parameters):
        digest = self._digest(parameters)
        action, npc_id = parameters["action"], parameters["npc_id"]
        with self.e._write_db() as db:
            prior = self._receipt_db(db, campaign_id, actor_id, command_id, digest)
            if prior is not None:
                return prior
            actor, _npc, prior_contract, prior_terms = self._logistics_target_db(db, campaign_id, actor_id, parameters)
            source = str(actor["location"])
            campaign = SimulationKernel(self.e).advance_db(db, campaign_id, LOGISTICS_MINUTES, reason="Party logistics")
            actor, _npc, contract, terms = self._logistics_target_db(db, campaign_id, actor_id, parameters)
            if (str(actor["location"]) != source or terms != prior_terms
                    or contract["accepted_world_time"] != prior_contract["accepted_world_time"]):
                raise PlayerCompanionError("companion logistics are unavailable")
            when, revision = str(campaign["world_time"]), int(campaign["revision"])
            score, _reason = self._autonomy_state_db(db, campaign_id, npc_id, actor_id) if action == "negotiate_terms" else (0, None)
            detail = PartyLogisticsKernel(self.e).apply_db(db, campaign_id, actor_id, npc_id, contract,
                                                            parameters, terms, score, when)
            event_id = self.e._insert_event(
                db, campaign_id, revision, "player_companion_logistics", "A character handled party logistics.",
                region=source, actor_id=actor_id, target_id=npc_id, payload={"action": action, **detail},
                world_time_override=when, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
            )
            result = {"version": PLAYER_COMPANION_VERSION, "action": action, "npc_id": npc_id,
                      "duration_minutes": LOGISTICS_MINUTES, "event_id": event_id, "revision": revision, **detail}
            self._record_receipt_db(db, campaign_id, actor_id, command_id, digest, action, npc_id, result, revision, when)
            return result

    def review_autonomy_db(
        self, db: sqlite3.Connection, campaign_id: str, *, revision: int, world_time: str,
    ) -> dict[str, int]:
        """Review only contracts whose accepted snapshot explicitly opted in."""
        self.install_schema_db(db)
        now = self._utc(world_time)
        rows = db.execute(
            """SELECT * FROM player_companion_contracts
               WHERE campaign_id=? AND status IN ('active','paused')
                 AND consent_terms_json IS NOT NULL
               ORDER BY npc_id LIMIT 256""",
            (campaign_id,),
        ).fetchall()
        tally = {"reviewed": 0, "withdrew": 0}
        for row in rows:
            try:
                policy = self.e._loads(row["consent_terms_json"])
            except (TypeError, ValueError):
                continue
            if (
                not isinstance(policy, Mapping)
                or set(policy) != {
                    "version", "review_interval_hours", "join_min_score", "stay_min_score",
                }
                or type(policy.get("version")) is not int
                or policy["version"] != COMPANION_AUTONOMY_POLICY_VERSION
                or type(policy.get("review_interval_hours")) is not int
                or not 24 <= policy["review_interval_hours"] <= 720
                or policy["review_interval_hours"] % 24 != 0
                or type(policy.get("join_min_score")) is not int
                or not -300 <= policy["join_min_score"] <= 300
                or type(policy.get("stay_min_score")) is not int
                or not -300 <= policy["stay_min_score"] <= 300
            ):
                continue
            base_time = row["last_autonomy_review_world_time"] or row["accepted_world_time"]
            try:
                due = self._utc(str(base_time)) + timedelta(hours=policy["review_interval_hours"])
            except (TypeError, ValueError):
                continue
            if now < due:
                continue
            npc_id, actor_id = str(row["npc_id"]), str(row["character_id"])
            # Elapsed-world execution revalidates both actors and active
            # contract state. Combat is not interrupted by this social review.
            npc = db.execute(
                "SELECT status,hp FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone()
            actor = db.execute(
                "SELECT status,hp FROM characters WHERE campaign_id=? AND id=?",
                (campaign_id, actor_id),
            ).fetchone()
            if (
                npc is None or actor is None
                or str(npc["status"]) != "alive" or int(npc["hp"] or 0) <= 0
                or str(actor["status"]) != "alive" or int(actor["hp"] or 0) <= 0
                or self._in_combat_db(db, campaign_id, "npc", npc_id)
                or self._in_combat_db(db, campaign_id, "character", actor_id)
            ):
                continue
            current = self._contract_row_db(db, campaign_id, npc_id)
            if (
                current is None
                or str(current["character_id"]) != actor_id
                or str(current["status"]) not in _FOLLOWING_STATUSES
                or str(current["accepted_world_time"]) != str(row["accepted_world_time"])
            ):
                continue
            willing, reason = self._willingness_db(
                db, campaign_id, npc_id, actor_id, policy,
                threshold="stay_min_score",
            )
            tally["reviewed"] += 1
            if willing:
                db.execute(
                    """UPDATE player_companion_contracts
                       SET last_autonomy_review_world_time=?,updated_at=?
                       WHERE campaign_id=? AND npc_id=? AND character_id=?
                         AND accepted_world_time=? AND status IN ('active','paused')""",
                    (world_time, self.e._now(), campaign_id, npc_id, actor_id,
                     str(row["accepted_world_time"])),
                )
                continue
            reason_band = reason or "independent_interest"
            retained = record_party_breach_db(self.e, db, campaign_id, current, reason=reason_band,
                                               revision=revision, world_time=world_time)
            linked_job_id = str(current["duty_job_id"] or "")
            linked_duty_released = False
            if linked_job_id:
                reservation = db.execute(
                    """SELECT status FROM npc_job_reservations
                       WHERE campaign_id=? AND job_id=? AND npc_id=?""",
                    (campaign_id, linked_job_id, npc_id),
                ).fetchone()
                if reservation is not None and str(reservation["status"]) == "active":
                    # End only the exact duty accepted through this companion
                    # agreement. Other reservations and balances are untouched.
                    NpcLifeKernel(self.e)._release_job_db(
                        db, campaign_id, linked_job_id, npc_id, completed=False,
                        reason="companion_withdrew",
                    )
                    linked_duty_released = True
            db.execute(
                """UPDATE player_companion_contracts
                   SET status='dismissed',pause_reason=?,duty_job_id=NULL,duty_terms_json=NULL,
                       combat_role=NULL,combat_terms_json=NULL,ended_world_time=?,
                       last_autonomy_review_world_time=?,updated_at=?
                   WHERE campaign_id=? AND npc_id=? AND character_id=?
                     AND accepted_world_time=? AND status IN ('active','paused')""",
                (f"npc_withdrew:{reason_band}", world_time, world_time, self.e._now(),
                 campaign_id, npc_id, actor_id, str(row["accepted_world_time"])),
            )
            self.e._insert_event(
                db, campaign_id, revision, "player_companion_withdrew",
                "A companion withdrew consent from a following agreement.",
                actor_id=npc_id, target_id=actor_id,
                payload={
                    "reason_band": reason_band,
                    "duty_ended": linked_duty_released,
                    **({"retained_supplies": retained} if retained else {}),
                    "perceivable": False,
                },
                world_time_override=world_time,
                sensitivity="PRIVATE", scope_type="ENTITY",
                principal_kind="character", principal_id=actor_id,
            )
            tally["withdrew"] += 1
        return tally

    def _pause_following_db(
        self, db: sqlite3.Connection, campaign_id: str, row: Mapping[str, Any], reason: str,
        *, revision: int, when: str,
    ) -> dict[str, Any]:
        npc_id = str(row["npc_id"])
        db.execute(
            """UPDATE player_companion_contracts SET status='paused',pause_reason=?,updated_at=?
               WHERE campaign_id=? AND npc_id=? AND status='active'""",
            (reason, self.e._now(), campaign_id, npc_id),
        )
        self.e._insert_event(
            db, campaign_id, revision, "player_companion_left_behind", "A companion could not continue following.",
            actor_id=npc_id, payload={"reason": reason, "perceivable": False}, world_time_override=when,
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=str(row["character_id"]),
        )
        return {"npc_id": npc_id, "status": "paused", "reason": reason}

    def _restored_follow_state_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc_id: str,
    ) -> tuple[str, str | None]:
        actor = db.execute(
            "SELECT location,status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        npc = db.execute(
            "SELECT location,status,hp,stats_json FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone()
        if actor is None or npc is None or str(npc["location"] or "") != str(actor["location"] or ""):
            return "paused", "not_at_source"
        if str(actor["status"] or "") != "alive" or int(actor["hp"] or 0) <= 0:
            return "paused", "actor_not_capable"
        if str(npc["status"] or "") != "alive" or int(npc["hp"] or 0) <= 0:
            return "paused", "npc_not_capable"
        if self._offer(npc) is None:
            return "paused", "offer_revoked"
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            return "paused", "actor_in_combat"
        if self._in_combat_db(db, campaign_id, "npc", npc_id):
            return "paused", "npc_in_combat"
        if db.execute(
            """SELECT 1 FROM npc_job_reservations r
               JOIN npc_jobs j ON j.campaign_id=r.campaign_id AND j.id=r.job_id
               WHERE r.campaign_id=? AND r.npc_id=? AND r.status='active'
                 AND json_type(j.metadata_json,'$.employment_terms')='object'
               LIMIT 1""",
            (campaign_id, npc_id),
        ).fetchone():
            return "paused", "npc_working"
        from .justice import JusticeKernel

        if JusticeKernel(self.e).actor_restrictions_db(
            db, campaign_id, actor_kind="npc", actor_id=npc_id,
        )["in_custody"]:
            return "paused", "npc_in_custody"
        return "active", None

    def follow_actor_move_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str, source: str,
        target: str, revision: int, when: str, *, path: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Follow the committed character route without recursive movement hooks."""
        source, target = self._id(source, "source"), self._id(target, "target")
        follow_path: tuple[str, ...] | None
        try:
            if path is None:
                follow_path = (source, target)
            elif isinstance(path, (str, bytes, bytearray)) or not isinstance(path, Sequence):
                follow_path = None
            else:
                follow_path = tuple(self._id(location, "path location") for location in path)
                if (
                    len(follow_path) < 2
                    or len(follow_path) - 1 > MAX_FOLLOW_ROUTE_LEGS
                    or follow_path[0] != source
                    or follow_path[-1] != target
                ):
                    follow_path = None
        except (TypeError, ValueError):
            follow_path = None
        rows = db.execute(
            """SELECT * FROM player_companion_contracts WHERE campaign_id=? AND character_id=?
               AND status='active' ORDER BY npc_id""",
            (campaign_id, character_id),
        ).fetchall()
        outcomes: list[dict[str, Any]] = []
        for row in rows:
            npc_id = str(row["npc_id"])
            linked_job_id = str(row["duty_job_id"] or "")
            if linked_job_id and db.execute(
                """SELECT 1 FROM npc_job_reservations r
                   JOIN npc_jobs j ON j.campaign_id=r.campaign_id AND j.id=r.job_id
                   WHERE r.campaign_id=? AND r.npc_id=? AND r.status='active'
                     AND json_type(j.metadata_json,'$.employment_terms')='object'
                   LIMIT 1""",
                (campaign_id, npc_id),
            ).fetchone():
                outcomes.append(self._pause_following_db(
                    db, campaign_id, row, "companion_duty",
                    revision=revision, when=when,
                ))
                continue
            npc = db.execute(
                "SELECT id,location,status,hp,stats_json FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone()
            if npc is None or str(npc["location"] or "") != source:
                outcomes.append(self._pause_following_db(db, campaign_id, row, "not_at_source", revision=revision, when=when))
                continue
            if str(npc["status"] or "") != "alive" or int(npc["hp"] or 0) <= 0:
                outcomes.append(self._pause_following_db(db, campaign_id, row, "npc_not_capable", revision=revision, when=when))
                continue
            if self._offer(npc) is None:
                outcomes.append(self._pause_following_db(db, campaign_id, row, "offer_revoked", revision=revision, when=when))
                continue
            if self._in_combat_db(db, campaign_id, "npc", npc_id):
                outcomes.append(self._pause_following_db(db, campaign_id, row, "npc_in_combat", revision=revision, when=when))
                continue
            from .justice import JusticeKernel

            restriction = JusticeKernel(self.e).actor_restrictions_db(
                db, campaign_id, actor_kind="npc", actor_id=npc_id,
            )
            if restriction["in_custody"]:
                outcomes.append(self._pause_following_db(db, campaign_id, row, "npc_in_custody", revision=revision, when=when))
                continue
            if follow_path is None:
                outcomes.append(self._pause_following_db(
                    db, campaign_id, row, "route_unavailable", revision=revision, when=when,
                ))
                continue
            valid_route = True
            for hop_source, hop_target in zip(follow_path, follow_path[1:]):
                route = self.e._route_locations_db(
                    db, campaign_id, hop_source, hop_target,
                    actor_kind="npc", actor_id=npc_id,
                )
                if not route.get("reachable") or route.get("path") != [hop_source, hop_target]:
                    valid_route = False
                    break
            if not valid_route:
                reason = "direct_route_unavailable" if len(follow_path) == 2 else "route_unavailable"
                outcomes.append(self._pause_following_db(
                    db, campaign_id, row, reason, revision=revision, when=when,
                ))
                continue
            for _hop_source, hop_target in zip(follow_path, follow_path[1:]):
                self.e._move_actor_db(
                    db, campaign_id, "npc", npc_id, hop_target,
                    reason="followed a companion agreement", revision=revision, world_time=when,
                )
            outcomes.append({"npc_id": npc_id, "status": "followed", "from": source, "to": target})
        return outcomes


def _resolve_companions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    if actor_kind != "character" or not actor_id:
        raise PlayerCompanionError("companion action is unavailable")
    with engine._db() as db:
        PlayerCompanionKernel(engine).validate_references_db(db, campaign_id, actor_id, parameters)
    return dict(parameters)


def _quote_companions(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    return PlayerCompanionKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_companions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    return PlayerCompanionKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_companions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return PlayerCompanionKernel(engine).status_for_actor(campaign_id, actor_id)


COMPANION_PROVIDER = PublicActionProvider(
    capability_id="player.companions.interact", version="1.3.0", domain="voluntary_companions",
    mode="SIMULATED", contract_type=CompanionContract,
    reference_resolver_name="player.companions.resolve", time_quote_name="player.companions.quote",
    executor_name="player.companions.execute", context_projection_name="player.companions.project",
    reference_resolver=_resolve_companions, time_quote=_quote_companions,
    executor=_execute_companions, context_projector=_project_companions,
    discovery=DiscoveryProjection(
        description="Manage voluntary following, paid duties, authorized combat roles, negotiated sale shares, and carried supplies.",
        discovery="Recruit currently willing companions. Use duty_options for exact jobs and status.logistics_actions for local logistics terms and authorized supply transfers.",
        projection="Return owned agreements, public local options, bounded loyalty and refusal bands, tracked supplies, and known withdrawals and breaches.",
        time="Reads, dismiss, end_duty, and end_combat_role take zero minutes. Recruitment, accepting a duty or combat role, and logistics actions take five minutes.",
    ),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM"),
    priority=894, write_domains=("characters", "npcs", "owner_balances", "inventories", "events", "player_companion_contracts", "player_companion_commands", "party_logistics_terms", "party_carried_supplies", "party_logistics_breaches", "npc_jobs", "npc_job_reservations", "mechanism_execution_receipts", "world_time"),
)


__all__ = [
    "COMBAT_ROLE_AGREEMENT_MINUTES",
    "COMPANION_AUTONOMY_POLICY_VERSION",
    "COMPANION_PROVIDER",
    "DUTY_AGREEMENT_MINUTES",
    "MAX_ACTIVE_COMPANIONS",
    "PLAYER_COMPANION_VERSION",
    "RECRUIT_MINUTES",
    "CompanionContract",
    "PlayerCompanionError",
    "PlayerCompanionKernel",
]
