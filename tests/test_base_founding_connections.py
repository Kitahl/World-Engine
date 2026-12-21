"""One normal-scheduler founding chain from finite source assets to colony food."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.spatial import build_original_world, promote_spatial_package_db


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
PROVISIONS = "__item_provisions"


def _world_with_one_explicit_founding_policy(tmp_path):
    """Match the expansion fixture's real owners and WESPACE preconditions."""
    generated = build_original_world(
        [{"id": "home", "name": "Home", "x": 0, "y": 0,
          "state": {"population": 200}}],
        seed="base-founding-connections", namespace="base_founding",
        width=32, height=24, miles_per_unit=1,
        config={"template": "peninsula", "cell_area": 12},
        reserve_development=True,
    )
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Base founding connection", START.isoformat())
    place, location = generated["spatial"]["places"][0], generated["locations"][0]
    engine.upsert_location(
        "c", "home", "Home", region=place["region"],
        description=place["description"], x=location["x"], y=location["y"],
        tags=location["tags"], state=location["state"],
    )
    engine.upsert_faction("c", "owner", "Owner")
    engine.save_item_def(
        "c", PROVISIONS, "Provisions", base_price=1,
        metadata={"population_food_units": 500},
    )

    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated["spatial"])
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db, "c", "home", "owner", reason="fixture",
            revision=revision, when=START,
        )
        now = engine._now()
        db.execute(
            """INSERT INTO population_cohorts(
                   campaign_id,id,location_id,species,culture,faction_id,age_band,
                   livelihood,count,birth_rate_annual,death_rate_annual,
                   labor_participation,migration_affinity,health,wealth,
                   transition_rate_annual,state_json,last_processed_world_time,updated_at)
               VALUES('c','settlers','home','human','local','owner','adult',
                      'general',200,0,0,.5,1,.8,.5,0,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        # Exactly the founding assets: no second colony can be funded.
        economy._set_balance_db(db, "c", "faction", "owner", "gp", 5)
        economy._set_inventory_qty_db(
            db, "c", "location", "home", PROVISIONS, 5,
        )
        db.execute(
            """INSERT INTO settlement_labor(
                   campaign_id,location_id,occupation,demand,supply,filled,
                   productivity,wage_index,state_json,updated_world_time,updated_at)
               VALUES('c','home','general',10,10,10,1,1,?,?,?)""",
            ('{"politics_labor_reserved_filled":10}', START.isoformat(), now),
        )
        civilization = CivilizationKernel(engine)
        # This is deliberately explicit: completion should inherit this policy,
        # while its empty takeover list forbids a market from being invented.
        civilization.configure_scope_db(db, "c", {
            "id": "source-food", "domain": "economy", "faction_id": "owner",
            "location_id": "home", "policy": {
                "enabled": True, "allow_location_budget": False,
                "allow_local_public_markets": False, "currency_key": "gp",
                "food": {"daily_units_per_person": 1,
                         "reserve_floor_days": 0,
                         "max_purchase_units_per_day": 0,
                         "market_demand_takeover": []},
            },
        }, revision=revision, when=START)
        civilization.configure_scope_db(db, "c", {
            "id": "founding-policy", "domain": "settlement",
            "faction_id": "owner", "location_id": "home", "cadence_minutes": 60,
            "policy": {"expansion": {
                "enabled": True, "municipal_budget": False,
                "colonist_count": 20, "min_source_population": 100,
                "min_settlement_distance_miles": 1,
                "max_source_distance_miles": 100, "name_prefix": "New Home",
                "allowed_biomes": ["beach", "forest", "hills", "mountain",
                                   "plains", "snow", "tundra"],
                "biome_scores": {name: 1 for name in (
                    "beach", "forest", "hills", "mountain", "plains", "snow", "tundra"
                )},
                "founding": {
                    "work_required": 20,
                    "currency": {"key": "gp", "amount": 5},
                    "supplies": {"item_id": PROVISIONS, "amount": 5},
                    "labor": {"occupation": "general", "amount": 2},
                    "economy": {"capacity_qty_per_day": 25, "risk": .05,
                                "cost_per_qty": 0},
                },
            }},
        }, revision=revision, when=START)
    return engine


def test_normal_scheduler_founds_a_real_colony_with_finite_inherited_food(tmp_path):
    engine = _world_with_one_explicit_founding_policy(tmp_path)
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM economy_markets WHERE campaign_id='c'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c'").fetchone()[0] == 1

    # The first hourly civilization boundary creates an active project only.
    first = engine.advance_world("c", 60, "normal founding starts")
    assert first["simulation"]["civilization_executed"] >= 1
    with engine._db() as db:
        project = db.execute(
            """SELECT * FROM politics_projects WHERE campaign_id='c'
               AND project_kind='settlement.founding.v1'"""
        ).fetchone()
        assert project and project["status"] == "active"
        contract = engine._loads(project["metadata_json"])["civilization_expansion"]["contract"]
        destination = contract["site"]["location_id"]
        assert db.execute(
            "SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)
        ).fetchone() is None

    # No direct project completion helper: Politics and Civilization progress it.
    engine.advance_world("c", 30 * 1440 - 60, "normal founding completes")
    with engine._db() as db:
        project = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id='c' AND id=?", (project["id"],)
        ).fetchone()
        assert project["status"] == "completed"
        receipt = engine._loads(project["metadata_json"])["civilization_expansion"]["contract"]["receipt"]
        assert receipt["location_id"] == destination
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone()
        assert db.execute("SELECT 1 FROM spatial_places WHERE campaign_id='c' AND location_id=?", (destination,)).fetchone()
        assert db.execute("SELECT 1 FROM spatial_local_maps WHERE campaign_id='c' AND location_id=?", (destination,)).fetchone()
        assert db.execute("SELECT 1 FROM spatial_maps WHERE campaign_id='c' AND scope_id=?", (destination,)).fetchone()
        assert db.execute(
            "SELECT controller_faction_id FROM politics_territorial_control WHERE campaign_id='c' AND location_id=?",
            (destination,),
        ).fetchone()[0] == "owner"
        assert db.execute(
            """SELECT COUNT(*) FROM economy_routes WHERE campaign_id='c'
               AND (from_location_id=? OR to_location_id=?)""", (destination, destination)
        ).fetchone()[0] == 2
        # Inherited scope has no market takeover and actual colony stock is used.
        colony_scope = db.execute(
            """SELECT policy_json FROM civilization_scopes WHERE campaign_id='c'
               AND domain='economy' AND location_id=? AND enabled=1""", (destination,)
        ).fetchone()
        assert colony_scope is not None
        assert engine._loads(colony_scope["policy_json"])["food"]["market_demand_takeover"] == []
        assert db.execute("SELECT COUNT(*) FROM economy_markets WHERE campaign_id='c'").fetchone()[0] == 0
        source_people = db.execute(
            "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='settlers'"
        ).fetchone()[0]
        colony_people = db.execute(
            "SELECT COALESCE(SUM(count),0) FROM population_cohorts WHERE campaign_id='c' AND location_id=?",
            (destination,),
        ).fetchone()[0]
        total_people = db.execute(
            "SELECT COALESCE(SUM(count),0) FROM population_cohorts WHERE campaign_id='c'"
        ).fetchone()[0]
        total_gp = db.execute(
            "SELECT COALESCE(SUM(amount),0) FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'"
        ).fetchone()[0]
        total_provisions = db.execute(
            "SELECT COALESCE(SUM(qty),0) FROM inventories WHERE campaign_id='c' AND item_id=?", (PROVISIONS,)
        ).fetchone()[0]
        rows = db.execute(
            """SELECT result_json FROM civilization_decisions WHERE campaign_id='c'
               AND scope_id=(SELECT id FROM civilization_scopes WHERE campaign_id='c'
                             AND domain='economy' AND location_id=? LIMIT 1)
               AND status='executed'""", (destination,)
        ).fetchall()
        consumed_units = sum(
            float(engine._loads(row["result_json"])["consumption"]["consumed_food_units"])
            for row in rows
        )
        assert source_people == pytest.approx(180)
        assert colony_people == pytest.approx(20)
        assert total_people == pytest.approx(200)
        assert total_gp == pytest.approx(5)
        assert consumed_units > 0
        assert total_provisions == pytest.approx(5 - consumed_units / 500)
        assert 0 < total_provisions < 5
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
