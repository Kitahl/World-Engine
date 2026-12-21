from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.organizations import MAX_AGENCY_OBJECTIVES, OrganizationKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)


def _engine(tmp_path, campaign_id: str = "c") -> WorldEngine:
    engine = WorldEngine(tmp_path / f"{campaign_id}.sqlite3")
    engine.ensure_campaign(campaign_id, "Organization agency", START.isoformat())
    engine.upsert_location(campaign_id, "home", "Home")
    engine.upsert_location(campaign_id, "shop", "Shop")
    engine.save_location_link(campaign_id, "home", "shop", 0.5, bidirectional=True)
    for faction_id in ("guild", "primary"):
        engine.upsert_faction(campaign_id, faction_id, faction_id.title())
    for npc_id in ("officer", "successor"):
        engine.upsert_npc(
            campaign_id,
            npc_id,
            npc_id.title(),
            hp=5,
            max_hp=5,
            faction_id="primary",
            location="home",
        )
    engine.upsert_character(
        campaign_id, "officer", "Player Officer", hp=5, max_hp=5, location="home"
    )
    return engine


def _save_role_objectives(
    engine: WorldEngine,
    *,
    objectives: list[dict],
    incumbent: str = "officer",
    include_successor: bool = True,
    campaign_id: str = "c",
) -> OrganizationKernel:
    organizations = OrganizationKernel(engine)
    organizations.save_profile(
        campaign_id,
        "guild",
        kind="guild",
        visibility="public",
        state={"private_note": "closed"},
    )
    organizations.save_role(
        campaign_id,
        "guild",
        "steward",
        title="Steward",
        rank=10,
        succession_enabled=True,
    )
    organizations.set_membership(
        campaign_id,
        "guild",
        "npc",
        incumbent,
        eligible_role_ids=["steward"],
    )
    if include_successor:
        organizations.set_membership(
            campaign_id,
            "guild",
            "npc",
            "successor",
            eligible_role_ids=["steward"],
        )
    organizations.assign_role(campaign_id, "guild", "steward", "npc", incumbent)
    organizations.save_profile(
        campaign_id,
        "guild",
        kind="guild",
        visibility="public",
        state={"private_note": "closed", "agency_objectives": objectives},
    )
    return organizations


def _employment_objective(priority: float = 100) -> dict:
    return {
        "id": "obtain-paid-work",
        "role_id": "steward",
        "desired_state": {"employment_reserved": True},
        "priority": priority,
    }


def _impossible_objective(priority: float = 1) -> dict:
    return {
        "id": "unavailable-duty",
        "role_id": "steward",
        "desired_state": {"organization_test_duty_done": True},
        "priority": priority,
    }


def _save_paid_job(engine: WorldEngine, campaign_id: str = "c") -> None:
    life = NpcLifeKernel(engine)
    life.create_job(
        campaign_id,
        "shop-shift",
        "labor",
        "Shop shift",
        location_id="shop",
        capacity=1,
        metadata={"advertisement": {"visibility": "public"}},
    )
    life.save_employment_terms(
        campaign_id,
        "shop-shift",
        employer_kind="location",
        employer_id="shop",
        wage_amount=1,
        shift_minutes=480,
        max_commute_hours=2,
        wage_mode="completed_shift",
    )
    with engine._write_db() as db:
        life._ensure_employment_operators_db(db, campaign_id)
        EconomyKernel(engine)._set_balance_db(
            db, campaign_id, "location", "shop", "gp", 100
        )


def _agency_step(
    engine: WorldEngine, boundary: datetime, campaign_id: str = "c"
) -> tuple[dict, list[tuple[tuple, dict]]]:
    emitted: list[tuple[tuple, dict]] = []
    with engine._write_db() as db:
        revision = engine._next_revision(db, campaign_id)
        tally = AgencyKernel(engine).step_db(
            db,
            campaign_id,
            revision,
            boundary,
            lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
    return tally, emitted


def test_profile_validates_typed_objectives_and_keeps_them_out_of_public_projection(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    organizations = _save_role_objectives(engine, objectives=[_impossible_objective()])

    profile = organizations.get_profile("c", "guild")
    assert profile["state"]["agency_objectives"] == [_impossible_objective()]
    assert organizations.public_profile_snapshot("c", "guild") == {
        "campaign_id": "c",
        "faction_id": "guild",
        "kind": "guild",
    }
    invalid = [
        {
            "id": "unknown-role",
            "role_id": "missing",
            "desired_state": {"done": True},
            "priority": 1,
        }
    ]
    with pytest.raises(KeyError, match="unknown role"):
        organizations.save_profile(
            "c", "guild", kind="guild", state={"agency_objectives": invalid}
        )
    with pytest.raises(ValueError, match="at most"):
        organizations.save_profile(
            "c",
            "guild",
            kind="guild",
            state={
                "agency_objectives": [
                    {
                        "id": f"objective-{index}",
                        "role_id": "steward",
                        "desired_state": {"done": True},
                        "priority": index,
                    }
                    for index in range(MAX_AGENCY_OBJECTIVES + 1)
                ]
            },
        )
    with pytest.raises(TypeError, match="bounded scalars"):
        organizations.save_profile(
            "c",
            "guild",
            kind="guild",
            state={
                "agency_objectives": [
                    {
                        "id": "nested",
                        "role_id": "steward",
                        "desired_state": {"done": {"arbitrary": "payload"}},
                        "priority": 1,
                    }
                ]
            },
        )
    assert organizations.get_profile("c", "guild")["state"] == profile["state"]


def test_real_agency_boundary_creates_private_goal_and_uses_existing_employment_mop(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    engine.ensure_campaign("other", "Other", START.isoformat())
    engine.upsert_location("other", "home", "Other home")
    engine.upsert_faction("other", "guild", "Other guild")
    engine.upsert_faction("other", "primary", "Other primary")
    engine.upsert_npc(
        "other",
        "officer",
        "Other officer",
        hp=5,
        max_hp=5,
        faction_id="primary",
        location="home",
    )
    _save_role_objectives(
        engine,
        objectives=[_impossible_objective()],
        include_successor=False,
        campaign_id="other",
    )
    _save_paid_job(engine)
    _save_role_objectives(engine, objectives=[_employment_objective()])

    tally, emitted = _agency_step(engine, START)
    replay, replay_emitted = _agency_step(engine, START)

    assert (
        tally["goals_synthesized"],
        tally["plans_created"],
        tally["plan_steps"],
    ) == (
        1,
        1,
        1,
    )
    assert replay["goals_synthesized"] == 0
    assert replay_emitted == []
    synthesis = next(
        item for item in emitted if item[0][0] == "agency_goal_synthesized"
    )
    assert synthesis[1] == {
        "sensitivity": "PRIVATE",
        "scope_type": "ENTITY",
        "principal_kind": "npc",
        "principal_id": "officer",
    }
    with engine._db() as db:
        goal = db.execute(
            """SELECT * FROM agency_goals WHERE campaign_id='c'
               AND actor_kind='npc' AND actor_id='officer'
               AND source_kind='organization'"""
        ).fetchone()
        step = db.execute(
            """SELECT operator_id,bindings_json FROM agency_plan_steps
               WHERE campaign_id='c' ORDER BY plan_id,step_index LIMIT 1"""
        ).fetchone()
        reservation = db.execute(
            """SELECT status FROM npc_job_reservations WHERE campaign_id='c'
               AND job_id='shop-shift' AND npc_id='officer'"""
        ).fetchone()
        goal_count = db.execute(
            "SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'"
        ).fetchone()[0]
        other_goal_count = db.execute(
            "SELECT COUNT(*) FROM agency_goals WHERE campaign_id='other'"
        ).fetchone()[0]
    assert (goal["status"], goal["visibility"]) == ("completed", "private")
    metadata = engine._loads(goal["metadata_json"])
    assert metadata["organization_origin"] == {
        "kind": "organization_objective",
        "faction_id": "guild",
        "objective_id": "obtain-paid-work",
        "role_id": "steward",
        "holder_kind": "npc",
        "holder_id": "officer",
        "objective_digest": metadata["organization_origin"]["objective_digest"],
    }
    assert step["operator_id"] == "employment.reserve.v1"
    assert engine._loads(step["bindings_json"])["job"] == {
        "kind": "job",
        "id": "shop-shift",
    }
    assert reservation["status"] == "active"
    assert goal_count == 1
    assert other_goal_count == 0
    assert "goals" not in AgencyKernel(engine).public_snapshot("c", "npc", "officer")
    assert (
        AgencyKernel(engine).private_snapshot("c", "character", "officer")["goals"]
        == []
    )


def test_real_week_work_succession_and_goal_ownership_are_end_to_end(tmp_path) -> None:
    engine = _engine(tmp_path)
    _save_paid_job(engine)
    organizations = _save_role_objectives(
        engine, objectives=[_employment_objective(), _impossible_objective()]
    )
    AgencyKernel(engine).save_goal(
        "c",
        "manual-officer",
        "npc",
        "officer",
        {"manual_unavailable": True},
        source_kind="authored",
        visibility="private",
    )

    first = engine.advance_world("c", 3 * 24 * 60, "organization work", simulate=True)
    with engine._db() as db:
        balances_before_death = {
            npc_id: EconomyKernel(engine)._balance_db(db, "c", "npc", npc_id, "gp")
            for npc_id in ("officer", "successor")
        }
        active_duty = db.execute(
            """SELECT id FROM agency_goals WHERE campaign_id='c' AND actor_id='officer'
               AND source_kind='organization' AND status='active'"""
        ).fetchone()
    assert first["simulation"]["agency_goals_synthesized"] >= 2
    assert balances_before_death["officer"] > 0
    assert active_duty is not None

    death_time = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        changes = engine._mark_npc_dead_db(
            db,
            "c",
            "officer",
            revision=revision,
            world_time=death_time,
            cause="succession integration",
        )
    assert changes == [
        {
            "kind": "organization_role",
            "faction_id": "guild",
            "role_id": "steward",
            "successor": "successor",
        }
    ]
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
                (active_duty["id"],),
            ).fetchone()[0]
            == "abandoned"
        )
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='manual-officer'"
            ).fetchone()[0]
            == "active"
        )

    second = engine.advance_world("c", 4 * 24 * 60, "successor work", simulate=True)
    with engine._db() as db:
        successor_balance = EconomyKernel(engine)._balance_db(
            db, "c", "npc", "successor", "gp"
        )
        successor_goals = db.execute(
            """SELECT status,visibility,metadata_json FROM agency_goals
               WHERE campaign_id='c' AND actor_id='successor'
                 AND source_kind='organization' ORDER BY id"""
        ).fetchall()
        private_events = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json
               FROM events WHERE campaign_id='c'
                 AND event_type='agency_goal_synthesized'
                 AND payload_json LIKE '%\"source_kind\":\"organization\"%'"""
        ).fetchall()
    assert second["simulation"]["agency_goals_synthesized"] >= 2
    assert successor_balance > 0
    assert len(successor_goals) == 2
    assert all(row["visibility"] == "private" for row in successor_goals)
    assert all(
        tuple(row[:4])
        in {
            ("PRIVATE", "ENTITY", "npc", "officer"),
            ("PRIVATE", "ENTITY", "npc", "successor"),
        }
        for row in private_events
    )
    assert engine.get_npc("c", "successor")["faction_id"] == "primary"
    assert organizations.public_profile_snapshot("c", "guild") == {
        "campaign_id": "c",
        "faction_id": "guild",
        "kind": "guild",
    }


def test_incapacity_blocks_owned_goal_and_recovery_reactivates_it(tmp_path) -> None:
    engine = _engine(tmp_path)
    _save_role_objectives(engine, objectives=[_impossible_objective()])
    _agency_step(engine, START)
    with engine._db() as db:
        goal_id = db.execute(
            """SELECT id FROM agency_goals WHERE campaign_id='c'
               AND actor_id='officer' AND source_kind='organization'"""
        ).fetchone()[0]
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='officer'")
    blocked_tally, _ = _agency_step(engine, START + timedelta(days=1))
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
                (goal_id,),
            ).fetchone()[0]
            == "blocked"
        )
    assert blocked_tally["plan_steps"] == 0
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=5 WHERE campaign_id='c' AND id='officer'")
    recovered_tally, _ = _agency_step(engine, START + timedelta(days=2))
    with engine._db() as db:
        goal = db.execute(
            "SELECT status,metadata_json FROM agency_goals WHERE campaign_id='c' AND id=?",
            (goal_id,),
        ).fetchone()
    assert goal["status"] == "active"
    assert recovered_tally["plan_attempts"] >= 1
    assert (
        engine._loads(goal["metadata_json"])["organization_origin"]["holder_id"]
        == "officer"
    )


def test_vacancy_and_membership_end_abandon_only_owned_goals(tmp_path) -> None:
    engine = _engine(tmp_path)
    organizations = _save_role_objectives(engine, objectives=[_impossible_objective()])
    AgencyKernel(engine).save_goal(
        "c",
        "manual-officer",
        "npc",
        "officer",
        {"manual_unavailable": True},
        source_kind="authored",
    )
    _agency_step(engine, START)
    with engine._db() as db:
        owned_id = db.execute(
            """SELECT id FROM agency_goals WHERE campaign_id='c'
               AND actor_id='officer' AND source_kind='organization'"""
        ).fetchone()[0]

    organizations.assign_role("c", "guild", "steward", None, None)
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
                (owned_id,),
            ).fetchone()[0]
            == "abandoned"
        )
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='manual-officer'"
            ).fetchone()[0]
            == "active"
        )

    organizations.assign_role("c", "guild", "steward", "npc", "officer")
    _agency_step(engine, START + timedelta(days=1))
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
                (owned_id,),
            ).fetchone()[0]
            == "active"
        )
    organizations.end_membership("c", "guild", "npc", "officer")
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
                (owned_id,),
            ).fetchone()[0]
            == "abandoned"
        )
        assert (
            db.execute(
                "SELECT status FROM agency_goals WHERE campaign_id='c' AND id='manual-officer'"
            ).fetchone()[0]
            == "active"
        )


def test_rotated_profile_window_covers_stable_set_and_never_activates_character_role(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    organizations = OrganizationKernel(engine)
    for index in range(17):
        faction_id = f"guild-{index:02d}"
        npc_id = f"officer-{index:02d}"
        engine.upsert_faction("c", faction_id, faction_id)
        engine.upsert_npc("c", npc_id, npc_id, hp=5, max_hp=5, location="home")
        organizations.save_profile("c", faction_id, kind="guild")
        organizations.save_role("c", faction_id, "role", title="Role")
        organizations.set_membership(
            "c", faction_id, "npc", npc_id, eligible_role_ids=["role"]
        )
        organizations.assign_role("c", faction_id, "role", "npc", npc_id)
        organizations.save_profile(
            "c",
            faction_id,
            kind="guild",
            state={
                "agency_objectives": [
                    {
                        "id": "duty",
                        "role_id": "role",
                        "desired_state": {"window_test_done": True},
                        "priority": 1,
                    }
                ]
            },
        )
    organizations.save_profile("c", "guild", kind="guild")
    organizations.save_role("c", "guild", "hero-role", title="Hero role")
    organizations.set_membership(
        "c", "guild", "character", "officer", eligible_role_ids=["hero-role"]
    )
    organizations.assign_role("c", "guild", "hero-role", "character", "officer")
    organizations.save_profile(
        "c",
        "guild",
        kind="guild",
        state={
            "agency_objectives": [
                {
                    "id": "hero-duty",
                    "role_id": "hero-role",
                    "desired_state": {"character_takeover": True},
                    "priority": 100,
                }
            ]
        },
    )

    _agency_step(engine, START)
    _agency_step(engine, START + timedelta(days=1))

    with engine._db() as db:
        npc_goal_count = db.execute(
            """SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'
               AND source_kind='organization' AND actor_kind='npc'
               AND actor_id LIKE 'officer-%'"""
        ).fetchone()[0]
        character_goal_count = db.execute(
            """SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'
               AND source_kind='organization' AND actor_kind='character'"""
        ).fetchone()[0]
    assert npc_goal_count == 17
    assert character_goal_count == 0
