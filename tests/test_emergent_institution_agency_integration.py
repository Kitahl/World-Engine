from pathlib import Path

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.institutions import InstitutionKernel
from world_engine.organizations import OrganizationKernel


def test_seven_day_role_policy_runs_through_agency_and_mop_without_auto_acceptance(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "institution-agency.sqlite3")
    campaign_id = "c"
    engine.ensure_campaign(campaign_id, "Institution", "2020-01-01T00:00:00+00:00")
    engine.upsert_location(campaign_id, "town", "Town", region="town")
    engine.upsert_faction(campaign_id, "council", "Council", region="town")
    engine.upsert_npc(campaign_id, "clerk", "Clerk", location="town", faction_id="council")
    engine.upsert_character(campaign_id, "hero", "Hero", location="town")
    organization = OrganizationKernel(engine)
    organization.save_profile(campaign_id, "council", kind="council", state={})
    organization.save_role(campaign_id, "council", "steward", title="Steward")
    organization.set_membership(campaign_id, "council", "npc", "clerk", eligible_role_ids=["steward"])
    organization.assign_role(campaign_id, "council", "steward", "npc", "clerk")
    organization.save_profile(campaign_id, "council", kind="council", state={"agency_objectives": [{"id": "serve", "role_id": "steward", "priority": 50, "desired_state": {"institution_mission.policy": True}}]})
    template = {"template_id": "public_need", "visibility": "public", "bindings": {"patron": {"kind": "faction"}}, "quest": {"id": "public_need", "title": "Public repair", "status": "inactive", "owner_id": "$patron.id", "region": "town", "objectives": ["Repair"]}, "nodes": [{"id": "done", "status": "active", "state": {"terminal": True}, "success": {"event": {"event_type": "mission_done", "sensitivity": "PUBLIC", "scope_type": "WORLD"}}}], "edges": []}
    with engine._write_db() as db:
        InstitutionKernel(engine).register_mission_template_db(db, campaign_id, "public_need", template, condition_event_type="need_observed")
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES(?,?,?,?,?,?)", (campaign_id, "faction", "council", "gold", 50, engine._now()))
        AgencyKernel(engine).register_institution_mission_policy_db(db, campaign_id, "policy", faction_id="council", role_id="steward", objective_id="serve", source_event_type="need_observed", source_region="town", template_id="public_need", currency_key="gold", amount=10, max_attempts=2, base_utility=5)
        revision = engine._next_revision(db, campaign_id)
        engine._insert_event(db, campaign_id, revision, "need_observed", "Observed need", region="town", sensitivity="PUBLIC", scope_type="WORLD")
    engine.advance_world(campaign_id, 7 * 24 * 60, "seven days")
    with engine._db() as db:
        proposal = db.execute("SELECT status,recipient_id,quest_id FROM institution_mission_proposals WHERE campaign_id=?", (campaign_id,)).fetchone()
        execution = db.execute("SELECT idempotency_key FROM mechanism_execution_receipts WHERE campaign_id=? AND idempotency_key LIKE 'agency:%'", (campaign_id,)).fetchone()
        quest = db.execute("SELECT status FROM quests WHERE campaign_id=? AND id=?", (campaign_id, proposal["quest_id"])).fetchone()
        balance = db.execute("SELECT amount FROM owner_balances WHERE campaign_id=? AND owner_kind='faction' AND owner_id='council' AND currency_key='gold'", (campaign_id,)).fetchone()
    assert proposal["status"] == "offered"
    assert proposal["recipient_id"] is None
    assert quest["status"] == "inactive"
    assert execution is not None
    assert float(balance["amount"]) == 40.0
