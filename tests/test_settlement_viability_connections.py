"""Independent scheduler coverage for the bounded settlement-viability contract."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_expansion import CivilizationExpansionKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel
from world_engine.spatial import _mapwright, build_original_world, promote_spatial_package_db


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
PROVISIONS = "__item_provisions"
TIMBER = "__item_timber"


def _viability(*, minimum_usable_cells=3, require_freshwater=True):
    return {
        "cooldown_days": 0,
        "minimum_elapsed_days": 2,
        "catchment_radius_steps": 1,
        "minimum_usable_cells": minimum_usable_cells,
        "require_freshwater": require_freshwater,
        "minimum_currency_reserve": 5,
        "minimum_supply_reserve": 1,
        "minimum_source_food_days": 1,
        "daily_food_units_per_person": 1,
        "construction_material": {
            "item_id": TIMBER, "amount": 2, "minimum_source_reserve": 1,
        },
    }


def _policy(*, viability=None, sites=None):
    result = {
        "enabled": True, "municipal_budget": False,
        "colonist_count": 20, "min_source_population": 180,
        "min_settlement_distance_miles": 1, "max_source_distance_miles": 100,
        "name_prefix": "Viable Home",
        "allowed_biomes": ["beach", "forest", "hills", "mountain", "plains", "snow", "tundra"],
        "biome_scores": {name: 1 for name in (
            "beach", "forest", "hills", "mountain", "plains", "snow", "tundra"
        )},
        "founding": {
            "work_required": 1,
            "currency": {"key": "gp", "amount": 5},
            "supplies": {"item_id": PROVISIONS, "amount": 5},
            "labor": {"occupation": "general", "amount": 2},
            "economy": {"capacity_qty_per_day": 25, "risk": .05, "cost_per_qty": 0},
        },
        "viability": viability if viability is not None else _viability(),
    }
    if sites is not None:
        result["sites"] = sites
    return result


def _world(tmp_path):
    """Actual TerrainResult fixture; no invented cells, water, or resources."""
    generated = build_original_world(
        [{"id": "home", "name": "Home", "x": 0, "y": 0,
          "state": {"population": 200}}],
        seed="settlement-viability-connections", namespace="settlement_viability",
        width=32, height=24, miles_per_unit=1,
        config={"template": "peninsula", "cell_area": 12},
        reserve_development=True,
    )
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Settlement viability", START.isoformat())
    place, location = generated["spatial"]["places"][0], generated["locations"][0]
    engine.upsert_location(
        "c", "home", "Home", region=place["region"], description=place["description"],
        x=location["x"], y=location["y"], tags=location["tags"], state=location["state"],
    )
    engine.upsert_faction("c", "owner", "Owner")
    engine.save_item_def("c", PROVISIONS, "Provisions", metadata={"population_food_units": 500})
    engine.save_item_def("c", TIMBER, "Timber")
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated["spatial"])
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        politics.set_control_db(db, "c", "home", "owner", reason="fixture", revision=revision, when=START)
        now = engine._now()
        db.execute(
            """INSERT INTO population_cohorts(
                   campaign_id,id,location_id,species,culture,faction_id,age_band,livelihood,
                   count,birth_rate_annual,death_rate_annual,labor_participation,
                   migration_affinity,health,wealth,transition_rate_annual,state_json,
                   last_processed_world_time,updated_at)
               VALUES('c','settlers','home','human','local','owner','adult','general',
                      200,0,0,.5,1,.8,.5,0,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "owner", "gp", 10)
        economy._set_inventory_qty_db(db, "c", "location", "home", PROVISIONS, 10)
        economy._set_inventory_qty_db(db, "c", "location", "home", TIMBER, 3)
        db.execute(
            """INSERT INTO settlement_labor(
                   campaign_id,location_id,occupation,demand,supply,filled,productivity,
                   wage_index,state_json,updated_world_time,updated_at)
               VALUES('c','home','general',10,10,10,1,1,?,?,?)""",
            ('{"politics_labor_reserved_filled":10}', START.isoformat(), now),
        )
    return engine, generated


def _configure(engine, policy, *, scope_id="viability-founding"):
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        CivilizationKernel(engine).configure_scope_db(db, "c", {
            "id": scope_id, "domain": "settlement", "faction_id": "owner",
            "location_id": "home", "cadence_minutes": 60,
            "policy": {"expansion": policy},
        }, revision=revision, when=START)


def _scope(policy):
    return {
        "id": "probe", "domain": "settlement", "faction_id": "owner",
        "location_id": "home", "policy": policy,
    }


def test_viable_settlement_uses_normal_scheduler_and_charges_material_once(tmp_path):
    engine, _generated = _world(tmp_path)
    _configure(engine, _policy())

    # First normal boundary starts the project and escrows only finite assets.
    engine.advance_world("c", 60, "viability founding starts")
    with engine._db() as db:
        project = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id='c' AND project_kind='settlement.founding.v1'"
        ).fetchone()
        assert project and project["status"] == "active"
        contract = engine._loads(project["metadata_json"])["civilization_expansion"]["contract"]
        destination = contract["site"]["location_id"]
        assert contract["viability"]["require_freshwater"] is True
        assert len(contract["viability"]["catchment_cell_ids"]) >= 3
        assert contract["viability"]["freshwater_cell_ids"]
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone() is None
        reserve = PopulationKernel(engine).controlled_food_reserve_db(db, "c", "home", 1)
        assert reserve["reserve_days"] >= 1
        # Seed provisions and construction timber are both escrowed once.
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "location", "home", PROVISIONS) == pytest.approx(5)
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "location", "home", TIMBER) == pytest.approx(1)
        commitments = db.execute(
            "SELECT resource_kind,resource_key,amount,status FROM politics_commitments WHERE campaign_id='c' AND purpose_id=? ORDER BY resource_kind,resource_key",
            (project["id"],),
        ).fetchall()
        assert len(commitments) == 5

    # A retry boundary cannot mint or reserve a second set of assets; the two-day
    # time floor also keeps the target absent at this point.
    engine.advance_world("c", 1440, "viability founding retry")
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c' AND project_kind='settlement.founding.v1'").fetchone()[0] == 1
        assert EconomyKernel(engine)._balance_db(db, "c", "faction", "owner", "gp") == pytest.approx(5)
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "location", "home", PROVISIONS) == pytest.approx(5)
        assert EconomyKernel(engine)._inventory_qty_db(db, "c", "location", "home", TIMBER) == pytest.approx(1)
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone() is None

    # The viability floor is two days; bounded project labor may take longer.
    # Continuing through normal scheduler boundaries completes the same project.
    engine.advance_world("c", 3 * 1440, "viability founding completes")
    with engine._db() as db:
        assert db.execute("SELECT status FROM politics_projects WHERE campaign_id='c' AND id=?", (project["id"],)).fetchone()["status"] == "completed"
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (destination,)).fetchone()
        # Five provisions and gp are colony seed; two timber are a net cost.
        total_gp = db.execute("SELECT COALESCE(SUM(amount),0) FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'").fetchone()[0]
        total_provisions = db.execute("SELECT COALESCE(SUM(qty),0) FROM inventories WHERE campaign_id='c' AND item_id=?", (PROVISIONS,)).fetchone()[0]
        total_timber = db.execute("SELECT COALESCE(SUM(qty),0) FROM inventories WHERE campaign_id='c' AND item_id=?", (TIMBER,)).fetchone()[0]
        assert total_gp == pytest.approx(10)
        assert total_provisions == pytest.approx(10)
        assert total_timber == pytest.approx(1)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_viability_rejects_insufficient_land_freshwater_and_overlap(tmp_path):
    engine, generated = _world(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    with engine._db() as db:
        positive = kernel.propose_db(db, "c", _scope(_policy()), START)
        assert positive, "fixture needs an actual viable terrain target"
        source = db.execute("SELECT terrain_cell_id,atlas_id FROM spatial_places WHERE campaign_id='c' AND location_id='home'").fetchone()
        terrain = _mapwright()[0].TerrainResult.from_dict(generated["spatial"]["atlas"]["terrain"])
        cells = {int(cell.id): cell for cell in terrain.cells}
        allowed = set(_policy()["allowed_biomes"])
        source_catchment = set(kernel._catchment(cells, int(source["terrain_cell_id"]), 1, allowed)["catchment_cell_ids"])
        dry = next(
            cell for cell in terrain.cells
            if not cell.is_water and not cell.is_lake
            and len(kernel._catchment(cells, int(cell.id), 1, allowed)["catchment_cell_ids"]) >= 3
            and not kernel._catchment(cells, int(cell.id), 1, allowed)["freshwater_cell_ids"]
        )
        overlap = next(
            cell for cell in terrain.cells
            if int(cell.id) != int(source["terrain_cell_id"])
            and not cell.is_water and not cell.is_lake
            and set(kernel._catchment(cells, int(cell.id), 1, allowed)["catchment_cell_ids"]) & source_catchment
        )
        assert set(
            kernel._catchment(cells, int(overlap.id), 1, allowed)["catchment_cell_ids"]
        ) & source_catchment

        def authored(cell):
            return [{"id": f"site-{cell.id}", "location_id": f"manual-{cell.id}",
                     "name": f"Site {cell.id}", "description": "actual terrain probe",
                     "region": "probe", "atlas_id": str(source["atlas_id"]),
                     "terrain_cell_id": int(cell.id), "base_score": 1}]

        positive_site = positive[0]["arguments"]["site"]
        insufficient = _policy(
            viability=_viability(minimum_usable_cells=64),
            sites=[{
                "id": "insufficient-land", "location_id": "manual-insufficient",
                "name": positive_site["name"], "description": positive_site["description"],
                "region": positive_site["region"], "atlas_id": positive_site["atlas_id"],
                "terrain_cell_id": positive_site["terrain_cell_id"], "base_score": 1,
            }],
        )
        assert kernel.propose_db(db, "c", _scope(insufficient), START) == []
        no_water = _policy(sites=authored(dry))
        assert kernel.propose_db(db, "c", _scope(no_water), START) == []
        no_overlap = _policy(sites=authored(overlap))
        assert kernel.propose_db(db, "c", _scope(no_overlap), START) == []
