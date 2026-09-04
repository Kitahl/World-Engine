"""Qualification gates for the additive WESPACE-1.0 spatial backend."""

from __future__ import annotations

import copy
import importlib.metadata
import json
import math
import sqlite3
from itertools import pairwise

import pytest

from world_engine.spatial import (
    ELAPSED_DAY_HOURS,
    MAPWRIGHT_VERSION,
    PACE_MILES_PER_ELAPSED_DAY,
    SPATIAL_SCHEMA_STAGE,
    WESPACE_VERSION,
    build_original_world,
    import_canonical_pack,
    install_spatial_schema_db,
    project_spatial_map_db,
    promote_spatial_package_db,
    semantic_digest,
    validate_spatial_package,
)


def _locations() -> list[dict]:
    return [
        {
            "id": "lantern_harbor",
            "name": "Lantern Harbor",
            "description": "A public harbor.",
            "x": 0,
            "y": 1,
            "tags": ["procedural", "public_map"],
            "state": {"population": 900, "visibility": "public_map"},
        },
        {
            "id": "hidden_keep",
            "name": "SECRET CANARY KEEP",
            "description": "Must never cross a discovery projection.",
            "x": 12,
            "y": 6,
            "tags": ["procedural"],
            "state": {"population": 3800, "visibility": "hidden"},
        },
        {
            "id": "reed_market",
            "name": "Reed Market",
            "description": "An inland market.",
            "x": 24,
            "y": -2,
            "tags": ["procedural", "public_map"],
            "state": {"population": 620, "visibility": "public_map"},
        },
    ]


@pytest.fixture(scope="module")
def built() -> dict:
    return build_original_world(
        _locations(),
        seed="v550-fixed-seed",
        namespace="qualification",
        width=48,
        height=32,
        miles_per_unit=2.0,
        config={"template": "peninsula", "cell_area": 12},
    )


def _base_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE campaigns(id TEXT PRIMARY KEY)")
    db.execute(
        """CREATE TABLE locations(
               campaign_id TEXT NOT NULL,id TEXT NOT NULL,name TEXT NOT NULL,
               PRIMARY KEY(campaign_id,id),
               FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE)"""
    )
    db.execute("INSERT INTO campaigns(id) VALUES('campaign')")
    db.executemany(
        "INSERT INTO locations(campaign_id,id,name) VALUES('campaign',?,?)",
        [(row["id"], row["name"]) for row in _locations()],
    )
    db.commit()
    return db


def _redigest(package: dict) -> None:
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )


def test_dependency_contract_and_semantic_digest_are_pinned() -> None:
    assert SPATIAL_SCHEMA_STAGE == 26
    assert WESPACE_VERSION == "WESPACE-1.0"
    assert MAPWRIGHT_VERSION == "0.27.1"
    assert importlib.metadata.version("mapwright") == MAPWRIGHT_VERSION
    assert semantic_digest({"b": 2, "a": [1.0]}) == semantic_digest(
        {"a": [1.0], "b": 2}
    )
    with pytest.raises(ValueError, match="non-finite"):
        semantic_digest({"bad": math.nan})


def test_schema_is_additive_and_installs_inside_caller_transaction() -> None:
    db = _base_db()
    db.execute("PRAGMA user_version=25")
    db.commit()
    db.execute("BEGIN")
    install_spatial_schema_db(db)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 25
    assert {
        "spatial_atlases",
        "spatial_places",
        "spatial_routes",
        "spatial_local_maps",
        "spatial_discoveries",
    } <= {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    db.rollback()
    assert (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='spatial_atlases'"
        ).fetchone()
        is None
    )

    incompatible = _base_db()
    incompatible.execute("CREATE TABLE spatial_atlases(campaign_id TEXT)")
    with pytest.raises((RuntimeError, sqlite3.OperationalError)):
        install_spatial_schema_db(incompatible)


def test_original_adapter_is_deterministic_measured_and_persists_local_geometry(
    built: dict,
) -> None:
    again = build_original_world(
        _locations(),
        seed="v550-fixed-seed",
        namespace="qualification",
        width=48,
        height=32,
        miles_per_unit=2.0,
        config={"template": "peninsula", "cell_area": 12},
    )
    assert built == again
    package = built["spatial"]
    assert validate_spatial_package(package) == package
    assert package["atlas"]["bounds_miles"] == [0.0, 0.0, 96.0, 64.0]
    assert package["atlas"]["provenance"]["mapwright_version"] == "0.27.1"
    assert package["atlas"]["provenance"]["numpy_version"]
    assert len(package["places"]) == len(package["local_maps"]) == 3
    assert package["atlas"]["features"]
    assert all(
        item["settlement"]["schema"].startswith("mapwright/")
        for item in package["local_maps"]
    )
    assert all(
        item["metadata"]["parent_region_units"]
        and item["metadata"]["north_up"] is True
        for item in package["local_maps"]
    )
    assert {row["id"] for row in built["locations"]} == {
        item["location_id"] for item in package["places"]
    }
    assert all(
        row["state"]["spatial"]["coordinate_unit"] == "miles"
        for row in built["locations"]
    )


def test_routes_are_road_cell_polylines_with_elapsed_day_travel_time(
    built: dict,
) -> None:
    package = built["spatial"]
    terrain = package["atlas"]["terrain"]
    scale = package["atlas"]["miles_per_unit"]
    assert len(package["routes"]) == len(_locations()) - 1
    for route, link in zip(package["routes"], built["location_links"]):
        cells = route["metadata"]["road_cells"]
        expected = [
            [
                round(terrain["cells"][cell]["cx"] * scale, 8),
                round(terrain["cells"][cell]["cy"] * scale, 8),
            ]
            for cell in cells
        ]
        assert route["polyline_miles"] == expected
        distance = sum(
            math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(expected)
        )
        assert route["distance_miles"] == pytest.approx(distance, abs=1e-7)
        assert route["travel_hours"] == pytest.approx(
            distance / PACE_MILES_PER_ELAPSED_DAY * ELAPSED_DAY_HOURS,
            abs=1e-7,
        )
        assert link["metadata"]["spatial_route_id"] == route["id"]
        assert link["travel_hours"] == route["travel_hours"]
        if route["crossings"]:
            assert route["road_quality"] != "road"
            assert {item["structure"] for item in route["crossings"]} <= {
                "bridge",
                "ferry",
            }


def test_validator_rejects_nonfinite_forged_geometry_and_silent_crossing(
    built: dict,
) -> None:
    nonfinite = copy.deepcopy(built["spatial"])
    nonfinite["places"][0]["x_miles"] = float("inf")
    with pytest.raises(ValueError, match="non-finite"):
        validate_spatial_package(nonfinite)

    forged = copy.deepcopy(built["spatial"])
    forged["routes"][0]["polyline_miles"][0][0] += 1
    _redigest(forged)
    with pytest.raises(ValueError, match="distance|Road.cells"):
        validate_spatial_package(forged)

    silent = copy.deepcopy(built["spatial"])
    cell_id = silent["routes"][0]["metadata"]["road_cells"][0]
    silent["atlas"]["terrain"]["cells"][cell_id]["is_river"] = True
    silent["routes"][0]["crossings"] = []
    silent["routes"][0]["metadata"]["crossings"] = []
    silent["routes"][0]["road_quality"] = "road"
    _redigest(silent)
    with pytest.raises(ValueError, match="crossings"):
        validate_spatial_package(silent)


def test_validator_rejects_corrupt_terrain_topology_and_missing_local_scale(
    built: dict,
) -> None:
    forged_neighbor = copy.deepcopy(built["spatial"])
    forged_neighbor["atlas"]["terrain"]["cells"][0]["neighbors"][0] = 999_999
    _redigest(forged_neighbor)
    with pytest.raises(ValueError, match="neighbors"):
        validate_spatial_package(forged_neighbor)

    forged_grid = copy.deepcopy(built["spatial"])
    forged_grid["atlas"]["terrain"]["cell_of"][0] = []
    _redigest(forged_grid)
    with pytest.raises(ValueError, match="cell_of"):
        validate_spatial_package(forged_grid)

    if built["spatial"]["atlas"]["terrain"]["rivers"]:
        forged_river = copy.deepcopy(built["spatial"])
        forged_river["atlas"]["terrain"]["rivers"][0]["cells"][0] = 999_999
        _redigest(forged_river)
        with pytest.raises(ValueError, match="rivers"):
            validate_spatial_package(forged_river)

    missing_scale = copy.deepcopy(built["spatial"])
    missing_scale["local_maps"][0]["metadata"].pop("meters_per_unit")
    _redigest(missing_scale)
    with pytest.raises(ValueError, match="meters_per_unit"):
        validate_spatial_package(missing_scale)


def test_validator_rejects_water_places_biome_forgery_road_jumps_and_long_edges(
    built: dict,
) -> None:
    terrain_cells = built["spatial"]["atlas"]["terrain"]["cells"]
    water_cell = next(cell for cell in terrain_cells if cell["is_water"] or cell["is_lake"])
    forged_place = copy.deepcopy(built["spatial"])
    place = forged_place["places"][0]
    place["terrain_cell_id"] = water_cell["id"]
    scale = forged_place["atlas"]["miles_per_unit"]
    place["x_miles"] = water_cell["cx"] * scale
    place["y_miles"] = water_cell["cy"] * scale
    place["biome"] = "ocean"
    _redigest(forged_place)
    with pytest.raises(ValueError, match="land terrain"):
        validate_spatial_package(forged_place)

    forged_biome = copy.deepcopy(built["spatial"])
    forged_biome["places"][0]["biome"] = "made_up"
    _redigest(forged_biome)
    with pytest.raises(ValueError, match="biome"):
        validate_spatial_package(forged_biome)

    jumping = copy.deepcopy(built["spatial"])
    route = jumping["routes"][0]
    road_cells = route["metadata"]["road_cells"]
    assert len(road_cells) >= 2
    start = road_cells[0]
    forbidden = set(terrain_cells[start]["neighbors"]) | {start, road_cells[-1]}
    jump = next(cell["id"] for cell in terrain_cells if cell["id"] not in forbidden)
    forged_cells = [start, jump, road_cells[-1]]
    route["metadata"]["road_cells"] = forged_cells
    route["polyline_miles"] = [
        [terrain_cells[cell_id]["cx"] * scale, terrain_cells[cell_id]["cy"] * scale]
        for cell_id in forged_cells
    ]
    route["distance_miles"] = sum(
        math.hypot(b[0] - a[0], b[1] - a[1])
        for a, b in pairwise(route["polyline_miles"])
    )
    route["travel_hours"] = route["distance_miles"]
    route["crossings"] = []
    route["metadata"]["crossings"] = []
    route["road_quality"] = "road"
    _redigest(jumping)
    with pytest.raises(ValueError, match="continuous terrain-neighbor"):
        validate_spatial_package(jumping)

    too_long = copy.deepcopy(built["spatial"])
    too_long["routes"][0]["travel_hours"] = 721.0
    _redigest(too_long)
    with pytest.raises(ValueError, match="finite and between"):
        validate_spatial_package(too_long)

    misleading = copy.deepcopy(built["spatial"])
    misleading["routes"][0]["road_quality"] = "misleading_nonordinary_label"
    _redigest(misleading)
    with pytest.raises(ValueError, match="derived value"):
        validate_spatial_package(misleading)


def test_promotion_reopen_and_fog_projection_do_not_leak_hidden_places(
    tmp_path,
    built: dict,
) -> None:
    path = tmp_path / "spatial.sqlite3"
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE campaigns(id TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE locations(campaign_id TEXT,id TEXT,name TEXT,PRIMARY KEY(campaign_id,id))"
    )
    db.execute("INSERT INTO campaigns VALUES('campaign')")
    db.executemany(
        "INSERT INTO locations VALUES('campaign',?,?)",
        [(row["id"], row["name"]) for row in _locations()],
    )
    db.commit()
    db.execute("BEGIN")
    result = promote_spatial_package_db(db, "campaign", built["spatial"])
    assert result["counts"] == {"places": 3, "routes": 2, "local_maps": 3}
    db.commit()
    db.close()

    reopened = sqlite3.connect(path)
    one = project_spatial_map_db(
        reopened, "campaign", {"lantern_harbor"}, "lantern_harbor"
    )
    encoded = json.dumps(one)
    assert one["available"] is True
    assert [row["id"] for row in one["locations"]] == ["lantern_harbor"]
    assert one["routes"] == []
    assert one["regional_svg"].startswith("<svg")
    assert one["local_svg"].startswith("<svg")
    assert one["regional_metadata"]["unit"] == "miles"
    assert one["regional_metadata"]["miles_per_unit"] == built["spatial"]["atlas"]["miles_per_unit"]
    assert "mapwright 0.27.1" in one["regional_metadata"]["provenance"]
    assert one["local_metadata"]["meters_per_unit"] == 10.0
    assert one["local_metadata"]["width_m"] > 0
    assert "SECRET CANARY KEEP" not in encoded
    assert "hidden_keep" not in encoded

    unknown_current = project_spatial_map_db(
        reopened, "campaign", {"lantern_harbor"}, "hidden_keep"
    )
    assert unknown_current["current_location_id"] is None
    assert "hidden_keep" not in json.dumps(unknown_current)

    discovered = project_spatial_map_db(
        reopened, "campaign", {"lantern_harbor", "hidden_keep"}, "hidden_keep"
    )
    assert {row["id"] for row in discovered["locations"]} == {
        "lantern_harbor",
        "hidden_keep",
    }
    assert all(
        route["from_id"] in {"lantern_harbor", "hidden_keep"}
        and route["to_id"] in {"lantern_harbor", "hidden_keep"}
        for route in discovered["routes"]
    )
    assert reopened.execute("PRAGMA foreign_key_check").fetchall() == []


def test_promotion_obeys_caller_rollback_and_rejects_bad_cell_bounds(
    built: dict,
) -> None:
    db = _base_db()
    promote_spatial_package_db(db, "campaign", built["spatial"])
    db.commit()
    original = db.execute(
        "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='campaign'"
    ).fetchone()[0]

    replacement = copy.deepcopy(built["spatial"])
    replacement["atlas"]["name"] = "Rolled Back Atlas"
    _redigest(replacement)
    db.execute("BEGIN")
    promote_spatial_package_db(db, "campaign", replacement)
    assert (
        db.execute(
            "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='campaign'"
        ).fetchone()[0]
        == replacement["digest"]
    )
    db.rollback()
    assert (
        db.execute(
            "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='campaign'"
        ).fetchone()[0]
        == original
    )

    invalid = copy.deepcopy(built["spatial"])
    invalid["routes"][0]["metadata"]["road_cells"][0] = 10**9
    _redigest(invalid)
    with pytest.raises(ValueError, match="road_cells"):
        promote_spatial_package_db(db, "campaign", invalid)
    assert (
        db.execute(
            "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='campaign'"
        ).fetchone()[0]
        == original
    )


def test_projection_without_atlas_is_an_explicit_safe_empty_result() -> None:
    db = _base_db()
    install_spatial_schema_db(db)
    result = project_spatial_map_db(db, "campaign", set(), None)
    assert result == {
        "contract": WESPACE_VERSION,
        "available": False,
        "locations": [],
        "routes": [],
        "current_location_id": None,
        "regional_svg": None,
        "local_svg": None,
    }
    with pytest.raises(TypeError, match="collection"):
        project_spatial_map_db(db, "campaign", "lantern_harbor", None)


def test_canonical_import_requires_complete_provenance_and_exact_trust(
    built: dict,
) -> None:
    canonical = copy.deepcopy(built["spatial"])
    canonical["mode"] = "canonical"
    provenance = canonical["atlas"]["provenance"]
    provenance.update(
        {
            "source_name": "Licensed test fixture",
            "source_uri": "https://example.invalid/licensed-fixture",
            "license": "Fixture-only",
            "content_sha256": "a" * 64,
            "coordinate_reference": "local Cartesian miles",
        }
    )
    _redigest(canonical)
    trust = semantic_digest(
        {key: value for key, value in canonical.items() if key != "digest"}
    )
    assert import_canonical_pack(canonical, trusted_sha256=trust) == canonical
    with pytest.raises(ValueError, match="not trusted"):
        import_canonical_pack(canonical, trusted_sha256="b" * 64)
    incomplete = copy.deepcopy(canonical)
    del incomplete["atlas"]["provenance"]["license"]
    _redigest(incomplete)
    with pytest.raises(ValueError, match="provenance is incomplete"):
        import_canonical_pack(incomplete, trusted_sha256=incomplete["digest"])
