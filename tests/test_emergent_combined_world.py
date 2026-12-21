"""Combined-world qualification gates: real construction, population, hazards, and persistence."""
import json
import time
from datetime import datetime
from pathlib import Path

from tests.test_emergent_construction import _create_and_start, _fixture, _step
from tests.test_emergent_month_integration import _save_paid_job
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.institutions import InstitutionKernel
from world_engine.organizations import OrganizationKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.population import PopulationKernel
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel
from world_engine.world_systems import WorldSystemsKernel


def _money_with_commitments(engine: WorldEngine) -> float:
    with engine._db() as db:
        balances = float(db.execute("SELECT COALESCE(SUM(amount),0) FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'").fetchone()[0])
        consumed = float(db.execute("SELECT COALESCE(SUM(consumed),0) FROM politics_commitments WHERE campaign_id='c' AND resource_kind='currency' AND resource_key='gp'").fetchone()[0])
        reserved = float(db.execute("SELECT COALESCE(SUM(amount-consumed-released),0) FROM politics_commitments WHERE campaign_id='c' AND resource_kind='currency' AND resource_key='gp' AND status='reserved'").fetchone()[0])
    return balances + consumed + reserved


def test_combined_week_month_construction_population_hazard_reopen_and_isolation(tmp_path: Path) -> None:
    engine = _fixture(tmp_path)
    started_monotonic = time.perf_counter()
    population = PopulationKernel(engine)
    for location_id in ("town", "other"):
        population.save_settlement("c", location_id, housing_capacity=500, water_capacity=500, sanitation=.8, healthcare=.8, prosperity=.6, stability=.8, attractiveness=.5)
        population.save_cohort("c", f"{location_id}-adults", location_id, count=100, age_band="adult", birth_rate_annual=.2, death_rate_annual=.1, labor_participation=.5, transition_rate_annual=0, replace_legacy=True)
    engine.upsert_location("c", "harbor", "Harbor")
    population.save_settlement("c", "harbor", housing_capacity=500, water_capacity=500, sanitation=.8, healthcare=.8, prosperity=.6, stability=.8, attractiveness=.5)
    population.save_cohort("c", "harbor-adults", "harbor", count=100, age_band="adult", birth_rate_annual=.2, death_rate_annual=.1, labor_participation=.5, transition_rate_annual=0, replace_legacy=True)
    for index in range(30):
        engine.upsert_npc("c", f"resident-{index:02d}", f"Resident {index}", location=("town", "other", "harbor")[index % 3])
    _create_and_start(engine)
    workers = _author_ten_funded_public_jobs(engine)
    _author_public_steward_mission(engine)
    _author_public_lesson(engine)
    assert "resident-01" not in workers
    assert "resident-02" not in workers
    completed = _step(engine, __import__("datetime").datetime(1492, 1, 2, tzinfo=__import__("datetime").timezone.utc))
    assert completed["projects_completed"] == 1
    before_money = _money_with_commitments(engine)
    training_offers = engine.institution_interact("c", "training_offerings", "character", "hero", {"action": "training_offerings"})
    assert [offering["id"] for offering in training_offers["offerings"]] == ["stewardship_lesson"]
    assert "PRIVATE_" not in json.dumps(training_offers, sort_keys=True)
    lesson_started = engine.institution_interact("c", "start_teaching", "character", "hero", {"action": "start_teaching", "_server_execution_key": "combined-stewardship-lesson-start", "offering_id": "stewardship_lesson"})
    assert lesson_started["enrollment"]["status"] == "active"
    assert lesson_started["enrollment"]["completed_minutes"] == 0
    assert "PRIVATE_" not in json.dumps(lesson_started, sort_keys=True)
    assert "commitment" not in json.dumps(lesson_started, sort_keys=True).lower()
    schedule_start = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    engine.environment_dispatch("apply_effect", "c", {"effect_type": "fire", "target": {"type": "tile", "map_id": "town-grid", "x": 2, "y": 2, "z": 0}, "intensity": 1.0})
    week = engine.advance_world("c", 7 * 24 * 60, "combined qualification week")
    assert week["simulation"]["population_births"] >= 0
    with engine._db() as db:
        proposal = db.execute("SELECT id,status,recipient_id,quest_id FROM institution_mission_proposals WHERE campaign_id='c'").fetchone()
        mission_execution = db.execute("SELECT idempotency_key FROM mechanism_execution_receipts WHERE campaign_id='c' AND idempotency_key LIKE 'agency:%'").fetchone()
        mission_quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=?", (proposal["quest_id"],)).fetchone()
        lesson = db.execute("SELECT status,completed_minutes FROM institution_teaching_enrollments WHERE campaign_id='c' AND id=?", (lesson_started["enrollment"]["id"],)).fetchone()
        lesson_sessions = db.execute("SELECT COUNT(*) FROM institution_teaching_session_receipts WHERE campaign_id='c' AND enrollment_id=?", (lesson_started["enrollment"]["id"],)).fetchone()[0]
        teacher_balance = db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='npc' AND owner_id='resident-02' AND currency_key='gp'").fetchone()[0]
        learned_count = db.execute("SELECT COUNT(*) FROM rule_actor_objects WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero' AND object_id='stewardship_lore'").fetchone()[0]
    assert proposal["status"] == "offered"
    assert proposal["recipient_id"] is None
    assert mission_quest["status"] == "inactive"
    assert int(week["simulation"]["training_progress_minutes"]) == 120
    assert int(week["simulation"]["training_progressed"]) == 2
    assert int(week["simulation"]["training_completed"]) == 1
    assert int(week["simulation"]["training_payments"]) == 1
    assert lesson["status"] == "completed"
    assert lesson["completed_minutes"] == 120
    assert lesson_sessions == 2 and float(teacher_balance) == 2.0
    assert learned_count == 1
    assert mission_execution is not None
    public_offers = engine.institution_interact("c", "mission_offers", "character", "hero", {"action": "mission_offers"})
    assert [offer["proposal_id"] for offer in public_offers["missions"]] == [proposal["id"]]
    public_offer_json = json.dumps(public_offers, sort_keys=True).lower()
    assert "metadata" not in public_offer_json and "commitment" not in public_offer_json and "provenance" not in public_offer_json
    accepted = engine.institution_interact("c", "accept_mission", "character", "hero", {"action": "accept_mission", "_server_execution_key": "combined-steward-mission-accept", "mission_id": proposal["id"]})
    assert accepted["mission"]["status"] == "accepted"
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        engine._insert_event(db, "c", revision, "steward_mission_done", "Authoritative public steward completion", region="town", sensitivity="PUBLIC", scope_type="WORLD")
    damaged = WorldSystemsKernel(engine).damage_tile("c", "town-grid", 2, 2, 0, 30, reason="combined qualification destruction")
    with engine._db() as db:
        service_after_hazard = db.execute("SELECT state_json FROM town_services WHERE campaign_id='c' AND id='watch-post'").fetchone()
    # The real fire already destroyed the structure during the week; a later
    # direct physical damage probe must consequently be replay-safe.
    assert damaged["newly_destroyed"] is False
    assert engine._loads(service_after_hazard["state_json"])["active"] is False
    month = engine.advance_world("c", 23 * 24 * 60, "combined qualification remaining month")
    assert month["simulation"]["population_births"] >= 0
    schedule_end = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    schedule_minutes = int((schedule_end - schedule_start).total_seconds() // 60)
    assert schedule_minutes == 30 * 24 * 60
    total_employment_payments = int(week["simulation"]["employment_payments"]) + int(month["simulation"]["employment_payments"])
    with engine._db() as db:
        paid_workers = {
            str(row["npc_id"])
            for row in db.execute(
                """SELECT npc_id FROM npc_job_reservations
                   WHERE campaign_id='c' AND job_id LIKE 'public-shift-%'
                     AND status='active' AND paid_amount > 0"""
            ).fetchall()
        }
        final_proposal = db.execute("SELECT status,recipient_id,quest_id FROM institution_mission_proposals WHERE campaign_id='c' AND id=?", (proposal["id"],)).fetchone()
        final_quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=?", (proposal["quest_id"],)).fetchone()
        settlement_count = db.execute("SELECT COUNT(*) FROM institution_mission_settlement_receipts WHERE campaign_id='c' AND proposal_id=? AND kind='paid'", (proposal["id"],)).fetchone()[0]
        hero_balance = db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'").fetchone()[0]
        hero_agency_rows = db.execute("SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero'").fetchone()[0]
    assert _money_with_commitments(engine) == before_money
    assert total_employment_payments > 0
    assert paid_workers == set(workers)
    reopened = WorldEngine(engine.db_path)
    assert final_proposal["status"] == "paid"
    assert final_proposal["recipient_id"] == "hero"
    assert final_quest["status"] == "completed"
    assert settlement_count == 1 and float(hero_balance) == 10.0
    assert hero_agency_rows == 0
    actual_tallies = {
        "simulation_horizon_minutes": schedule_minutes,
        "test_wall_seconds": round(time.perf_counter() - started_monotonic, 6),
        "employment_payments": total_employment_payments,
        "training_progress_minutes": int(week["simulation"]["training_progress_minutes"]),
        "training_sessions": int(lesson_sessions),
        "training_payments": int(week["simulation"]["training_payments"]),
        "mission_paid_receipts": int(settlement_count),
        "population_births": float(week["simulation"]["population_births"]) + float(month["simulation"]["population_births"]),
        "population_deaths": float(week["simulation"]["population_deaths"]) + float(month["simulation"]["population_deaths"]),
    }
    actual_report = tmp_path / "combined_world_actual_tallies.json"
    actual_report.write_text(json.dumps(actual_tallies, sort_keys=True), encoding="utf-8")
    assert json.loads(actual_report.read_text(encoding="utf-8")) == actual_tallies
    with reopened._db() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT COUNT(*) FROM npcs WHERE campaign_id='c'").fetchone()[0] >= 30
        reopened_lesson = db.execute("SELECT status,completed_minutes FROM institution_teaching_enrollments WHERE campaign_id='c' AND id=?", (lesson_started["enrollment"]["id"],)).fetchone()
        reopened_grant_count = db.execute("SELECT COUNT(*) FROM rule_actor_objects WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero' AND object_id='stewardship_lore'").fetchone()[0]
        service = db.execute("SELECT state_json FROM town_services WHERE campaign_id='c' AND id='watch-post'").fetchone()
    assert (reopened_lesson["status"], reopened_lesson["completed_minutes"], reopened_grant_count) == ("completed", 120, 1)
    assert reopened._loads(service["state_json"])["active"] is False
    reopened.ensure_campaign("elsewhere", "Elsewhere", "1492-01-01T00:00:00+00:00")
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(*) FROM politics_projects WHERE campaign_id='elsewhere'").fetchone()[0] == 0

def _author_ten_funded_public_jobs(engine: WorldEngine) -> list[str]:
    life = NpcLifeKernel(engine)
    workers = [f"resident-{index:02d}" for index in range(0, 30, 3)]
    with engine._write_db() as db:
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','location','town','gp',500,?)", (engine._now(),))
    for worker in workers:
        job_id = f"public-shift-{worker}"
        life.create_job("c", job_id, "labor", f"Public shift {worker}", location_id="town", metadata={"advertisement": {"visibility": "public"}})
        life.save_employment_terms("c", job_id, employer_kind="location", employer_id="town", wage_amount=1, shift_minutes=480, max_commute_hours=0, wage_mode="completed_shift")
        engine.save_npc_need("c", worker, "wealth", 90, baseline=90, drift_per_day=0)
    return workers


def _author_public_steward_mission(engine: WorldEngine) -> None:
    engine.upsert_faction("c", "council", "Council", region="town")
    engine.upsert_npc("c", "resident-01", "Resident 1", location="town", faction_id="council")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=12, max_hp=12)
    organization = OrganizationKernel(engine)
    organization.save_profile("c", "council", kind="council", state={})
    organization.save_role("c", "council", "steward", title="Steward")
    organization.set_membership("c", "council", "npc", "resident-01", eligible_role_ids=["steward"])
    organization.assign_role("c", "council", "steward", "npc", "resident-01")
    organization.save_profile("c", "council", kind="council", state={"agency_objectives": [{"id": "serve", "role_id": "steward", "priority": 50, "desired_state": {"institution_mission.steward_policy": True}}]})
    template = {"template_id": "public_steward_need", "visibility": "public", "bindings": {"patron": {"kind": "faction"}}, "quest": {"id": "public_steward_need", "title": "Public steward repair", "status": "inactive", "owner_id": "$patron.id", "region": "town", "objectives": ["Repair the public need"]}, "nodes": [{"id": "done", "status": "active", "state": {"terminal": True}, "success": {"event": {"event_type": "steward_mission_done", "sensitivity": "PUBLIC", "scope_type": "WORLD"}}}], "edges": []}
    with engine._write_db() as db:
        InstitutionKernel(engine).register_mission_template_db(db, "c", "public_steward_need", template, condition_event_type="steward_need_observed")
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','faction','council','gp',50,?)", (engine._now(),))
        AgencyKernel(engine).register_institution_mission_policy_db(db, "c", "steward_policy", faction_id="council", role_id="steward", objective_id="serve", source_event_type="steward_need_observed", source_region="town", template_id="public_steward_need", currency_key="gp", amount=10, max_attempts=2, base_utility=5)
        revision = engine._next_revision(db, "c")
        engine._insert_event(db, "c", revision, "steward_need_observed", "Public steward need observed", region="town", sensitivity="PUBLIC", scope_type="WORLD")


def _author_public_lesson(engine: WorldEngine) -> None:
    engine.upsert_npc("c", "resident-02", "Resident 2", location="town")
    rules = RulesKernel(engine)
    rules.define_object("c", "stewardship_lore", "Stewardship lore", "other", source="PRIVATE_RULE_SOURCE_CANARY")
    rules.grant_object("c", "npc", "resident-02", "stewardship_lore", source="PRIVATE_GRANT_SOURCE_CANARY")
    TrainingKernel(engine).save_offering("c", "stewardship_lesson", educator_id="resident-02", location_id="town", rule_object_id="stewardship_lore", required_minutes=120, session_minutes=60, currency_key="gp", price=2, metadata={"PRIVATE_METADATA_CANARY": "lesson-provenance"})
    with engine._write_db() as db:
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','character','hero','gp',2,?)", (engine._now(),))
