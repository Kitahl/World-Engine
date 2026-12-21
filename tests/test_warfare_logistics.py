"""Public sovereign commands over the existing force, population and supply ledgers."""

from datetime import timedelta

import pytest

from standalone_civilization import WARFARE, civilization_options
from test_civic_projects import _accept_office, _result
from test_civilization_warfare import (
    START, _engine, _mobilize_defender, _occupation_scope, _resolution_scope, _scope,
)
from test_major_warfare_connection import _public_action, _select_character
from test_settlement_growth import _configure, _install_office
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel
from world_engine.warfare_logistics import EQUIP, PAY, RESUPPLY


def _campaign(tmp_path, *, second_front=False):
    engine = _engine(tmp_path)
    _install_office(engine, "rival", "border")
    _accept_office(engine)
    _mobilize_defender(engine)
    if second_front:
        engine.upsert_location("c", "pass", "Mountain Pass")
        PopulationKernel(engine).save_cohort("c", "pass-levy", "pass", faction_id="rival", count=12)
        EconomyKernel(engine).save_route("c", "trail", "home", "pass", travel_hours=2)
        with engine._write_db() as db:
            stamp = {"revision": engine._next_revision(db, "c"), "when": START}
            politics = PoliticsKernel(engine)
            politics.set_control_db(db, "c", "pass", "rival", reason="Mountain pass outpost", **stamp)
            politics.mobilize_db(db, "c", "pass-guard", faction_id="rival", name="Pass Guard", location_id="pass",
                                 source_cohort_id="pass-levy", manpower=4, supply_item_id="rations", supply_qty=3, **stamp)
    engine.upsert_character("c", "captain", "Captain", hp=10, max_hp=10, location="home")
    engine.save_item_def("c", "kit", "Equipment", base_price=2)
    with engine._write_db() as db:
        stamp = {"revision": engine._next_revision(db, "c"), "world_time": START.isoformat()}
        org = OrganizationKernel(engine)
        org._set_membership_db(db, "c", "council", "character", "captain", eligible_role_ids=["steward"], **stamp)
        org._transfer_government_role_db(db, "c", "council", "steward", "captain", expected_incumbent_id="alice", **stamp)
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", "faction", "council", "kit", 4)
    _select_character(engine, "captain")
    resolution = _resolution_scope()["policy"]["raid_resolutions"]
    _configure(engine, {"id": "border-polity", "domain": "strategy", "location_id": "border", "faction_id": "rival",
                        "policy": {"polity": {"command_mode": "player", "allowed_kinds": ["polity.raid.defend"],
                                              "defenses": resolution}}})
    policy = {
        "command_mode": "player",
        "allowed_kinds": ["polity.force.mobilize", EQUIP, PAY, RESUPPLY, "polity.war.declare", "polity.siege.plan",
                          "polity.force.deploy", "polity.raid.resolve", "polity.territory.occupy", "polity.territory.garrison"],
        "mobilizations": [{
            "id": "crew", "base_score": 20, "force_id": "first-levy", "name": "First Crew", "force_type": "crew",
            "source_cohort_id": "council-levy", "manpower": 20, "readiness": .7, "morale": .6, "currency_key": "gp",
            "currency_cost": 10, "supply_item_id": "rations", "supply_qty": 6,
            "logistics": {"supply_capacity": 12, "daily_rations": 3, "refill_qty": 6, "daily_pay": 4,
                          "currency_key": "gp", "equipment_item_id": "kit", "equipment_qty": 3, "desertion_fraction": .25},
        }],
        "war_declarations": [{
            "id": "claim", "base_score": 10, "war_id": "border-war", "defender_faction_id": "rival",
            "casus_belli_kind": "claim", "casus_belli_id": "border-claim", "goals": [{"kind": "control", "location_id": "border"}],
            "force_id": "first-levy", "minimum_force_manpower": 20, "currency_key": "gp", "minimum_treasury": 50,
        }],
        "sieges": [{
            "id": "siege", "base_score": 8, "raid_id": "border-raid", "target_faction_id": "rival",
            "force_id": "first-levy", "target_location_id": "border", "route_id": "road",
            "supply_item_id": "rations", "supply_qty": 5, "siege_hours": 24, "supply_disruption": 20,
        }],
        "deployments": [{"id": "deploy", "base_score": 5, "force_id": "first-levy", "destination_location_id": "border",
                         "route_id": "road", "supply_cost": 2}],
        "raid_resolutions": resolution,
        "occupations": _occupation_scope()["policy"]["occupations"],
        "garrisons": [{"id": "hold", "base_score": 3, "force_id": "first-levy", "location_id": "border",
                       "war_id": "border-war", "supply_qty": 2, "control_gain": .25}],
    }
    if second_front:
        policy["allowed_kinds"].append("polity.raid.plan")
        policy["mobilizations"].append({
            "id": "scouts", "base_score": 2, "force_id": "scouts", "name": "Scouts", "force_type": "levy",
            "source_cohort_id": "council-levy", "manpower": 5, "readiness": .8, "morale": .8, "currency_key": "gp",
            "currency_cost": 2, "supply_item_id": "rations", "supply_qty": 3,
        })
        policy["raids"] = [{"id": "pass-raid", "base_score": 5, "raid_id": "pass-raid", "target_faction_id": "rival",
                            "force_id": "scouts", "target_location_id": "pass", "route_id": "trail",
                            "supply_item_id": "rations", "supply_qty": 1}]
        policy["deployments"].append({"id": "scout", "base_score": 5, "force_id": "scouts",
                                      "destination_location_id": "pass", "route_id": "trail", "supply_cost": 1})
        policy["raid_resolutions"].append({**resolution[0], "id": "resolve-pass", "raid_id": "pass-raid",
                                           "defender_force_id": "pass-guard"})
    _configure(engine, _scope({"polity": policy}))
    return engine


def _orders(engine, key, actor="captain"):
    scope, = _result(_public_action(engine, actor, {"action": "options"}, key))["scopes"]
    orders = {}
    for item in scope["candidates"]:
        orders.setdefault(item["kind"], {"action": "issue_order", "scope_id": scope["scope_id"],
                                         "candidate_id": item["candidate_id"]})
    return orders


def _issue(engine, choice, key, actor="captain"):
    return _result(_public_action(engine, actor, choice, key))["command"]


def test_sovereign_support_siege_defense_and_occupation(tmp_path):
    engine = _campaign(tmp_path, second_front=True)
    mobilize = _orders(engine, "initial")["polity.force.mobilize"]
    assert _issue(engine, mobilize, "recruit")["politics"]["force_type"] == "crew"
    orders = _orders(engine, "support")
    status = []
    menu = civilization_options(engine, "c", "captain", "home", {WARFARE}, status_lines=status)
    assert len(status) == 1 and "6 rations" in status[0] and "pay due" in status[0]
    for kind, cost in ((EQUIP, "3 kit"), (PAY, "4 gp"), (RESUPPLY, "6 rations")):
        assert any(row["parameters"] == orders[kind] and cost in row["label"] for row in menu)
    assert _issue(engine, orders[EQUIP], "equip")["logistics"]["readiness"] == pytest.approx(.9)
    assert _issue(engine, orders[PAY], "pay")["logistics"]["morale"] == pytest.approx(.75)
    assert _issue(engine, orders[RESUPPLY], "refill")["logistics"]["supply_remaining"] == 12
    engine = WorldEngine(engine.db_path)
    assert _public_action(engine, "captain", orders[PAY], "pay")["idempotent_replay"]
    for kind in (PAY, EQUIP, RESUPPLY):
        assert _public_action(engine, "captain", orders[kind], f"stale-{kind}")["status"] == "failed"
    economy = EconomyKernel(engine)
    with engine._db() as db:
        assert economy._balance_db(db, "c", "faction", "council", "gp") == 86
        assert economy._balance_db(db, "c", "location", "home", "gp") == 4
        assert economy._inventory_qty_db(db, "c", "faction", "council", "kit") == 1
        assert economy._inventory_qty_db(db, "c", "faction", "council", "rations") == 88

    _issue(engine, orders["polity.war.declare"], "declare")
    siege = _orders(engine, "siege-orders")["polity.siege.plan"]
    status.clear()
    menu = civilization_options(engine, "c", "captain", "home", {WARFARE}, status_lines=status)
    assert "paid through" in status[0] and "equipped" in status[0]
    assert any(row["parameters"] == siege and "24 hours" in row["label"] and "5 rations" in row["label"] for row in menu)
    _issue(engine, siege, "siege")
    _issue(engine, orders["polity.force.deploy"], "deploy")
    _issue(engine, orders["polity.force.mobilize"], "raise-scouts")
    scouts = _orders(engine, "scout-orders")
    _issue(engine, scouts["polity.raid.plan"], "raid-pass")
    _issue(engine, scouts["polity.force.deploy"], "deploy-scouts")
    engine.advance_world("c", 120, "Reach the pass while the siege force is in transit")
    raid = _issue(engine, _orders(engine, "pass-battle")["polity.raid.resolve"], "resolve-pass")
    assert raid["raid"]["id"] == "pass-raid" and raid["resolution"]["success"]
    with engine._db() as db:
        pending = PoliticsKernel(engine)._raid_db(db, "c", "border-raid")
        assert pending["status"] == "planned"
        assert pending["metadata"]["civilization_polity"]["active_war_id"] == raid["raid"]["metadata"]["civilization_polity"]["active_war_id"]
    engine.advance_world("c", 26 * 60 - 1, "Wait until one minute before siege completion")
    assert "polity.raid.resolve" not in _orders(engine, "early-attack")
    status.clear()
    civilization_options(engine, "c", "captain", "home", {WARFARE}, status_lines=status)
    assert "6/day" in status[0] and "pay due" in status[0]
    _select_character(engine, "hero")
    assert not civilization_options(engine, "c", "captain", "home", {WARFARE})
    assert not _orders(engine, "early-defense", "hero")
    with engine._db() as db:
        forces = PoliticsKernel(engine)
        assert forces._force_db(db, "c", "first-levy")["supply_remaining"] == 4
        assert forces._force_db(db, "c", "border-guard")["supply_remaining"] == 10
    engine.advance_world("c", 1, "Complete four hours of travel plus one siege day")
    defense = _orders(engine, "defense", "hero")["polity.raid.defend"]
    _select_character(engine, "captain")
    resolve = _orders(engine, "attack")["polity.raid.resolve"]
    assert _public_action(engine, "captain", defense, "foreign-defense")["status"] == "failed"
    _select_character(engine, "hero")
    battle = _issue(engine, defense, "defend", "hero")
    assert battle["resolution"]["success"] and battle["resolution"]["supplies_disrupted"] == 10
    assert battle["defender_force"]["supply_remaining"] == 0
    _select_character(engine, "captain")
    assert _public_action(engine, "captain", resolve, "duplicate-battle")["status"] == "failed"
    occupy = _orders(engine, "occupation")["polity.territory.occupy"]
    occupied = _issue(engine, occupy, "occupy")["politics"]
    assert occupied["occupation_state"] == "occupied" and occupied["control"] == .75
    garrison = _orders(engine, "support-occupation")["polity.territory.garrison"]
    engine.advance_world("c", 1, "Hold territory")
    held = _issue(engine, garrison, "hold")["politics"]
    assert held["control"] == 1 and held["since_world_time"] == occupied["since_world_time"]
    assert "polity.territory.garrison" not in _orders(engine, "fully-held")
    with engine._db() as db:
        assert forces._force_db(db, "c", "first-levy")["supply_remaining"] == 2


def test_unpaid_and_unsupplied_force_deserts_once_per_day(tmp_path):
    engine = _campaign(tmp_path)
    _issue(engine, _orders(engine, "initial")["polity.force.mobilize"], "recruit")
    engine.advance_world("c", 3 * 1440, "Leave the levy unsupported")
    with engine._write_db() as db:
        politics = PoliticsKernel(engine)
        when = (START + timedelta(days=3)).replace(hour=0)
        politics.step_db(db, "c", engine._next_revision(db, "c"), when)
        force = politics._force_db(db, "c", "first-levy")
        # Day two crosses the low morale threshold. Day three lacks both wages and food.
        assert force["manpower"] == 11.25 and force["supply_remaining"] == 0
        losses = db.execute("SELECT loss_kind,count FROM politics_force_losses WHERE campaign_id='c' ORDER BY id")
        assert [tuple(row) for row in losses] == [("desertion", 5), ("desertion", 3.75)]
        assert db.execute("SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='council-levy'").fetchone()[0] == 31.25
        assert db.execute("SELECT amount-consumed-released FROM politics_commitments WHERE campaign_id='c' AND id=?",
                          (force["manpower_commitment_id"],)).fetchone()[0] == 11.25
        legacy = politics._force_db(db, "c", "border-guard")
        assert (legacy["supply_remaining"], legacy["morale"], legacy["manpower"]) == (10, .5, 10)


def test_no_free_equipment_or_orders_from_disabled_strategy(tmp_path):
    from world_engine.warfare_logistics import LOGISTICS_KEY

    engine = _campaign(tmp_path)
    choice = _orders(engine, "enabled")["polity.force.mobilize"]
    with engine._write_db() as db:
        with pytest.raises(ValueError, match="paid or equipped"):
            PoliticsKernel(engine).mobilize_db(
                db, "c", "forged", faction_id="council", name="Forged", location_id="home",
                source_cohort_id="council-levy", manpower=20, when=START, revision=engine._next_revision(db, "c"),
                metadata={LOGISTICS_KEY: {"terms": {}, "equipped": True}},
            )
        assert not db.execute("SELECT 1 FROM politics_commitments WHERE campaign_id='c' AND purpose_id='forged'").fetchone()
        db.execute("UPDATE civilization_scopes SET enabled=0 WHERE campaign_id='c' AND id='home-polity'")
    assert not civilization_options(engine, "c", "captain", "home", {WARFARE})
    assert _public_action(engine, "captain", choice, "disabled")["status"] == "failed"

