"""Exercise civic state changes and postwar rebuilding through public turns."""

from datetime import datetime, timedelta

import pytest
from test_checklist_civic_cascades import _world as growth_world
from test_civic_policy import _payload
from test_civic_projects import (
    _accept_office,
    _approval,
    _civic,
    _options,
    _result,
    _world,
)
from test_settlement_growth import _configure, _install_office, _population

from standalone_civilization import CIVIC, civilization_options, local_project_progress
from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import CivilizationPolityKernel
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel
from world_engine.world_systems import WorldSystemsKernel


def _time(engine):
    return datetime.fromisoformat(engine.get_campaign("c")["world_time"])


def _polity_scope(engine, name, *, sponsor=None):
    location_id = f"{name}-seat"
    engine.upsert_location("c", location_id, f"{name.title()} Seat")
    leader_id = f"{name}-incumbent"
    members = [leader_id, f"{name}-delegate"]
    state = {} if sponsor is None else {"civic_state_sponsor": {
        "faction_id": sponsor, "location_id": "town", "currency_key": "gp", "amount": 4,
    }}
    engine.upsert_faction("c", name, name.title(), leader_id=leader_id, region=location_id, state=state)
    for actor_id in members:
        engine.upsert_npc("c", actor_id, actor_id, hp=10, max_hp=10, faction_id=name, location=location_id)
    policy = {"allowed_kinds": ["polity.found"], "command_mode": "player", "founding": {
        "id": f"{name}-charter", "base_score": 1, "currency_key": "gp", "minimum_treasury": 10,
        "constituent_ids": members, "leader_id": leader_id, "government_role_id": "government",
        "government_role_title": "Delegate", "objectives": ["Represent the residents"], "visibility": "public",
    }}
    scope = {"id": f"{name}-strategy", "domain": "strategy", "faction_id": name, "location_id": location_id, "policy": policy}
    when = _time(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_control_db(db, "c", location_id, name, reason="Local charter seat", revision=revision, when=when)
        EconomyKernel(engine)._set_balance_db(db, "c", "faction", name, "gp", 20)
        CivilizationKernel(engine).configure_scope_db(db, "c", {**scope, "policy": {"polity": policy}}, revision=revision, when=when)
        if sponsor is None:
            kernel = CivilizationPolityKernel(engine)
            candidate, = kernel.propose_player_db(db, "c", scope, when)
            kernel.execute_player_db(db, "c", scope, candidate, revision=revision, when=when, decision_key=f"fixture:{name}")


def test_public_state_dependency_and_rivalry_keep_real_governments_and_costs(tmp_path):
    engine = _world(tmp_path)
    _polity_scope(engine, "frontier", sponsor="owner")
    _polity_scope(engine, "patron")
    assert not _options(engine, "no-office-state").get("policies")
    _accept_office(engine)
    founding, = [offer for offer in _options(engine, "state-options")["policies"] if offer["action"] == "establish_state"]
    choice = next(row for row in civilization_options(engine, "c", "hero", "town", {CIVIC}) if row["parameters"] == _payload(founding))
    formed = _result(_civic(engine, choice["parameters"], "approve-state"))
    assert formed["status"] == "formed" and formed["polity_id"] == "frontier"
    org, politics, economy = OrganizationKernel(engine), PoliticsKernel(engine), EconomyKernel(engine)
    assert org.get_profile("c", "frontier")["kind"] == "polity"
    when = _time(engine)
    ending = (when + timedelta(days=5)).isoformat()
    with engine._write_db() as db:
        assert economy._balance_db(db, "c", "faction", "frontier", "gp") == 24
        assert economy._balance_db(db, "c", "faction", "owner", "gp") == 96
        assert db.execute("SELECT holder_id FROM organization_roles WHERE campaign_id='c' AND faction_id='frontier' AND id='government'").fetchone()[0] == "frontier-incumbent"
        revision = engine._next_revision(db, "c")
        politics.create_proposal_db(db, "c", "dependency-offer", proposer_faction_id="patron", recipient_faction_id="owner",
            proposal_type="dependency", visibility="public", terms={"end_world_time": ending,
                "clauses": [{"type": "protected_dependency", "terms": {"dependent_faction_id": "owner", "patron_faction_id": "patron"}}],
                "obligations": [{"obligation_type": "tribute", "debtor_faction_id": "owner", "beneficiary_faction_id": "patron",
                    "resource_kind": "currency", "resource_key": "gp", "amount": 7, "due_world_time": ending}],
            }, revision=revision, when=when)
        politics.add_grievance_db(db, "c", "frontier-rivalry", aggrieved_faction_id="owner", against_faction_id="frontier",
            grievance_type="regional_competition", severity=0.7, source_kind="regional", source_id="frontier-seat",
            visibility="public", revision=revision, when=when)
    offers = {offer["action"]: offer for offer in _options(engine, "diplomacy-of-states")["policies"]}
    debt = _result(_civic(engine, _payload(offers["accept_dependency"]), "accept-patron"))
    rivalry = _result(_civic(engine, _payload(offers["recognize_rivalry"]), "recognize-rival"))
    assert debt["status"] == "established" and debt["patron_faction_id"] == "patron"
    assert rivalry["status"] == "recognized" and rivalry["rival_faction_id"] == "frontier"
    reopened = WorldEngine(engine.db_path)
    assert _civic(reopened, _payload(offers["accept_dependency"]), "accept-patron")["idempotent_replay"]
    assert _civic(reopened, choice["parameters"], "approve-state")["idempotent_replay"]
    assert _civic(reopened, choice["parameters"], "stale-approval")["status"] != "completed"
    with reopened._db() as db:
        treaty = politics._treaty_db(db, "c", debt["treaty_id"])
        assert treaty["status"] == "active" and treaty["treaty_type"] == "dependency"
        assert treaty["obligations"][0]["status"] == "fulfilled"
        assert economy._balance_db(db, "c", "faction", "owner", "gp") == 89
        assert economy._balance_db(db, "c", "faction", "patron", "gp") == 27
        assert db.execute("SELECT stance,tension FROM faction_relations WHERE campaign_id='c' AND faction_a='frontier' AND faction_b='owner'").fetchone()[:] == ("rival", 70)
        assert db.execute("SELECT controller_faction_id FROM politics_territorial_control WHERE campaign_id='c' AND location_id='town'").fetchone()[0] == "owner"


def test_postwar_reconstruction_after_autonomous_decline(tmp_path):
    engine = growth_world(tmp_path / "war.sqlite3")
    _install_office(engine, "council", "town")
    _accept_office(engine)
    with engine._db() as db:
        row = db.execute("SELECT id,domain,faction_id,location_id,policy_json FROM civilization_scopes WHERE campaign_id='c' AND id='town-housing'").fetchone()
    _configure(engine, {**{key: row[key] for key in ("id", "domain", "faction_id", "location_id")}, "policy": engine._loads(row["policy_json"])})
    engine.advance_world("c", 1440, "Settle population and labor")
    economy, politics = EconomyKernel(engine), PoliticsKernel(engine)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "location", "town", "gp", 5)
        economy._set_inventory_qty_db(db, "c", "location", "town", "timber", 2)
    housing, = [choice for choice in _options(engine, "initial-housing")["projects"]
                if choice["service_kind"] == "housing"]
    built = _result(_civic(engine, _approval(housing), "approve-housing-before-war"))
    engine.advance_world("c", 2 * 1440, "Allow housing and population growth")
    before = _population(engine)
    assert before["town"] > 10
    assert f"Local population · {before['town']:g}" in local_project_progress(engine, "c", "hero", "town")
    engine.upsert_location("c", "refuge", "Refuge")
    engine.save_location_link("c", "town", "refuge", 1)
    PopulationKernel(engine).save_settlement("c", "refuge", housing_capacity=40, water_capacity=100,
        prosperity=1, stability=1, attractiveness=1, state={"service_model": "off"})
    WorldSystemsKernel(engine).set_population("c", "refuge", 0, food_capacity=100, safety=1, employment=1)
    engine.upsert_faction("c", "invader", "Invader")
    when = _time(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.add_grievance_db(db, "c", "cause", aggrieved_faction_id="invader", against_faction_id="council",
            grievance_type="border_dispute", severity=1, source_kind="regional", source_id="town", revision=revision, when=when)
        politics.declare_war_db(db, "c", "town-war", attacker_faction_id="invader", defender_faction_id="council",
            casus_belli_kind="grievance", casus_belli_id="cause", goals=["Occupy the town"], revision=revision, when=when)
        politics.set_control_db(db, "c", "town", "invader", occupation_state="occupied", war_id="town-war",
                                reason="Recorded occupation", revision=revision, when=when)
        receipt = politics.get_project_db(db, "c", built["project_id"])["metadata"]["construction"]["receipt"]
        WorldSystemsKernel(engine)._damage_tile_db(db, "c", **receipt["physical_tile"], damage=100, reason="War damage", revision=revision, world_time=when)
    assert not _options(engine, "occupied-town").get("projects")
    advanced = engine.advance_world("c", 2 * 1440, "Observe decline during occupation")
    declined = _population(engine)
    assert advanced["simulation"]["population_migration"] > 0 and declined["town"] < before["town"]
    assert sum(declined.values()) == pytest.approx(sum(before.values()))
    when = _time(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.make_peace_db(db, "c", "town-war", treaty_id="town-peace", clauses=[], obligations=[], revision=revision, when=when)
        politics.set_control_db(db, "c", "town", "council", war_id="town-war", reason="Peace restores local control", revision=revision, when=when)
        economy._set_balance_db(db, "c", "location", "town", "gp", 5)
        economy._set_inventory_qty_db(db, "c", "location", "town", "timber", 2)
    rebuild, = [offer for offer in _options(engine, "reconstruction-offers")["projects"] if offer["service_kind"] == "reconstruction"]
    assert f"Local population · {declined['town']:g}" in local_project_progress(engine, "c", "hero", "town")
    assert rebuild["reconstruction"] == {"replaces_service_id": receipt["service_id"], "war_id": "town-war"}
    choice = next(item for item in civilization_options(engine, "c", "hero", "town", {CIVIC})
                  if item["parameters"] == _approval(rebuild))
    assert "Rebuild" in choice["label"] and "2 timber" in choice["label"]
    approved = _result(_civic(engine, _approval(rebuild), "reconstruct-housing"))
    assert _civic(engine, _approval(rebuild), "reconstruct-housing")["idempotent_replay"]
    engine.advance_world("c", 2 * 1440, "Complete autonomous rebuilding")
    assert any("Reconstruction · completed" in line for line in local_project_progress(engine, "c", "hero", "town"))
    with engine._db() as db:
        project = politics.get_project_db(db, "c", approved["project_id"])
        assert project["status"] == "completed" and project["metadata"]["civic_reconstruction"] == rebuild["reconstruction"]
        assert economy._balance_db(db, "c", "location", "town", "gp") == 0
        assert economy._inventory_qty_db(db, "c", "location", "town", "timber") == 0
        rows = db.execute("SELECT project_id,capacity,active FROM settlement_capacity_contributions WHERE campaign_id='c' AND location_id='town'").fetchall()
        assert {row["project_id"]: (row["capacity"], row["active"]) for row in rows} == {
            built["project_id"]: (10, 0), approved["project_id"]: (10, 1),
        }
