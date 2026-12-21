"""Explicit creature starts. An ancestry string never confers a body or control."""
from __future__ import annotations

from .creature_body import bind_db, validate_profile

# Gameplay examples. Custom profiles can replace every trait, including aging.
PRESETS = {
    "dog": {"species": "dog"},
    "deer": {"species": "deer", "diet": {"accepted_item_tags": ["leaves"]},
             "carry_limit": 0, "cache_limit": 0, "shelter_tags": ["thicket"]},
    "raven": {"species": "raven", "body_tags": ["avian"], "manipulators": {"beak": 1},
              "terrain": ["air", "land"], "scent_range": 0, "shelter_tags": ["roost"],
              "diet": {"accepted_item_tags": ["seeds", "meat"]}},
    "fish": {"species": "fish", "body_tags": ["aquatic"], "terrain": ["water"],
             "manipulators": {}, "carry_limit": 0, "cache_limit": 0, "scent_range": 0,
             "pack_enabled": False, "shelter_tags": ["reef"],
             "diet": {"accepted_item_tags": ["plankton"]}},
}


def normalize_start(value):
    if not isinstance(value, dict) or set(value) != {"kind", "profile"}:
        raise ValueError("Choose a creature profile and controller.")
    if value["kind"] not in ("character", "npc"):
        raise ValueError("Unsupported creature controller.")
    raw = value["profile"]
    if not isinstance(raw, dict) or not isinstance(raw.get("species"), str):
        raise ValueError("Supply the species and its mechanical profile.")
    preset = PRESETS.get(raw["species"])
    if not preset and not {"body_tags", "manipulators", "terrain", "diet"} <= raw.keys():
        raise ValueError("Custom species require anatomy, manipulators, terrain and diet.")
    return {"kind": value["kind"], "profile": validate_profile({**(preset or {}), **raw})}


def requested_start(setup):
    if setup.creature_profile is not None and setup.wild_creature_profile is not None:
        raise ValueError("Choose either a creature player or a wildlife observer.")
    if setup.creature_profile is not None:
        if (setup.origin or setup.enable_starter_farm or setup.enable_institution_favor
                or setup.enable_starter_business_offer):
            raise ValueError("Creature players cannot start with a human origin, farm, favor or business.")
        return normalize_start({"kind": "character", "profile": setup.creature_profile})
    if setup.wild_creature_profile is not None:
        return normalize_start({"kind": "npc", "profile": setup.wild_creature_profile})


def player_start(payload):
    return (payload.get("_generation", {}).get("creature_start") or {}).get("kind") == "character"


def prepare(payload, runtime, namespace, start):
    """Keep ordinary settlements. Allocate real wild sources within the existing node budget."""
    from .generated_opportunities import StartUnavailable
    p = start["profile"]
    actor = payload["characters"][0]
    if start["kind"] == "character":
        actor["notes"].update(mechanical_baseline="creature", ancestry=p["species"])
        for table in ("economy_balances", "economy_inventories"):
            payload[table][:] = [r for r in payload[table] if r["owner_kind"] != "character"]
        # Keep the existing movement objective, without a human conversation gate.
        for quest, template in zip(payload["quests"], runtime["quest_templates"], strict=True):
            quest["objectives"] = quest["objectives"][1:]
            template["quest"]["objectives"] = quest["objectives"]
            template["nodes"] = [dict(template["nodes"][1], status="active")]
            template["edges"] = []
            template["bindings"].pop("contact")
    # Independent individuals are ordinary actors. No duties, legal office or human starter kit.
    home = actor["location"]
    if len(payload["npcs"]) + 2 > 60 or len(payload["resource_nodes"]) + 2 > 40:
        raise StartUnavailable("supplies", "Insufficient room for a habitat")
    for n in (1, 2):
        payload["npcs"].append({
            "id": f"{namespace}__creature_{n}", "name": f"{p['species']} {n}",
            "location": home, "hp": 8, "max_hp": 8, "stats": {"wilderness_creature": True},
        })
    food = p["diet"]["accepted_item_tags"][0]
    available_sites = (40 - len(payload["resource_nodes"])) // 2
    habitats = sorted(payload["locations"], key=lambda loc: loc["id"] != home)
    for key, name, tag in (("drink", "Fresh water", "water"), ("food", "Wild food", food)):
        item = f"{namespace}__creature_{key}"
        payload["items"].append({"id": item, "name": name, "base_price": 1, "tags": [tag]})
        for index, location in enumerate(habitats[:available_sites]):
            payload["resource_nodes"].append({
                "id": f"{item}_{index}", "location_id": location["id"], "item_id": item,
                "qty": 16, "qty_max": 24, "regen_per_day": 4, "season_mult": {"winter": 0.7},
                "metadata": {"generated_namespace": namespace, "wilderness_observable": True,
                             "wilderness_methods": ["forage"]},
            })
    for location in habitats:
        state = location["state"]
        # A starting pool or roost is local. It does not convert every road or town.
        if location["id"] == home:
            state["creature_terrain"] = "land" if "land" in p["terrain"] else p["terrain"][0]
        if p["shelter_tags"] and location["id"] == home:
            state["creature_shelter"] = p["shelter_tags"][0]
    for link in payload["location_links"]:
        meta = link.get("metadata", {})
        if meta.get("terrain") == "water" or meta.get("route_kind") in {"river", "sea"}:
            if "water" in p["terrain"]:
                for location in habitats:
                    if location["id"] in (link["from_id"], link["to_id"]):
                        location["state"].setdefault("creature_terrain", "water")


def install_db(engine, db, cid, payload):
    gen = payload["_generation"]
    start = gen["creature_start"]
    p = start["profile"]
    player = payload["characters"][0]["id"]
    if start["kind"] == "character":
        bind_db(engine, db, cid, "character", player, p)
    for n, sex in enumerate(("female", "male"), 1):
        aid = f"{gen['namespace']}__creature_{n}"
        adult = dict(p, sex=sex, age_hours=p["mature_hours"], hunger=25, thirst=25, fatigue=10)
        if p["pack_enabled"]:
            adult.update(pack=p["pack"] or "local", rank=3-n)
        if n == 1 and start["kind"] == "npc":
            adult = p
        bind_db(engine, db, cid, "npc", aid, adult)
    if p["age_hours"] < p["wean_hours"]:
        kind = start["kind"]
        key = (cid, kind, player if kind == "character" else f"{gen['namespace']}__creature_1")
        state = engine._loads(db.execute(
            "SELECT state_json FROM creature_state WHERE campaign_id=? AND actor_kind=? AND actor_id=?", key
        ).fetchone()[0])
        state["parents"] = [f"{gen['namespace']}__creature_{n}" for n in (1, 2)
                            if kind == "character" or n == 2]
        db.execute("UPDATE creature_state SET state_json=? WHERE campaign_id=? AND actor_kind=? AND actor_id=?",
                   (engine._dumps(state), *key))
