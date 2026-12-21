"""Civic petitions, counteroffers and enforceable treaty access."""

from datetime import datetime, timedelta

import pytest
from test_civic_policy import _payload
from test_civic_projects import _accept_office, _civic, _options, _result, _world
from test_civilization_settlement_planning import START
from test_justice_kernel import POLICY
from test_major_warfare_connection import _public_action, _select_character

from standalone_civilization import CIVIC, civilization_options
from world_engine import WorldEngine
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.justice import JusticeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.simulation import SimulationKernel


def test_resident_petition_opens_authored_bill_for_actual_officeholder(tmp_path):
    engine = _world(tmp_path)
    politics, org = PoliticsKernel(engine), OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.set_jurisdiction_db(db, "c", "town", authority_faction_id="owner", law_profile={},
                                    enforcement_capacity=1, revision=revision)
        JusticeKernel(engine)._configure_policy_db(db, "c", {"location_id": "town", "policy": POLICY}, revision)
    profile = org.get_profile("c", "owner")
    org.save_profile("c", "owner", kind=profile["kind"], visibility=profile["visibility"],
        objectives=profile["objectives"], state={**profile["state"], "civic_legislation": [
            {"id": "petition-limit", "location_id": "town", "max_restitution": 25, "requires_petition": True},
        ]})

    _accept_office(engine)
    assert not _options(engine, "no-support-yet").get("policies")
    _select_character(engine, "other-player")
    choice, = civilization_options(engine, "c", "other-player", "town", {CIVIC})
    assert choice["parameters"]["action"] == "petition"
    filed = _result(_civic(engine, choice["parameters"], "file-petition", "other-player"))
    assert filed["status"] == "filed"
    engine = WorldEngine(tmp_path / "world.sqlite3")
    assert _civic(engine, choice["parameters"], "file-petition", "other-player")["idempotent_replay"]
    assert _civic(engine, choice["parameters"], "duplicate-petition", "other-player")["status"] != "completed"
    with engine._db() as db:
        assert JusticeKernel(engine)._policy_db(db, "c", "town")["max_restitution"] == 100
        assert db.execute("SELECT COUNT(*) FROM player_civic_petitions WHERE campaign_id='c'").fetchone()[0] == 1
    _select_character(engine, "hero")
    bill, = _options(engine, "petition-enabled-law")["policies"]
    assert bill["action"] == "enact_law"
    _select_character(engine, "other-player")
    assert _civic(engine, _payload(bill), "unselected-office", "other-player")["status"] != "completed"
    _select_character(engine, "hero")
    assert _result(_civic(engine, _payload(bill), "vote-on-petition"))["max_restitution"] == 25


def test_counteroffer_alliance_and_access_use_live_politics_and_travel(tmp_path):
    engine = _world(tmp_path)
    _accept_office(engine)
    engine.upsert_location("c", "border", "Border Gate", state={"civic_border_access": True})
    engine.save_location_link("c", "town", "border", 1)
    engine.upsert_npc("c", "envoy", "Envoy", location="border", hp=10, max_hp=10, faction_id="other")
    engine.upsert_faction("c", "other", "Other", region="border", leader_id="envoy")
    politics, org = PoliticsKernel(engine), OrganizationKernel(engine)
    end = (START + timedelta(days=3)).isoformat()
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        stamp = {"revision": revision, "world_time": START.isoformat()}
        org._save_profile_db(db, "c", "other", kind="polity", visibility="public", state={"civilization_polity": {
            "contract": POLITY_CONTRACT, "founding_location_id": "border", "government_role_id": "envoy",
        }}, **stamp)
        org._save_role_db(db, "c", "other", "envoy", title="Envoy", rank=100, succession_enabled=True,
                          state={"government": True}, **stamp)
        org._set_membership_db(db, "c", "other", "npc", "envoy", eligible_role_ids=["envoy"], **stamp)
        org._assign_role_db(db, "c", "other", "envoy", "npc", "envoy", **stamp)
        politics.set_control_db(db, "c", "border", "other", reason="Fixture control", revision=revision, when=START)
        politics.add_grievance_db(db, "c", "war-cause", aggrieved_faction_id="owner", against_faction_id="other",
            grievance_type="border_dispute", severity=1, source_kind="fixture", source_id="border", revision=revision, when=START)
        for kind, terms in (
            ("trade", {"obligations": [{"obligation_type": "payment", "debtor_faction_id": "owner",
                "beneficiary_faction_id": "other", "amount": 5, "resource_kind": "currency", "resource_key": "gp",
                "due_world_time": end}]}),
            ("alliance", {"clauses": [{"type": "non_aggression", "terms": {}}], "end_world_time": end}),
            ("access", {"clauses": [{"type": "entry_access", "terms": {"location_id": "border",
                "grantor_faction_id": "other", "grantee_faction_id": "owner"}}], "end_world_time": end}),
        ):
            politics.create_proposal_db(db, "c", f"offer-{kind}", proposer_faction_id="other", recipient_faction_id="owner",
                proposal_type=kind, terms=terms, visibility="private" if kind == "trade" else "public",
                revision=revision, when=START)

    assert not engine.route_locations_for_actor("c", "character", "hero", "town", "border")["reachable"]
    assert _public_action(engine, "hero", {"destination": "border"}, "closed-border", capability="actor.move")["status"] != "completed"
    choices = _options(engine, "treaties")["policies"]
    counter = next(offer for offer in choices if offer["name"].startswith("Counter"))
    old_trade = next(offer for offer in choices if offer["name"].startswith("Accept") and "5 gp" in offer["summary"])
    accepted = {kind: next(offer for offer in choices if offer["name"].startswith("Accept") and fragment in offer["summary"])
                for kind, fragment in (("access", "may enter"), ("alliance", "while allied"))}
    counter_result = _result(_civic(engine, _payload(counter), "counter-trade"))
    assert counter_result["status"] == "countered"
    assert _civic(engine, _payload(old_trade), "old-terms")["status"] != "completed"
    with engine._db() as db:
        pending = politics._proposal_db(db, "c", counter_result["proposal_id"])
        assert (pending["proposer_faction_id"], pending["recipient_faction_id"], pending["visibility"]) == ("owner", "other", "private")
        assert pending["status"] == "pending" and pending["counter_of_id"] == "offer-trade"
        assert pending["terms"]["obligations"][0]["due_world_time"] == (START + timedelta(days=4)).isoformat()
    for kind, offer in accepted.items():
        assert _result(_civic(engine, _payload(offer), f"accept-{kind}"))["status"] == "accepted"
    assert _civic(engine, _payload(counter), "counter-trade")["idempotent_replay"]
    assert _civic(engine, _payload(counter), "stale-counter")["status"] != "completed"

    assert not engine.route_locations_for_actor("c", "character", "other-player", "town", "border")["reachable"]
    assert _public_action(engine, "hero", {"destination": "border"}, "agreed-entry", capability="actor.move")["status"] == "completed"
    with pytest.raises(ValueError, match="active alliance"), engine._write_db() as db:
        politics.declare_war_db(db, "c", "blocked-war", attacker_faction_id="owner", defender_faction_id="other",
            casus_belli_kind="grievance", casus_belli_id="war-cause", goals=["Resolve the dispute"],
            revision=engine._next_revision(db, "c"), when=START)
    elapsed = SimulationKernel(engine).advance("c", 3 * 1440, reason="Observe the agreement expiry")
    assert not engine.route_locations_for_actor("c", "character", "hero", "town", "border")["reachable"]
    assert engine.route_locations_for_actor("c", "character", "hero", "border", "town")["reachable"]
    with engine._write_db() as db:
        war = politics.declare_war_db(db, "c", "after-expiry", attacker_faction_id="owner", defender_faction_id="other",
            casus_belli_kind="grievance", casus_belli_id="war-cause", goals=["Resolve the dispute"],
            revision=engine._next_revision(db, "c"), when=datetime.fromisoformat(elapsed["world_time"]))
        assert war["status"] == "active"


def test_frontier_transfer(tmp_path):
    engine = _world(tmp_path)
    _accept_office(engine)
    engine.upsert_location("c", "border", "Border Gate", state={"civic_border_access": True})
    engine.save_location_link("c", "town", "border", 1)
    engine.upsert_npc("c", "envoy", "Envoy", location="border", hp=10, max_hp=10, faction_id="other")
    engine.upsert_faction("c", "other", "Other", region="border", leader_id="envoy")
    politics, org = PoliticsKernel(engine), OrganizationKernel(engine)
    engine.upsert_location("c", "post", "Outpost", state={"negotiable_frontier": True})
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        stamp = {"revision": revision, "world_time": START.isoformat()}
        org._save_profile_db(db, "c", "other", kind="polity", visibility="public", state={"civilization_polity": {
            "contract": POLITY_CONTRACT, "founding_location_id": "border", "government_role_id": "envoy",
        }}, **stamp)
        org._save_role_db(db, "c", "other", "envoy", title="Envoy", rank=100, succession_enabled=True,
                          state={"government": True}, **stamp)
        org._set_membership_db(db, "c", "other", "npc", "envoy", eligible_role_ids=["envoy"], **stamp)
        org._assign_role_db(db, "c", "other", "envoy", "npc", "envoy", **stamp)
        politics.set_control_db(db, "c", "border", "other", reason="Fixture control", revision=revision, when=START)
        politics.set_control_db(db, "c", "post", "other", reason="Frontier", revision=revision, when=START)
        politics.create_proposal_db(db, "c", "border-offer", proposer_faction_id="other", recipient_faction_id="owner",
            proposal_type="border_transfer", visibility="public", revision=revision, when=START,
            terms={"clauses": [{"type": "border_transfer", "terms": {"location_id": "post", "control_revision": revision}}]})
    policy = next(p for p in _options(engine, "find-post")["policies"] if p["name"].startswith("Accept"))
    assert "Outpost" in policy["summary"]
    assert _result(_civic(engine, _payload(policy), "transfer"))["status"] == "accepted"
    assert _civic(engine, _payload(policy), "transfer")["idempotent_replay"]
    with engine._db() as db:
        assert db.execute("SELECT controller_faction_id FROM politics_territorial_control WHERE campaign_id='c' AND location_id='post'").fetchone()[0] == "owner"
