"""Player approval of existing local civilization proposals."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from .civilization import MAX_POLICY_BYTES, CivilizationKernel, _json
from .civilization_polities import POLITY_CONTRACT
from .politics import PoliticsKernel
from .public_visibility import public_location
from .settlement_planning import SettlementPlanningKernel
from .state_formation import reconstruction_evidence_db

_MAX_SCOPES = 16


class CivicProjectKernel:
    def __init__(self, engine: Any):
        self.e = engine
        self.civilization = CivilizationKernel(engine)
        self.planning = SettlementPlanningKernel(engine)
        self.politics = PoliticsKernel(engine)

    def _scopes_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, location_id: str,
    ) -> list[sqlite3.Row]:
        return db.execute(
            """SELECT s.* FROM civilization_scopes AS s
                 JOIN save_slot_selection AS selection ON selection.singleton_id=1
                 JOIN save_slots AS slot ON slot.slot_id=selection.active_slot_id
                  AND slot.campaign_id=s.campaign_id AND slot.status='active'
                 JOIN politics_territorial_control AS c
                   ON c.campaign_id=s.campaign_id AND c.location_id=s.location_id
                  AND c.controller_faction_id=s.faction_id
                  AND c.occupation_state='controlled' AND c.control>0
                 JOIN factions AS f ON f.campaign_id=s.campaign_id AND f.id=s.faction_id
                  AND f.leader_id=slot.active_character_id AND f.leader_id=?
                 JOIN organization_profiles AS p
                   ON p.campaign_id=s.campaign_id AND p.faction_id=s.faction_id
                  AND p.kind='polity' AND p.status='active'
                 JOIN organization_roles AS r
                   ON r.campaign_id=s.campaign_id AND r.faction_id=s.faction_id
                  AND r.id=CASE WHEN json_valid(p.state_json)
                            THEN json_extract(p.state_json,'$.civilization_polity.government_role_id') END
                  AND r.holder_kind='character' AND r.holder_id=f.leader_id
                 JOIN organization_memberships AS m
                   ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
                  AND m.actor_kind='character' AND m.actor_id=r.holder_id AND m.status='active'
                 WHERE s.campaign_id=? AND s.location_id=? AND s.domain IN ('settlement','research','society') AND s.enabled=1
                   AND CASE WHEN json_valid(p.state_json)
                       THEN json_extract(p.state_json,'$.civilization_polity.contract') END=?
                   AND CASE WHEN json_valid(r.state_json)
                       THEN json_type(r.state_json,'$.government') END='true'
                 ORDER BY s.id LIMIT ?""",
            (actor_id, campaign_id, location_id, POLITY_CONTRACT, _MAX_SCOPES + 1),
        ).fetchall()

    def _funded_db(self, db, campaign_id, scope, costs):
        location_id = scope["location_id"]
        faction_id = scope["faction_id"]
        currency_owner = ("location", location_id) if scope["policy"]["municipal_budget"] else ("faction", faction_id)
        return all(
            self.politics.available_resource_db(
                db, campaign_id, cost["kind"], cost["key"], *owner,
                location_id=location_id if cost["kind"] == "labor" else None,
            ) + 1e-9 >= cost["amount"]
            for cost, owner in zip(costs, (currency_owner, ("location", location_id), ("faction", faction_id)), strict=True)
        )

    def _can_start_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any],
        blueprint: Mapping[str, Any], costs: list[dict[str, Any]],
    ) -> bool:
        location_id = scope["location_id"]
        if not self._funded_db(db, campaign_id, scope, costs):
            return False
        if not db.execute(
            "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, blueprint["material"]["item_id"]),
        ).fetchone():
            return False
        try:
            local = self.planning._development_map_db(
                db, campaign_id, location_id, allow_canonical=scope["policy"]["canonical_local_development"],
            )
            _ward_id, footprint = self.planning._footprint_db(db, campaign_id, local, blueprint)
            self.planning._surface_tile_db(db, campaign_id, location_id, str(local["map_id"]), footprint)
        except (ValueError, KeyError, TypeError):
            return False
        return True

    def candidates_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, location_id: str, when: datetime,
    ) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
        scopes = self._scopes_db(db, campaign_id, actor_id, location_id)
        if len(scopes) > _MAX_SCOPES:
            return []
        offers = []
        for row in scopes:
            try:
                policy = json.loads(row["policy_json"])
                if not isinstance(policy, dict) or hashlib.sha256(_json(policy, limit=MAX_POLICY_BYTES).encode()).hexdigest() != row["policy_digest"]:
                    continue
                scope = {
                    "id": row["id"], "domain": row["domain"], "faction_id": row["faction_id"],
                    "location_id": row["location_id"], "policy": policy,
                }
                adapter = self.civilization._adapter(scope["domain"])
                if scope["domain"] == "settlement":
                    planner, routed_scope = adapter._target(scope)
                    parsed = planner._scope(routed_scope)
                else:
                    planner, routed_scope, parsed = adapter, scope, None
                candidates = self.civilization._candidates(planner.propose_db(db, campaign_id, routed_scope, when))
            except (ValueError, KeyError, TypeError, PermissionError):
                continue
            for candidate in candidates:
                try:
                    details = self._details_db(db, campaign_id, planner, parsed, candidate)
                except (ValueError, KeyError, TypeError, PermissionError, StopIteration):
                    continue
                if details is None:
                    continue
                # Bind the offer to the current policy and candidate, so a
                # changed proposal cannot inherit approval of an old quote.
                digest = hashlib.sha256(_json([
                    campaign_id, row["id"], row["generation"], row["policy_digest"], candidate, details,
                ]).encode()).hexdigest()[:32]
                offer = {
                    "candidate_id": f"settlement:{digest}",
                    "faction_id": scope["faction_id"],
                    "location_id": scope["location_id"],
                    **details,
                }
                offers.append((offer, scope, candidate))
        return offers[:16]

    def _details_db(self, db, campaign_id, planner, parsed, candidate):
        kind, arguments = candidate["kind"], candidate["arguments"]
        if kind == "build_service":
            return self._service_details_db(db, campaign_id, parsed, candidate)
        if kind == "found_settlement":
            return self._founding_details(parsed["policy"])
        if kind == "build_road":
            return self._road_details_db(db, campaign_id, planner, parsed, arguments)
        if kind == "research.start":
            return {"name": arguments["name"], "service_kind": "research", "capacity": arguments["work_required"],
                    "costs": [{"kind": row["resource_kind"], "key": row["resource_key"], "amount": row["amount"]}
                              for row in arguments["requirements"]]}
        if kind == "research.adopt":
            return {"name": arguments["name"], "service_kind": "research_adoption", "costs": [],
                    "capacity": sum(row["new_rate"] - row["expected_rate"] for row in arguments["producer_targets"])}
        if kind == "society.form_organization":
            founders = len(arguments["member_ids"])
            return {"name": arguments["name"], "service_kind": "institution", "capacity": founders,
                    "costs": [{"kind": "founder_contribution", "key": arguments["currency_key"],
                               "amount": founders * arguments["contribution_each"]}]}
        return None

    def _road_details_db(self, db, campaign_id, planner, scope, arguments):
        site = db.execute("SELECT name,state_json FROM locations WHERE campaign_id=? AND id=?",
                          (campaign_id, arguments["to_location_id"])).fetchone()
        if site is None or not public_location(self.e._loads(site["state_json"])):
            return None
        blueprint, _route, currency, material, _work = planner.project_terms_db(db, campaign_id, scope, arguments)
        costs = [{"kind": "currency", "key": blueprint["currency"]["key"], "amount": currency},
                 {"kind": "inventory", "key": blueprint["material"]["item_id"], "amount": material},
                 {"kind": "labor", "key": blueprint["labor"]["occupation"], "amount": blueprint["labor"]["amount"]}]
        if not self._funded_db(db, campaign_id, scope, costs):
            return None
        return {"name": f"{blueprint['name']} to {site['name']}", "service_kind": "road",
                "capacity": blueprint["economy"]["capacity_qty_per_day"], "costs": costs}

    def _service_details_db(self, db, campaign_id, scope, candidate):
        blueprint = next(
            bp for bp in scope["policy"]["blueprints"] if bp["id"] == candidate["arguments"]["blueprint_id"]
        )
        costs = [
            {"kind": "currency", **blueprint["currency"]},
            {"kind": "inventory", "key": blueprint["material"]["item_id"], "amount": blueprint["material"]["amount"]},
            {"kind": "labor", "key": blueprint["labor"]["occupation"], "amount": blueprint["labor"]["amount"]},
        ]
        if not self._can_start_db(db, campaign_id, scope, blueprint, costs):
            return None
        evidence = reconstruction_evidence_db(db, campaign_id, scope["location_id"], scope["faction_id"], blueprint["service_kind"])
        if evidence is not None:
            return {"name": f"Rebuild {blueprint['name']}", "service_kind": "reconstruction", "capacity": blueprint["capacity"],
                    "costs": costs, "reconstruction": evidence}
        return {"name": blueprint["name"], "service_kind": blueprint["service_kind"], "capacity": blueprint["capacity"], "costs": costs}

    @staticmethod
    def _founding_details(policy):
        founding = policy["founding"]
        costs = [
            {"kind": "currency", **founding["currency"]},
            {"kind": "inventory", "key": founding["supplies"]["item_id"], "amount": founding["supplies"]["amount"]},
            {"kind": "labor", "key": founding["labor"]["occupation"], "amount": founding["labor"]["amount"]},
            {"kind": "manpower", "key": "settlers", "amount": policy["colonist_count"]},
        ]
        if policy["viability"] is not None:
            material = policy["viability"]["construction_material"]
            costs.append({"kind": "inventory", "key": material["item_id"], "amount": material["amount"]})
        return {"name": "New Settlement", "service_kind": "founding", "capacity": policy["colonist_count"], "costs": costs}
