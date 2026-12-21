"""Bounded civic votes over live jurisdiction laws and Politics proposals."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import datetime, timedelta

from .civilization import _json
from .civilization_polities import CivilizationPolityKernel
from .justice import JusticeKernel
from .politics import PoliticsKernel, _utc
from .public_visibility import PERSON_STATS_SQL, public_visibility_sql
from .public_visibility import public_location


class CivicPolicyKernel:
    def __init__(self, engine):
        self.e = engine
        self.polity = CivilizationPolityKernel(engine)
        self.politics = PoliticsKernel(engine)
        self.justice = JusticeKernel(engine)

    @staticmethod
    def border_access_db(db, campaign_id, actor_kind, actor_id, destination_id):
        gate = db.execute(
            """SELECT c.controller_faction_id FROM locations l
                 LEFT JOIN politics_territorial_control c ON c.campaign_id=l.campaign_id AND c.location_id=l.id
                      AND c.control>0 AND c.occupation_state='controlled'
                 WHERE l.campaign_id=? AND l.id=? AND CASE WHEN json_valid(l.state_json)
                   THEN json_type(l.state_json,'$.civic_border_access')='true' END""",
            (campaign_id, destination_id),
        ).fetchone()
        if gate is None:
            return True
        owner = gate["controller_faction_id"]
        return bool(owner and db.execute(
            """SELECT 1 FROM organization_memberships m
                 WHERE m.campaign_id=? AND m.actor_kind=? AND m.actor_id=? AND m.status='active'
                   AND (m.faction_id=? OR EXISTS (
                     SELECT 1 FROM politics_treaties t
                       JOIN politics_treaty_clauses cl ON cl.campaign_id=t.campaign_id AND cl.treaty_id=t.id
                       JOIN politics_treaty_parties a ON a.campaign_id=t.campaign_id AND a.treaty_id=t.id AND a.faction_id=?
                       JOIN politics_treaty_parties b ON b.campaign_id=t.campaign_id AND b.treaty_id=t.id AND b.faction_id=m.faction_id
                       JOIN campaigns clock ON clock.id=t.campaign_id
                       WHERE t.campaign_id=m.campaign_id AND t.treaty_type='access' AND t.status='active'
                         AND t.effective_world_time<=clock.world_time AND t.end_world_time>clock.world_time
                         AND cl.clause_type='entry_access' AND cl.status='active'
                         AND json_extract(cl.terms_json,'$.location_id')=?
                         AND json_extract(cl.terms_json,'$.grantor_faction_id')=a.faction_id
                         AND json_extract(cl.terms_json,'$.grantee_faction_id')=b.faction_id
                   )) LIMIT 1""", (campaign_id, actor_kind, actor_id, owner, owner, destination_id),
        ).fetchone())

    @staticmethod
    def active_alliance_db(db, campaign_id, faction_a, faction_b, when):
        stamp = _utc(when).isoformat()
        return db.execute(
            """SELECT 1 FROM politics_treaties t
                 JOIN politics_treaty_parties a ON a.campaign_id=t.campaign_id AND a.treaty_id=t.id AND a.faction_id=?
                 JOIN politics_treaty_parties b ON b.campaign_id=t.campaign_id AND b.treaty_id=t.id AND b.faction_id=?
                 JOIN politics_treaty_clauses cl ON cl.campaign_id=t.campaign_id AND cl.treaty_id=t.id
                 WHERE t.campaign_id=? AND t.treaty_type='alliance' AND t.status='active'
                   AND t.effective_world_time<=? AND t.end_world_time>? AND t.visibility='public'
                   AND cl.clause_type='non_aggression' AND cl.status='active' LIMIT 1""",
            (faction_a, faction_b, campaign_id, stamp, stamp),
        ).fetchone() is not None

    def _local_polity_db(self, db, campaign_id, actor_id, location_id):
        row = db.execute(
            """SELECT c.controller_faction_id AS faction_id,f.leader_id
                 FROM politics_territorial_control c
                 JOIN factions f ON f.campaign_id=c.campaign_id AND f.id=c.controller_faction_id
                 JOIN save_slots s ON s.campaign_id=c.campaign_id AND s.active_character_id=?
                 JOIN save_slot_selection sel ON sel.active_slot_id=s.slot_id AND sel.singleton_id=1
                 WHERE c.campaign_id=? AND c.location_id=? AND c.occupation_state='controlled'
                   AND c.control>0 AND s.status='active'""",
            (actor_id, campaign_id, location_id),
        ).fetchone()
        if row is None:
            return None
        faction_id = row["faction_id"]
        try:
            profile = self.polity._active_polity_db(db, campaign_id, faction_id)
        except (TypeError, ValueError):
            return None
        if profile is None:
            return None
        return faction_id, row["leader_id"], self.e._loads(profile["state_json"])

    @staticmethod
    def _holds_office_db(db, campaign_id, actor_id, faction_id, leader_id, state):
        return leader_id == actor_id and db.execute(
            """SELECT 1 FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?
                 AND holder_kind='character' AND holder_id=?""",
            (campaign_id, faction_id, state["civilization_polity"].get("government_role_id"), actor_id),
        ).fetchone() is not None

    @staticmethod
    def _offer(campaign_id, location_id, faction_id, action, title, summary, details):
        identifier = hashlib.sha256(_json([campaign_id, location_id, faction_id, action, details]).encode()).hexdigest()[:32]
        return ({"action": action, "candidate_id": f"civic:{identifier}", "faction_id": faction_id,
                 "location_id": location_id, "name": title, "summary": summary}, details)

    def _laws_db(self, db, campaign_id, location_id, faction_id, state, actor_id, office):
        bills = state.get("civic_legislation")
        if not isinstance(bills, list) or len(bills) > 16 or not bills:
            return []
        entry = db.execute(
            """SELECT j.policy_json,j.revision FROM justice_jurisdiction_policies j
                 JOIN politics_jurisdictions p ON p.campaign_id=j.campaign_id AND p.location_id=j.location_id
                 WHERE j.campaign_id=? AND j.location_id=? AND p.authority_faction_id=?""",
            (campaign_id, location_id, faction_id),
        ).fetchone()
        if entry is None:
            return []
        try:
            current = self.justice.validate_policy(self.e._loads(entry["policy_json"]))
        except (TypeError, ValueError, OverflowError):
            return []
        offers = []
        for bill in bills:
            required = {"id", "location_id", "max_restitution"}
            if (not isinstance(bill, Mapping) or not required <= set(bill) <= required | {"requires_petition", "endorsements"}
                or bill["location_id"] != location_id or not isinstance(bill.get("requires_petition", False), bool)):
                continue
            try:
                bill_id = self.e._clean_id(bill["id"])
                updated = self.justice.validate_policy({**current, "max_restitution": bill["max_restitution"]})
            except (TypeError, ValueError, OverflowError):
                continue
            old, new = current["max_restitution"], updated["max_restitution"]
            if old == new:
                continue
            details = {"bill_id": bill_id, "prior_revision": entry["revision"], "policy": updated}
            needed = bill.get("endorsements", 0)
            if type(needed) is not int or not 0 <= needed <= 10 or (needed and not bill.get("requires_petition")):
                continue
            if needed:
                details["endorsements"] = needed
            if bill.get("requires_petition"):
                digest = hashlib.sha256(_json(details).encode()).hexdigest()
                support = db.execute(
                    """SELECT 1 FROM player_civic_petitions WHERE campaign_id=? AND faction_id=?
                         AND location_id=? AND bill_digest=? AND (? OR actor_id=?) LIMIT 1""",
                    (campaign_id, faction_id, location_id, digest, office, actor_id),
                ).fetchone()
                if office and support is None:
                    continue
                if needed and support:
                    keys = (campaign_id, faction_id, location_id, digest)
                    count = db.execute("""SELECT COUNT(*) FROM player_civic_endorsements
                        WHERE campaign_id=? AND faction_id=? AND location_id=? AND bill_digest=?""", keys).fetchone()[0]
                    if count < needed:
                        if not office:
                            # Only willing local residents can sign. No attitude or hidden ID is projected.
                            signer = db.execute(f"""SELECT id,name FROM npcs n WHERE campaign_id=? AND location=?
                                AND status='alive' AND hp>0 AND attitude>=4 AND {public_visibility_sql("stats_json")}
                                AND {PERSON_STATS_SQL}
                                AND NOT EXISTS (SELECT 1 FROM player_civic_endorsements e WHERE e.campaign_id=?
                                    AND e.faction_id=? AND e.location_id=? AND e.bill_digest=? AND e.npc_id=n.id)
                                ORDER BY id LIMIT 1""", (campaign_id, location_id, *keys)).fetchone()
                            if signer:
                                offers.append(self._offer(campaign_id, location_id, faction_id, "campaign",
                                    f"Canvass {signer['name']} for the restitution bill",
                                    f"{old:g} → {new:g} {current['currency_key']} · {count}/{needed} signatures · 30 min",
                                    {"bill_digest": digest, "npc_id": signer["id"], "count": count, "needed": needed,
                                     "petitioner": actor_id}))
                        continue
                if not office:
                    if support is None:
                        offers.append(self._offer(
                            campaign_id, location_id, faction_id, "petition", "Petition to change the restitution limit",
                            f"{old:g} → {new:g} {current['currency_key']}",
                            {"bill_id": bill_id, "bill_digest": digest, "petitioner": actor_id},
                        ))
                    continue
            elif not office:
                continue
            offers.append(self._offer(
                campaign_id, location_id, faction_id, "enact_law", "Set restitution limit",
                f"{old:g} → {new:g} {current['currency_key']}",
                details,
            ))
        return offers

    def _treaty_summary(self, proposal, now):
        terms = proposal["terms"]
        if not isinstance(terms, Mapping) or set(terms) - {"name", "clauses", "obligations"} or terms.get("clauses"):
            return None
        obligations = terms.get("obligations", [])
        if not isinstance(obligations, list) or not 1 <= len(obligations) <= 8:
            return None
        parties = {proposal["proposer_faction_id"], proposal["recipient_faction_id"]}
        displays = []
        for obligation in obligations:
            if not isinstance(obligation, Mapping) or set(obligation) - {
                "obligation_type", "debtor_faction_id", "beneficiary_faction_id", "amount", "resource_kind", "resource_key", "due_world_time",
            }:
                return None
            amount = obligation.get("amount")
            key = obligation.get("resource_key")
            debtor_id = obligation.get("debtor_faction_id")
            beneficiary_id = obligation.get("beneficiary_faction_id")
            if (not isinstance(debtor_id, str) or not isinstance(beneficiary_id, str)
                or {debtor_id, beneficiary_id} != parties
                or obligation.get("obligation_type") != "payment" or obligation.get("resource_kind") != "currency"
                or not isinstance(key, str) or re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", key) is None
                or isinstance(amount, bool) or not isinstance(amount, (float, int)) or not 0 < amount <= 1_000_000):
                return None
            try:
                due = datetime.fromisoformat(obligation["due_world_time"])
                if due <= now:
                    return None
            except (KeyError, TypeError, ValueError):
                return None
            debtor = "Your polity" if obligation["debtor_faction_id"] == proposal["recipient_faction_id"] else "The other polity"
            displays.append(f"{debtor} owes {amount:g} {key} by {due.date().isoformat()}")
        return ". ".join(displays)

    def _peace_summary_db(self, db, campaign_id, proposal):
        terms = proposal["terms"]
        if (proposal["visibility"] != "public" or not isinstance(terms, Mapping)
            or set(terms) - {"war_id", "name"} or not isinstance(terms.get("war_id"), str)):
            return None
        try:
            war = self.politics._war_db(db, campaign_id, terms["war_id"])
        except KeyError:
            return None
        parties = {proposal["proposer_faction_id"], proposal["recipient_faction_id"]}
        if (war["status"] not in {"active", "armistice"}
            or {war["attacker_faction_id"], war["defender_faction_id"]} != parties
            or {row["faction_id"] for row in war["participants"]} != parties):
            return None
        return "End the current war between these two polities"

    def _agreement_summary_db(self, db, campaign_id, proposal, when):
        terms = proposal["terms"]
        if (proposal["visibility"] != "public" or not isinstance(terms, Mapping)
            or set(terms) - {"name", "clauses", "end_world_time"}):
            return None
        try:
            end = datetime.fromisoformat(terms["end_world_time"])
            if not timedelta() < end - when <= timedelta(days=365):
                return None
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
        proposer, recipient = proposal["proposer_faction_id"], proposal["recipient_faction_id"]
        if db.execute(
            """SELECT 1 FROM politics_wars w JOIN politics_war_participants a ON a.campaign_id=w.campaign_id AND a.war_id=w.id
                 JOIN politics_war_participants b ON b.campaign_id=w.campaign_id AND b.war_id=w.id
                 WHERE w.campaign_id=? AND w.status IN ('active','armistice') AND a.faction_id=? AND b.faction_id=?
                   AND a.side<>b.side LIMIT 1""", (campaign_id, proposer, recipient),
        ).fetchone():
            return None
        clauses = terms.get("clauses")
        if not isinstance(clauses, list) or len(clauses) != 1 or not isinstance(clauses[0], Mapping):
            return None
        clause = clauses[0]
        if proposal["proposal_type"] == "alliance":
            if (clause != {"type": "non_aggression", "terms": {}}
                or self.polity._active_polity_db(db, campaign_id, proposer) is None):
                return None
            return f"Neither polity can declare war against the other while allied, until {end.date().isoformat()}"
        access = clause.get("terms")
        if (set(clause) != {"type", "terms"} or clause["type"] != "entry_access" or not isinstance(access, Mapping)
            or set(access) != {"location_id", "grantor_faction_id", "grantee_faction_id"}
            or access["grantor_faction_id"] != proposer or access["grantee_faction_id"] != recipient
            or not isinstance(access["location_id"], str)):
            return None
        site = db.execute(
            """SELECT l.name,l.state_json FROM locations l JOIN politics_territorial_control c
                 ON c.campaign_id=l.campaign_id AND c.location_id=l.id
                 WHERE l.campaign_id=? AND l.id=? AND c.controller_faction_id=? AND c.occupation_state='controlled' AND c.control>0""",
            (campaign_id, access["location_id"], proposer),
        ).fetchone()
        if site is None:
            return None
        state = self.e._loads(site["state_json"])
        if not public_location(state) or state.get("civic_border_access") is not True or self.e._constructed_interior_access(state) is not None:
            return None
        return f"Members of your polity may enter {site['name'][:100]} until {end.date().isoformat()}"

    @staticmethod
    def _counter_terms(proposal):
        if proposal["counter_of_id"] is not None:
            return None
        terms = proposal["terms"]
        try:
            return {**terms, "obligations": [
                {**item, "due_world_time": (datetime.fromisoformat(item["due_world_time"]) + timedelta(days=1)).isoformat()}
                for item in terms["obligations"]
            ]}
        except (OverflowError, ValueError):
            return None

    def _cession_db(self, db, campaign_id, proposal):
        """Only unpopulated, explicitly negotiable frontier posts without a civil jurisdiction."""
        terms = proposal["terms"]
        if proposal["visibility"] != "public" or not isinstance(terms, dict) or set(terms) != {"clauses"}:
            return None
        clauses = terms["clauses"]
        if not isinstance(clauses, list) or len(clauses) != 1 or not isinstance(clauses[0], dict):
            return None
        clause = clauses[0]
        data = clause.get("terms")
        if (set(clause) != {"type", "terms"} or clause["type"] != "border_transfer"
                or not isinstance(data, dict) or set(data) != {"location_id", "control_revision"}
                or not isinstance(data["location_id"], str) or type(data["control_revision"]) is not int):
            return None
        row = db.execute("""SELECT l.id,l.name,l.state_json,c.revision FROM locations l
            JOIN politics_territorial_control c ON c.campaign_id=l.campaign_id AND c.location_id=l.id
            WHERE l.campaign_id=? AND l.id=? AND c.controller_faction_id=? AND c.control=1
            AND c.occupation_state='controlled' AND c.war_id IS NULL
            AND NOT EXISTS (SELECT 1 FROM politics_jurisdictions j WHERE j.campaign_id=l.campaign_id AND j.location_id=l.id)
            AND NOT EXISTS (SELECT 1 FROM population_cohorts p WHERE p.campaign_id=l.campaign_id AND p.location_id=l.id)
            AND NOT EXISTS (SELECT 1 FROM npcs n WHERE n.campaign_id=l.campaign_id AND n.location=l.id)
            AND NOT EXISTS (SELECT 1 FROM characters a WHERE a.campaign_id=l.campaign_id AND a.location=l.id)
            """, (campaign_id, data["location_id"], proposal["proposer_faction_id"])).fetchone()
        if not row or row["revision"] != data["control_revision"]:
            return None
        state = self.e._loads(row["state_json"])
        if (not public_location(state) or state.get("negotiable_frontier") is not True
                or self.e._constructed_interior_access(state) is not None):
            return None
        return row

    def _diplomacy_db(self, db, campaign_id, location_id, faction_id, when):
        rows = db.execute(
            """SELECT p.id,f.name AS proposer_name FROM politics_proposals p
                 JOIN factions f ON f.campaign_id=p.campaign_id AND f.id=p.proposer_faction_id
                 WHERE p.campaign_id=? AND p.recipient_faction_id=? AND p.status='pending'
                   AND (p.expires_world_time IS NULL OR p.expires_world_time>?)
                 ORDER BY p.id LIMIT 16""", (campaign_id, faction_id, when.isoformat()),
        ).fetchall()
        offers = []
        for row in rows:
            proposal = self.politics._proposal_db(db, campaign_id, row["id"])
            peace = proposal["proposal_type"] == "peace"
            agreement = proposal["proposal_type"] in {"access", "alliance"}
            frontier = proposal["proposal_type"] == "border_transfer"
            if frontier:
                post = self._cession_db(db, campaign_id, proposal)
                if post is None:
                    continue
                summary = f"Permanent transfer of territorial control over {post['name']} to your polity"
            elif peace:
                summary = self._peace_summary_db(db, campaign_id, proposal)
            elif agreement:
                summary = self._agreement_summary_db(db, campaign_id, proposal, when)
            else:
                summary = self._treaty_summary(proposal, when)
            if summary is None:
                continue
            details = {"proposal_id": proposal["id"], "proposal_revision": proposal["revision"],
                       "terms": proposal["terms"], "peace": peace}
            if frontier:
                details["frontier"] = post["id"]
            for response, title in (("accept", "Accept"), ("reject", "Reject")):
                offers.append(self._offer(
                    campaign_id, location_id, faction_id, "negotiate",
                    f"{title} agreement with {row['proposer_name'][:100]}", summary, {**details, "response": response},
                ))
            if not (peace or agreement or frontier) and (counter := self._counter_terms(proposal)) is not None:
                offers.append(self._offer(
                    campaign_id, location_id, faction_id, "negotiate",
                    f"Counter agreement with {row['proposer_name'][:100]}",
                    f"Move the payment deadlines back one day. {self._treaty_summary({**proposal, 'terms': counter}, when)}",
                    {**details, "response": "counter", "counter_terms": counter, "expires": proposal["expires_world_time"]},
                ))
        return offers

    def offers_db(self, db, campaign_id, actor_id, location_id, when):
        authority = self._local_polity_db(db, campaign_id, actor_id, location_id)
        if authority is None:
            return []
        faction_id, leader_id, state = authority
        office = self._holds_office_db(db, campaign_id, actor_id, faction_id, leader_id, state)
        laws = self._laws_db(db, campaign_id, location_id, faction_id, state, actor_id, office)
        return laws + self._diplomacy_db(db, campaign_id, location_id, faction_id, when) if office else laws

    def execute_db(self, db, campaign_id, actor_id, offer, details, command_id, when, revision):
        location_id, faction_id = offer["location_id"], offer["faction_id"]
        result = {}
        if offer["action"] == "petition":
            db.execute(
                """INSERT INTO player_civic_petitions(campaign_id,faction_id,location_id,bill_digest,actor_id,revision,world_time)
                     VALUES(?,?,?,?,?,?,?)""",
                (campaign_id, faction_id, location_id, details["bill_digest"], actor_id, revision, when.isoformat()),
            )
            result = {"status": "filed"}
        elif offer["action"] == "campaign":
            db.execute("INSERT INTO player_civic_endorsements VALUES(?,?,?,?,?,?)",
                       (campaign_id, faction_id, location_id, details["bill_digest"], details["npc_id"], revision))
            result = {"status": "endorsed", "endorsements": details["count"] + 1, "required": details["needed"]}
        elif offer["action"] == "enact_law":
            self.justice._configure_policy_db(db, campaign_id, {"location_id": location_id, "policy": details["policy"]}, revision)
            self.e._insert_event(db, campaign_id, revision, "civic_law_enacted", "The local restitution limit changed.",
                                 region=location_id, actor_id=actor_id, payload={"location_id": location_id,
                                 "max_restitution": details["policy"]["max_restitution"], "currency_key": details["policy"]["currency_key"]})
            result = {"status": "enacted", "max_restitution": details["policy"]["max_restitution"]}
        elif details["peace"] and details["response"] == "accept":
            treaty_id = f"civictreaty:{command_id[-32:]}"
            self.politics.make_peace_db(db, campaign_id, details["terms"]["war_id"], treaty_id=treaty_id,
                                       clauses=[], obligations=[], revision=revision, when=when)
            db.execute(
                """UPDATE politics_proposals SET status='accepted',responded_world_time=?,treaty_id=?,revision=?,updated_at=?
                     WHERE campaign_id=? AND id=?""",
                (when.isoformat(), treaty_id, revision, self.e._now(), campaign_id, details["proposal_id"]),
            )
            db.execute("UPDATE politics_treaties SET source_proposal_id=? WHERE campaign_id=? AND id=?",
                       (details["proposal_id"], campaign_id, treaty_id))
            result = {"status": "accepted", "treaty_id": treaty_id}
        else:
            counter_id = f"civiccounter:{command_id[-32:]}" if details["response"] == "counter" else None
            settled = self.politics.respond_proposal_db(
                db, campaign_id, details["proposal_id"], responder_faction_id=faction_id,
                response=details["response"], revision=revision, when=when,
                treaty_id=f"civictreaty:{command_id[-32:]}",
                counter_id=counter_id, counter_terms=details.get("counter_terms"),
            )
            result = {"status": settled["proposal"]["status"]}
            if details["response"] == "accept":
                result["treaty_id"] = settled["result"]["id"]
                if "frontier" in details:
                    self.politics.set_control_db(db, campaign_id, details["frontier"], faction_id,
                        reason="Agreed frontier transfer", revision=revision, when=when,
                        metadata={"treaty_id": result["treaty_id"]})
            elif counter_id is not None:
                db.execute("UPDATE politics_proposals SET expires_world_time=? WHERE campaign_id=? AND id=?",
                           (details["expires"] or (when + timedelta(days=7)).isoformat(), campaign_id, counter_id))
                result["proposal_id"] = counter_id
        return result
