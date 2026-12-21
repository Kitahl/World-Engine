from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization_expansion import (
    EXPANSION_PROJECT_KIND,
    CivilizationExpansionKernel,
)
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.spatial import (
    build_original_world,
    promote_spatial_package_db,
    upsert_founded_settlement_db,
)

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _fixture(tmp_path, *, funded: bool = True, valid_distance: bool = True):
    generated = build_original_world(
        [{
            "id": "home", "name": "Home", "x": 0, "y": 0,
            "state": {"population": 200},
        }],
        seed="founding", namespace="founding", width=32, height=24,
        miles_per_unit=1,
        config={"template": "peninsula", "cell_area": 12},
        reserve_development=True,
    )
    dry_biomes = [
        "beach", "forest", "hills", "mountain", "plains", "snow", "tundra"
    ]
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Expansion", START.isoformat())
    place = generated["spatial"]["places"][0]
    location = generated["locations"][0]
    engine.upsert_location(
        "c", "home", "Home", region=place["region"],
        description=place["description"], x=location["x"], y=location["y"],
        tags=location["tags"], state=location["state"],
    )
    engine.upsert_faction("c", "owner", "Owner")
    engine.save_item_def(
        "c", "__item_provisions", "Provisions", base_price=1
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
               VALUES('c','settlers','home','human','local',NULL,'adult',
               'general',200,0,0,.5,1,.8,.5,0,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(
            db, "c", "faction", "owner", "gp", 100 if funded else 0
        )
        economy._set_inventory_qty_db(
            db, "c", "location", "home", "__item_provisions",
            100 if funded else 0,
        )
        db.execute(
            """INSERT INTO settlement_labor(
               campaign_id,location_id,occupation,demand,supply,filled,
               productivity,wage_index,state_json,updated_world_time,updated_at)
               VALUES('c','home','general',10,10,10,1,1,?,?,?)""",
            (
                json.dumps({"politics_labor_reserved_filled": 10}),
                START.isoformat(), now,
            ),
        )
    scope = {
        "id": "founding-policy", "domain": "settlement",
        "faction_id": "owner", "location_id": "home",
        "policy": {
            "enabled": True, "municipal_budget": False,
            "colonist_count": 20, "min_source_population": 100,
            "min_settlement_distance_miles": 1 if valid_distance else 500,
            "max_source_distance_miles": 100 if valid_distance else 500,
            "name_prefix": "New Home", "allowed_biomes": dry_biomes,
            "biome_scores": {name: 1 for name in dry_biomes},
            "founding": {
                "work_required": 20,
                "currency": {"key": "gp", "amount": 5},
                "supplies": {
                    "item_id": "__item_provisions", "amount": 5
                },
                "labor": {"occupation": "general", "amount": 2},
                "economy": {
                    "capacity_qty_per_day": 25,
                    "risk": .05, "cost_per_qty": 0,
                },
            },
        },
    }
    return engine, scope


def _candidate(engine, scope):
    with engine._db() as db:
        rows = CivilizationExpansionKernel(engine).propose_db(
            db, "c", scope, START
        )
    assert len(rows) == 1
    return rows[0]


def test_proposal_is_pure_bounded_and_requires_real_resources_and_site(tmp_path):
    engine, scope = _fixture(tmp_path / "ok")
    kernel = CivilizationExpansionKernel(engine)
    with engine._db() as db:
        before = db.total_changes
        first = kernel.propose_db(db, "c", scope, START)
        second = kernel.propose_db(db, "c", copy.deepcopy(scope), START)
        after = db.total_changes
    assert first == second
    assert before == after
    assert len(first) == 1
    assert first[0]["kind"] == "found_settlement"
    assert first[0]["arguments"]["site"]["location_id"].startswith("founded:")
    assert first[0]["arguments"]["travel_hours"] > 0

    unfunded, unfunded_scope = _fixture(tmp_path / "unfunded", funded=False)
    with unfunded._db() as db:
        assert kernel.__class__(unfunded).propose_db(
            db, "c", unfunded_scope, START
        ) == []
    blocked, blocked_scope = _fixture(
        tmp_path / "blocked", valid_distance=False
    )
    with blocked._db() as db:
        assert kernel.__class__(blocked).propose_db(
            db, "c", blocked_scope, START
        ) == []
    rival, rival_scope = _fixture(tmp_path / "rival")
    rival.upsert_faction("c", "rival", "Rival")
    with rival._write_db() as db:
        db.execute(
            """UPDATE population_cohorts SET faction_id='rival'
               WHERE campaign_id='c' AND id='settlers'"""
        )
    with rival._db() as db:
        assert kernel.__class__(rival).propose_db(
            db, "c", rival_scope, START
        ) == []


def test_elapsed_completion_creates_new_location_and_conserves_assets(tmp_path):
    engine, scope = _fixture(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    candidate = _candidate(engine, scope)
    destination = candidate["arguments"]["site"]["location_id"]
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="found-one",
        )
        replay = kernel.execute_db(
            db, "c", scope, copy.deepcopy(candidate), revision=revision,
            when=START, decision_key="found-one",
        )
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        assert project["work_required"] > scope["policy"]["founding"]["work_required"]
        assert replay["replayed"] is True
        assert len(project["commitments"]) == 4
        assert db.execute(
            "SELECT 1 FROM locations WHERE campaign_id='c' AND id=?",
            (destination,),
        ).fetchone() is None
        PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=100)
        )

    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        assert project["project_kind"] == EXPANSION_PROJECT_KIND
        assert project["status"] == "completed"
        projected = db.execute(
            "SELECT x,y FROM locations WHERE campaign_id='c' AND id=?",
            (destination,),
        ).fetchone()
        assert projected
        place = db.execute(
            "SELECT * FROM spatial_places WHERE campaign_id='c' AND location_id=?",
            (destination,),
        ).fetchone()
        assert place
        assert float(projected["x"]) == pytest.approx(float(place["x_miles"]))
        assert float(projected["y"]) == pytest.approx(float(place["y_miles"]))
        assert db.execute(
            "SELECT 1 FROM spatial_local_maps WHERE campaign_id='c' AND location_id=?",
            (destination,),
        ).fetchone()
        assert db.execute(
            "SELECT 1 FROM spatial_maps WHERE campaign_id='c' AND scope_id=?",
            (destination,),
        ).fetchone()
        assert db.execute(
            """SELECT controller_faction_id FROM politics_territorial_control
               WHERE campaign_id='c' AND location_id=?""",
            (destination,),
        ).fetchone()[0] == "owner"
        routes = db.execute(
            """SELECT * FROM economy_routes WHERE campaign_id='c'
               AND (from_location_id=? OR to_location_id=?)""",
            (destination, destination),
        ).fetchall()
        assert len(routes) == 2
        source_people = db.execute(
            "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='settlers'"
        ).fetchone()[0]
        destination_people = db.execute(
            """SELECT COALESCE(SUM(count),0) FROM population_cohorts
               WHERE campaign_id='c' AND location_id=?""",
            (destination,),
        ).fetchone()[0]
        balances = db.execute(
            """SELECT COALESCE(SUM(amount),0) FROM owner_balances
               WHERE campaign_id='c' AND currency_key='gp'"""
        ).fetchone()[0]
        provisions = db.execute(
            """SELECT COALESCE(SUM(qty),0) FROM inventories
               WHERE campaign_id='c' AND item_id='__item_provisions'"""
        ).fetchone()[0]
        assert source_people == pytest.approx(180)
        assert destination_people == pytest.approx(20)
        assert balances == pytest.approx(100)
        assert provisions == pytest.approx(100)
        assert {item["status"] for item in project["commitments"]} == {
            "consumed", "released"
        }
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with engine._write_db() as db:
        spatial_replay = upsert_founded_settlement_db(
            db, "c", candidate["arguments"]["site"],
            revision=99, when=START + timedelta(days=101),
        )
        assert spatial_replay["status"] == "replayed"
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_places WHERE campaign_id='c'"
        ).fetchone()[0] == 2


def test_partial_migration_failure_rolls_back_entire_founding(
    tmp_path, monkeypatch
):
    engine, scope = _fixture(tmp_path)
    kernel = CivilizationExpansionKernel(engine)
    candidate = _candidate(engine, scope)
    destination = candidate["arguments"]["site"]["location_id"]
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="rollback-founding",
        )
        db.execute(
            """UPDATE politics_projects SET progress=work_required
               WHERE campaign_id='c' AND id=?""",
            (started["project_id"],),
        )
    original = __import__(
        "world_engine.population", fromlist=["PopulationKernel"]
    ).PopulationKernel._apply_migration_db

    def partial(self, db, campaign_id, revision, plans, when, emit):
        moved = original(
            self, db, campaign_id, revision, plans, when, emit
        )
        return moved - 1

    monkeypatch.setattr(
        "world_engine.population.PopulationKernel._apply_migration_db", partial
    )
    with pytest.raises(ValueError, match="exact reserved cohort"):
        with engine._write_db() as db:
            row = db.execute(
                "SELECT * FROM politics_projects WHERE campaign_id='c' AND id=?",
                (started["project_id"],),
            ).fetchone()
            kernel.complete_project_db(
                db, "c", row, revision=9, when=START + timedelta(days=100)
            )
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM locations WHERE campaign_id='c' AND id=?",
            (destination,),
        ).fetchone() is None
        assert db.execute(
            "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='settlers'"
        ).fetchone()[0] == pytest.approx(200)
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_places WHERE campaign_id='c'"
        ).fetchone()[0] == 1
