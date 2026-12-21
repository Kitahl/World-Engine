"""Differential and bounded-query coverage for request-local LOD routing."""

from __future__ import annotations

# ruff: noqa: I001 - world_engine must import before pytest/sqlite in this repository.

import heapq
import time
from pathlib import Path
from typing import Any

from world_engine import WorldEngine

import pytest


class _CountingDb:
    def __init__(self, db: Any):
        self.db = db
        self.location_link_queries = 0

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> Any:
        if "FROM location_links" in sql:
            self.location_link_queries += 1
        return self.db.execute(sql, parameters)


def _legacy_route(db: Any, campaign_id: str, from_id: str, to_id: str) -> dict[str, Any]:
    """The pre-optimization per-destination route behavior, copied as oracle."""
    if from_id == to_id:
        return {
            "from": from_id,
            "to": to_id,
            "reachable": True,
            "travel_hours": 0.0,
            "hops": 0,
            "path": [from_id],
        }
    rows = db.execute(
        "SELECT from_id,to_id,travel_hours FROM location_links WHERE campaign_id=? ORDER BY from_id,to_id",
        (campaign_id,),
    ).fetchall()
    adjacency: dict[str, list[tuple[str, float]]] = {}
    for row in rows:
        adjacency.setdefault(str(row["from_id"]), []).append(
            (str(row["to_id"]), float(row["travel_hours"]))
        )
    queue = [(0.0, 0, from_id, [from_id])]
    best = {from_id: 0.0}
    while queue:
        hours, hops, node, path = heapq.heappop(queue)
        if node == to_id:
            return {
                "from": from_id,
                "to": to_id,
                "reachable": True,
                "travel_hours": hours,
                "hops": hops,
                "path": path,
            }
        if hours != best.get(node):
            continue
        for nxt, weight in adjacency.get(node, []):
            next_hours = hours + weight
            if next_hours < best.get(nxt, float("inf")):
                best[nxt] = next_hours
                heapq.heappush(queue, (next_hours, hops + 1, nxt, path + [nxt]))
    return {
        "from": from_id,
        "to": to_id,
        "reachable": False,
        "travel_hours": None,
        "hops": None,
        "path": [],
    }


def _legacy_lod(db: Any, campaign_id: str, origin: str) -> list[dict[str, Any]]:
    locations = [
        dict(row)
        for row in db.execute(
            "SELECT id,name,region FROM locations WHERE campaign_id=? ORDER BY id",
            (campaign_id,),
        ).fetchall()
    ]
    origin_region = next((row["region"] for row in locations if row["id"] == origin), None)
    result = []
    for location in locations:
        route = _legacy_route(db, campaign_id, origin, str(location["id"]))
        hops = route["hops"]
        if location["id"] == origin or (hops is not None and hops <= 1):
            tier = "near"
        elif location["region"] == origin_region or (hops is not None and hops <= 3):
            tier = "mid"
        else:
            tier = "far"
        result.append(
            {
                "location_id": location["id"],
                "name": location["name"],
                "tier": tier,
                "travel_hours": route["travel_hours"],
                "hops": hops,
            }
        )
    return result


def _seed_locations_and_links(
    engine: WorldEngine,
    campaign_id: str,
    locations: list[tuple[str, str]],
    links: list[tuple[str, str, float]],
) -> None:
    engine.ensure_campaign(campaign_id, campaign_id)
    now = engine._now()
    with engine._write_db() as db:
        db.executemany(
            "INSERT INTO locations(campaign_id,id,name,region,updated_at) VALUES(?,?,?,?,?)",
            [(campaign_id, location_id, location_id.upper(), region, now) for location_id, region in locations],
        )
        db.executemany(
            """INSERT INTO location_links(
                   campaign_id,from_id,to_id,travel_hours,road_quality,metadata_json,updated_at
               ) VALUES(?,?,?,?,?,?,?)""",
            [
                (campaign_id, from_id, to_id, hours, "road", "{}", now)
                for from_id, to_id, hours in links
            ],
        )


def test_lod_single_source_matches_legacy_on_ties_zero_weights_directed_and_disconnected(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "routes.sqlite3")
    _seed_locations_and_links(
        engine,
        "c",
        [("a", "north"), ("b", "north"), ("c", "south"), ("d", "south"), ("e", "far"), ("z", "far")],
        [
            ("a", "b", 0.0),
            ("a", "c", 0.0),
            ("b", "d", 1.0),
            ("c", "d", 1.0),
            ("d", "e", 0.0),
        ],
    )
    with engine._db() as db:
        expected = _legacy_lod(db, "c", "a")
        actual = engine._lod_tiers_db(db, "c", "a")
        routes = engine._routes_from_origin_db(db, "c", "a")

    assert actual == expected
    assert routes["a"] == _legacy_route_for("a", "a")
    assert routes["d"] == _legacy_route_for("a", "d", ["a", "b", "d"], 1.0, 2)
    assert next(row for row in actual if row["location_id"] == "z") == {
        "location_id": "z",
        "name": "Z",
        "tier": "far",
        "travel_hours": None,
        "hops": None,
    }
    assert "a" not in routes.get("e", {}).get("path", [])[1:]


def _legacy_route_for(
    origin: str,
    destination: str,
    path: list[str] | None = None,
    travel_hours: float = 0.0,
    hops: int = 0,
) -> dict[str, Any]:
    return {
        "from": origin,
        "to": destination,
        "reachable": True,
        "travel_hours": travel_hours,
        "hops": hops,
        "path": path or [origin],
    }


def test_lod_uses_current_transaction_and_campaign_only(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "transaction.sqlite3")
    _seed_locations_and_links(
        engine,
        "c",
        [("a", "north"), ("b", "south"), ("z", "far")],
        [("a", "b", 9.0)],
    )
    _seed_locations_and_links(
        engine,
        "other",
        [("a", "elsewhere"), ("b", "elsewhere")],
        [("a", "b", 1.0)],
    )
    with engine._write_db() as db:
        before = engine._lod_tiers_db(db, "c", "a")
        db.execute(
            "UPDATE location_links SET travel_hours=2.0 WHERE campaign_id='c' AND from_id='a' AND to_id='b'"
        )
        current = engine._lod_tiers_db(db, "c", "a")
        assert current == _legacy_lod(db, "c", "a")
        assert before != current
    with engine._db() as db:
        current = engine._lod_tiers_db(db, "c", "a")
        other = engine._lod_tiers_db(db, "other", "a")
        assert current == _legacy_lod(db, "c", "a")
        assert other == _legacy_lod(db, "other", "a")
    assert next(row for row in current if row["location_id"] == "b")["travel_hours"] == 2.0
    assert next(row for row in other if row["location_id"] == "b")["travel_hours"] == 1.0


@pytest.mark.parametrize("node_count", [32, 128, 512])
def test_lod_single_source_query_bound_and_modest_benchmark(
    tmp_path: Path, node_count: int
) -> None:
    engine = WorldEngine(tmp_path / f"chain-{node_count}.sqlite3")
    locations = [(f"n{index:03d}", "chain") for index in range(node_count)]
    links = [
        (f"n{index:03d}", f"n{index + 1:03d}", 1.0)
        for index in range(node_count - 1)
    ]
    _seed_locations_and_links(engine, "c", locations, links)
    with engine._db() as db:
        old_db = _CountingDb(db)
        old_started = time.perf_counter()
        expected = _legacy_lod(old_db, "c", "n000")
        old_elapsed = time.perf_counter() - old_started

        new_db = _CountingDb(db)
        new_started = time.perf_counter()
        actual = engine._lod_tiers_db(new_db, "c", "n000")
        new_elapsed = time.perf_counter() - new_started

    assert actual == expected
    assert old_db.location_link_queries == node_count - 1
    assert new_db.location_link_queries == 1
    print(
        f"route-index nodes={node_count} legacy_queries={old_db.location_link_queries} "
        f"single_source_queries={new_db.location_link_queries} "
        f"legacy_seconds={old_elapsed:.9f} single_source_seconds={new_elapsed:.9f}"
    )
    assert new_elapsed < old_elapsed, (
        f"single-source route benchmark regressed at {node_count}: "
        f"new={new_elapsed:.6f}s old={old_elapsed:.6f}s"
    )
