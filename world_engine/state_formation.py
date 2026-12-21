"""Civic decisions over canonical polities, treaties, and faction relations."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import timedelta

from .civic_policy import CivicPolicyKernel
from .civilization import MAX_POLICY_BYTES, _json
from .civilization_polities import CivilizationPolityKernel
from .economy import EconomyKernel
from .politics import PoliticsKernel, _utc
from .public_visibility import public_location
from .world_systems import WorldSystemsKernel

STATE_ACTIONS = frozenset({"establish_state", "accept_dependency", "recognize_rivalry"})


def reconstruction_evidence_db(db, campaign_id, location_id, faction_id, service_kind):
    """Bind a replacement to a destroyed service and the local concluded war."""
    row = db.execute(
        """SELECT s.id AS replaces_service_id,w.id AS war_id FROM town_services s
             JOIN politics_control_events e ON e.campaign_id=s.campaign_id AND e.location_id=s.location_id
             JOIN politics_wars w ON w.campaign_id=e.campaign_id AND w.id=e.war_id
             JOIN politics_war_participants party ON party.campaign_id=w.campaign_id AND party.war_id=w.id AND party.faction_id=?
             WHERE s.campaign_id=? AND s.location_id=? AND s.kind=? AND w.status='ended' AND w.peace_treaty_id IS NOT NULL
               AND CASE WHEN json_valid(s.state_json) THEN json_type(s.state_json,'$.active')='false'
                   AND json_type(s.state_json,'$.construction.receipt_id')='text'
                   AND json_extract(s.state_json,'$.destroyed_world_time') BETWEEN w.started_world_time AND w.ended_world_time END
               AND NOT EXISTS (SELECT 1 FROM politics_projects p WHERE p.campaign_id=s.campaign_id AND p.location_id=s.location_id
                   AND p.status IN ('planned','active','completed') AND CASE WHEN json_valid(p.metadata_json) THEN
                   json_extract(p.metadata_json,'$.civic_reconstruction.replaces_service_id')=s.id END)
             ORDER BY w.ended_world_time DESC,s.id,w.id LIMIT 1""", (faction_id, campaign_id, location_id, service_kind),
    ).fetchone()
    return dict(row) if row else None


class StateFormationKernel:
    def __init__(self, engine):
        self.e = engine
        self.civic = CivicPolicyKernel(engine)
        self.polity = CivilizationPolityKernel(engine)
        self.politics = PoliticsKernel(engine)
        self.economy = EconomyKernel(engine)

    def _funding(self, raw):
        currency = self.e._clean_id(raw["currency_key"])
        amount = raw["amount"]
        if (currency != raw["currency_key"] or isinstance(amount, bool)
            or not isinstance(amount, (float, int)) or not 0 < amount <= 1_000_000):
            raise ValueError("invalid civic funding")
        return currency, amount

    def _state_offers_db(self, db, campaign_id, faction_id, location_id, when):
        rows = db.execute(
            """SELECT s.*,f.name,f.state_json AS faction_state,l.state_json AS location_state
                 FROM civilization_scopes s JOIN factions f ON f.campaign_id=s.campaign_id AND f.id=s.faction_id
                 JOIN locations l ON l.campaign_id=s.campaign_id AND l.id=s.location_id
                 WHERE s.campaign_id=? AND s.domain='strategy' AND s.enabled=1 AND s.faction_id<>? AND s.location_id<>?
                   AND CASE WHEN json_valid(f.state_json) THEN
                       json_extract(f.state_json,'$.civic_state_sponsor.faction_id')=?
                       AND json_extract(f.state_json,'$.civic_state_sponsor.location_id')=? END
                 ORDER BY s.id LIMIT 16""", (campaign_id, faction_id, location_id, faction_id, location_id),
        ).fetchall()
        offers = []
        for row in rows:
            try:
                if not public_location(self.e._loads(row["location_state"])):
                    continue
                consent = self.e._loads(row["faction_state"])["civic_state_sponsor"]
                if set(consent) != {"faction_id", "location_id", "currency_key", "amount"}:
                    continue
                currency, amount = self._funding(consent)
                if self.politics.available_resource_db(db, campaign_id, "currency", currency, "faction", faction_id) < amount:
                    continue
                policy = self.e._loads(row["policy_json"])
                if (not isinstance(policy, Mapping) or set(policy) != {"polity"}
                    or hashlib.sha256(_json(policy, limit=MAX_POLICY_BYTES).encode()).hexdigest() != row["policy_digest"]
                    or policy["polity"].get("command_mode", "autonomous") != "player"):
                    continue
                scope = {"id": row["id"], "domain": "strategy", "faction_id": row["faction_id"],
                         "location_id": row["location_id"], "policy": policy["polity"]}
                candidate = next((item for item in self.polity.propose_player_db(db, campaign_id, scope, when)
                                  if item["kind"] == "polity.found" and item["arguments"]["visibility"] == "public"), None)
                if candidate is None:
                    continue
                offers.append(self.civic._offer(campaign_id, location_id, faction_id, "establish_state", f"Recognize {row['name'][:100]}",
                    f"Establish its authored government. Your polity contributes {amount:g} {currency}.",
                    {"scope": scope, "candidate": candidate, "currency": currency, "amount": amount,
                     "generation": row["generation"]}))
            except (KeyError, ValueError, PermissionError, TypeError, AttributeError):
                continue
        return offers

    def _active_dependencies_db(self, db, campaign_id, when):
        rows = db.execute(
            """SELECT json_extract(c.terms_json,'$.dependent_faction_id') AS dependent,
                      json_extract(c.terms_json,'$.patron_faction_id') AS patron
                 FROM politics_treaties t JOIN politics_treaty_clauses c ON c.campaign_id=t.campaign_id AND c.treaty_id=t.id
                 WHERE t.campaign_id=? AND t.treaty_type='dependency' AND t.status='active'
                   AND t.effective_world_time<=? AND t.end_world_time>?
                   AND c.clause_type='protected_dependency' AND c.status='active' AND json_valid(c.terms_json)
                 LIMIT 129""", (campaign_id, when.isoformat(), when.isoformat()),
        ).fetchall()
        dependencies = {row["dependent"]: row["patron"] for row in rows}
        if len(rows) > 128 or len(dependencies) != len(rows) or None in dependencies or None in dependencies.values():
            return None
        return dependencies

    def _dependency_offers_db(self, db, campaign_id, faction_id, location_id, when):
        dependencies = self._active_dependencies_db(db, campaign_id, when)
        if dependencies is None or faction_id in dependencies or faction_id in dependencies.values():
            return []
        rows = db.execute(
            """SELECT p.id,f.name FROM politics_proposals p JOIN factions f ON f.campaign_id=p.campaign_id AND f.id=p.proposer_faction_id
                 WHERE p.campaign_id=? AND p.recipient_faction_id=? AND p.status='pending' AND p.visibility='public'
                   AND p.proposal_type='dependency' AND (p.expires_world_time IS NULL OR p.expires_world_time>?)
                 ORDER BY p.id LIMIT 16""", (campaign_id, faction_id, when.isoformat()),
        ).fetchall()
        offers = []
        for row in rows:
            try:
                proposal = self.politics._proposal_db(db, campaign_id, row["id"])
                terms, patron = proposal["terms"], proposal["proposer_faction_id"]
                if patron in dependencies or self.polity._active_polity_db(db, campaign_id, patron) is None:
                    continue
                if db.execute(
                    """SELECT 1 FROM faction_relations WHERE campaign_id=? AND faction_a=?
                         AND faction_b=? AND stance='rival'""", (campaign_id, *sorted((patron, faction_id))),
                ).fetchone():
                    continue
                if db.execute(
                    """SELECT 1 FROM politics_wars w JOIN politics_war_participants a ON a.campaign_id=w.campaign_id AND a.war_id=w.id
                         JOIN politics_war_participants b ON b.campaign_id=w.campaign_id AND b.war_id=w.id
                         WHERE w.campaign_id=? AND w.status IN ('active','armistice') AND a.faction_id=? AND b.faction_id=?
                           AND a.side<>b.side LIMIT 1""", (campaign_id, faction_id, patron),
                ).fetchone():
                    continue
                if not isinstance(terms, Mapping) or not {"clauses", "obligations", "end_world_time"} <= set(terms) <= {
                    "name", "clauses", "obligations", "end_world_time",
                }:
                    continue
                if terms["clauses"] != [{"type": "protected_dependency", "terms": {
                    "dependent_faction_id": faction_id, "patron_faction_id": patron,
                }}] or not isinstance(terms["obligations"], list) or len(terms["obligations"]) != 1:
                    continue
                tribute = terms["obligations"][0]
                if (not isinstance(tribute, Mapping) or set(tribute) != {"obligation_type", "debtor_faction_id",
                    "beneficiary_faction_id", "resource_kind", "resource_key", "amount", "due_world_time"}
                    or tribute["obligation_type"] != "tribute" or tribute["resource_kind"] != "currency"
                    or tribute["debtor_faction_id"] != faction_id or tribute["beneficiary_faction_id"] != patron):
                    continue
                ending = _utc(terms["end_world_time"])
                if not when < _utc(tribute["due_world_time"]) <= ending <= when + timedelta(days=365):
                    continue
                currency, amount = self._funding({"currency_key": tribute["resource_key"], "amount": tribute["amount"]})
                if self.politics.available_resource_db(db, campaign_id, "currency", currency, "faction", faction_id) < amount:
                    continue
                offers.append(self.civic._offer(campaign_id, location_id, faction_id, "accept_dependency", f"Accept {row['name'][:100]} as patron",
                    f"Record a dependency until {ending.date().isoformat()} and pay {amount:g} {currency} tribute now.",
                    {"proposal_id": row["id"], "revision": proposal["revision"], "terms": terms, "patron": patron,
                     "currency": currency, "amount": amount}))
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                continue
        return offers

    def _rivalry_offers_db(self, db, campaign_id, faction_id, location_id, when):
        dependencies = self._active_dependencies_db(db, campaign_id, when)
        if dependencies is None:
            return []
        rows = db.execute(
            """SELECT g.id,g.severity,g.against_faction_id AS rival,g.revision,f.name
                 FROM politics_grievances g JOIN factions f ON f.campaign_id=g.campaign_id AND f.id=g.against_faction_id
                 WHERE g.campaign_id=? AND g.aggrieved_faction_id=? AND g.status='active' AND g.visibility='public'
                   AND g.severity>0 AND NOT EXISTS (SELECT 1 FROM faction_relations r WHERE r.campaign_id=g.campaign_id
                     AND r.faction_a=min(g.aggrieved_faction_id,g.against_faction_id)
                     AND r.faction_b=max(g.aggrieved_faction_id,g.against_faction_id) AND r.stance='rival')
                 ORDER BY g.id LIMIT 16""", (campaign_id, faction_id),
        ).fetchall()
        offers = []
        for row in rows:
            rival = row["rival"]
            if (dependencies.get(rival) == faction_id or dependencies.get(faction_id) == rival
                or self.polity._active_polity_db(db, campaign_id, rival) is None
                or self.civic.active_alliance_db(db, campaign_id, faction_id, rival, when)):
                continue
            offers.append(self.civic._offer(campaign_id, location_id, faction_id, "recognize_rivalry", f"Recognize rivalry with {row['name'][:100]}",
                "Record rivalry in faction relations based on the existing public grievance.", dict(row)))
        return offers

    def offers_db(self, db, campaign_id, actor_id, location_id, when):
        authority = self.civic._local_polity_db(db, campaign_id, actor_id, location_id)
        if authority is None:
            return []
        faction_id, leader_id, state = authority
        if not self.civic._holds_office_db(db, campaign_id, actor_id, faction_id, leader_id, state):
            return []
        return (self._state_offers_db(db, campaign_id, faction_id, location_id, when)
                + self._dependency_offers_db(db, campaign_id, faction_id, location_id, when)
                + self._rivalry_offers_db(db, campaign_id, faction_id, location_id, when))

    def execute_db(self, db, campaign_id, actor_id, offer, details, command_id, when, revision):
        faction_id = offer["faction_id"]
        if offer["action"] == "establish_state":
            scope = details["scope"]

            def emit(event_type, summary, payload, region, event_time, **visibility):
                self.e._insert_event(db, campaign_id, revision, event_type, summary, region=region, actor_id=actor_id,
                                     payload=payload, world_time_override=event_time.isoformat(), **visibility)

            result = self.polity.execute_player_db(db, campaign_id, scope, details["candidate"], revision=revision,
                when=when, decision_key=f"civic:{command_id[-40:]}", emit=emit)
            self.economy._transfer_balance_db(db, campaign_id, "faction", faction_id, "faction", scope["faction_id"],
                                              details["currency"], details["amount"])
            return {"status": result["status"], "polity_id": scope["faction_id"],
                    "contribution": {"currency_key": details["currency"], "amount": details["amount"]}}
        if offer["action"] == "accept_dependency":
            result = self.politics.respond_proposal_db(db, campaign_id, details["proposal_id"], responder_faction_id=faction_id,
                response="accept", revision=revision, when=when, treaty_id=f"civicdependency:{command_id[-32:]}")
            treaty = result["result"]
            fulfilled = self.politics.fulfill_obligation_db(db, campaign_id, treaty["obligations"][0]["id"], revision=revision, when=when)
            return {"status": "established", "treaty_id": treaty["id"], "patron_faction_id": details["patron"],
                    "tribute_obligation_id": fulfilled["id"]}
        rival = details["rival"]
        first, second = sorted((faction_id, rival))
        prior = db.execute("SELECT state_json,tension,trust FROM faction_relations WHERE campaign_id=? AND faction_a=? AND faction_b=?",
                           (campaign_id, first, second)).fetchone()
        state = self.e._loads(prior["state_json"]) if prior else {}
        from .npc_combat import _TransactionBoundEngine

        WorldSystemsKernel(_TransactionBoundEngine(self.e, db)).save_faction_relation(
            campaign_id, faction_id, rival, stance="rival", tension=max(float(prior["tension"]) if prior else 0, details["severity"] * 100),
            trust=float(prior["trust"]) if prior else 0, state={**state, "rivalry_grievance_id": details["id"]},
        )
        self.e._insert_event(db, campaign_id, revision, "civic_rivalry_recognized", "A polity recognized a longstanding rivalry.",
                             region=offer["location_id"], actor_id=actor_id, payload={"faction_id": faction_id, "rival_faction_id": rival})
        return {"status": "recognized", "rival_faction_id": rival}
