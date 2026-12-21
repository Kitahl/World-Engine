from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_adapters import CivilizationRoutingAdapter
from world_engine.civilization_polities import POLITY_CONTRACT, CivilizationPolityKernel
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "polities.sqlite3")
    engine.ensure_campaign("c", "Polities", START.isoformat())
    for location_id in ("home", "border"):
        engine.upsert_location("c", location_id, location_id.title(), region="valley")
    engine.upsert_faction("c", "council", "Council", region="valley")
    engine.upsert_faction("c", "rival", "Rival", region="valley")
    for npc_id, faction_id in (
        ("alice", "council"), ("bob", "council"), ("outsider", "rival")
    ):
        engine.upsert_npc(
            "c", npc_id, npc_id.title(), hp=5, max_hp=5,
            location="home", faction_id=faction_id,
        )
    engine.upsert_faction(
        "c", "council", "Council", region="valley", leader_id="alice"
    )
    engine.save_item_def("c", "rations", "Rations", base_price=1)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO population_cohorts(
                   campaign_id,id,location_id,species,culture,faction_id,age_band,
                   livelihood,count,birth_rate_annual,death_rate_annual,
                   labor_participation,migration_affinity,health,wealth,
                   transition_rate_annual,state_json,last_processed_world_time,updated_at)
               VALUES('c','levy','home','human','local','council','adult','mixed',40,
                      0,0,.5,1,.8,.5,0,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 100)
        economy._set_inventory_qty_db(
            db, "c", "faction", "council", "rations", 100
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
            db, "c", "home", "council", reason="fixture authority",
            revision=revision, when=START,
        )
        politics.set_control_db(
            db, "c", "border", "rival", reason="fixture authority",
            revision=revision, when=START,
        )
        politics.add_claim_db(
            db, "c", "border-claim", claimant_faction_id="council",
            target_kind="location", target_id="border", claim_type="historic",
            strength=.7, revision=revision, when=START,
        )
    return engine


def _founding() -> dict:
    return {
        "id": "charter", "base_score": 100, "currency_key": "gp",
        "minimum_treasury": 50, "constituent_ids": ["alice", "bob"],
        "leader_id": "alice", "government_role_id": "steward",
        "government_role_title": "Steward",
        "objectives": ["Protect the valley"], "visibility": "public",
    }


def _scope(policy: dict) -> dict:
    return {
        "id": "home-polity", "domain": "strategy",
        "faction_id": "council", "location_id": "home", "policy": policy,
    }


def _execute(engine: WorldEngine, scope: dict, candidate: dict, key: str) -> dict:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return CivilizationPolityKernel(engine).execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key=key,
        )


def _form(engine: WorldEngine) -> None:
    scope = _scope({"allowed_kinds": ["polity.found"], "founding": _founding()})
    with engine._db() as db:
        candidate = CivilizationPolityKernel(engine).propose_db(
            db, "c", scope, START
        )[0]
    assert _execute(engine, scope, candidate, "found")["status"] == "formed"


def test_founding_establishes_constituent_government_without_new_sovereignty(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    kernel = CivilizationPolityKernel(engine)
    scope = _scope({"allowed_kinds": ["polity.found"], "founding": _founding()})
    with engine._db() as db:
        before_factions = db.execute(
            "SELECT COUNT(*) FROM factions WHERE campaign_id='c'"
        ).fetchone()[0]
        before_control = [tuple(row) for row in db.execute(
            """SELECT location_id,controller_faction_id,control,occupation_state
               FROM politics_territorial_control WHERE campaign_id='c' ORDER BY location_id"""
        )]
        before_balance = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind='faction' AND owner_id='council' AND currency_key='gp'"""
        ).fetchone()[0]
        candidate = kernel.propose_db(db, "c", scope, START)[0]
    result = _execute(engine, scope, candidate, "found")
    assert result["status"] == "formed"
    assert result["government_role"]["holder_id"] == "alice"
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM factions WHERE campaign_id='c'"
        ).fetchone()[0] == before_factions
        assert [tuple(row) for row in db.execute(
            """SELECT location_id,controller_faction_id,control,occupation_state
               FROM politics_territorial_control WHERE campaign_id='c' ORDER BY location_id"""
        )] == before_control
        assert db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind='faction' AND owner_id='council' AND currency_key='gp'"""
        ).fetchone()[0] == before_balance
        profile = db.execute(
            """SELECT kind,state_json FROM organization_profiles
               WHERE campaign_id='c' AND faction_id='council'"""
        ).fetchone()
        assert profile["kind"] == "polity"
        assert "controlled_location" not in profile["state_json"]
        members = db.execute(
            """SELECT actor_id,status FROM organization_memberships
               WHERE campaign_id='c' AND faction_id='council' ORDER BY actor_id"""
        ).fetchall()
        assert [tuple(row) for row in members] == [
            ("alice", "active"), ("bob", "active")
        ]


def test_founding_requires_owner_control_funds_and_matching_local_constituents(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    kernel = CivilizationPolityKernel(engine)
    policy = {"allowed_kinds": ["polity.found"], "founding": _founding()}
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "faction", "council", "gp", 49
        )
    with engine._db() as db:
        assert kernel.propose_db(db, "c", _scope(policy), START) == []
    foreign = _founding()
    foreign["constituent_ids"] = ["alice", "outsider"]
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "faction", "council", "gp", 100
        )
    with engine._db() as db:
        assert kernel.propose_db(
            db, "c", _scope({"allowed_kinds": ["polity.found"],
                              "founding": foreign}), START
        ) == []
    with engine._write_db() as db:
        db.execute(
            "UPDATE factions SET leader_id='bob' WHERE campaign_id='c' AND id='council'"
        )
    with engine._db() as db:
        assert kernel.propose_db(db, "c", _scope(policy), START) == []
    forged_scope = _scope(policy)
    forged_scope["faction_id"] = "rival"
    with engine._db() as db, pytest.raises(PermissionError):
        kernel.propose_db(db, "c", forged_scope, START)


def test_label_only_profile_cannot_unlock_strategic_authority(tmp_path) -> None:
    engine = _engine(tmp_path)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        OrganizationKernel(engine)._save_profile_db(
            db, "c", "council", kind="polity", objectives=["A label"],
            visibility="public", state={}, revision=revision,
            world_time=START.isoformat(),
        )
    scope = _scope({
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "raise", "base_score": 2, "force_id": "unlawful-force",
            "name": "Unlawful Force", "source_cohort_id": "levy", "manpower": 8,
            "force_type": "levy", "readiness": .8, "morale": .8,
            "currency_key": "gp", "currency_cost": 1,
            "supply_item_id": "rations", "supply_qty": 5,
        }],
    })
    with engine._db() as db:
        assert CivilizationPolityKernel(engine).propose_db(
            db, "c", scope, START
        ) == []


def test_government_label_on_nonleader_cannot_forge_authority(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    organization = OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        organization._save_profile_db(
            db, "c", "council", kind="polity", objectives=["A forged charter"],
            visibility="public",
            state={"civilization_polity": {"contract": POLITY_CONTRACT}},
            revision=revision, world_time=START.isoformat(),
        )
        organization._save_role_db(
            db, "c", "council", "forged-ruler", title="Self-proclaimed ruler",
            rank=100, succession_enabled=True, state={"government": True},
            revision=revision, world_time=START.isoformat(),
        )
        organization._set_membership_db(
            db, "c", "council", "npc", "bob",
            eligible_role_ids=["forged-ruler"], state={"constituent": True},
            revision=revision, world_time=START.isoformat(),
        )
        organization._assign_role_db(
            db, "c", "council", "forged-ruler", "npc", "bob",
            revision=revision, world_time=START.isoformat(),
        )

    scope = _scope({
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "raise", "base_score": 2, "force_id": "forged-force",
            "name": "Forged Force", "source_cohort_id": "levy", "manpower": 8,
            "force_type": "levy", "readiness": .8, "morale": .8,
            "currency_key": "gp", "currency_cost": 1,
            "supply_item_id": "rations", "supply_qty": 5,
        }],
    })
    with engine._db() as db:
        assert CivilizationPolityKernel(engine).propose_db(
            db, "c", scope, START
        ) == []


def test_lawful_successor_keeps_government_authority_after_founder_death_and_travel(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _form(engine)
    engine.upsert_npc(
        "c", "carol", "Carol", hp=5, max_hp=5,
        location="border", faction_id="council",
    )
    organization = OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        organization._set_membership_db(
            db, "c", "council", "npc", "carol",
            eligible_role_ids=["steward"], state={"constituent": True},
            revision=revision, world_time=START.isoformat(),
        )
        db.execute(
            "UPDATE factions SET leader_id='carol' WHERE campaign_id='c' AND id='council'"
        )
        organization._assign_role_db(
            db, "c", "council", "steward", "npc", "carol",
            revision=revision, world_time=START.isoformat(),
        )
        db.execute(
            "UPDATE npcs SET status='dead',hp=0 WHERE campaign_id='c' AND id='alice'"
        )

    scope = _scope({
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "successor-levy", "base_score": 2,
            "force_id": "successor-force", "name": "Successor Force",
            "source_cohort_id": "levy", "manpower": 8, "force_type": "levy",
            "readiness": .8, "morale": .8, "currency_key": "gp",
            "currency_cost": 1, "supply_item_id": "rations", "supply_qty": 5,
        }],
    })
    with engine._db() as db:
        candidates = CivilizationPolityKernel(engine).propose_db(
            db, "c", scope, START
        )
    assert [item["kind"] for item in candidates] == ["polity.force.mobilize"]


def test_resource_backed_mobilization_lawful_war_and_planned_raid(tmp_path) -> None:
    engine = _engine(tmp_path)
    _form(engine)
    kernel = CivilizationPolityKernel(engine)
    mobilize_policy = {
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "raise-levy", "base_score": 30, "force_id": "first-levy",
            "name": "First Levy", "source_cohort_id": "levy", "manpower": 10,
            "force_type": "levy", "readiness": .6, "morale": .7,
            "currency_key": "gp", "currency_cost": 10,
            "supply_item_id": "rations", "supply_qty": 20,
        }],
    }
    mobilize_scope = _scope(mobilize_policy)
    with engine._db() as db:
        candidate = kernel.propose_db(db, "c", mobilize_scope, START)[0]
    mobilized = _execute(engine, mobilize_scope, candidate, "mobilize")
    assert mobilized["politics"]["status"] == "mobilized"
    war_policy = {
        "allowed_kinds": ["polity.war.declare"],
        "war_declarations": [{
            "id": "border-response", "base_score": 20, "war_id": "border-war",
            "defender_faction_id": "rival", "casus_belli_kind": "claim",
            "casus_belli_id": "border-claim",
            "goals": [{"kind": "control", "location_id": "border"}],
            "force_id": "first-levy", "minimum_force_manpower": 10,
            "currency_key": "gp", "minimum_treasury": 50,
        }],
    }
    war_scope = _scope(war_policy)
    with engine._db() as db:
        candidate = kernel.propose_db(db, "c", war_scope, START)[0]
    war = _execute(engine, war_scope, candidate, "war")
    assert war["politics"]["status"] == "active"
    raid_policy = {
        "allowed_kinds": ["polity.raid.plan"],
        "raids": [{
            "id": "border-raid-policy", "base_score": 10,
            "raid_id": "border-raid", "target_faction_id": "rival",
            "force_id": "first-levy", "target_location_id": "border",
            "route_id": "road", "supply_item_id": "rations", "supply_qty": 5,
        }],
    }
    raid_scope = _scope(raid_policy)
    with engine._db() as db:
        candidate = kernel.propose_db(db, "c", raid_scope, START)[0]
    raid = _execute(engine, raid_scope, candidate, "raid")
    assert raid["politics"]["status"] == "planned"
    assert raid["politics"]["metadata"]["civilization_polity"] == {
        "active_war_id": "border-war"
    }


def test_deployment_uses_owned_force_route_capacity_and_current_supply(tmp_path) -> None:
    engine = _engine(tmp_path)
    _form(engine)
    kernel = CivilizationPolityKernel(engine)
    mobilize = {
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": "raise", "base_score": 2, "force_id": "scouts",
            "name": "Scouts", "source_cohort_id": "levy", "manpower": 8,
            "force_type": "scouts", "readiness": .8, "morale": .8,
            "currency_key": "gp", "currency_cost": 1,
            "supply_item_id": "rations", "supply_qty": 5,
        }],
    }
    mobilize_scope = _scope(mobilize)
    with engine._db() as db:
        candidate = kernel.propose_db(db, "c", mobilize_scope, START)[0]
    _execute(engine, mobilize_scope, candidate, "raise")
    deploy_scope = _scope({
        "allowed_kinds": ["polity.force.deploy"],
        "deployments": [{
            "id": "to-border", "base_score": 1, "force_id": "scouts",
            "destination_location_id": "border", "route_id": "road",
            "supply_cost": 2,
        }],
    })
    with engine._db() as db:
        candidate = kernel.propose_db(db, "c", deploy_scope, START)[0]
    deployed = _execute(engine, deploy_scope, candidate, "deploy")
    assert deployed["politics"]["location_id"] == "border"
    assert deployed["politics"]["supply_remaining"] == 3


def test_production_scheduler_forms_polity_once_through_strategy_facade(tmp_path) -> None:
    engine = _engine(tmp_path)
    civilization = CivilizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        civilization.configure_scope_db(
            db, "c", {
                **_scope({"polity": {
                    "allowed_kinds": ["polity.found"], "founding": _founding(),
                }}),
                "cadence_minutes": 1440,
            }, revision=revision, when=START,
        )
    advanced = engine.advance_world("c", 1440, "polity founding boundary")
    assert advanced["simulation"]["civilization_executed"] == 1
    with engine._db() as db:
        decision = db.execute(
            """SELECT status,result_json FROM civilization_decisions
               WHERE campaign_id='c' AND scope_id='home-polity'"""
        ).fetchone()
        assert decision["status"] == "executed"
        assert engine._loads(decision["result_json"])["status"] == "formed"
        assert db.execute(
            """SELECT COUNT(*) FROM organization_profiles
               WHERE campaign_id='c' AND faction_id='council' AND kind='polity'"""
        ).fetchone()[0] == 1


def test_routing_wrapper_is_exclusive_and_does_not_mutate_scope(tmp_path) -> None:
    engine = _engine(tmp_path)
    inner = {"allowed_kinds": ["polity.found"], "founding": _founding()}
    scope = _scope({"polity": inner})
    original = engine._loads(engine._dumps(scope))
    target, routed = CivilizationRoutingAdapter(engine, "strategy")._target(scope)
    assert isinstance(target, CivilizationPolityKernel)
    assert routed["policy"] == inner
    assert routed["policy"] is not inner
    assert scope == original
    for invalid in (
        {"polity": inner, "allowed_kinds": []},
        {"polity": inner, "infrastructure": {}},
    ):
        with pytest.raises(ValueError, match="cannot mix"):
            CivilizationRoutingAdapter(engine, "strategy")._target(
                _scope(invalid)
            )
    with pytest.raises(ValueError, match="incompatible"):
        CivilizationRoutingAdapter(engine, "settlement")._target(scope)
