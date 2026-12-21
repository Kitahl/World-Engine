"""Public civic law and treaty decisions use canonical owner state."""

from datetime import timedelta

import pytest
from test_civic_projects import _accept_office, _civic, _options, _result, _world
from test_civilization_settlement_planning import START
from test_justice_kernel import POLICY, _dispatch
from test_major_warfare_connection import _select_character

from standalone_civilization import CIVIC, civilization_options
from world_engine import WorldEngine
from world_engine.justice import JusticeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


def _payload(offer):
    return {key: offer[key] for key in ("action", "faction_id", "candidate_id")}


def test_law_changes_the_real_adjudication_limit(tmp_path):
    engine = _world(tmp_path)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_jurisdiction_db(db, "c", "town", authority_faction_id="owner",
            law_profile={}, enforcement_capacity=1, revision=revision)
        JusticeKernel(engine)._configure_policy_db(db, "c", {"location_id": "town", "policy": POLICY}, revision)
    organizations = OrganizationKernel(engine)
    profile = organizations.get_profile("c", "owner")
    organizations.save_profile("c", "owner", kind=profile["kind"], visibility=profile["visibility"],
        objectives=profile["objectives"], state={**profile["state"], "civic_legislation": [
            {"id": "lower-restitution", "location_id": "town", "max_restitution": 20},
        ]})
    engine.world_systems_dispatch("record_crime", "c", {"crime_id": "theft", "offender_kind": "character",
        "offender_id": "other-player", "jurisdiction": "town", "offense": "theft", "severity": 1, "evidence": 0.8})
    _dispatch(engine, "open_case", "civic-case", source_crime_id="theft", case_id="case")
    assert not _options(engine, "no-law-before-office").get("policies")
    _accept_office(engine)
    offer, = _options(engine, "view-bill")["policies"]
    assert offer["action"] == "enact_law" and offer["summary"] == "100 → 20 gp"
    payload = _payload(offer)
    assert any(choice["parameters"] == payload for choice in civilization_options(engine, "c", "hero", "town", {CIVIC}))
    _select_character(engine, "other-player")
    assert not _options(engine, "nonmember-cannot-see-law", "other-player").get("policies")
    assert _civic(engine, payload, "nonmember-cannot-enact", "other-player")["status"] != "completed"
    _select_character(engine, "hero")
    enacted = _result(_civic(engine, payload, "enact-civic-law"))
    assert enacted["status"] == "enacted" and enacted["max_restitution"] == 20
    replay = _civic(WorldEngine(tmp_path / "world.sqlite3"), payload, "enact-civic-law")
    assert replay["idempotent_replay"] and _result(replay) == enacted
    assert _civic(engine, payload, "stale-bill")["status"] != "completed"
    with pytest.raises(ValueError, match="restitution amount"):
        _dispatch(engine, "adjudicate", "over-limit", case_id="case", disposition={"kind": "restitution", "amount": 25})
    assert _dispatch(engine, "adjudicate", "in-limit", case_id="case", disposition={"kind": "restitution", "amount": 20})["status"] == "adjudicated"


def test_diplomacy_acceptance_preserves_privacy_and_has_treaty_consequences(tmp_path):
    engine = _world(tmp_path)
    _accept_office(engine)
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.create_proposal_db(db, "c", "trade-offer", proposer_faction_id="other", recipient_faction_id="owner",
            proposal_type="trade", visibility="private", terms={"name": "private-proposal-canary", "obligations": [{
                "obligation_type": "payment", "debtor_faction_id": "other", "beneficiary_faction_id": "owner",
                "resource_kind": "currency", "resource_key": "gp", "amount": 5,
                "due_world_time": (START + timedelta(days=1)).isoformat(),
            }]}, revision=revision, when=START)
        politics.add_grievance_db(db, "c", "war-cause", aggrieved_faction_id="other", against_faction_id="owner",
            grievance_type="border_dispute", severity=1, source_kind="fixture", source_id="border", revision=revision, when=START)
        politics.declare_war_db(db, "c", "border-war", attacker_faction_id="other", defender_faction_id="owner",
            casus_belli_kind="grievance", casus_belli_id="war-cause", goals=["End the dispute"], revision=revision, when=START)
        politics.create_proposal_db(db, "c", "peace-offer", proposer_faction_id="other", recipient_faction_id="owner",
            proposal_type="peace", visibility="public", terms={"war_id": "border-war"}, revision=revision, when=START)
    options = _options(engine, "diplomacy-options")["policies"]
    assert len(options) == 5 and "private-proposal-canary" not in str(options)
    assert sum("counter" in o["name"].lower() for o in options) == 1
    trade = next(option for option in options if option["name"].startswith("Accept") and "5 gp" in option["summary"])
    peace = next(option for option in options if option["name"].startswith("Accept") and "current war" in option["summary"])
    desktop = civilization_options(engine, "c", "hero", "town", {CIVIC})
    assert all(any(choice["parameters"] == _payload(offer) for choice in desktop) for offer in (trade, peace))
    _select_character(engine, "other-player")
    assert not _options(engine, "outsider-diplomacy", "other-player").get("policies")
    assert _civic(engine, _payload(trade), "outsider-trade", "other-player")["status"] != "completed"
    _select_character(engine, "hero")
    accepted = _result(_civic(engine, _payload(trade), "civic-trade"))
    assert accepted["status"] == "accepted"
    settled = _result(_civic(engine, _payload(peace), "civic-peace"))
    assert settled["status"] == "accepted"
    replay = _civic(WorldEngine(tmp_path / "world.sqlite3"), _payload(trade), "civic-trade")
    assert replay["idempotent_replay"] and _result(replay) == accepted
    assert _civic(engine, _payload(trade), "stale-trade")["status"] != "completed"
    with engine._write_db() as db:
        assert politics._war_db(db, "c", "border-war")["status"] == "ended"
        treaty = politics._treaty_db(db, "c", accepted["treaty_id"])
        assert treaty["visibility"] == "private" and treaty["obligations"][0]["amount"] == 5
        revision = engine._next_revision(db, "c")
        politics.step_db(db, "c", revision, START + timedelta(days=2))
        assert politics._treaty_db(db, "c", accepted["treaty_id"])["obligations"][0]["status"] == "violated"
