"""Exercise public approval, expiry, and completion of a real founding project."""

import json

import pytest
from test_civic_projects import _accept_office, _approval, _civic, _options, _result
from test_civilization_expansion import START, _candidate, _fixture

from standalone_civilization import CIVIC, civilization_options
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_expansion import EXPANSION_PROJECT_KIND
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.economy import EconomyKernel
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.simulation import SimulationKernel


def _world(tmp_path):
    engine, scope = _fixture(tmp_path)
    engine.upsert_npc("c", "incumbent", "Incumbent", location="home", hp=10, max_hp=10, faction_id="owner")
    engine.upsert_faction("c", "owner", "Owner", region="home", leader_id="incumbent")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    org = OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        stamp = {"revision": revision, "world_time": START.isoformat()}
        org._save_profile_db(db, "c", "owner", kind="polity", visibility="public", state={
            "civilization_polity": {
                "contract": POLITY_CONTRACT, "founding_location_id": "home", "government_role_id": "steward",
            },
        }, **stamp)
        org._save_role_db(db, "c", "owner", "steward", title="Steward", rank=100, succession_enabled=True,
                          state={"government": True}, **stamp)
        org._set_membership_db(db, "c", "owner", "npc", "incumbent", eligible_role_ids=["steward"], **stamp)
        org._assign_role_db(db, "c", "owner", "steward", "npc", "incumbent", **stamp)
        CivilizationKernel(engine).configure_scope_db(db, "c", {
            **scope, "cadence_minutes": 43_200, "policy": {"expansion": scope["policy"]},
        }, revision=revision, when=START)
        register_organization_office_setup_db(engine, db, "c", {
            "contract": ORGANIZATION_OFFICE_SETUP_VERSION, "policy_id": "home-appointment",
            "faction_id": "owner", "role_id": "steward", "objective_id": "appoint-hero",
            "incumbent_npc_id": "incumbent", "recipient_id": "hero", "source_region": "home",
            "terms_summary": "Accept appointment as Steward.", "offer_lifetime_hours": 72,
            "objective_priority": 100, "base_utility": 100,
        }, revision=revision, world_time=START)
        AgencyKernel(engine).step_db(db, "c", revision, START, lambda *a, **kw: None)
    return engine, scope


def test_officeholder_founds_settlement_through_civic_project(tmp_path):
    engine, scope = _world(tmp_path)
    assert not _options(engine, "before-office").get("projects")
    _accept_office(engine)
    site = _candidate(engine, scope)["arguments"]["site"]
    destination = site["location_id"]
    offer, = _options(engine, "founding-quote")["projects"]
    assert (offer["service_kind"], offer["capacity"], offer["location_id"]) == ("founding", 20, "home")
    assert offer["costs"] == [
        {"kind": "currency", "key": "gp", "amount": 5},
        {"kind": "inventory", "key": "__item_provisions", "amount": 5},
        {"kind": "labor", "key": "general", "amount": 2},
        {"kind": "manpower", "key": "settlers", "amount": 20},
    ]
    choice, = civilization_options(engine, "c", "hero", "home", {CIVIC})
    assert choice["parameters"] == _approval(offer)
    assert offer["name"] == "New Settlement" and "settlement" in choice["label"].lower()
    assert destination not in json.dumps((offer, choice)) and site["name"] not in json.dumps((offer, choice))

    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        economy._set_inventory_qty_db(db, "c", "location", "home", "__item_provisions", 4)
    assert _civic(engine, choice["parameters"], "stale-founding")["status"] != "completed"
    with engine._write_db() as db:
        assert db.execute("SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'").fetchone()[0] == 0
        assert economy._balance_db(db, "c", "faction", "owner", "gp") == 100
        economy._set_inventory_qty_db(db, "c", "location", "home", "__item_provisions", 100)

    result = _result(_civic(engine, choice["parameters"], "approve-founding"))
    assert result["location_id"] == "home" and result["project_status"] == "active"
    assert destination not in json.dumps(result)
    project_id = result["project_id"]
    politics = PoliticsKernel(engine)
    with engine._db() as db:
        project = politics.get_project_db(db, "c", project_id)
        assert project["project_kind"] == EXPANSION_PROJECT_KIND
        assert project["name"] == "New Settlement"
        assert len(project["commitments"]) == 4
        assert economy._balance_db(db, "c", "faction", "owner", "gp") == 95
        assert economy._inventory_qty_db(db, "c", "location", "home", "__item_provisions") == 95
        assert db.execute("SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='settlers'").fetchone()[0] == 200
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone() is None

    reopened = WorldEngine(tmp_path / "world.sqlite3")
    replay = _civic(reopened, choice["parameters"], "approve-founding")
    assert replay["idempotent_replay"] and _result(replay) == result
    assert _civic(reopened, choice["parameters"], "repeat-founding")["status"] != "completed"

    def stop_on_founding(db, campaign_id, when, revision):
        row = db.execute("SELECT status FROM politics_projects WHERE campaign_id=? AND id=?", (campaign_id, project_id)).fetchone()
        if row["status"] == "completed":
            return {"project_id": project_id}
        return None

    with reopened._write_db() as db:
        advanced = SimulationKernel(reopened).advance_db(
            db, "c", 20 * 1440, reason="Founding project elapsed time", stop_predicate=stop_on_founding,
        )
    assert advanced["simulation_stop"]["project_id"] == project_id
    with reopened._db() as db:
        project = PoliticsKernel(reopened).get_project_db(db, "c", project_id)
        assert project["status"] == "completed"
        receipt = project["metadata"]["civilization_expansion"]["contract"]["receipt"]
        assert receipt["colonist_count"] == 20 and receipt["location_id"] == destination
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone()
        assert db.execute("SELECT SUM(count) FROM population_cohorts WHERE campaign_id='c' AND location_id=?", (destination,)).fetchone()[0] == 20
        total_count = db.execute("SELECT SUM(count) FROM population_cohorts WHERE campaign_id='c'").fetchone()[0]
        tally = advanced["simulation"]
        assert total_count == pytest.approx(200 + tally["population_births"] - tally["population_deaths"])
        assert db.execute("SELECT SUM(amount) FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'").fetchone()[0] == 100
        assert db.execute("SELECT SUM(qty) FROM inventories WHERE campaign_id='c' AND item_id='__item_provisions'").fetchone()[0] == 100
