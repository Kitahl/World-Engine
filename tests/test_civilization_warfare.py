from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import (
    AGGREGATE_BATTLE_MODEL,
    CivilizationPolityKernel,
)
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)


def _scope(policy: dict) -> dict:
    return {
        "id": "home-polity",
        "domain": "strategy",
        "faction_id": "council",
        "location_id": "home",
        "policy": policy,
    }


def _execute(
    engine: WorldEngine,
    scope: dict,
    candidate: dict,
    key: str,
    when: datetime = START,
) -> dict:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return CivilizationPolityKernel(engine).execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=when,
            decision_key=key,
        )


def _candidate(engine: WorldEngine, scope: dict, when: datetime = START) -> dict:
    with engine._db() as db:
        candidates = CivilizationPolityKernel(engine).propose_db(
            db, "c", scope, when
        )
    assert len(candidates) == 1
    return candidates[0]


def _engine(tmp_path, name: str = "warfare.sqlite3") -> WorldEngine:
    engine = WorldEngine(tmp_path / name)
    engine.ensure_campaign("c", "Warfare", START.isoformat())
    for location_id in ("home", "border"):
        engine.upsert_location("c", location_id, location_id.title(), region="valley")
    for faction_id, leader_id in (("council", "alice"), ("rival", "rhea")):
        engine.upsert_faction(
            "c", faction_id, faction_id.title(), region="valley", leader_id=leader_id
        )
        engine.upsert_npc(
            "c",
            leader_id,
            leader_id.title(),
            hp=5,
            max_hp=5,
            location="home" if faction_id == "council" else "border",
            faction_id=faction_id,
        )
    engine.upsert_npc(
        "c", "bob", "Bob", hp=5, max_hp=5, location="home", faction_id="council"
    )
    engine.save_item_def("c", "rations", "Rations", base_price=1)
    with engine._write_db() as db:
        now = engine._now()
        for values in (
            ("council-levy", "home", "council", 40),
            ("rival-levy", "border", "rival", 30),
        ):
            db.execute(
                """INSERT INTO population_cohorts(
                       campaign_id,id,location_id,species,culture,faction_id,age_band,
                       livelihood,count,birth_rate_annual,death_rate_annual,
                       labor_participation,migration_affinity,health,wealth,
                       transition_rate_annual,state_json,last_processed_world_time,updated_at)
                   VALUES('c',?,?, 'human','local',?,'adult','mixed',?,
                          0,0,.5,1,.8,.5,0,'{}',?,?)""",
                (*values, START.isoformat(), now),
            )
        economy = EconomyKernel(engine)
        for faction_id in ("council", "rival"):
            economy._set_balance_db(db, "c", "faction", faction_id, "gp", 100)
            economy._set_inventory_qty_db(
                db, "c", "faction", faction_id, "rations", 100
            )
        db.execute(
            """INSERT INTO economy_routes(
                   campaign_id,id,from_location_id,to_location_id,travel_hours,
                   capacity_qty_per_day,risk,cost_per_qty,active,state_json,updated_at)
               VALUES('c','road','home','border',4,100,0,0,1,'{}',?)""",
            (now,),
        )
        politics = PoliticsKernel(engine)
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "home",
            "council",
            reason="fixture authority",
            revision=revision,
            when=START,
        )
        politics.set_control_db(
            db,
            "c",
            "border",
            "rival",
            reason="fixture authority",
            revision=revision,
            when=START,
        )
        politics.add_claim_db(
            db,
            "c",
            "border-claim",
            claimant_faction_id="council",
            target_kind="location",
            target_id="border",
            claim_type="historic",
            strength=.7,
            revision=revision,
            when=START,
        )
    founding = {
        "allowed_kinds": ["polity.found"],
        "founding": {
            "id": "charter",
            "base_score": 100,
            "currency_key": "gp",
            "minimum_treasury": 50,
            "constituent_ids": ["alice", "bob"],
            "leader_id": "alice",
            "government_role_id": "steward",
            "government_role_title": "Steward",
            "objectives": ["Protect the valley"],
            "visibility": "public",
        },
    }
    scope = _scope(founding)
    _execute(engine, scope, _candidate(engine, scope), "found")
    return engine


def _prepare_planned_raid(engine: WorldEngine, *, deploy: bool) -> None:
    mobilize = _scope({
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "attacker",
            "base_score": 50,
            "force_id": "first-levy",
            "name": "First Levy",
            "source_cohort_id": "council-levy",
            "manpower": 20,
            "force_type": "levy",
            "readiness": .8,
            "morale": .8,
            "currency_key": "gp",
            "currency_cost": 10,
            "supply_item_id": "rations",
            "supply_qty": 30,
        }],
    })
    _execute(engine, mobilize, _candidate(engine, mobilize), "mobilize-attacker")
    _mobilize_defender(engine)
    war = _scope({
        "allowed_kinds": ["polity.war.declare"],
        "war_declarations": [{
            "id": "border-response",
            "base_score": 40,
            "war_id": "border-war",
            "defender_faction_id": "rival",
            "casus_belli_kind": "claim",
            "casus_belli_id": "border-claim",
            "goals": [{"kind": "control", "location_id": "border"}],
            "force_id": "first-levy",
            "minimum_force_manpower": 20,
            "currency_key": "gp",
            "minimum_treasury": 50,
        }],
    })
    _execute(engine, war, _candidate(engine, war), "declare-war")
    raid = _scope({
        "allowed_kinds": ["polity.raid.plan"],
        "raids": [{
            "id": "border-raid-policy",
            "base_score": 30,
            "raid_id": "border-raid",
            "target_faction_id": "rival",
            "force_id": "first-levy",
            "target_location_id": "border",
            "route_id": "road",
            "supply_item_id": "rations",
            "supply_qty": 5,
        }],
    })
    _execute(engine, raid, _candidate(engine, raid), "plan-raid")
    if deploy:
        deployment = _scope({
            "allowed_kinds": ["polity.force.deploy"],
            "deployments": [{
                "id": "to-border",
                "base_score": 20,
                "force_id": "first-levy",
                "destination_location_id": "border",
                "route_id": "road",
                "supply_cost": 2,
            }],
        })
        _execute(engine, deployment, _candidate(engine, deployment), "deploy")


def _mobilize_defender(engine: WorldEngine) -> None:
    with engine._write_db() as db:
        politics = PoliticsKernel(engine)
        revision = engine._next_revision(db, "c")
        politics.mobilize_db(
            db,
            "c",
            "border-guard",
            faction_id="rival",
            name="Border Guard",
            location_id="border",
            source_cohort_id="rival-levy",
            manpower=10,
            force_type="levy",
            readiness=.5,
            morale=.5,
            currency_key="gp",
            currency_cost=10,
            supply_item_id="rations",
            supply_qty=10,
            revision=revision,
            when=START,
        )


def _resolution_scope() -> dict:
    return _scope({
        "allowed_kinds": ["polity.raid.resolve"],
        "raid_resolutions": [{
            "id": "resolve-border-raid",
            "base_score": 100,
            "raid_id": "border-raid",
            "defender_force_id": "border-guard",
            "resolution_model": AGGREGATE_BATTLE_MODEL,
        }],
    })


def _occupation_scope() -> dict:
    return _scope({
        "allowed_kinds": ["polity.territory.occupy"],
        "occupations": [{
            "id": "occupy-border",
            "base_score": 90,
            "raid_id": "border-raid",
            "war_id": "border-war",
            "force_id": "first-levy",
            "location_id": "border",
            "control": .75,
        }],
    })


def test_raid_resolution_requires_real_arrival_and_elapsed_route_time(tmp_path) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=False)
    scope = _resolution_scope()
    with engine._db() as db:
        kernel = CivilizationPolityKernel(engine)
        assert kernel.propose_db(db, "c", scope, START + timedelta(hours=4)) == []
    deployment = _scope({
        "allowed_kinds": ["polity.force.deploy"],
        "deployments": [{
            "id": "to-border",
            "base_score": 20,
            "force_id": "first-levy",
            "destination_location_id": "border",
            "route_id": "road",
            "supply_cost": 2,
        }],
    })
    _execute(engine, deployment, _candidate(engine, deployment), "deploy")
    with engine._db() as db:
        kernel = CivilizationPolityKernel(engine)
        assert kernel.propose_db(db, "c", scope, START + timedelta(hours=3)) == []
        assert [item["kind"] for item in kernel.propose_db(
            db, "c", scope, START + timedelta(hours=4)
        )] == ["polity.raid.resolve"]


def test_delayed_deployment_starts_a_fresh_receipted_travel_clock(tmp_path) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=False)
    deployment = _scope({
        "allowed_kinds": ["polity.force.deploy"],
        "deployments": [{
            "id": "late-to-border",
            "base_score": 20,
            "force_id": "first-levy",
            "destination_location_id": "border",
            "route_id": "road",
            "supply_cost": 2,
        }],
    })
    deployed_at = START + timedelta(days=5)
    _execute(
        engine,
        deployment,
        _candidate(engine, deployment, deployed_at),
        "late-deploy",
        deployed_at,
    )
    resolution = _resolution_scope()
    with engine._db() as db:
        kernel = CivilizationPolityKernel(engine)
        assert kernel.propose_db(db, "c", resolution, deployed_at) == []
        assert kernel.propose_db(
            db, "c", resolution, deployed_at + timedelta(hours=3, minutes=59)
        ) == []
        candidate = kernel.propose_db(
            db, "c", resolution, deployed_at + timedelta(hours=4)
        )[0]
        evidence = candidate["arguments"]["attacker_deployment"]
        assert evidence["deployed_world_time"] == deployed_at.isoformat()
        assert evidence["travel_hours"] == 4
        assert evidence["arrives_world_time"] == (
            deployed_at + timedelta(hours=4)
        ).isoformat()


def test_latest_redeployment_invalidates_older_arrival_evidence(tmp_path) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=True)
    def deploy(destination: str, key: str, when: datetime) -> None:
        with engine._write_db() as db:
            revision = engine._next_revision(db, "c")
            PoliticsKernel(engine).dispatch_db(
                db,
                "deploy_force",
                "c",
                {
                    "principal_kind": "faction",
                    "principal_id": "council",
                    "request_key": key,
                    "force_id": "first-levy",
                    "destination_location_id": destination,
                    "route_id": "road",
                    "supply_cost": 2,
                },
                revision=revision,
                world_time=when,
            )

    homebound_at = START + timedelta(hours=5)
    deploy("home", "back-home", homebound_at)
    resolution = _resolution_scope()
    with engine._db() as db:
        assert CivilizationPolityKernel(engine).propose_db(
            db, "c", resolution, homebound_at
        ) == []

    returned_at = homebound_at + timedelta(hours=4)
    deploy("border", "return-to-border", returned_at)
    with engine._db() as db:
        kernel = CivilizationPolityKernel(engine)
        assert kernel.propose_db(
            db, "c", resolution, returned_at + timedelta(hours=3, minutes=59)
        ) == []
        evidence = kernel.propose_db(
            db, "c", resolution, returned_at + timedelta(hours=4)
        )[0]["arguments"]["attacker_deployment"]
        assert evidence["deployed_world_time"] == returned_at.isoformat()
        assert evidence["arrives_world_time"] == (
            returned_at + timedelta(hours=4)
        ).isoformat()


def test_deployed_defender_cannot_fight_before_latest_receipted_arrival(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=True)

    def deploy_defender(destination: str, key: str, when: datetime) -> None:
        with engine._write_db() as db:
            revision = engine._next_revision(db, "c")
            PoliticsKernel(engine).dispatch_db(
                db,
                "deploy_force",
                "c",
                {
                    "principal_kind": "faction",
                    "principal_id": "rival",
                    "request_key": key,
                    "force_id": "border-guard",
                    "destination_location_id": destination,
                    "route_id": "road",
                    "supply_cost": 1,
                },
                revision=revision,
                world_time=when,
            )

    homebound_at = START + timedelta(hours=5)
    deploy_defender("home", "defender-home", homebound_at)
    returned_at = homebound_at + timedelta(hours=4)
    deploy_defender("border", "defender-border", returned_at)
    resolution = _resolution_scope()
    with engine._db() as db:
        kernel = CivilizationPolityKernel(engine)
        assert kernel.propose_db(
            db, "c", resolution, returned_at + timedelta(hours=3, minutes=59)
        ) == []
        candidate = kernel.propose_db(
            db, "c", resolution, returned_at + timedelta(hours=4)
        )[0]
        evidence = candidate["arguments"]["defender_deployment"]
        assert evidence["deployed_world_time"] == returned_at.isoformat()
        assert evidence["arrives_world_time"] == (
            returned_at + timedelta(hours=4)
        ).isoformat()


def test_versioned_resolution_conserves_force_cohort_and_commitment_losses(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=True)
    scope = _resolution_scope()
    when = START + timedelta(hours=4)
    result = _execute(engine, scope, _candidate(engine, scope, when), "resolve", when)
    resolution = result["resolution"]
    assert resolution["model"] == AGGREGATE_BATTLE_MODEL
    assert resolution["success"] is True
    assert resolution["attacker_strength"] == 12.8
    assert resolution["defender_strength"] == 2.5
    assert resolution["attacker_losses"] + resolution["defender_losses"] == pytest.approx(2)
    with engine._db() as db:
        raid = db.execute(
            "SELECT status,outcome_json FROM politics_raids WHERE campaign_id='c' AND id='border-raid'"
        ).fetchone()
        assert raid["status"] == "resolved"
        assert engine._loads(raid["outcome_json"])["success"] is True
        forces = {
            row["id"]: float(row["manpower"])
            for row in db.execute(
                "SELECT id,manpower FROM politics_forces WHERE campaign_id='c'"
            )
        }
        assert forces["first-levy"] == pytest.approx(20 - resolution["attacker_losses"])
        assert forces["border-guard"] == pytest.approx(10 - resolution["defender_losses"])
        cohorts = {
            row["id"]: float(row["count"])
            for row in db.execute(
                "SELECT id,count FROM population_cohorts WHERE campaign_id='c'"
            )
        }
        assert cohorts["council-levy"] == pytest.approx(
            40 - resolution["attacker_losses"]
        )
        assert cohorts["rival-levy"] == pytest.approx(
            30 - resolution["defender_losses"]
        )
        losses = db.execute(
            "SELECT SUM(count) FROM politics_force_losses WHERE campaign_id='c'"
        ).fetchone()[0]
        assert float(losses) == pytest.approx(2)


def test_resolution_rejects_raw_outcome_fields_and_stale_force_truth(tmp_path) -> None:
    engine = _engine(tmp_path)
    _prepare_planned_raid(engine, deploy=True)
    when = START + timedelta(hours=4)
    forged = _resolution_scope()
    forged["policy"]["raid_resolutions"][0]["success"] = True
    with engine._db() as db, pytest.raises(ValueError, match="closed contract"):
        CivilizationPolityKernel(engine).propose_db(db, "c", forged, when)
    scope = _resolution_scope()
    candidate = _candidate(engine, scope, when)
    with engine._write_db() as db:
        db.execute(
            "UPDATE politics_forces SET readiness=.1 WHERE campaign_id='c' AND id='border-guard'"
        )
    with pytest.raises(ValueError, match="no longer eligible|changed after proposal"):
        _execute(engine, scope, candidate, "stale-resolution", when)
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM politics_raids WHERE campaign_id='c' AND id='border-raid'"
        ).fetchone()[0] == "planned"
        assert db.execute(
            "SELECT COUNT(*) FROM politics_force_losses WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def _scheduled_run(tmp_path, name: str, chunks: list[int]) -> dict:
    engine = _engine(tmp_path, name)
    _prepare_planned_raid(engine, deploy=True)
    policy = {
        "polity": {
            "allowed_kinds": ["polity.raid.resolve", "polity.territory.occupy"],
            "raid_resolutions": _resolution_scope()["policy"]["raid_resolutions"],
            "occupations": _occupation_scope()["policy"]["occupations"],
        }
    }
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {
                "id": "warfare-loop",
                "domain": "strategy",
                "faction_id": "council",
                "location_id": "home",
                "policy": policy,
                "cadence_minutes": 1440,
            },
            revision=revision,
            when=START,
        )
    executed = 0
    for minutes in chunks:
        advanced = engine.advance_world("c", minutes, "autonomous warfare")
        executed += int(advanced["simulation"]["civilization_executed"])
    with engine._db() as db:
        decisions = []
        for row in db.execute(
            """SELECT world_time,status,result_json FROM civilization_decisions
               WHERE campaign_id='c' AND scope_id='warfare-loop' ORDER BY world_time"""
        ):
            result = engine._loads(row["result_json"])
            decisions.append((
                row["world_time"],
                row["status"],
                result.get("kind"),
                result.get("resolution"),
            ))
        return {
            "executed": executed,
            "raid": tuple(db.execute(
                "SELECT status,outcome_json FROM politics_raids WHERE campaign_id='c' AND id='border-raid'"
            ).fetchone()),
            "control": tuple(db.execute(
                """SELECT controller_faction_id,control,occupation_state,war_id
                   FROM politics_territorial_control
                   WHERE campaign_id='c' AND location_id='border'"""
            ).fetchone()),
            "forces": [tuple(row) for row in db.execute(
                "SELECT id,manpower,status FROM politics_forces WHERE campaign_id='c' ORDER BY id"
            )],
            "cohorts": [tuple(row) for row in db.execute(
                "SELECT id,count FROM population_cohorts WHERE campaign_id='c' ORDER BY id"
            )],
            "decisions": decisions,
        }


def _complete_scheduled_run(tmp_path, name: str, chunks: list[int]) -> dict:
    engine = _engine(tmp_path, name)
    _mobilize_defender(engine)
    policy = {
        "polity": {
            "allowed_kinds": [
                "polity.force.mobilize",
                "polity.war.declare",
                "polity.raid.plan",
                "polity.force.deploy",
                "polity.raid.resolve",
                "polity.territory.occupy",
            ],
            "mobilizations": [{
                "id": "attacker",
                "base_score": 100,
                "force_id": "first-levy",
                "name": "First Levy",
                "source_cohort_id": "council-levy",
                "manpower": 20,
                "force_type": "levy",
                "readiness": .8,
                "morale": .8,
                "currency_key": "gp",
                "currency_cost": 10,
                "supply_item_id": "rations",
                "supply_qty": 30,
            }],
            "war_declarations": [{
                "id": "border-response",
                "base_score": 90,
                "war_id": "border-war",
                "defender_faction_id": "rival",
                "casus_belli_kind": "claim",
                "casus_belli_id": "border-claim",
                "goals": [{"kind": "control", "location_id": "border"}],
                "force_id": "first-levy",
                "minimum_force_manpower": 20,
                "currency_key": "gp",
                "minimum_treasury": 50,
            }],
            "raids": [{
                "id": "border-raid-policy",
                "base_score": 80,
                "raid_id": "border-raid",
                "target_faction_id": "rival",
                "force_id": "first-levy",
                "target_location_id": "border",
                "route_id": "road",
                "supply_item_id": "rations",
                "supply_qty": 5,
            }],
            "deployments": [{
                "id": "to-border",
                "base_score": 70,
                "force_id": "first-levy",
                "destination_location_id": "border",
                "route_id": "road",
                "supply_cost": 2,
            }],
            "raid_resolutions": [{
                "id": "resolve-border-raid",
                "base_score": 60,
                "raid_id": "border-raid",
                "defender_force_id": "border-guard",
                "resolution_model": AGGREGATE_BATTLE_MODEL,
            }],
            "occupations": [{
                "id": "occupy-border",
                "base_score": 50,
                "raid_id": "border-raid",
                "war_id": "border-war",
                "force_id": "first-levy",
                "location_id": "border",
                "control": .75,
            }],
        }
    }
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {
                "id": "complete-warfare-loop",
                "domain": "strategy",
                "faction_id": "council",
                "location_id": "home",
                "policy": policy,
                "cadence_minutes": 1440,
            },
            revision=revision,
            when=START,
        )
    executed = 0
    kinds = []
    for minutes in chunks:
        advanced = engine.advance_world("c", minutes, "complete autonomous warfare")
        executed += int(advanced["simulation"]["civilization_executed"])
    with engine._db() as db:
        for row in db.execute(
            """SELECT result_json FROM civilization_decisions
               WHERE campaign_id='c' AND scope_id='complete-warfare-loop'
               ORDER BY world_time"""
        ):
            kinds.append(engine._loads(row["result_json"]).get("kind"))
        control = tuple(db.execute(
            """SELECT controller_faction_id,control,occupation_state,war_id
               FROM politics_territorial_control
               WHERE campaign_id='c' AND location_id='border'"""
        ).fetchone())
        raid = db.execute(
            """SELECT status,outcome_json FROM politics_raids
               WHERE campaign_id='c' AND id='border-raid'"""
        ).fetchone()
    return {
        "executed": executed,
        "kinds": kinds,
        "control": control,
        "raid": (raid["status"], engine._loads(raid["outcome_json"])),
    }


def test_normal_scheduler_closes_raid_to_control_with_chunk_parity(tmp_path) -> None:
    whole = _scheduled_run(tmp_path, "whole.sqlite3", [2880])
    chunked = _scheduled_run(tmp_path, "chunked.sqlite3", [1440, 1440])
    assert whole == chunked
    assert whole["executed"] == 2
    assert whole["control"] == ("council", .75, "occupied", "border-war")


def test_one_authored_policy_runs_the_complete_scheduler_warfare_chain(
    tmp_path,
) -> None:
    whole = _complete_scheduled_run(tmp_path, "complete-whole.sqlite3", [8640])
    chunked = _complete_scheduled_run(
        tmp_path, "complete-chunked.sqlite3", [1440] * 6
    )
    assert whole == chunked
    assert whole["executed"] == 6
    assert whole["kinds"] == [
        "polity.force.mobilize",
        "polity.war.declare",
        "polity.raid.plan",
        "polity.force.deploy",
        "polity.raid.resolve",
        "polity.territory.occupy",
    ]
    assert whole["raid"][0] == "resolved"
    assert whole["raid"][1]["success"] is True
    assert whole["control"] == ("council", .75, "occupied", "border-war")
