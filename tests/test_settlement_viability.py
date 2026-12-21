from __future__ import annotations

import copy
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from test_civilization_expansion import START, _fixture
from world_engine.civilization_expansion import CivilizationExpansionKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.spatial import _mapwright


def _hardened(tmp_path):
    engine, scope = _fixture(tmp_path)
    engine.save_item_def("c", "__item_timber", "Timber", base_price=1)
    with engine._write_db() as db:
        db.execute(
            """UPDATE item_defs SET metadata_json=?
               WHERE campaign_id='c' AND id='__item_provisions'""",
            (engine._dumps({"population_food_units": 500}),),
        )
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "location", "home", "__item_timber", 100
        )
    scope = copy.deepcopy(scope)
    scope["policy"]["viability"] = {
        "cooldown_days": 180,
        "minimum_elapsed_days": 60,
        "catchment_radius_steps": 1,
        "minimum_usable_cells": 1,
        "require_freshwater": False,
        "minimum_currency_reserve": 25,
        "minimum_supply_reserve": 1,
        "minimum_source_food_days": 7,
        "daily_food_units_per_person": 1,
        "construction_material": {
            "item_id": "__item_timber",
            "amount": 20,
            "minimum_source_reserve": 5,
        },
    }
    return engine, scope


def _candidate(engine, scope, when=START):
    with engine._db() as db:
        rows = CivilizationExpansionKernel(engine).propose_db(
            db, "c", scope, when
        )
    assert len(rows) == 1
    return rows[0]


def test_hardened_project_reserves_material_once_and_enforces_time_and_cooldown(
    tmp_path,
):
    engine, scope = _hardened(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="viable-founding",
        )
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        assert project["work_required"] == pytest.approx(120)
        assert len(project["commitments"]) == 5
        inventory = [
            row for row in project["commitments"]
            if row["resource_kind"] == "inventory"
        ]
        assert {
            (row["resource_key"], float(row["amount"])) for row in inventory
        } == {
            ("__item_provisions", 5.0),
            ("__item_timber", 20.0),
        }
        assert kernel.propose_db(
            db, "c", scope, START + timedelta(days=7)
        ) == []
        PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=59)
        )
        assert db.execute(
            "SELECT status FROM politics_projects WHERE campaign_id='c' AND id=?",
            (started["project_id"],),
        ).fetchone()[0] == "active"
        PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=60)
        )
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        assert project["status"] == "completed"
        timber = db.execute(
            """SELECT COALESCE(SUM(qty),0) FROM inventories
               WHERE campaign_id='c' AND item_id='__item_timber'"""
        ).fetchone()[0]
        assert timber == pytest.approx(80)
        construction = next(
            row for row in project["commitments"]
            if row["resource_kind"] == "inventory"
            and row["resource_key"] == "__item_timber"
        )
        assert construction["status"] == "consumed"
        assert kernel.propose_db(
            db, "c", scope, START + timedelta(days=179)
        ) == []


def test_surplus_and_distinct_material_are_hard_gates(tmp_path):
    engine, scope = _hardened(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    bad = copy.deepcopy(scope)
    bad["policy"]["viability"]["construction_material"]["item_id"] = (
        "__item_provisions"
    )
    with pytest.raises(ValueError, match="must differ"):
        kernel._scope(bad)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "location", "home", "__item_timber", 24
        )
    with engine._db() as db:
        assert kernel.propose_db(db, "c", scope, START) == []
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "location", "home", "__item_timber", 100
        )
        EconomyKernel(engine)._set_balance_db(
            db, "c", "faction", "owner", "gp", 29
        )
    with engine._db() as db:
        assert kernel.propose_db(db, "c", scope, START) == []


def test_catchment_is_contiguous_dry_land_and_lake_is_only_freshwater():
    class Biome:
        name = "PLAINS"

    def cell(identifier, neighbors, *, water=False, lake=False, river=False):
        return SimpleNamespace(
            id=identifier, neighbors=neighbors, is_water=water,
            is_lake=lake, is_river=river, biome=Biome(),
        )

    cells = {
        0: cell(0, [1]),
        1: cell(1, [0, 2], lake=True),
        2: cell(2, [1]),
    }
    result = CivilizationExpansionKernel._catchment(
        cells, 0, 3, {"plains"}
    )
    assert result["catchment_cell_ids"] == [0]
    assert result["freshwater_cell_ids"] == [0]
    assert 1 not in result["catchment_cell_ids"]
    assert 2 not in result["catchment_cell_ids"]


def test_pending_catchment_ids_are_scoped_to_their_atlas(tmp_path):
    engine, scope = _hardened(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="atlas-scope",
        )
        row = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE id=?",
            (started["project_id"],),
        ).fetchone()
        metadata = json.loads(row["metadata_json"])
        contract = metadata["civilization_expansion"]["contract"]
        atlas_id = contract["site"]["atlas_id"]
        expected = set(contract["viability"]["catchment_cell_ids"])
        sources, local = kernel._project_viability_db(db, "c", atlas_id)
        assert "home" in sources
        assert local == [expected]
        contract["site"]["atlas_id"] = "foreign-atlas"
        db.execute(
            "UPDATE politics_projects SET metadata_json=? WHERE id=?",
            (engine._dumps(metadata), started["project_id"]),
        )
        sources, local = kernel._project_viability_db(db, "c", atlas_id)
        assert "home" in sources
        assert local == []
        assert kernel._project_viability_db(
            db, "c", "foreign-atlas"
        )[1] == [expected]


def test_completed_project_keeps_its_recorded_wider_catchment(tmp_path):
    engine, scope = _hardened(tmp_path)
    scope["policy"]["viability"]["catchment_radius_steps"] = 2
    kernel = CivilizationExpansionKernel(engine)
    candidate = _candidate(engine, scope)
    destination = candidate["arguments"]["site"]["location_id"]
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="recorded-footprint",
        )
        PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=60)
        )
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        assert project["status"] == "completed"
        contract = project["metadata"]["civilization_expansion"]["contract"]
        recorded = set(contract["viability"]["catchment_cell_ids"])
        source = kernel._source_db(db, "c", "home")
        terrain = _mapwright()[0].TerrainResult.from_dict(
            json.loads(source["terrain_json"])
        )
        cells = {int(cell.id): cell for cell in terrain.cells}
        places = db.execute(
            """SELECT location_id,terrain_cell_id FROM spatial_places
               WHERE campaign_id='c' AND atlas_id=? ORDER BY location_id""",
            (source["atlas_id"],),
        ).fetchall()
        destination_cell = next(
            int(row["terrain_cell_id"]) for row in places
            if row["location_id"] == destination
        )
        narrower = set(kernel._catchment(
            cells, destination_cell, 1, set(scope["policy"]["allowed_biomes"])
        )["catchment_cell_ids"])
        assert narrower < recorded
        assert recorded in kernel._existing_catchments_db(
            db, "c", str(source["atlas_id"]), cells, places, 1
        )


def test_edible_construction_material_is_removed_from_food_surplus(tmp_path):
    engine, scope = _hardened(tmp_path)
    scope["policy"]["viability"]["minimum_source_food_days"] = 1
    with engine._write_db() as db:
        metadata = engine._dumps({"population_food_units": 1})
        db.execute(
            """UPDATE item_defs SET metadata_json=? WHERE campaign_id='c'
               AND id IN ('__item_provisions','__item_timber')""",
            (metadata,),
        )
    with engine._db() as db:
        # 200 food units minus 5 seed and 20 edible timber leaves 175,
        # below the 180 units required for one post-migration day.
        assert CivilizationExpansionKernel(engine).propose_db(
            db, "c", scope, START
        ) == []
