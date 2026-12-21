"""Owner-backed polity identity and bounded strategic civilization candidates.

This adapter owns no faction, territory, resource, force, war, or raid ledger.
It recognizes a polity only as an Organization profile over an existing faction
with effective Politics control, then delegates strategic mutations to Politics.
The one aggregate raid model is versioned, deterministic, and derives losses
only from canonical force state; Politics remains the loss/control authority.
Peace settlement remains outside this adapter because bilateral consent cannot
be inferred from one polity's policy document.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .organizations import OrganizationKernel
from .politics import PoliticsKernel
from .warfare_logistics import LOGISTICS_KEY, SUPPORT_KINDS, WarfareLogisticsKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


POLITY_CONTRACT = "WE-CIV-POLITY-1.0"
AGGREGATE_BATTLE_MODEL = "WE-AGGREGATE-BATTLE-1.0"
AGGREGATE_BATTLE_LOSS_FRACTION = 0.2
MAX_POLICY_ITEMS = 16
MAX_CANDIDATES = 16
MAX_DOCUMENT_BYTES = 16_384

_FOUND = "polity.found"
_MOBILIZE = "polity.force.mobilize"
_DEPLOY = "polity.force.deploy"
_DECLARE_WAR = "polity.war.declare"
_PLAN_RAID = "polity.raid.plan"
_RESOLVE_RAID = "polity.raid.resolve"
_OCCUPY = "polity.territory.occupy"
_PLAN_SIEGE = "polity.siege.plan"
_DEFEND = "polity.raid.defend"
_GARRISON = "polity.territory.garrison"
_KINDS = frozenset({
    _FOUND, _MOBILIZE, _DEPLOY, _DECLARE_WAR, _PLAN_RAID,
    _RESOLVE_RAID, _OCCUPY, _PLAN_SIEGE, _DEFEND, _GARRISON,
}) | SUPPORT_KINDS
_COMMAND_MODES = frozenset({"autonomous", "player"})


def _utc(value: datetime | str) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError("civilization polity time must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _json(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError("civilization polity document exceeds its size bound")
    return encoded


def _number(value: Any, field: str, *, positive: bool = False,
            maximum: float = 1_000_000_000.0) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(result) or result < 0 or result > maximum:
        raise ValueError(f"{field} must be finite, non-negative, and bounded")
    if positive and result <= 0:
        raise ValueError(f"{field} must be positive")
    return result


class CivilizationPolityKernel:
    """Pure candidate selection plus owner-delegated polity execution."""

    def __init__(self, engine: WorldEngine):
        self.e = engine

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be an identifier")
        return self.e._clean_id(value)

    @staticmethod
    def _closed(value: Mapping[str, Any], allowed: set[str],
                required: set[str], field: str) -> None:
        if set(value) - allowed or required - set(value):
            raise ValueError(f"{field} fields do not match the closed contract")

    @staticmethod
    def _items(value: Any, field: str) -> list[Mapping[str, Any]]:
        if (value is not None and
                (not isinstance(value, list) or len(value) > MAX_POLICY_ITEMS or
                 any(not isinstance(item, Mapping) for item in value))):
            raise ValueError(f"{field} must be an array of at most 16 objects")
        return [] if value is None else list(value)

    def _scope(self, db: sqlite3.Connection, campaign_id: str,
               scope: Mapping[str, Any]
               ) -> tuple[str, str, str, Mapping[str, Any], str]:
        if not isinstance(scope, Mapping) or set(scope) != {
            "id", "domain", "faction_id", "location_id", "policy"
        }:
            raise ValueError("civilization polity scope fields do not match")
        if scope["domain"] != "strategy":
            raise ValueError("civilization polity adapter requires strategy domain")
        scope_id = self._id(scope["id"], "scope.id")
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        location_id = self._id(scope["location_id"], "scope.location_id")
        policy = scope["policy"]
        if not isinstance(policy, Mapping):
            raise TypeError("civilization polity policy must be an object")
        self._closed(policy, {
            "allowed_kinds", "command_mode", "founding", "mobilizations", "deployments",
            "war_declarations", "raids", "raid_resolutions", "occupations",
            "sieges", "defenses", "garrisons",
        }, {"allowed_kinds"}, "civilization polity policy")
        command_mode = policy.get("command_mode", "autonomous")
        if command_mode not in _COMMAND_MODES:
            raise ValueError("civilization polity command_mode is unsupported")
        allowed = policy["allowed_kinds"]
        if (not isinstance(allowed, list) or len(allowed) > len(_KINDS) or
                any(item not in _KINDS for item in allowed) or
                len(set(allowed)) != len(allowed)):
            raise ValueError("allowed_kinds contains unsupported polity decisions")
        if not db.execute("SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                          (campaign_id, faction_id)).fetchone():
            raise KeyError(f"unknown polity faction: {faction_id}")
        if not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                          (campaign_id, location_id)).fetchone():
            raise KeyError(f"unknown polity location: {location_id}")
        self._control_db(db, campaign_id, faction_id, location_id)
        _json(dict(policy))
        return scope_id, faction_id, location_id, policy, str(command_mode)

    @staticmethod
    def _control_db(db: sqlite3.Connection, campaign_id: str,
                    faction_id: str, location_id: str) -> sqlite3.Row:
        control = db.execute(
            """SELECT controller_faction_id,control,occupation_state
               FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, location_id)).fetchone()
        if (not control or str(control["controller_faction_id"]) != faction_id or
                str(control["occupation_state"]) != "controlled" or
                float(control["control"]) <= 0):
            raise PermissionError("polity scope lacks uncontested local control")
        return control

    def _active_polity_db(self, db: sqlite3.Connection, campaign_id: str,
                          faction_id: str) -> sqlite3.Row | None:
        profile = db.execute(
            """SELECT * FROM organization_profiles
               WHERE campaign_id=? AND faction_id=? AND kind='polity'
                 AND status='active'""", (campaign_id, faction_id)).fetchone()
        if profile is None:
            return None
        state = self.e._loads(profile["state_json"] or "{}")
        polity = state.get("civilization_polity") if isinstance(state, Mapping) else None
        if not isinstance(polity, Mapping) or polity.get("contract") != POLITY_CONTRACT:
            return None
        try:
            recorded_role = polity.get("government_role_id")
            government_role_id = (
                self._id(recorded_role, "polity.government_role_id")
                if recorded_role is not None
                else None
            )
        except (TypeError, ValueError):
            return None
        government = db.execute(
            """SELECT 1 FROM organization_roles AS r
               JOIN organization_memberships AS m
                 ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
                AND m.actor_kind=r.holder_kind AND m.actor_id=r.holder_id
               JOIN factions AS f
                 ON f.campaign_id=r.campaign_id AND f.id=r.faction_id
                AND f.leader_id=r.holder_id
               WHERE r.campaign_id=? AND r.faction_id=?
                 AND (? IS NULL OR r.id=?)
                 AND r.holder_kind IN ('npc','character')
                 AND json_valid(r.state_json)
                 AND json_extract(r.state_json,'$.government')=1
                 AND m.status='active'
                 AND (
                   (r.holder_kind='npc' AND EXISTS (
                     SELECT 1 FROM npcs AS n
                     WHERE n.campaign_id=r.campaign_id AND n.id=r.holder_id
                       AND n.status='alive' AND n.hp>0
                   ))
                   OR
                   (r.holder_kind='character' AND EXISTS (
                     SELECT 1 FROM characters AS c
                     WHERE c.campaign_id=r.campaign_id AND c.id=r.holder_id
                       AND c.status='alive' AND c.hp>0
                   ))
                 )
               LIMIT 1""",
            (campaign_id, faction_id, government_role_id, government_role_id),
        ).fetchone()
        return profile if government else None

    @staticmethod
    def _candidate_id(kind: str, material: Mapping[str, Any]) -> str:
        digest = hashlib.sha256(_json(dict(material)).encode("utf-8")).hexdigest()[:32]
        return f"{kind}:{digest}"

    @classmethod
    def _candidate(cls, kind: str, material: Mapping[str, Any], score: Any,
                   evidence: list[dict[str, Any]], arguments: dict[str, Any]) -> dict[str, Any]:
        result = {"id": cls._candidate_id(kind, material), "kind": kind,
                  "score": _number(score, "candidate score"),
                  "evidence": evidence, "arguments": arguments}
        _json(result)
        return result

    def _founding_candidate(self, db: sqlite3.Connection, campaign_id: str,
                            scope_id: str, faction_id: str, location_id: str,
                            raw: Any) -> dict[str, Any] | None:
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            raise TypeError("polity founding must be an object")
        fields = {"id", "base_score", "currency_key", "minimum_treasury",
                  "constituent_ids", "leader_id", "government_role_id",
                  "government_role_title", "objectives", "visibility"}
        self._closed(raw, fields, fields, "polity founding")
        policy_id = self._id(raw["id"], "founding.id")
        currency_key = self._id(raw["currency_key"], "founding.currency_key")
        minimum_treasury = _number(raw["minimum_treasury"],
                                   "founding.minimum_treasury", positive=True)
        constituents = raw["constituent_ids"]
        if not isinstance(constituents, list) or not 2 <= len(constituents) <= 32:
            raise ValueError("founding requires 2-32 constituent_ids")
        constituent_ids = sorted({self._id(item, "founding.constituent_id")
                                  for item in constituents})
        if len(constituent_ids) != len(constituents):
            raise ValueError("founding constituent_ids must be unique")
        leader_id = self._id(raw["leader_id"], "founding.leader_id")
        role_id = self._id(raw["government_role_id"], "founding.government_role_id")
        if leader_id not in constituent_ids:
            raise ValueError("founding leader must be a constituent")
        faction = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if not faction or str(faction["leader_id"] or "") != leader_id:
            return None
        title = raw["government_role_title"]
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError("government role title must be bounded non-empty text")
        objectives = raw["objectives"]
        if (not isinstance(objectives, list) or not 1 <= len(objectives) <= 32 or
                any(not isinstance(item, str) or not item.strip() or len(item) > 300
                    for item in objectives)):
            raise ValueError("polity objectives must contain 1-32 bounded strings")
        visibility = str(raw["visibility"])
        if visibility not in {"public", "private"}:
            raise ValueError("polity visibility must be public or private")
        if db.execute("SELECT 1 FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
                      (campaign_id, faction_id)).fetchone():
            return None
        placeholders = ",".join("?" for _ in constituent_ids)
        rows = db.execute(
            f"""SELECT id,status,hp,location,faction_id FROM npcs
                WHERE campaign_id=? AND id IN ({placeholders}) ORDER BY id""",
            (campaign_id, *constituent_ids)).fetchall()
        if [str(row["id"]) for row in rows] != constituent_ids or any(
            str(row["status"]) != "alive" or int(row["hp"]) <= 0 or
            str(row["location"]) != location_id or
            str(row["faction_id"]) != faction_id for row in rows
        ):
            return None
        available = PoliticsKernel(self.e).available_resource_db(
            db, campaign_id, "currency", currency_key, "faction", faction_id)
        if available + 1e-9 < minimum_treasury:
            return None
        arguments = {"policy_id": policy_id, "currency_key": currency_key,
                     "minimum_treasury": minimum_treasury,
                     "constituent_ids": constituent_ids, "leader_id": leader_id,
                     "government_role_id": role_id,
                     "government_role_title": title.strip(),
                     "objectives": [item.strip() for item in objectives],
                     "visibility": visibility}
        material = {"scope_id": scope_id, "faction_id": faction_id,
                    "location_id": location_id, **arguments}
        return self._candidate(_FOUND, material, raw["base_score"], [
            {"kind": "politics.territorial_control", "id": location_id},
            {"kind": "economy.faction_treasury", "id": currency_key},
            {"kind": "organization.constituents", "id": policy_id},
        ], arguments)

    def _mobilization_candidates(self, db, campaign_id, scope_id, faction_id,
                                   location_id, raw_items) -> list[dict[str, Any]]:
        politics = PoliticsKernel(self.e)
        output = []
        fields = {"id", "base_score", "force_id", "name", "source_cohort_id",
                  "manpower", "force_type", "readiness", "morale", "currency_key",
                  "currency_cost", "supply_item_id", "supply_qty"}
        for raw in self._items(raw_items, "mobilizations"):
            self._closed(raw, fields | {"logistics"}, fields, "polity mobilization")
            policy_id = self._id(raw["id"], "mobilization.id")
            force_id = self._id(raw["force_id"], "mobilization.force_id")
            cohort_id = self._id(raw["source_cohort_id"], "mobilization.source_cohort_id")
            currency_key = self._id(raw["currency_key"], "mobilization.currency_key")
            supply_item = self._id(raw["supply_item_id"], "mobilization.supply_item_id")
            manpower = _number(raw["manpower"], "mobilization.manpower", positive=True)
            currency_cost = _number(raw["currency_cost"], "mobilization.currency_cost")
            supply_qty = _number(raw["supply_qty"], "mobilization.supply_qty")
            readiness = _number(raw["readiness"], "mobilization.readiness", maximum=1.0)
            morale = _number(raw["morale"], "mobilization.morale", maximum=1.0)
            name = raw["name"]
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                raise ValueError("mobilization name must be bounded non-empty text")
            if db.execute("SELECT 1 FROM politics_forces WHERE campaign_id=? AND id=?",
                          (campaign_id, force_id)).fetchone():
                continue
            cohort = db.execute(
                """SELECT faction_id FROM population_cohorts
                   WHERE campaign_id=? AND id=? AND location_id=?""",
                (campaign_id, cohort_id, location_id)).fetchone()
            if not cohort or str(cohort["faction_id"]) != faction_id:
                continue
            requirements = (
                ("manpower", cohort_id, manpower, location_id),
                ("currency", currency_key, currency_cost, None),
                ("inventory", supply_item, supply_qty, None),
            )
            if any(amount > 0 and politics.available_resource_db(
                db, campaign_id, kind, key, "faction", faction_id,
                location_id=resource_location) + 1e-9 < amount
                for kind, key, amount, resource_location in requirements):
                continue
            arguments = {
                "force_id": force_id, "faction_id": faction_id,
                "name": name.strip(), "location_id": location_id,
                "source_cohort_id": cohort_id, "manpower": manpower,
                "force_type": self._id(raw["force_type"], "mobilization.force_type"),
                "readiness": readiness, "morale": morale,
                "currency_key": currency_key, "currency_cost": currency_cost,
                "supply_item_id": supply_item, "supply_qty": supply_qty,
            }
            if "logistics" in raw:
                terms = WarfareLogisticsKernel(self.e).profile_db(
                    db, campaign_id, raw["logistics"], supply_item, supply_qty,
                )
                arguments["metadata"] = {LOGISTICS_KEY: {"terms": terms, "equipped": False}}
            output.append(self._candidate(_MOBILIZE,
                {"scope_id": scope_id, "policy_id": policy_id, **arguments},
                raw["base_score"], [
                    {"kind": "population.owned_cohort", "id": cohort_id},
                    {"kind": "politics.territorial_control", "id": location_id},
                    {"kind": "economy.faction_resources", "id": policy_id},
                ], arguments))
        return output

    @staticmethod
    def _valid_casus_belli(db, campaign_id, faction_id, defender_id,
                           kind, identifier) -> bool:
        if kind == "claim":
            row = db.execute(
                """SELECT 1 FROM politics_claims WHERE campaign_id=? AND id=?
                   AND claimant_faction_id=? AND status='active'""",
                (campaign_id, identifier, faction_id)).fetchone()
        elif kind == "grievance":
            row = db.execute(
                """SELECT 1 FROM politics_grievances WHERE campaign_id=? AND id=?
                   AND aggrieved_faction_id=? AND against_faction_id=? AND status='active'""",
                (campaign_id, identifier, faction_id, defender_id)).fetchone()
        elif kind == "treaty_violation":
            row = db.execute(
                """SELECT 1 FROM politics_treaty_violations WHERE campaign_id=? AND id=?
                   AND harmed_faction_id=? AND violator_faction_id=?""",
                (campaign_id, identifier, faction_id, defender_id)).fetchone()
        else:
            raise ValueError("war declaration has unsupported casus_belli_kind")
        return bool(row)

    def _war_candidates(self, db, campaign_id, scope_id, faction_id,
                        raw_items) -> list[dict[str, Any]]:
        politics = PoliticsKernel(self.e)
        output = []
        fields = {"id", "base_score", "war_id", "defender_faction_id",
                  "casus_belli_kind", "casus_belli_id", "goals", "force_id",
                  "minimum_force_manpower", "currency_key", "minimum_treasury"}
        for raw in self._items(raw_items, "war_declarations"):
            self._closed(raw, fields, fields, "polity war declaration")
            policy_id = self._id(raw["id"], "war.id")
            war_id = self._id(raw["war_id"], "war.war_id")
            defender = self._id(raw["defender_faction_id"], "war.defender_faction_id")
            cb_kind = str(raw["casus_belli_kind"])
            cb_id = self._id(raw["casus_belli_id"], "war.casus_belli_id")
            force_id = self._id(raw["force_id"], "war.force_id")
            minimum_force = _number(raw["minimum_force_manpower"],
                                    "war.minimum_force_manpower", positive=True)
            currency_key = self._id(raw["currency_key"], "war.currency_key")
            minimum_treasury = _number(raw["minimum_treasury"],
                                       "war.minimum_treasury", positive=True)
            goals = raw["goals"]
            if not isinstance(goals, list) or not 1 <= len(goals) <= 32:
                raise ValueError("war goals must contain 1-32 entries")
            _json(goals)
            if defender == faction_id or db.execute(
                "SELECT 1 FROM politics_wars WHERE campaign_id=? AND id=?",
                (campaign_id, war_id)).fetchone():
                continue
            force = db.execute(
                """SELECT faction_id,status,manpower FROM politics_forces
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, force_id)).fetchone()
            if (not force or str(force["faction_id"]) != faction_id or
                    str(force["status"]) not in {"mobilized", "deployed"} or
                    float(force["manpower"]) + 1e-9 < minimum_force or
                    not self._valid_casus_belli(
                        db, campaign_id, faction_id, defender, cb_kind, cb_id) or
                    politics.available_resource_db(
                        db, campaign_id, "currency", currency_key,
                        "faction", faction_id) + 1e-9 < minimum_treasury):
                continue
            if db.execute(
                """SELECT 1 FROM politics_wars WHERE campaign_id=?
                   AND status IN ('active','armistice')
                   AND ((attacker_faction_id=? AND defender_faction_id=?)
                     OR (attacker_faction_id=? AND defender_faction_id=?))""",
                (campaign_id, faction_id, defender, defender, faction_id)).fetchone():
                continue
            arguments = {"war_id": war_id, "attacker_faction_id": faction_id,
                         "defender_faction_id": defender,
                         "casus_belli_kind": cb_kind, "casus_belli_id": cb_id,
                         "goals": goals}
            output.append(self._candidate(_DECLARE_WAR, {
                "scope_id": scope_id, "policy_id": policy_id,
                "force_id": force_id, "minimum_force_manpower": minimum_force,
                "currency_key": currency_key, "minimum_treasury": minimum_treasury,
                **arguments,
            }, raw["base_score"], [
                {"kind": "politics.owned_force", "id": force_id},
                {"kind": f"politics.{cb_kind}", "id": cb_id},
                {"kind": "economy.faction_treasury", "id": currency_key},
            ], arguments))
        return output

    def _raid_candidates(self, db, campaign_id, scope_id, faction_id,
                         location_id, raw_items, *, siege=False) -> list[dict[str, Any]]:
        politics = PoliticsKernel(self.e)
        output = []
        fields = {"id", "base_score", "raid_id", "target_faction_id", "force_id",
                  "target_location_id", "route_id", "supply_item_id", "supply_qty"}
        for raw in self._items(raw_items, "raids"):
            required = fields | {"siege_hours"} if siege else fields
            self._closed(raw, required | {"supply_disruption"}, required, "polity raid or siege")
            policy_id = self._id(raw["id"], "raid.id")
            raid_id = self._id(raw["raid_id"], "raid.raid_id")
            target_faction = self._id(raw["target_faction_id"], "raid.target_faction_id")
            force_id = self._id(raw["force_id"], "raid.force_id")
            target_location = self._id(raw["target_location_id"], "raid.target_location_id")
            route_id = self._id(raw["route_id"], "raid.route_id")
            supply_item = self._id(raw["supply_item_id"], "raid.supply_item_id")
            supply_qty = _number(raw["supply_qty"], "raid.supply_qty", positive=True)
            disruption = _number(raw.get("supply_disruption", 0), "raid.supply_disruption")
            siege_hours = _number(raw["siege_hours"], "siege.siege_hours", maximum=720) if siege else 0
            if siege and siege_hours < 24:
                raise ValueError("sieges require at least one day after deployment arrives")
            if db.execute("SELECT 1 FROM politics_raids WHERE campaign_id=? AND id=?",
                          (campaign_id, raid_id)).fetchone():
                continue
            force = db.execute(
                """SELECT faction_id,location_id,status,manpower,metadata_json FROM politics_forces
                   WHERE campaign_id=? AND id=?""", (campaign_id, force_id)).fetchone()
            target_control = db.execute(
                """SELECT controller_faction_id,control,occupation_state
                   FROM politics_territorial_control WHERE campaign_id=? AND location_id=?""",
                (campaign_id, target_location)).fetchone()
            active_war = db.execute(
                """SELECT id FROM politics_wars WHERE campaign_id=? AND status='active'
                   AND ((attacker_faction_id=? AND defender_faction_id=?)
                     OR (attacker_faction_id=? AND defender_faction_id=?))""",
                (campaign_id, faction_id, target_faction,
                 target_faction, faction_id)).fetchone()
            route = db.execute(
                """SELECT 1 FROM economy_routes WHERE campaign_id=? AND id=? AND active=1
                   AND ((from_location_id=? AND to_location_id=?)
                     OR (from_location_id=? AND to_location_id=?))""",
                (campaign_id, route_id, location_id, target_location,
                 target_location, location_id)).fetchone()
            if (not force or str(force["faction_id"]) != faction_id or
                    str(force["location_id"]) != location_id or
                    str(force["status"]) not in {"mobilized", "deployed"} or
                    (siege and WarfareLogisticsKernel(self.e).force_state(force)[1] is None) or
                    not active_war or not route or not target_control or
                    str(target_control["controller_faction_id"]) != target_faction or
                    str(target_control["occupation_state"]) == "contested" or
                    float(target_control["control"]) <= 0 or
                    politics.available_resource_db(
                        db, campaign_id, "route_capacity", route_id,
                        "faction", faction_id) + 1e-9 < max(1.0, float(force["manpower"])) or
                    politics.available_resource_db(
                        db, campaign_id, "inventory", supply_item,
                        "faction", faction_id) + 1e-9 < supply_qty):
                continue
            arguments = {"raid_id": raid_id, "attacker_faction_id": faction_id,
                         "target_faction_id": target_faction, "force_id": force_id,
                         "target_location_id": target_location, "route_id": route_id,
                         "supply_item_id": supply_item, "supply_qty": supply_qty,
                         "metadata": {"civilization_polity": {
                             "active_war_id": str(active_war["id"]),
                             **({"siege_hours": siege_hours} if siege else {}),
                             **({"supply_disruption": disruption} if disruption else {}),
                         }}}
            output.append(self._candidate(_PLAN_SIEGE if siege else _PLAN_RAID,
                {"scope_id": scope_id, "policy_id": policy_id, **arguments},
                raw["base_score"], [
                    {"kind": "politics.active_war", "id": str(active_war["id"])},
                    {"kind": "politics.owned_force", "id": force_id},
                    {"kind": "politics.target_control", "id": target_location},
                    {"kind": "economy.active_route", "id": route_id},
                ], arguments))
        return output

    def _deployment_candidates(self, db, campaign_id, scope_id, faction_id,
                                location_id, raw_items) -> list[dict[str, Any]]:
        politics = PoliticsKernel(self.e)
        output = []
        fields = {"id", "base_score", "force_id", "destination_location_id",
                  "route_id", "supply_cost"}
        for raw in self._items(raw_items, "deployments"):
            self._closed(raw, fields, fields, "polity deployment")
            policy_id = self._id(raw["id"], "deployment.id")
            force_id = self._id(raw["force_id"], "deployment.force_id")
            destination = self._id(raw["destination_location_id"], "deployment.destination")
            route_id = self._id(raw["route_id"], "deployment.route_id")
            supply_cost = _number(raw["supply_cost"], "deployment.supply_cost")
            force = db.execute(
                """SELECT faction_id,location_id,status,manpower,supply_remaining
                   FROM politics_forces WHERE campaign_id=? AND id=?""",
                (campaign_id, force_id)).fetchone()
            if (not force or str(force["faction_id"]) != faction_id or
                    str(force["location_id"]) != location_id or
                    str(force["status"]) not in {"mobilized", "deployed"} or
                    float(force["supply_remaining"]) + 1e-9 < supply_cost):
                continue
            route = db.execute(
                """SELECT 1 FROM economy_routes WHERE campaign_id=? AND id=? AND active=1
                   AND ((from_location_id=? AND to_location_id=?)
                     OR (from_location_id=? AND to_location_id=?))""",
                (campaign_id, route_id, location_id, destination,
                 destination, location_id)).fetchone()
            if not route or politics.available_resource_db(
                db, campaign_id, "route_capacity", route_id, "faction", faction_id
            ) + 1e-9 < max(1.0, float(force["manpower"])):
                continue
            arguments = {"force_id": force_id,
                         "destination_location_id": destination,
                         "route_id": route_id, "supply_cost": supply_cost}
            output.append(self._candidate(_DEPLOY,
                {"scope_id": scope_id, "policy_id": policy_id, **arguments},
                raw["base_score"], [
                    {"kind": "politics.owned_force", "id": force_id},
                    {"kind": "economy.active_route", "id": route_id},
                ], arguments))
        return output

    @staticmethod
    def _aggregate_battle(attacker: Mapping[str, Any],
                          defender: Mapping[str, Any]) -> dict[str, Any]:
        """Resolve bounded simultaneous attrition from canonical force state.

        Model 1.0 assumes each force exposes at most the smaller force's size,
        total losses are 20% of that engaged size, and opposing effective power
        (manpower x readiness x morale) apportions those losses. It deliberately
        models no terrain, weapons, pursuit, capture, or tactical randomness.
        """
        attacker_manpower = float(attacker["manpower"])
        defender_manpower = float(defender["manpower"])
        attacker_power = (
            attacker_manpower
            * float(attacker["readiness"])
            * float(attacker["morale"])
        )
        defender_power = (
            defender_manpower
            * float(defender["readiness"])
            * float(defender["morale"])
        )
        total_power = attacker_power + defender_power
        exposure = min(attacker_manpower, defender_manpower)
        total_losses = exposure * AGGREGATE_BATTLE_LOSS_FRACTION
        if total_power <= 1e-12:
            attacker_losses = defender_losses = 0.0
        else:
            attacker_losses = min(
                attacker_manpower,
                total_losses * defender_power / total_power,
            )
            defender_losses = min(
                defender_manpower,
                total_losses * attacker_power / total_power,
            )
        return {
            "model": AGGREGATE_BATTLE_MODEL,
            "assumptions": {
                "simultaneous_attrition": True,
                "engaged_manpower": "smaller_force",
                "total_loss_fraction": AGGREGATE_BATTLE_LOSS_FRACTION,
                "power": "manpower_x_readiness_x_morale",
                "terrain_weapons_capture": "not_modeled",
            },
            "attacker_strength": round(attacker_power, 6),
            "defender_strength": round(defender_power, 6),
            "success": attacker_power > defender_power,
            "attacker_losses": round(attacker_losses, 6),
            "defender_losses": round(defender_losses, 6),
        }

    def _raid_resolution_candidates(
        self, db, campaign_id, scope_id, faction_id, when, raw_items, *, defending=False,
    ) -> list[dict[str, Any]]:
        output = []
        fields = {"id", "base_score", "raid_id", "defender_force_id",
                  "resolution_model"}
        for raw in self._items(raw_items, "raid_resolutions"):
            self._closed(raw, fields, fields, "polity raid resolution")
            policy_id = self._id(raw["id"], "raid resolution.id")
            raid_id = self._id(raw["raid_id"], "raid resolution.raid_id")
            defender_force_id = self._id(
                raw["defender_force_id"], "raid resolution.defender_force_id"
            )
            if raw["resolution_model"] != AGGREGATE_BATTLE_MODEL:
                raise ValueError("unsupported aggregate battle resolution_model")
            raid = db.execute(
                """SELECT * FROM politics_raids
                   WHERE campaign_id=? AND id=? AND status='planned'""",
                (campaign_id, raid_id),
            ).fetchone()
            command_side = "target_faction_id" if defending else "attacker_faction_id"
            if not raid or str(raid[command_side]) != faction_id:
                continue
            attacker_faction = str(raid["attacker_faction_id"])
            metadata = self.e._loads(raid["metadata_json"] or "{}")
            polity_metadata = (
                metadata.get("civilization_polity")
                if isinstance(metadata, Mapping) else None
            )
            war_id = (
                str(polity_metadata.get("active_war_id") or "")
                if isinstance(polity_metadata, Mapping) else ""
            )
            war = db.execute(
                """SELECT 1 FROM politics_wars WHERE campaign_id=? AND id=?
                   AND status='active'
                   AND ((attacker_faction_id=? AND defender_faction_id=?)
                     OR (attacker_faction_id=? AND defender_faction_id=?))""",
                (campaign_id, war_id, attacker_faction, raid["target_faction_id"],
                 raid["target_faction_id"], attacker_faction),
            ).fetchone()
            attacker = db.execute(
                """SELECT id,faction_id,location_id,status,manpower,readiness,morale,supply_remaining
                   FROM politics_forces WHERE campaign_id=? AND id=?""",
                (campaign_id, raid["force_id"]),
            ).fetchone()
            defender = db.execute(
                """SELECT id,faction_id,location_id,status,manpower,readiness,morale,supply_remaining
                   FROM politics_forces WHERE campaign_id=? AND id=?""",
                (campaign_id, defender_force_id),
            ).fetchone()
            target_location = str(raid["target_location_id"])
            attacker_deployment = self._deployment_evidence_db(
                db, campaign_id, attacker, target_location, when,
                route_id=str(raid["route_id"]),
            ) if attacker else None
            defender_deployment = (
                self._deployment_evidence_db(
                    db, campaign_id, defender, target_location, when,
                )
                if defender and str(defender["status"]) == "deployed" else None
            )
            due = (
                max(
                    _utc(raid["planned_world_time"]),
                    _utc(attacker_deployment["arrives_world_time"]),
                ) + timedelta(hours=_number(polity_metadata.get("siege_hours", 0), "siege hours", maximum=720))
                if attacker_deployment and isinstance(polity_metadata, Mapping) else None
            )
            if (
                not war or not attacker or not defender or due is None
                or when < due
                or str(attacker["faction_id"]) != attacker_faction
                or str(attacker["location_id"]) != target_location
                or str(attacker["status"]) not in {"mobilized", "deployed"}
                or float(attacker["manpower"]) <= 0
                or str(defender["faction_id"]) != str(raid["target_faction_id"])
                or str(defender["location_id"]) != target_location
                or str(defender["status"]) not in {"mobilized", "deployed"}
                or float(defender["manpower"]) <= 0
                or (str(defender["status"]) == "deployed"
                    and defender_deployment is None)
            ):
                continue
            resolution = self._aggregate_battle(attacker, defender)
            if resolution["success"] and polity_metadata.get("supply_disruption"):
                resolution["supplies_disrupted"] = min(
                    float(defender["supply_remaining"]), float(polity_metadata["supply_disruption"]),
                )
            arguments = {
                "raid_id": raid_id,
                "war_id": war_id,
                "attacker_force_id": str(attacker["id"]),
                "defender_force_id": defender_force_id,
                "target_location_id": target_location,
                "due_world_time": due.isoformat(),
                "attacker_deployment": attacker_deployment,
                "defender_deployment": defender_deployment,
                "resolution": resolution,
            }
            output.append(self._candidate(
                _DEFEND if defending else _RESOLVE_RAID,
                {"scope_id": scope_id, "policy_id": policy_id, **arguments},
                raw["base_score"],
                [
                    {"kind": "politics.planned_raid", "id": raid_id},
                    {"kind": "politics.active_war", "id": war_id},
                    {"kind": "politics.owned_force", "id": str(attacker["id"])},
                    {"kind": "politics.defending_force", "id": defender_force_id},
                    {"kind": "politics.deployment_commitment",
                     "id": str(attacker_deployment["commitment_id"])},
                ],
                arguments,
            ))
        return output

    def _deployment_evidence_db(
        self, db, campaign_id, force, target_location, when, *, route_id=None,
    ) -> dict[str, Any] | None:
        """Return a receipted deployment whose snapshotted travel has elapsed."""
        row = db.execute(
            """SELECT id,actor_id,resource_key,created_world_time,metadata_json
               FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='deployment' AND purpose_id=?
               AND resource_kind='route_capacity'"""
            + " ORDER BY revision DESC,created_world_time DESC,id DESC LIMIT 1",
            (campaign_id, str(force["id"])),
        ).fetchone()
        if not row or (route_id is not None and row["resource_key"] != route_id):
            return None
        metadata = self.e._loads(row["metadata_json"] or "{}")
        if (
            not isinstance(metadata, Mapping)
            or metadata.get("destination_location_id") != target_location
        ):
            return None
        try:
            travel_hours = _number(
                metadata["travel_hours"], "deployment.travel_hours",
                maximum=1_000_000,
            )
            origin = self._id(
                metadata["origin_location_id"],
                "deployment.origin_location_id",
            )
        except (KeyError, TypeError, ValueError):
            return None
        receipts = db.execute(
            """SELECT result_json FROM politics_action_receipts
               WHERE campaign_id=? AND actor_kind='faction' AND actor_id=?
               AND operation='deploy_force' AND world_time=?
               ORDER BY created_at DESC LIMIT 16""",
            (campaign_id, row["actor_id"], row["created_world_time"]),
        ).fetchall()
        if not any(
            (result := self.e._loads(receipt["result_json"] or "{}"))
            and result.get("id") == str(force["id"])
            and result.get("location_id") == target_location
            for receipt in receipts
        ):
            return None
        deployed = _utc(row["created_world_time"])
        arrives = deployed + timedelta(hours=travel_hours)
        if arrives > when:
            return None
        return {
            "commitment_id": str(row["id"]),
            "route_id": str(row["resource_key"]),
            "origin_location_id": origin,
            "destination_location_id": target_location,
            "deployed_world_time": deployed.isoformat(),
            "travel_hours": travel_hours,
            "arrives_world_time": arrives.isoformat(),
        }

    def _occupation_candidates(self, db, campaign_id, scope_id, faction_id,
                               when, raw_items) -> list[dict[str, Any]]:
        output = []
        fields = {"id", "base_score", "raid_id", "war_id", "force_id",
                  "location_id", "control"}
        for raw in self._items(raw_items, "occupations"):
            self._closed(raw, fields, fields, "polity occupation")
            policy_id = self._id(raw["id"], "occupation.id")
            raid_id = self._id(raw["raid_id"], "occupation.raid_id")
            war_id = self._id(raw["war_id"], "occupation.war_id")
            force_id = self._id(raw["force_id"], "occupation.force_id")
            location_id = self._id(raw["location_id"], "occupation.location_id")
            control = _number(raw["control"], "occupation.control",
                              positive=True, maximum=1.0)
            raid = db.execute(
                """SELECT * FROM politics_raids
                   WHERE campaign_id=? AND id=? AND status='resolved'""",
                (campaign_id, raid_id),
            ).fetchone()
            outcome = self.e._loads(raid["outcome_json"] or "{}") if raid else {}
            metadata = self.e._loads(raid["metadata_json"] or "{}") if raid else {}
            polity_metadata = (
                metadata.get("civilization_polity")
                if isinstance(metadata, Mapping) else None
            )
            force = db.execute(
                """SELECT id,faction_id,location_id,status,manpower
                   FROM politics_forces WHERE campaign_id=? AND id=?""",
                (campaign_id, force_id),
            ).fetchone()
            war = db.execute(
                """SELECT goals_json FROM politics_wars
                   WHERE campaign_id=? AND id=? AND status='active'""",
                (campaign_id, war_id),
            ).fetchone()
            prior = db.execute(
                """SELECT controller_faction_id FROM politics_territorial_control
                   WHERE campaign_id=? AND location_id=?""",
                (campaign_id, location_id),
            ).fetchone()
            goals = self.e._loads(war["goals_json"] or "[]") if war else []
            has_goal = any(
                isinstance(goal, Mapping)
                and goal.get("kind") == "control"
                and goal.get("location_id") == location_id
                for goal in goals
            )
            if (
                not raid or not bool(outcome.get("success"))
                or str(raid["attacker_faction_id"]) != faction_id
                or str(raid["target_location_id"]) != location_id
                or not isinstance(polity_metadata, Mapping)
                or str(polity_metadata.get("active_war_id") or "") != war_id
                or not force or str(force["faction_id"]) != faction_id
                or str(force["location_id"]) != location_id
                or str(force["status"]) not in {"mobilized", "deployed"}
                or float(force["manpower"]) <= 0
                or not war or not has_goal or not prior
                or str(prior["controller_faction_id"]) != str(raid["target_faction_id"])
                or (force["status"] == "deployed" and not self._deployment_evidence_db(
                    db, campaign_id, force, location_id, when))
            ):
                continue
            arguments = {
                "war_id": war_id,
                "force_id": force_id,
                "location_id": location_id,
                "control": control,
            }
            output.append(self._candidate(
                _OCCUPY,
                {"scope_id": scope_id, "policy_id": policy_id,
                 "raid_id": raid_id, **arguments},
                raw["base_score"],
                [
                    {"kind": "politics.resolved_raid", "id": raid_id},
                    {"kind": "politics.active_war", "id": war_id},
                    {"kind": "politics.owned_force", "id": force_id},
                    {"kind": "politics.war_goal", "id": location_id},
                ],
                arguments,
            ))
        return output

    def _garrison_candidates(self, db, campaign_id, scope_id, faction_id, when, raw_items):
        output = []
        fields = {"id", "base_score", "force_id", "location_id", "war_id", "supply_qty", "control_gain"}
        for raw in self._items(raw_items, "garrisons"):
            self._closed(raw, fields, fields, "polity garrison")
            force_id, location_id, war_id = (self._id(raw[key], key) for key in ("force_id", "location_id", "war_id"))
            supply_qty = _number(raw["supply_qty"], "garrison.supply_qty", positive=True)
            gain = _number(raw["control_gain"], "garrison.control_gain", positive=True, maximum=1)
            force = db.execute(
                """SELECT id,location_id,status,manpower,supply_remaining FROM politics_forces
                    WHERE campaign_id=? AND id=? AND faction_id=? AND location_id=? AND manpower>0
                      AND status IN ('mobilized','deployed')""",
                (campaign_id, force_id, faction_id, location_id),
            ).fetchone()
            control = db.execute(
                """SELECT control FROM politics_territorial_control c JOIN politics_wars w
                     ON w.campaign_id=c.campaign_id AND w.id=c.war_id AND w.status='active'
                    WHERE c.campaign_id=? AND c.location_id=? AND c.controller_faction_id=?
                      AND c.occupation_state='occupied' AND c.war_id=?""",
                (campaign_id, location_id, faction_id, war_id),
            ).fetchone()
            if (
                not force or not control or control["control"] >= 1 or force["supply_remaining"] + 1e-9 < supply_qty
                or (force["status"] == "deployed" and not self._deployment_evidence_db(db, campaign_id, force, location_id, when))
            ):
                continue
            arguments = {"force_id": force_id, "location_id": location_id, "war_id": war_id,
                         "supply_qty": supply_qty, "control": min(1.0, float(control["control"]) + gain)}
            output.append(self._candidate(_GARRISON, {"scope_id": scope_id, "policy_id": self._id(raw["id"], "garrison id"),
                                                    **arguments}, raw["base_score"], [], arguments))
        return output

    def _propose_for_mode_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        when: datetime | str,
        *,
        command_mode: str,
    ) -> list[dict[str, Any]]:
        """Return candidates only through the policy's declared command path."""
        _utc(when)
        scope_id, faction_id, location_id, policy, configured_mode = self._scope(
            db, campaign_id, scope)
        if configured_mode != command_mode:
            return []
        allowed = set(policy["allowed_kinds"])
        candidates: list[dict[str, Any]] = []
        if _FOUND in allowed:
            candidate = self._founding_candidate(
                db, campaign_id, scope_id, faction_id, location_id,
                policy.get("founding"))
            if candidate:
                candidates.append(candidate)
        if self._active_polity_db(db, campaign_id, faction_id):
            if _MOBILIZE in allowed:
                candidates.extend(self._mobilization_candidates(
                    db, campaign_id, scope_id, faction_id, location_id,
                    policy.get("mobilizations")))
            if _DEPLOY in allowed:
                candidates.extend(self._deployment_candidates(
                    db, campaign_id, scope_id, faction_id, location_id,
                    policy.get("deployments")))
            if _DECLARE_WAR in allowed:
                candidates.extend(self._war_candidates(
                    db, campaign_id, scope_id, faction_id,
                    policy.get("war_declarations")))
            if _PLAN_RAID in allowed:
                candidates.extend(self._raid_candidates(
                    db, campaign_id, scope_id, faction_id, location_id,
                    policy.get("raids")))
            if _PLAN_SIEGE in allowed:
                candidates.extend(self._raid_candidates(
                    db, campaign_id, scope_id, faction_id, location_id,
                    policy.get("sieges"), siege=True))
            if _RESOLVE_RAID in allowed:
                candidates.extend(self._raid_resolution_candidates(
                    db, campaign_id, scope_id, faction_id, _utc(when),
                    policy.get("raid_resolutions")))
            if _DEFEND in allowed:
                candidates.extend(self._raid_resolution_candidates(
                    db, campaign_id, scope_id, faction_id, _utc(when),
                    policy.get("defenses"), defending=True))
            if _OCCUPY in allowed:
                candidates.extend(self._occupation_candidates(
                    db, campaign_id, scope_id, faction_id,
                    _utc(when), policy.get("occupations")))
            if _GARRISON in allowed:
                candidates.extend(self._garrison_candidates(
                    db, campaign_id, scope_id, faction_id, _utc(when), policy.get("garrisons")))
            if allowed & SUPPORT_KINDS:
                for kind, arguments in WarfareLogisticsKernel(self.e).candidate_orders_db(
                    db, campaign_id, faction_id, location_id, when, allowed & SUPPORT_KINDS,
                ):
                    force = db.execute(
                        "SELECT id,status FROM politics_forces WHERE campaign_id=? AND id=?",
                        (campaign_id, arguments["force_id"]),
                    ).fetchone()
                    if force["status"] == "deployed" and not self._deployment_evidence_db(
                        db, campaign_id, force, location_id, _utc(when),
                    ):
                        continue
                    candidates.append(self._candidate(kind, {"scope_id": scope_id, **arguments}, 1, [], arguments))
        candidates.sort(key=lambda item: (
            -float(item["score"]), item["kind"], item["id"]))
        return candidates[:MAX_CANDIDATES]

    def propose_db(self, db: sqlite3.Connection, campaign_id: str,
                   scope: Mapping[str, Any], when: datetime | str
                   ) -> list[dict[str, Any]]:
        """Return autonomous candidates for the civilization scheduler."""
        return self._propose_for_mode_db(
            db, campaign_id, scope, when, command_mode="autonomous"
        )

    def propose_player_db(self, db: sqlite3.Connection, campaign_id: str,
                          scope: Mapping[str, Any], when: datetime | str
                          ) -> list[dict[str, Any]]:
        """Return candidates from an explicitly player-commanded policy."""
        return self._propose_for_mode_db(
            db, campaign_id, scope, when, command_mode="player"
        )

    def _found_db(self, db, campaign_id, scope, arguments, revision,
                  when, candidate_id, emit) -> dict[str, Any]:
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        location_id = self._id(scope["location_id"], "scope.location_id")
        scope_id = self._id(scope["id"], "scope.id")
        organization = OrganizationKernel(self.e)
        state = {"civilization_polity": {
            "contract": POLITY_CONTRACT,
            "founding_scope_id": scope_id,
            "founding_location_id": location_id,
            "policy_id": arguments["policy_id"],
            "currency_key": arguments["currency_key"],
            "minimum_treasury": arguments["minimum_treasury"],
            "government_role_id": arguments["government_role_id"],
        }}
        profile = organization._save_profile_db(
            db, campaign_id, faction_id, kind="polity",
            objectives=arguments["objectives"],
            visibility=arguments["visibility"], state=state,
            revision=revision, world_time=when.isoformat())[0]
        role = organization._save_role_db(
            db, campaign_id, faction_id, arguments["government_role_id"],
            title=arguments["government_role_title"], rank=100,
            succession_enabled=True, state={"government": True},
            revision=revision, world_time=when.isoformat())[0]
        for constituent_id in arguments["constituent_ids"]:
            organization._set_membership_db(
                db, campaign_id, faction_id, "npc", constituent_id,
                eligible_role_ids=[arguments["government_role_id"]],
                visibility=arguments["visibility"],
                state={"constituent": True, "founder": True},
                revision=revision, world_time=when.isoformat())
        role = organization._assign_role_db(
            db, campaign_id, faction_id, arguments["government_role_id"],
            "npc", arguments["leader_id"], revision=revision,
            world_time=when.isoformat())[0]
        if emit is not None:
            public = arguments["visibility"] == "public"
            emit(
                "civilization_polity_founded",
                f"{faction_id} established a polity",
                {"faction_id": faction_id, "location_id": location_id,
                 "constituent_count": len(arguments["constituent_ids"])},
                location_id, when,
                **({"sensitivity": "PUBLIC", "scope_type": "WORLD"}
                   if public else {
                       "sensitivity": "PRIVATE", "scope_type": "ENTITY",
                       "principal_kind": "faction", "principal_id": faction_id,
                   }))
        return {"status": "formed", "kind": _FOUND,
                "candidate_id": candidate_id, "profile": profile,
                "government_role": role,
                "constituent_count": len(arguments["constituent_ids"])}

    def _execute_for_mode_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        candidate: Mapping[str, Any],
        *,
        revision: int,
        when: datetime | str,
        decision_key: str,
        command_mode: str,
        emit=None,
    ) -> dict[str, Any]:
        """Revalidate and execute one candidate through its declared command path."""
        when = _utc(when)
        decision_key = self._id(decision_key, "decision_key")
        if not isinstance(candidate, Mapping):
            raise TypeError("civilization polity candidate must be an object")
        proposed = self._propose_for_mode_db(
            db, campaign_id, scope, when, command_mode=command_mode
        )
        candidate_id = str(candidate.get("id") or "")
        canonical = next(
            (item for item in proposed if item["id"] == candidate_id), None)
        if canonical is None:
            raise ValueError("civilization polity candidate is no longer eligible")
        if _json(dict(candidate)) != _json(canonical):
            raise ValueError("civilization polity candidate changed after proposal")
        kind = str(canonical["kind"])
        arguments = dict(canonical["arguments"])
        if kind == _FOUND:
            return self._found_db(
                db, campaign_id, scope, arguments, revision, when,
                candidate_id, emit)
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        if kind in SUPPORT_KINDS:
            logistics = WarfareLogisticsKernel(self.e).apply_order_db(
                db, campaign_id, faction_id, kind, arguments, revision, when,
            )
            return {"status": "executed", "kind": kind, "candidate_id": candidate_id, "logistics": logistics}
        if kind == _GARRISON:
            prior = db.execute(
                "SELECT since_world_time,metadata_json FROM politics_territorial_control WHERE campaign_id=? AND location_id=?",
                (campaign_id, arguments["location_id"]),
            ).fetchone()
            db.execute(
                "UPDATE politics_forces SET supply_remaining=MAX(0,supply_remaining-?),revision=?,updated_at=? WHERE campaign_id=? AND id=?",
                (arguments["supply_qty"], revision, self.e._now(), campaign_id, arguments["force_id"]),
            )
            control = PoliticsKernel(self.e).set_control_db(
                db, campaign_id, arguments["location_id"], faction_id, control=arguments["control"],
                occupation_state="occupied", war_id=arguments["war_id"], reason="supplied occupation garrison",
                metadata=self.e._loads(prior["metadata_json"]), revision=revision, when=when, emit=emit,
            )
            db.execute(
                "UPDATE politics_territorial_control SET since_world_time=? WHERE campaign_id=? AND location_id=?",
                (prior["since_world_time"], campaign_id, arguments["location_id"]),
            )
            control["since_world_time"] = str(prior["since_world_time"])
            return {"status": "executed", "kind": kind, "candidate_id": candidate_id, "politics": control}
        if kind in {_RESOLVE_RAID, _DEFEND}:
            politics = PoliticsKernel(self.e)
            resolution = dict(arguments.pop("resolution"))
            defender_force_id = str(arguments.pop("defender_force_id"))
            arguments.pop("war_id")
            arguments.pop("attacker_force_id")
            arguments.pop("target_location_id")
            arguments.pop("attacker_deployment")
            arguments.pop("defender_deployment")
            defender = None
            if float(resolution["defender_losses"]) > 0:
                defender = politics.dispatch_db(
                    db, "apply_force_losses", campaign_id, {
                        "principal_kind": "system", "principal_id": "civilization",
                        "request_key": f"civilization:{decision_key}:defender-losses",
                        "force_id": defender_force_id,
                        "count": float(resolution["defender_losses"]),
                        "loss_kind": "casualty",
                        "cause_kind": "raid",
                        "cause_id": arguments["raid_id"],
                    }, revision=revision, world_time=when, emit=emit,
                )
            raid = politics.dispatch_db(
                db, "resolve_raid", campaign_id, {
                    "principal_kind": "system", "principal_id": "civilization",
                    "request_key": f"civilization:{decision_key}:resolve-raid",
                    "raid_id": arguments["raid_id"],
                    "success": bool(resolution["success"]),
                    "attacker_losses": float(resolution["attacker_losses"]),
                }, revision=revision, world_time=when, emit=emit,
            )
            disrupted = float(resolution.get("supplies_disrupted", 0))
            if disrupted > 0:
                db.execute(
                    "UPDATE politics_forces SET supply_remaining=MAX(0,supply_remaining-?),revision=?,updated_at=? WHERE campaign_id=? AND id=?",
                    (disrupted, revision, self.e._now(), campaign_id, defender_force_id),
                )
                defender = politics._force_db(db, campaign_id, defender_force_id)
            return {
                "status": "executed", "kind": kind,
                "candidate_id": candidate_id, "resolution": resolution,
                "raid": raid, "defender_force": defender,
            }
        operation = {
            _MOBILIZE: "mobilize", _DEPLOY: "deploy_force",
            _DECLARE_WAR: "declare_war", _PLAN_RAID: "plan_raid", _PLAN_SIEGE: "plan_raid",
            _OCCUPY: "occupy",
        }.get(kind)
        if operation is None:
            raise ValueError("unsupported civilization polity candidate")
        result = PoliticsKernel(self.e).dispatch_db(
            db, operation, campaign_id, {
                "principal_kind": "faction", "principal_id": faction_id,
                "request_key": f"civilization:{decision_key}:{operation}",
                **arguments,
            }, revision=revision, world_time=when, emit=emit)
        return {
            "status": (
                "started" if kind in {_MOBILIZE, _DECLARE_WAR, _PLAN_RAID, _PLAN_SIEGE}
                else "executed"
            ),
            "kind": kind, "candidate_id": candidate_id, "politics": result,
        }

    def execute_db(self, db: sqlite3.Connection, campaign_id: str,
                   scope: Mapping[str, Any], candidate: Mapping[str, Any], *,
                   revision: int, when: datetime | str, decision_key: str,
                   emit=None) -> dict[str, Any]:
        """Revalidate and execute one autonomous coordinator candidate."""
        return self._execute_for_mode_db(
            db, campaign_id, scope, candidate,
            revision=revision, when=when, decision_key=decision_key,
            command_mode="autonomous", emit=emit,
        )

    def execute_player_db(self, db: sqlite3.Connection, campaign_id: str,
                          scope: Mapping[str, Any], candidate: Mapping[str, Any], *,
                          revision: int, when: datetime | str, decision_key: str,
                          emit=None) -> dict[str, Any]:
        """Revalidate and execute one explicitly player-commanded candidate."""
        return self._execute_for_mode_db(
            db, campaign_id, scope, candidate,
            revision=revision, when=when, decision_key=decision_key,
            command_mode="player", emit=emit,
        )
