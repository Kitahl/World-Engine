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
from statistics import mode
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
DEVELOPMENT_RESERVE_VERSION = "settlement-development-reserve.v1"
DEVELOPMENT_SITE_SIZE = 6.0
DEVELOPMENT_WATER_CLEARANCE = 0.5
DEVELOPMENT_ROAD_CLEARANCE = 0.5
DEVELOPMENT_ANNEX_SIZE = 14.0
MAX_DEVELOPMENT_SITES = 4
MAX_DEVELOPMENT_SITE_TESTS = 8192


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
    locations: Sequence[Mapping[str, Any]],
    terrain: Any,
    *,
    starting_terrain: str | None = None,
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
    terrain_biomes = {
        "forest": {"forest"},
        "plains": {"plains"},
        "coast": {"beach"},
        "highlands": {"hills", "mountain"},
        "wetlands": {"swamp", "river"},
        "desert": {"desert"},
        "tundra": {"tundra", "snow"},
    }
    if starting_terrain is not None and starting_terrain not in terrain_biomes:
        raise ValueError("unsupported starting terrain")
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
        if index == 0 and starting_terrain is not None:
            matching = [
                cell
                for cell in available
                if cell.biome.name.lower() in terrain_biomes[starting_terrain]
            ]
            if not matching:
                raise ValueError(
                    f"generated terrain has no land cell for starting_terrain="
                    f"{starting_terrain}"
                )
            available = matching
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


def _point_on_segment(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> bool:
    px, py = point
    ax, ay = start
    bx, by = end
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > 1e-9:
        return False
    return (
        min(ax, bx) - 1e-9 <= px <= max(ax, bx) + 1e-9
        and min(ay, by) - 1e-9 <= py <= max(ay, by) + 1e-9
    )


def _segments_intersect(
    first_start: tuple[float, float],
    first_end: tuple[float, float],
    second_start: tuple[float, float],
    second_end: tuple[float, float],
) -> bool:
    def orientation(
        a: tuple[float, float],
        b: tuple[float, float],
        c: tuple[float, float],
    ) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (
            c[0] - a[0]
        )

    ab_c = orientation(first_start, first_end, second_start)
    ab_d = orientation(first_start, first_end, second_end)
    cd_a = orientation(second_start, second_end, first_start)
    cd_b = orientation(second_start, second_end, first_end)
    if (
        (ab_c > 1e-9 and ab_d < -1e-9)
        or (ab_c < -1e-9 and ab_d > 1e-9)
    ) and (
        (cd_a > 1e-9 and cd_b < -1e-9)
        or (cd_a < -1e-9 and cd_b > 1e-9)
    ):
        return True
    return (
        (abs(ab_c) <= 1e-9 and _point_on_segment(second_start, first_start, first_end))
        or (
            abs(ab_d) <= 1e-9
            and _point_on_segment(second_end, first_start, first_end)
        )
        or (
            abs(cd_a) <= 1e-9
            and _point_on_segment(first_start, second_start, second_end)
        )
        or (
            abs(cd_b) <= 1e-9
            and _point_on_segment(first_end, second_start, second_end)
        )
    )


def _segments_properly_intersect(
    first_start: tuple[float, float],
    first_end: tuple[float, float],
    second_start: tuple[float, float],
    second_end: tuple[float, float],
) -> bool:
    def orientation(
        a: tuple[float, float],
        b: tuple[float, float],
        c: tuple[float, float],
    ) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (
            c[0] - a[0]
        )

    ab_c = orientation(first_start, first_end, second_start)
    ab_d = orientation(first_start, first_end, second_end)
    cd_a = orientation(second_start, second_end, first_start)
    cd_b = orientation(second_start, second_end, first_end)
    return (
        (ab_c > 1e-9 and ab_d < -1e-9)
        or (ab_c < -1e-9 and ab_d > 1e-9)
    ) and (
        (cd_a > 1e-9 and cd_b < -1e-9)
        or (cd_a < -1e-9 and cd_b > 1e-9)
    )


def _point_in_or_on_polygon(
    point: tuple[float, float], polygon: Sequence[tuple[float, float]]
) -> bool:
    from mapwright._geometry import point_in_polygon

    return point_in_polygon(point, list(polygon)) or any(
        _point_on_segment(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )


def _polygon_contains_polygon(
    outer: Sequence[tuple[float, float]],
    inner: Sequence[tuple[float, float]],
) -> bool:
    if not all(_point_in_or_on_polygon(point, outer) for point in inner):
        return False
    for index, start in enumerate(inner):
        end = inner[(index + 1) % len(inner)]
        midpoint = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
        if not _point_in_or_on_polygon(midpoint, outer):
            return False
        if any(
            _segments_properly_intersect(
                start,
                end,
                outer[edge],
                outer[(edge + 1) % len(outer)],
            )
            for edge in range(len(outer))
        ):
            return False
    return True


def _polygons_overlap(
    first: Sequence[tuple[float, float]],
    second: Sequence[tuple[float, float]],
) -> bool:
    for index, start in enumerate(first):
        end = first[(index + 1) % len(first)]
        for other_index, other_start in enumerate(second):
            other_end = second[(other_index + 1) % len(second)]
            if _segments_intersect(start, end, other_start, other_end):
                return True
    return _point_in_or_on_polygon(first[0], second) or _point_in_or_on_polygon(
        second[0], first
    )


def _polyline_intersects_polygon(
    path: Sequence[tuple[float, float]],
    polygon: Sequence[tuple[float, float]],
) -> bool:
    return any(
        _segments_intersect(
            path[index],
            path[index + 1],
            polygon[edge],
            polygon[(edge + 1) % len(polygon)],
        )
        for index in range(len(path) - 1)
        for edge in range(len(polygon))
    ) or any(_point_in_or_on_polygon(point, polygon) for point in path)


def _expanded_site(
    footprint: Sequence[tuple[float, float]], clearance: float
) -> list[tuple[float, float]]:
    min_x = min(point[0] for point in footprint) - clearance
    max_x = max(point[0] for point in footprint) + clearance
    min_y = min(point[1] for point in footprint) - clearance
    max_y = max(point[1] for point in footprint) + clearance
    return [(min_x, min_y), (max_x, min_y), (max_x, max_y), (min_x, max_y)]


def _validate_development_reserve(
    settlement: Any,
    value: Any,
    *,
    require_vacant: bool = True,
    permitted_occupied_lot_ids: Collection[int] = (),
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("development reserve must be an object")
    if set(value) != {
        "contract",
        "site_size",
        "water_clearance",
        "road_clearance",
        "annex_ward_id",
        "removed_lot_ids",
        "sites",
    }:
        raise ValueError("development reserve has unsupported fields")
    if value.get("contract") != DEVELOPMENT_RESERVE_VERSION:
        raise ValueError("development reserve contract is invalid")
    raw_size = value.get("site_size")
    if not isinstance(raw_size, list) or len(raw_size) != 2:
        raise ValueError("development reserve site_size must be [width,height]")
    site_width = _finite(
        raw_size[0], "development reserve site width", low=1, high=256
    )
    site_height = _finite(
        raw_size[1], "development reserve site height", low=1, high=256
    )
    if not math.isclose(site_width, DEVELOPMENT_SITE_SIZE) or not math.isclose(
        site_height, DEVELOPMENT_SITE_SIZE
    ):
        raise ValueError("development reserve site_size is unsupported")
    clearance = _finite(
        value.get("water_clearance"),
        "development reserve water_clearance",
        low=0,
        high=16,
    )
    if not math.isclose(clearance, DEVELOPMENT_WATER_CLEARANCE):
        raise ValueError("development reserve water_clearance is unsupported")
    road_clearance = _finite(
        value.get("road_clearance"),
        "development reserve road_clearance",
        low=0,
        high=16,
    )
    if not math.isclose(road_clearance, DEVELOPMENT_ROAD_CLEARANCE):
        raise ValueError("development reserve road_clearance is unsupported")
    removed = value.get("removed_lot_ids")
    if (
        not isinstance(removed, list)
        or len(removed) > 4096
        or any(
            not isinstance(item, int)
            or isinstance(item, bool)
            or not 0 <= item <= 1_000_000
            for item in removed
        )
        or len(removed) != len(set(removed))
    ):
        raise ValueError("development reserve removed_lot_ids are invalid")
    current_lot_ids = {int(lot.id) for lot in settlement.lots}
    if current_lot_ids & set(removed):
        raise ValueError("development reserve removed lots are still occupied")
    raw_sites = value.get("sites")
    if (
        not isinstance(raw_sites, list)
        or len(raw_sites) > MAX_DEVELOPMENT_SITES
    ):
        raise ValueError("development reserve sites are outside the bounded count")
    wards = {int(ward.id): ward for ward in settlement.wards}
    annex_ward_raw = value.get("annex_ward_id")
    annex_ward_id = (
        None
        if annex_ward_raw is None
        else _bounded_int(
            annex_ward_raw,
            "development reserve annex_ward_id",
            low=0,
            high=1_000_000,
        )
    )
    if annex_ward_id is not None and annex_ward_id not in wards:
        raise ValueError("development reserve annex ward is missing")
    sites: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_sites):
        if not isinstance(raw, Mapping) or set(raw) != {
            "id",
            "ward_id",
            "footprint",
        }:
            raise ValueError("development reserve site has unsupported fields")
        site_id = _identifier(raw.get("id"), f"development reserve sites[{index}].id")
        if site_id in seen_ids:
            raise ValueError("development reserve site ids must be unique")
        seen_ids.add(site_id)
        ward_id = _bounded_int(
            raw.get("ward_id"),
            f"development reserve sites[{index}].ward_id",
            low=0,
            high=1_000_000,
        )
        ward = wards.get(ward_id)
        points = raw.get("footprint")
        if ward is None or not isinstance(points, list) or len(points) != 4:
            raise ValueError("development reserve site ward/footprint is invalid")
        footprint: list[tuple[float, float]] = []
        for point_index, point in enumerate(points):
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("development reserve footprint points must be [x,y]")
            footprint.append(
                (
                    _finite(
                        point[0],
                        f"development reserve sites[{index}].footprint[{point_index}].x",
                        low=0,
                        high=float(settlement.width),
                    ),
                    _finite(
                        point[1],
                        f"development reserve sites[{index}].footprint[{point_index}].y",
                        low=0,
                        high=float(settlement.height),
                    ),
                )
            )
        min_x = min(point[0] for point in footprint)
        max_x = max(point[0] for point in footprint)
        min_y = min(point[1] for point in footprint)
        max_y = max(point[1] for point in footprint)
        expected = [
            (min_x, min_y),
            (max_x, min_y),
            (max_x, max_y),
            (min_x, max_y),
        ]
        if footprint != expected or not math.isclose(
            max_x - min_x, site_width
        ) or not math.isclose(max_y - min_y, site_height):
            raise ValueError("development reserve footprint must match site_size")
        settlement_polygon = [tuple(point) for point in settlement.footprint]
        if not _polygon_contains_polygon(settlement_polygon, footprint):
            raise ValueError("development reserve footprint leaves the settlement")
        center = ((min_x + max_x) / 2.0, (min_y + max_y) / 2.0)
        if not _point_in_or_on_polygon(center, [tuple(point) for point in ward.polygon]):
            raise ValueError("development reserve anchor ward does not contain its center")
        expanded = _expanded_site(footprint, clearance)
        if settlement.water_edge and _polyline_intersects_polygon(
            [tuple(point) for point in settlement.water_edge], expanded
        ):
            raise ValueError("development reserve footprint intersects water")
        road_expanded = _expanded_site(footprint, road_clearance)
        if any(
            _polyline_intersects_polygon(
                [tuple(point) for point in street.path], road_expanded
            )
            for street in settlement.streets
        ):
            raise ValueError("development reserve footprint intersects a street")
        permitted = {int(item) for item in permitted_occupied_lot_ids}
        if require_vacant and any(
            int(lot.id) not in permitted
            and _polygons_overlap(footprint, [tuple(point) for point in lot.polygon])
            for lot in settlement.lots
        ):
            raise ValueError("development reserve site is not vacant")
        if any(
            _polygons_overlap(footprint, existing["footprint"]) for existing in sites
        ):
            raise ValueError("development reserve sites overlap")
        sites.append(
            {
                "id": site_id,
                "ward_id": ward_id,
                "footprint": footprint,
            }
        )
    if annex_ward_id is not None:
        annex = wards[annex_ward_id]
        if (
            annex.name != "Development Reserve"
            or annex.kind != "development"
            or len(sites) != MAX_DEVELOPMENT_SITES
            or any(site["ward_id"] != annex_ward_id for site in sites)
        ):
            raise ValueError("development reserve annex is malformed")
        annex_polygon = [tuple(point) for point in annex.polygon]
        if any(
            x < 0
            or y < 0
            or x > float(settlement.width)
            or y > float(settlement.height)
            for x, y in annex_polygon
        ) or not _polygon_contains_polygon(
            [tuple(point) for point in settlement.footprint], annex_polygon
        ):
            raise ValueError("development reserve annex leaves the local map")
        if any(
            _polygons_overlap(
                annex_polygon, [tuple(point) for point in ward.polygon]
            )
            for ward_id, ward in wards.items()
            if ward_id != annex_ward_id
        ):
            raise ValueError("development reserve annex overlaps an existing ward")
        if settlement.water_edge:
            water_start, water_end = [
                tuple(point) for point in settlement.water_edge
            ]
            old_ward_centers = [
                tuple(ward.center)
                for ward_id, ward in wards.items()
                if ward_id != annex_ward_id
            ]
            if not old_ward_centers:
                raise ValueError("development reserve annex lacks a land reference")
            land_reference = old_ward_centers[0]
            land_side = (
                (water_end[0] - water_start[0])
                * (land_reference[1] - water_start[1])
                - (water_end[1] - water_start[1])
                * (land_reference[0] - water_start[0])
            )
            if land_side == 0 or any(
                land_side
                * (
                    (water_end[0] - water_start[0])
                    * (point[1] - water_start[1])
                    - (water_end[1] - water_start[1])
                    * (point[0] - water_start[0])
                )
                < 0
                for point in annex_polygon
            ):
                raise ValueError("development reserve annex is on the water side")
        annex_min_x = min(point[0] for point in annex_polygon)
        annex_max_x = max(point[0] for point in annex_polygon)
        annex_min_y = min(point[1] for point in annex_polygon)
        annex_max_y = max(point[1] for point in annex_polygon)
        expected_annex = [
            (annex_min_x, annex_min_y),
            (annex_max_x, annex_min_y),
            (annex_max_x, annex_max_y),
            (annex_min_x, annex_max_y),
        ]
        if (
            annex_polygon != expected_annex
            or not math.isclose(annex_max_x - annex_min_x, DEVELOPMENT_ANNEX_SIZE)
            or not math.isclose(annex_max_y - annex_min_y, DEVELOPMENT_ANNEX_SIZE)
            or tuple(annex.center)
            != (
                annex_min_x + DEVELOPMENT_ANNEX_SIZE / 2.0,
                annex_min_y + DEVELOPMENT_ANNEX_SIZE / 2.0,
            )
        ):
            raise ValueError("development reserve annex geometry is malformed")
        expected_sites = {
            (
                annex_min_x + 0.5 + column * 7.0,
                annex_min_y + 0.5 + row * 7.0,
            )
            for row in range(2)
            for column in range(2)
        }
        actual_sites = {
            (site["footprint"][0][0], site["footprint"][0][1]) for site in sites
        }
        if actual_sites != expected_sites:
            raise ValueError("development reserve annex sites are malformed")
    return {
        "contract": DEVELOPMENT_RESERVE_VERSION,
        "site_size": [site_width, site_height],
        "water_clearance": clearance,
        "road_clearance": road_clearance,
        "annex_ward_id": annex_ward_id,
        "removed_lot_ids": list(removed),
        "sites": sites,
    }


def _reserve_development_sites(settlement: Any) -> dict[str, Any]:
    from mapwright._geometry import convex_hull, polygon_centroid

    original_polygon = [tuple(point) for point in settlement.footprint]
    center = polygon_centroid(original_polygon)
    candidates = [
        (x, y)
        for y in range(0, int(settlement.height - DEVELOPMENT_ANNEX_SIZE) + 1)
        for x in range(0, int(settlement.width - DEVELOPMENT_ANNEX_SIZE) + 1)
    ]
    candidates.sort(
        key=lambda item: (
            (item[0] + DEVELOPMENT_ANNEX_SIZE / 2.0 - center[0]) ** 2
            + (item[1] + DEVELOPMENT_ANNEX_SIZE / 2.0 - center[1]) ** 2,
            item[1],
            item[0],
        )
    )
    annex: list[tuple[float, float]] | None = None
    water_path = (
        [tuple(point) for point in settlement.water_edge]
        if settlement.water_edge
        else []
    )
    land_side = None
    if water_path:
        start, end = water_path
        land_side = (end[0] - start[0]) * (center[1] - start[1]) - (
            end[1] - start[1]
        ) * (center[0] - start[0])
    for tested, (x, y) in enumerate(candidates, start=1):
        if tested > MAX_DEVELOPMENT_SITE_TESTS:
            break
        polygon = [
            (float(x), float(y)),
            (float(x) + DEVELOPMENT_ANNEX_SIZE, float(y)),
            (
                float(x) + DEVELOPMENT_ANNEX_SIZE,
                float(y) + DEVELOPMENT_ANNEX_SIZE,
            ),
            (float(x), float(y) + DEVELOPMENT_ANNEX_SIZE),
        ]
        if _polygons_overlap(_expanded_site(polygon, 0.5), original_polygon):
            continue
        if water_path:
            if _polyline_intersects_polygon(
                water_path, _expanded_site(polygon, DEVELOPMENT_WATER_CLEARANCE)
            ):
                continue
            if any(
                land_side
                * (
                    (water_path[1][0] - water_path[0][0])
                    * (point[1] - water_path[0][1])
                    - (water_path[1][1] - water_path[0][1])
                    * (point[0] - water_path[0][0])
                )
                < 0
                for point in polygon
            ):
                continue
        if any(
            _polyline_intersects_polygon(
                [tuple(point) for point in street.path],
                _expanded_site(polygon, DEVELOPMENT_ROAD_CLEARANCE),
            )
            for street in settlement.streets
        ):
            continue
        annex = polygon
        break
    selected: list[tuple[int, list[tuple[float, float]]]] = []
    annex_ward_id = None
    if annex is not None:
        annex_ward_id = max((int(ward.id) for ward in settlement.wards), default=-1) + 1
        min_x, min_y = annex[0]
        settlement.wards.append(
            _mapwright()[0].Ward(
                id=annex_ward_id,
                polygon=annex,
                center=(
                    min_x + DEVELOPMENT_ANNEX_SIZE / 2.0,
                    min_y + DEVELOPMENT_ANNEX_SIZE / 2.0,
                ),
                name="Development Reserve",
                kind="development",
            )
        )
        settlement.footprint = convex_hull([*original_polygon, *annex])
        for row in range(2):
            for column in range(2):
                x = min_x + 0.5 + column * 7.0
                y = min_y + 0.5 + row * 7.0
                selected.append(
                    (
                        annex_ward_id,
                        [
                            (x, y),
                            (x + DEVELOPMENT_SITE_SIZE, y),
                            (x + DEVELOPMENT_SITE_SIZE, y + DEVELOPMENT_SITE_SIZE),
                            (x, y + DEVELOPMENT_SITE_SIZE),
                        ],
                    )
                )
    reserve = {
        "contract": DEVELOPMENT_RESERVE_VERSION,
        "site_size": [DEVELOPMENT_SITE_SIZE, DEVELOPMENT_SITE_SIZE],
        "water_clearance": DEVELOPMENT_WATER_CLEARANCE,
        "road_clearance": DEVELOPMENT_ROAD_CLEARANCE,
        "annex_ward_id": annex_ward_id,
        "removed_lot_ids": [],
        "sites": [
            {
                "id": f"development:{index + 1}",
                "ward_id": ward_id,
                "footprint": [[x, y] for x, y in footprint],
            }
            for index, (ward_id, footprint) in enumerate(selected)
        ],
    }
    _validate_development_reserve(settlement, reserve)
    return reserve


def build_original_world(
    locations: Sequence[Mapping[str, Any]],
    *,
    seed: str | int,
    namespace: str = "bootstrap",
    width: int = 96,
    height: int = 64,
    miles_per_unit: float = 5.0,
    config: Mapping[str, Any] | None = None,
    starting_terrain: str | None = None,
    reserve_development: bool = False,
) -> dict[str, Any]:
    """Generate measured regional/local geometry around existing locations."""

    if not isinstance(reserve_development, bool):
        raise TypeError("reserve_development must be a boolean")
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
    assigned = _normalise_sites(
        locations, terrain, starting_terrain=starting_terrain
    )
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
        local_metadata = {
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
        }
        if reserve_development:
            local_metadata["development_reserve"] = _reserve_development_sites(town)
        local_maps.append(
            {
                "id": map_id,
                "location_id": location_id,
                "width_units": int(town.width),
                "height_units": int(town.height),
                "settlement": town.to_dict(),
                "metadata": local_metadata,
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
        from .travel_terms import TERRAINS
        aliases = {"beach": "coast", "snow": "tundra", "river": "water", "lake": "water"}
        biomes = [cell.biome.name.lower() for cell in road_cells]
        terrain_name = mode([aliases.get(name, name) for name in biomes])
        methods = [{"mode": "sneak"}, {"mode": "crawl"}, {"mode": "jump"},
                   {"mode": "transit", "fare_gp": max(1, math.ceil(distance / 24))}]
        if {"hills", "mountain"}.intersection(biomes):
            methods.append({"mode": "climb"})
        if crossings:
            methods.extend([{"mode": "swim"}, {"mode": "dive"}])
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
                    "route_kind": "road",
                    "terrain": terrain_name if terrain_name in TERRAINS else "unknown",
                    "travel_modes": methods,
                    "travel_shortcut_minutes": math.floor(travel_hours * 60 * 0.8),
                    "travel_disorient": len(road_cells) >= 5,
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
    if reserve_development:
        provenance["settings"]["reserve_development"] = True
    if starting_terrain is not None:
        provenance["settings"]["starting_terrain"] = starting_terrain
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


def validate_spatial_package(
    package: Mapping[str, Any],
    *,
    _permitted_development_lots: Mapping[str, Collection[int]] | None = None,
) -> dict[str, Any]:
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
        reserve = local_metadata.get("development_reserve")
        if reserve is not None:
            if value["mode"] != "original":
                raise ValueError("development reserves require original spatial mode")
            settings = provenance.get("settings")
            if (
                not isinstance(settings, Mapping)
                or settings.get("reserve_development") is not True
            ):
                raise ValueError(
                    "development reserves require explicit atlas provenance opt-in"
                )
            _validate_development_reserve(
                settlement,
                reserve,
                permitted_occupied_lot_ids=(
                    (_permitted_development_lots or {}).get(map_id, ())
                ),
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
    location_columns = {
        str(row[1]) for row in db.execute("PRAGMA table_info(locations)").fetchall()
    }
    identity_columns = [
        column for column in ("id", "name", "region") if column in location_columns
    ]
    if "id" not in identity_columns:
        raise RuntimeError("incompatible locations schema; missing column: id")
    identity_rows = db.execute(
        f"SELECT {','.join(identity_columns)} FROM locations "
        f"WHERE campaign_id=? AND id IN ({placeholders})",
        (campaign_id, *place_ids),
    ).fetchall()
    authoritative = {
        str(row[0]): {
            column: row[index] for index, column in enumerate(identity_columns)
        }
        for row in identity_rows
    }
    existing = set(authoritative)
    missing = sorted(set(place_ids) - existing)
    if missing:
        raise ValueError(
            f"spatial places refer to missing campaign locations: {missing}"
        )
    for place in value["places"]:
        location_id = place["location_id"]
        identity = authoritative[location_id]
        if "name" in identity and str(identity["name"] or "").strip() != str(
            place["name"]
        ).strip():
            raise ValueError(
                "spatial place name does not match authoritative location: "
                f"{location_id}"
            )
        package_region = str(place["region"]).strip()
        authoritative_region = str(identity.get("region") or "").strip()
        legacy_original_without_region = (
            value["mode"] == "original"
            and authoritative_region.casefold() in {"", "unknown"}
        )
        if (
            "region" in identity
            and not legacy_original_without_region
            and authoritative_region != package_region
        ):
            raise ValueError(
                "spatial place region does not match authoritative location: "
                f"{location_id}"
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


def _authorized_development_lots_db(
    db: sqlite3.Connection,
    campaign_id: str,
    local_row: sqlite3.Row,
) -> set[int]:
    """Return occupied reserve lots backed by a completed construction receipt."""
    metadata = json.loads(local_row["metadata_json"])
    reserve = metadata.get("development_reserve")
    if reserve is None:
        return set()
    settlement = _mapwright()[0].Settlement.from_dict(
        json.loads(local_row["settlement_json"])
    )
    validated = _validate_development_reserve(
        settlement, reserve, require_vacant=False
    )
    occupied = {
        int(lot.id)
        for lot in settlement.lots
        if any(
            _polygons_overlap(
                site["footprint"], [tuple(point) for point in lot.polygon]
            )
            for site in validated["sites"]
        )
    }
    if not occupied:
        return set()
    receipts = metadata.get("construction_receipts")
    if not isinstance(receipts, Mapping):
        raise TypeError("occupied development reserve lacks construction receipts")
    authorized: set[int] = set()
    for project_id, raw_receipt in receipts.items():
        if not isinstance(raw_receipt, Mapping):
            continue
        receipt = dict(raw_receipt)
        lot_id = receipt.get("lot_id")
        if (
            isinstance(lot_id, bool)
            or not isinstance(lot_id, int)
            or lot_id not in occupied
            or receipt.get("destroyed") is not False
            or str(receipt.get("project_id") or "") != str(project_id)
            or str(receipt.get("local_map_id") or "") != str(local_row["map_id"])
        ):
            continue
        project = db.execute(
            """SELECT owner_faction_id,location_id,project_kind,status,metadata_json
                 FROM politics_projects WHERE campaign_id=? AND id=?""",
            (campaign_id, project_id),
        ).fetchone()
        if (
            not project
            or str(project["project_kind"]) != "construction.v1"
            or str(project["status"]) != "completed"
            or str(project["location_id"]) != str(local_row["location_id"])
        ):
            continue
        project_metadata = json.loads(project["metadata_json"] or "{}")
        construction = project_metadata.get("construction")
        project_receipt = (
            construction.get("receipt") if isinstance(construction, Mapping) else None
        )
        if not isinstance(project_receipt, Mapping) or dict(project_receipt) != receipt:
            continue
        physical = receipt.get("physical_tile")
        if not isinstance(physical, Mapping):
            continue
        coordinates = [physical.get(axis) for axis in ("x", "y", "z")]
        if (
            not str(physical.get("map_id") or "")
            or any(isinstance(value, bool) or not isinstance(value, int)
                   for value in coordinates)
        ):
            continue
        tile = db.execute(
            """SELECT terrain_hp,state_json FROM spatial_tiles
                 WHERE campaign_id=? AND map_id=? AND x=? AND y=? AND z=?""",
            (
                campaign_id,
                physical["map_id"],
                physical["x"],
                physical["y"],
                physical["z"],
            ),
        ).fetchone()
        if not tile or float(tile["terrain_hp"]) <= 0.0:
            continue
        tile_state = json.loads(tile["state_json"] or "{}")
        binding = tile_state.get("construction")
        if (
            not isinstance(binding, Mapping)
            or str(binding.get("receipt_id") or "") != str(receipt.get("id") or "")
            or str(binding.get("project_id") or "") != str(project_id)
            or str(binding.get("local_map_id") or "") != str(local_row["map_id"])
            or binding.get("lot_id") != lot_id
            or str(binding.get("service_id") or "")
            != str(receipt.get("service_id") or "")
            or str(binding.get("location_id") or "")
            != str(local_row["location_id"])
        ):
            continue
        authorized.add(lot_id)
    if authorized != occupied:
        raise ValueError(
            "occupied development reserve lacks a surviving completed construction binding"
        )
    return authorized


def upsert_constructed_route_db(
    db: sqlite3.Connection,
    campaign_id: str,
    route_contract: Mapping[str, Any],
    *,
    revision: int,
    when: datetime,
    allow_canonical: bool = False,
) -> dict[str, Any]:
    """Validate and add one constructed route to a persisted WESPACE atlas.

    This is the transaction-local owner boundary used by elapsed construction.
    It deliberately rebuilds and validates the complete persisted package, so an
    incremental caller cannot bypass the same terrain, geometry, crossing,
    provenance, size, or canonical rules used at initial promotion.
    """
    campaign_id = _identifier(campaign_id, "campaign_id")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("constructed route revision must be a non-negative integer")
    if not isinstance(when, datetime) or when.tzinfo is None:
        raise ValueError("constructed route time must be timezone-aware")
    if not isinstance(allow_canonical, bool):
        raise TypeError("allow_canonical must be boolean")
    if not isinstance(route_contract, Mapping):
        raise TypeError("constructed route must be an object")
    allowed = {
        "id",
        "atlas_id",
        "from_id",
        "to_id",
        "distance_miles",
        "travel_hours",
        "road_quality",
        "bidirectional",
        "polyline_miles",
        "crossings",
        "metadata",
    }
    if set(route_contract) != allowed:
        raise ValueError("constructed route fields do not match WESPACE contract")
    supplied = _jsonable(dict(route_contract), "constructed_route")
    atlas_id = _identifier(supplied["atlas_id"], "constructed_route.atlas_id")
    route_id = _identifier(supplied["id"], "constructed_route.id")
    from_id = _identifier(supplied["from_id"], "constructed_route.from_id")
    to_id = _identifier(supplied["to_id"], "constructed_route.to_id")
    atlas = db.execute(
        "SELECT * FROM spatial_atlases WHERE campaign_id=? AND atlas_id=?",
        (campaign_id, atlas_id),
    ).fetchone()
    if not atlas:
        raise KeyError(f"unknown spatial atlas: {atlas_id}")
    if str(atlas["mode"]) == "canonical" and not allow_canonical:
        raise PermissionError("canonical atlas does not permit constructed routes")
    locked = db.execute(
        """SELECT 1 FROM canon_locks WHERE campaign_id=? AND (
             (object_kind='spatial_atlas' AND object_id=?) OR
             (object_kind='spatial_route' AND object_id=?) OR
             (object_kind='location' AND object_id IN (?,?))) LIMIT 1""",
        (campaign_id, atlas_id, route_id, from_id, to_id),
    ).fetchone()
    if locked:
        raise PermissionError("constructed route geography is canon-locked")
    endpoint_conflict = db.execute(
        """SELECT route_id FROM spatial_routes WHERE campaign_id=? AND atlas_id=?
           AND route_id<>? AND ((from_location_id=? AND to_location_id=?) OR
             (from_location_id=? AND to_location_id=?)) LIMIT 1""",
        (campaign_id, atlas_id, route_id, from_id, to_id, to_id, from_id),
    ).fetchone()
    if endpoint_conflict:
        raise ValueError("constructed route endpoints already have a WESPACE route")

    atlas_value = {
        "id": atlas_id,
        "name": str(atlas["name"]),
        "width_units": int(atlas["width_units"]),
        "height_units": int(atlas["height_units"]),
        "miles_per_unit": float(atlas["miles_per_unit"]),
        "bounds_miles": json.loads(atlas["bounds_json"]),
        "terrain": json.loads(atlas["terrain_json"]),
        "features": json.loads(atlas["features_json"]),
        "provenance": json.loads(atlas["provenance_json"]),
    }
    place_rows = db.execute(
        """SELECT p.*,l.name,l.description,l.region FROM spatial_places p
           JOIN locations l ON l.campaign_id=p.campaign_id AND l.id=p.location_id
           WHERE p.campaign_id=? AND p.atlas_id=? ORDER BY p.location_id""",
        (campaign_id, atlas_id),
    ).fetchall()
    places = [
        {
            "location_id": str(row["location_id"]),
            "name": str(row["name"]),
            "description": str(row["description"]),
            "region": str(row["region"]),
            "x_miles": float(row["x_miles"]),
            "y_miles": float(row["y_miles"]),
            "terrain_cell_id": int(row["terrain_cell_id"]),
            "biome": str(row["biome"]),
            "local_map_id": str(row["local_map_id"]),
            "metadata": json.loads(row["metadata_json"]),
        }
        for row in place_rows
    ]
    local_rows = db.execute(
        """SELECT * FROM spatial_local_maps WHERE campaign_id=? AND atlas_id=?
           ORDER BY map_id""",
        (campaign_id, atlas_id),
    ).fetchall()
    local_maps = [
        {
            "id": str(row["map_id"]),
            "location_id": str(row["location_id"]),
            "width_units": int(row["width_units"]),
            "height_units": int(row["height_units"]),
            "settlement": json.loads(row["settlement_json"]),
            "metadata": json.loads(row["metadata_json"]),
        }
        for row in local_rows
    ]
    permitted_development_lots = {
        str(row["map_id"]): _authorized_development_lots_db(db, campaign_id, row)
        for row in local_rows
    }
    route_rows = db.execute(
        """SELECT * FROM spatial_routes WHERE campaign_id=? AND atlas_id=?
           ORDER BY route_id""",
        (campaign_id, atlas_id),
    ).fetchall()
    routes = [
        {
            "id": str(row["route_id"]),
            "from_id": str(row["from_location_id"]),
            "to_id": str(row["to_location_id"]),
            "distance_miles": float(row["distance_miles"]),
            "travel_hours": float(row["travel_hours"]),
            "road_quality": str(row["road_quality"]),
            "bidirectional": bool(row["bidirectional"]),
            "polyline_miles": json.loads(row["polyline_json"]),
            "crossings": json.loads(row["crossings_json"]),
            "metadata": json.loads(row["metadata_json"]),
        }
        for row in route_rows
        if str(row["route_id"]) != route_id
    ]
    candidate = {key: value for key, value in supplied.items() if key != "atlas_id"}
    routes.append(candidate)
    routes.sort(key=lambda item: str(item["id"]))
    package: dict[str, Any] = {
        "contract": WESPACE_VERSION,
        "mode": str(atlas["mode"]),
        "atlas": atlas_value,
        "places": places,
        "routes": routes,
        "local_maps": local_maps,
    }
    package["digest"] = _package_digest(package)
    normalized = validate_spatial_package(
        package,
        _permitted_development_lots=permitted_development_lots,
    )
    normalized_route = next(
        route for route in normalized["routes"] if route["id"] == route_id
    )
    existing = next(
        (row for row in route_rows if str(row["route_id"]) == route_id), None
    )
    if existing is not None:
        persisted = {
            "id": str(existing["route_id"]),
            "from_id": str(existing["from_location_id"]),
            "to_id": str(existing["to_location_id"]),
            "distance_miles": float(existing["distance_miles"]),
            "travel_hours": float(existing["travel_hours"]),
            "road_quality": str(existing["road_quality"]),
            "bidirectional": bool(existing["bidirectional"]),
            "polyline_miles": json.loads(existing["polyline_json"]),
            "crossings": json.loads(existing["crossings_json"]),
            "metadata": json.loads(existing["metadata_json"]),
        }
        if persisted != normalized_route:
            raise ValueError("constructed route id conflicts with persisted geometry")
        return {
            "status": "replayed",
            "campaign_id": campaign_id,
            "atlas_id": atlas_id,
            "route": normalized_route,
            "digest": str(atlas["semantic_digest"]),
        }
    timestamp = when.astimezone(timezone.utc).isoformat()
    db.execute(
        """INSERT INTO spatial_routes(
               campaign_id,atlas_id,route_id,from_location_id,to_location_id,
               distance_miles,travel_hours,road_quality,bidirectional,polyline_json,
               crossings_json,metadata_json,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            campaign_id,
            atlas_id,
            route_id,
            normalized_route["from_id"],
            normalized_route["to_id"],
            normalized_route["distance_miles"],
            normalized_route["travel_hours"],
            normalized_route["road_quality"],
            int(normalized_route["bidirectional"]),
            _canonical_json(normalized_route["polyline_miles"]),
            _canonical_json(normalized_route["crossings"]),
            _canonical_json(normalized_route["metadata"]),
            timestamp,
        ),
    )
    db.execute(
        """UPDATE spatial_atlases SET semantic_digest=?,updated_at=?
           WHERE campaign_id=? AND atlas_id=?""",
        (normalized["digest"], timestamp, campaign_id, atlas_id),
    )
    return {
        "status": "created",
        "campaign_id": campaign_id,
        "atlas_id": atlas_id,
        "route": normalized_route,
        "digest": normalized["digest"],
    }


_FOUNDING_FIELDS = {
    "atlas_id", "source_location_id", "location_id", "terrain_cell_id",
    "name", "description", "region", "population_basis", "seed",
}


def _founding_spec(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("founded settlement contract must be an object")
    if set(value) != _FOUNDING_FIELDS:
        raise ValueError("founded settlement fields do not match WESPACE contract")
    out = _jsonable(dict(value), "founded_settlement")
    for key in ("atlas_id", "source_location_id", "location_id"):
        out[key] = _identifier(out[key], f"founded_settlement.{key}")
    if out["source_location_id"] == out["location_id"]:
        raise ValueError("founded settlement must differ from its source")
    out["terrain_cell_id"] = _bounded_int(
        out["terrain_cell_id"], "founded_settlement.terrain_cell_id",
        low=0, high=10_000_000,
    )
    out["population_basis"] = _bounded_int(
        out["population_basis"], "founded_settlement.population_basis",
        low=20, high=200_000,
    )
    for key, bound in (("name", 200), ("description", 5000), ("region", 200)):
        if not isinstance(out[key], str) or (key == "name" and not out[key].strip()):
            raise ValueError(f"founded_settlement.{key} must be text")
        if len(out[key]) > bound:
            raise ValueError(f"founded_settlement.{key} exceeds {bound} characters")
    if not isinstance(out["seed"], (str, int)) or isinstance(out["seed"], bool):
        raise ValueError("founded_settlement.seed must be text or integer")
    return out


def _founding_ids(spec: Mapping[str, Any]) -> tuple[str, str]:
    material = "\0".join(
        str(spec[key])
        for key in ("atlas_id", "source_location_id", "location_id", "terrain_cell_id")
    )
    digest = hashlib.sha256(material.encode()).hexdigest()[:24]
    return f"local:founding:{digest}", f"route:founding:{digest}"


def derive_founded_settlement_db(
    db: sqlite3.Connection,
    campaign_id: str,
    contract: Mapping[str, Any],
    *,
    _allow_existing: bool = False,
) -> dict[str, Any]:
    """Read-only derivation of a place, local map, and real terrain route."""
    campaign_id = _identifier(campaign_id, "campaign_id")
    spec = _founding_spec(contract)
    atlas = db.execute(
        "SELECT * FROM spatial_atlases WHERE campaign_id=? AND atlas_id=?",
        (campaign_id, spec["atlas_id"]),
    ).fetchone()
    if not atlas:
        raise KeyError(f"unknown spatial atlas: {spec['atlas_id']}")
    if str(atlas["mode"]) != "original":
        raise PermissionError("settlements may be founded only in an original atlas")
    local_map_id, route_id = _founding_ids(spec)
    locked = db.execute(
        """SELECT 1 FROM canon_locks WHERE campaign_id=? AND (
             (object_kind='spatial_atlas' AND object_id=?) OR
             (object_kind='location' AND object_id IN (?,?)) OR
             (object_kind='spatial_route' AND object_id=?)) LIMIT 1""",
        (campaign_id, spec["atlas_id"], spec["source_location_id"],
         spec["location_id"], route_id),
    ).fetchone()
    if locked:
        raise PermissionError("founded settlement geography is canon-locked")
    source = db.execute(
        """SELECT * FROM spatial_places WHERE campaign_id=? AND atlas_id=?
           AND location_id=?""",
        (campaign_id, spec["atlas_id"], spec["source_location_id"]),
    ).fetchone()
    if not source:
        raise KeyError("founding source has no place in the selected atlas")
    conflict = db.execute(
        """SELECT location_id FROM spatial_places WHERE campaign_id=? AND atlas_id=?
           AND (location_id=? OR terrain_cell_id=?) LIMIT 1""",
        (campaign_id, spec["atlas_id"], spec["location_id"],
         spec["terrain_cell_id"]),
    ).fetchone()
    if conflict and not (
        _allow_existing and str(conflict["location_id"]) == spec["location_id"]
    ):
        raise ValueError("founded settlement target is already occupied")

    mw, _ = _mapwright()
    from mapwright.settlement import world_terrain_field
    terrain = mw.TerrainResult.from_dict(json.loads(atlas["terrain_json"]))
    cells = {int(cell.id): cell for cell in terrain.cells}
    cell = cells.get(spec["terrain_cell_id"])
    source_cell = cells.get(int(source["terrain_cell_id"]))
    if cell is None or source_cell is None:
        raise ValueError("founding cell is outside persisted terrain")
    if bool(cell.is_water) or bool(cell.is_lake):
        raise ValueError("founded settlement target must be dry land")
    roads = mw.RegionalRoadGenerator().generate(
        terrain,
        [(float(source_cell.cx), float(source_cell.cy)),
         (float(cell.cx), float(cell.cy))],
    )
    roads = [
        road for road in roads
        if 2 <= len(road.cells) <= MAX_ROUTE_POINTS
    ]
    if len(roads) != 1:
        raise ValueError("founding target has no unique terrain route")
    road_ids = [int(value) for value in roads[0].cells]
    endpoints = (road_ids[0], road_ids[-1])
    expected = (int(source_cell.id), int(cell.id))
    if endpoints == expected[::-1]:
        road_ids.reverse()
    elif endpoints != expected:
        raise ValueError("founding route does not terminate at both settlements")
    if any(
        second not in cells[first].neighbors
        for first, second in pairwise(road_ids)
    ):
        raise ValueError("founding route is not terrain-neighbor continuous")
    road_cells = [cells[value] for value in road_ids]
    scale = float(atlas["miles_per_unit"])
    polyline = [
        [round(float(value.cx) * scale, 8), round(float(value.cy) * scale, 8)]
        for value in road_cells
    ]
    distance = round(sum(
        math.hypot(b[0] - a[0], b[1] - a[1])
        for a, b in pairwise(polyline)
    ), 8)
    if distance <= 0:
        raise ValueError("founding route must have positive length")
    travel_hours = round(
        distance / PACE_MILES_PER_ELAPSED_DAY * ELAPSED_DAY_HOURS, 8
    )
    if travel_hours > MAX_ROUTE_TRAVEL_HOURS:
        raise ValueError("founding route exceeds the maximum travel time")
    crossings = _route_crossings(road_cells)
    structures = {item["structure"] for item in crossings}
    quality = (
        "road_with_ferry" if "ferry" in structures
        else "road_with_bridge" if "bridge" in structures else "road"
    )
    route_metadata = {
        "road_cells": road_ids,
        "crossings": crossings,
        "transport_mode": "mixed" if crossings else "road",
        "pace_miles_per_elapsed_day": PACE_MILES_PER_ELAPSED_DAY,
        "elapsed_day_hours": ELAPSED_DAY_HOURS,
        "travel_time_formula":
            "distance_miles / 24 miles_per_day * 24 elapsed_hours",
        "civilization_expansion": {
            "contract": "WE-CIVILIZATION-EXPANSION-1.0"
        },
    }
    route = {
        "id": route_id, "from_id": spec["source_location_id"],
        "to_id": spec["location_id"], "distance_miles": distance,
        "travel_hours": travel_hours, "road_quality": quality,
        "bidirectional": True, "polyline_miles": polyline,
        "crossings": crossings, "metadata": route_metadata,
    }

    width, height = int(atlas["width_units"]), int(atlas["height_units"])
    coastal = any(
        cells[value].is_water or cells[value].is_lake for value in cell.neighbors
    )
    config = mw.SettlementConfig(
        population=spec["population_basis"], irregularity=0.62,
        lot_size=10.0, wealth=0.45, era=0.3, layout="organic",
        purpose="port" if coastal else "general",
        walled=spec["population_basis"] >= 3500, coastal=bool(coastal),
    )
    span = 8.0
    rx = min(max(float(cell.cx) - span / 2, 0), max(0, width - span))
    ry = min(max(float(cell.cy) - span / 2, 0), max(0, height - span))
    rw, rh = min(span, float(width)), min(span, float(height))
    town = mw.SettlementGenerator(mw.SeededRNG(
        _seed_int(spec["seed"], spec["atlas_id"], f"founding:{spec['location_id']}")
    )).generate(
        80, 60, config,
        terrain=world_terrain_field(terrain, (rx, ry, rw, rh)),
    )
    town.name = spec["name"]
    local_metadata = {
        "scale_kind": "local_layout_units",
        "meters_per_unit": LOCAL_METERS_PER_UNIT,
        "parent_region_units": [rx, ry, rw, rh],
        "north_up": True, "coastal": bool(coastal),
        "population_basis": spec["population_basis"],
        "civilization_expansion": {
            "contract": "WE-CIVILIZATION-EXPANSION-1.0"
        },
    }
    provenance = json.loads(atlas["provenance_json"])
    if (provenance.get("settings") or {}).get("reserve_development") is True:
        local_metadata["development_reserve"] = _reserve_development_sites(town)
    local_map = {
        "id": local_map_id, "location_id": spec["location_id"],
        "width_units": int(town.width), "height_units": int(town.height),
        "settlement": town.to_dict(), "metadata": local_metadata,
    }
    place = {
        "location_id": spec["location_id"], "name": spec["name"],
        "description": spec["description"], "region": spec["region"],
        "x_miles": round(float(cell.cx) * scale, 8),
        "y_miles": round(float(cell.cy) * scale, 8),
        "terrain_cell_id": int(cell.id), "biome": cell.biome.name.lower(),
        "local_map_id": local_map_id,
        "metadata": {
            "mapwright_cell": int(cell.id),
            "civilization_expansion": {
                "contract": "WE-CIVILIZATION-EXPANSION-1.0"
            },
        },
    }
    link = {
        "from_id": route["from_id"], "to_id": route["to_id"],
        "travel_hours": travel_hours, "road_quality": quality,
        "bidirectional": True,
        "metadata": {
            "spatial_contract": WESPACE_VERSION,
            "spatial_route_id": route_id, "distance_miles": distance,
            "crossings": crossings,
            "transport_mode": route_metadata["transport_mode"],
        },
    }
    return {
        "contract": "WE-CIVILIZATION-EXPANSION-1.0",
        "place": place, "local_map": local_map, "route": route,
        "link": link, "travel_hours": travel_hours,
    }


def upsert_founded_settlement_db(
    db: sqlite3.Connection,
    campaign_id: str,
    contract: Mapping[str, Any],
    *,
    revision: int,
    when: datetime,
) -> dict[str, Any]:
    """Add a founded place/local map/route through full-package validation."""
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("founded settlement revision must be non-negative")
    if not isinstance(when, datetime) or when.tzinfo is None:
        raise ValueError("founded settlement time must be timezone-aware")
    campaign_id = _identifier(campaign_id, "campaign_id")
    spec = _founding_spec(contract)
    location = db.execute(
        """SELECT name,description,region,x,y FROM locations
           WHERE campaign_id=? AND id=?""",
        (campaign_id, spec["location_id"]),
    ).fetchone()
    if not location:
        raise KeyError("new location must exist before spatial promotion")
    if (
        str(location["name"]) != spec["name"]
        or str(location["description"]) != spec["description"]
        or str(location["region"]) != spec["region"]
    ):
        raise ValueError("new location identity conflicts with founding contract")
    local_id, route_id = _founding_ids(spec)
    present = [
        db.execute(
            """SELECT 1 FROM spatial_places WHERE campaign_id=? AND atlas_id=?
               AND location_id=?""",
            (campaign_id, spec["atlas_id"], spec["location_id"]),
        ).fetchone(),
        db.execute(
            """SELECT 1 FROM spatial_local_maps WHERE campaign_id=? AND map_id=?""",
            (campaign_id, local_id),
        ).fetchone(),
        db.execute(
            """SELECT 1 FROM spatial_routes WHERE campaign_id=? AND atlas_id=?
               AND route_id=?""",
            (campaign_id, spec["atlas_id"], route_id),
        ).fetchone(),
    ]
    if any(present) and not all(present):
        raise ValueError("partial founded settlement conflicts with persisted geography")
    derived = derive_founded_settlement_db(
        db, campaign_id, spec, _allow_existing=all(present)
    )
    if all(present):
        if (
            location["x"] is None or location["y"] is None
            or abs(float(location["x"]) - float(derived["place"]["x_miles"])) > 1e-8
            or abs(float(location["y"]) - float(derived["place"]["y_miles"])) > 1e-8
        ):
            raise ValueError(
                "founded location projection conflicts with spatial geography"
            )
        place_row = db.execute(
            """SELECT p.*,l.name,l.description,l.region FROM spatial_places p
               JOIN locations l ON l.campaign_id=p.campaign_id
                 AND l.id=p.location_id
               WHERE p.campaign_id=? AND p.atlas_id=? AND p.location_id=?""",
            (campaign_id, spec["atlas_id"], spec["location_id"]),
        ).fetchone()
        local_row = db.execute(
            """SELECT * FROM spatial_local_maps
               WHERE campaign_id=? AND map_id=?""",
            (campaign_id, local_id),
        ).fetchone()
        persisted_place = {
            "location_id": str(place_row["location_id"]),
            "name": str(place_row["name"]),
            "description": str(place_row["description"]),
            "region": str(place_row["region"]),
            "x_miles": float(place_row["x_miles"]),
            "y_miles": float(place_row["y_miles"]),
            "terrain_cell_id": int(place_row["terrain_cell_id"]),
            "biome": str(place_row["biome"]),
            "local_map_id": str(place_row["local_map_id"]),
            "metadata": json.loads(place_row["metadata_json"]),
        }
        persisted_local = {
            "id": str(local_row["map_id"]),
            "location_id": str(local_row["location_id"]),
            "width_units": int(local_row["width_units"]),
            "height_units": int(local_row["height_units"]),
            "settlement": json.loads(local_row["settlement_json"]),
            "metadata": json.loads(local_row["metadata_json"]),
        }
        if (
            persisted_place != derived["place"]
            or persisted_local != derived["local_map"]
        ):
            raise ValueError(
                "founded settlement conflicts with persisted geography"
            )
        upsert_constructed_route_db(
            db, campaign_id,
            {"atlas_id": spec["atlas_id"], **derived["route"]},
            revision=revision, when=when,
        )
        return {
            "status": "replayed", "campaign_id": campaign_id,
            "atlas_id": spec["atlas_id"], "location_id": spec["location_id"],
            **derived,
        }
    timestamp = when.astimezone(timezone.utc).isoformat()
    db.execute("SAVEPOINT wespace_founded_settlement")
    try:
        local = derived["local_map"]
        place = derived["place"]
        db.execute(
            """INSERT INTO spatial_local_maps(
               campaign_id,map_id,atlas_id,location_id,width_units,height_units,
               settlement_json,metadata_json,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (campaign_id, local["id"], spec["atlas_id"], spec["location_id"],
             local["width_units"], local["height_units"],
             _canonical_json(local["settlement"]),
             _canonical_json(local["metadata"]), timestamp),
        )
        db.execute(
            """INSERT INTO spatial_places(
               campaign_id,atlas_id,location_id,x_miles,y_miles,terrain_cell_id,
               biome,local_map_id,metadata_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, spec["atlas_id"], spec["location_id"],
             place["x_miles"], place["y_miles"], place["terrain_cell_id"],
             place["biome"], local["id"], _canonical_json(place["metadata"]),
             timestamp),
        )
        cursor = db.execute(
            """UPDATE locations SET x=?,y=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (
                place["x_miles"], place["y_miles"], timestamp,
                campaign_id, spec["location_id"],
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError("new location disappeared during spatial promotion")
        route_result = upsert_constructed_route_db(
            db, campaign_id,
            {"atlas_id": spec["atlas_id"], **derived["route"]},
            revision=revision, when=when,
        )
        db.execute("RELEASE SAVEPOINT wespace_founded_settlement")
    except Exception:
        db.execute("ROLLBACK TO SAVEPOINT wespace_founded_settlement")
        db.execute("RELEASE SAVEPOINT wespace_founded_settlement")
        raise
    return {
        "status": "created", "campaign_id": campaign_id,
        "atlas_id": spec["atlas_id"], "location_id": spec["location_id"],
        **derived, "digest": route_result["digest"],
    }


def _actor_visible_scene_exit_ids_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    location_id: str,
    *,
    limit: int = 24,
) -> set[str]:
    """Return the bounded exits the existing player-scene projection permits."""

    if actor_kind != "character":
        return set()
    actor = db.execute(
        """SELECT location,status FROM characters
           WHERE campaign_id=? AND id=?""",
        (campaign_id, actor_id),
    ).fetchone()
    if (
        actor is None
        or str(actor["status"] or "") != "alive"
        or str(actor["location"] or "") != location_id
    ):
        return set()
    from .public_visibility import public_location, public_road
    rows = db.execute(
        """SELECT l.to_id,l.metadata_json,p.state_json FROM location_links l
           JOIN locations p ON p.campaign_id=l.campaign_id AND p.id=l.to_id
           WHERE l.campaign_id=? AND l.from_id=?
           ORDER BY l.travel_hours,l.to_id""",
        (campaign_id, location_id),
    )
    visible = set()
    for row in rows:
        if (public_road(engine._loads(row["metadata_json"]))
                and public_location(engine._loads(row["state_json"]))
                and engine._actor_can_enter_location_db(db, campaign_id, actor_kind, actor_id, row["to_id"])):
            visible.add(str(row["to_id"]))
            if len(visible) >= max(1, min(int(limit), 24)):
                break
    return visible


def _actor_known_location_ids_db(
    db: sqlite3.Connection,
    campaign_id: str,
    actor_id: str,
    current_location_id: str,
    *,
    visible_location_ids: Collection[str] = (),
) -> set[str]:
    """Return canonical actor knowledge plus explicitly visible scene exits."""

    known = {current_location_id}
    known.update(
        str(row["location_id"])
        for row in db.execute(
            """SELECT location_id FROM spatial_discoveries
               WHERE campaign_id=? AND viewer_id=?""",
            (campaign_id, actor_id),
        )
    )
    known.update(
        str(location_id)
        for location_id in visible_location_ids
        if isinstance(location_id, str) and location_id
    )
    return known


def preview_actor_travel(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    destination: str,
) -> dict[str, Any]:
    """Project one actor-scoped location journey without reserving or moving.

    The aggregate route is resolved by the same Dijkstra helper used by
    ``actor.move`` action-time planning.  Per-leg details come only from the
    selected ``location_links`` rows, and route metadata is deliberately
    allowlisted rather than returned wholesale.
    """

    from datetime import timedelta

    from .action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES

    max_legs = 64
    campaign_id = engine._clean_id(campaign_id)
    actor_id = engine._clean_id(actor_id)
    destination = engine._clean_id(destination)
    with engine._db() as db:
        actor = engine._get_actor_db(
            db, campaign_id, actor_kind, actor_id
        )
        origin = str(actor["location"])
        route = engine._route_locations_db(
            db,
            campaign_id,
            origin,
            destination,
            actor_kind=actor_kind,
            actor_id=actor_id,
        )
        campaign = db.execute(
            "SELECT world_time,revision FROM campaigns WHERE id=?",
            (campaign_id,),
        ).fetchone()
        if campaign is None:
            raise KeyError(f"unknown campaign: {campaign_id}")

        world_time = str(campaign["world_time"])
        revision = int(campaign["revision"])
        if not route.get("reachable"):
            return {
                "mode": "travel",
                "from": origin,
                "to": destination,
                "reachable": False,
                "travel_supported": False,
                "unavailable_reason": "route_unreachable",
                "world_time": world_time,
                "revision": revision,
                "canonical_route": True,
                "atomic": True,
                "interruptible": False,
                "companion_following": "same_route_subject_to_individual_access",
            }

        travel_hours = float(route.get("travel_hours", 0.0))
        if not math.isfinite(travel_hours) or travel_hours < 0:
            raise ValueError("canonical actor route has invalid travel time")
        default_minutes = int(math.ceil(travel_hours * 60.0))
        within_time_limit = default_minutes <= MAX_PLAYER_TIME_ADVANCE_MINUTES
        path = [str(value) for value in route.get("path") or []]
        hop_count = int(route.get("hops", max(0, len(path) - 1)))
        if not path or path[0] != origin or path[-1] != destination:
            raise ValueError("canonical actor route has invalid endpoints")

        # Location records and graph connectivity are not player knowledge.
        # Reuse the actor-known relation used by action references and spatial
        # map projection: current/discovered locations plus the bounded exits
        # the existing player-scene projection makes directly selectable.
        # Access remains independently enforced by the canonical actor-scoped
        # route helper above.
        visible_exit_ids = _actor_visible_scene_exit_ids_db(
            engine,
            db,
            campaign_id,
            actor_kind,
            actor_id,
            origin,
        )
        actor_known = _actor_known_location_ids_db(
            db,
            campaign_id,
            actor_id,
            origin,
            visible_location_ids=visible_exit_ids,
        )
        route_detail_bounded = len(path) <= max_legs + 1
        route_detail_known = all(location_id in actor_known for location_id in path)
        path_complete = route_detail_bounded and route_detail_known
        disclosed_path = (
            path
            if path_complete
            else ([origin] if origin == destination else [origin, destination])
        )
        disclosed_legs: list[dict[str, Any]] = []
        crossing_budget = 64
        measured_distance = 0.0
        distance_complete = route_detail_bounded
        selected_leg_hours = 0.0
        selected_path = path[: max_legs + 1]
        for from_id, to_id in pairwise(selected_path):
            row = db.execute(
                """SELECT travel_hours,road_quality,metadata_json
                   FROM location_links
                   WHERE campaign_id=? AND from_id=? AND to_id=?""",
                (campaign_id, from_id, to_id),
            ).fetchone()
            if row is None:
                raise ValueError("canonical actor route lost a selected leg")
            leg_hours = float(row["travel_hours"])
            if not math.isfinite(leg_hours) or leg_hours < 0:
                raise ValueError("canonical actor route leg has invalid travel time")
            selected_leg_hours += leg_hours
            road_quality = str(row["road_quality"])[:80]
            metadata = json.loads(row["metadata_json"] or "{}")
            leg_distance: float | None = None
            interior_connection = False
            if isinstance(metadata, Mapping):
                distance = metadata.get("distance_miles")
                if (
                    isinstance(distance, (int, float))
                    and not isinstance(distance, bool)
                    and math.isfinite(float(distance))
                    and float(distance) >= 0
                ):
                    leg_distance = float(distance)
                construction_interior = metadata.get("construction_interior")
                if (
                    leg_distance is None
                    and leg_hours == 0.0
                    and road_quality == "interior"
                    and isinstance(construction_interior, Mapping)
                    and construction_interior.get("version")
                    == "WECONSTRUCT-INTERIOR-1.0"
                    and isinstance(construction_interior.get("receipt_id"), str)
                    and bool(construction_interior.get("receipt_id"))
                    and isinstance(construction_interior.get("project_id"), str)
                    and bool(construction_interior.get("project_id"))
                    and isinstance(
                        construction_interior.get("parent_location_id"), str
                    )
                    and isinstance(
                        construction_interior.get("interior_location_id"), str
                    )
                    and {
                        construction_interior.get("parent_location_id"),
                        construction_interior.get("interior_location_id"),
                    }
                    == {from_id, to_id}
                    and construction_interior.get("parent_location_id")
                    != construction_interior.get("interior_location_id")
                ):
                    leg_distance = 0.0
                    interior_connection = True
            if leg_distance is None:
                distance_complete = False
            else:
                measured_distance += leg_distance

            # If either endpoint remains unknown, omit the entire identifying
            # leg.  In particular, do not leak route ids, crossing counts, or
            # the existence of a private/undiscovered intermediate location.
            if from_id not in actor_known or to_id not in actor_known:
                continue
            leg: dict[str, Any] = {
                "from": from_id,
                "to": to_id,
                "travel_hours": leg_hours,
                "road_quality": road_quality,
            }
            from .travel_terms import TERRAINS, ROUTE_KINDS
            if isinstance(metadata, Mapping):
                for key, known in (("terrain", TERRAINS), ("route_kind", ROUTE_KINDS)):
                    if isinstance(metadata.get(key), str) and metadata[key] in known:
                        leg[key] = metadata[key]
            if leg_distance is not None:
                leg["distance_miles"] = leg_distance
            if interior_connection:
                leg["interior_connection"] = True
            if isinstance(metadata, Mapping):
                route_id = metadata.get("spatial_route_id")
                if isinstance(route_id, str) and _ID_RE.fullmatch(route_id):
                    leg["spatial_route_id"] = route_id
                transport_mode = metadata.get("transport_mode")
                if isinstance(transport_mode, str) and transport_mode in {
                    "road", "mixed"
                }:
                    leg["transport_mode"] = transport_mode
                raw_crossings = metadata.get("crossings")
                if isinstance(raw_crossings, list):
                    crossings: list[dict[str, Any]] = []
                    for raw in raw_crossings[:crossing_budget]:
                        if not isinstance(raw, Mapping):
                            continue
                        kind = raw.get("kind")
                        structure = raw.get("structure")
                        start_index = raw.get("start_index")
                        end_index = raw.get("end_index")
                        if (
                            isinstance(kind, str)
                            and kind in {"open_water", "lake", "river"}
                            and isinstance(structure, str)
                            and structure in {"ferry", "bridge"}
                            and isinstance(start_index, int)
                            and not isinstance(start_index, bool)
                            and isinstance(end_index, int)
                            and not isinstance(end_index, bool)
                            and 0 <= start_index <= end_index <= MAX_ROUTE_POINTS
                        ):
                            crossings.append(
                                {
                                    "kind": kind,
                                    "structure": structure,
                                    "start_index": start_index,
                                    "end_index": end_index,
                                }
                            )
                            crossing_budget -= 1
                    if crossings:
                        leg["crossings"] = crossings
                    if len(raw_crossings) > len(crossings):
                        leg["crossings_truncated"] = True
            disclosed_legs.append(leg)

        if route_detail_bounded and not math.isclose(
            selected_leg_hours, travel_hours, rel_tol=1e-9, abs_tol=1e-9
        ):
            raise ValueError("canonical actor route time does not match selected legs")

        from .travel_terms import journey_db
        quote = journey_db(engine, db, campaign_id, actor_id, route) if actor_kind == "character" else {}
        result: dict[str, Any] = {
            **quote,
            "mode": "travel",
            "from": origin,
            "to": destination,
            "reachable": True,
            "travel_supported": bool(quote["pace_options"]) if quote else within_time_limit,
            "travel_hours": travel_hours,
            "default_minutes": default_minutes,
            "hops": hop_count,
            "path": disclosed_path,
            "path_complete": path_complete,
            "legs": disclosed_legs,
            "legs_truncated": not path_complete,
            "distance_miles": measured_distance if distance_complete else None,
            "distance_complete": distance_complete,
            "world_time": world_time,
            "revision": revision,
            "canonical_route": True,
            "atomic": True,
            "interruptible": False,
            "companion_following": "same_route_subject_to_individual_access",
        }
        if not path_complete:
            result["route_detail"] = "partially_undiscovered"
        if not distance_complete:
            result["distance_unavailable_reason"] = (
                "route_detail_truncated"
                if not route_detail_bounded
                else "selected_route_has_unmeasured_leg"
            )
        if quote.get("navigation") == "lost" and not result["travel_supported"]:
            result["unavailable_reason"] = "scout_to_regain_bearings"
        elif quote and not quote["access_allowed"]:
            result["unavailable_reason"] = "route_access_required"
        elif not within_time_limit and not result["travel_supported"]:
            result["unavailable_reason"] = "route_exceeds_turn_time_limit"
        elif quote and not quote["pace_options"]:
            result["unavailable_reason"] = "no_available_travel_mode"
        elif quote and not any(o["pace"] == "walk" for o in quote["pace_options"]):
            result["pace_required"] = True
        else:
            try:
                departure = datetime.fromisoformat(world_time)
                if departure.tzinfo is not None:
                    result["projected_arrival_world_time"] = (
                        departure + timedelta(minutes=default_minutes)
                    ).isoformat()
            except (TypeError, ValueError, OverflowError):
                pass
        return result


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
