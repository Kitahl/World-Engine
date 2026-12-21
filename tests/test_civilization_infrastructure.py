from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from itertools import combinations

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_infrastructure import (
    INFRASTRUCTURE_PROJECT_KIND,
    CivilizationInfrastructureKernel,
)
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.spatial import (
    build_original_world,
    promote_spatial_package_db,
    upsert_constructed_route_db,
)

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _blueprint() -> dict:
    return {
        "id": "stone-road-v1",
        "name": "Stone Road",
        "kind": "road",
        "work_per_mile": 1,
        "currency": {"key": "gp", "amount_per_mile": 2},
        "material": {"item_id": "stone", "amount_per_mile": 3},
        "labor": {"occupation": "road_builder", "amount": 100},
        "economy": {
            "capacity_qty_per_day": 75,
            "risk": 0.1,
            "cost_per_qty": 0.25,
        },
    }


def _scope(source: str) -> dict:
    return {
        "id": "road-development",
        "domain": "settlement",
        "faction_id": "owner",
        "location_id": source,
        "policy": {
            "enabled": True,
            "municipal_budget": False,
            "allow_canonical_routes": False,
            "max_distance_miles": 100,
            "blueprints": [_blueprint()],
        },
    }


def _fixture(tmp_path, *, gp: float = 10_000, stone: float = 10_000):
    tmp_path.mkdir(parents=True, exist_ok=True)
    authored = [
        {
            "id": location_id,
            "name": location_id.title(),
            "x": index * 10,
            "y": (index % 2) * 4,
            "state": {"population": 200},
        }
        for index, location_id in enumerate(("alpha", "beta", "gamma"))
    ]
    generated = build_original_world(
        authored,
        seed="infra-road",
        namespace="infra",
        width=48,
        height=32,
        miles_per_unit=1,
        config={"template": "peninsula", "cell_area": 12},
    )
    existing_pairs = {
        frozenset((route["from_id"], route["to_id"]))
        for route in generated["spatial"]["routes"]
    }
    missing = sorted(
        set(map(frozenset, combinations(("alpha", "beta", "gamma"), 2)))
        - existing_pairs,
        key=lambda pair: sorted(pair),
    )
    assert len(missing) == 1
    source, destination = sorted(missing[0])

    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Road campaign", START.isoformat())
    places = {
        place["location_id"]: place for place in generated["spatial"]["places"]
    }
    for location in generated["locations"]:
        place = places[location["id"]]
        engine.upsert_location(
            "c",
            location["id"],
            location["name"],
            region=place["region"],
            description=place["description"],
            x=location["x"],
            y=location["y"],
            tags=location["tags"],
            state=location["state"],
        )
    engine.upsert_faction("c", "owner", "Owner")
    engine.save_item_def("c", "stone", "Road Stone", base_price=1)
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated["spatial"])
    for link in generated["location_links"]:
        engine.save_location_link(
            "c",
            link["from_id"],
            link["to_id"],
            link["travel_hours"],
            road_quality=link["road_quality"],
            bidirectional=link["bidirectional"],
            metadata=link["metadata"],
        )
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        for location_id in ("alpha", "beta", "gamma"):
            politics.set_control_db(
                db,
                "c",
                location_id,
                "owner",
                reason="test fixture",
                revision=revision,
                when=START,
            )
        now = engine._now()
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES('c','faction','owner','gp',?,?)""",
            (gp, now),
        )
        db.execute(
            """INSERT INTO inventories(
                   campaign_id,owner_kind,owner_id,item_id,qty,metadata_json,updated_at)
               VALUES('c','location',?,'stone',?,'{}',?)""",
            (source, stone, now),
        )
        db.execute(
            """INSERT INTO settlement_labor(
                   campaign_id,location_id,occupation,demand,supply,filled,productivity,
                   wage_index,state_json,updated_world_time,updated_at)
               VALUES('c',?,'road_builder',100,100,100,1,1,?,?,?)""",
            (
                source,
                json.dumps({"politics_labor_reserved_filled": 100}),
                START.isoformat(),
                now,
            ),
        )
    return engine, _scope(source), destination


def _candidate(engine: WorldEngine, scope: dict) -> dict:
    with engine._db() as db:
        candidates = CivilizationInfrastructureKernel(engine).propose_db(
            db, "c", scope, START
        )
    assert len(candidates) == 1
    return candidates[0]


def test_proposal_is_pure_deterministic_and_contains_no_caller_geometry(tmp_path) -> None:
    engine, scope, destination = _fixture(tmp_path)
    kernel = CivilizationInfrastructureKernel(engine)
    with engine._db() as db:
        before = db.total_changes
        first = kernel.propose_db(db, "c", scope, START)
        second = kernel.propose_db(db, "c", copy.deepcopy(scope), START)
        after = db.total_changes

    assert first == second
    assert before == after
    assert len(first) == 1
    assert first[0]["kind"] == "build_road"
    assert first[0]["arguments"]["to_location_id"] == destination
    assert set(first[0]["arguments"]) == {
        "blueprint_id",
        "from_location_id",
        "to_location_id",
        "atlas_id",
        "path_digest",
    }
    assert "travel_hours" not in first[0]["arguments"]
    assert "distance_miles" not in first[0]["arguments"]
    with pytest.raises(ValueError, match="road blueprints only"):
        kernel._policy(
            {**scope["policy"], "blueprints": [{**_blueprint(), "kind": "tunnel"}]}
        )


def test_execute_escrows_exact_resources_starts_once_and_rejects_stale(tmp_path) -> None:
    engine, scope, _ = _fixture(tmp_path)
    kernel = CivilizationInfrastructureKernel(engine)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        result = kernel.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="road-decision",
        )
        replay = kernel.execute_db(
            db,
            "c",
            scope,
            copy.deepcopy(candidate),
            revision=revision,
            when=START,
            decision_key="road-decision",
        )
        project = politics_project = PoliticsKernel(engine).get_project_db(
            db, "c", result["project_id"]
        )
        balance = db.execute(
            "SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_id='owner'"
        ).fetchone()[0]
        inventory = db.execute(
            "SELECT qty FROM inventories WHERE campaign_id='c' AND owner_id=? AND item_id='stone'",
            (scope["location_id"],),
        ).fetchone()[0]

    assert replay == {
        "status": "replayed",
        "project_status": "active",
        "project_id": result["project_id"],
        "replayed": True,
    }
    assert politics_project["project_kind"] == INFRASTRUCTURE_PROJECT_KIND
    assert politics_project["status"] == "active"
    assert len(project["commitments"]) == 3
    funding = project["metadata"]["civilization_infrastructure"]["contract"]["funding"]
    assert balance == pytest.approx(10_000 - funding["currency_amount"])
    assert inventory == pytest.approx(10_000 - funding["material_amount"])

    forged = copy.deepcopy(candidate)
    forged["arguments"]["path_digest"] = "0" * 64
    with engine._write_db() as db, pytest.raises(ValueError, match="stale"):
        kernel.execute_db(
            db,
            "c",
            scope,
            forged,
            revision=engine._next_revision(db, "c"),
            when=START,
            decision_key="different-decision",
        )


def test_insufficient_funding_rolls_back_project_and_commitments(tmp_path) -> None:
    engine, scope, _ = _fixture(tmp_path, gp=0)
    candidate = _candidate(engine, scope)
    with (
        pytest.raises(ValueError, match="insufficient uncommitted currency"),
        engine._write_db() as db,
    ):
        CivilizationInfrastructureKernel(engine).execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=engine._next_revision(db, "c"),
            when=START,
            decision_key="unfunded-road",
        )
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT qty FROM inventories WHERE campaign_id='c' AND owner_id=?",
            (scope["location_id"],),
        ).fetchone()[0] == 10_000


def test_daily_politics_completion_materializes_all_route_owners_once(tmp_path) -> None:
    engine, scope, destination = _fixture(tmp_path)
    candidate = _candidate(engine, scope)
    kernel = CivilizationInfrastructureKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = kernel.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="completed-road",
        )
        first = PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=1)
        )
        replay = PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=1)
        )

    assert first["projects_completed"] == 1
    assert replay == first
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        route = db.execute(
            """SELECT * FROM spatial_routes WHERE campaign_id='c'
               AND route_id=?""",
            (started["route_id"],),
        ).fetchone()
        links = db.execute(
            """SELECT from_id,to_id,travel_hours FROM location_links
               WHERE campaign_id='c' AND ((from_id=? AND to_id=?) OR
                 (from_id=? AND to_id=?)) ORDER BY from_id,to_id""",
            (
                scope["location_id"],
                destination,
                destination,
                scope["location_id"],
            ),
        ).fetchall()
        economy_routes = db.execute(
            """SELECT * FROM economy_routes WHERE campaign_id='c'
               AND id LIKE ? ORDER BY id""",
            (f"{started['route_id']}:%",),
        ).fetchall()
        commitments = project["commitments"]

    assert project["status"] == "completed"
    assert route is not None
    assert len(links) == 2
    assert all(float(link["travel_hours"]) == float(route["travel_hours"]) for link in links)
    assert len(economy_routes) == 2
    assert {row["from_location_id"] for row in economy_routes} == {
        scope["location_id"],
        destination,
    }
    assert {row["status"] for row in commitments} == {"consumed", "released"}
    assert all(
        item["status"] == ("released" if item["resource_kind"] == "labor" else "consumed")
        for item in commitments
    )


def test_control_and_canon_locks_remove_candidates_without_mutation(tmp_path) -> None:
    engine, scope, destination = _fixture(tmp_path)
    assert _candidate(engine, scope)
    with engine._write_db() as db:
        db.execute(
            """UPDATE politics_territorial_control SET occupation_state='contested'
               WHERE campaign_id='c' AND location_id=?""",
            (destination,),
        )
    with engine._db() as db:
        assert CivilizationInfrastructureKernel(engine).propose_db(
            db, "c", scope, START
        ) == []
    with engine._write_db() as db:
        db.execute(
            """UPDATE politics_territorial_control SET occupation_state='controlled'
               WHERE campaign_id='c' AND location_id=?""",
            (destination,),
        )
        atlas_id = db.execute(
            "SELECT atlas_id FROM spatial_places WHERE campaign_id='c' LIMIT 1"
        ).fetchone()[0]
        db.execute(
            """INSERT INTO canon_locks(campaign_id,object_kind,object_id,reason,locked_at)
               VALUES('c','spatial_atlas',?,'fixture lock',?)""",
            (atlas_id, engine._now()),
        )
    with engine._db() as db:
        assert CivilizationInfrastructureKernel(engine).propose_db(
            db, "c", scope, START
        ) == []


def test_spatial_owner_rejects_forged_geometry_and_locked_atlas(tmp_path) -> None:
    engine, scope, _ = _fixture(tmp_path)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = CivilizationInfrastructureKernel(engine).execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="owner-validation",
        )
        project = PoliticsKernel(engine).get_project_db(
            db, "c", started["project_id"]
        )
        route = project["metadata"]["civilization_infrastructure"]["contract"][
            "route"
        ]
        forged = copy.deepcopy(route)
        forged["travel_hours"] += 1
        with pytest.raises(ValueError, match="travel_hours"):
            upsert_constructed_route_db(
                db,
                "c",
                forged,
                revision=revision,
                when=START + timedelta(days=1),
            )
        db.execute(
            """INSERT INTO canon_locks(campaign_id,object_kind,object_id,reason,locked_at)
               VALUES('c','spatial_atlas',?,'fixture lock',?)""",
            (route["atlas_id"], engine._now()),
        )
        with pytest.raises(PermissionError, match="canon-locked"):
            upsert_constructed_route_db(
                db,
                "c",
                route,
                revision=revision,
                when=START + timedelta(days=1),
            )
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_routes WHERE campaign_id='c' AND route_id=?",
            (route["id"],),
        ).fetchone()[0] == 0


def test_coordinator_whole_and_split_advances_have_same_road_outcome(tmp_path) -> None:
    bulk, bulk_scope, _ = _fixture(tmp_path / "bulk")
    split, split_scope, _ = _fixture(tmp_path / "split")
    for engine, scope in ((bulk, bulk_scope), (split, split_scope)):
        with engine._write_db() as db:
            CivilizationKernel(engine).configure_scope_db(
                db,
                "c",
                {
                    **scope,
                    "policy": {"infrastructure": scope["policy"]},
                    "cadence_minutes": 1440,
                },
                revision=engine._next_revision(db, "c"),
                when=START,
            )
    bulk.advance_world("c", 2 * 1440)
    split.advance_world("c", 1440)
    split = WorldEngine(tmp_path / "split" / "world.sqlite3")
    split.advance_world("c", 1440)

    def outcome(engine: WorldEngine) -> dict:
        with engine._db() as db:
            return {
                "projects": [
                    tuple(row)
                    for row in db.execute(
                        """SELECT id,status,progress,work_required,started_world_time,
                                  completed_world_time FROM politics_projects
                           WHERE campaign_id='c' AND project_kind=? ORDER BY id""",
                        (INFRASTRUCTURE_PROJECT_KIND,),
                    ).fetchall()
                ],
                "spatial": [
                    tuple(row)
                    for row in db.execute(
                        """SELECT route_id,from_location_id,to_location_id,distance_miles,
                                  travel_hours,road_quality,polyline_json,crossings_json,
                                  metadata_json FROM spatial_routes WHERE campaign_id='c'
                           ORDER BY route_id"""
                    ).fetchall()
                ],
                "links": [
                    tuple(row)
                    for row in db.execute(
                        """SELECT from_id,to_id,travel_hours,road_quality,metadata_json
                           FROM location_links WHERE campaign_id='c'
                           ORDER BY from_id,to_id"""
                    ).fetchall()
                ],
                "economy": [
                    tuple(row)
                    for row in db.execute(
                        """SELECT id,from_location_id,to_location_id,travel_hours,
                                  capacity_qty_per_day,risk,cost_per_qty,state_json
                           FROM economy_routes WHERE campaign_id='c' ORDER BY id"""
                    ).fetchall()
                ],
                "resources": [
                    tuple(row)
                    for row in db.execute(
                        """SELECT resource_kind,resource_key,amount,consumed,released,status
                           FROM politics_commitments WHERE campaign_id='c' ORDER BY id"""
                    ).fetchall()
                ],
            }

    assert outcome(bulk) == outcome(split)
    assert outcome(bulk)["projects"][0][1] == "completed"


def test_completion_rejects_substituted_or_partially_settled_escrow(tmp_path) -> None:
    engine, scope, _ = _fixture(tmp_path)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = CivilizationInfrastructureKernel(engine).execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="tampered-escrow",
        )
        db.execute(
            """UPDATE politics_commitments SET consumed=1
               WHERE campaign_id='c' AND purpose_kind='project' AND purpose_id=?
                 AND resource_kind='inventory'""",
            (started["project_id"],),
        )
        result = PoliticsKernel(engine).step_db(
            db, "c", revision, START + timedelta(days=1)
        )

    assert result["projects_blocked_resources"] == 1
    assert result["projects_completed"] == 0
    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(db, "c", started["project_id"])
        assert project["status"] == "active"
        assert project["progress"] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_routes WHERE campaign_id='c' AND route_id=?",
            (started["route_id"],),
        ).fetchone()[0] == 0


def test_completion_failure_rolls_back_route_links_economy_and_progress(
    tmp_path, monkeypatch
) -> None:
    engine, scope, _ = _fixture(tmp_path)
    candidate = _candidate(engine, scope)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        started = CivilizationInfrastructureKernel(engine).execute_db(
            db, "c", scope, candidate, revision=revision, when=START,
            decision_key="atomic-completion",
        )

    original = EconomyKernel.save_route_db
    calls = 0

    def fail_second_route(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected economy route failure")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(EconomyKernel, "save_route_db", fail_second_route)
    with (
        pytest.raises(RuntimeError, match="injected economy route failure"),
        engine._write_db() as db,
    ):
        PoliticsKernel(engine).step_db(
            db, "c", engine._next_revision(db, "c"),
            START + timedelta(days=1),
        )

    with engine._db() as db:
        project = PoliticsKernel(engine).get_project_db(db, "c", started["project_id"])
        assert project["status"] == "active"
        assert project["progress"] == 0
        assert {item["status"] for item in project["commitments"]} == {"reserved"}
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_routes WHERE campaign_id='c' AND route_id=?",
            (started["route_id"],),
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM economy_routes WHERE campaign_id='c' AND id LIKE ?",
            (f"{started['route_id']}:%",),
        ).fetchone()[0] == 0
