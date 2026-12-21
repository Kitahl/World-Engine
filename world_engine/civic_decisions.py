"""Private settlement decisions at the civilization clock boundary.

The scope is a standing permission to consider construction, never a work order.
The office authorizes a local crew. No player or NPC is moved or used as labor.
"""

from __future__ import annotations

import hashlib
import math
from datetime import timedelta

from .civilization import MAX_POLICY_BYTES, _json
from .civilization_polities import CivilizationPolityKernel
from .organizations import OrganizationKernel
from .politics import PoliticsKernel
from .settlement_planning import SettlementPlanningKernel, _utc


def _operator_db(engine, db, campaign_id, faction_id):
    """Do not substitute a nearby resident or automate a character's office."""
    profile = db.execute(
        """SELECT f.leader_id,p.kind,p.status FROM factions f
           LEFT JOIN organization_profiles p ON p.campaign_id=f.campaign_id AND p.faction_id=f.id
           WHERE f.campaign_id=? AND f.id=?""", (campaign_id, faction_id),
    ).fetchone()
    if profile is None:
        raise PermissionError("settlement controller missing")
    if profile["kind"] is None:
        # Pre-charter worlds have a scoped faction administration and no
        # organization offices. Never use this fallback for a vacant office.
        if profile["leader_id"] and db.execute(
            "SELECT 1 FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, profile["leader_id"]),
        ).fetchone():
            raise PermissionError("player leadership requires explicit approval")
        return {"kind": "faction", "id": faction_id, "authority": "settlement_scope"}
    if profile["status"] != "active":
        raise PermissionError("inactive civic organization")

    org = OrganizationKernel(engine)
    government = profile["kind"] == "polity"
    if government:
        polity = CivilizationPolityKernel(engine)._active_polity_db(db, campaign_id, faction_id)
        if polity is None:
            raise PermissionError("no capable government officeholder")
        role_id = engine._loads(polity["state_json"])["civilization_polity"].get("government_role_id")
        if not role_id:
            raise PermissionError("government office unspecified")
    else:
        role_id = None
    role = db.execute(
        """SELECT r.id,r.holder_id,r.state_json,m.eligible_role_ids_json
           FROM organization_roles r JOIN organization_memberships m
             ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
            AND m.actor_kind=r.holder_kind AND m.actor_id=r.holder_id
           JOIN npcs n ON n.campaign_id=r.campaign_id AND n.id=r.holder_id
           WHERE r.campaign_id=? AND r.faction_id=? AND r.holder_kind='npc'
             AND m.status='active' AND n.status='alive' AND n.hp>0
             AND (? IS NULL OR r.id=?)
           ORDER BY r.rank DESC,r.id LIMIT 1""",
        (campaign_id, faction_id, role_id, role_id),
    ).fetchone()
    if not role or role["id"] not in org._bounded_ids(
        engine._loads(role["eligible_role_ids_json"]), "eligible_role_ids"
    ):
        raise PermissionError("no eligible NPC civic officeholder")
    if government:
        if (role["holder_id"] != profile["leader_id"]
                or engine._loads(role["state_json"]).get("government") is not True):
            raise PermissionError("government office changed")
    else:
        org._require_resource_leader_db(db, campaign_id, faction_id, "npc", role["holder_id"])
    return {
        "kind": "government" if government else "organization", "id": faction_id,
        "authority": "government_role" if government else "resource_leader",
        "role_id": role["id"], "npc_id": role["holder_id"],
    }


class AutonomousSettlementKernel(SettlementPlanningKernel):
    """Appraise existing service proposals. The coordinator owns retries and receipts."""

    def propose_db(self, db, campaign_id, scope, when):
        parsed = self._scope(scope)
        row = db.execute(
            """SELECT s.policy_json,s.policy_digest,s.cadence_minutes,s.generation,c.control
               FROM civilization_scopes s JOIN politics_territorial_control c
                 ON c.campaign_id=s.campaign_id AND c.location_id=s.location_id
                AND c.controller_faction_id=s.faction_id AND c.control>0
                AND c.occupation_state='controlled'
               WHERE s.campaign_id=? AND s.id=? AND s.domain='settlement' AND s.enabled=1
                 AND s.faction_id=? AND s.location_id=?""",
            (campaign_id, parsed["id"], parsed["faction_id"], parsed["location_id"]),
        ).fetchone()
        if row is None:
            raise PermissionError("no controlled settlement mandate")
        policy = self.e._loads(row["policy_json"])
        digest = hashlib.sha256(_json(policy, limit=MAX_POLICY_BYTES).encode()).hexdigest()
        if row["policy_digest"] != digest or self._policy(policy) != parsed["policy"]:
            raise PermissionError("settlement mandate changed")
        review = _utc(when) + timedelta(minutes=row["cadence_minutes"])
        context = {
            "operator": _operator_db(self.e, db, campaign_id, parsed["faction_id"]),
            "scope_id": parsed["id"], "generation": row["generation"],
            "next_review": review.isoformat(),
        }
        self.inaction = {"status": "noop", "reason": "no_unmet_service_need", **context}
        if not parsed["policy"]["enabled"]:
            self.inaction["reason"] = "service_policy_disabled"
            return []
        blueprints = {b["id"]: b for b in parsed["policy"]["blueprints"]}
        politics = PoliticsKernel(self.e)
        opportunities = []
        for candidate in super().propose_db(db, campaign_id, parsed, when):
            blueprint = blueprints[candidate["arguments"]["blueprint_id"]]
            costs = self._requirements(parsed, blueprint)
            refusal = None
            for cost in costs:
                free = politics.available_resource_db(
                    db, campaign_id, cost["kind"], cost["key"], cost["actor_kind"],
                    cost["actor_id"], location_id=cost.get("location_id"),
                )
                cost["available"] = free
                if refusal is None and free + 1e-9 < cost["amount"]:
                    refusal = f"insufficient uncommitted {cost['kind']}: {cost['key']}"
            # Politics produces one work unit per reserved labor unit per day.
            # Price each input by the fraction of its own uncommitted stock,
            # avoiding an arbitrary conversion between timber, people and coins.
            duration = blueprint["work_required"] / blueprint["labor"]["amount"]
            if not math.isfinite(duration):
                raise ValueError("nonfinite civic work duration")
            days = max(1, math.ceil(duration))
            share = sum(c["amount"] / max(c["amount"], c["available"]) for c in costs) / len(costs)
            risk = 1.0 - row["control"]
            pressure = min(1.0, candidate["score"])
            utility = round(pressure * (1 - risk) - 0.10 * share - 0.15 * days / (7 + days), 9)
            appraisal = {
                **context, "costs": costs, "work_days": days, "control_risk": risk,
                "pressure": pressure, "utility": utility,
                "reason": refusal or ("unmet_service_need" if utility > 0 else "cost_time_or_risk"),
            }
            if refusal:
                self.inaction.setdefault("rejected_candidates", []).append({
                    "id": candidate["id"], "kind": candidate["kind"], "reason": refusal,
                    "goal": candidate["arguments"], "costs": costs,
                })
                continue
            if utility <= 0:
                self.inaction.setdefault("declined", []).append({
                    "id": candidate["id"], "goal": candidate["arguments"], **appraisal,
                })
                self.inaction["reason"] = appraisal["reason"]
                continue
            candidate["score"] = utility
            candidate["evidence"].append(appraisal)
            opportunities.append(candidate)
        if not opportunities and "rejected_candidates" in self.inaction:
            self.inaction.update(status="blocked", reason="no_executable_candidate")
        return sorted(opportunities, key=lambda c: (-c["score"], c["id"]))

    def execute_db(self, db, campaign_id, scope, candidate, *, revision, when, decision_key, emit=None):
        # The parent re-proposes through this adapter and compares the entire
        # candidate, including holder, current holdings, policy and review time.
        result = super().execute_db(
            db, campaign_id, scope, candidate, revision=revision, when=when,
            decision_key=decision_key, emit=emit,
        )
        if result["replayed"]:
            return result
        evidence = candidate["evidence"][-1]
        if "rejected_candidates" in self.inaction:
            result["rejected_candidates"] = self.inaction["rejected_candidates"]
        db.execute(
            """UPDATE politics_projects SET metadata_json=json_set(metadata_json,
                     '$.autonomous_civic_operator',json(?))
               WHERE campaign_id=? AND id=?""",
            (_json(evidence["operator"]), campaign_id, result["project_id"]),
        )
        return {**result, "reason": evidence["reason"], "next_review": evidence["next_review"]}


def release_invalid_civic_project_db(engine, db, campaign_id, project, revision, when, preflight):
    """At daily work, release only unusable autonomous claims via their owner."""
    metadata = engine._loads(project["metadata_json"] or "{}")
    operator = metadata.get("autonomous_civic_operator")
    if not operator or "settlement_planning" not in metadata:
        return False
    reason = None
    try:
        CivilizationPolityKernel._control_db(
            db, campaign_id, project["owner_faction_id"], project["location_id"],
        )
    except PermissionError:
        reason = "settlement_control_lost"
    try:
        current = _operator_db(engine, db, campaign_id, project["owner_faction_id"])
        if operator["kind"] != "faction" and operator != current:
            reason = "officeholder_changed"
    except (KeyError, TypeError, ValueError, PermissionError):
        reason = "officeholder_unavailable"
    if not reason and not preflight.get("allowed"):
        reason = preflight.get("reason", "construction_preflight_failed")
    if not reason:
        return False
    PoliticsKernel(engine).cancel_project_db(db, campaign_id, project["id"], revision=revision)
    metadata["civic_release"] = {"reason": reason, "world_time": _utc(when).isoformat()}
    db.execute(
        "UPDATE politics_projects SET metadata_json=? WHERE campaign_id=? AND id=?",
        (engine._dumps(metadata), campaign_id, project["id"]),
    )
    return True
