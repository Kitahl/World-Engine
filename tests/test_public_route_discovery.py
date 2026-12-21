"""Public scene route-map discovery keeps route and layout namespaces distinct."""

from __future__ import annotations

from world_engine import WorldEngine
from world_engine.spatial import build_original_world, promote_spatial_package_db
from world_engine.world_systems import WorldSystemsKernel

_BOUNDS = {
    "min_x": 0,
    "max_x": 2,
    "min_y": 0,
    "max_y": 1,
    "min_z": 0,
    "max_z": 0,
}


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "route-discovery.sqlite3")
    engine.ensure_campaign("c", "Route discovery")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="home")
    return engine


def test_public_scene_exposes_only_same_visible_route_maps_and_marks_layout_nonroutable(tmp_path) -> None:
    engine = _engine(tmp_path)
    generated = build_original_world(
        [
            {"id": "home", "name": "Home", "region": "region", "x": 0, "y": 0},
            {"id": "remote", "name": "Remote", "region": "region", "x": 1, "y": 0},
        ],
        seed="route-discovery",
        namespace="route_discovery",
        width=32,
        height=24,
        miles_per_unit=1.0,
        config={"template": "peninsula", "cell_area": 12},
    )
    with engine._write_db() as db:
        promote_spatial_package_db(db, "c", generated["spatial"])

    systems = WorldSystemsKernel(engine)
    systems.save_map("c", "current-map", "Current", scope_id="home", bounds=_BOUNDS)
    systems.save_map(
        "c", "fallback-map", "Fallback", scope_type="regional", scope_id=None,
        bounds=_BOUNDS, metadata={"location_id": "home"},
    )
    systems.save_map(
        "c", "hidden-map", "Hidden", scope_id="home", bounds=_BOUNDS,
        metadata={"visibility": "hidden"},
    )
    systems.save_map("c", "foreign-map", "Foreign", scope_id="remote", bounds=_BOUNDS)
    systems.save_map(
        "c", "conflicting-map", "Conflicting", scope_id="home", bounds=_BOUNDS,
        metadata={"location_id": "remote"},
    )
    systems.save_map(
        "c", "unbound-map", "Unbound", scope_type="regional", scope_id=None,
        bounds=_BOUNDS,
    )

    with engine._db() as db:
        before = list(db.iterdump())
    scene = engine.get_world_context("c", "home")["player_scene"]
    with engine._db() as db:
        assert list(db.iterdump()) == before

    actor_scene = scene["actor_scenes"][0]
    assert actor_scene["actor"] == {
        "kind": "character", "id": "hero", "location": "home"
    }
    assert actor_scene["route_maps"] == [
        {"map_id": "current-map", "bounds": _BOUNDS},
        {"map_id": "fallback-map", "bounds": _BOUNDS},
    ]
    assert {item["map_id"] for item in actor_scene["route_maps"]}.isdisjoint(
        {"hidden-map", "foreign-map", "conflicting-map", "unbound-map"}
    )

    layout = scene["layout"]
    assert layout["available"] is True
    assert layout["map_id"].startswith("local:")
    assert layout["routable"] is False
    assert layout["route_map_id"] is None
    assert layout["coordinates_interchangeable_with_combat"] is False
    assert layout["map_id"] not in {item["map_id"] for item in actor_scene["route_maps"]}

    turn = engine.resolve_turn(
        "c",
        mode="context_only",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
    )
    hot = turn["context_packet"]["context"]["HOT"]
    public_scene = next(item["payload"] for item in hot if item["kind"] == "player_scene")
    assert public_scene["route_maps"] == actor_scene["route_maps"]
    assert public_scene["layout_route_contract"] == {
        "routable": False,
        "route_map_id": None,
        "coordinates_interchangeable_with_combat": False,
    }
