"""Focused contract and generation gates for typed bootstrap spatial intent."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

import app as api
from world_engine.procedural import ProceduralWorldGenerator

SMALL_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}
WOODLAND_BRIEF = {
    "starting_terrain": "forest",
    "starting_climate": "temperate",
    "relationship_scale": "nearby",
}


def test_public_spatial_brief_schema_is_closed_typed_and_optional() -> None:
    legacy = api.CampaignBootstrapRequest.model_validate({"seed": "legacy"})
    assert legacy.spatial_brief is None
    assert api._bootstrap_spatial_spec(legacy) == {"mode": "original"}

    model = api.CampaignBootstrapRequest.model_validate(
        {"seed": "woodland", "spatial_brief": WOODLAND_BRIEF}
    )
    assert api._bootstrap_spatial_spec(model) == {
        "mode": "original",
        **WOODLAND_BRIEF,
    }

    schema = api.CampaignSpatialBrief.model_json_schema()
    assert set(schema["required"]) == {
        "starting_terrain",
        "starting_climate",
        "relationship_scale",
    }
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]["relationship_scale"]["enum"]) == {
        "nearby",
        "regional",
    }


@pytest.mark.parametrize(
    "spatial_brief",
    [
        {"starting_terrain": "forest", "starting_climate": "temperate"},
        {**WOODLAND_BRIEF, "starting_climate": "arctic"},
        {**WOODLAND_BRIEF, "relationship_scale": "continental"},
        {**WOODLAND_BRIEF, "max_distance_miles": 3},
    ],
)
def test_public_spatial_brief_rejects_partial_incompatible_or_unknown_input(
    spatial_brief: dict,
) -> None:
    with pytest.raises(ValidationError):
        api.CampaignBootstrapRequest.model_validate(
            {"seed": "invalid", "spatial_brief": spatial_brief}
        )


@pytest.mark.parametrize(
    "spatial_spec",
    [
        {"mode": "original", "starting_terrain": "forest"},
        {
            "mode": "original",
            **WOODLAND_BRIEF,
            "starting_climate": "arctic",
        },
        {"mode": "original", **WOODLAND_BRIEF, "width": 48},
    ],
)
def test_low_level_spatial_brief_validation_matches_public_contract(
    spatial_spec: dict,
) -> None:
    with pytest.raises((TypeError, ValueError)):
        ProceduralWorldGenerator().generate(
            "invalid-spatial-brief",
            SMALL_CONFIG,
            namespace="invalidbrief",
            spatial_spec=spatial_spec,
        )


def test_woodland_nearby_brief_controls_real_generated_terrain_and_routes() -> None:
    generator = ProceduralWorldGenerator()
    spec = {"mode": "original", **WOODLAND_BRIEF}
    supplied = copy.deepcopy(spec)
    first = generator.generate(
        "woodland-frontier-live",
        SMALL_CONFIG,
        namespace="woodland",
        spatial_spec=supplied,
    )
    second = generator.generate(
        "woodland-frontier-live",
        SMALL_CONFIG,
        namespace="woodland",
        spatial_spec=copy.deepcopy(spec),
    )

    assert supplied == spec
    assert first == second
    payload = first["payload"]
    start = payload["locations"][0]
    start_climate = next(
        row for row in payload["climates"] if row["scope_id"] == start["id"]
    )
    package = payload["spatial"]

    assert start["state"]["biome"] == "forest"
    assert start["state"]["terrain_biome"] == "forest"
    assert start_climate["climate"] == "temperate"
    assert payload["world_bible"]["spatial_brief"] == WOODLAND_BRIEF
    assert package["atlas"]["bounds_miles"] == [0.0, 0.0, 8.0, 6.0]
    assert package["atlas"]["provenance"]["settings"]["starting_terrain"] == (
        "forest"
    )
    assert package["routes"]
    assert all(route["distance_miles"] < 10 for route in package["routes"])
    assert all(link["travel_hours"] < 10 for link in payload["location_links"])


def test_legacy_original_spatial_request_remains_byte_for_byte_deterministic() -> None:
    generated = ProceduralWorldGenerator().generate(
        "spatial-brief-legacy",
        SMALL_CONFIG,
        namespace="spatialbrief",
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )

    assert generated["content_digest"] == (
        "acfac226a4fe82d06987c2b7957e22b44b11e26f25b013be23bef16de367c35f"
    )
    assert generated["payload"]["spatial"]["digest"] == (
        "61b452f127ac50043d322c06dab1218d27147c7089c924eb3938bc62845b2a9b"
    )
    assert "spatial_brief" not in generated["payload"]["world_bible"]
