"""Public civic approval over the real settlement planning and office owners."""

from datetime import timedelta

from test_civilization_settlement_planning import START, _fixture, _scope
from test_major_warfare_connection import _public_action, _select_character

from standalone_civilization import CIVIC, OFFICE, civilization_options
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel


def _world(tmp_path):
    engine = _fixture(tmp_path)
    engine.upsert_npc("c", "incumbent", "Incumbent", location="town", hp=10, max_hp=10, faction_id="owner")
    engine.upsert_faction("c", "owner", "Owner", region="town", leader_id="incumbent")
    for actor in ("hero", "other-player"):
        engine.upsert_character("c", actor, actor, location="town", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    org = OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        stamp = {"revision": revision, "world_time": START.isoformat()}
        org._save_profile_db(
            db, "c", "owner", kind="polity", visibility="public",
            state={"civilization_polity": {
                "contract": POLITY_CONTRACT, "founding_location_id": "town", "government_role_id": "steward",
            }}, **stamp,
        )
        org._save_role_db(
            db, "c", "owner", "steward", title="Steward", rank=100, succession_enabled=True,
            state={"government": True}, **stamp,
        )
        org._set_membership_db(db, "c", "owner", "npc", "incumbent", eligible_role_ids=["steward"], **stamp)
        org._assign_role_db(db, "c", "owner", "steward", "npc", "incumbent", **stamp)
        CivilizationKernel(engine).configure_scope_db(db, "c", _scope(), revision=revision, when=START)
        register_organization_office_setup_db(engine, db, "c", {
            "contract": ORGANIZATION_OFFICE_SETUP_VERSION,
            "policy_id": "town-appointment",
            "faction_id": "owner",
            "role_id": "steward",
            "objective_id": "appoint-hero",
            "incumbent_npc_id": "incumbent",
            "recipient_id": "hero",
            "source_region": "town",
            "terms_summary": "Accept appointment as Steward.",
            "offer_lifetime_hours": 72,
            "objective_priority": 100,
            "base_utility": 100,
        }, revision=revision, world_time=START)
        AgencyKernel(engine).step_db(db, "c", revision, START, lambda *a, **kw: None)
    return engine


def _civic(engine, parameters, key, actor="hero"):
    return _public_action(engine, actor, parameters, key, capability=CIVIC)


def _result(response):
    assert response["status"] == "completed", response
    return response["steps"][0]["result"]


def _options(engine, key, actor="hero"):
    return _result(_civic(engine, {"action": "options"}, key, actor))


def _accept_office(engine):
    options = _result(_public_action(engine, "hero", {"action": "options"}, "office-options", capability=OFFICE))
    offer, = options["offers"]
    accepted = _result(_public_action(engine, "hero", {
        "action": "respond", "offer_id": offer["offer_id"], "response": "accept",
    }, "accept-office", capability=OFFICE))
    assert accepted["status"] == "accepted"


def _approval(offer):
    return {"action": "approve_project", "faction_id": offer["faction_id"], "candidate_id": offer["candidate_id"]}


def _ledger(engine):
    with engine._db() as db:
        return tuple(db.execute(sql).fetchone()[0] for sql in (
            "SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
            "SELECT qty FROM inventories WHERE campaign_id='c' AND owner_kind='location' AND owner_id='town' AND item_id='timber'",
            "SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'",
            "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c' AND purpose_kind='project'",
        ))


def test_appointed_leader_starts_real_project_and_replay_never_recharges(tmp_path):
    engine = _world(tmp_path)
    assert not _options(engine, "ordinary-character").get("projects")
    _accept_office(engine)
    before = engine.get_campaign("c")
    offer, = _options(engine, "officeholder")["projects"]
    assert engine.get_campaign("c") == before
    assert offer["name"] == "Watch Post"
    assert offer["costs"] == [
        {"kind": "currency", "key": "gp", "amount": 5},
        {"kind": "inventory", "key": "timber", "amount": 2},
        {"kind": "labor", "key": "general", "amount": 4},
    ]
    choice, = civilization_options(engine, "c", "hero", "town", {CIVIC})
    assert choice["capability"] == CIVIC and choice["parameters"] == _approval(offer)
    assert "Watch Post" in choice["label"] and "5 gp" in choice["label"]
    approved = _civic(engine, choice["parameters"], "approve-watch")
    result = _result(approved)
    assert (result["success"], result["project_status"], result["duration_minutes"]) == (True, "active", 0)
    assert _ledger(engine) == (95, 18, 1, 3)
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(db, "c", result["project_id"])
        assert {item["status"] for item in project["commitments"]} == {"reserved"}

    reopened = WorldEngine(tmp_path / "world.sqlite3")
    replay = _civic(reopened, _approval(offer), "approve-watch")
    assert replay["idempotent_replay"] is True
    assert _result(replay) == result
    assert not _options(reopened, "already-funded").get("projects")
    assert _civic(reopened, _approval(offer), "approve-watch-again")["status"] != "completed"
    assert _ledger(reopened) == (95, 18, 1, 3)

    # The civilization boundary sees the existing project. The normal
    # project step completes it using its original commitments.
    with reopened._write_db() as db:
        revision = reopened._next_revision(db, "c")
        due = START + timedelta(days=1)
        tally = CivilizationKernel(reopened).step_db(db, "c", revision, due)
        assert tally["executed"] == 0
        PopulationKernel(reopened).step_db(db, "c", revision, due)
        tally = PoliticsKernel(reopened).step_db(db, "c", revision, due)
        assert tally["projects_completed"] == 1
        completed = PoliticsKernel(reopened).get_project_db(db, "c", result["project_id"])
        assert completed["status"] == "completed"


def test_live_selection_control_and_real_stock_gate_project_approval(tmp_path):
    engine = _world(tmp_path)
    _accept_office(engine)
    offer, = _options(engine, "initial-quote")["projects"]
    payload = _approval(offer)

    _select_character(engine, "other-player")
    assert not _options(engine, "different-player", "other-player").get("projects")
    baseline = engine.get_campaign("c")
    assert _civic(engine, payload, "selected-actor-cannot-use-other-office", "other-player")["status"] != "completed"
    assert _civic(engine, payload, "officeholder-is-not-selected")["status"] != "completed"
    assert engine.get_campaign("c") == baseline
    assert _ledger(engine) == (100, 20, 0, 0)

    _select_character(engine, "hero")
    with engine._write_db() as db:
        db.execute("UPDATE politics_territorial_control SET occupation_state='contested' WHERE campaign_id='c' AND location_id='town'")
    assert not _options(engine, "contested-town").get("projects")
    assert _civic(engine, payload, "cannot-approve-contested")["status"] != "completed"
    assert _ledger(engine) == (100, 20, 0, 0)

    with engine._write_db() as db:
        db.execute("UPDATE politics_territorial_control SET occupation_state='controlled' WHERE campaign_id='c' AND location_id='town'")
        db.execute("UPDATE inventories SET qty=1 WHERE campaign_id='c' AND owner_kind='location' AND owner_id='town' AND item_id='timber'")
    baseline = engine.get_campaign("c")
    assert not _options(engine, "not-enough-timber").get("projects")
    assert _civic(engine, payload, "stale-stock-at-approval")["status"] != "completed"
    assert engine.get_campaign("c") == baseline
    assert _ledger(engine) == (100, 1, 0, 0)
