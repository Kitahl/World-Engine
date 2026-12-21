from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.construction import ConstructionKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel
from world_engine.settlement_planning import SettlementPlanningKernel
from world_engine.spatial import build_original_world, promote_spatial_package_db
from world_engine.world_systems import WorldSystemsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _blueprint() -> dict:
    return {
        "id": "guard-post-v1",
        "service_kind": "guard",
        "name": "Watch Post",
        "capacity": 3,
        "work_required": 4,
        "currency": {"key": "gp", "amount": 5},
        "material": {
            "item_id": "timber",
            "amount": 2,
            "structural_material": "wood",
        },
        "labor": {"occupation": "general", "amount": 4},
        "footprint": {"width": 6, "height": 6},
        "physical": {"terrain": "wood watch post", "terrain_hp": 30},
        "enterable": True,
    }


def _scope(*, municipal: bool = True, canonical: bool = False) -> dict:
    return {
        "id": "town-development",
        "domain": "settlement",
        "faction_id": "owner",
        "location_id": "town",
        "policy": {
            "enabled": True,
            "municipal_budget": municipal,
            "canonical_local_development": canonical,
            "blueprints": [_blueprint()],
        },
    }


def _capacity_blueprint(kind: str) -> dict:
    label = "Homes" if kind == "housing" else "Cistern"
    return {
        **_blueprint(),
        "id": f"{kind}-v1",
        "service_kind": kind,
        "name": label,
        "capacity": 10,
        "enterable": kind == "housing",
        "physical": {
            "terrain": f"wood {kind} works",
            "terrain_hp": 30,
        },
    }


def _capacity_scope(kind: str) -> dict:
    scope = _scope()
    scope["policy"]["blueprints"] = [_capacity_blueprint(kind)]
    return scope


def _fixture(
    tmp_path,
    *,
    atlas_mode: str = "original",
    timber: float = 20,
    municipal_gp: float = 100,
    prepare_surface: bool = True,
) -> WorldEngine:
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Civilization", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "owner", "Owner")
    engine.upsert_faction("c", "other", "Other")
    engine.save_item_def("c", "timber", "Timber", base_price=2)
    systems = WorldSystemsKernel(engine)
    systems.set_population(
        "c", "town", 100, food_capacity=100, safety=0.8, employment=0.8
    )
    PopulationKernel(engine).save_settlement(
        "c",
        "town",
        housing_capacity=100,
        water_capacity=100,
        state={
            "service_requirements": {"guard": {"required_capacity": 3}}
        },
    )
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
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(
                   campaign_id,atlas_id,contract_version,mode,name,width_units,
                   height_units,miles_per_unit,bounds_json,terrain_json,
                   features_json,provenance_json,semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0',?,'Atlas',40,40,1,
                      '{}','{}','[]','{}','fixture',?,?)""",
            (atlas_mode, now, now),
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
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES('c','location','town','gp',?,?)""",
            (municipal_gp, now),
        )
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES('c','faction','owner','gp',100,?)""",
            (now,),
        )
        db.execute(
            """INSERT INTO inventories(
                   campaign_id,owner_kind,owner_id,item_id,qty,metadata_json,updated_at)
               VALUES('c','location','town','timber',?,'{}',?)""",
            (timber, now),
        )
        politics.seed_defaults_db(db, "c")
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "owner",
            reason="fixture control",
            revision=revision,
            when=START,
        )
        PopulationKernel(engine).step_db(db, "c", revision, START)
        if prepare_surface:
            first = systems.prepare_surface_db(db, "c", "town")
            replay = systems.prepare_surface_db(db, "c", "town")
            assert first["created"] is True
            assert replay["created"] is False
            assert replay["map_id"] == first["map_id"]
    return engine


def _propose(engine: WorldEngine, scope: dict | None = None) -> dict:
    with engine._db() as db:
        proposals = SettlementPlanningKernel(engine).propose_db(
            db, "c", scope or _scope(), START
        )
    assert len(proposals) == 1
    return proposals[0]


def _execute(
    engine: WorldEngine,
    candidate: dict,
    *,
    scope: dict | None = None,
    key: str = "decision:1",
) -> dict:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return SettlementPlanningKernel(engine).execute_db(
            db,
            "c",
            scope or _scope(),
            candidate,
            revision=revision,
            when=START,
            decision_key=key,
        )


def _amount(engine: WorldEngine, table: str, column: str, clause: str) -> float:
    with engine._db() as db:
        row = db.execute(f"SELECT {column} n FROM {table} WHERE {clause}").fetchone()
    return float(row["n"])


def test_propose_execute_daily_completion_reduces_real_service_pressure(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    candidate = _propose(engine)

    result = _execute(engine, candidate)

    assert result["status"] == "started"
    assert result["project_status"] == "active"
    assert result["replayed"] is False
    assert _amount(
        engine,
        "owner_balances",
        "amount",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
    ) == pytest.approx(95)
    assert _amount(
        engine,
        "inventories",
        "qty",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND item_id='timber'",
    ) == pytest.approx(18)
    with engine._db() as db:
        need = db.execute(
            """SELECT required_capacity,available_capacity,gap
               FROM settlement_service_needs
               WHERE campaign_id='c' AND location_id='town' AND service_kind='guard'"""
        ).fetchone()
        assert tuple(need) == pytest.approx((3, 0, 3))
        assert (
            SettlementPlanningKernel(engine).propose_db(db, "c", _scope(), START)
            == []
        )

    day_one = START + timedelta(days=1)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PopulationKernel(engine).step_db(db, "c", revision, day_one)
        tally = PoliticsKernel(engine).step_db(db, "c", revision, day_one)
    assert tally["projects_completed"] == 1

    day_two = START + timedelta(days=2)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PopulationKernel(engine).step_db(db, "c", revision, day_two)
    with engine._db() as db:
        project = db.execute(
            "SELECT status FROM politics_projects WHERE campaign_id='c' AND id=?",
            (result["project_id"],),
        ).fetchone()
        need = db.execute(
            """SELECT required_capacity,available_capacity,gap
               FROM settlement_service_needs
               WHERE campaign_id='c' AND location_id='town' AND service_kind='guard'"""
        ).fetchone()
        service = db.execute(
            "SELECT kind,state_json FROM town_services WHERE campaign_id='c' AND id=?",
            (result["service_id"],),
        ).fetchone()
    assert project["status"] == "completed"
    assert service["kind"] == "guard"
    service_state = engine._loads(service["state_json"])
    interior_id = service_state["construction"]["interior_location_id"]
    assert engine.get_location("c", interior_id)["state"]["constructed_interior"][
        "active"
    ] is True
    assert tuple(need) == pytest.approx((3, 3, 0))


def test_insufficient_location_material_rolls_back_all_candidate_writes(tmp_path) -> None:
    engine = _fixture(tmp_path, timber=1)
    candidate = _propose(engine)

    with pytest.raises(ValueError, match="insufficient uncommitted inventory"):
        _execute(engine, candidate)

    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()["n"] == 0
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()["n"] == 0
    assert _amount(
        engine,
        "owner_balances",
        "amount",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
    ) == pytest.approx(100)


def test_nonmunicipal_policy_debits_faction_currency_but_still_uses_local_stock(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    scope = _scope(municipal=False)
    candidate = _propose(engine, scope)

    _execute(engine, candidate, scope=scope)

    assert _amount(
        engine,
        "owner_balances",
        "amount",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
    ) == pytest.approx(100)
    assert _amount(
        engine,
        "owner_balances",
        "amount",
        "campaign_id='c' AND owner_kind='faction' AND owner_id='owner' AND currency_key='gp'",
    ) == pytest.approx(95)
    assert _amount(
        engine,
        "inventories",
        "qty",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND item_id='timber'",
    ) == pytest.approx(18)


def test_stale_control_and_missing_explicit_surface_are_mutation_free(tmp_path) -> None:
    engine = _fixture(tmp_path)
    candidate = _propose(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "town",
            "other",
            reason="control changed",
            revision=revision,
            when=START,
        )
    with pytest.raises(ValueError, match="stale or not eligible"):
        _execute(engine, candidate)

    no_surface = _fixture(tmp_path / "other", prepare_surface=False)
    candidate = _propose(no_surface)
    with pytest.raises(ValueError, match="prepared physical surface"):
        _execute(no_surface, candidate)
    with no_surface._db() as db:
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()["n"] == 0


def test_zero_or_contested_control_cannot_propose(tmp_path) -> None:
    engine = _fixture(tmp_path)
    with engine._write_db() as db:
        db.execute(
            """UPDATE politics_territorial_control
               SET control=0 WHERE campaign_id='c' AND location_id='town'"""
        )
    with engine._db() as db:
        assert SettlementPlanningKernel(engine).propose_db(
            db, "c", _scope(), START
        ) == []
    with engine._write_db() as db:
        db.execute(
            """UPDATE politics_territorial_control
               SET control=1,occupation_state='contested'
               WHERE campaign_id='c' AND location_id='town'"""
        )
    with engine._db() as db:
        assert SettlementPlanningKernel(engine).propose_db(
            db, "c", _scope(), START
        ) == []


def test_canonical_geometry_requires_permission_and_rejects_lock(tmp_path) -> None:
    engine = _fixture(tmp_path, atlas_mode="canonical")
    candidate = _propose(engine)
    with pytest.raises(ValueError, match="not permitted"):
        _execute(engine, candidate)

    allowed = _scope(canonical=True)
    candidate = _propose(engine, allowed)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO canon_locks(campaign_id,object_kind,object_id,reason,locked_at)
               VALUES('c','spatial_local_map','local:town','authored',?)""",
            (engine._now(),),
        )
    with pytest.raises(ValueError, match="geometry is locked"):
        _execute(engine, candidate, scope=allowed)


def test_structural_material_binding_is_validated_before_reservation(tmp_path) -> None:
    engine = _fixture(tmp_path)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        with pytest.raises(ValueError, match="material binding"):
            ConstructionKernel(engine).create_autonomous_project_db(
                db,
                "c",
                "bad-binding",
                owner_faction_id="owner",
                location_id="town",
                name="Bad binding",
                work_required=1,
                requirements=[
                    {
                        "kind": "currency",
                        "key": "gp",
                        "amount": 1,
                        "actor_kind": "location",
                        "actor_id": "town",
                    },
                    {
                        "kind": "inventory",
                        "key": "timber",
                        "amount": 1,
                        "actor_kind": "location",
                        "actor_id": "town",
                    },
                    {
                        "kind": "labor",
                        "key": "general",
                        "amount": 1,
                        "actor_kind": "faction",
                        "actor_id": "owner",
                        "location_id": "town",
                    },
                ],
                construction={
                    "map_id": "local:town",
                    "ward_id": 1,
                    "footprint": [[1, 1], [7, 1], [7, 7], [1, 7]],
                    "physical": {
                        "map_id": WorldSystemsKernel(engine).prepare_surface_db(
                            db, "c", "town"
                        )["map_id"],
                        "x": 4,
                        "y": 4,
                        "z": 0,
                        "terrain": "stone tower",
                        "terrain_hp": 30,
                        "material_id": "stone",
                    },
                    "service": {
                        "id": "bad-service",
                        "kind": "guard",
                        "name": "Bad",
                        "capacity": 1,
                    },
                },
                municipal_budget=True,
                material_item_id="timber",
                structural_material="wood",
                revision=revision,
                when=START,
            )
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()["n"] == 0


def test_reopen_and_decision_replay_do_not_debit_twice(tmp_path) -> None:
    path = tmp_path / "world.sqlite3"
    engine = _fixture(tmp_path)
    candidate = _propose(engine)
    first = _execute(engine, candidate)

    reopened = WorldEngine(path)
    replay = _execute(reopened, candidate)

    assert replay == {
        **first,
        "status": "replayed",
        "replayed": True,
    }
    assert _amount(
        reopened,
        "owner_balances",
        "amount",
        "campaign_id='c' AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
    ) == pytest.approx(95)
    with reopened._db() as db:
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()["n"] == 1
        assert db.execute(
            "SELECT COUNT(*) n FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()["n"] == 3


@pytest.mark.parametrize("capacity_kind", ["housing", "water"])
def test_population_capacity_shortage_completion_destruction_and_replay(
    tmp_path, capacity_kind: str
) -> None:
    engine = _fixture(tmp_path)
    capacity_column = f"{capacity_kind}_capacity"
    with engine._write_db() as db:
        db.execute(
            f"""UPDATE settlement_profiles SET {capacity_column}=95
                WHERE campaign_id='c' AND location_id='town'"""
        )

    scope = _capacity_scope(capacity_kind)
    candidate = _propose(engine, scope)
    assert candidate["score"] == pytest.approx(0.05)
    assert candidate["evidence"] == [
        f"settlement_capacity_need:town:{capacity_kind}"
    ]
    result = _execute(
        engine,
        candidate,
        scope=scope,
        key=f"decision:{capacity_kind}",
    )
    with engine._db() as db:
        assert SettlementPlanningKernel(engine).propose_db(
            db, "c", scope, START
        ) == []

    day_one = START + timedelta(days=1)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PopulationKernel(engine).step_db(db, "c", revision, day_one)
        tally = PoliticsKernel(engine).step_db(db, "c", revision, day_one)
    assert tally["projects_completed"] == 1

    with engine._db() as db:
        population = PopulationKernel(engine)
        metrics = population._settlement_metrics_db(db, "c", "town")
        profile = population._profile_view_db(db, "c", "town", 100)
        baseline = db.execute(
            f"""SELECT {capacity_column} value FROM settlement_profiles
                WHERE campaign_id='c' AND location_id='town'"""
        ).fetchone()
        contribution = db.execute(
            """SELECT * FROM settlement_capacity_contributions
               WHERE campaign_id='c' AND project_id=?""",
            (result["project_id"],),
        ).fetchone()
        service = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id=?",
            (result["service_id"],),
        ).fetchone()
        project = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id=?",
            (result["project_id"],),
        ).fetchone()
        assert baseline["value"] == pytest.approx(95)
        assert profile[capacity_column] == pytest.approx(105)
        assert metrics[f"{capacity_kind}_ratio"] == pytest.approx(1.05)
        assert contribution["capacity_kind"] == capacity_kind
        assert contribution["capacity"] == pytest.approx(10)
        assert contribution["active"] == 1
        physical = engine._loads(service["state_json"])["construction"][
            "physical_tile"
        ]
        first_footprint = engine._loads(project["metadata_json"])[
            "construction"
        ]["footprint"]
        assert SettlementPlanningKernel(engine).propose_db(
            db, "c", scope, day_one
        ) == []

    day_two = START + timedelta(days=2)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        destroyed = WorldSystemsKernel(engine)._damage_tile_db(
            db,
            "c",
            physical["map_id"],
            physical["x"],
            physical["y"],
            physical["z"],
            1_000,
            revision=revision,
            emit_event=False,
            world_time=day_two,
        )
    assert destroyed["newly_destroyed"] is True

    with engine._db() as db:
        population = PopulationKernel(engine)
        profile = population._profile_view_db(db, "c", "town", 100)
        contribution = db.execute(
            """SELECT * FROM settlement_capacity_contributions
               WHERE campaign_id='c' AND project_id=?""",
            (result["project_id"],),
        ).fetchone()
        assert profile[capacity_column] == pytest.approx(95)
        assert contribution["active"] == 0
        assert contribution["reversed_revision"] is not None
        proposals = SettlementPlanningKernel(engine).propose_db(
            db, "c", scope, day_two
        )
        assert [item["arguments"]["service_kind"] for item in proposals] == [
            capacity_kind
        ]

    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tile = db.execute(
            """SELECT * FROM spatial_tiles
               WHERE campaign_id='c' AND map_id=? AND x=? AND y=? AND z=?""",
            (
                physical["map_id"],
                physical["x"],
                physical["y"],
                physical["z"],
            ),
        ).fetchone()
        replay = ConstructionKernel(engine).physical_tile_destroyed_db(
            db, "c", tile, revision, world_time=day_two
        )
    assert replay["changed"] is False
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) n FROM settlement_capacity_contributions
               WHERE campaign_id='c' AND project_id=? AND active=0""",
            (result["project_id"],),
        ).fetchone()["n"] == 1

    replacement_candidate = _propose(engine, scope)
    replacement = _execute(
        engine,
        replacement_candidate,
        scope=scope,
        key=f"decision:{capacity_kind}:replacement",
    )
    with engine._db() as db:
        replacement_row = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id=?",
            (replacement["project_id"],),
        ).fetchone()
        replacement_footprint = engine._loads(replacement_row["metadata_json"])[
            "construction"
        ]["footprint"]
    assert replacement["status"] == "started"
    assert replacement_footprint == first_footprint


def test_explicit_generated_reserve_funds_multiple_different_services(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    healer = {
        **_blueprint(),
        "id": "healer-v1",
        "service_kind": "healer",
        "name": "Infirmary",
    }
    scope = _scope()
    scope["policy"]["blueprints"] = [_blueprint(), healer]
    PopulationKernel(engine).save_settlement(
        "c",
        "town",
        state={
            "service_requirements": {
                "guard": {"required_capacity": 3},
                "healer": {"required_capacity": 3},
            }
        },
    )
    generated = build_original_world(
        [
            {
                "id": "town",
                "name": "Town",
                "description": "A development test town.",
                "region": "Test region",
                "state": {"population": 100},
            }
        ],
        seed="civilization-settlement-reserve",
        namespace="civilization-test",
        reserve_development=True,
    )["spatial"]
    reserve = generated["local_maps"][0]["metadata"]["development_reserve"]
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated)
        revision = engine._next_revision(db, "c")
        PopulationKernel(engine).step_db(db, "c", revision, START)

    with engine._db() as db:
        proposals = SettlementPlanningKernel(engine).propose_db(
            db, "c", scope, START
        )
    assert {item["arguments"]["service_kind"] for item in proposals} == {
        "guard",
        "healer",
    }
    first = _execute(engine, proposals[0], scope=scope, key="reserve:first")
    with engine._db() as db:
        remaining = SettlementPlanningKernel(engine).propose_db(
            db, "c", scope, START
        )
    assert len(remaining) == 1
    second = _execute(engine, remaining[0], scope=scope, key="reserve:second")

    with engine._db() as db:
        footprints = {
            tuple(
                tuple(point)
                for point in engine._loads(row["metadata_json"])["construction"][
                    "footprint"
                ]
            )
            for row in db.execute(
                """SELECT metadata_json FROM politics_projects
                   WHERE campaign_id='c' AND id IN (?,?)""",
                (first["project_id"], second["project_id"]),
            ).fetchall()
        }
    assert footprints == {
        tuple(tuple(point) for point in site["footprint"])
        for site in reserve["sites"][:2]
    }


def test_persisted_reserve_requires_exact_atlas_provenance_opt_in(tmp_path) -> None:
    engine = _fixture(tmp_path)
    generated = build_original_world(
        [{"id": "town", "name": "Town", "description": "Town", "region": "Test"}],
        seed="civilization-reserve-auth",
        namespace="civilization-test",
        reserve_development=True,
    )["spatial"]
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated)
        row = db.execute(
            "SELECT provenance_json FROM spatial_atlases WHERE campaign_id='c'"
        ).fetchone()
        provenance = engine._loads(row["provenance_json"])
        provenance["settings"]["reserve_development"] = False
        db.execute(
            "UPDATE spatial_atlases SET provenance_json=? WHERE campaign_id='c'",
            (engine._dumps(provenance),),
        )
    candidate = _propose(engine)
    with pytest.raises(ValueError, match="explicit original-atlas opt-in"):
        _execute(engine, candidate, key="reserve:forged-provenance")
