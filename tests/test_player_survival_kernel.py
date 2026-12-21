from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine.engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel
from world_engine.player_survival import PlayerSurvivalKernel


def _engine(tmp_path):
    engine = WorldEngine(tmp_path / "survival.sqlite3")
    engine.ensure_campaign("c", "Survival", datetime(2030, 1, 1, tzinfo=timezone.utc).isoformat())
    engine.upsert_location("c", "wild", "Wild")
    engine.upsert_character("c", "hero", "Hero", location="wild", hp=10, max_hp=10)
    return engine


def _advance(kernel, engine, *, minutes=60, operation_id="advance-1"):
    with engine._write_db() as db:
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        end = start + timedelta(minutes=minutes)
        return kernel.advance_db(
            db, "c", minutes, operation_id=operation_id,
            start_world_time=start.isoformat(), end_world_time=end.isoformat(),
        )


def test_consume_uses_canonical_inventory_and_is_idempotent(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerSurvivalKernel(engine)
    engine.save_item_def("c", "ration", "Ration", metadata={"survival": {"nutrition": 20, "hydration": 5}})
    engine.set_inventory_item("c", "character", "hero", "ration", 2)
    kernel.configure("c", "hero", initial={"hunger": 60, "thirst": 20})

    assert kernel.status_for_actor("c", actor_kind="character", actor_id="hero") == {
        "enabled": True, "hunger": 60, "thirst": 20, "fatigue": 0, "exposure": 0,
    }
    first = kernel.consume_for_actor(
        "c", actor_kind="character", actor_id="hero", item_id="ration", quantity=1, operation_id="meal-1",
    )
    replay = kernel.consume_for_actor(
        "c", actor_kind="character", actor_id="hero", item_id="ration", quantity=1, operation_id="meal-1",
    )

    assert first == replay
    assert first["needs"] == pytest.approx({"hunger": 40, "thirst": 15, "fatigue": 0, "exposure": 0})
    assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == pytest.approx(1)
    with pytest.raises(ValueError, match="insufficient canonical inventory"):
        kernel.consume("c", "hero", item_id="ration", quantity=2, operation_id="meal-2")
    with pytest.raises(ValueError, match="actor_kind=character"):
        kernel.status_for_actor("c", actor_kind="npc", actor_id="hero")
    engine.save_item_def("c", "forged", "Forged", metadata={"survival": {"effects": ["heal"]}})
    engine.set_inventory_item("c", "character", "hero", "forged", 1)
    with pytest.raises(ValueError, match="unsupported item survival metadata field"):
        kernel.consume("c", "hero", item_id="forged", quantity=1, operation_id="forged-1")


def test_hunger_thirst_progress_and_boundary_conditions(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerSurvivalKernel(engine)
    kernel.configure(
        "c", "hero", initial={"hunger": 74, "thirst": 74, "fatigue": 99},
        config={"hunger_per_hour": 2, "thirst_per_hour": 2, "fatigue_per_hour": 2, "exposure_per_hour": 10, "condition_threshold": 75},
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO environment_weather(campaign_id,scope_type,scope_id,condition,precipitation,precipitation_intensity,temperature_c,wind_speed,wind_direction,humidity,visibility,severity,generated_world_time,state_json,updated_at)
               VALUES('c','location','wild','cold_snap','none',0,-10,0,'N',0.5,1,0.8,?,'{}',?)""",
            (datetime(2030, 1, 1, tzinfo=timezone.utc).isoformat(), engine._now()),
        )

    engine.advance_world("c", 60)
    result = kernel.status_for_actor("c", actor_kind="character", actor_id="hero")

    assert result == pytest.approx({"enabled": True, "hunger": 76, "thirst": 76, "fatigue": 100, "exposure": 8})
    conditions = set(engine.get_character("c", "hero")["conditions"])
    assert {"survival_fatigued", "survival_hungry", "survival_thirsty"} <= conditions


def test_weather_exposure_requires_equipped_or_explicit_carry_protection(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerSurvivalKernel(engine)
    engine.save_item_def("c", "coat", "Coat", metadata={"survival": {"protection": {"cold": 0.5}}})
    engine.set_inventory_item("c", "character", "hero", "coat", 1)
    config = {"hunger_per_hour": 0, "thirst_per_hour": 0, "fatigue_per_hour": 0, "exposure_per_hour": 10}
    kernel.configure("c", "hero", config=config)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO environment_weather(campaign_id,scope_type,scope_id,condition,precipitation,precipitation_intensity,temperature_c,wind_speed,wind_direction,humidity,visibility,severity,generated_world_time,state_json,updated_at)
               VALUES('c','location','wild','cold_snap','none',0,-10,0,'N',0.5,1,0.8,?,'{}',?)""",
            (datetime(2030, 1, 1, tzinfo=timezone.utc).isoformat(), engine._now()),
        )

    backpack = _advance(kernel, engine)["advanced"][0]
    assert backpack["protection"] == 0
    assert backpack["needs"]["exposure"] == pytest.approx(8.0)

    ItemPolicyKernel(engine).configure_actor_profile(
        "c", "character", "hero", body_tags=["humanoid"],
        slot_capacities={"torso": 1}, manipulators={"hand": 2}, diet={"accepted_item_tags": ["consumable"]},
    )
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile("c", "coat", required_body_tags=["humanoid"], slot_requirements={"torso": 1})
    equipment.equip("c", "equip-coat", "character", "hero", "coat")
    kernel.configure("c", "hero", config=config)
    result = _advance(kernel, engine, operation_id="equipped-coat")["advanced"][0]

    assert result["weather"]["source"] == "environment_weather"
    assert result["protection"] == pytest.approx(0.5)
    assert result["needs"]["exposure"] == pytest.approx(4.0)


def test_replay_is_idempotent_and_failure_rolls_back(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerSurvivalKernel(engine)
    kernel.configure("c", "hero", config={"thirst_per_hour": 10})
    start = datetime(2030, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=1)

    with (
        pytest.raises(RuntimeError),
        engine._write_db() as db,
    ):
        kernel.advance_db(db, "c", 60, operation_id="rolled-back", start_world_time=start.isoformat(), end_world_time=end.isoformat())
        raise RuntimeError("force rollback")
    assert kernel.project("c", "hero")["thirst"] == 0

    first = _advance(kernel, engine, operation_id="replay")
    second = _advance(kernel, engine, operation_id="replay")
    assert first == second
    assert kernel.project("c", "hero")["thirst"] == 10


def test_reopen_safe_projection_and_old_saves_are_inactive(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerSurvivalKernel(engine)
    # No row means an existing save remains untouched by ordinary world advance.
    engine.advance_world("c", 60)
    assert kernel.project("c", "hero") is None

    kernel.configure("c", "hero", initial={"hunger": 2})
    reopened = WorldEngine(tmp_path / "survival.sqlite3")
    projection = PlayerSurvivalKernel(reopened).project("c", "hero")
    assert projection == {"enabled": True, "hunger": 2, "thirst": 0, "fatigue": 0, "exposure": 0}
