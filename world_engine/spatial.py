"""Authoritative multi-scale geography for World Engine 5.5.

``WESPACE-1.0`` is deliberately additive.  Legacy ``locations.x/y`` remain a
public projection, while this module owns measured regional terrain, road
geometry, local settlement layouts, discovery filtering, and reproducibility
provenance.  The generator is an adapter over mapwright's public API; no donor
source code or setting-specific artwork/data is copied into World Engine.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import re
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timezone
from itertools import pairwise
from typing import Any

WESPACE_VERSION = "WESPACE-1.0"
SPATIAL_SCHEMA_STAGE = 26
MAPWRIGHT_VERSION = "0.27.1"
PACE_MILES_PER_ELAPSED_DAY = 24.0
ELAPSED_DAY_HOURS = 24.0
LOCAL_METERS_PER_UNIT = 10.0
MAX_ROUTE_TRAVEL_HOURS = 30.0 * ELAPSED_DAY_HOURS

MAX_PLACES = 512
MAX_ROUTES = 4096
MAX_ROUTE_POINTS = 8192
MAX_JSON_BYTES = 32 * 1024 * 1024
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


SPATIAL_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS spatial_atlases (
    campaign_id TEXT NOT NULL,
    atlas_id TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('original','canonical')),
    name TEXT NOT NULL,
    width_units INTEGER NOT NULL CHECK(width_units BETWEEN 1 AND 4096),
    height_units INTEGER NOT NULL CHECK(height_units BETWEEN 1 AND 4096),
    miles_per_unit REAL NOT NULL CHECK(miles_per_unit > 0),
    bounds_json TEXT NOT NULL,
    terrain_json TEXT NOT NULL,
    features_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    semantic_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,atlas_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS spatial_local_maps (
    campaign_id TEXT NOT NULL,
    map_id TEXT NOT NULL,
    atlas_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    width_units INTEGER NOT NULL CHECK(width_units BETWEEN 1 AND 4096),
    height_units INTEGER NOT NULL CHECK(height_units BETWEEN 1 AND 4096),
    settlement_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,map_id),
    UNIQUE(campaign_id,atlas_id,location_id),
    FOREIGN KEY(campaign_id,atlas_id)
        REFERENCES spatial_atlases(campaign_id,atlas_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS spatial_places (
    campaign_id TEXT NOT NULL,
    atlas_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    x_miles REAL NOT NULL,
    y_miles REAL NOT NULL,
    terrain_cell_id INTEGER NOT NULL,
    biome TEXT NOT NULL,
    local_map_id TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,atlas_id,location_id),
    FOREIGN KEY(campaign_id,atlas_id)
        REFERENCES spatial_atlases(campaign_id,atlas_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,local_map_id)
        REFERENCES spatial_local_maps(campaign_id,map_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS spatial_routes (
    campaign_id TEXT NOT NULL,
    atlas_id TEXT NOT NULL,
    route_id TEXT NOT NULL,
    from_location_id TEXT NOT NULL,
    to_location_id TEXT NOT NULL,
    distance_miles REAL NOT NULL CHECK(distance_miles >= 0),
    travel_hours REAL NOT NULL CHECK(travel_hours >= 0),
    road_quality TEXT NOT NULL,
    bidirectional INTEGER NOT NULL CHECK(bidirectional IN (0,1)),
    polyline_json TEXT NOT NULL,
    crossings_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,atlas_id,route_id),
    FOREIGN KEY(campaign_id,atlas_id)
        REFERENCES spatial_atlases(campaign_id,atlas_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,from_location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,to_location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_spatial_routes_endpoints
    ON spatial_routes(campaign_id,from_location_id,to_location_id);

CREATE TABLE IF NOT EXISTS spatial_discoveries (
    campaign_id TEXT NOT NULL,
    viewer_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY(campaign_id,viewer_id,location_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id)
        REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);
"""

_REQUIRED_SCHEMA_COLUMNS = {
    "spatial_atlases": {
        "campaign_id",
        "atlas_id",
        "terrain_json",
        "features_json",
        "provenance_json",
        "semantic_digest",
    },
    "spatial_places": {
        "campaign_id",
        "atlas_id",
        "location_id",
        "x_miles",
        "y_miles",
        "terrain_cell_id",
        "local_map_id",
    },
    "spatial_routes": {
        "campaign_id",
        "atlas_id",
        "route_id",
        "from_location_id",
        "to_location_id",
        "polyline_json",
        "crossings_json",
        "travel_hours",
    },
    "spatial_local_maps": {
        "campaign_id",
        "map_id",
        "atlas_id",
        "location_id",
        "settlement_json",
    },
    "spatial_discoveries": {
        "campaign_id",
        "viewer_id",
        "location_id",
        "discovered_at",
    },
}


def install_spatial_schema_db(db: sqlite3.Connection) -> None:
    """Install WESPACE tables in the caller's transaction without committing."""

    statement = ""
    for char in SPATIAL_SCHEMA:
        statement += char
        if char == ";" and sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ""
    if statement.strip():
        if not sqlite3.complete_statement(statement):
            raise sqlite3.OperationalError("incomplete spatial schema statement")
        db.execute(statement)
    for table, required in _REQUIRED_SCHEMA_COLUMNS.items():
        actual = {
            str(row[1]) for row in db.execute(f"PRAGMA table_info({table})").fetchall()
        }
        missing = sorted(required - actual)
        if missing:
            raise RuntimeError(
                f"incompatible {table} schema; missing columns: {missing}"
            )


def _jsonable(value: Any, path: str = "payload") -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} must not contain non-finite numbers")
        return value
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{path} object keys must be strings")
            result[key] = _jsonable(item, f"{path}.{key}")
        return result
    if isinstance(value, (list, tuple)):
        return [_jsonable(item, f"{path}[{index}]") for index, item in enumerate(value)]
    raise ValueError(f"{path} contains unsupported value {type(value).__name__}")


def _canonical_json(value: Any) -> str:
    text = json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    if len(text.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError("spatial payload exceeds the 32 MiB safety bound")
    return text


def semantic_digest(value: Any) -> str:
    """Stable SHA-256 over canonical JSON (including exact finite floats)."""

    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _package_digest(package: Mapping[str, Any]) -> str:
    return semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )


def _identifier(value: Any, path: str) -> str:
    result = str(value or "").strip()
    if not _ID_RE.fullmatch(result):
        raise ValueError(f"{path} must be a 1-100 character canonical identifier")
    return result


def _finite(value: Any, path: str, *, low: float, high: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path} must be numeric") from exc
    if not math.isfinite(result) or result < low or result > high:
        raise ValueError(f"{path} must be finite and between {low} and {high}")
    return result


def _bounded_int(value: Any, path: str, *, low: int, high: int) -> int:
    result = _finite(value, path, low=low, high=high)
    if result != int(result):
        raise ValueError(f"{path} must be an integer")
    return int(result)


def _mapwright() -> tuple[Any, str]:
    try:
        import mapwright  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "WESPACE_DEPENDENCY_MISSING: install mapwright==0.27.1"
        ) from exc
    try:
        installed = importlib.metadata.version("mapwright")
    except importlib.metadata.PackageNotFoundError as exc:
        raise RuntimeError(
            "WESPACE_DEPENDENCY_MISSING: mapwright metadata missing"
        ) from exc
    if installed != MAPWRIGHT_VERSION:
        raise RuntimeError(
            f"WESPACE_DEPENDENCY_VERSION: expected mapwright=={MAPWRIGHT_VERSION}, got {installed}"
        )
    return mapwright, str(np.__version__)


def _seed_int(seed: str | int, namespace: str, suffix: str = "") -> int:
    material = f"{seed!s}\0{namespace}\0{suffix}".encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:8], "big")


def _normalise_sites(
    locations: Sequence[Mapping[str, Any]], terrain: Any
) -> list[tuple[Any, Any]]:
    land = [cell for cell in terrain.cells if not cell.is_water and not cell.is_lake]
    if len(land) < len(locations):
        raise ValueError(
            "generated terrain does not contain enough distinct land cells"
        )
    xs = [
        _finite(row.get("x", index), f"locations[{index}].x", low=-1e9, high=1e9)
        for index, row in enumerate(locations)
    ]
    ys = [
        _finite(row.get("y", 0), f"locations[{index}].y", low=-1e9, high=1e9)
        for index, row in enumerate(locations)
    ]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    used: set[int] = set()
    assigned: list[tuple[Any, Any]] = []
    for index, row in enumerate(locations):
        xn = (
            (xs[index] - min_x) / (max_x - min_x)
            if max_x > min_x
            else (index + 1) / (len(locations) + 1)
        )
        yn = (ys[index] - min_y) / (max_y - min_y) if max_y > min_y else 0.5
        tx = terrain.width * (0.1 + 0.8 * xn)
        ty = terrain.height * (0.1 + 0.8 * yn)
        available = [cell for cell in land if cell.id not in used]
        cell = min(
            available,
            key=lambda item: (
                (item.cx - tx) ** 2 + (item.cy - ty) ** 2,
                semantic_digest(str(row.get("id", index)) + ":" + str(item.id)),
            ),
        )
        used.add(cell.id)
        assigned.append((row, cell))
    return assigned


def _route_crossings(cells: Sequence[Any]) -> list[dict[str, Any]]:
    tagged: list[tuple[int, str, str]] = []
    for index, cell in enumerate(cells):
        if cell.is_water:
            tagged.append((index, "open_water", "ferry"))
        elif cell.is_lake:
            tagged.append((index, "lake", "ferry"))
        elif cell.is_river:
            tagged.append((index, "river", "bridge"))
    groups: list[dict[str, Any]] = []
    for index, kind, structure in tagged:
        if (
            groups
            and groups[-1]["kind"] == kind
            and index == groups[-1]["end_index"] + 1
        ):
            groups[-1]["end_index"] = index
        else:
            groups.append(
                {
                    "kind": kind,
                    "structure": structure,
                    "start_index": index,
                    "end_index": index,
                }
            )
    return groups


def build_original_world(
    locations: Sequence[Mapping[str, Any]],
    *,
    seed: str | int,
    namespace: str = "bootstrap",
    width: int = 96,
    height: int = 64,
    miles_per_unit: float = 5.0,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate measured regional/local geometry around existing locations."""

    mw, numpy_version = _mapwright()
    from mapwright.settlement import world_terrain_field
    namespace = _identifier(namespace, "namespace")
    if not isinstance(locations, Sequence) or isinstance(locations, (str, bytes)):
        raise TypeError("locations must be a sequence")
    if not 1 <= len(locations) <= MAX_PLACES:
        raise ValueError(f"locations must contain 1..{MAX_PLACES} rows")
    width = _bounded_int(width, "width", low=32, high=512)
    height = _bounded_int(height, "height", low=24, high=512)
    miles_per_unit = _finite(miles_per_unit, "miles_per_unit", low=0.01, high=1000)
    ids = [
        _identifier(row.get("id"), f"locations[{index}].id")
        for index, row in enumerate(locations)
    ]
    if len(set(ids)) != len(ids):
        raise ValueError("location IDs must be unique")

    options = dict(config or {})
    allowed = {
        "sea_level",
        "continents",
        "continent_spread",
        "edge_falloff",
        "mountain_density",
        "roughness",
        "land_age",
        "temperature",
        "moisture",
        "river_density",
        "lake_density",
        "polar_cold",
        "cell_area",
        "relax_iterations",
        "template",
    }
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise ValueError(f"unsupported spatial config keys: {unknown}")
    template = str(options.pop("template", "continents"))
    if template and template not in mw.TERRAIN_TEMPLATES:
        raise ValueError(f"unknown mapwright terrain template: {template}")
    cell_area = _finite(options.pop("cell_area", 12.0), "cell_area", low=2, high=200)
    if width * height / cell_area > 100_000:
        raise ValueError(
            "spatial terrain request exceeds the 100,000-cell safety bound"
        )
    relax_iterations = _bounded_int(
        options.pop("relax_iterations", 2), "relax_iterations", low=0, high=5
    )
    world_config = mw.WorldMapConfig(**options)
    terrain = mw.RegionalTerrainGenerator(
        mw.SeededRNG(_seed_int(seed, namespace, "terrain"))
    ).generate(
        width,
        height,
        world_config,
        cell_area=cell_area,
        relax_iterations=relax_iterations,
        template=template,
    )
    assigned = _normalise_sites(locations, terrain)
    atlas_id = _identifier(f"atlas:{namespace}", "atlas.id")
    local_maps: list[dict[str, Any]] = []
    places: list[dict[str, Any]] = []
    updated_locations: list[dict[str, Any]] = []
    cell_to_location: dict[int, str] = {}
    for index, (source, cell) in enumerate(assigned):
        location_id = ids[index]
        cell_to_location[cell.id] = location_id
        population = 200
        state_source = source.get("state")
        if isinstance(state_source, Mapping):
            population = int(
                _finite(
                    state_source.get("population", 200),
                    f"locations[{index}].state.population",
                    low=20,
                    high=200_000,
                )
            )
        coastal = bool(
            cell.is_water
            or cell.is_lake
            or any(
                terrain.cells[n].is_water or terrain.cells[n].is_lake
                for n in cell.neighbors
            )
        )
        settlement_config = mw.SettlementConfig(
            population=population,
            irregularity=0.62,
            lot_size=10.0,
            wealth=0.45,
            era=0.3,
            layout="organic",
            purpose="port" if coastal else "general",
            walled=population >= 3500,
            coastal=coastal,
        )
        region_span = 8.0
        region_x = min(max(float(cell.cx) - region_span / 2.0, 0.0), max(0.0, width - region_span))
        region_y = min(max(float(cell.cy) - region_span / 2.0, 0.0), max(0.0, height - region_span))
        region_width = min(region_span, float(width))
        region_height = min(region_span, float(height))
        town = mw.SettlementGenerator(
            mw.SeededRNG(_seed_int(seed, namespace, f"settlement:{location_id}"))
        ).generate(
            80,
            60,
            settlement_config,
            terrain=world_terrain_field(
                terrain,
                (region_x, region_y, region_width, region_height),
            ),
        )
        town.name = str(source.get("name") or location_id)[:200]
        map_id = _identifier(f"local:{location_id}", f"local_maps[{index}].id")
        local_maps.append(
            {
                "id": map_id,
                "location_id": location_id,
                "width_units": int(town.width),
                "height_units": int(town.height),
                "settlement": town.to_dict(),
                "metadata": {
                    "scale_kind": "local_layout_units",
                    "meters_per_unit": LOCAL_METERS_PER_UNIT,
                    "parent_region_units": [
                        region_x,
                        region_y,
                        region_width,
                        region_height,
                    ],
                    "north_up": True,
                    "coastal": coastal,
                    "population_basis": population,
                },
            }
        )
        x_miles = round(float(cell.cx) * miles_per_unit, 8)
        y_miles = round(float(cell.cy) * miles_per_unit, 8)
        places.append(
            {
                "location_id": location_id,
                "name": str(source.get("name") or location_id)[:200],
                "description": str(
                    source.get("description")
                    or f"{source.get('name') or location_id} settlement."
                )[:2000],
                "region": str(
                    source.get("region")
                    or f"{cell.biome.name.lower()} region"
                )[:200],
                "x_miles": x_miles,
                "y_miles": y_miles,
                "terrain_cell_id": int(cell.id),
                "biome": cell.biome.name.lower(),
                "local_map_id": map_id,
                "metadata": {"mapwright_cell": int(cell.id)},
            }
        )
        updated = _jsonable(dict(source), f"locations[{index}]")
        updated["x"], updated["y"] = x_miles, y_miles
        tags = list(updated.get("tags") or [])
        for tag in ("spatial", cell.biome.name.lower()):
            if tag not in tags:
                tags.append(tag)
        updated["tags"] = tags
        state = dict(updated.get("state") or {})
        state["spatial"] = {
            "contract": WESPACE_VERSION,
            "atlas_id": atlas_id,
            "terrain_cell_id": int(cell.id),
            "coordinate_unit": "miles",
        }
        updated["state"] = state
        updated_locations.append(updated)

    roads = mw.RegionalRoadGenerator().generate(
        terrain, [(float(cell.cx), float(cell.cy)) for _, cell in assigned]
    )
    routes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for index, road in enumerate(roads):
        if len(road.cells) < 2:
            continue
        from_id = cell_to_location.get(int(road.cells[0]))
        to_id = cell_to_location.get(int(road.cells[-1]))
        if not from_id or not to_id or from_id == to_id:
            raise ValueError(
                "mapwright returned a road without two settlement endpoints"
            )
        road_cells = [terrain.cells[int(cell_id)] for cell_id in road.cells]
        polyline = [
            [
                round(float(cell.cx) * miles_per_unit, 8),
                round(float(cell.cy) * miles_per_unit, 8),
            ]
            for cell in road_cells
        ]
        distance = sum(
            math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(polyline)
        )
        distance = round(distance, 8)
        travel_hours = round(
            distance / PACE_MILES_PER_ELAPSED_DAY * ELAPSED_DAY_HOURS, 8
        )
        crossings = _route_crossings(road_cells)
        structures = {item["structure"] for item in crossings}
        if "ferry" in structures:
            road_quality = "road_with_ferry"
        elif "bridge" in structures:
            road_quality = "road_with_bridge"
        else:
            road_quality = "road"
        route_id = _identifier(f"route:{namespace}:{index}", f"routes[{index}].id")
        metadata = {
            "road_cells": [int(cell_id) for cell_id in road.cells],
            "crossings": crossings,
            "transport_mode": "mixed" if crossings else "road",
            "pace_miles_per_elapsed_day": PACE_MILES_PER_ELAPSED_DAY,
            "elapsed_day_hours": ELAPSED_DAY_HOURS,
            "travel_time_formula": "distance_miles / 24 miles_per_day * 24 elapsed_hours",
        }
        routes.append(
            {
                "id": route_id,
                "from_id": from_id,
                "to_id": to_id,
                "polyline_miles": polyline,
                "distance_miles": distance,
                "travel_hours": travel_hours,
                "road_quality": road_quality,
                "bidirectional": True,
                "crossings": crossings,
                "metadata": metadata,
            }
        )
        links.append(
            {
                "from_id": from_id,
                "to_id": to_id,
                "travel_hours": travel_hours,
                "road_quality": road_quality,
                "bidirectional": True,
                "metadata": {
                    "spatial_contract": WESPACE_VERSION,
                    "spatial_route_id": route_id,
                    "distance_miles": distance,
                    "crossings": crossings,
                    "transport_mode": metadata["transport_mode"],
                    "pace_miles_per_elapsed_day": PACE_MILES_PER_ELAPSED_DAY,
                    "elapsed_day_hours": ELAPSED_DAY_HOURS,
                },
            }
        )

    features = mw.FeatureGenerator(
        mw.SeededRNG(_seed_int(seed, namespace, "features"))
    ).generate(terrain)
    provenance = {
        "generator": "mapwright",
        "mapwright_version": MAPWRIGHT_VERSION,
        "numpy_version": numpy_version,
        "adapter": WESPACE_VERSION,
        "seed_sha256": hashlib.sha256(str(seed).encode("utf-8")).hexdigest(),
        "algorithm": [
            "RegionalTerrainGenerator",
            "RegionalRoadGenerator",
            "SettlementGenerator",
            "FeatureGenerator",
        ],
        "settings": {
            "width": width,
            "height": height,
            "miles_per_unit": miles_per_unit,
            "cell_area": cell_area,
            "relax_iterations": relax_iterations,
            "template": template,
            "world_config": world_config.to_dict(),
        },
        "license_boundary": "mapwright runtime API; no setting art or data bundled",
    }
    package: dict[str, Any] = {
        "contract": WESPACE_VERSION,
        "mode": "original",
        "atlas": {
            "id": atlas_id,
            "name": f"{namespace} regional atlas",
            "width_units": width,
            "height_units": height,
            "miles_per_unit": miles_per_unit,
            "bounds_miles": [0.0, 0.0, width * miles_per_unit, height * miles_per_unit],
            "terrain": terrain.to_dict(),
            "features": [feature.to_dict() for feature in features],
            "provenance": provenance,
        },
        "places": places,
        "routes": routes,
        "local_maps": local_maps,
    }
    package["digest"] = _package_digest(package)
    normalized = validate_spatial_package(package)
    return {
        "contract": WESPACE_VERSION,
        "mode": "original",
        "locations": updated_locations,
        "location_links": links,
        "spatial": normalized,
    }


def validate_spatial_package(package: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and return an isolated JSON-safe WESPACE package."""

    mw, _ = _mapwright()
    if not isinstance(package, Mapping):
        raise TypeError("spatial package must be an object")
    value = _jsonable(package, "spatial")
    if value.get("contract") != WESPACE_VERSION:
        raise ValueError(f"spatial.contract must be {WESPACE_VERSION}")
    if value.get("mode") not in {"original", "canonical"}:
        raise ValueError("spatial.mode must be original or canonical")
    supplied_digest = str(value.get("digest") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", supplied_digest):
        raise ValueError("spatial.digest must be a lowercase SHA-256")
    if supplied_digest != _package_digest(value):
        raise ValueError("spatial.digest does not match the package")
    atlas = value.get("atlas")
    if not isinstance(atlas, Mapping):
        raise TypeError("spatial.atlas must be an object")
    _identifier(atlas.get("id"), "spatial.atlas.id")
    width = _bounded_int(
        atlas.get("width_units"), "atlas.width_units", low=1, high=4096
    )
    height = _bounded_int(
        atlas.get("height_units"), "atlas.height_units", low=1, high=4096
    )
    scale = _finite(
        atlas.get("miles_per_unit"), "atlas.miles_per_unit", low=0.01, high=1000
    )
    bounds = atlas.get("bounds_miles")
    if not isinstance(bounds, list) or len(bounds) != 4:
        raise ValueError("atlas.bounds_miles must contain four numbers")
    checked_bounds = [
        _finite(item, f"atlas.bounds_miles[{index}]", low=-1e9, high=1e9)
        for index, item in enumerate(bounds)
    ]
    expected_bounds = [0.0, 0.0, width * scale, height * scale]
    if any(abs(a - b) > 1e-7 for a, b in zip(checked_bounds, expected_bounds)):
        raise ValueError("atlas bounds do not match width, height, and miles_per_unit")
    provenance = atlas.get("provenance")
    if not isinstance(provenance, Mapping):
        raise TypeError("atlas.provenance must be an object")
    if provenance.get("mapwright_version") != MAPWRIGHT_VERSION:
        raise ValueError(f"atlas provenance must pin mapwright {MAPWRIGHT_VERSION}")
    if not str(provenance.get("numpy_version") or ""):
        raise ValueError("atlas provenance must declare the NumPy version")
    terrain_data = atlas.get("terrain")
    if not isinstance(terrain_data, Mapping):
        raise TypeError("atlas.terrain must be persisted mapwright terrain JSON")
    raw_cells = terrain_data.get("cells")
    if not isinstance(raw_cells, list) or not 1 <= len(raw_cells) <= 100_000:
        raise ValueError("persisted terrain cell count is outside safe bounds")
    cell_count = len(raw_cells)
    neighbor_sets: list[set[int]] = []
    for cell_index, raw_cell in enumerate(raw_cells):
        if not isinstance(raw_cell, Mapping):
            raise TypeError(f"terrain.cells[{cell_index}] must be an object")
        if _bounded_int(
            raw_cell.get("id"),
            f"terrain.cells[{cell_index}].id",
            low=0,
            high=cell_count - 1,
        ) != cell_index:
            raise ValueError("persisted terrain cell IDs must be contiguous list indices")
        neighbors = raw_cell.get("neighbors")
        if not isinstance(neighbors, list):
            raise TypeError(f"terrain.cells[{cell_index}].neighbors must be a list")
        checked_neighbors = {
            _bounded_int(
                reference,
                f"terrain.cells[{cell_index}].neighbors[]",
                low=0,
                high=cell_count - 1,
            )
            for reference in neighbors
        }
        if len(checked_neighbors) != len(neighbors) or cell_index in checked_neighbors:
            raise ValueError("terrain neighbors must be unique and may not reference self")
        neighbor_sets.append(checked_neighbors)
        downhill = _bounded_int(
            raw_cell.get("downhill", -1),
            f"terrain.cells[{cell_index}].downhill",
            low=-1,
            high=cell_count - 1,
        )
        if downhill == cell_index:
            raise ValueError("terrain downhill may not reference its own cell")
    for cell_index, neighbors in enumerate(neighbor_sets):
        if any(cell_index not in neighbor_sets[neighbor] for neighbor in neighbors):
            raise ValueError("terrain neighbor references must be reciprocal")
    cell_of = terrain_data.get("cell_of")
    if not isinstance(cell_of, list) or len(cell_of) != height:
        raise ValueError("terrain.cell_of must contain exactly height rows")
    for row_index, row in enumerate(cell_of):
        if not isinstance(row, list) or len(row) != width:
            raise ValueError("each terrain.cell_of row must contain exactly width cells")
        for column_index, reference in enumerate(row):
            _bounded_int(
                reference,
                f"terrain.cell_of[{row_index}][{column_index}]",
                low=0,
                high=cell_count - 1,
            )
    raw_rivers = terrain_data.get("rivers")
    if not isinstance(raw_rivers, list) or len(raw_rivers) > cell_count:
        raise ValueError("terrain.rivers must be a safely bounded list")
    for river_index, river in enumerate(raw_rivers):
        if not isinstance(river, Mapping):
            raise TypeError(f"terrain.rivers[{river_index}] must be an object")
        river_cells = river.get("cells")
        if not isinstance(river_cells, list) or not 2 <= len(river_cells) <= cell_count:
            raise ValueError("each terrain river must contain 2..cell_count references")
        for reference in river_cells:
            _bounded_int(
                reference,
                f"terrain.rivers[{river_index}].cells[]",
                low=0,
                high=cell_count - 1,
            )
        _finite(
            river.get("width"),
            f"terrain.rivers[{river_index}].width",
            low=0.01,
            high=1e6,
        )
    raw_features = atlas.get("features")
    if not isinstance(raw_features, list) or len(raw_features) > 2048:
        raise ValueError("atlas.features must be a safely bounded list")
    feature_ids: set[int] = set()
    for feature_index, raw_feature in enumerate(raw_features):
        if not isinstance(raw_feature, Mapping):
            raise TypeError(f"atlas.features[{feature_index}] must be an object")
        feature = mw.Feature.from_dict(dict(raw_feature))
        if feature.id in feature_ids:
            raise ValueError("atlas feature IDs must be unique")
        feature_ids.add(feature.id)
        if feature.kind not in {"ocean", "lake", "island", "range", "forest"}:
            raise ValueError("atlas feature kind is unsupported")
        if not 1 <= len(feature.name.strip()) <= 200:
            raise ValueError("atlas feature name must contain 1..200 characters")
        if not feature.cells or len(feature.cells) > cell_count:
            raise ValueError("atlas feature cells are outside safe bounds")
        if any(cell_id < 0 or cell_id >= cell_count for cell_id in feature.cells):
            raise ValueError("atlas feature references an unknown terrain cell")
        _finite(feature.centroid[0], "atlas feature centroid x", low=0, high=width)
        _finite(feature.centroid[1], "atlas feature centroid y", low=0, high=height)
        _finite(feature.area, "atlas feature area", low=0.01, high=cell_count)
    terrain = mw.TerrainResult.from_dict(dict(terrain_data))
    if terrain.width != width or terrain.height != height:
        raise ValueError("persisted terrain dimensions do not match the atlas")
    for cell_index, cell in enumerate(terrain.cells):
        if cell.id != cell_index:
            raise ValueError(
                "persisted terrain cell IDs must be contiguous list indices"
            )
        _finite(cell.cx, f"terrain.cells[{cell.id}].cx", low=0, high=width)
        _finite(cell.cy, f"terrain.cells[{cell.id}].cy", low=0, high=height)

    places = value.get("places")
    routes = value.get("routes")
    local_maps = value.get("local_maps")
    if not isinstance(places, list) or not 1 <= len(places) <= MAX_PLACES:
        raise ValueError(f"spatial.places must contain 1..{MAX_PLACES} rows")
    if not isinstance(routes, list) or len(routes) > MAX_ROUTES:
        raise ValueError(f"spatial.routes may contain at most {MAX_ROUTES} rows")
    if not isinstance(local_maps, list) or len(local_maps) != len(places):
        raise ValueError("spatial.local_maps must contain exactly one map per place")
    place_ids: set[str] = set()
    place_cells: dict[str, int] = {}
    place_names: dict[str, str] = {}
    local_ids_by_location: dict[str, str] = {}
    for index, place in enumerate(places):
        if not isinstance(place, Mapping):
            raise TypeError(f"places[{index}] must be an object")
        location_id = _identifier(
            place.get("location_id"), f"places[{index}].location_id"
        )
        if location_id in place_ids:
            raise ValueError("spatial place location IDs must be unique")
        place_ids.add(location_id)
        name = str(place.get("name") or "").strip()
        description = str(place.get("description") or "").strip()
        region = str(place.get("region") or "").strip()
        if not 1 <= len(name) <= 200:
            raise ValueError("spatial place name must contain 1..200 characters")
        if not 1 <= len(description) <= 2000:
            raise ValueError(
                "spatial place description must contain 1..2000 characters"
            )
        if not 1 <= len(region) <= 200:
            raise ValueError("spatial place region must contain 1..200 characters")
        place_names[location_id] = name
        x = _finite(
            place.get("x_miles"),
            f"places[{index}].x_miles",
            low=0,
            high=expected_bounds[2],
        )
        y = _finite(
            place.get("y_miles"),
            f"places[{index}].y_miles",
            low=0,
            high=expected_bounds[3],
        )
        cell_id = _bounded_int(
            place.get("terrain_cell_id"),
            f"places[{index}].terrain_cell_id",
            low=0,
            high=len(terrain.cells) - 1,
        )
        cell = terrain.cells[cell_id]
        if cell.is_water or cell.is_lake:
            raise ValueError("spatial places must be anchored to land terrain cells")
        biome = str(place.get("biome") or "").strip().lower()
        if not biome or len(biome) > 80:
            raise ValueError("spatial place biome must be a 1..80 character string")
        if biome != cell.biome.name.lower():
            raise ValueError("spatial place biome does not match its terrain cell")
        if abs(x - cell.cx * scale) > 1e-6 or abs(y - cell.cy * scale) > 1e-6:
            raise ValueError(
                f"places[{index}] coordinates do not match its terrain cell"
            )
        place_cells[location_id] = cell_id
        local_ids_by_location[location_id] = _identifier(
            place.get("local_map_id"), f"places[{index}].local_map_id"
        )
    seen_maps: set[str] = set()
    for index, local_map in enumerate(local_maps):
        if not isinstance(local_map, Mapping):
            raise TypeError(f"local_maps[{index}] must be an object")
        map_id = _identifier(local_map.get("id"), f"local_maps[{index}].id")
        location_id = _identifier(
            local_map.get("location_id"), f"local_maps[{index}].location_id"
        )
        if map_id in seen_maps or location_id not in place_ids:
            raise ValueError(
                "local map IDs must be unique and refer to a spatial place"
            )
        if local_ids_by_location[location_id] != map_id:
            raise ValueError("place.local_map_id does not match its local map")
        seen_maps.add(map_id)
        settlement_data = local_map.get("settlement")
        if not isinstance(settlement_data, Mapping):
            raise TypeError(
                f"local_maps[{index}].settlement must be persisted geometry"
            )
        settlement = mw.Settlement.from_dict(dict(settlement_data))
        if settlement.width != int(
            local_map.get("width_units", -1)
        ) or settlement.height != int(local_map.get("height_units", -1)):
            raise ValueError(
                "local map dimensions do not match persisted settlement geometry"
            )
        if settlement.name != place_names[location_id]:
            raise ValueError(
                "local settlement name must match its authoritative spatial place"
            )
        local_metadata = local_map.get("metadata")
        if not isinstance(local_metadata, Mapping):
            raise TypeError(f"local_maps[{index}].metadata must be an object")
        meters_per_unit = _finite(
            local_metadata.get("meters_per_unit"),
            f"local_maps[{index}].metadata.meters_per_unit",
            low=0.01,
            high=10_000,
        )
        if local_metadata.get("scale_kind") != "local_layout_units":
            raise ValueError("local map scale_kind must be local_layout_units")
        if not math.isclose(
            meters_per_unit, LOCAL_METERS_PER_UNIT, rel_tol=0.0, abs_tol=1e-9
        ):
            raise ValueError(
                f"local map meters_per_unit must be {LOCAL_METERS_PER_UNIT:g}"
            )
    seen_routes: set[str] = set()
    for index, route in enumerate(routes):
        if not isinstance(route, Mapping):
            raise TypeError(f"routes[{index}] must be an object")
        route_id = _identifier(route.get("id"), f"routes[{index}].id")
        if route_id in seen_routes:
            raise ValueError("spatial route IDs must be unique")
        seen_routes.add(route_id)
        from_id = _identifier(route.get("from_id"), f"routes[{index}].from_id")
        to_id = _identifier(route.get("to_id"), f"routes[{index}].to_id")
        if from_id == to_id or from_id not in place_ids or to_id not in place_ids:
            raise ValueError("route endpoints must be two distinct spatial places")
        if not isinstance(route.get("bidirectional"), bool):
            raise TypeError("route.bidirectional must be a boolean")
        road_quality = str(route.get("road_quality") or "")
        if not road_quality or len(road_quality) > 80:
            raise ValueError("route.road_quality must be 1..80 characters")
        points = route.get("polyline_miles")
        if not isinstance(points, list) or not 2 <= len(points) <= MAX_ROUTE_POINTS:
            raise ValueError(f"routes[{index}].polyline_miles is outside safe bounds")
        checked_points: list[list[float]] = []
        for point_index, point in enumerate(points):
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("route polyline points must be [x,y]")
            checked_points.append(
                [
                    _finite(
                        point[0],
                        f"routes[{index}].polyline[{point_index}].x",
                        low=0,
                        high=expected_bounds[2],
                    ),
                    _finite(
                        point[1],
                        f"routes[{index}].polyline[{point_index}].y",
                        low=0,
                        high=expected_bounds[3],
                    ),
                ]
            )
        distance = sum(
            math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(checked_points)
        )
        stored_distance = _finite(
            route.get("distance_miles"),
            f"routes[{index}].distance_miles",
            low=0,
            high=1e9,
        )
        if abs(distance - stored_distance) > max(1e-6, distance * 1e-8):
            raise ValueError("route distance is not derived from its polyline")
        expected_hours = distance / PACE_MILES_PER_ELAPSED_DAY * ELAPSED_DAY_HOURS
        hours = _finite(
            route.get("travel_hours"),
            f"routes[{index}].travel_hours",
            low=0,
            high=MAX_ROUTE_TRAVEL_HOURS,
        )
        if abs(hours - expected_hours) > max(1e-6, expected_hours * 1e-8):
            raise ValueError(
                "route travel_hours does not use the 24-mile/24-hour elapsed-day pace"
            )
        metadata = route.get("metadata")
        if not isinstance(metadata, Mapping) or not isinstance(
            metadata.get("road_cells"), list
        ):
            raise TypeError("route metadata must persist mapwright Road.cells")
        road_cells = [
            _bounded_int(
                item,
                f"routes[{index}].metadata.road_cells[{cell_index}]",
                low=0,
                high=len(terrain.cells) - 1,
            )
            for cell_index, item in enumerate(metadata["road_cells"])
        ]
        if len(road_cells) != len(checked_points):
            raise ValueError("Road.cells and route polyline lengths differ")
        if any(
            second not in neighbor_sets[first]
            for first, second in pairwise(road_cells)
        ):
            raise ValueError(
                "route Road.cells must form a continuous terrain-neighbor path"
            )
        if (
            road_cells[0] != place_cells[from_id]
            or road_cells[-1] != place_cells[to_id]
        ):
            raise ValueError(
                "route Road.cells endpoints do not match its spatial places"
            )
        expected_points = [
            [terrain.cells[cell_id].cx * scale, terrain.cells[cell_id].cy * scale]
            for cell_id in road_cells
        ]
        if any(
            abs(actual[axis] - expected[axis]) > 1e-6
            for actual, expected in zip(checked_points, expected_points)
            for axis in (0, 1)
        ):
            raise ValueError("route polyline was not derived from mapwright Road.cells")
        expected_crossings = _route_crossings(
            [terrain.cells[cell_id] for cell_id in road_cells]
        )
        if (
            route.get("crossings") != expected_crossings
            or metadata.get("crossings") != expected_crossings
        ):
            raise ValueError(
                "water/lake/river crossings must be explicit bridge/ferry metadata"
            )
        structures = {item["structure"] for item in expected_crossings}
        expected_quality = (
            "road_with_ferry"
            if "ferry" in structures
            else ("road_with_bridge" if "bridge" in structures else "road")
        )
        if route.get("road_quality") != expected_quality:
            raise ValueError(
                f"route road_quality must be the derived value {expected_quality}"
            )
        expected_transport = "mixed" if expected_crossings else "road"
        if metadata.get("transport_mode") != expected_transport:
            raise ValueError(
                f"route transport_mode must be the derived value {expected_transport}"
            )
    _canonical_json(value)
    return value


def import_canonical_pack(
    pack: Mapping[str, Any], *, trusted_sha256: str
) -> dict[str, Any]:
    """Validate a complete licensed pack; incomplete/untrusted packs fail closed.

    ``trusted_sha256`` is the semantic digest of the supplied package excluding
    its ``digest`` member.  This function imports data, never copyrighted raster
    artwork, and deliberately has no built-in Sword Coast special case.
    """

    if not re.fullmatch(r"[0-9a-f]{64}", str(trusted_sha256 or "")):
        raise ValueError("trusted_sha256 must be a lowercase SHA-256")
    if not isinstance(pack, Mapping) or pack.get("mode") != "canonical":
        raise ValueError(
            "canonical import requires a complete mode=canonical WESPACE pack"
        )
    if _package_digest(pack) != trusted_sha256:
        raise ValueError("canonical pack digest is not trusted")
    provenance = (
        (pack.get("atlas") or {}).get("provenance")
        if isinstance(pack.get("atlas"), Mapping)
        else None
    )
    required = {
        "source_name",
        "source_uri",
        "license",
        "content_sha256",
        "coordinate_reference",
        "mapwright_version",
        "numpy_version",
    }
    if not isinstance(provenance, Mapping) or not required <= set(provenance):
        raise ValueError("canonical provenance is incomplete")
    if any(not str(provenance.get(key) or "").strip() for key in required):
        raise ValueError("canonical provenance values must not be empty")
    if not re.fullmatch(r"[0-9a-f]{64}", str(provenance.get("content_sha256") or "")):
        raise ValueError("canonical provenance content_sha256 is invalid")
    return validate_spatial_package(pack)


def promote_spatial_package_db(
    db: sqlite3.Connection, campaign_id: str, package: Mapping[str, Any]
) -> dict[str, Any]:
    """Atomically replace one campaign's spatial atlas in the caller transaction."""

    campaign_id = _identifier(campaign_id, "campaign_id")
    value = validate_spatial_package(package)
    install_spatial_schema_db(db)
    if (
        db.execute("SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        is None
    ):
        raise KeyError(f"unknown campaign: {campaign_id}")
    place_ids = [place["location_id"] for place in value["places"]]
    placeholders = ",".join("?" for _ in place_ids)
    existing = {
        str(row[0])
        for row in db.execute(
            f"SELECT id FROM locations WHERE campaign_id=? AND id IN ({placeholders})",
            (campaign_id, *place_ids),
        ).fetchall()
    }
    missing = sorted(set(place_ids) - existing)
    if missing:
        raise ValueError(
            f"spatial places refer to missing campaign locations: {missing}"
        )
    atlas = value["atlas"]
    atlas_id = atlas["id"]
    now = datetime.now(timezone.utc).isoformat()
    db.execute("DELETE FROM spatial_routes WHERE campaign_id=?", (campaign_id,))
    db.execute("DELETE FROM spatial_places WHERE campaign_id=?", (campaign_id,))
    db.execute("DELETE FROM spatial_local_maps WHERE campaign_id=?", (campaign_id,))
    db.execute("DELETE FROM spatial_atlases WHERE campaign_id=?", (campaign_id,))
    db.execute(
        """INSERT INTO spatial_atlases(
               campaign_id,atlas_id,contract_version,mode,name,width_units,height_units,
               miles_per_unit,bounds_json,terrain_json,features_json,provenance_json,
               semantic_digest,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            campaign_id,
            atlas_id,
            WESPACE_VERSION,
            value["mode"],
            str(atlas.get("name") or atlas_id)[:200],
            atlas["width_units"],
            atlas["height_units"],
            atlas["miles_per_unit"],
            _canonical_json(atlas["bounds_miles"]),
            _canonical_json(atlas["terrain"]),
            _canonical_json(atlas["features"]),
            _canonical_json(atlas["provenance"]),
            value["digest"],
            now,
            now,
        ),
    )
    for local_map in value["local_maps"]:
        db.execute(
            """INSERT INTO spatial_local_maps(
                   campaign_id,map_id,atlas_id,location_id,width_units,height_units,
                   settlement_json,metadata_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                local_map["id"],
                atlas_id,
                local_map["location_id"],
                local_map["width_units"],
                local_map["height_units"],
                _canonical_json(local_map["settlement"]),
                _canonical_json(local_map.get("metadata") or {}),
                now,
            ),
        )
    for place in value["places"]:
        db.execute(
            """INSERT INTO spatial_places(
                   campaign_id,atlas_id,location_id,x_miles,y_miles,terrain_cell_id,
                   biome,local_map_id,metadata_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                atlas_id,
                place["location_id"],
                place["x_miles"],
                place["y_miles"],
                place["terrain_cell_id"],
                str(place.get("biome") or "unknown")[:80],
                place["local_map_id"],
                _canonical_json(place.get("metadata") or {}),
                now,
            ),
        )
    for route in value["routes"]:
        db.execute(
            """INSERT INTO spatial_routes(
                   campaign_id,atlas_id,route_id,from_location_id,to_location_id,
                   distance_miles,travel_hours,road_quality,bidirectional,polyline_json,
                   crossings_json,metadata_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                atlas_id,
                route["id"],
                route["from_id"],
                route["to_id"],
                route["distance_miles"],
                route["travel_hours"],
                route["road_quality"],
                1 if route.get("bidirectional", True) else 0,
                _canonical_json(route["polyline_miles"]),
                _canonical_json(route["crossings"]),
                _canonical_json(route.get("metadata") or {}),
                now,
            ),
        )
    return {
        "contract": WESPACE_VERSION,
        "campaign_id": campaign_id,
        "atlas_id": atlas_id,
        "digest": value["digest"],
        "counts": {
            "places": len(value["places"]),
            "routes": len(value["routes"]),
            "local_maps": len(value["local_maps"]),
        },
    }


def project_spatial_map_db(
    db: sqlite3.Connection,
    campaign_id: str,
    known_location_ids: Collection[str],
    current_location_id: str | None = None,
) -> dict[str, Any]:
    """Render only discovered markers/routes and the current discovered local map."""

    mw, _ = _mapwright()
    campaign_id = _identifier(campaign_id, "campaign_id")
    if isinstance(known_location_ids, (str, bytes)):
        raise TypeError("known_location_ids must be a collection of identifiers")
    known = {_identifier(item, "known_location_ids[]") for item in known_location_ids}
    requested_current = (
        _identifier(current_location_id, "current_location_id")
        if current_location_id
        else None
    )
    current = requested_current if requested_current in known else None
    atlas_row = db.execute(
        """SELECT atlas_id,width_units,height_units,miles_per_unit,bounds_json,
                  terrain_json,features_json,provenance_json,semantic_digest,mode
           FROM spatial_atlases WHERE campaign_id=? ORDER BY atlas_id LIMIT 1""",
        (campaign_id,),
    ).fetchone()
    empty = {
        "contract": WESPACE_VERSION,
        "available": False,
        "locations": [],
        "routes": [],
        "current_location_id": current,
        "regional_svg": None,
        "local_svg": None,
    }
    if atlas_row is None:
        return empty
    (
        atlas_id,
        width,
        height,
        scale,
        bounds_json,
        terrain_json,
        features_json,
        provenance_json,
        atlas_digest,
        atlas_mode,
    ) = atlas_row
    bounds = json.loads(bounds_json)
    provenance = json.loads(provenance_json)
    terrain = mw.TerrainResult.from_dict(json.loads(terrain_json))
    features = [
        mw.Feature.from_dict(item)
        for item in json.loads(features_json)
    ]
    place_rows = db.execute(
        """SELECT p.location_id,p.x_miles,p.y_miles,p.biome,l.name
           FROM spatial_places p JOIN locations l
             ON l.campaign_id=p.campaign_id AND l.id=p.location_id
           WHERE p.campaign_id=? AND p.atlas_id=? ORDER BY p.location_id""",
        (campaign_id, atlas_id),
    ).fetchall()
    safe_locations = [
        {
            "id": str(row[0]),
            "name": str(row[4])[:200],
            "x_miles": float(row[1]),
            "y_miles": float(row[2]),
            "biome": str(row[3])[:80],
        }
        for row in place_rows
        if str(row[0]) in known
    ]
    markers = [
        mw.Marker(
            item["name"],
            item["x_miles"] / float(scale),
            item["y_miles"] / float(scale),
            "settlement_town",
        )
        for item in safe_locations
    ]
    route_rows = db.execute(
        """SELECT route_id,from_location_id,to_location_id,distance_miles,travel_hours,
                  road_quality,polyline_json,crossings_json,metadata_json
           FROM spatial_routes WHERE campaign_id=? AND atlas_id=? ORDER BY route_id""",
        (campaign_id, atlas_id),
    ).fetchall()
    safe_routes: list[dict[str, Any]] = []
    rendered_roads = []
    for row in route_rows:
        if str(row[1]) not in known or str(row[2]) not in known:
            continue
        metadata = json.loads(row[8])
        safe_routes.append(
            {
                "id": str(row[0]),
                "from_id": str(row[1]),
                "to_id": str(row[2]),
                "distance_miles": float(row[3]),
                "travel_hours": float(row[4]),
                "road_quality": str(row[5]),
                "polyline_miles": json.loads(row[6]),
                "crossings": json.loads(row[7]),
            }
        )
        rendered_roads.append(
            mw.Road(cells=[int(item) for item in metadata["road_cells"]])
        )
    regional_svg = mw.RegionalSVGRenderer(scale=8.0, label_seed=0).render(
        terrain,
        markers=markers,
        roads=rendered_roads,
        features=features,
        show_labels=True,
        smart_labels=True,
        scale_bar=True,
        scale=float(width) * float(scale),
        unit="miles",
        compass=True,
    )
    local_svg = None
    local_metadata = None
    if current and current in known:
        local_row = db.execute(
            """SELECT width_units,height_units,settlement_json,metadata_json
               FROM spatial_local_maps
               WHERE campaign_id=? AND atlas_id=? AND location_id=?""",
            (campaign_id, atlas_id, current),
        ).fetchone()
        if local_row is not None:
            settlement = mw.Settlement.from_dict(json.loads(local_row[2]))
            local_svg = mw.SettlementSVGRenderer(scale=6.0).render(
                settlement,
                show_lots=True,
                show_streets=True,
                show_labels=True,
                show_title=True,
            )
            stored_local_metadata = json.loads(local_row[3])
            meters_per_unit = float(stored_local_metadata["meters_per_unit"])
            local_metadata = {
                "width": int(local_row[0]),
                "height": int(local_row[1]),
                "unit": "metres",
                "meters_per_unit": meters_per_unit,
                "width_m": float(local_row[0]) * meters_per_unit,
                "height_m": float(local_row[1]) * meters_per_unit,
                "extent": (
                    f"{float(local_row[0]) * meters_per_unit:g} × "
                    f"{float(local_row[1]) * meters_per_unit:g} metres"
                ),
                "provenance": (
                    f"{WESPACE_VERSION} local settlement geometry · "
                    f"{meters_per_unit:g} metres/unit"
                ),
            }
    source_name = str(provenance.get("source_name") or provenance.get("generator") or "unknown")[:120]
    generator_version = str(provenance.get("mapwright_version") or "unknown")[:40]
    numpy_version = str(provenance.get("numpy_version") or "unknown")[:40]
    regional_metadata = {
        "width": int(width),
        "height": int(height),
        "unit": "miles",
        "miles_per_unit": float(scale),
        "bounds_miles": bounds,
        "extent": f"{float(width) * float(scale):g} × {float(height) * float(scale):g} miles",
        "provenance": (
            f"{source_name} · mapwright {generator_version} · NumPy {numpy_version} · "
            f"{WESPACE_VERSION} · {atlas_mode} · digest {str(atlas_digest)[:12]}"
        ),
    }
    return {
        "contract": WESPACE_VERSION,
        "available": True,
        "atlas_id": str(atlas_id),
        "locations": safe_locations,
        "routes": safe_routes,
        "current_location_id": current,
        "regional_svg": regional_svg,
        "local_svg": local_svg,
        "regional_metadata": regional_metadata,
        "local_metadata": local_metadata,
    }
