from __future__ import annotations

from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)


def _scope() -> dict:
    return {
        "id": "guild-lifecycle",
        "domain": "society",
        "faction_id": "council",
        "location_id": "town",
        "policy": {
            "allowed_kinds": ["society.dissolve_organization"],
            "dissolutions": [
                {
                    "id": "empty-guild",
                    "organization_faction_id": "guild",
                    "base_score": 5,
                }
            ],
        },
    }


def _formed_empty_engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Lifecycle", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="valley")
    engine.upsert_location("c", "remote", "Remote", region="valley")
    engine.upsert_faction("c", "council", "Council", region="valley")
    engine.upsert_faction("c", "rival", "Rival", region="valley")
    for npc_id in ("alice", "bob"):
        engine.upsert_npc(
            "c",
            npc_id,
            npc_id.title(),
            hp=5,
            max_hp=5,
            location="town",
            faction_id="council",
        )
    with engine._write_db() as db:
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "npc", "alice", "gp", 10)
        economy._set_balance_db(db, "c", "npc", "bob", "gp", 10)
        revision = engine._next_revision(db, "c")
        OrganizationKernel(engine).form_faction_organization_db(
            db,
            "c",
            "guild",
            sponsor_faction_id="council",
            name="Guild",
            location_id="town",
            kind="guild",
            member_ids=["alice", "bob"],
            roles=[
                {
                    "id": "steward",
                    "title": "Steward",
                    "rank": 1,
                    "succession_enabled": True,
                    "state": {},
                }
            ],
            leader_role_id="steward",
            objectives=["Serve"],
            agency_objectives=[],
            currency_key="gp",
            contribution_each=1,
            visibility="public",
            revision=revision,
            world_time=START.isoformat(),
        )
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "town",
            "council",
            reason="lifecycle review authority",
            revision=revision,
            when=START,
        )
        for npc_id in ("alice", "bob"):
            engine._mark_npc_dead_db(
                db,
                "c",
                npc_id,
                revision=engine._next_revision(db, "c"),
                world_time=START.isoformat(),
                cause="lifecycle review",
            )
    return engine


def _blockers(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return OrganizationKernel(engine).organization_dissolution_blockers_db(
            db,
            "c",
            "guild",
            sponsor_faction_id="council",
            location_id="town",
        )


def _blockers_db(engine: WorldEngine, db) -> list[str]:
    return OrganizationKernel(engine).organization_dissolution_blockers_db(
        db,
        "c",
        "guild",
        sponsor_faction_id="council",
        location_id="town",
    )


def test_living_character_membership_blocks_even_at_zero_hp(tmp_path) -> None:
    engine = _formed_empty_engine(tmp_path)
    engine.upsert_character("c", "hero", "Hero", hp=1, max_hp=5, location="town")
    organizations = OrganizationKernel(engine)
    organizations.set_membership(
        "c", "guild", "character", "hero", eligible_role_ids=["steward"]
    )
    with engine._write_db() as db:
        db.execute(
            "UPDATE characters SET hp=0 WHERE campaign_id='c' AND id='hero'"
        )
    assert "living_active_member" in _blockers(engine)
    with engine._write_db() as db:
        db.execute(
            "UPDATE characters SET status='dead' "
            "WHERE campaign_id='c' AND id='hero'"
        )
    assert "living_active_member" not in _blockers(engine)


def test_coordinator_waits_for_live_political_and_military_operations(
    tmp_path,
) -> None:
    engine = _formed_empty_engine(tmp_path)
    engine.upsert_location("c", "remote", "Remote", region="valley")
    PopulationKernel(engine).save_cohort(
        "c",
        "guild-cohort",
        "town",
        faction_id="guild",
        age_band="adult",
        count=20,
    )
    engine.save_item_def("c", "supplies", "Supplies", base_price=1)
    engine.set_inventory_item("c", "faction", "guild", "supplies", 5)
    EconomyKernel(engine).save_route(
        "c",
        "town-remote",
        "town",
        "remote",
        travel_hours=1,
        capacity_qty_per_day=100,
    )
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.create_proposal_db(
            db,
            "c",
            "guild-proposal",
            proposer_faction_id="guild",
            recipient_faction_id="rival",
            proposal_type="service",
            terms={},
            revision=revision,
            when=START,
        )
        politics.set_jurisdiction_db(
            db,
            "c",
            "town",
            authority_faction_id="guild",
            law_profile={},
            enforcement_capacity=1,
            revision=revision,
        )
        politics.set_jurisdiction_db(
            db,
            "c",
            "remote",
            authority_faction_id="rival",
            law_profile={},
            enforcement_capacity=1,
            revision=revision,
        )
        politics.open_legal_case_db(
            db,
            "c",
            "guild-authority-case",
            location_id="town",
            offender_kind="faction",
            offender_id="rival",
            offense="unresolved",
            severity=0.5,
            revision=revision,
            when=START,
        )
        politics.open_legal_case_db(
            db,
            "c",
            "guild-offender-case",
            location_id="remote",
            offender_kind="faction",
            offender_id="guild",
            offense="unresolved",
            severity=0.5,
            revision=revision,
            when=START,
        )
        politics.add_claim_db(
            db,
            "c",
            "guild-claim",
            claimant_faction_id="guild",
            target_kind="faction",
            target_id="rival",
            claim_type="dispute",
            strength=0.5,
            revision=revision,
            when=START,
        )
        politics.declare_war_db(
            db,
            "c",
            "guild-war",
            attacker_faction_id="guild",
            defender_faction_id="rival",
            casus_belli_kind="claim",
            casus_belli_id="guild-claim",
            goals=["resolve dispute"],
            revision=revision,
            when=START,
        )
        politics.mobilize_db(
            db,
            "c",
            "guild-force",
            faction_id="guild",
            name="Guild Guard",
            location_id="town",
            source_cohort_id="guild-cohort",
            manpower=5,
            revision=revision,
            when=START,
        )
        politics.plan_raid_db(
            db,
            "c",
            "guild-raid",
            attacker_faction_id="guild",
            target_faction_id="rival",
            force_id="guild-force",
            target_location_id="remote",
            route_id="town-remote",
            supply_item_id="supplies",
            supply_qty=1,
            revision=revision,
            when=START,
        )
        configured = CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {**_scope(), "cadence_minutes": 1440, "enabled": True},
            revision=revision,
            when=START,
        )
        due = datetime.fromisoformat(configured["next_due_world_time"])
        tally = CivilizationKernel(engine).step_db(db, "c", revision, due)
        retry_due = datetime.fromisoformat(
            db.execute(
                "SELECT next_due_world_time FROM civilization_scopes "
                "WHERE campaign_id='c' AND id='guild-lifecycle'"
            ).fetchone()[0]
        )
        status = db.execute(
            "SELECT status FROM organization_profiles "
            "WHERE campaign_id='c' AND faction_id='guild'"
        ).fetchone()[0]
    assert tally["executed"] == 0
    assert status == "active"
    assert {
        "pending_proposal",
        "active_military_force",
        "planned_raid",
        "active_war",
        "active_jurisdiction",
        "open_legal_case",
    } <= set(_blockers(engine))

    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.resolve_raid_db(
            db,
            "c",
            "guild-raid",
            revision=revision,
            when=due,
            success=True,
        )
        politics.demobilize_db(
            db, "c", "guild-force", revision=revision, when=due
        )
        db.execute(
            "UPDATE politics_proposals SET status='rejected',"
            "responded_world_time=? WHERE campaign_id='c' AND id='guild-proposal'",
            (due.isoformat(),),
        )
        db.execute(
            "UPDATE politics_wars SET status='ended',ended_world_time=? "
            "WHERE campaign_id='c' AND id='guild-war'",
            (due.isoformat(),),
        )
        db.execute(
            "UPDATE politics_war_participants SET status='withdrawn' "
            "WHERE campaign_id='c' AND war_id='guild-war'"
        )
        politics.set_jurisdiction_db(
            db,
            "c",
            "town",
            authority_faction_id="council",
            law_profile={},
            enforcement_capacity=1,
            revision=revision,
        )
        db.execute(
            "UPDATE politics_legal_cases SET status='closed',closed_world_time=? "
            "WHERE campaign_id='c'",
            (due.isoformat(),),
        )
        assert _blockers_db(engine, db) == []
        second = CivilizationKernel(engine).step_db(
            db, "c", revision, retry_due
        )
        status = db.execute(
            "SELECT status FROM organization_profiles "
            "WHERE campaign_id='c' AND faction_id='guild'"
        ).fetchone()[0]
    assert second["executed"] == 1
    assert status == "inactive"
