"""Finite care and breeding for explicitly authored domestic animals."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible, public_visibility_sql
from .rules import RulesKernel


ANIMAL_HUSBANDRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS animal_husbandry_animals (
    campaign_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    pasture_id TEXT,
    ration INTEGER NOT NULL DEFAULT 0,
    last_fed_day TEXT,
    trained_day TEXT,
    training INTEGER NOT NULL DEFAULT 0,
    pregnant_until TEXT,
    product_qty INTEGER NOT NULL DEFAULT 0,
    processed_day TEXT,
    born_day TEXT,
    PRIMARY KEY(campaign_id,npc_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
"""

HUSBANDRY_ACTIONS = frozenset({
    "tame_animal", "feed_animal", "house_animal", "train_animal", "breed_animals",
    "collect_animal_product", "maintain_pasture",
})


def _profile(engine, raw):
    stats = engine._loads(raw)
    if not is_publicly_visible(stats):
        return None
    profile = stats.get("animal_husbandry")
    if not isinstance(profile, dict) or not all(
        isinstance(profile.get(field), str) and profile[field] for field in ("species", "feed_item_id")
    ):
        return None
    return profile


def _owner_db(db, campaign_id, kind, asset_id):
    row = db.execute(
        "SELECT owner_kind,owner_id FROM ownership WHERE campaign_id=? AND asset_kind=? AND asset_id=?",
        (campaign_id, kind, asset_id),
    ).fetchone()
    return tuple(row) if row else None


def _claim_db(engine, db, campaign_id, npc_id, actor_id, world_time):
    db.execute(
        """INSERT INTO ownership(campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,updated_at)
           VALUES(?,'animal',?,'character',?,?,?)""",
        (campaign_id, npc_id, actor_id, world_time, engine._now()),
    )


def _pasture(engine, row):
    metadata = engine._loads(row["metadata_json"])
    if not is_publicly_visible(metadata) or not is_publicly_visible(engine._loads(row["item_metadata"])):
        return None
    profile = metadata.get("animal_pasture")
    capacity = profile.get("capacity") if isinstance(profile, dict) else None
    if "crop_profile_v1" in metadata or type(capacity) is not int or capacity <= 0:
        return None
    return capacity


def _pasture_rows(db, campaign_id, location_id):
    return db.execute(
        """SELECT r.*, d.name, d.metadata_json AS item_metadata FROM resource_nodes r JOIN item_defs d
             ON d.campaign_id=r.campaign_id AND d.id=r.item_id
           WHERE r.campaign_id=? AND r.location_id=? AND CASE WHEN json_valid(r.metadata_json)
             THEN json_type(r.metadata_json,'$.animal_pasture')='object' ELSE 0 END ORDER BY r.id""",
        (campaign_id, location_id),
    ).fetchall()


def _occupancy_db(db, campaign_id, pasture_id, location_id):
    return db.execute(
        """SELECT count(*) FROM animal_husbandry_animals a JOIN npcs n
             ON n.campaign_id=a.campaign_id AND n.id=a.npc_id
           WHERE a.campaign_id=? AND a.pasture_id=? AND n.location=? AND n.status='alive' AND n.hp>0""",
        (campaign_id, pasture_id, location_id),
    ).fetchone()[0]


def _fed(state, day):
    return bool(state and (state["ration"] or state["last_fed_day"] == day))


def _adult(profile, state, day):
    if not state or not state["born_day"]:
        return True
    span = profile.get("maturity_days", 30)
    span = span if type(span) is int and span > 0 else 30
    return (datetime.fromisoformat(day) - datetime.fromisoformat(state["born_day"])).days >= span


class AnimalHusbandryKernel:
    def __init__(self, engine):
        self.e = engine

    def local_db(self, db, campaign_id, actor_id, location_id):
        """Return private care state and exact actions for this local controller."""
        owner = ("character", actor_id)
        world_time = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()[0]
        day = datetime.fromisoformat(world_time).date().isoformat()
        economy = EconomyKernel(self.e)
        offers, domestic = [], []
        owned = {}
        pastures = {}

        def add(action, label, target, **parameters):
            offers.append(({
                "capability": "player.wilderness.interact", "label": label,
                "parameters": {"action": action, **parameters},
            }, target))

        for row in _pasture_rows(db, campaign_id, location_id):
            capacity = _pasture(self.e, row)
            if capacity is None or _owner_db(db, campaign_id, "resource_node", row["id"]) != owner:
                continue
            pastures[row["id"]] = (row, capacity)
            replenishment = min(1, float(row["qty_max"]) - float(row["qty"]))
            if replenishment > 0 and economy._inventory_qty_db(db, campaign_id, *owner, row["item_id"]) >= replenishment:
                add("maintain_pasture", f"Maintain pasture · {row['name']}", {"pasture": row}, resource_id=row["id"])

        animals = db.execute(
            """SELECT id,name,stats_json FROM npcs WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
               AND CASE WHEN json_valid(stats_json) THEN json_type(stats_json,'$.animal_husbandry')='object' ELSE 0 END
               ORDER BY id""", (campaign_id, location_id),
        )
        for animal in animals:
            profile = _profile(self.e, animal["stats_json"])
            if not profile:
                continue
            npc_id, name = animal["id"], animal["name"]
            claimant = _owner_db(db, campaign_id, "animal", npc_id)
            if claimant and claimant != owner:
                continue
            if db.execute(
                """SELECT 1 FROM combats c, json_each(c.participants_json) p WHERE c.campaign_id=?
                   AND c.status='active' AND json_extract(p.value,'$.kind')='npc' AND json_extract(p.value,'$.id')=?""",
                (campaign_id, npc_id),
            ).fetchone():
                continue
            state = db.execute(
                "SELECT * FROM animal_husbandry_animals WHERE campaign_id=? AND npc_id=?", (campaign_id, npc_id),
            ).fetchone()
            item = profile["feed_item_id"]
            feed = economy._inventory_qty_db(db, campaign_id, *owner, item)
            target = {"animal": animal, "profile": profile}
            if not claimant:
                companion = db.execute(
                    "SELECT 1 FROM player_companion_contracts WHERE campaign_id=? AND npc_id=? AND status IN ('active','paused')",
                    (campaign_id, npc_id),
                ).fetchone()
                if profile.get("tameable") is True and feed >= 1 and not companion:
                    add("tame_animal", f"Tame {name}", target, npc_id=npc_id)
                continue

            owned[npc_id] = (target, state)
            pasture_id = state["pasture_id"] if state else None
            domestic.append({
                "npc_id": npc_id, "name": name, "pasture_id": pasture_id if pasture_id in pastures else None,
                "training": state["training"] if state else 0,
                "product_qty": state["product_qty"] if state else 0,
                "fed": _fed(state, day), "pregnant": bool(state and state["pregnant_until"]),
            })
            if feed >= 1 and not _fed(state, day):
                add("feed_animal", f"Feed {name}", target, npc_id=npc_id)
            if state and profile.get("trainable") is True and _fed(state, day) and state["trained_day"] != day:
                add("train_animal", f"Train {name}", target, npc_id=npc_id)
            if state and state["product_qty"] > 0 and self._product_db(db, campaign_id, profile):
                add("collect_animal_product", f"Collect products · {name}", target, npc_id=npc_id)
            for pasture, capacity in pastures.values():
                if pasture["id"] != pasture_id and pasture["item_id"] == item and _occupancy_db(
                    db, campaign_id, pasture["id"], location_id,
                ) < capacity:
                    add("house_animal", f"House {name} · {pasture['name']}", {**target, "pasture": pasture},
                        npc_id=npc_id, resource_id=pasture["id"])

        for npc_id, (target, state) in owned.items():
            profile = target["profile"]
            gestation = profile.get("gestation_days")
            if (profile.get("sex") != "female" or type(gestation) is not int
                    or not 0 < gestation <= (datetime.max.date() - datetime.fromisoformat(day).date()).days
                    or not state or not _adult(profile, state, day) or not _fed(state, day)
                    or state["pregnant_until"] or state["pasture_id"] not in pastures):
                continue
            pasture, capacity = pastures[state["pasture_id"]]
            if _occupancy_db(db, campaign_id, pasture["id"], location_id) >= capacity:
                continue
            for mate_id, (mate, mate_state) in owned.items():
                mate_profile = mate["profile"]
                if (mate_profile.get("sex") == "male" and mate_profile["species"] == profile["species"]
                        and mate_state and mate_state["pasture_id"] == state["pasture_id"]
                        and _adult(mate_profile, mate_state, day) and _fed(mate_state, day)):
                    add("breed_animals", f"Breed {target['animal']['name']} and {mate['animal']['name']}",
                        target, npc_id=npc_id, mate_id=mate_id)
        return offers, domestic

    @staticmethod
    def _product_db(db, campaign_id, profile):
        item_id = profile.get("product_item_id")
        return isinstance(item_id, str) and bool(db.execute(
            f"SELECT 1 FROM item_defs WHERE campaign_id=? AND id=? AND {public_visibility_sql('metadata_json')}",
            (campaign_id, item_id),
        ).fetchone())

    def _handling_db(self, db, campaign_id, actor_id, npc_id, action):
        rules = RulesKernel(self.e)
        actor = self.e._get_actor_db(db, campaign_id, "character", actor_id)
        profile = rules._profile_db(db, campaign_id, "character", actor_id)
        modifier = rules._actor_mod(actor, "wis")
        if "animal_handling" in profile.get("skill_proficiencies", ()):
            modifier += rules._prof_bonus(actor)
        return self.e._resolve_check_db(db, campaign_id, modifier, 10, "normal", namespace=f"{action}:{npc_id}")

    def apply_db(self, db, campaign_id, actor_id, parameters, target, world_time):
        action = parameters["action"]
        day = datetime.fromisoformat(world_time).date().isoformat()
        economy = EconomyKernel(self.e)
        if action == "maintain_pasture":
            pasture = target["pasture"]
            qty = min(1, float(pasture["qty_max"]) - float(pasture["qty"]))
            economy._adjust_inventory_db(db, campaign_id, "character", actor_id, pasture["item_id"], -qty)
            db.execute("UPDATE resource_nodes SET qty=qty+?,updated_at=? WHERE campaign_id=? AND id=?",
                       (qty, self.e._now(), campaign_id, pasture["id"]))
            return {"resource_id": pasture["id"], "name": pasture["name"], "outcome": "pasture_maintained", "qty": qty}

        animal, profile = target["animal"], target["profile"]
        npc_id = animal["id"]
        detail = {"npc_id": npc_id, "name": animal["name"]}
        if action in {"tame_animal", "feed_animal"}:
            economy._adjust_inventory_db(db, campaign_id, "character", actor_id, profile["feed_item_id"], -1)
        if action == "tame_animal":
            success = self._handling_db(db, campaign_id, actor_id, npc_id, action)["success"]
            if not success:
                return {**detail, "outcome": "taming_failed", "success": False}
            _claim_db(self.e, db, campaign_id, npc_id, actor_id, world_time)
            stats = self.e._loads(animal["stats_json"])
            for key in ("wilderness_creature", "wildlife_ecology", "wilderness_hostile_attack_id", "wilderness_retreat_location"):
                stats.pop(key, None)
            db.execute("UPDATE npcs SET stats_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                       (self.e._dumps(stats), self.e._now(), campaign_id, npc_id))
        db.execute("INSERT OR IGNORE INTO animal_husbandry_animals(campaign_id,npc_id) VALUES(?,?)", (campaign_id, npc_id))
        if action == "feed_animal":
            db.execute("UPDATE animal_husbandry_animals SET ration=1 WHERE campaign_id=? AND npc_id=?", (campaign_id, npc_id))
            return {**detail, "outcome": "animal_fed"}
        if action == "house_animal":
            pasture_id = parameters["resource_id"]
            db.execute("UPDATE animal_husbandry_animals SET pasture_id=? WHERE campaign_id=? AND npc_id=?", (pasture_id, campaign_id, npc_id))
            return {**detail, "outcome": "animal_housed", "resource_id": pasture_id}
        if action == "train_animal":
            success = self._handling_db(db, campaign_id, actor_id, npc_id, action)["success"]
            db.execute("UPDATE animal_husbandry_animals SET training=training+?,trained_day=? WHERE campaign_id=? AND npc_id=?",
                       (int(success), day, campaign_id, npc_id))
            return {**detail, "outcome": "animal_trained" if success else "training_failed", "success": success}
        if action == "breed_animals":
            due = (datetime.fromisoformat(day) + timedelta(days=profile["gestation_days"])).date().isoformat()
            db.execute("UPDATE animal_husbandry_animals SET pregnant_until=? WHERE campaign_id=? AND npc_id=?", (due, campaign_id, npc_id))
            return {**detail, "outcome": "animal_bred", "mate_id": parameters["mate_id"], "due_day": due}
        if action == "collect_animal_product":
            item_id = profile["product_item_id"]
            qty = db.execute("SELECT product_qty FROM animal_husbandry_animals WHERE campaign_id=? AND npc_id=?",
                             (campaign_id, npc_id)).fetchone()[0]
            economy._adjust_inventory_db(db, campaign_id, "character", actor_id, item_id, qty)
            db.execute("UPDATE animal_husbandry_animals SET product_qty=0 WHERE campaign_id=? AND npc_id=?", (campaign_id, npc_id))
            return {**detail, "outcome": "animal_products_collected", "item_id": item_id, "qty": qty}
        return {**detail, "outcome": "animal_tamed", "success": True}


def step_animal_husbandry_db(engine, db, campaign_id, *, when, revision):
    """Apply one day of domestic animal care on the canonical clock."""
    day = when.date().isoformat()
    rows = db.execute(
        """SELECT a.*, n.name,n.location,n.stats_json,n.max_hp,n.ac,o.owner_id
           FROM animal_husbandry_animals a JOIN npcs n ON n.campaign_id=a.campaign_id AND n.id=a.npc_id
           JOIN ownership o ON o.campaign_id=a.campaign_id AND o.asset_kind='animal' AND o.asset_id=a.npc_id
           WHERE a.campaign_id=? AND n.status='alive' AND n.hp>0 AND o.owner_kind='character'
             AND (a.processed_day IS NULL OR a.processed_day<?) ORDER BY a.npc_id""", (campaign_id, day),
    ).fetchall()
    for animal in rows:
        profile = _profile(engine, animal["stats_json"])
        if profile is None:
            continue
        npc_id, owner_id, location = animal["npc_id"], animal["owner_id"], animal["location"]
        pasture = next((row for row in _pasture_rows(db, campaign_id, location) if row["id"] == animal["pasture_id"]), None)
        capacity = _pasture(engine, pasture) if pasture else None
        housed = (capacity is not None and pasture["item_id"] == profile["feed_item_id"] and
                  _owner_db(db, campaign_id, "resource_node", pasture["id"]) == ("character", owner_id))
        fed = bool(animal["ration"])
        if not fed and housed and pasture["qty"] >= 1:
            db.execute("UPDATE resource_nodes SET qty=qty-1,updated_at=? WHERE campaign_id=? AND id=?",
                       (engine._now(), campaign_id, pasture["id"]))
            fed = True
        product = (fed and housed and _adult(profile, animal, day)
                   and AnimalHusbandryKernel._product_db(db, campaign_id, profile))
        db.execute(
            """UPDATE animal_husbandry_animals SET ration=0,processed_day=?,last_fed_day=COALESCE(?,last_fed_day),
                 product_qty=product_qty+? WHERE campaign_id=? AND npc_id=?""",
            (day, day if fed else None, int(product), campaign_id, npc_id),
        )
        due = animal["pregnant_until"]
        if not (due and due <= day and fed and housed and _occupancy_db(db, campaign_id, pasture["id"], location) < capacity):
            continue

        digest = hashlib.sha256(f"{campaign_id}/{npc_id}/{due}".encode()).hexdigest()
        child_id = "animal_" + digest[:24]
        child_profile = {**profile, "sex": "male" if int(digest[-1], 16) % 2 else "female", "tameable": False}
        if child_profile["sex"] != profile["sex"] and profile.get("product_sex") != "any":
            child_profile.pop("product_item_id", None)
        name = (profile["species"].title() + " young")[:200]
        hp = max(1, animal["max_hp"] // 2)
        db.execute(
            """INSERT INTO npcs(campaign_id,id,name,hp,max_hp,ac,location,stats_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (campaign_id, child_id, name, hp, hp, animal["ac"], location,
             engine._dumps({"animal_husbandry": child_profile}), engine._now()),
        )
        _claim_db(engine, db, campaign_id, child_id, owner_id, when.isoformat())
        db.execute("INSERT INTO animal_husbandry_animals(campaign_id,npc_id,pasture_id,born_day,processed_day) VALUES(?,?,?,?,?)",
                   (campaign_id, child_id, pasture["id"], day, day))
        db.execute("UPDATE animal_husbandry_animals SET pregnant_until=NULL WHERE campaign_id=? AND npc_id=?", (campaign_id, npc_id))
        engine._insert_event(
            db, campaign_id, revision, "animal_birth", "An owned animal was born.", region=location,
            actor_id=child_id, payload={"npc_id": child_id, "parent_npc_id": npc_id}, world_time_override=when.isoformat(),
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=owner_id,
        )
