"""Regression witnesses for generated civic-levy namespace provenance."""
from __future__ import annotations

import pytest

from world_engine.civilization_defaults import (
    CIVILIZATION_PROFILE,
    _prepare_civic_levies,
)


def _payload(*, location_namespace: str | None = None) -> dict:
    namespace = "levy-review"
    location_state = {}
    if location_namespace is not None:
        location_state["generated_namespace"] = location_namespace
    return {
        "locations": [
            {"id": f"{namespace}__location_keep", "state": location_state}
        ],
        "factions": [
            {
                "id": f"{namespace}__faction_keep",
                "leader_id": f"{namespace}__npc_leader",
                "state": {"generated_namespace": namespace},
            }
        ],
        "npcs": [
            {
                "id": f"{namespace}__npc_leader",
                "location": f"{namespace}__location_keep",
                "faction_id": f"{namespace}__faction_keep",
            }
        ],
        "population_cohorts": [
            {
                "id": f"{namespace}__cohort_residents",
                "location_id": f"{namespace}__location_keep",
                "faction_id": None,
                "age_band": "adult",
                "labor_participation": 0.5,
                "count": 200.0,
                "state": {},
            }
        ],
        "items": [
            {
                "id": f"{namespace}__item_provisions",
                "metadata": {
                    "food_unit_profile": CIVILIZATION_PROFILE,
                    "population_food_units": 500,
                },
            }
        ],
        "economy_inventories": [
            {
                "owner_kind": "location",
                "owner_id": f"{namespace}__location_keep",
                "item_id": f"{namespace}__item_provisions",
                "qty": 10.0,
            }
        ],
    }


def _controls() -> list[dict]:
    return [
        {
            "location_id": "levy-review__location_keep",
            "controller_faction_id": "levy-review__faction_keep",
            "occupation_state": "controlled",
            "control": 1.0,
        }
    ]


def test_civic_levy_uses_faction_namespace_when_location_state_omits_it() -> None:
    payload = _payload()

    _prepare_civic_levies(payload, _controls(), CIVILIZATION_PROFILE)

    source, levy = payload["population_cohorts"]
    assert source["count"] == 198.0
    assert levy["id"].startswith("levy-review__civic_levy_")
    assert levy["count"] == 2.0
    location_supply, faction_supply = payload["economy_inventories"]
    assert location_supply["qty"] == 8.0
    assert faction_supply["owner_id"] == "levy-review__faction_keep"
    assert faction_supply["qty"] == 2.0


def test_civic_levy_rejects_conflicting_location_and_faction_namespaces() -> None:
    payload = _payload(location_namespace="other-generation")

    with pytest.raises(ValueError, match="namespace mismatch"):
        _prepare_civic_levies(payload, _controls(), CIVILIZATION_PROFILE)

    assert len(payload["population_cohorts"]) == 1
    assert payload["population_cohorts"][0]["count"] == 200.0
    assert payload["economy_inventories"][0]["qty"] == 10.0
