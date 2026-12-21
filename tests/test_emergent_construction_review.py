from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from mapwright import Settlement, Ward

from tests.test_emergent_construction import (
    _contract,
    _create_and_start,
    _fixture,
    _requirements,
)
from world_engine.construction import CONSTRUCTION_PROJECT_KIND, ConstructionKernel
from world_engine.environment import EnvironmentKernel
from world_engine.politics import PoliticsKernel
from world_engine.world_systems import WorldSystemsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _fill_construction_labor(engine) -> None:
    with engine._write_db() as db:
        reserved = db.execute(
            """SELECT COALESCE(SUM(amount-consumed-released),0) AS n
               FROM politics_commitments WHERE campaign_id='c'
                 AND purpose_kind='project' AND purpose_id='watch'
                 AND resource_kind='labor' AND status='reserved'"""
        ).fetchone()["n"]
        db.execute(
            """UPDATE settlement_labor SET state_json=?
               WHERE campaign_id='c' AND location_id='town' AND occupation='builders'""",
            (
                engine._dumps(
                    {
                        "politics_labor_reserved": reserved,
                        "politics_labor_reserved_filled": reserved,
                    }
                ),
            ),
        )


def test_generic_politics_authoring_cannot_claim_construction_project_kind(tmp_path) -> None:
    engine = _fixture(tmp_path)
    with pytest.raises(ValueError, match="construction"):
        PoliticsKernel(engine).dispatch(
            "create_project",
            "c",
            {
                "principal_kind": "faction",
                "principal_id": "owner",
                "request_key": "generic-construction",
                "project_id": "watch",
                "owner_faction_id": "owner",
                "location_id": "town",
                "project_kind": CONSTRUCTION_PROJECT_KIND,
                "name": "Generic watch post",
                "work_required": 4,
                "requirements": _requirements(),
                "metadata": {"construction": _contract()},
            },
        )


def test_footprint_cannot_cross_a_concave_ward_notch(tmp_path) -> None:
    engine = _fixture(tmp_path)
    concave = Settlement(
        width=100,
        height=100,
        name="Concave ward",
        footprint=[(0, 0), (100, 0), (100, 100), (0, 100)],
        wards=[
            Ward(
                id=1,
                polygon=[
                    (0, 0),
                    (10, 0),
                    (10, 4),
                    (4, 4),
                    (4, 6),
                    (10, 6),
                    (10, 10),
                    (0, 10),
                ],
                center=(3, 5),
                name="Notched",
                kind="market",
            )
        ],
        lots=[],
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE spatial_local_maps SET settlement_json=?
               WHERE campaign_id='c' AND map_id='local:town'""",
            (json.dumps(concave.to_dict(), sort_keys=True),),
        )
        revision = engine._next_revision(db, "c")
        with pytest.raises(ValueError, match="ward"):
            ConstructionKernel(engine).create_project_db(
                db,
                "c",
                "cross-notch",
                owner_faction_id="owner",
                location_id="town",
                name="Cross notch",
                work_required=4,
                requirements=_requirements(),
                construction=_contract(
                    footprint=[
                        [1, 1],
                        [9, 3],
                        [9, 7],
                        [1, 9],
                        [0.5, 5],
                    ]
                ),
                revision=revision,
                when=START,
            )


def test_direct_completion_cannot_materialize_a_planned_project(tmp_path) -> None:
    engine = _fixture(tmp_path)
    construction = ConstructionKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        construction.create_project_db(
            db,
            "c",
            "watch",
            owner_faction_id="owner",
            location_id="town",
            name="Build watch post",
            work_required=4,
            requirements=_requirements(),
            construction=_contract(),
            revision=revision,
            when=START,
        )
    _fill_construction_labor(engine)
    with engine._write_db() as db, pytest.raises(ValueError, match="active"):
        revision = engine._next_revision(db, "c")
        project = PoliticsKernel(engine).get_project_db(db, "c", "watch")
        construction.complete_project_db(
            db,
            "c",
            project,
            revision,
            datetime(1492, 1, 2, tzinfo=UTC),
        )


def test_tile_overwrite_cannot_orphan_completed_service_destruction_binding(tmp_path) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).step_db(
            db, "c", revision, datetime(1492, 1, 2, tzinfo=UTC)
        )

    systems = WorldSystemsKernel(engine)
    with pytest.raises(ValueError, match="construction-bound"):
        systems.save_tile(
            "c",
            "town-grid",
            2,
            2,
            0,
            terrain="re-authored post",
            terrain_hp=1,
            state={"ordinary": True},
        )
    systems.damage_tile("c", "town-grid", 2, 2, 0, 30, reason="review probe")
    with engine._db() as db:
        service = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='watch-post'"
        ).fetchone()
        project = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id='c' AND id='watch'"
        ).fetchone()
    state = engine._loads(service["state_json"])
    assert state["active"] is False
    assert state["capacity"] == 0
    assert state["destroyed_world_time"] == START.isoformat()
    assert (
        engine._loads(project["metadata_json"])["construction"]["receipt"]
        ["destroyed_world_time"]
        == START.isoformat()
    )


def test_scheduled_destruction_uses_supplied_world_time_not_campaign_clock(tmp_path) -> None:
    engine = _fixture(tmp_path)
    _create_and_start(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).step_db(
            db, "c", revision, datetime(1492, 1, 2, tzinfo=UTC)
        )
    scheduled_when = datetime(1492, 1, 5, 12, tzinfo=UTC)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        WorldSystemsKernel(engine)._damage_tile_db(
            db,
            "c",
            "town-grid",
            2,
            2,
            0,
            30,
            reason="scheduled review probe",
            revision=revision,
            emit_event=False,
            world_time=scheduled_when,
        )
        state = engine._loads(
            db.execute(
                "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='watch-post'"
            ).fetchone()["state_json"]
        )
    assert state["destroyed_world_time"] == scheduled_when.isoformat()
    assert state["destroyed_world_time"] != START.isoformat()


def test_earthquake_step_uses_outer_revision_and_boundary_for_service_destruction(
    tmp_path, monkeypatch
) -> None:
    engine = _fixture(tmp_path)
    contract = _contract()
    contract["physical"]["terrain_hp"] = 8
    _create_and_start(engine, contract=contract)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).step_db(
            db, "c", revision, datetime(1492, 1, 2, tzinfo=UTC)
        )
    environment = EnvironmentKernel(engine)
    environment.set_disaster_config(
        "c", "town", profile={
            "max_days": {str(tier): 1 for tier in range(1, 6)},
            "types": {str(tier): "earthquake" for tier in range(1, 6)},
        }
    )
    # Force this boundary's earthquake and hit probability, not its consequence.
    monkeypatch.setattr(EnvironmentKernel, "_rand_keyed", lambda *args: 0.0)
    boundary = datetime(1492, 1, 5, tzinfo=UTC)
    emitted = []
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tally = environment.step_db(
            db, "c", revision, boundary, emit=lambda *args: emitted.append(args)
        )
        service = engine._loads(db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='watch-post'"
        ).fetchone()["state_json"])
        assert db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0] == revision
    assert tally["disasters"] == 1
    assert service["active"] is False and service["capacity"] == 0
    assert service["destroyed_revision"] == revision
    assert service["destroyed_world_time"] == boundary.isoformat()
    assert engine.get_campaign("c")["world_time"] == START.isoformat()
    disaster = next(args for args in emitted if args[0] == "environment_disaster")
    assert disaster[2]["interrupts_activity"] is True
    assert disaster[3:] == ("town", boundary)
