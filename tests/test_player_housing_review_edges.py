"""Regression probes for player-housing resource and interrupted-work edges."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from test_player_housing import _balance, _blueprint, _issue, _public, _quote, _start, _world
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel
from world_engine.politics import PoliticsKernel
from world_engine.simulation import SimulationKernel


def test_prior_character_commitment_prevents_housing_double_spend(tmp_path) -> None:
    engine, housing = _world(tmp_path)
    _issue(engine, housing)
    with engine._write_db() as db:
        PoliticsKernel(engine).reserve_db(
            db,
            "c",
            "review-prior-gp-commitment",
            actor_kind="character",
            actor_id="hero",
            resource_kind="currency",
            resource_key="gp",
            amount=45.0,
            purpose_kind="review",
            purpose_id="prior-commitment",
            revision=engine._next_revision(db, "c"),
            when=datetime.fromisoformat(engine.get_campaign("c")["world_time"]),
        )

    quote = _quote(housing)
    assert quote["requirements"][0]["available"] == 5.0
    with pytest.raises(ValueError, match="insufficient uncommitted currency"):
        _start(housing, quote=quote)

    assert _balance(engine, "currency", "gp") == 5.0
    assert _balance(engine, "inventory", "wood") == 8.0
    with engine._db() as db:
        assert not db.execute(
            "SELECT 1 FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()
        commitment = db.execute(
            "SELECT status,consumed,released FROM politics_commitments "
            "WHERE campaign_id='c' AND id='review-prior-gp-commitment'"
        ).fetchone()
    assert tuple(commitment) == ("reserved", 0.0, 0.0)


def test_equipped_material_units_cannot_fund_housing(tmp_path) -> None:
    engine, housing = _world(tmp_path)
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "character",
        "hero",
        body_tags=[],
        slot_capacities={"hands": 5},
        manipulators={},
        diet={"accepted_item_tags": ["resource"]},
    )
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile("c", "wood", slot_requirements={"hands": 1})
    for index in range(5):
        equipment.equip("c", f"review-equip-{index}", "character", "hero", "wood")

    _issue(engine, housing)
    quote = _quote(housing)
    wood = next(item for item in quote["requirements"] if item["kind"] == "inventory")
    assert wood["available"] == 3.0
    with pytest.raises(ValueError, match="bound to equipment units"):
        _start(housing, quote=quote)

    assert _balance(engine, "currency", "gp") == 50.0
    assert _balance(engine, "inventory", "wood") == 8.0
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_units "
            "WHERE campaign_id='c' AND owner_id='hero' AND item_id='wood' AND equipped=1"
        ).fetchone()[0] == 5
        assert not db.execute(
            "SELECT 1 FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()


def test_unrelated_construction_projects_do_not_hide_owned_housing(tmp_path) -> None:
    engine, housing = _world(tmp_path)
    _issue(engine, housing)
    property_id = _start(housing)["property"]["property_id"]
    with engine._write_db() as db:
        project = dict(
            db.execute(
                "SELECT * FROM politics_projects WHERE campaign_id='c'"
            ).fetchone()
        )
        columns = [
            str(row["name"])
            for row in db.execute("PRAGMA table_info(politics_projects)").fetchall()
        ]
        placeholders = ",".join("?" for _ in columns)
        for index in range(401):
            clone = dict(project)
            clone["id"] = f"aaa-unrelated-construction-{index:03d}"
            clone["name"] = f"Unrelated construction {index}"
            clone["metadata_json"] = "{}"
            db.execute(
                f"INSERT INTO politics_projects({','.join(columns)}) VALUES({placeholders})",
                [clone[column] for column in columns],
            )

    options = housing.interact("c", "options", "character", "hero", {})
    assert [item["property_id"] for item in options["properties"]] == [property_id]


def test_public_interrupted_housing_work_tracks_actual_elapsed_time(
    tmp_path, monkeypatch
) -> None:
    engine, housing = _world(tmp_path)
    blueprint = _blueprint()
    blueprint["work_session_minutes"] = 120
    _issue(engine, housing, blueprint=blueprint)
    property_id = _start(housing)["property"]["property_id"]
    original_advance = SimulationKernel.advance_db

    def interrupt_after_thirty_minutes(kernel, db, campaign_id, minutes, **kwargs):
        del kernel, minutes, kwargs
        campaign = dict(
            db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        )
        finish = datetime.fromisoformat(campaign["world_time"]) + timedelta(minutes=30)
        db.execute(
            "UPDATE campaigns SET world_time=?,updated_at=? WHERE id=?",
            (finish.isoformat(), engine._now(), campaign_id),
        )
        engine._next_revision(db, campaign_id)
        updated = dict(
            db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        )
        updated["settings"] = engine._loads(updated.pop("settings_json"))
        updated["simulation"] = {}
        updated["simulation_stop"] = {
            "event_id": 1,
            "event_type": "review_interruption",
            "world_time": finish.isoformat(),
            "region": "town",
            "visibility": "public",
        }
        return updated

    monkeypatch.setattr(SimulationKernel, "advance_db", interrupt_after_thirty_minutes)
    result = _public(
        engine,
        {"action": "work", "property_id": property_id},
        "review-partial-housing-work",
    )
    monkeypatch.setattr(SimulationKernel, "advance_db", original_advance)

    step = result["steps"][0]
    action_time = step["action_time"]
    work = step["result"]
    assert action_time["status"] == "interrupted"
    assert action_time["planned_minutes"] == 120
    assert action_time["applied_minutes"] == 30
    assert action_time["remaining_minutes"] == 90
    assert action_time["activity_status"] == "interrupted"
    assert work["activity"]["applied_minutes"] == 30
    assert work["activity"]["remaining_minutes"] == 90
    assert work["progress_applied"] == pytest.approx(0.25)
    assert work["property"]["progress"] == pytest.approx(0.25)
