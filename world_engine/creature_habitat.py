"""Local resources, weather, trails and movement for an individual creature."""
from __future__ import annotations

import math
from datetime import timedelta

from .agency import _utc
from .economy import EconomyKernel
from .item_constraints import validate_inventory_quantity_db
from .player_survival import PlayerSurvivalKernel
from .player_wilderness import gathering_methods
from .public_visibility import is_publicly_visible, public_location, public_road
from .wildlife_ecology import _stock_db


def site(b):
    row = b.db.execute("SELECT state_json FROM locations WHERE campaign_id=? AND id=?",
                       (b.cid, b.location)).fetchone()
    state = b.engine._loads(row[0]) if row else None
    return state if public_location(state) else None


def _weather_at(db, cid, location):
    row = db.execute("""SELECT condition,severity,temperature_c FROM environment_weather
        WHERE campaign_id=? AND ((scope_type='location' AND scope_id=?) OR scope_type='world')
        ORDER BY scope_type,generated_world_time DESC LIMIT 1""", (cid, location)).fetchone()
    if row:
        condition = row["condition"]
        thermal = max(0, -5 - row["temperature_c"], row["temperature_c"] - 35)
        stress = max(thermal * 4, row["severity"] * 100)
    else:
        condition = db.execute("SELECT weather FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
        stress = 0
    wet = any(word in condition.lower() for word in ("rain", "storm", "snow", "flood"))
    return wet, min(100, max(stress, 40 if wet else 0))


def weather(b):
    wet, stress = _weather_at(b.db, b.cid, b.location)
    return wet, max(0, stress - b.profile["thermal_tolerance"])


def weather_signs(db, cid, when):
    """Weather changes the trail itself, including when the observer is away."""
    db.execute("""DELETE FROM creature_signs WHERE campaign_id=? AND sign!='territory'
                  AND world_time<=?""", (cid, (when - timedelta(hours=24)).isoformat()))
    locations = db.execute("""SELECT DISTINCT location_id FROM creature_signs
                              WHERE campaign_id=? AND sign='trail'""", (cid,)).fetchall()
    for (location,) in locations:
        if _weather_at(db, cid, location)[0]:
            db.execute("""UPDATE creature_signs SET sign='washed'
                          WHERE campaign_id=? AND location_id=? AND sign='trail'""", (cid, location))


def exits(b):
    if not b.mobile:
        return {}
    pace = 2 if b.injured or b.stage != "adult" else 1
    result = {}
    for row in b.db.execute("""SELECT l.to_id,l.metadata_json,d.state_json,l.travel_hours FROM location_links l
            JOIN locations d ON d.campaign_id=l.campaign_id AND d.id=l.to_id
            WHERE l.campaign_id=? AND l.from_id=? AND l.travel_hours>0 AND l.travel_hours<=?
            ORDER BY l.travel_hours,l.to_id LIMIT 32""", (b.cid, b.location, 10000)):
        dest = b.engine._loads(row["state_json"])
        link = b.engine._loads(row["metadata_json"])
        if not public_road(link) or not public_location(dest) or row["to_id"] == b.location:
            continue
        # Individuals have no operator to pay a toll, produce a permit or
        # board a vehicle. Apply the same free-road test at every review.
        toll = link.get("travel_toll_gp", 0)
        if (type(toll) is not int or toll != 0 or link.get("travel_closed")
                or link.get("travel_modes_only") or "travel_permit_item" in link
                or dest.get("travel_closed")):
            continue
        water = link.get("terrain") == "water" or link.get("route_kind") in ("river", "sea")
        terrain = dest.get("creature_terrain", "land")
        # A local pond or roost is not evidence of a waterway or flight
        # corridor. An unmarked road requires land mobility at every review.
        crossing = link.get("creature_terrain", "water" if water else "land")
        modes = b.profile["terrain"]
        if terrain not in modes or (crossing not in modes and not (crossing == "water" and "air" in modes)):
            continue
        if b.engine._actor_can_enter_location_db(b.db, *b.key, row["to_id"]):
            result[row["to_id"]] = (dest, math.ceil(row["travel_hours"] * pace), row["travel_hours"])
    return result


def sign(b, kind, destination=None):
    if kind == "territory":
        b.db.execute("""DELETE FROM creature_signs WHERE campaign_id=? AND actor_kind=?
            AND actor_id=? AND sign='territory'""", b.key)
        b.state["territory"] = b.location
        b.state["marked_age"] = b.age
    else:
        b.db.execute("""DELETE FROM creature_signs WHERE campaign_id=? AND actor_kind=?
            AND actor_id=? AND location_id=? AND sign='washed'""", (*b.key, b.location))
    b.db.execute("""INSERT OR REPLACE INTO creature_signs
        (campaign_id,location_id,actor_kind,actor_id,sign,destination,world_time) VALUES(?,?,?,?,?,?,?)""",
                 (b.cid, b.location, b.kind, b.aid, kind, destination, b.when.isoformat()))


def scents(b, routes, wet):
    """Only a local sign can disclose a trail. Never query the destination's occupants."""
    reach = b.profile["scent_range"]
    if not reach or "anosmia" in b.actor["conditions"]:
        return "none", None, False
    status, destination, rival = "none", None, False
    for row in b.db.execute("""SELECT s.*,a.state_json,a.profile_json,COALESCE(n.stats_json,c.notes_json) AS visibility
            FROM creature_signs s
            JOIN creature_state a USING(campaign_id,actor_kind,actor_id)
            LEFT JOIN npcs n ON n.campaign_id=s.campaign_id AND n.id=s.actor_id AND s.actor_kind='npc'
            LEFT JOIN characters c ON c.campaign_id=s.campaign_id AND c.id=s.actor_id AND s.actor_kind='character'
            WHERE s.campaign_id=? AND s.location_id=? AND a.dead=0
            AND COALESCE(n.status,c.status)='alive'
            AND NOT (s.actor_kind=? AND s.actor_id=?) ORDER BY s.world_time DESC,s.actor_id LIMIT 32""",
                            (b.cid, b.location, b.kind, b.aid)):
        meta = b.engine._loads(row["visibility"] or "null")
        if not is_publicly_visible(meta) or meta.get("private"):
            continue
        elapsed = (b.when - _utc(row["world_time"])).total_seconds() / 3600
        if elapsed < 0:
            continue
        if row["sign"] == "territory":
            pack = b.engine._loads(row["state_json"])["pack"]
            same_species = b.engine._loads(row["profile_json"])["species"] == b.profile["species"]
            rival |= elapsed <= 24 * reach and not (same_species and pack and pack == b.state["pack"])
        elif row["destination"] in routes and destination is None:
            if (elapsed + .25) * (4 if wet or row["sign"] == "washed" else 1) <= reach:
                status, destination = "fresh", row["destination"]
            elif elapsed < 24:
                status = "faded"
    return status, destination, rival


def move(b, destination, action):
    sign(b, "trail", destination)
    b.engine._move_actor_db(b.db, *b.key, destination, reason="Creature movement",
                            revision=b.revision, world_time=b.when.isoformat())
    b.state["sheltered_at"] = destination if action == "shelter" else None
    b.state["fatigue"] += 6 if b.injured else 3


def carrying(b):
    return b.db.execute("""SELECT COALESCE(SUM(qty),0) FROM inventories
        WHERE campaign_id=? AND owner_kind=? AND owner_id=?""", b.key).fetchone()[0]


def cached(b):
    return b.db.execute("""SELECT COALESCE(SUM(qty),0) FROM creature_cache
        WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND location_id=?""",
                        (*b.key, b.location)).fetchone()[0]


def inventory_change_allowed(b, kind, aid, item, amount):
    qty = EconomyKernel(b.engine)._inventory_qty_db(b.db, b.cid, kind, aid, item)
    try:
        validate_inventory_quantity_db(b.engine, b.db, b.cid, kind, aid, item, qty + amount)
        return True
    except ValueError:
        return False


def relief(b, item, need):
    """An authored survival effect takes precedence over a standard creature ration."""
    meta = b.engine._loads(b.db.execute("SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
                                       (b.cid, item)).fetchone()[0])
    if "survival" not in meta:
        return 48
    try:
        values = PlayerSurvivalKernel(b.engine).validate_item_survival_metadata(meta["survival"])
    except (TypeError, ValueError):
        return 0
    return values.get("nutrition" if need == "hunger" else "hydration", 0)


def provisions(b, kind, aid):
    for row in b.db.execute("""SELECT i.item_id,d.tags_json,d.metadata_json,i.metadata_json AS stack
        FROM inventories i JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
        WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.qty>=1
        ORDER BY i.item_id LIMIT 32""", (b.cid, kind, aid)):
        if (not is_publicly_visible(b.engine._loads(row["metadata_json"]))
                or not is_publicly_visible(b.engine._loads(row["stack"]))):
            continue
        tags = b.engine._loads(row["tags_json"])
        if inventory_change_allowed(b, kind, aid, row["item_id"], -1):
            if "water" in tags and relief(b, row["item_id"], "thirst"):
                yield "thirst", row["item_id"]
            elif set(b.profile["diet"]["accepted_item_tags"]).intersection(tags) and relief(b, row["item_id"], "hunger"):
                yield "hunger", row["item_id"]


def resources(b):
    for row in b.db.execute("""SELECT r.id,r.item_id,r.qty,d.tags_json FROM resource_nodes r
        JOIN item_defs d ON d.campaign_id=r.campaign_id AND d.id=r.item_id
        WHERE r.campaign_id=? AND r.location_id=? AND r.qty>=1
        AND NOT EXISTS(SELECT 1 FROM ownership o WHERE o.campaign_id=r.campaign_id
                       AND o.asset_id=r.id AND o.asset_kind IN ('resource','resource_node'))
        ORDER BY r.id LIMIT 32""", (b.cid, b.location)):
        stock = _stock_db(b.engine, b.db, b.cid, b.location, row["id"])
        if not stock or not stock[1]:
            continue
        metadata = b.engine._loads(stock[0]["metadata_json"])
        tags = set(b.engine._loads(row["tags_json"]))
        permits = metadata.get("wilderness_permitted_actor_ids")
        labor = metadata.get("wilderness_labor_minutes", 60)
        if (metadata.get("wilderness_aggregate_wildlife") or metadata.get("private")
                or metadata.get("wilderness_required_tools", []) != []
                or type(labor) is not int or not 1 <= labor <= 60
                or (permits is not None and (not isinstance(permits, list) or b.aid not in permits))
                or "forage" not in gathering_methods(metadata, row["item_id"], tags, True)):
            continue
        if "water" in tags and relief(b, row["item_id"], "thirst"):
            yield "thirst", row
        elif tags.intersection(b.profile["diet"]["accepted_item_tags"]) and relief(b, row["item_id"], "hunger"):
            yield "hunger", row


def feeding_options(b, offer):
    if b.stage == "dependent":
        return
    s = b.state
    room = b.capacity >= carrying(b) + 1
    available = cached(b)
    for need, item in provisions(b, b.kind, b.aid):
        if s[need] > 0:
            offer("eat" if need == "hunger" else "drink", s[need] - 28,
                  "Use carried provisions.", item, item=item, need=need)
        if need == "hunger" and b.capacity and available < b.profile["cache_limit"]:
            offer("cache", 12 if s[need] < 30 else -1, "Store spare food here.", item, item=item)
    if available and room:
        for row in b.db.execute("""SELECT c.item_id,d.metadata_json,d.tags_json FROM creature_cache c
                JOIN item_defs d ON d.campaign_id=c.campaign_id AND d.id=c.item_id
                WHERE c.campaign_id=? AND c.actor_kind=? AND c.actor_id=? AND c.location_id=?
                AND c.qty>0 ORDER BY c.item_id LIMIT 32""", (*b.key, b.location)):
            item = row["item_id"]
            if (is_publicly_visible(b.engine._loads(row["metadata_json"]))
                    and set(b.profile["diet"]["accepted_item_tags"]).intersection(b.engine._loads(row["tags_json"]))
                    and inventory_change_allowed(b, b.kind, b.aid, item, 1)):
                offer("recover", s["hunger"] - 33, "Recover stored food.", item, item=item)
    for need, row in resources(b):
        if s[need] > 0:
            offer("forage" if need == "hunger" else "drink", s[need] - 30,
                  "Find food." if need == "hunger" else "Find water.", row["id"],
                  node=row["id"], item=row["item_id"], need=need)
        if (need == "hunger" and room and inventory_change_allowed(b, b.kind, b.aid, row["item_id"], 1)):
            spare = row["qty"] >= 2 and s["hunger"] < 30 and not available and b.profile["cache_limit"]
            offer("carry", 6 if spare else -1,
                  "Carry spare food.", row["id"], node=row["id"], item=row["item_id"])


def feed(b, choice):
    item, action = choice["item"], choice["action"]
    if "node" in choice and not b.db.execute("""UPDATE resource_nodes SET qty=qty-1,updated_at=?
                WHERE campaign_id=? AND id=? AND item_id=? AND location_id=? AND qty>=1""",
                            (b.engine._now(), b.cid, choice["node"], item, b.location)).rowcount:
        raise ValueError("The supply is exhausted.")
    if action in {"cache", "recover"}:
        key = (*b.key, b.location, item)
        if action == "cache":
            b.db.execute("""INSERT INTO creature_cache(campaign_id,actor_kind,actor_id,location_id,item_id,qty)
                VALUES(?,?,?,?,?,1) ON CONFLICT DO UPDATE SET qty=qty+1""", key)
        elif not b.db.execute("""UPDATE creature_cache SET qty=qty-1 WHERE campaign_id=? AND actor_kind=?
                AND actor_id=? AND location_id=? AND item_id=? AND qty>0""", key).rowcount:
            raise ValueError("The cache is empty.")
    if "node" not in choice or action == "carry":
        owner = ("npc", choice["target"]) if action == "seek_care" else (b.kind, b.aid)
        EconomyKernel(b.engine)._adjust_inventory_db(
            b.db, b.cid, *owner, item, 1 if action in {"carry", "recover"} else -1)
    if "need" in choice:
        b.state[choice["need"]] -= relief(b, item, choice["need"])
