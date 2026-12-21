"""Actor-scoped shortcut discovery and deterministic navigation state."""

import hashlib
import json
from math import ceil

_SCOPE = "campaign_id=? AND character_id=?"
_EDGE = _SCOPE + " AND origin=? AND dest=?"
_MAX_MINUTES = 2**53 - 1


def install_db(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS navigation_shortcuts (
            campaign_id TEXT NOT NULL, character_id TEXT NOT NULL,
            origin TEXT NOT NULL, dest TEXT NOT NULL, fingerprint TEXT NOT NULL,
            PRIMARY KEY (campaign_id, character_id, origin, dest)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS navigation_bearings (
            campaign_id TEXT NOT NULL, character_id TEXT NOT NULL,
            origin TEXT NOT NULL, dest TEXT NOT NULL,
            lost INTEGER NOT NULL CHECK (lost IN (0, 1)),
            PRIMARY KEY (campaign_id, character_id, origin, dest)
        )
    """)


def _minutes(hours):
    if type(hours) in (int, float) and 0 <= hours <= _MAX_MINUTES / 60:
        minutes = ceil(hours * 60)
        if minutes <= _MAX_MINUTES:
            return minutes
    return None


def _edge(db, cid, origin, dest):
    return db.execute(
        "SELECT travel_hours, metadata_json FROM location_links "
        "WHERE campaign_id=? AND from_id=? AND to_id=?",
        (cid, origin, dest),
    ).fetchone()


def _metadata(engine, edge):
    try:
        value = engine._loads(edge["metadata_json"])
    except (ValueError, TypeError):
        return {}
    return value if type(value) is dict else {}


def _shortcut(engine, edge):
    if edge is None:
        return None
    direct = _minutes(edge["travel_hours"])
    metadata = _metadata(engine, edge)
    if metadata.get("travel_modes_only") is True or metadata.get("travel_closed"):
        return None
    minutes = metadata.get("travel_shortcut_minutes")
    if type(minutes) is not int or direct is None or not 0 < minutes < direct:
        return None
    raw = json.dumps([edge["travel_hours"], edge["metadata_json"]], ensure_ascii=True)
    return minutes, hashlib.sha256(raw.encode("ascii")).hexdigest()


def _visible(engine, db, cid, aid, origin):
    from .spatial import _actor_visible_scene_exit_ids_db

    exits = _actor_visible_scene_exit_ids_db(engine, db, cid, "character", aid, origin)
    if exits is None or isinstance(exits, (str, bytes)):
        return set()
    return {dest for dest in exits if type(dest) is str and dest}


def lost_db(db, cid, aid, site):
    return db.execute(
        "SELECT 1 FROM navigation_bearings WHERE " + _SCOPE + " AND dest=? AND lost=1",
        (cid, aid, site),
    ).fetchone() is not None


def _clear(db, cid, aid, site):
    return db.execute(
        "UPDATE navigation_bearings SET lost=0 WHERE " + _SCOPE + " AND dest=? AND lost=1",
        (cid, aid, site),
    ).rowcount


def scout_db(engine, db, cid, aid, origin) -> tuple[dict, bool]:
    visible = _visible(engine, db, cid, aid, origin)
    oriented = _clear(db, cid, aid, origin)
    discovered = 0
    refreshed = 0
    for dest in sorted(visible - {origin}):
        shortcut = _shortcut(engine, _edge(db, cid, origin, dest))
        if shortcut is None:
            continue
        _, fingerprint = shortcut
        key = (cid, aid, origin, dest)
        added = db.execute(
            "INSERT OR IGNORE INTO navigation_shortcuts "
            "(campaign_id, character_id, origin, dest, fingerprint) VALUES (?, ?, ?, ?, ?)",
            (*key, fingerprint),
        ).rowcount
        discovered += added
        if not added:
            # Rediscovery refreshes edited edges without awarding another discovery.
            refreshed += db.execute(
                "UPDATE navigation_shortcuts SET fingerprint=? WHERE " + _EDGE
                + " AND fingerprint<>?",
                (fingerprint, *key, fingerprint),
            ).rowcount
    receipt = {"shortcuts_discovered": discovered}
    if oriented:
        receipt["navigation"] = "oriented"
    return receipt, bool(oriented or discovered or refreshed)


def _path(route):
    path = route.get("path") if type(route) is dict else None
    if type(path) is list and len(path) >= 2 and all(type(p) is str and p for p in path):
        if path[0] != path[-1] and _minutes(route.get("travel_hours")) is not None:
            return path
    return ()


def _direct(db, cid, route, path):
    if len(path) != 2:
        return None
    edge = _edge(db, cid, *path)
    if edge is not None and edge["travel_hours"] == route["travel_hours"]:
        return edge
    return None


def choices_db(engine, db, cid, aid, route, can_walk: bool) -> list[dict]:
    if can_walk is not True:
        return []
    path = _path(route)
    edge = _direct(db, cid, route, path)
    if edge is None:
        return []
    origin, dest = path
    if dest not in _visible(engine, db, cid, aid, origin):
        return []

    choices = []
    shortcut = _shortcut(engine, edge)
    if shortcut is not None:
        minutes, fingerprint = shortcut
        known = db.execute(
            "SELECT 1 FROM navigation_shortcuts WHERE " + _EDGE + " AND fingerprint=?",
            (cid, aid, origin, dest, fingerprint),
        ).fetchone()
        if known is not None:
            choices.append({"pace": "shortcut", "minutes": minutes, "extra_fatigue": 0})

    if db.execute(
        "SELECT 1 FROM navigation_bearings WHERE " + _EDGE + " AND lost=1",
        (cid, aid, dest, origin),
    ).fetchone() is not None:
        choices.append({
            "pace": "retreat", "minutes": _minutes(edge["travel_hours"]), "extra_fatigue": 0,
        })
    return choices


def arrive_db(engine, db, cid, aid, route, pace) -> str:
    # The caller validates the chosen pace and executes movement in this transaction.
    path = _path(route)
    if not path:
        return ""
    origin, dest = path[0], path[-1]
    edge = _direct(db, cid, route, path)
    if edge is None and (len(path) == 2 or pace in ("shortcut", "retreat")):
        return ""

    if pace == "retreat":
        cleared = db.execute(
            "UPDATE navigation_bearings SET lost=0 WHERE " + _EDGE + " AND lost=1",
            (cid, aid, dest, origin),
        ).rowcount
        return "retreated" if cleared else ""

    cleared = _clear(db, cid, aid, origin)
    if edge is not None and _metadata(engine, edge).get("travel_disorient") is True:
        # Keep resolved edges as history so replay or re-crossing cannot farm the event.
        added = db.execute(
            "INSERT OR IGNORE INTO navigation_bearings "
            "(campaign_id, character_id, origin, dest, lost) VALUES (?, ?, ?, ?, 1)",
            (cid, aid, origin, dest),
        ).rowcount
        if added:
            return "lost"
    return "oriented" if cleared else ""
