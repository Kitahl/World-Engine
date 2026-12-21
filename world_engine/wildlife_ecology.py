"""Daily behavior for explicitly authored wildlife and wild plant communities."""

from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from .environment import EnvironmentKernel
from .public_visibility import is_publicly_visible, public_location


_ACTIVITY_RETENTION_DAYS = 7

WILDLIFE_ECOLOGY_SCHEMA = """
CREATE TABLE IF NOT EXISTS wildlife_ecology_days (
    campaign_id TEXT NOT NULL,
    day TEXT NOT NULL,
    PRIMARY KEY(campaign_id,day),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS wildlife_ecology_activity (
    campaign_id TEXT NOT NULL,
    day TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    behavior TEXT NOT NULL,
    resource_id TEXT,
    qty REAL,
    nest_days INTEGER,
    PRIMARY KEY(campaign_id,day,npc_id,behavior),
    FOREIGN KEY(campaign_id,day) REFERENCES wildlife_ecology_days(campaign_id,day) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_wildlife_ecology_activity_location
    ON wildlife_ecology_activity(campaign_id,day,location_id,npc_id);
"""


_VEGETATION_FILTER = """CASE WHEN json_valid(r.metadata_json) THEN
    json_type(r.metadata_json, '$.vegetation')='object'
    AND json_type(r.metadata_json, '$.wilderness_observable')='true'
    AND json_type(r.metadata_json, '$.crop_profile_v1') IS NULL
    AND json_type(r.metadata_json, '$.wilderness_aggregate_wildlife') IS NOT 'true'
    ELSE 0 END"""


def has_vegetation_db(db: sqlite3.Connection, campaign_id: str) -> bool:
    return db.execute(
        f"SELECT 1 FROM resource_nodes r WHERE r.campaign_id=? AND {_VEGETATION_FILTER} LIMIT 1",
        (campaign_id,),
    ).fetchone() is not None


def _vegetation(metadata):
    profile = metadata.get("vegetation")
    if not isinstance(profile, dict):
        return None
    capacity = profile.get("capacity")
    period = profile.get("stage_days", 30)
    elapsed = profile.get("elapsed_days", 0)
    counts = [profile.get(key, 0) for key in ("seedlings", "saplings", "mature_plants")]
    if (type(capacity) is not int or not 1 <= capacity <= 1_000_000
            or type(period) is not int or not 1 <= period <= 36_500
            or type(elapsed) is not int or not 0 <= elapsed < period
            or any(type(n) is not int or n < 0 for n in counts) or sum(counts) > capacity):
        return None
    return capacity, period, elapsed, *counts


def _grow_vegetation_db(engine, db, campaign_id):
    # Plants occupy growing space, distinct from units of fruit or timber.
    # Only the normal resource economy can replenish harvestable goods.
    rows = db.execute(
        f"""SELECT r.id,r.metadata_json FROM resource_nodes r
            WHERE r.campaign_id=? AND {_VEGETATION_FILTER} ORDER BY r.id""", (campaign_id,),
    ).fetchall()
    for row in rows:
        metadata = engine._loads(row["metadata_json"])
        state = _vegetation(metadata)
        if state is None:
            continue
        capacity, period, elapsed, seedlings, saplings, mature = state
        if mature == capacity or not (seedlings or saplings or mature):
            continue
        profile = metadata["vegetation"]
        profile["elapsed_days"] = (elapsed + 1) % period
        if not profile["elapsed_days"]:
            # Only adults present at the start of this interval can set seed.
            free = capacity - seedlings - saplings - mature
            profile.update(seedlings=min(mature, free), saplings=seedlings,
                           mature_plants=mature + saplings)
        db.execute(
            "UPDATE resource_nodes SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (engine._dumps(metadata), engine._now(), campaign_id, row["id"]),
        )


def public_vegetation_db(engine, db, campaign_id, location_id):
    result = []
    for row in db.execute(
        f"""SELECT r.id,r.metadata_json,d.name,d.metadata_json AS item_metadata,l.state_json
            FROM resource_nodes r JOIN item_defs d ON d.campaign_id=r.campaign_id AND d.id=r.item_id
            JOIN locations l ON l.campaign_id=r.campaign_id AND l.id=r.location_id
            WHERE r.campaign_id=? AND r.location_id=? AND {_VEGETATION_FILTER} ORDER BY r.id""",
        (campaign_id, location_id),
    ):
        metadata = engine._loads(row["metadata_json"])
        state = _vegetation(metadata)
        if (state is None or not is_publicly_visible(metadata)
                or not is_publicly_visible(metadata["vegetation"])
                or not is_publicly_visible(engine._loads(row["item_metadata"]))
                or not public_location(engine._loads(row["state_json"]))):
            continue
        capacity, _, _, seedlings, saplings, mature = state
        # Young woody growth replaces grass before a mature canopy dominates.
        stage = "grassland"
        if 2 * mature >= capacity:
            stage = "woodland"
        elif 3 * (saplings + mature) >= capacity:
            stage = "scrub"
        result.append(dict(resource_id=row["id"], name=row["name"], stage=stage,
                           seedlings=seedlings, saplings=saplings, mature_plants=mature))
        if len(result) == 50:
            break
    return result


def _stock_db(engine: Any, db: sqlite3.Connection, campaign_id: str, location_id: str,
              stock_id: str, *, prey: bool = False) -> tuple[sqlite3.Row, bool] | None:
    row = db.execute(
        """SELECT r.qty,r.metadata_json,d.metadata_json AS item_metadata
           FROM resource_nodes r JOIN item_defs d ON d.campaign_id=r.campaign_id AND d.id=r.item_id
           WHERE r.campaign_id=? AND r.location_id=? AND r.id=?""",
        (campaign_id, location_id, stock_id),
    ).fetchone()
    if row is None or not math.isfinite(row["qty"]) or row["qty"] < 0:
        return None
    metadata = engine._loads(row["metadata_json"])
    if not isinstance(metadata, dict) or "crop_profile_v1" in metadata:
        return None
    aggregate = metadata.get("wilderness_aggregate_wildlife") is True
    if not aggregate and (prey or metadata.get("wilderness_observable") is not True):
        return None
    return row, is_publicly_visible(metadata) and is_publicly_visible(engine._loads(row["item_metadata"]))


def _public_step_db(engine: Any, db: sqlite3.Connection, campaign_id: str, npc_id: str,
                    origin: str, destination: str) -> bool:
    link = db.execute(
        """SELECT ll.metadata_json, a.state_json AS origin, b.state_json AS destination
           FROM location_links ll
           JOIN locations a ON a.campaign_id=ll.campaign_id AND a.id=ll.from_id
           JOIN locations b ON b.campaign_id=ll.campaign_id AND b.id=ll.to_id
           WHERE ll.campaign_id=? AND ll.from_id=? AND ll.to_id=? AND ll.travel_hours<=24""",
        (campaign_id, origin, destination),
    ).fetchone()
    return bool(
        link and is_publicly_visible(engine._loads(link["metadata_json"]))
        and public_location(engine._loads(link["origin"]))
        and public_location(engine._loads(link["destination"]))
        and engine._actor_can_enter_location_db(db, campaign_id, "npc", npc_id, destination)
    )


def _movement_db(engine: Any, db: sqlite3.Connection, campaign_id: str, npc_id: str,
                 location_id: str, profile: dict[str, Any], season: str) -> tuple[str, str] | None:
    migration = profile.get("migration")
    destination = migration.get(season) if isinstance(migration, dict) else None
    if isinstance(destination, str) and destination:
        if destination != location_id and _public_step_db(engine, db, campaign_id, npc_id, location_id, destination):
            return destination, "migrated"
        return None

    # A nesting animal remains at the authored nest site during its nesting season.
    if profile.get("nest_location") == location_id and profile.get("nest_season") == season:
        return None
    territory = profile.get("territory")
    if not isinstance(territory, list) or not all(isinstance(place, str) for place in territory):
        return None
    if location_id not in territory:
        return None
    places = list(dict.fromkeys(territory))
    offset = places.index(location_id)
    for destination in places[offset + 1:] + places[:offset]:
        if _public_step_db(engine, db, campaign_id, npc_id, location_id, destination):
            return destination, "territorial_patrol"
    return None


def step_wildlife_ecology_db(engine: Any, db: sqlite3.Connection, campaign_id: str, *,
                             when: datetime, revision: int) -> None:
    """Commit one canonical wildlife day in the scheduler's transaction."""
    calendar_day = when.astimezone(timezone.utc).date()
    day_index = calendar_day.toordinal()
    day = calendar_day.isoformat()
    previous_day = date.fromordinal(max(1, day_index - 1)).isoformat()
    animals = db.execute(
        """SELECT n.id,n.location,n.stats_json FROM npcs n WHERE n.campaign_id=? AND n.status='alive' AND n.hp>0
           AND NOT EXISTS(SELECT 1 FROM creature_state c WHERE c.campaign_id=n.campaign_id
                          AND c.actor_kind='npc' AND c.actor_id=n.id)
           AND NOT EXISTS(SELECT 1 FROM ownership o WHERE o.campaign_id=n.campaign_id
                          AND o.asset_kind='animal' AND o.asset_id=n.id)
           AND CASE WHEN json_valid(n.stats_json) THEN
               json_type(stats_json,'$.wilderness_creature')='true'
               AND json_type(stats_json,'$.wildlife_ecology')='object' ELSE 0 END
           ORDER BY id""",
        (campaign_id,),
    ).fetchall()
    if not db.execute(
        "INSERT OR IGNORE INTO wildlife_ecology_days(campaign_id,day) VALUES(?,?)", (campaign_id, day),
    ).rowcount:
        return
    oldest_day = date.fromordinal(max(1, day_index - _ACTIVITY_RETENTION_DAYS + 1)).isoformat()
    db.execute("DELETE FROM wildlife_ecology_days WHERE campaign_id=? AND day<?", (campaign_id, oldest_day))
    _grow_vegetation_db(engine, db, campaign_id)
    if not animals:
        return

    def record(npc_id, location_id, behavior, *, resource_id=None, qty=None, nest_days=None):
        db.execute(
            """INSERT INTO wildlife_ecology_activity
               (campaign_id,day,npc_id,location_id,behavior,resource_id,qty,nest_days) VALUES(?,?,?,?,?,?,?,?)""",
            (campaign_id, day, npc_id, location_id, behavior, resource_id, qty, nest_days),
        )

    combatants = {row[0] for row in db.execute(
        """SELECT json_extract(p.value,'$.id') FROM combats c, json_each(c.participants_json) p
           WHERE c.campaign_id=? AND c.status='active' AND json_extract(p.value,'$.kind')='npc'""",
        (campaign_id,),
    )}
    environment = EnvironmentKernel(engine)
    visible_consumers = set()
    # Rotate the first opportunity as days pass so ID order does not decide every meal.
    offset = day_index % len(animals)
    for animal in animals[offset:] + animals[:offset]:
        npc_id, location_id = animal["id"], animal["location"]
        if npc_id in combatants:
            continue
        stats = engine._loads(animal["stats_json"])
        profile = stats["wildlife_ecology"]
        visible = is_publicly_visible(stats)
        season = environment.season_for_time_db(db, campaign_id, when, scope_type="location", scope_id=location_id)
        # This public ecology seam does not publish movement events for concealed animals.
        movement = _movement_db(engine, db, campaign_id, npc_id, location_id, profile, season) if visible else None
        if movement:
            location_id, behavior = movement
            engine._move_actor_db(
                db, campaign_id, "npc", npc_id, location_id, reason="Autonomous wildlife movement",
                revision=revision, world_time=when.isoformat(),
            )
            record(npc_id, location_id, behavior)
            season = environment.season_for_time_db(db, campaign_id, when, scope_type="location", scope_id=location_id)
        if profile.get("nest_location") == location_id and profile.get("nest_season") == season:
            prior = db.execute(
                """SELECT nest_days FROM wildlife_ecology_activity WHERE campaign_id=? AND day=? AND npc_id=?
                   AND location_id=? AND behavior='nested'""",
                (campaign_id, previous_day, npc_id, location_id),
            ).fetchone()
            record(npc_id, location_id, "nested", nest_days=(prior["nest_days"] if prior else 0) + 1)

        prey_id, food_id = profile.get("prey_resource_id"), profile.get("food_resource_id")
        resource_id = prey_id or food_id
        if not isinstance(resource_id, str) or not resource_id or (prey_id and food_id):
            continue
        stock = _stock_db(engine, db, campaign_id, location_id, resource_id, prey=bool(prey_id))
        if stock is None:
            continue
        node, public_stock = stock
        if node["qty"] < 1:
            behavior = "competed" if public_stock and resource_id in visible_consumers else "food_scarce"
            record(npc_id, location_id, behavior, resource_id=resource_id, qty=0)
            continue
        db.execute(
            "UPDATE resource_nodes SET qty=qty-1,updated_at=? WHERE campaign_id=? AND id=?",
            (engine._now(), campaign_id, resource_id),
        )
        if visible and public_stock:
            visible_consumers.add(resource_id)
        record(npc_id, location_id, "hunted" if prey_id else "fed", resource_id=resource_id, qty=1)


def public_wildlife_behavior_db(engine: Any, db: sqlite3.Connection, campaign_id: str, location_id: str,
                                creatures: list[dict[str, str]], *, world_time: str) -> list[dict[str, Any]]:
    """Project only present visible individuals and currently public local resources."""
    names = {actor["npc_id"]: actor["name"] for actor in creatures}
    timestamp = datetime.fromisoformat(world_time)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    day = timestamp.astimezone(timezone.utc).date().isoformat()
    result = []
    for row in db.execute(
        """SELECT npc_id,behavior,resource_id,qty,nest_days FROM wildlife_ecology_activity
           WHERE campaign_id=? AND day=? AND location_id=? ORDER BY npc_id,behavior""",
        (campaign_id, day, location_id),
    ):
        if row["npc_id"] not in names:
            continue
        entry = {"npc_id": row["npc_id"], "name": names[row["npc_id"]], "behavior": row["behavior"]}
        if row["resource_id"]:
            stock = _stock_db(engine, db, campaign_id, location_id, row["resource_id"])
            if stock is None or not stock[1]:
                continue
            entry.update(resource_id=row["resource_id"], qty=row["qty"])
        if row["nest_days"] is not None:
            entry["nest_days"] = row["nest_days"]
        result.append(entry)
    return result
