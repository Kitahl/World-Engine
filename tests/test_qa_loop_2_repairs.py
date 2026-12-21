from __future__ import annotations

import json
from pathlib import Path

from world_engine import WorldEngine
from world_engine.population import PopulationKernel


def _engine(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Campaign", "1492-01-01T09:00:00+00:00")
    engine.upsert_location("c", "town", "Town", region="valley")
    engine.upsert_character("c", "hero", "Hero", location="town")
    return engine


def test_public_context_uses_market_stock_not_legacy_resource_price_estimates(tmp_path):
    engine = _engine(tmp_path / "market-authority.sqlite3")
    engine.save_item_def("c", "bread", "Bread", base_price=2)
    engine.economy_dispatch("save_market", "c", {
        "market_id": "shop", "location_id": "town", "name": "Shop",
    })
    engine.economy_dispatch("set_market_item", "c", {
        "market_id": "shop", "item_id": "bread", "target_stock": 10,
    })
    engine.set_inventory_item("c", "location", "town", "bread", 7)
    engine.resolve_turn("c", mode="capabilities")
    public = engine.compile_turn_context(
        "c", actor_kind="character", actor_id="hero", max_chars=60000,
        enforce_action_contracts=True,
    )
    candidates = [item for tier in public["context"].values() for item in tier]
    assert "economy:market" not in {item["item_id"] for item in candidates}
    assert "world:economy" in {item["item_id"] for item in candidates}
    quote = engine.economy_dispatch("quote", "c", {
        "market_id": "shop", "item_id": "bread",
    })
    assert quote["stock"] == 7
    trusted = engine.compile_turn_context("c", viewer_kind="gm", location_id="town", max_chars=60000)
    internal = [item for tier in trusted["context"].values() for item in tier]
    assert "economy:market" in {item["item_id"] for item in internal}


def test_public_population_is_qualitative_while_internal_state_stays_exact(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path / "population.sqlite3")
    engine.world_systems_dispatch(
        "set_population",
        "c",
        {
            "location_id": "town",
            "population": 659,
            "food_capacity": 520,
            "safety": 0.61,
            "employment": 0.72,
            "migration_pressure": 0.320475,
        },
    )
    engine.population_dispatch(
        "save_settlement",
        "c",
        {
            "location_id": "town",
            "housing_capacity": 500,
            "water_capacity": 700,
            "prosperity": 0.7,
            "stability": 0.67,
        },
    )
    engine.population_dispatch(
        "replace_cohorts",
        "c",
        {
            "location_id": "town",
            "cohorts": [
                {
                    "id": "residents",
                    "count": 659,
                    "species": "human",
                    "culture": "valley",
                    "age_band": "mixed",
                    "livelihood": "mixed",
                    "birth_rate_annual": 0,
                    "death_rate_annual": 0,
                }
            ],
        },
    )
    engine.population_dispatch("refresh", "c", {})

    with engine._db() as db:
        exact = PopulationKernel(engine).snapshot_db(db, "c", location_id="town")
    public = engine.population_dispatch(
        "public_snapshot", "c", {"location_id": "town"}
    )["settlement"]

    assert exact["population_state"]["population"] == 659.0
    assert isinstance(exact["metrics"]["migration_pressure"], float)
    assert exact["metrics"]["migration_pressure"] > 0
    assert public["settlement_scale"] == "large village"
    assert public["housing"] == "critically strained"
    assert public["migration_outlook"] == "some pressure to leave"
    assert public["demographics"][0]["presence"] == "dominant"
    assert "headcount" in public["epistemic_basis"]

    encoded = json.dumps(public, sort_keys=True)
    for forbidden in (
        "659.0",
        "0.320475",
        '"population"',
        '"housing_capacity"',
        '"migration_pressure"',
        '"count"',
        '"household_summary"',
        '"service_gaps"',
    ):
        assert forbidden not in encoded


def test_image_dedup_uses_visual_context_and_preserves_accepted_art(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path / "images.sqlite3")
    first = engine.build_image_cue(
        "c", trigger_type="scene_start", location_id="town", scene_key="arrival"
    )
    assert first["should_generate"] is True
    engine.record_image_generation(
        "c",
        "scene_start",
        first["scene_key"],
        title=first["title"],
        prompt=first["prompt"],
        location_id="town",
        visual_context=first["visual_context"],
        image_ref="accepted-clear-art",
    )
    unchanged = engine.build_image_cue(
        "c", trigger_type="scene_start", location_id="town", scene_key="arrival"
    )
    assert unchanged["should_generate"] is False
    assert unchanged["reason"] == "already_generated_for_scene_key"

    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "town",
            "climate": "temperate",
            "season": "summer",
            "weather_weights": {"rain": 1.0},
            "state": {"auto_weather": True},
        },
    )
    engine.advance_world("c", 180, "advance to a weather boundary")
    changed = engine.build_image_cue(
        "c", trigger_type="scene_start", location_id="town", scene_key="arrival"
    )
    assert changed["should_generate"] is True
    assert changed["regenerate_reason"] == "authoritative_visual_context_changed"
    assert changed["supersedes_scene_key"] == "arrival"
    assert changed["scene_key"].startswith("arrival:context:")
    assert changed["visual_context"]["weather"] == "rain"
    assert changed["visual_context"]["engine_version_at_generation"] == "5.7.0"
    assert changed["visual_context"]["schema_version_at_generation"] == WorldEngine.SCHEMA_VERSION
    assert changed["visual_context"]["visual_cue_version"] == "WE-IMAGE-CUE-1.1"
    assert changed["visual_context"]["visual_context_digest"] != first["visual_context"]["visual_context_digest"]

    engine.record_image_generation(
        "c",
        "scene_start",
        changed["scene_key"],
        title=changed["title"],
        prompt=changed["prompt"],
        location_id="town",
        visual_context=changed["visual_context"],
        image_ref="accepted-rain-art",
    )
    old = engine._get_image_generation("c", "scene_start", "arrival")
    new = engine._get_image_generation("c", "scene_start", changed["scene_key"])
    assert old is not None and old["image_ref"] == "accepted-clear-art"
    assert old["visual_context"]["weather"] == "clear"
    assert new is not None and new["image_ref"] == "accepted-rain-art"
    assert new["visual_context"]["weather"] == "rain"

    repeated = engine.build_image_cue(
        "c", trigger_type="scene_start", location_id="town", scene_key="arrival"
    )
    assert repeated["should_generate"] is False
    assert repeated["reason"] == "already_generated_for_visual_context"
    assert repeated["scene_key"] == changed["scene_key"]


def test_image_record_overwrites_untrusted_provenance_fields(tmp_path: Path) -> None:
    engine = _engine(tmp_path / "provenance.sqlite3")
    recorded = engine.record_image_generation(
        "c",
        "scene_start",
        "manual",
        title="Manual",
        prompt="Prompt",
        location_id="town",
        visual_context={
            "engine_version_at_generation": "forged",
            "schema_version_at_generation": -1,
            "visual_cue_version": "forged",
        },
    )
    assert recorded["visual_context"] == {
        "engine_version_at_generation": "5.7.0",
        "schema_version_at_generation": WorldEngine.SCHEMA_VERSION,
        "visual_cue_version": "WE-IMAGE-CUE-1.1",
        "visual_context_complete": True,
        "content_validation": {
            "status": "not_performed",
            "reason": "image_pixels_not_submitted_to_world_engine",
            "cue_compliance_certified": False,
        },
    }
