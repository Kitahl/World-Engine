"""Checklist 113-132 evidence through public character actions and real cascades.

World setup in this module is authoritative fixture seeding.  It is not used as
evidence that a player may configure civic policy, territorial control, spatial
maps, population, or civilization scopes.  Every organization/resource/civic
mutation asserted as player-visible goes through ``resolve_turn``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.population import PopulationKernel
from world_engine.politics import PoliticsKernel
from world_engine.save_slots import SaveSlotKernel
from world_engine.world_systems import WorldSystemsKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    capability: str,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
) -> dict[str, Any]:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode=mode,
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )
    assert result["status"] == ("planned" if mode == "plan" else "completed"), json.dumps(
        result, sort_keys=True
    )
    return result


def _organization_turn(
    engine: WorldEngine,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
) -> dict[str, Any]:
    return _turn(engine, "player.organizations.interact", parameters, key, mode=mode)


def _civic_turn(
    engine: WorldEngine,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
) -> dict[str, Any]:
    return _turn(engine, "player.organization_civic.interact", parameters, key, mode=mode)


def _install_surface(engine: WorldEngine) -> None:
    settlement = Settlement(
        width=40,
        height=40,
        name="Town",
        footprint=[(0, 0), (40, 0), (40, 40), (0, 40)],
        wards=[
            Ward(
                id=1,
                polygon=[(0, 0), (40, 0), (40, 40), (0, 40)],
                center=(20, 20),
                name="Commons",
                kind="market",
            )
        ],
        lots=[],
    )
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(
                   campaign_id,atlas_id,contract_version,mode,name,width_units,
                   height_units,miles_per_unit,bounds_json,terrain_json,
                   features_json,provenance_json,semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0','original','Atlas',40,40,1,
                      '{}','{}','[]','{}','fixture',?,?)""",
            (now, now),
        )
        db.execute(
            """INSERT INTO spatial_local_maps(
                   campaign_id,map_id,atlas_id,location_id,width_units,height_units,
                   settlement_json,metadata_json,updated_at)
               VALUES('c','local:town','atlas','town',40,40,?,?,?)""",
            (
                json.dumps(settlement.to_dict(), sort_keys=True),
                json.dumps({"meters_per_unit": 10}, sort_keys=True),
                now,
            ),
        )
        first = WorldSystemsKernel(engine).prepare_surface_db(db, "c", "town")
        replay = WorldSystemsKernel(engine).prepare_surface_db(db, "c", "town")
        assert first["created"] is True
        assert replay["created"] is False


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Civic cascade", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_location("c", "origin", "Overcrowded Origin", region="heartland")
    engine.save_location_link("c", "origin", "town", 1, bidirectional=True)
    engine.upsert_faction("c", "council", "Town Council", region="heartland")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_npc(
        "c",
        "builder",
        "Builder",
        hp=10,
        max_hp=10,
        location="town",
        stats={"player_organization_willingness": {"version": 1, "status": "willing"}},
    )
    engine.save_item_def("c", "timber", "Timber", base_price=1)
    engine.save_item_def("c", "tools", "Tools", base_price=1)
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    _install_surface(engine)

    population = PopulationKernel(engine)
    population.save_settlement(
        "c",
        "town",
        housing_capacity=9,
        water_capacity=100,
        prosperity=1,
        stability=1,
        attractiveness=1,
        state={"service_model": "off"},
    )
    population.save_settlement(
        "c",
        "origin",
        housing_capacity=5,
        water_capacity=100,
        prosperity=0,
        stability=0,
        attractiveness=0,
        state={"service_model": "off"},
    )
    population.save_cohort(
        "c",
        "town-residents",
        "town",
        count=10,
        birth_rate_annual=0,
        death_rate_annual=0,
        labor_participation=1,
        migration_affinity=0,
        livelihood="general",
    )
    population.save_cohort(
        "c",
        "origin-residents",
        "origin",
        count=20,
        birth_rate_annual=0,
        death_rate_annual=0,
        labor_participation=1,
        migration_affinity=2,
        livelihood="general",
    )
    population.configure(
        "c", max_migration_fraction_per_day=1, minimum_pull_delta=0
    )

    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','toolmaking','craft','{}','tools',1,NULL,10,1,NULL,'{}',?)""",
            (now,),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 20)
        economy._set_inventory_qty_db(db, "c", "character", "hero", "timber", 4)
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "council",
            control=1,
            occupation_state="controlled",
            reason="authoritative fixture control",
            revision=revision,
            when=START,
        )
        db.execute(
            """UPDATE population_state SET migration_pressure=1
               WHERE campaign_id='c' AND location_id='origin'"""
        )

    EconomyKernel(engine).save_producer(
        "c",
        "workshop",
        "town",
        "location",
        "town",
        "toolmaking",
        batches_per_day=1,
    )

    housing_blueprint = {
        "id": "housing-v1",
        "service_kind": "housing",
        "name": "Homes",
        "capacity": 10,
        "work_required": 1,
        "currency": {"key": "gp", "amount": 5},
        "material": {
            "item_id": "timber",
            "amount": 2,
            "structural_material": "wood",
        },
        "labor": {"occupation": "general", "amount": 1},
        "footprint": {"width": 6, "height": 6},
        "physical": {"terrain": "wood homes", "terrain_hp": 30},
        "enterable": True,
    }
    research_program = {
        "id": "better-tools",
        "foundational": True,
        "name": "Improved workshop methods",
        "project_kind": "research_program",
        "work_required": 1,
        "requirements": [
            {"resource_kind": "currency", "resource_key": "gp", "amount": 5},
            {"resource_kind": "labor", "resource_key": "general", "amount": 1},
        ],
        "prerequisite_project_ids": [],
        "prerequisite_adoption_ids": [],
        "producer_ids": ["workshop"],
        "rate_multiplier": 2,
        "maximum_batches_per_day": 2,
        "visibility": "public",
        "base_score": 1,
    }
    civilization = CivilizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        civilization.configure_scope_db(
            db,
            "c",
            {
                "id": "town-housing",
                "domain": "settlement",
                "faction_id": "council",
                "location_id": "town",
                "cadence_minutes": 1440,
                "policy": {
                    "enabled": True,
                    "municipal_budget": True,
                    "canonical_local_development": False,
                    "blueprints": [housing_blueprint],
                },
            },
            revision=revision,
            when=START,
        )
        civilization.configure_scope_db(
            db,
            "c",
            {
                "id": "town-research",
                "domain": "research",
                "faction_id": "council",
                "location_id": "town",
                "cadence_minutes": 1440,
                "policy": {
                    "allowed_kinds": ["research.start", "research.adopt"],
                    "allow_location_producers": True,
                    "municipal_budget": True,
                    "programs": [research_program],
                },
            },
            revision=revision,
            when=START,
        )
    return engine


def _ledger(engine: WorldEngine, faction_id: str | None = None) -> dict[str, Any]:
    with engine._db() as db:
        economy = EconomyKernel(engine)
        owners = [("character", "hero"), ("location", "town")]
        if faction_id is not None:
            owners.insert(1, ("faction", faction_id))
        return {
            "campaign": tuple(
                db.execute(
                    "SELECT world_time,revision FROM campaigns WHERE id='c'"
                ).fetchone()
            ),
            "gp": {
                f"{kind}:{owner}": economy._balance_db(
                    db, "c", kind, owner, "gp"
                )
                for kind, owner in owners
            },
            "timber": {
                f"{kind}:{owner}": economy._inventory_qty_db(
                    db, "c", kind, owner, "timber"
                )
                for kind, owner in owners
            },
            "projects": db.execute(
                "SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'"
            ).fetchone()[0],
            "organization_commands": db.execute(
                "SELECT COUNT(*) FROM player_organization_commands WHERE campaign_id='c'"
            ).fetchone()[0],
            "civic_commands": db.execute(
                "SELECT COUNT(*) FROM player_organization_civic_commands WHERE campaign_id='c'"
            ).fetchone()[0],
        }


def test_public_association_donations_feed_autonomous_capacity_migration_and_development(
    tmp_path: Path,
) -> None:
    path = tmp_path / "world.sqlite3"
    engine = _world(path)

    formed = _organization_turn(
        engine,
        {"action": "form", "name": "Builders Circle", "purpose": "Fund civic works."},
        "form-builders",
    )
    faction_id = formed["steps"][0]["result"]["organization"]["faction_id"]
    # Establish the shared-ledger limits before the governance detail.  The
    # regression below separately proves that adding a ranked officer does not
    # silently displace this founder's resource authority.
    _organization_turn(
        engine,
        {
            "action": "set_resource_policy",
            "faction_id": faction_id,
            "currency_key": "gp",
            "max_money_contribution": 10,
            "max_item_contribution_qty": 2,
            "max_labor_minutes": 60,
            "max_money_benefit": 10,
            "max_item_benefit_qty": 2,
        },
        "resource-policy",
    )
    invited = _organization_turn(
        engine,
        {"action": "invite", "faction_id": faction_id, "npc_id": "builder"},
        "invite-builder",
    )
    assert invited["steps"][0]["result"]["accepted"] is True
    role = _organization_turn(
        engine,
        {
            "action": "create_role",
            "faction_id": faction_id,
            "role_id": "steward",
            "title": "Works Steward",
            "rank": 2,
            "succession_enabled": True,
        },
        "create-steward",
    )["steps"][0]["result"]["role"]
    assigned = _organization_turn(
        engine,
        {
            "action": "assign_role",
            "faction_id": faction_id,
            "role_id": "steward",
            "npc_id": "builder",
        },
        "assign-steward",
    )["steps"][0]["result"]["role"]
    assert (role["rank"], role["succession_enabled"]) == (2, True)
    assert (assigned["holder_kind"], assigned["holder_id"]) == ("npc", "builder")
    _organization_turn(
        engine,
        {
            "action": "contribute_money",
            "faction_id": faction_id,
            "currency_key": "gp",
            "amount": 10,
        },
        "contribute-money",
    )
    _organization_turn(
        engine,
        {
            "action": "contribute_item",
            "faction_id": faction_id,
            "item_id": "timber",
            "qty": 2,
        },
        "contribute-timber",
    )
    shared = _organization_turn(
        engine,
        {"action": "resource_status", "faction_id": faction_id},
        "read-resources",
    )["steps"][0]["result"]["resources"]
    assert shared["treasury"] == [{"currency_key": "gp", "amount": 10.0}]
    assert shared["item_store"] == [{"item_id": "timber", "qty": 2.0}]

    before_plan = _ledger(engine, faction_id)
    planned = _civic_turn(
        engine,
        {
            "action": "donate_money",
            "faction_id": faction_id,
            "currency_key": "gp",
            "amount": 10,
        },
        "plan-civic-money",
        mode="plan",
    )
    assert planned["capability_plan"][0]["capability_id"] == (
        "player.organization_civic.interact"
    )
    assert _ledger(engine, faction_id) == before_plan

    money = _civic_turn(
        engine,
        {
            "action": "donate_money",
            "faction_id": faction_id,
            "currency_key": "gp",
            "amount": 10,
        },
        "donate-civic-money",
    )
    _civic_turn(
        engine,
        {
            "action": "donate_item",
            "faction_id": faction_id,
            "item_id": "timber",
            "qty": 2,
        },
        "donate-civic-timber",
    )
    after_donation = _ledger(engine, faction_id)
    assert sum(after_donation["gp"].values()) == pytest.approx(20)
    assert sum(after_donation["timber"].values()) == pytest.approx(4)
    assert after_donation["gp"][f"faction:{faction_id}"] == 0
    assert after_donation["gp"]["location:town"] == 10
    assert after_donation["timber"][f"faction:{faction_id}"] == 0
    assert after_donation["timber"]["location:town"] == 2

    reopened = WorldEngine(path)
    replay = _civic_turn(
        reopened,
        {
            "action": "donate_money",
            "faction_id": faction_id,
            "currency_key": "gp",
            "amount": 10,
        },
        "donate-civic-money",
    )
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == money["steps"]
    assert _ledger(reopened, faction_id) == after_donation

    advanced = reopened.advance_world(
        "c", 3 * 24 * 60, "autonomous civic construction and development"
    )
    simulation = advanced["simulation"]
    assert simulation["civilization_executed"] >= 3
    assert simulation["politics_projects_completed"] == 2
    assert simulation["population_migration"] > 0

    with reopened._db() as db:
        economy = EconomyKernel(reopened)
        projects = db.execute(
            """SELECT project_kind,status FROM politics_projects
               WHERE campaign_id='c' ORDER BY project_kind"""
        ).fetchall()
        capacity = db.execute(
            """SELECT capacity,active FROM settlement_capacity_contributions
               WHERE campaign_id='c' AND location_id='town'"""
        ).fetchone()
        populations = {
            str(row["location_id"]): float(row["population"])
            for row in db.execute(
                """SELECT location_id,population FROM population_state
                   WHERE campaign_id='c' AND location_id IN ('origin','town')"""
            )
        }
        producer_rate = db.execute(
            """SELECT batches_per_day FROM economy_producers
               WHERE campaign_id='c' AND id='workshop'"""
        ).fetchone()["batches_per_day"]
        adoption_count = db.execute(
            "SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'"
        ).fetchone()[0]
        commitments = db.execute(
            """SELECT resource_kind,status,amount FROM politics_commitments
               WHERE campaign_id='c' ORDER BY purpose_id,resource_kind"""
        ).fetchall()
        final_gp = sum(
            economy._balance_db(db, "c", kind, owner, "gp")
            for kind, owner in (
                ("character", "hero"),
                ("faction", faction_id),
                ("location", "town"),
            )
        )
        final_timber = sum(
            economy._inventory_qty_db(db, "c", kind, owner, "timber")
            for kind, owner in (
                ("character", "hero"),
                ("faction", faction_id),
                ("location", "town"),
            )
        )

    assert [tuple(row) for row in projects] == [
        ("construction.v1", "completed"),
        ("research_program", "completed"),
    ]
    assert (float(capacity["capacity"]), int(capacity["active"])) == (10, 1)
    assert populations["origin"] + populations["town"] == pytest.approx(30)
    assert populations["origin"] < 20
    assert populations["town"] > 10
    assert float(producer_rate) == pytest.approx(2)
    assert adoption_count == 1
    assert {(row["resource_kind"], row["status"]) for row in commitments} == {
        ("currency", "consumed"),
        ("inventory", "consumed"),
        ("labor", "released"),
    }
    # The two municipal projects consumed exactly the resources donated for
    # them; transfers never duplicated either asset.
    assert final_gp == pytest.approx(10)
    assert final_timber == pytest.approx(2)

    durable = WorldEngine(path)
    with durable._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM politics_projects
               WHERE campaign_id='c' AND status='completed'"""
        ).fetchone()[0] == 2
        assert db.execute(
            """SELECT COUNT(*) FROM settlement_capacity_contributions
               WHERE campaign_id='c' AND active=1"""
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'"
        ).fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_ranked_officer_does_not_replace_founder_resource_authority_until_step_down(
    tmp_path: Path,
) -> None:
    """One canonical leader predicate governs public reference and execution.

    The final NPC call uses the organization domain kernel only to prove that
    the explicit successor now owns canonical authority; it is not evidence
    that an NPC or player can bypass the controlled-character public surface.
    """
    engine = WorldEngine(tmp_path / "authority.sqlite3")
    engine.ensure_campaign("c", "Association authority", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_npc(
        "c",
        "builder",
        "Builder",
        hp=10,
        max_hp=10,
        location="town",
        stats={"player_organization_willingness": {"version": 1, "status": "willing"}},
    )
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    faction_id = _organization_turn(
        engine,
        {"action": "form", "name": "Builders", "purpose": "Maintain the town."},
        "authority-form",
    )["steps"][0]["result"]["organization"]["faction_id"]
    _organization_turn(
        engine,
        {"action": "invite", "faction_id": faction_id, "npc_id": "builder"},
        "authority-invite",
    )
    _organization_turn(
        engine,
        {
            "action": "create_role",
            "faction_id": faction_id,
            "role_id": "steward",
            "title": "Works Steward",
            "rank": 99,
            "succession_enabled": True,
        },
        "authority-role",
    )
    _organization_turn(
        engine,
        {
            "action": "assign_role",
            "faction_id": faction_id,
            "role_id": "steward",
            "npc_id": "builder",
        },
        "authority-assign",
    )

    # Rank is descriptive for a player-founded association; it does not silently
    # move the founder seat or grant leader-owned resource powers.
    with pytest.raises(PermissionError, match="leader role"):
        OrganizationKernel(engine).set_resource_policy(
            "c",
            faction_id,
            "npc",
            "builder",
            currency_key="gp",
            max_money_contribution=5,
            max_item_contribution_qty=5,
            max_labor_minutes=60,
            max_money_benefit=5,
            max_item_benefit_qty=5,
        )
    founder_policy = _organization_turn(
        engine,
        {
            "action": "set_resource_policy",
            "faction_id": faction_id,
            "currency_key": "gp",
            "max_money_contribution": 5,
            "max_item_contribution_qty": 5,
            "max_labor_minutes": 60,
            "max_money_benefit": 5,
            "max_item_benefit_qty": 5,
        },
        "authority-founder-policy",
    )
    assert founder_policy["steps"][0]["result"]["policy"]["set_by_id"] == "hero"

    _organization_turn(
        engine,
        {"action": "step_down", "faction_id": faction_id, "npc_id": "builder"},
        "authority-step-down",
    )
    former = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{
            "capability": "player.organizations.interact",
            "parameters": {
                "action": "set_resource_policy",
                "faction_id": faction_id,
                "currency_key": "gp",
                "max_money_contribution": 4,
                "max_item_contribution_qty": 4,
                "max_labor_minutes": 30,
                "max_money_benefit": 4,
                "max_item_benefit_qty": 4,
            },
        }],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key="authority-former-founder",
    )
    assert former["status"] == "failed"
    assert former["steps"][0]["error"] == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }

    successor_policy = OrganizationKernel(engine).set_resource_policy(
        "c",
        faction_id,
        "npc",
        "builder",
        currency_key="gp",
        max_money_contribution=4,
        max_item_contribution_qty=4,
        max_labor_minutes=30,
        max_money_benefit=4,
        max_item_benefit_qty=4,
    )
    assert (successor_policy["set_by_kind"], successor_policy["set_by_id"]) == (
        "npc",
        "builder",
    )
