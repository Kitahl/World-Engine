"""Independent seeded differential review for request-local LOD routing."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from world_engine import WorldEngine


def _seed_graph(engine: WorldEngine, campaign_id: str, seed: int) -> None:
    engine.ensure_campaign(campaign_id, campaign_id)
    nodes = [f"n{index:02d}" for index in range(12)]
    rng = random.Random(seed)
    weights = (0.0, 0.5, 1.0, 1.0, 2.25)
    edges = {
        ("n00", "n01"): 0.0,
        ("n00", "n02"): 0.0,
        ("n01", "n03"): 1.0,
        ("n02", "n03"): 1.0,
        ("n04", "n05"): 0.5,
    }
    # Keep n11 isolated and generate only directed edges among n00..n10.
    for source in nodes[:-1]:
        for target in nodes[:-1]:
            if source != target and rng.random() < 0.16:
                edges.setdefault((source, target), rng.choice(weights))
    now = engine._now()
    with engine._write_db() as db:
        db.executemany(
            "INSERT INTO locations(campaign_id,id,name,region,updated_at) "
            "VALUES(?,?,?,?,?)",
            [
                (campaign_id, node, node.upper(), f"r{index % 3}", now)
                for index, node in enumerate(nodes)
            ],
        )
        db.executemany(
            "INSERT INTO location_links("
            "campaign_id,from_id,to_id,travel_hours,road_quality,metadata_json,updated_at"
            ") VALUES(?,?,?,?,?,?,?)",
            [
                (campaign_id, source, target, weight, "road", "{}", now)
                for (source, target), weight in sorted(edges.items())
            ],
        )


def _unreachable(origin: str, destination: str) -> dict[str, Any]:
    return {
        "from": origin,
        "to": destination,
        "reachable": False,
        "travel_hours": None,
        "hops": None,
        "path": [],
    }


def _legacy_lod(
    engine: WorldEngine, db: Any, campaign_id: str, origin: str
) -> list[dict[str, Any]]:
    locations = [
        dict(row)
        for row in db.execute(
            "SELECT id,name,region FROM locations WHERE campaign_id=? ORDER BY id",
            (campaign_id,),
        ).fetchall()
    ]
    origin_region = next(
        (row["region"] for row in locations if row["id"] == origin), None
    )
    result = []
    for location in locations:
        route = engine._route_locations_db(
            db, campaign_id, origin, str(location["id"])
        )
        hops = route["hops"]
        if location["id"] == origin or (hops is not None and hops <= 1):
            tier = "near"
        elif location["region"] == origin_region or (
            hops is not None and hops <= 3
        ):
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


def test_seeded_single_source_routes_match_legacy_for_every_origin_and_destination(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "seeded-routes.sqlite3")
    for seed in range(6):
        campaign_id = f"c{seed}"
        _seed_graph(engine, campaign_id, seed)
        with engine._db() as db:
            destinations = [
                str(row["id"])
                for row in db.execute(
                    "SELECT id FROM locations WHERE campaign_id=? ORDER BY id",
                    (campaign_id,),
                ).fetchall()
            ]
            for origin in destinations:
                indexed = engine._routes_from_origin_db(db, campaign_id, origin)
                for destination in destinations:
                    expected = engine._route_locations_db(
                        db, campaign_id, origin, destination
                    )
                    assert indexed.get(
                        destination, _unreachable(origin, destination)
                    ) == expected
                assert engine._lod_tiers_db(
                    db, campaign_id, origin
                ) == _legacy_lod(engine, db, campaign_id, origin)


def test_empty_campaign_retains_empty_lod_result_for_unknown_origin(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "empty-routes.sqlite3")
    engine.ensure_campaign("empty", "Empty")
    with engine._db() as db:
        assert engine._lod_tiers_db(db, "empty", "not-a-location") == []
