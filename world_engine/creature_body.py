"""Explicit individual physiology and durable state. The caller owns the transaction."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .agency import _utc
from .item_policies import ItemPolicyKernel
from .npc_life import NpcLifeKernel
from .public_visibility import is_publicly_visible

CREATURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS creature_state (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    state_json TEXT NOT NULL,
    age_hours INTEGER NOT NULL,
    delegated INTEGER NOT NULL DEFAULT 0 CHECK(delegated IN (0,1)),
    dead INTEGER NOT NULL DEFAULT 0 CHECK(dead IN (0,1)),
    last_tick TEXT,
    PRIMARY KEY(campaign_id,actor_kind,actor_id)
);
CREATE TABLE IF NOT EXISTS creature_signs (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    location_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    sign TEXT NOT NULL,
    destination TEXT,
    world_time TEXT NOT NULL,
    PRIMARY KEY(campaign_id,location_id,actor_kind,actor_id,sign)
);
CREATE TABLE IF NOT EXISTS creature_cache (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    location_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty>=0),
    PRIMARY KEY(campaign_id,location_id,actor_kind,actor_id,item_id)
);
CREATE TABLE IF NOT EXISTS creature_decisions (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    actor_kind TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    world_time TEXT NOT NULL,
    controller TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL,
    target TEXT,
    consequences_json TEXT NOT NULL,
    next_review TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_creature_decisions_by_actor
    ON creature_decisions(campaign_id,actor_kind,actor_id,id);
"""

NEEDS = ("hunger", "thirst", "fatigue")
_DEFAULTS = {
    "body_tags": ["quadruped"], "manipulators": {"mouth": 1}, "slot_capacities": {},
    "diet": {"accepted_item_tags": ["meat", "fish"]}, "carry_limit": 1, "cache_limit": 3,
    "terrain": ["land"], "scent_range": 2, "shelter_tags": ["den", "shelter"], "thermal_tolerance": 10,
    "age_hours": 8760, "wean_hours": 1344, "mature_hours": 8760, "old_hours": 87600,
    "lifespan_hours": 122640, "gestation_hours": 1512, "hunger": 25, "thirst": 25, "fatigue": 10,
    "pack": "", "rank": 1, "pack_enabled": True, "reproduce": True, "sex": "female",
}
_BODY = ("body_tags", "manipulators", "slot_capacities", "diet")
_INCAPABLE = {"unconscious", "stunned", "paralyzed", "incapacitated", "petrified", "dead", "asleep"}


def validate_profile(profile):
    """Normalize before authoring. A name, ancestry or location never binds a profile."""
    if not isinstance(profile, dict) or set(profile) - _DEFAULTS.keys() - {"species"}:
        raise ValueError("Unsupported creature profile fields.")
    p = {**_DEFAULTS, **profile}
    for token in (p.get("species"), p["pack"] if p["pack"] != "" else "none"):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", token):
            raise ValueError("A creature species and any pack need short identifiers.")
    bounds = {"rank": 100, "scent_range": 8, "cache_limit": 100, "carry_limit": 100,
              "thermal_tolerance": 100, **dict.fromkeys(NEEDS, 100)}
    for key, default in _DEFAULTS.items():
        if type(default) is int and (type(p[key]) is not int or not 0 <= p[key] <= bounds.get(key, 10_000_000)):
            raise ValueError(f"Invalid creature {key}.")
    if not (0 < p["wean_hours"] < p["mature_hours"] < p["old_hours"] < p["lifespan_hours"]
            and p["age_hours"] < p["lifespan_hours"] and p["gestation_hours"] > 0):
        raise ValueError("Invalid creature life stages.")
    if (type(p["reproduce"]) is not bool or type(p["pack_enabled"]) is not bool
            or p["sex"] not in ("female", "male") or (p["pack"] and not p["pack_enabled"])):
        raise ValueError("Invalid creature social profile.")
    for key in ("body_tags", "shelter_tags", "terrain"):
        p[key] = ItemPolicyKernel._strings(p[key], key, 32)
    if not p["body_tags"] or not p["terrain"] or set(p["terrain"]) - {"air", "land", "water"}:
        raise ValueError("Unsupported creature anatomy or terrain.")
    for key in ("manipulators", "slot_capacities"):
        p[key] = ItemPolicyKernel._counts(p[key], key)
    diet = p["diet"]
    if not isinstance(diet, dict) or set(diet) != {"accepted_item_tags"}:
        raise ValueError("Creature diet needs accepted item tags.")
    food = ItemPolicyKernel._strings(diet["accepted_item_tags"], "diet", 32)
    if not food or "water" in food:
        raise ValueError("Creature diet needs edible tags.")
    p["diet"] = {"accepted_item_tags": food}
    return p


def bind_db(engine, db, cid, kind, actor_id, profile):
    p = validate_profile(profile)
    key = (cid, kind, actor_id)
    actor = engine._get_actor_db(db, *key)
    if actor["status"] != "alive" or actor["hp"] <= 0 or db.execute(
        "SELECT 1 FROM creature_state WHERE campaign_id=? AND actor_kind=? AND actor_id=?", key
    ).fetchone():
        raise ValueError("A creature requires a living, unbound actor.")
    ItemPolicyKernel(engine).configure_actor_profile_db(db, *key, **{k: p[k] for k in _BODY})
    state = {"pack": p["pack"], "rank": p["rank"], "territory": None, "expecting": None,
                 "last_action": None, "reason": None, "sheltered_at": None, "parents": []}
    if kind == "npc":
        # Existing person-only discovery and dialogue use this typed marker.
        # Never infer a body from the marker in the opposite direction.
        db.execute("""UPDATE npcs SET stats_json=json_set(stats_json,'$.wilderness_creature',json('true'))
                      WHERE campaign_id=? AND id=?""", (cid, actor_id))
        for need in NEEDS:
            db.execute("""INSERT INTO npc_needs(campaign_id,npc_id,need,value,baseline,drift_per_day,curve,updated_at)
                VALUES(?,?,?,?,?,0,'linear',?) ON CONFLICT(campaign_id,npc_id,need)
                DO UPDATE SET value=excluded.value,baseline=excluded.baseline,drift_per_day=0,updated_at=excluded.updated_at""",
                       (cid, actor_id, need, p[need], p[need], engine._now()))
    else:
        state.update({k: p[k] for k in NEEDS})
    db.execute("""INSERT INTO creature_state(campaign_id,actor_kind,actor_id,profile_json,state_json,age_hours)
                  VALUES(?,?,?,?,?,?)""", (*key, engine._dumps(p), engine._dumps(state), p["age_hours"]))


@dataclass
class Body:
    engine: Any
    db: Any
    cid: str
    kind: str
    aid: str
    when: datetime
    revision: int
    actor: dict
    profile: dict
    state: dict
    age: int
    delegated: bool
    dead: bool

    @property
    def key(self):
        return self.cid, self.kind, self.aid

    @property
    def location(self):
        return self.actor["location"]

    @property
    def visible(self):
        meta = self.actor["stats"] if self.kind == "npc" else self.actor["notes"]
        return is_publicly_visible(meta) and not meta.get("private")

    @property
    def stage(self):
        if self.age < self.profile["wean_hours"]:
            return "dependent"
        if self.age < self.profile["mature_hours"]:
            return "juvenile"
        if self.age < self.profile["old_hours"]:
            return "adult"
        return "old"

    @property
    def injured(self):
        return (self.actor["hp"] * 2 <= self.actor["max_hp"]
                or bool({"injured", "lame", "wounded"} & set(self.actor["conditions"])))

    @property
    def capacity(self):
        if self.stage == "dependent" or not any(self.profile["manipulators"].values()):
            return 0
        limit = self.profile["carry_limit"]
        return limit if self.stage == "adult" and not self.injured else limit // 2

    @property
    def mobile(self):
        return (self.stage != "dependent" and self.actor["hp"] * 4 > self.actor["max_hp"]
                and not {"restrained", "immobilized", "grappled"} & set(self.actor["conditions"]))

    def remember(self, need):
        """Keep at most one first-hand feeding site per need, never remote stock."""
        self.state.setdefault("sites", {})[need] = {"location": self.location, "age": self.age}

    def recalls(self, need, location):
        memory = self.state.get("sites", {}).get(need)
        return bool(memory and memory["location"] == location and 0 <= self.age - memory["age"] < 24)

    def available(self):
        if (self.dead or not self.visible or self.actor["status"] != "alive" or self.actor["hp"] <= 0
                or _INCAPABLE & set(self.actor["conditions"])):
            return False
        try:
            body = ItemPolicyKernel(self.engine).get_item_actor_profile_db(self.db, *self.key)
        except (TypeError, ValueError):
            return False
        if not body or not body["enabled"] or any(body[k] != self.profile[k] for k in _BODY):
            return False
        return not occupied(self, self.kind, self.aid)

    def save(self):
        state = dict(self.state)
        for key in NEEDS:
            value = self.state[key] = min(100, max(0, self.state[key]))
            if self.kind == "npc":
                state.pop(key)
                self.db.execute("""UPDATE npc_needs SET value=?,updated_at=?
                    WHERE campaign_id=? AND npc_id=? AND need=?""",
                                (value, self.engine._now(), self.cid, self.aid, key))
            else:
                state[key] = value
        self.db.execute("""UPDATE creature_state SET age_hours=?,state_json=?,delegated=?,dead=?
                  WHERE campaign_id=? AND actor_kind=? AND actor_id=?""",
                        (self.age, self.engine._dumps(state), int(self.delegated), int(self.dead), *self.key))

    def record(self, action, reason, target=None, **result):
        self.state.update(last_action=action, reason=reason)
        controller = "npc" if self.kind == "npc" else "delegate" if self.delegated else "player"
        if action in {"death", "birth", "born", "growth"}:
            controller = "clock"
        self.db.execute("""INSERT INTO creature_decisions(campaign_id,actor_kind,actor_id,world_time,
            controller,action,reason,target,consequences_json,next_review) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (*self.key, self.when.isoformat(), controller, action, reason, target,
                         self.engine._dumps(result), (self.when + timedelta(hours=1)).isoformat()))


def occupied(b, kind, aid):
    if b.db.execute("""SELECT 1 FROM combats c,json_each(c.participants_json) p
            WHERE c.campaign_id=? AND c.status='active' AND json_extract(p.value,'$.kind')=?
            AND json_extract(p.value,'$.id')=?""", (b.cid, kind, aid)).fetchone():
        return True
    if kind == "npc":
        busy = NpcLifeKernel(b.engine)._npc_activity_busy_through_db(b.db, b.cid, aid)
        return bool(busy and _utc(busy) > b.when)
    return False


def load(engine, db, cid, kind, actor_id, when=None):
    row = db.execute("""SELECT s.*,c.revision,c.world_time FROM creature_state s
        JOIN campaigns c ON c.id=s.campaign_id WHERE campaign_id=? AND actor_kind=? AND actor_id=?""",
                     (cid, kind, actor_id)).fetchone()
    if row is None:
        return None
    try:
        actor = engine._get_actor_db(db, cid, kind, actor_id)
    except KeyError:
        # A removed actor cannot authorize an action through a stale binding.
        return None
    state = engine._loads(row["state_json"])
    if kind == "npc":
        state.update(dict(db.execute("""SELECT need,value FROM npc_needs WHERE campaign_id=? AND npc_id=?
            AND need IN ('hunger','thirst','fatigue')""", (cid, actor_id))))
    return Body(engine, db, cid, kind, actor_id, _utc(when or row["world_time"]), row["revision"],
                actor, engine._loads(row["profile_json"]), state, row["age_hours"],
                bool(row["delegated"]), bool(row["dead"]))


def release_db(engine, db, cid, kind, actor_id):
    """Release territorial claims and return abandoned caches to local stock."""
    b = load(engine, db, cid, kind, actor_id)
    if not b or b.dead or b.actor["status"] != "dead":
        return
    from .economy import EconomyKernel
    for row in db.execute("""SELECT * FROM creature_cache WHERE campaign_id=? AND actor_kind=?
                        AND actor_id=? AND qty>0""", b.key).fetchall():
        EconomyKernel(engine)._adjust_inventory_db(
            db, cid, "location", row["location_id"], row["item_id"], row["qty"])
    db.execute("DELETE FROM creature_cache WHERE campaign_id=? AND actor_kind=? AND actor_id=?", b.key)
    db.execute("DELETE FROM creature_signs WHERE campaign_id=? AND actor_kind=? AND actor_id=?", b.key)
    b.state.update(pack="", rank=0, territory=None, expecting=None, sheltered_at=None, travel=None)
    b.dead, b.delegated = True, False
    b.when = _utc(b.actor.get("died_on") or b.when)
    b.record("death", b.state.get("cause", "Life ended."), hp=0)
    b.save()


def die(b, cause):
    b.state["cause"] = cause
    b.save()
    stamp = b.when.isoformat()
    if b.kind == "npc":
        b.engine._mark_npc_dead_db(b.db, b.cid, b.aid, revision=b.revision, world_time=stamp, cause=cause)
    else:
        from .political_succession import PoliticalSuccessionKernel
        b.db.execute("UPDATE characters SET hp=0,status='dead',died_on=?,updated_at=? WHERE campaign_id=? AND id=?",
                     (stamp, b.engine._now(), b.cid, b.aid))
        PoliticalSuccessionKernel(b.engine).resolve_character_death_db(
            b.db, b.cid, b.aid, revision=b.revision, world_time=stamp)
        b.engine._insert_event(b.db, b.cid, b.revision, "death", cause, region=b.location,
                               actor_id=b.aid, world_time_override=stamp, payload={"cause": cause})
    release_db(b.engine, b.db, *b.key)
