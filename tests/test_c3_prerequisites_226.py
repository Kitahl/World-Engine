"""Check the generated freight lease against the public settlement rule."""

from datetime import datetime, timedelta, timezone
from math import ceil

import pytest

from world_engine import spatial
from world_engine.generated_opportunities import freight_destination
from world_engine.living_defaults import new_game_demographics
from world_engine.player_possessions import _shipping_settlement_world_time
from world_engine.procedural import ProceduralWorldGenerator

CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 1,
}
SETTING = {
    "locations": [
        {"name": "Lark Crossing"},
        {"name": "Mossbridge"},
        {"name": "Cedar Ford"},
    ],
}
SEED = "starter-workshop-receipt"
NAMESPACE = "workshop"


def test_generated_freight_lease_covers_return_and_hourly_settlement(monkeypatch):
    generator = ProceduralWorldGenerator()
    ordinary = generator.generate(
        SEED, CONFIG, namespace=NAMESPACE, setting_spec=SETTING,
        demographic_profile=new_game_demographics(),
    )["payload"]["player_freight_setups"][0]
    assert ordinary["rent_minutes"] == 30 * 24 * 60

    original_map_builder = spatial.build_original_world

    def build_with_long_start_links(locations, **kwargs):
        built = original_map_builder(locations, **kwargs)
        source = locations[0]["id"]
        for link in built["location_links"]:
            if source in (link["from_id"], link["to_id"]):
                assert link["bidirectional"] is True
                link["travel_hours"] = 400.0
        return built

    monkeypatch.setattr(spatial, "build_original_world", build_with_long_start_links)
    payload = generator.generate(
        SEED, CONFIG, namespace=NAMESPACE, setting_spec=SETTING,
        demographic_profile=new_game_demographics(),
        spatial_spec={
            "mode": "original",
            "starting_terrain": "forest",
            "starting_climate": "temperate",
            "relationship_scale": "nearby",
        },
    )["payload"]
    freight, = payload["player_freight_setups"]
    assert [location["name"] for location in payload["locations"]] == [
        location["name"] for location in SETTING["locations"]
    ]
    assert freight["travel_hours"] == 400
    assert freight["item_ids"] == ordinary["item_ids"]
    assert freight["rent_amount"] == ordinary["rent_amount"]

    # At this clock phase settlement nearly reaches the next full hour.
    rent_complete = datetime(1492, 1, 1, tzinfo=timezone.utc)
    return_walk = timedelta(minutes=ceil(freight["travel_hours"] * 60))
    depart = rent_complete + return_walk + timedelta(minutes=1)
    settlement = _shipping_settlement_world_time(
        depart + timedelta(hours=freight["travel_hours"])
    )
    old_expiry = rent_complete + timedelta(minutes=ordinary["rent_minutes"])
    new_expiry = rent_complete + timedelta(minutes=freight["rent_minutes"])
    assert old_expiry <= settlement < new_expiry
    assert (new_expiry - settlement).total_seconds() <= 120


def test_generation_without_the_current_public_profile_adds_no_freight():
    payload = ProceduralWorldGenerator().generate(
        SEED, CONFIG, namespace=NAMESPACE, setting_spec=SETTING,
    )["payload"]
    assert "player_freight_setups" not in payload


def test_return_route_uses_only_walkable_legs_and_local_operators():
    from copy import deepcopy

    def road(a, b, hours, **metadata):
        return dict(from_id=a, to_id=b, bidirectional=False, travel_hours=hours, metadata=metadata)

    providers = {site: site + "_staff" for site in ("home", "a", "b")}
    payload = dict(locations=[dict(id=p, state={}) for p in providers],
                   npcs=[dict(id=npc, location=p, hp=1, stats={}) for p, npc in providers.items()],
                   location_links=[road("home", "a", 400), road("home", "b", 2),
                                   road("a", "home", 5, travel_closed=True),
                                   road("b", "home", 200.01)])
    assert freight_destination(payload, "home", providers) == ("b", 2, 12001 + 120 + 62)
    payload["location_links"].append(road("a", "b", 200.01))
    before = deepcopy(payload)
    assert freight_destination(payload, "home", providers) == ("a", 400, 2 * 12001 + 24000 + 62)
    assert payload == before
    payload["npcs"][1]["hp"] = 0
    assert freight_destination(payload, "home", providers)[0] == "b"
    payload["location_links"][-2]["travel_hours"] = 721
    with pytest.raises(ValueError, match="walk back"):
        freight_destination(payload, "home", providers)
    payload["npcs"][0]["stats"]["hidden"] = True
    with pytest.raises(ValueError, match="local market operator"):
        freight_destination(payload, "home", providers)
