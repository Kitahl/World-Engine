from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from mapwright import Lot, Settlement, Ward

from world_engine import WorldEngine
from world_engine.construction import (
    CONSTRUCTION_PROJECT_KIND,
    CONSTRUCTION_VERSION,
    ConstructionKernel,
)
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel
from world_engine.spatial import semantic_digest
from world_engine.world_systems import WorldSystemsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _settlement(name: str) -> Settlement:
    return Settlement(
        width=100,
        height=100,
        name=name,
        footprint=[(0, 0), (100, 0), (100, 100), (0, 100)],
        wards=[
            Ward(
                id=1,
                polygon=[(0, 0), (100, 0), (100, 100), (0, 100)],
                center=(50, 50),
                name="Commons",
                kind="market",
            )
        ],
        lots=[Lot(id=7, polygon=[(10, 10), (20, 10), (20, 20), (10, 20)], ward=1)],
    )


def _fixture(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "world.sqlite3")
    engine.ensure_campaign("c", "Construction", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "other", "Other")
    engine.upsert_faction("c", "owner", "Owner")
    engine.upsert_faction("c", "outsider", "Outsider")
    engine.save_item_def("c", "wood", "Wood", base_price=2)
    systems = WorldSystemsKernel(engine)
    systems.save_map(
        "c",
        "town-grid",
        "Town physical map",
        scope_type="location",
        scope_id="town",
        bounds={"min_x": 0, "max_x": 9, "min_y": 0, "max_y": 9, "min_z": 0, "max_z": 0},
    )
    systems.save_tile(
        "c",
        "town-grid",
        9,
        9,
        0,
        terrain="old stone",
        terrain_hp=80,
        state={"old": True},
    )
    systems.save_discoverable(
        "c",
        "old-secret",
        "secret",
        map_id="town-grid",
        x=9,
        y=9,
        z=0,
        payload={"old": True},
    )
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(
                   campaign_id,atlas_id,contract_version,mode,name,width_units,height_units,
                   miles_per_unit,bounds_json,terrain_json,features_json,provenance_json,
                   semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0','original','Atlas',10,10,1,
                      '{}','{}','[]','{}','fixture',?,?)""",
            (now, now),
        )
        for location_id, map_id, name in (
            ("town", "local:town", "Town"),
            ("other", "local:other", "Other"),
        ):
            db.execute(
                """INSERT INTO spatial_local_maps(
                       campaign_id,map_id,atlas_id,location_id,width_units,height_units,
                       settlement_json,metadata_json,updated_at)
                   VALUES('c',?,'atlas',?,100,100,?,?,?)""",
                (
                    map_id,
                    location_id,
                    json.dumps(_settlement(name).to_dict(), sort_keys=True),
                    json.dumps(
                        {
                            "meters_per_unit": 10,
                            "scale_kind": "local_layout_units",
                            "preserved": location_id,
                        },
                        sort_keys=True,
                    ),
                    now,
                ),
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
               VALUES('c','faction','owner','wood',50,'{}',?)""",
            (now,),
        )
        db.execute(
            """INSERT INTO settlement_labor(
                   campaign_id,location_id,occupation,demand,supply,filled,productivity,
                   wage_index,state_json,updated_world_time,updated_at)
               VALUES('c','town','builders',0,16,0,1,1,?, ?,?)""",
            (
                engine._dumps(
                    {
                        "politics_labor_reserved": 0,
                        "politics_labor_reserved_filled": 0,
                    }
                ),
                START.isoformat(),
                now,
            ),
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
    return engine


def _contract(
    *,
    footprint: list[list[float]] | None = None,
    service_id: str = "watch-post",
    physical_x: int = 2,
) -> dict:
    return {
        "version": CONSTRUCTION_VERSION,
        "enterable": True,
        "map_id": "local:town",
        "ward_id": 1,
        "footprint": footprint or [[40, 40], [50, 40], [50, 50], [40, 50]],
        "physical": {
            "map_id": "town-grid",
            "x": physical_x,
            "y": 2,
            "z": 0,
            "terrain": "wood watch post",
            "terrain_hp": 30,
            "material_id": "wood",
        },
        "service": {
            "id": service_id,
            "kind": "guard",
            "name": "Watch Post",
            "capacity": 3,
        },
        "interior": {},
    }


def _requirements(
    *, currency: float = 5, wood: float = 2, labor: float = 4
) -> list[dict]:
    return [
        {"kind": "currency", "key": "gp", "amount": currency},
        {"kind": "inventory", "key": "wood", "amount": wood},
        {"kind": "labor", "key": "builders", "amount": labor, "location_id": "town"},
    ]


def _create_and_start(
    engine: WorldEngine,
    *,
    project_id: str = "watch",
    contract: dict | None = None,
    requirements: list[dict] | None = None,
) -> None:
    construction = ConstructionKernel(engine)
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        construction.create_project_db(
            db,
            "c",
            project_id,
            owner_faction_id="owner",
            location_id="town",
            name="Build watch post",
            work_required=4,
            requirements=requirements or _requirements(),
            construction=contract or _contract(),
            revision=revision,
            when=START,
        )
        labor_reserved = db.execute(
            """SELECT COALESCE(SUM(amount-consumed-released),0) n
               FROM politics_commitments WHERE campaign_id='c' AND resource_kind='labor'
                 AND resource_key='builders' AND location_id='town' AND status='reserved'"""
        ).fetchone()["n"]
        db.execute(
            """UPDATE settlement_labor SET state_json=?
               WHERE campaign_id='c' AND location_id='town' AND occupation='builders'""",
            (
                engine._dumps(
                    {
                        "politics_labor_reserved": labor_reserved,
                        "politics_labor_reserved_filled": labor_reserved,
                    }
                ),
            ),
        )
        politics.start_project_db(db, "c", project_id, revision=revision, when=START)


def _step(engine: WorldEngine, when: datetime) -> dict:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return PoliticsKernel(engine).step_db(db, "c", revision, when)


def _rows(engine: WorldEngine) -> dict:
    with engine._db() as db:
        project = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
        return {
            "project": dict(project) if project else None,
            "commitments": [
                dict(row)
                for row in db.execute(
                    """SELECT resource_kind,status,amount,consumed,released
                       FROM politics_commitments WHERE campaign_id='c' AND purpose_id='watch'
                       ORDER BY resource_kind"""
                ).fetchall()
            ],
            "local": dict(
                db.execute(
                    "SELECT * FROM spatial_local_maps WHERE campaign_id='c' AND map_id='local:town'"
                ).fetchone()
            ),
            "other": dict(
                db.execute(
                    "SELECT * FROM spatial_local_maps WHERE campaign_id='c' AND map_id='local:other'"
                ).fetchone()
            ),
            "tiles": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM spatial_tiles WHERE campaign_id='c' ORDER BY map_id,z,y,x"
                ).fetchall()
            ],
            "services": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM town_services WHERE campaign_id='c' ORDER BY id"
                ).fetchall()
            ],
            "discoverables": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM discoverables WHERE campaign_id='c' ORDER BY id"
                ).fetchall()
            ],
        }


def test_completion_is_atomic_target_scoped_and_replay_safe(tmp_path) -> None:
    engine = _fixture(tmp_path)
    before = _rows(engine)
    _create_and_start(engine)

    tally = _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    after = _rows(engine)
    replay = _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    replayed = _rows(engine)

    assert tally["projects_completed"] == 1
    assert tally == replay
    assert after == replayed
    assert (after["project"]["status"], after["project"]["progress"]) == (
        "completed",
        4,
    )
    assert {(row["resource_kind"], row["status"]) for row in after["commitments"]} == {
        ("currency", "consumed"),
        ("inventory", "consumed"),
        ("labor", "released"),
    }
    settlement = Settlement.from_dict(json.loads(after["local"]["settlement_json"]))
    assert [(lot.id, lot.ward) for lot in settlement.lots] == [(7, 1), (8, 1)]
    assert settlement.lots[0].polygon == [
        (10.0, 10.0),
        (20.0, 10.0),
        (20.0, 20.0),
        (10.0, 20.0),
    ]
    assert after["other"] == before["other"]
    assert after["discoverables"] == before["discoverables"]
    old_tile = next(tile for tile in after["tiles"] if (tile["x"], tile["y"]) == (9, 9))
    assert old_tile == before["tiles"][0]
    new_tile = next(tile for tile in after["tiles"] if (tile["x"], tile["y"]) == (2, 2))
    assert (
        new_tile["map_id"],
        new_tile["x"],
        new_tile["y"],
        new_tile["terrain_hp"],
    ) == (
        "town-grid",
        2,
        2,
        30,
    )
    tile_state = engine._loads(new_tile["state_json"])
    assert tile_state["construction"]["project_id"] == "watch"
    service_state = engine._loads(after["services"][0]["state_json"])
    assert service_state["capacity"] == 3
    assert service_state["owner_id"] == "owner"
    project_metadata = engine._loads(after["project"]["metadata_json"])
    assert project_metadata["construction"]["receipt"]["lot_id"] == 8


@pytest.mark.parametrize("kind", ["water", "guard", "healer", "housing"])
def test_open_infrastructure_has_no_fake_interior(tmp_path, kind) -> None:
    engine = _fixture(tmp_path)
    contract = _contract(service_id="open-well")
    contract.pop("interior")
    contract["enterable"] = False
    contract["service"] = {
        **contract["service"],
        "kind": kind,
        "name": "Open Well",
    }
    _create_and_start(engine, contract=contract)

    assert _step(engine, datetime(1492, 1, 2, tzinfo=UTC))["projects_completed"] == 1
    with engine._db() as db:
        service = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='open-well'"
        ).fetchone()
        assert "interior_location_id" not in engine._loads(service["state_json"])[
            "construction"
        ]
        assert db.execute(
            """SELECT COUNT(*) n FROM locations WHERE campaign_id='c'
               AND id LIKE 'constructed-interior:%'"""
        ).fetchone()["n"] == 0

    # A legacy migration must not override an explicit open-air classification.
    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        assert db.execute(
            """SELECT COUNT(*) n FROM locations WHERE campaign_id='c'
               AND id LIKE 'constructed-interior:%'"""
        ).fetchone()["n"] == 0


def test_enterable_structure_null_interior_uses_default_room(tmp_path) -> None:
    engine = _fixture(tmp_path)
    contract = _contract()
    contract["interior"] = None
    contract["service"]["kind"] = "water"
    _create_and_start(engine, contract=contract)
    assert _step(engine, datetime(1492, 1, 2, tzinfo=UTC))["projects_completed"] == 1
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) n FROM locations WHERE campaign_id='c'
               AND id LIKE 'constructed-interior:%'"""
        ).fetchone()["n"] == 1


def test_legacy_active_project_without_interior_keeps_receipt_identity(tmp_path) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    with engine._write_db() as db:
        row = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
        metadata = engine._loads(row["metadata_json"])
        metadata["construction"].pop("interior")
        metadata["construction"].pop("enterable")
        db.execute(
            """UPDATE politics_projects SET metadata_json=?
               WHERE campaign_id='c' AND id='watch'""",
            (engine._dumps(metadata),),
        )

    assert _step(engine, datetime(1492, 1, 2, tzinfo=UTC))["projects_completed"] == 1
    with engine._db() as db:
        row = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
    contract = engine._loads(row["metadata_json"])["construction"]
    receipt = contract.pop("receipt")
    assert receipt["interior"]["location_id"].startswith("constructed-interior:")
    assert receipt["id"] == semantic_digest(
        {
            "version": CONSTRUCTION_VERSION,
            "campaign_id": "c",
            "project_id": "watch",
            "contract": contract,
        }
    )


def test_unauthorized_unfunded_and_colliding_projects_leave_no_ledger_rows(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    kernel = ConstructionKernel(engine)
    with engine._write_db() as db:
        db.execute(
            "UPDATE politics_territorial_control SET controller_faction_id='outsider' WHERE campaign_id='c' AND location_id='town'"
        )
    with (
        pytest.raises(ValueError, match="does not control"),
        engine._write_db() as db,
    ):
        kernel.create_project_db(
            db,
            "c",
            "unauthorized",
            owner_faction_id="owner",
            location_id="town",
            name="Unauthorized",
            work_required=4,
            requirements=_requirements(),
            construction=_contract(),
            revision=engine._next_revision(db, "c"),
            when=START,
        )
    with engine._write_db() as db:
        db.execute(
            "UPDATE politics_territorial_control SET controller_faction_id='owner' WHERE campaign_id='c' AND location_id='town'"
        )
        db.execute(
            "UPDATE owner_balances SET amount=2 WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='owner' AND currency_key='gp'"
        )
    with (
        pytest.raises(ValueError, match="insufficient uncommitted currency"),
        engine._write_db() as db,
    ):
        kernel.create_project_db(
            db,
            "c",
            "unfunded",
            owner_faction_id="owner",
            location_id="town",
            name="Unfunded",
            work_required=4,
            requirements=_requirements(),
            construction=_contract(),
            revision=engine._next_revision(db, "c"),
            when=START,
        )
    with engine._write_db() as db:
        db.execute(
            "UPDATE owner_balances SET amount=100 WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='owner' AND currency_key='gp'"
        )
        db.execute(
            "UPDATE inventories SET qty=1 WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='owner' AND item_id='wood'"
        )
    with (
        pytest.raises(ValueError, match="insufficient uncommitted inventory"),
        engine._write_db() as db,
    ):
        kernel.create_project_db(
            db,
            "c",
            "input-shortfall",
            owner_faction_id="owner",
            location_id="town",
            name="Input shortfall",
            work_required=4,
            requirements=_requirements(),
            construction=_contract(),
            revision=engine._next_revision(db, "c"),
            when=START,
        )
    with engine._write_db() as db:
        db.execute(
            "UPDATE inventories SET qty=50 WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='owner' AND item_id='wood'"
        )
    with (
        pytest.raises(ValueError, match="overlaps existing lot"),
        engine._write_db() as db,
    ):
        kernel.create_project_db(
            db,
            "c",
            "collision",
            owner_faction_id="owner",
            location_id="town",
            name="Collision",
            work_required=4,
            requirements=_requirements(),
            construction=_contract(footprint=[[12, 12], [18, 12], [18, 18], [12, 18]]),
            revision=engine._next_revision(db, "c"),
            when=START,
        )
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM politics_projects WHERE campaign_id='c'"
            ).fetchone()[0]
            == 0
        )
        assert (
            db.execute(
                "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
            ).fetchone()[0]
            == 0
        )
        assert (
            db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_id='owner'"
            ).fetchone()[0]
            == 100
        )
        assert (
            db.execute(
                "SELECT qty FROM inventories WHERE campaign_id='c' AND owner_id='owner' AND item_id='wood'"
            ).fetchone()[0]
            == 50
        )


def test_invalid_injected_contract_and_labor_loss_block_without_banking_time(
    tmp_path,
) -> None:
    invalid_engine = _fixture(tmp_path / "invalid")
    invalid_politics = PoliticsKernel(invalid_engine)
    with invalid_engine._write_db() as db:
        revision = invalid_engine._next_revision(db, "c")
        invalid_politics.create_project_db(
            db,
            "c",
            "watch",
            owner_faction_id="owner",
            location_id="town",
            project_kind=CONSTRUCTION_PROJECT_KIND,
            name="Injected",
            work_required=4,
            requirements=_requirements(),
            revision=revision,
            when=START,
            metadata={},
        )
        invalid_politics.start_project_db(
            db, "c", "watch", revision=revision, when=START
        )
    blocked = _step(invalid_engine, datetime(1492, 1, 2, tzinfo=UTC))
    invalid = _rows(invalid_engine)
    assert blocked["projects_blocked_resources"] == 1
    assert invalid["project"]["progress"] == 0
    assert (
        invalid["project"]["last_step_world_time"]
        == datetime(1492, 1, 2, tzinfo=UTC).isoformat()
    )
    assert all(row["status"] == "reserved" for row in invalid["commitments"])

    engine = _fixture(tmp_path / "labor")
    _create_and_start(engine)
    with engine._write_db() as db:
        db.execute(
            """UPDATE settlement_labor SET state_json=?
               WHERE campaign_id='c' AND location_id='town' AND occupation='builders'""",
            (
                engine._dumps(
                    {
                        "politics_labor_reserved": 4,
                        "politics_labor_reserved_filled": 0,
                    }
                ),
            ),
        )
    day_two = _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    blocked_state = _rows(engine)
    assert day_two["projects_blocked_resources"] == 1
    assert blocked_state["project"]["progress"] == 0
    assert (
        blocked_state["project"]["last_step_world_time"]
        == datetime(1492, 1, 2, tzinfo=UTC).isoformat()
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE settlement_labor SET state_json=?
               WHERE campaign_id='c' AND location_id='town' AND occupation='builders'""",
            (
                engine._dumps(
                    {
                        "politics_labor_reserved": 4,
                        "politics_labor_reserved_filled": 4,
                    }
                ),
            ),
        )
    day_three = _step(engine, datetime(1492, 1, 3, tzinfo=UTC))
    recovered = _rows(engine)
    assert day_three["projects_completed"] == 1
    assert recovered["project"]["progress"] == 4


def test_completion_failure_rolls_back_progress_resources_and_map(tmp_path) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    before = _rows(engine)
    WorldSystemsKernel(engine).save_service(
        "c",
        "watch-post",
        "town",
        "guard",
        "Pre-existing service",
        state={"capacity": 9},
    )
    with pytest.raises(ValueError, match="service id is already occupied"):
        _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    after = _rows(engine)
    assert after["project"]["status"] == "active"
    assert after["project"]["progress"] == 0
    assert after["project"]["last_step_world_time"] == START.isoformat()
    assert after["commitments"] == before["commitments"]
    assert after["local"] == before["local"]
    assert len(after["tiles"]) == len(before["tiles"])
    assert len(after["services"]) == 1
    with engine._db() as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM politics_daily_steps WHERE campaign_id='c' AND day_key='1492-01-02'"
            ).fetchone()[0]
            == 0
        )


def test_physical_destruction_removes_real_service_capacity_without_erasing_map_or_stock(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    before = _rows(engine)
    with engine._write_db() as db:
        db.execute(
            """UPDATE town_services SET inventory_json='[{"item_id":"torch","qty":2}]',
                      schedule_json='{"open":"dawn"}'
               WHERE campaign_id='c' AND id='watch-post'"""
        )
    damaged = WorldSystemsKernel(engine).damage_tile(
        "c", "town-grid", 2, 2, 0, 30, reason="construction destruction regression"
    )
    after = _rows(engine)

    assert damaged["newly_destroyed"] is True
    settlement = Settlement.from_dict(json.loads(after["local"]["settlement_json"]))
    assert [(lot.id, lot.ward) for lot in settlement.lots] == [(7, 1), (8, 1)]
    assert after["other"] == before["other"]
    service = after["services"][0]
    state = engine._loads(service["state_json"])
    assert state["capacity"] == 0
    assert state["active"] is False
    assert json.loads(service["inventory_json"]) == [{"item_id": "torch", "qty": 2}]
    assert json.loads(service["schedule_json"]) == {"open": "dawn"}
    with engine._db() as db:
        available = PopulationKernel(engine)._available_services_db(db, "c", "town")
        project_metadata = engine._loads(
            db.execute(
                "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
            ).fetchone()[0]
        )
    assert available["guard"] == 0
    assert project_metadata["construction"]["receipt"]["destroyed"] is True
    local_metadata = engine._loads(after["local"]["metadata_json"])
    assert local_metadata["construction_receipts"]["watch"]["destroyed"] is True

    repeated = WorldSystemsKernel(engine).damage_tile(
        "c", "town-grid", 2, 2, 0, 5, reason="repeat destruction"
    )
    assert repeated["newly_destroyed"] is False
    assert _rows(engine)["services"] == after["services"]


def test_legacy_completed_structure_backfill_follows_destruction_lifecycle(
    tmp_path,
) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    with engine._write_db() as db:
        project = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
        active_metadata = engine._loads(project["metadata_json"])
        active_metadata["construction"].pop("interior")
        active_metadata["construction"].pop("enterable")
        db.execute(
            """UPDATE politics_projects SET metadata_json=?
               WHERE campaign_id='c' AND id='watch'""",
            (engine._dumps(active_metadata),),
        )
    _step(engine, datetime(1492, 1, 2, tzinfo=UTC))
    with engine._write_db() as db:
        project = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
        metadata = engine._loads(project["metadata_json"])
        removed_interior = metadata["construction"]["receipt"].pop("interior")
        db.execute(
            """UPDATE politics_projects SET metadata_json=?
               WHERE campaign_id='c' AND id='watch'""",
            (engine._dumps(metadata),),
        )
        local = db.execute(
            """SELECT metadata_json FROM spatial_local_maps
               WHERE campaign_id='c' AND map_id='local:town'"""
        ).fetchone()
        local_metadata = engine._loads(local["metadata_json"])
        local_metadata["construction_receipts"]["watch"].pop("interior")
        db.execute(
            """UPDATE spatial_local_maps SET metadata_json=?
               WHERE campaign_id='c' AND map_id='local:town'""",
            (engine._dumps(local_metadata),),
        )
        service = db.execute(
            """SELECT state_json FROM town_services
               WHERE campaign_id='c' AND id='watch-post'"""
        ).fetchone()
        state = engine._loads(service["state_json"])
        state["construction"].pop("interior_location_id")
        db.execute(
            """UPDATE town_services SET state_json=?
               WHERE campaign_id='c' AND id='watch-post'""",
            (engine._dumps(state),),
        )
        interior_id = removed_interior["location_id"]
        db.execute(
            """DELETE FROM location_links WHERE campaign_id='c'
               AND (from_id=? OR to_id=?)""",
            (interior_id, interior_id),
        )
        db.execute(
            "DELETE FROM locations WHERE campaign_id='c' AND id=?",
            (interior_id,),
        )

    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        service = db.execute(
            """SELECT state_json FROM town_services
               WHERE campaign_id='c' AND id='watch-post'"""
        ).fetchone()
        binding = reopened._loads(service["state_json"])["construction"]
    interior_id = binding["interior_location_id"]
    assert binding["legacy_interior"]["location_id"] == interior_id
    reopened.upsert_npc("c", "guest", "Guest", location=interior_id)

    damaged = WorldSystemsKernel(reopened).damage_tile(
        "c", "town-grid", 2, 2, 0, 30, reason="legacy interior destruction"
    )
    assert damaged["newly_destroyed"] is True
    assert reopened.get_npc("c", "guest")["location"] == "town"
    assert reopened.get_location("c", interior_id)["state"]["constructed_interior"][
        "active"
    ] is False
    assert not any(
        interior_id in {row["from_id"], row["to_id"]}
        for row in reopened.get_location_links("c")
    )
    assert WorldSystemsKernel(reopened).damage_tile(
        "c", "town-grid", 2, 2, 0, 1, reason="repeat legacy destruction"
    )["newly_destroyed"] is False
