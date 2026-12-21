"""Connect public civic approvals to durable growth in existing owner kernels."""

from datetime import datetime

import pytest
from test_checklist_civic_cascades import _world as growth_world
from test_civic_projects import _accept_office, _approval, _civic, _options, _result
from test_civilization_infrastructure import _fixture as road_world
from test_civilization_society import _engine as society_world
from test_civilization_society import _society_scope

from standalone_civilization import CIVIC, civilization_options
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.economy import EconomyKernel
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


def _install_office(engine, faction_id, location_id):
    engine.upsert_character("c", "hero", "Hero", location=location_id, hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.upsert_npc("c", "incumbent", "Incumbent", location=location_id, hp=10, max_hp=10, faction_id=faction_id)
    engine.upsert_faction("c", faction_id, "Council", region=location_id, leader_id="incumbent")
    org = OrganizationKernel(engine)
    when = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        stamp = {"revision": revision, "world_time": when.isoformat()}
        org._save_profile_db(db, "c", faction_id, kind="polity", visibility="public", state={
            "civilization_polity": {"contract": POLITY_CONTRACT, "founding_location_id": location_id,
                                    "government_role_id": "steward"},
        }, **stamp)
        org._save_role_db(db, "c", faction_id, "steward", title="Steward", rank=100, succession_enabled=True,
                          state={"government": True}, **stamp)
        org._set_membership_db(db, "c", faction_id, "npc", "incumbent", eligible_role_ids=["steward"], **stamp)
        org._assign_role_db(db, "c", faction_id, "steward", "npc", "incumbent", **stamp)
        register_organization_office_setup_db(engine, db, "c", {
            "contract": ORGANIZATION_OFFICE_SETUP_VERSION, "policy_id": "growth-appointment",
            "faction_id": faction_id, "role_id": "steward", "objective_id": "appoint-growth-steward",
            "incumbent_npc_id": "incumbent", "recipient_id": "hero", "source_region": location_id,
            "terms_summary": "Accept appointment as Steward.", "offer_lifetime_hours": 72,
            "objective_priority": 100, "base_utility": 100,
        }, revision=revision, world_time=when)
        AgencyKernel(engine).step_db(db, "c", revision, when, lambda *args, **kwargs: None)


def _configure(engine, scope):
    when = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    with engine._write_db() as db:
        CivilizationKernel(engine).configure_scope_db(db, "c", {**scope, "cadence_minutes": 43_200},
            revision=engine._next_revision(db, "c"), when=when)


def _population(engine):
    with engine._db() as db:
        return {row["location_id"]: row["population"] for row in db.execute(
            "SELECT location_id,population FROM population_state WHERE campaign_id='c' ORDER BY location_id"
        )}


def _approve_from_desktop(engine, offer, key):
    expected = _approval(offer)
    choice = next(item for item in civilization_options(engine, "c", "hero", offer["location_id"], {CIVIC})
                  if item["capability"] == CIVIC and item["parameters"] == expected)
    return _result(_civic(engine, choice["parameters"], key))


def test_public_housing_changes_migration_and_research_changes_production(tmp_path):
    engine = growth_world(tmp_path / "growth.sqlite3")
    _install_office(engine, "council", "town")
    assert not _options(engine, "no-office-growth").get("projects")
    _accept_office(engine)
    with engine._db() as db:
        rows = db.execute("SELECT id,domain,faction_id,location_id,policy_json FROM civilization_scopes WHERE campaign_id='c'").fetchall()
    for row in rows:
        policy = engine._loads(row["policy_json"])
        if row["domain"] == "research":
            policy["programs"][0]["visibility"] = "private"
        _configure(engine, {"id": row["id"], "domain": row["domain"], "faction_id": row["faction_id"],
                            "location_id": row["location_id"], "policy": policy})
    engine.advance_world("c", 1440, "Observe crowded settlements before funding")
    population_before = _population(engine)
    assert population_before == {"origin": 20, "town": 10}
    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        origin = db.execute("SELECT json_extract(state_json,'$.housing_ratio'),migration_pressure FROM population_state WHERE campaign_id='c' AND location_id='origin'").fetchone()
        assert origin[0] == pytest.approx(0.25) and origin[1] > 0
        economy._set_balance_db(db, "c", "location", "town", "gp", 10)
        economy._set_inventory_qty_db(db, "c", "location", "town", "timber", 2)
    projects = {choice["service_kind"]: choice for choice in _options(engine, "real-growth-offers")["projects"]}
    assert set(projects) == {"housing", "research"}
    assert projects["research"]["name"] == "Improved workshop methods"
    housing = _approve_from_desktop(engine, projects["housing"], "approve-homes")
    research = _approve_from_desktop(engine, projects["research"], "approve-research")
    with engine._db() as db:
        assert PoliticsKernel(engine).get_project_db(db, "c", research["project_id"])["name"] == "Local research project"
        assert economy._balance_db(db, "c", "location", "town", "gp") == 0
        assert economy._inventory_qty_db(db, "c", "location", "town", "timber") == 0
    advanced = engine.advance_world("c", 2 * 1440, "Complete projects and observe responsive migration")
    assert advanced["simulation"]["politics_projects_completed"] == 2
    after = _population(engine)
    assert after["origin"] < population_before["origin"] and after["town"] > population_before["town"]
    assert sum(after.values()) == pytest.approx(sum(population_before.values()))
    with engine._db() as db:
        assert db.execute("SELECT json_extract(state_json,'$.housing_ratio') FROM population_state WHERE campaign_id='c' AND location_id='town'").fetchone()[0] >= 1
        assert db.execute("SELECT capacity FROM settlement_capacity_contributions WHERE campaign_id='c' AND project_id=? AND active=1",
                          (housing["project_id"],)).fetchone()[0] == 10
        assert PoliticsKernel(engine).get_project_db(db, "c", research["project_id"])["status"] == "completed"
        produced_before = economy._inventory_qty_db(db, "c", "location", "town", "tools")
        assert db.execute("SELECT batches_per_day FROM economy_producers WHERE campaign_id='c' AND id='workshop'").fetchone()[0] == 1
    adoption, = [choice for choice in _options(engine, "completed-offers")["projects"] if choice["service_kind"] == "research_adoption"]
    adopted = _approve_from_desktop(engine, adoption, "adopt-methods")
    assert adopted["status"] == "adopted"
    engine = WorldEngine(engine.db_path)
    assert _civic(engine, _approval(adoption), "adopt-methods")["idempotent_replay"]
    assert _civic(engine, _approval(adoption), "stale-adopt-methods")["status"] != "completed"
    engine.advance_world("c", 1440, "Run the specialized workshop")
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'").fetchone()[0] == 1
        assert economy._inventory_qty_db(db, "c", "location", "town", "tools") - produced_before == pytest.approx(2)


def test_public_road_spends_exact_quote_and_creates_route_in_both_domains(tmp_path):
    engine, scope, destination = road_world(tmp_path)
    source = scope["location_id"]
    _install_office(engine, "owner", source)
    _accept_office(engine)
    _configure(engine, {**scope, "policy": {"infrastructure": scope["policy"]}})
    road = next(offer for offer in _options(engine, "road-offers")["projects"] if offer["service_kind"] == "road")
    assert road["name"].endswith(destination.title())
    started = _approve_from_desktop(engine, road, "approve-road")
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(db, "c", started["project_id"])
        assert {row["kind"]: row["amount"] for row in road["costs"]} == {
            row["resource_kind"]: row["amount"] for row in project["commitments"]}
        assert all(row["status"] == "reserved" for row in project["commitments"])
    engine.advance_world("c", 1440, "Complete the authorized road")
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(db, "c", started["project_id"])
        assert project["status"] == "completed"
        assert db.execute("SELECT 1 FROM location_links WHERE campaign_id='c' AND from_id=? AND to_id=?", (source, destination)).fetchone()
        routes = db.execute("SELECT capacity_qty_per_day FROM economy_routes WHERE campaign_id='c' AND from_location_id=? AND to_location_id=?",
                            (source, destination)).fetchall()
        assert any(row[0] == 75 for row in routes)


def test_public_institution_uses_real_founder_funds_and_creates_governed_roles(tmp_path):
    engine = society_world(tmp_path)
    _install_office(engine, "council", "town")
    _accept_office(engine)
    _configure(engine, _society_scope())
    institution, = _options(engine, "institution-offers")["projects"]
    assert institution["service_kind"] == "institution" and institution["capacity"] == 2
    assert institution["costs"] == [{"kind": "founder_contribution", "key": "gp", "amount": 20}]
    result = _approve_from_desktop(engine, institution, "approve-institution")
    assert result["status"] == "formed" and result["organization_id"] == "guild.healers"
    economy = EconomyKernel(engine)
    with engine._db() as db:
        assert economy._balance_db(db, "c", "faction", "guild.healers", "gp") == 20
        assert [economy._balance_db(db, "c", "npc", actor_id, "gp") for actor_id in ("alice", "bob")] == [10, 10]
        assert db.execute("SELECT holder_id FROM organization_roles WHERE campaign_id='c' AND faction_id='guild.healers' AND id='steward'").fetchone()[0] == "alice"
        assert not db.execute("SELECT 1 FROM politics_territorial_control WHERE campaign_id='c' AND controller_faction_id='guild.healers'").fetchone()
