"""Bounded society and faction-strategy candidates for civilization scheduling.

This adapter owns no clock, receipt, treasury, territory, population, or project
state. It observes canonical owner tables and delegates mutations to Politics,
Organizations, and Economy inside the coordinator's transaction.
"""
# Operator contract violations must be ValueError so the coordinator records a
# blocked decision instead of aborting the world boundary.
# ruff: noqa: TRY004
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .organizations import OrganizationKernel
from .politics import PoliticsKernel

MAX_CANDIDATES = 16
MAX_POLICY_ITEMS = 16
MAX_MEMBERS = 32
MAX_JSON_BYTES = 32_768

_STRATEGY_PROJECT = "strategy.service_project"
_STRATEGY_PROPOSAL = "strategy.diplomatic_proposal"
_STRATEGY_PEACE = "strategy.peace_offer"
_STRATEGY_RESPONSE = "strategy.respond_proposal"
_SOCIETY_FORM = "society.form_organization"
_SOCIETY_DISSOLVE = "society.dissolve_organization"
_KINDS = {
    _STRATEGY_PROJECT,
    _STRATEGY_PROPOSAL,
    _STRATEGY_PEACE,
    _STRATEGY_RESPONSE,
    _SOCIETY_FORM,
    _SOCIETY_DISSOLVE,
}


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(parsed, datetime) or parsed.tzinfo is None:
        raise ValueError("civilization society time must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _json(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError("civilization society document exceeds its size bound")
    return encoded


def _number(
    value: Any,
    field: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1_000_000_000.0,
    positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be numeric")
    result = float(value)
    if (
        not math.isfinite(result)
        or result < minimum
        or result > maximum
        or (positive and result <= 0)
    ):
        raise ValueError(f"{field} must be finite and bounded")
    return result


class CivilizationSocietyKernel:
    """Closed candidate profiles for the civilization coordinator."""

    def __init__(self, engine) -> None:
        self.e = engine

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be an identifier")
        return self.e._clean_id(value)

    @staticmethod
    def _items(value: Any, field: str) -> list[Mapping[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list) or len(value) > MAX_POLICY_ITEMS:
            raise ValueError(f"{field} must be an array of at most 16 objects")
        if any(not isinstance(item, Mapping) for item in value):
            raise ValueError(f"{field} entries must be objects")
        return list(value)

    @staticmethod
    def _closed(
        value: Mapping[str, Any], allowed: set[str], required: set[str], field: str
    ) -> None:
        unknown = set(value) - allowed
        missing = required - set(value)
        if unknown or missing:
            raise ValueError(
                f"{field} fields do not match the closed contract"
            )

    def _scope(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
    ) -> tuple[str, str, str, Mapping[str, Any]]:
        if not isinstance(scope, Mapping) or set(scope) != {
            "id",
            "domain",
            "faction_id",
            "location_id",
            "policy",
        }:
            raise ValueError("civilization society scope fields do not match")
        scope_id = self._id(scope["id"], "scope.id")
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        location_id = self._id(scope["location_id"], "scope.location_id")
        domain = str(scope["domain"])
        if domain not in {"society", "strategy"}:
            raise ValueError("civilization society adapter received another domain")
        policy = scope["policy"]
        if not isinstance(policy, Mapping):
            raise ValueError("civilization society policy must be an object")
        self._closed(
            policy,
            {
                "allowed_kinds",
                "service_projects",
                "diplomatic_proposals",
                "proposal_responses",
                "formations",
                "dissolutions",
            },
            {"allowed_kinds"},
            "civilization society policy",
        )
        allowed = policy["allowed_kinds"]
        if (
            not isinstance(allowed, list)
            or len(allowed) > len(_KINDS)
            or any(item not in _KINDS for item in allowed)
            or len(set(allowed)) != len(allowed)
        ):
            raise ValueError("allowed_kinds contains unsupported decisions")
        if not db.execute(
            "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone():
            raise KeyError(f"unknown sponsor faction: {faction_id}")
        if not db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone():
            raise KeyError(f"unknown civilization location: {location_id}")
        return scope_id, faction_id, location_id, policy

    @staticmethod
    def _candidate_id(kind: str, material: Mapping[str, Any]) -> str:
        digest = hashlib.sha256(_json(dict(material)).encode("utf-8")).hexdigest()[:32]
        return f"{kind}:{digest}"

    @staticmethod
    def _candidate(
        candidate_id: str,
        kind: str,
        score: float,
        evidence: list[dict[str, Any]],
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        score = _number(score, "candidate score", maximum=1_000_000_000_000.0)
        candidate = {
            "id": candidate_id,
            "kind": kind,
            "score": score,
            "evidence": evidence,
            "arguments": arguments,
        }
        _json(candidate)
        return candidate

    def _requirements(
        self, raw: Any, faction_id: str, location_id: str
    ) -> list[dict[str, Any]]:
        if not isinstance(raw, list) or len(raw) > MAX_POLICY_ITEMS:
            raise ValueError("project requirements must contain at most 16 entries")
        result: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                raise ValueError("project requirement must be an object")
            self._closed(
                item,
                {"resource_kind", "resource_key", "amount"},
                {"resource_kind", "resource_key", "amount"},
                "project requirement",
            )
            kind = str(item["resource_kind"])
            if kind not in {
                "currency",
                "inventory",
                "labor",
                "manpower",
                "route_capacity",
            }:
                raise ValueError("unsupported project resource kind")
            result.append(
                {
                    "resource_kind": kind,
                    "resource_key": self._id(
                        item["resource_key"], "project resource_key"
                    ),
                    "amount": _number(
                        item["amount"], "project amount", positive=True
                    ),
                    "actor_kind": "faction",
                    "actor_id": faction_id,
                    **(
                        {"location_id": location_id}
                        if kind in {"labor", "manpower"}
                        else {}
                    ),
                }
            )
        return result

    def _service_project_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        faction_id: str,
        location_id: str,
        policy: Mapping[str, Any],
        when: datetime,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for raw in self._items(policy.get("service_projects"), "service_projects"):
            self._closed(
                raw,
                {
                    "id",
                    "service_kind",
                    "minimum_gap",
                    "project_kind",
                    "name",
                    "work_required",
                    "requirements",
                    "base_score",
                    "gap_weight",
                },
                {
                    "id",
                    "service_kind",
                    "minimum_gap",
                    "project_kind",
                    "name",
                    "work_required",
                    "requirements",
                },
                "service project policy",
            )
            policy_id = self._id(raw["id"], "service project id")
            service_kind = self._id(raw["service_kind"], "service_kind")
            project_kind = self._id(raw["project_kind"], "project_kind")
            if project_kind == "construction.v1":
                raise ValueError(
                    "physical construction belongs to the construction adapter"
                )
            if not isinstance(raw["name"], str) or not raw["name"].strip():
                raise ValueError("service project name must be non-empty")
            threshold = _number(raw["minimum_gap"], "minimum_gap")
            need = db.execute(
                """SELECT required_capacity,available_capacity,gap
                   FROM settlement_service_needs
                   WHERE campaign_id=? AND location_id=? AND service_kind=?""",
                (campaign_id, location_id, service_kind),
            ).fetchone()
            if not need or float(need["gap"]) + 1e-9 < threshold:
                continue
            if db.execute(
                """SELECT 1 FROM politics_projects
                   WHERE campaign_id=? AND owner_faction_id=? AND location_id=?
                     AND project_kind=? AND status IN ('planned','active')
                     AND json_extract(
                       CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                       '$.civilization.policy_id')=?
                   LIMIT 1""",
                (campaign_id, faction_id, location_id, project_kind, policy_id),
            ).fetchone():
                continue
            requirements = self._requirements(
                raw["requirements"], faction_id, location_id
            )
            material = {
                "scope_id": scope_id,
                "policy_id": policy_id,
                "location_id": location_id,
                "service_kind": service_kind,
                "day": when.date().isoformat(),
            }
            candidate_id = self._candidate_id(_STRATEGY_PROJECT, material)
            project_id = "civproj:" + hashlib.sha256(
                _json(material).encode("utf-8")
            ).hexdigest()[:32]
            gap = float(need["gap"])
            arguments = {
                "project_id": project_id,
                "owner_faction_id": faction_id,
                "location_id": location_id,
                "project_kind": project_kind,
                "name": raw["name"].strip()[:200],
                "work_required": _number(
                    raw["work_required"], "work_required", positive=True
                ),
                "requirements": requirements,
                "metadata": {
                    "civilization": {
                        "scope_id": scope_id,
                        "policy_id": policy_id,
                        "service_kind": service_kind,
                        "evidence_gap": gap,
                    }
                },
            }
            score = _number(raw.get("base_score", 0), "base_score")
            score += gap * _number(raw.get("gap_weight", 1), "gap_weight")
            candidates.append(
                self._candidate(
                    candidate_id,
                    _STRATEGY_PROJECT,
                    score,
                    [
                        {
                            "kind": "settlement_service_need",
                            "id": f"{location_id}:{service_kind}",
                        }
                    ],
                    arguments,
                )
            )
        return candidates

    def _diplomatic_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        faction_id: str,
        location_id: str,
        policy: Mapping[str, Any],
        when: datetime,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for raw in self._items(
            policy.get("diplomatic_proposals"), "diplomatic_proposals"
        ):
            self._closed(
                raw,
                {
                    "id",
                    "trigger_kind",
                    "proposal_type",
                    "terms",
                    "visibility",
                    "expires_days",
                    "base_score",
                    "signal_weight",
                },
                {"id", "trigger_kind", "proposal_type", "terms"},
                "diplomatic proposal policy",
            )
            policy_id = self._id(raw["id"], "diplomatic proposal id")
            trigger = str(raw["trigger_kind"])
            if trigger not in {"claim", "grievance", "war"}:
                raise ValueError("unsupported diplomatic trigger_kind")
            proposal_type = self._id(raw["proposal_type"], "proposal_type")
            if not isinstance(raw["terms"], Mapping):
                raise ValueError("diplomatic terms must be an object")
            terms = dict(raw["terms"])
            _json(terms)
            visibility = str(raw.get("visibility", "private")).lower()
            if visibility not in {"public", "private"}:
                raise ValueError("diplomatic visibility must be public or private")
            expires_days = _number(
                raw.get("expires_days", 7),
                "expires_days",
                maximum=3650,
                positive=True,
            )
            if not expires_days.is_integer():
                raise ValueError("expires_days must be an integer")
            rows: list[tuple[str, str, float]] = []
            if trigger == "claim":
                rows = [
                    (str(row["id"]), str(row["target_id"]), float(row["strength"]))
                    for row in db.execute(
                        """SELECT id,target_id,strength FROM politics_claims
                           WHERE campaign_id=? AND claimant_faction_id=?
                             AND target_kind='faction' AND status='active'
                           ORDER BY strength DESC,id LIMIT 16""",
                        (campaign_id, faction_id),
                    ).fetchall()
                ]
            elif trigger == "grievance":
                rows = [
                    (
                        str(row["id"]),
                        str(row["against_faction_id"]),
                        float(row["severity"]),
                    )
                    for row in db.execute(
                        """SELECT id,against_faction_id,severity
                           FROM politics_grievances
                           WHERE campaign_id=? AND aggrieved_faction_id=?
                             AND status='active'
                           ORDER BY severity DESC,id LIMIT 16""",
                        (campaign_id, faction_id),
                    ).fetchall()
                ]
            else:
                for row in db.execute(
                    """SELECT id,attacker_faction_id,defender_faction_id
                       FROM politics_wars
                       WHERE campaign_id=? AND status IN ('active','armistice')
                         AND (attacker_faction_id=? OR defender_faction_id=?)
                       ORDER BY id LIMIT 16""",
                    (campaign_id, faction_id, faction_id),
                ).fetchall():
                    opponent = (
                        row["defender_faction_id"]
                        if row["attacker_faction_id"] == faction_id
                        else row["attacker_faction_id"]
                    )
                    rows.append((str(row["id"]), str(opponent), 1.0))
            for source_id, recipient_id, signal in rows:
                source_key = f"{trigger}:{source_id}"
                if db.execute(
                    """SELECT 1 FROM politics_proposals
                       WHERE campaign_id=? AND proposer_faction_id=?
                         AND recipient_faction_id=? AND status='pending'
                         AND json_extract(
                           CASE WHEN json_valid(metadata_json)
                                THEN metadata_json ELSE '{}' END,
                           '$.civilization.source_key')=?
                       LIMIT 1""",
                    (campaign_id, faction_id, recipient_id, source_key),
                ).fetchone():
                    continue
                material = {
                    "scope_id": scope_id,
                    "policy_id": policy_id,
                    "source_key": source_key,
                    "recipient_id": recipient_id,
                    "day": when.date().isoformat(),
                }
                kind = _STRATEGY_PEACE if trigger == "war" else _STRATEGY_PROPOSAL
                proposal_id = "civprop:" + hashlib.sha256(
                    _json(material).encode("utf-8")
                ).hexdigest()[:32]
                arguments = {
                    "proposal_id": proposal_id,
                    "proposer_faction_id": faction_id,
                    "recipient_faction_id": recipient_id,
                    "proposal_type": proposal_type,
                    "terms": terms,
                    "expires_world_time": (
                        when + timedelta(days=int(expires_days))
                    ).isoformat(),
                    "visibility": visibility,
                    "metadata": {
                        "civilization": {
                            "scope_id": scope_id,
                            "policy_id": policy_id,
                            "source_key": source_key,
                            "location_id": location_id,
                        }
                    },
                }
                score = _number(raw.get("base_score", 0), "base_score")
                score += signal * _number(
                    raw.get("signal_weight", 1), "signal_weight"
                )
                candidates.append(
                    self._candidate(
                        self._candidate_id(kind, material),
                        kind,
                        score,
                        [{"kind": f"politics.{trigger}", "id": source_id}],
                        arguments,
                    )
                )
        return candidates

    def _formation_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        sponsor_faction_id: str,
        location_id: str,
        policy: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        from .economy import EconomyKernel

        economy = EconomyKernel(self.e)
        candidates: list[dict[str, Any]] = []
        for raw in self._items(policy.get("formations"), "formations"):
            self._closed(
                raw,
                {
                    "id",
                    "faction_id",
                    "name",
                    "kind",
                    "service_kind",
                    "minimum_gap",
                    "eligible_npc_ids",
                    "minimum_members",
                    "maximum_members",
                    "currency_key",
                    "contribution_each",
                    "roles",
                    "leader_role_id",
                    "objectives",
                    "agency_objectives",
                    "visibility",
                    "base_score",
                    "gap_weight",
                },
                {
                    "id",
                    "faction_id",
                    "name",
                    "kind",
                    "service_kind",
                    "minimum_gap",
                    "eligible_npc_ids",
                    "minimum_members",
                    "currency_key",
                    "contribution_each",
                    "roles",
                    "leader_role_id",
                },
                "organization formation policy",
            )
            policy_id = self._id(raw["id"], "formation id")
            target_faction_id = self._id(raw["faction_id"], "formation faction_id")
            if target_faction_id == sponsor_faction_id:
                raise ValueError("emergent organization requires a distinct legal identity")
            if db.execute(
                "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                (campaign_id, target_faction_id),
            ).fetchone():
                continue
            name = raw["name"]
            if not isinstance(name, str) or not name.strip():
                raise ValueError("formation name must be non-empty")
            organization_kind = self._id(raw["kind"], "formation kind")
            service_kind = self._id(raw["service_kind"], "formation service_kind")
            threshold = _number(raw["minimum_gap"], "formation minimum_gap")
            need = db.execute(
                """SELECT gap FROM settlement_service_needs
                   WHERE campaign_id=? AND location_id=? AND service_kind=?""",
                (campaign_id, location_id, service_kind),
            ).fetchone()
            if not need or float(need["gap"]) + 1e-9 < threshold:
                continue
            eligible = raw["eligible_npc_ids"]
            if (
                not isinstance(eligible, list)
                or not eligible
                or len(eligible) > 64
            ):
                raise ValueError("eligible_npc_ids must contain 1-64 explicit NPC ids")
            eligible_ids = sorted(
                {self._id(item, "eligible_npc_id") for item in eligible}
            )
            minimum = raw["minimum_members"]
            maximum = raw.get("maximum_members", MAX_MEMBERS)
            if (
                isinstance(minimum, bool)
                or not isinstance(minimum, int)
                or isinstance(maximum, bool)
                or not isinstance(maximum, int)
                or not 2 <= minimum <= maximum <= MAX_MEMBERS
            ):
                raise ValueError("formation member bounds must satisfy 2 <= min <= max <= 32")
            currency_key = self._id(raw["currency_key"], "formation currency_key")
            contribution = _number(
                raw["contribution_each"],
                "formation contribution_each",
                positive=True,
            )
            placeholders = ",".join("?" for _ in eligible_ids)
            local_rows = db.execute(
                f"""SELECT id FROM npcs
                    WHERE campaign_id=? AND id IN ({placeholders})
                      AND location=? AND status='alive' AND hp>0
                    ORDER BY id""",
                (campaign_id, *eligible_ids, location_id),
            ).fetchall()
            funded = [
                str(row["id"])
                for row in local_rows
                if economy._balance_db(
                    db, campaign_id, "npc", str(row["id"]), currency_key
                )
                + 1e-9
                >= contribution
            ][:maximum]
            if len(funded) < minimum:
                continue
            roles = raw["roles"]
            if not isinstance(roles, list):
                raise ValueError("formation roles must be an array")
            objectives = raw.get("objectives", [])
            agency_objectives = raw.get("agency_objectives", [])
            if not isinstance(objectives, list) or not isinstance(
                agency_objectives, list
            ):
                raise ValueError("formation objectives must be arrays")
            visibility = str(raw.get("visibility", "private")).lower()
            if visibility not in {"public", "private"}:
                raise ValueError("formation visibility must be public or private")
            material = {
                "scope_id": scope_id,
                "policy_id": policy_id,
                "target_faction_id": target_faction_id,
                "location_id": location_id,
                "members": funded,
                "service_kind": service_kind,
            }
            arguments = {
                "faction_id": target_faction_id,
                "sponsor_faction_id": sponsor_faction_id,
                "name": name.strip()[:200],
                "location_id": location_id,
                "kind": organization_kind,
                "member_ids": funded,
                "roles": roles,
                "leader_role_id": self._id(
                    raw["leader_role_id"], "leader_role_id"
                ),
                "objectives": objectives,
                "agency_objectives": agency_objectives,
                "currency_key": currency_key,
                "contribution_each": contribution,
                "visibility": visibility,
            }
            gap = float(need["gap"])
            score = _number(raw.get("base_score", 0), "base_score")
            score += gap * _number(raw.get("gap_weight", 1), "gap_weight")
            candidates.append(
                self._candidate(
                    self._candidate_id(_SOCIETY_FORM, material),
                    _SOCIETY_FORM,
                    score,
                    [
                        {
                            "kind": "settlement_service_need",
                            "id": f"{location_id}:{service_kind}",
                        },
                        {
                            "kind": "eligible_npc_founders",
                            "id": f"{location_id}:{len(funded)}",
                        },
                    ],
                    arguments,
                )
            )
        return candidates

    def _proposal_response_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        faction_id: str,
        policy: Mapping[str, Any],
        when: datetime,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for raw in self._items(
            policy.get("proposal_responses"), "proposal_responses"
        ):
            self._closed(
                raw,
                {
                    "id",
                    "proposal_type",
                    "proposer_faction_ids",
                    "proposal_visibility",
                    "terms",
                    "response",
                    "base_score",
                },
                {
                    "id",
                    "proposal_type",
                    "proposer_faction_ids",
                    "proposal_visibility",
                    "terms",
                    "response",
                    "base_score",
                },
                "proposal response policy",
            )
            policy_id = self._id(raw["id"], "proposal response id")
            proposal_type = self._id(
                raw["proposal_type"], "response proposal_type"
            )
            proposer_raw = raw["proposer_faction_ids"]
            if (
                not isinstance(proposer_raw, list)
                or not proposer_raw
                or len(proposer_raw) > MAX_POLICY_ITEMS
            ):
                raise ValueError(
                    "proposer_faction_ids must contain 1-16 explicit factions"
                )
            proposer_ids = sorted(
                {
                    self._id(item, "response proposer_faction_id")
                    for item in proposer_raw
                }
            )
            if len(proposer_ids) != len(proposer_raw):
                raise ValueError("proposer_faction_ids must be unique")
            for proposer_id in proposer_ids:
                if not db.execute(
                    "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                    (campaign_id, proposer_id),
                ).fetchone():
                    raise KeyError(
                        f"unknown response proposer faction: {proposer_id}"
                    )
            visibility = str(raw["proposal_visibility"]).lower()
            if visibility not in {"public", "private"}:
                raise ValueError("proposal_visibility must be public or private")
            if not isinstance(raw["terms"], Mapping):
                raise ValueError("proposal response terms must be an object")
            terms = dict(raw["terms"])
            terms_json = _json(terms)
            response = str(raw["response"]).lower()
            if response not in {"accept", "reject"}:
                raise ValueError("civilization proposal response must be accept or reject")
            base_score = _number(
                raw["base_score"], "proposal response base_score"
            )
            placeholders = ",".join("?" for _ in proposer_ids)
            rows = db.execute(
                f"""SELECT id,proposer_faction_id,terms_json
                    FROM politics_proposals
                    WHERE campaign_id=? AND recipient_faction_id=?
                      AND status='pending' AND proposal_type=? AND visibility=?
                      AND (expires_world_time IS NULL OR expires_world_time>?)
                      AND proposer_faction_id IN ({placeholders})
                    ORDER BY created_world_time,id LIMIT 16""",
                (
                    campaign_id,
                    faction_id,
                    proposal_type,
                    visibility,
                    when.isoformat(),
                    *proposer_ids,
                ),
            ).fetchall()
            for row in rows:
                stored_terms = self.e._loads(row["terms_json"] or "{}")
                if not isinstance(stored_terms, Mapping):
                    raise ValueError("stored proposal terms must be an object")
                if _json(dict(stored_terms)) != terms_json:
                    continue
                proposal_id = str(row["id"])
                material = {
                    "scope_id": scope_id,
                    "policy_id": policy_id,
                    "proposal_id": proposal_id,
                    "response": response,
                }
                arguments = {
                    "proposal_id": proposal_id,
                    "responder_faction_id": faction_id,
                    "response": response,
                    **(
                        {
                            "treaty_id": "civtreaty:"
                            + hashlib.sha256(
                                _json(material).encode("utf-8")
                            ).hexdigest()[:32]
                        }
                        if response == "accept"
                        else {}
                    ),
                }
                candidates.append(
                    self._candidate(
                        self._candidate_id(_STRATEGY_RESPONSE, material),
                        _STRATEGY_RESPONSE,
                        base_score,
                        [{"kind": "politics.pending_proposal", "id": proposal_id}],
                        arguments,
                    )
                )
        return candidates

    def _dissolution_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        sponsor_faction_id: str,
        location_id: str,
        policy: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        organizations = OrganizationKernel(self.e)
        candidates: list[dict[str, Any]] = []
        for raw in self._items(policy.get("dissolutions"), "dissolutions"):
            self._closed(
                raw,
                {"id", "organization_faction_id", "base_score"},
                {"id", "organization_faction_id", "base_score"},
                "organization dissolution policy",
            )
            policy_id = self._id(raw["id"], "organization dissolution id")
            faction_id = self._id(
                raw["organization_faction_id"],
                "dissolution organization_faction_id",
            )
            if faction_id == sponsor_faction_id:
                raise ValueError("a civilization scope cannot dissolve its sponsor")
            profile = db.execute(
                """SELECT status FROM organization_profiles
                   WHERE campaign_id=? AND faction_id=?""",
                (campaign_id, faction_id),
            ).fetchone()
            if not profile or str(profile["status"]) != "active":
                continue
            blockers = organizations.organization_dissolution_blockers_db(
                db,
                campaign_id,
                faction_id,
                sponsor_faction_id=sponsor_faction_id,
                location_id=location_id,
            )
            if blockers:
                continue
            material = {
                "scope_id": scope_id,
                "policy_id": policy_id,
                "organization_faction_id": faction_id,
                "sponsor_faction_id": sponsor_faction_id,
                "location_id": location_id,
            }
            candidates.append(
                self._candidate(
                    self._candidate_id(_SOCIETY_DISSOLVE, material),
                    _SOCIETY_DISSOLVE,
                    _number(raw["base_score"], "dissolution base_score"),
                    [
                        {
                            "kind": "organization.no_living_active_members",
                            "id": faction_id,
                        }
                    ],
                    {
                        "faction_id": faction_id,
                        "sponsor_faction_id": sponsor_faction_id,
                        "location_id": location_id,
                    },
                )
            )
        return candidates

    def propose_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        when: datetime | str,
    ) -> list[dict[str, Any]]:
        """Return at most sixteen deterministic, currently evidenced candidates."""
        when = _utc(when)
        scope_id, faction_id, location_id, policy = self._scope(
            db, campaign_id, scope
        )
        allowed = set(policy["allowed_kinds"])
        candidates: list[dict[str, Any]] = []
        if scope["domain"] == "strategy":
            if _STRATEGY_PROJECT in allowed:
                candidates.extend(
                    self._service_project_candidates(
                        db,
                        campaign_id,
                        scope_id,
                        faction_id,
                        location_id,
                        policy,
                        when,
                    )
                )
            if allowed & {_STRATEGY_PROPOSAL, _STRATEGY_PEACE}:
                candidates.extend(
                    item
                    for item in self._diplomatic_candidates(
                        db,
                        campaign_id,
                        scope_id,
                        faction_id,
                        location_id,
                        policy,
                        when,
                    )
                    if item["kind"] in allowed
                )
            if _STRATEGY_RESPONSE in allowed:
                candidates.extend(
                    self._proposal_response_candidates(
                        db,
                        campaign_id,
                        scope_id,
                        faction_id,
                        policy,
                        when,
                    )
                )
        else:
            if _SOCIETY_FORM in allowed:
                candidates.extend(
                    self._formation_candidates(
                        db,
                        campaign_id,
                        scope_id,
                        faction_id,
                        location_id,
                        policy,
                    )
                )
            if _SOCIETY_DISSOLVE in allowed:
                candidates.extend(
                    self._dissolution_candidates(
                        db,
                        campaign_id,
                        scope_id,
                        faction_id,
                        location_id,
                        policy,
                    )
                )
        candidates.sort(key=lambda item: (-float(item["score"]), item["kind"], item["id"]))
        return candidates[:MAX_CANDIDATES]

    def execute_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        candidate: Mapping[str, Any],
        *,
        revision: int,
        when: datetime | str,
        decision_key: str,
        emit=None,
    ) -> dict[str, Any]:
        """Revalidate and execute one coordinator-elected closed candidate."""
        when = _utc(when)
        decision_key = self._id(decision_key, "decision_key")
        if not isinstance(candidate, Mapping):
            raise ValueError("civilization candidate must be an object")
        proposed = self.propose_db(db, campaign_id, scope, when)
        candidate_id = str(candidate.get("id") or "")
        canonical = next(
            (item for item in proposed if item["id"] == candidate_id), None
        )
        if canonical is None:
            raise ValueError("civilization candidate is no longer eligible")
        if _json(dict(candidate)) != _json(canonical):
            raise ValueError("civilization candidate changed after proposal")
        kind = str(canonical["kind"])
        arguments = dict(canonical["arguments"])
        faction_id = self._id(scope["faction_id"], "scope.faction_id")

        if kind == _STRATEGY_PROJECT:
            politics = PoliticsKernel(self.e)
            create = politics.dispatch_db(
                db,
                "create_project",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:create",
                    **arguments,
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            started = politics.dispatch_db(
                db,
                "start_project",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:start",
                    "project_id": arguments["project_id"],
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            return {
                "status": "started",
                "kind": kind,
                "candidate_id": canonical["id"],
                "create": create,
                "project": started,
            }

        if kind in {_STRATEGY_PROPOSAL, _STRATEGY_PEACE}:
            proposal = PoliticsKernel(self.e).dispatch_db(
                db,
                "create_proposal",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:propose",
                    **arguments,
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            return {
                "status": "proposed",
                "kind": kind,
                "candidate_id": canonical["id"],
                "proposal": proposal,
            }

        if kind == _STRATEGY_RESPONSE:
            response = PoliticsKernel(self.e).dispatch_db(
                db,
                "respond_proposal",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:respond",
                    **arguments,
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            return {
                "status": "settled",
                "kind": kind,
                "candidate_id": canonical["id"],
                "response": response,
            }

        if kind == _SOCIETY_FORM:
            formed = OrganizationKernel(self.e).form_faction_organization_db(
                db,
                campaign_id,
                revision=revision,
                world_time=when.isoformat(),
                **arguments,
            )
            if emit is not None:
                visibility = str(arguments["visibility"])
                event_options = (
                    {
                        "sensitivity": "PUBLIC",
                        "scope_type": "WORLD",
                    }
                    if visibility == "public"
                    else {
                        "sensitivity": "PRIVATE",
                        "scope_type": "ENTITY",
                        "principal_kind": "faction",
                        "principal_id": arguments["faction_id"],
                    }
                )
                emit(
                    "civilization_organization_formed",
                    f"{arguments['name']} formed",
                    {
                        "faction_id": arguments["faction_id"],
                        "sponsor_faction_id": faction_id,
                        "location_id": arguments["location_id"],
                        "kind": arguments["kind"],
                        "founder_count": len(arguments["member_ids"]),
                    },
                    arguments["location_id"],
                    when,
                    **event_options,
                )
            return {
                "status": "formed",
                "kind": kind,
                "candidate_id": canonical["id"],
                "organization": formed,
            }
        if kind == _SOCIETY_DISSOLVE:
            dissolved = OrganizationKernel(
                self.e
            ).dissolve_formed_organization_db(
                db,
                campaign_id,
                revision=revision,
                world_time=when.isoformat(),
                **arguments,
            )
            return {
                "status": "completed",
                "kind": kind,
                "candidate_id": canonical["id"],
                "organization": dissolved,
            }
        raise ValueError("unsupported civilization society candidate")
