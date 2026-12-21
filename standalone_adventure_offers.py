"""Build desktop adventure choices from actor-scoped world state."""

from world_engine.action_errors import ActionContractError
from world_engine.action_references import _active_actor_combat_ids_db
from world_engine.action_time import ACTIVITY_TIME, ENVIRONMENT_TIME
from world_engine.environment import EnvironmentKernel
from world_engine.equipment import EquipmentKernel
from world_engine.equipment_maintenance import EquipmentMaintenanceKernel
from world_engine.public_visibility import is_publicly_visible, public_visibility_sql
from world_engine.rules import RulesKernel
from world_engine.world_systems import WorldSystemsKernel

from standalone_encounters import combat_move_offers


def _choice(label, capability, *, review=None, **parameters):
    choice = {"label": label, "capability": capability, "parameters": parameters}
    if review:
        choice["review"] = review
    return choice


def _visible(data):
    return isinstance(data, dict) and is_publicly_visible(data) and data.get("private") is not True


def adventure_offers(engine, cid, aid, state_options, caps):
    """Return choices for the controlled actor without writing or rolling dice."""
    choices = []
    with engine._db() as db:
        actor = engine._get_character_db(db, cid, aid)
        if actor["status"] != "alive":
            return choices
        fights = sorted(_active_actor_combat_ids_db(engine, db, cid, aid))
        rules = RulesKernel(engine)
        if "rules.generic" in caps:
            choices.extend([
                _choice("Review your active rules", "rules.generic", operation="get_actor_rules", payload={}),
                _choice("Review your active effects", "rules.generic", operation="list_effects",
                        payload={"active_only": True}),
            ])
            # Combat turn advancement already resolves its own death saves.
            if not fights and rules._character_awaits_death_save_db(db, cid, actor):
                choices.insert(0, _choice("Roll a death save", "rules.generic", operation="death_save"))
        if actor["hp"] <= 0:
            return choices
        if not fights and "rules.check" in caps:
            from world_engine.player_checks import ABILITY_KEYS, SKILL_TO_ABILITY, FPC_DC
            names = {"str": "strength", "dex": "dexterity", "con": "constitution",
                     "int": "intelligence", "wis": "wisdom", "cha": "charisma"}
            for kind, keys in (("ability", ABILITY_KEYS), ("skill", SKILL_TO_ABILITY)):
                for key in sorted(keys):
                    name = names.get(key, key.replace("_", " "))
                    if key != "perception":  # already in the primary menu
                        choices.append(_choice(f"Roll a {name} check · difficulty 12", "rules.check",
                                               **{kind: key, "dc": 12}))
                    for severity, dc in FPC_DC.items():
                        choices.append(_choice(
                            f"Roll a {severity.replace('_', ' ')} challenge · {name} · difficulty {dc}",
                            "rules.check", pbem_fpc={kind: key, "severity": severity}))
        loc = actor["location"]
        if "rules.generic" in caps:
            choices.extend(combat_move_offers(engine, db, cid, actor, fights))
        if "equipment.interact" in caps:
            choices.extend(_equipment_offers(engine, db, cid, aid, loc, fights))
        if not fights and {"space.route", "environment.interact"}.intersection(caps):
            maps = _visible_maps(engine, db, cid, aid)
            if "space.route" in caps:
                destinations = dict.fromkeys(choice["parameters"].get("destination") for choice in state_options
                                             if choice["capability"] == "actor.move")
                for destination in destinations:
                    row = db.execute("SELECT name FROM locations WHERE campaign_id=? AND id=?",
                                     (cid, destination)).fetchone()
                    if row:
                        choices.append(_choice(f"Preview travel to {row['name']}", "space.route",
                                               mode="travel", destination=destination))
                choices.extend(_map_offers(engine, db, cid, maps))
            if "environment.interact" in caps:
                choices.extend(_environment_offers(engine, db, cid, aid, loc, maps))
        if "visual.cue" in caps:
            preferences = engine.get_visual_preferences(cid)
            if preferences["auto_images"]:
                choices.extend(_visual_offers(db, cid, aid, loc, state_options, caps, preferences))
    return choices


def _equipment_offers(engine, db, cid, aid, loc, fights):
    equipment = EquipmentKernel(engine)
    snapshot = equipment.snapshot_db(db, cid, "character", aid, limit=128,
                                     public_actor_kind="character", public_actor_id=aid)
    choices = [_choice("Review your equipment", "equipment.interact", action="snapshot")]
    units = {}
    for unit in snapshot["units"]:
        units.setdefault(unit["item_id"], []).append(unit)
    unit_labels = {}
    for item_units in units.values():
        for number, unit in enumerate(item_units, start=1):
            label = unit["name"] if len(item_units) == 1 else f"{unit['name']} (unit {number})"
            unit_labels[unit["unit_id"]] = label
            unit["label"] = label
            if not fights and unit["equipped"] and not unit["maintenance_locked"]:
                choices.append(_choice(f"Unequip {label} · {ACTIVITY_TIME.default_minutes} min",
                                       "equipment.interact", action="unequip", unit_id=unit["unit_id"]))
    for item in snapshot["options"]:
        item_id = item["item_id"]
        candidates = list(units.get(item_id, []))
        if item["available_unbound"] >= 1:
            candidates.append({"unit_id": None, "equipped": False, "maintenance_locked": False,
                               "label": item["name"] if not candidates else f"Unbound {item['name']}",
                               "charges_remaining": item["unit_semantics"]["charge_capacity"],
                               "durability_remaining": item["unit_semantics"]["durability_max"]})
        if not fights and item["can_equip"]:
            for unit_id in item["equip_unit_ids"]:
                label = unit_labels.get(unit_id, item["name"])
                choices.append(_choice(f"Equip {label} · {ACTIVITY_TIME.default_minutes} min",
                                       "equipment.interact", action="equip", item_id=item_id, unit_id=unit_id))
            if not item["equip_unit_ids"] and item["available_unbound"] >= 1:
                choices.append(_choice(f"Equip {item['name']} · {ACTIVITY_TIME.default_minutes} min",
                                       "equipment.interact", action="equip", item_id=item_id))
        if not fights and (item["use_actions"] or item["maintenance_actions"]):
            profile = equipment._profile_db(db, cid, item_id)
            choices.extend(_item_use_offers(engine, db, cid, item, profile, candidates))
            choices.extend(_maintenance_offers(engine, db, cid, aid, profile, candidates,
                                               snapshot["maintenance"]["services"]))
    if not fights:
        choices.extend(_maintenance_job_offers(engine, db, cid, aid, loc, snapshot["maintenance"]["jobs"]))
    return choices


def _item_use_offers(engine, db, cid, item, profile, units):
    choices = []
    rules = RulesKernel(engine)
    version = rules._config_db(db, cid, create=False)["rules_version"]
    for key, action in profile["use_actions"].items():
        row = db.execute("SELECT * FROM rule_activities WHERE campaign_id=? AND id=? AND enabled=1",
                         (cid, action["activity_id"])).fetchone()
        if row is None:
            continue
        activity = rules._decode_activity(row)
        # A self-targeting item fixes its own target. Other items still need a
        # player-supplied target, area or destination.
        if activity["targeting"].get("mode") != "self" or activity["rules_version"] not in {"both", version}:
            continue
        for unit in units:
            if unit["maintenance_locked"] or (action["requires_equipped"] and not unit["equipped"]):
                continue
            if (unit["charges_remaining"] or 0) < action["charge_cost"]:
                continue
            if (unit["durability_remaining"] or 0) < action["durability_cost"]:
                continue
            terms = [f"Use {unit['label']} · {activity['name']}", f"{ACTIVITY_TIME.default_minutes} min"]
            costs = []
            if action["charge_cost"]:
                costs.append(f"{action['charge_cost']} charge(s)")
            if action["durability_cost"]:
                costs.append(f"{action['durability_cost']} durability")
            if action["consume_unit"]:
                costs.append("consumes 1 item")
            terms.extend(costs)
            if activity["consumption"]:
                costs.append("Activity resources also required (details not quoted)")
            reference = {"unit_id": unit["unit_id"]} if unit["unit_id"] else {}
            choices.append(_choice(" · ".join(terms), "equipment.interact", action="use",
                                   item_id=item["item_id"], use_action=key, **reference, review={
                "prerequisites": ("An equipped item" if action["requires_equipped"] else "An available item")
                                 + " and any required charges, durability or activity resources",
                "cost": " · ".join(costs) or "No charges, durability or item spent",
                "risk": "The result depends on the item and its activity.",
                "next_step": "Check the effect and remaining item condition or charges.",
            }))
    return choices


def _maintenance_offers(engine, db, cid, aid, profile, units, services):
    choices = []
    equipment = EquipmentKernel(engine)
    rules = RulesKernel(engine)
    for action, recipe in profile["maintenance_actions"].items():
        applicable = [service for service in services if service["service_kind"] == recipe["service_kind"]]
        if not applicable:
            continue
        if any(equipment.physical_item_balance_db(db, cid, "character", aid, material)["available"] + 1e-9 < qty
               for material, qty in recipe["material_costs"].items()):
            continue
        if any(rules.available_resource_db(db, cid, "character", aid, key)["available"] < qty
               for key, qty in recipe["rule_resource_costs"].items()):
            continue
        costs = []
        withheld_material = False
        for material, qty in recipe["material_costs"].items():
            row = db.execute(
                f"""SELECT name FROM item_defs WHERE campaign_id=? AND id=?
                    AND {public_visibility_sql('metadata_json')}
                    AND json_type(metadata_json,'$.private') IS NOT 'true'""",
                (cid, material),
            ).fetchone()
            if row:
                costs.append(f"{qty:g} {' '.join(row['name'].split())[:100]}")
            else:
                withheld_material = True
        if withheld_material:
            costs.append("other materials (details not shown)")
        if recipe["rule_resource_costs"]:
            costs.append("character resources (details not quoted)")
        maximum = profile["durability_max" if action == "repair" else "charge_capacity"]
        column = "durability_remaining" if action == "repair" else "charges_remaining"
        for unit in units:
            if not unit["unit_id"] or unit["equipped"] or unit["maintenance_locked"]:
                continue
            if maximum is None or unit[column] is None or unit[column] >= maximum:
                continue
            for service in applicable:
                service_id = service["service_id"]
                name = db.execute("SELECT name FROM town_services WHERE campaign_id=? AND id=?",
                                  (cid, service_id)).fetchone()["name"]
                label = f"{action.capitalize()} {unit['label']} at {name} · ready in {recipe['duration_minutes']} min"
                choices.append(_choice(label, "equipment.interact", action=action,
                                       unit_id=unit["unit_id"], service_id=service_id, review={
                    "prerequisites": "An unequipped item, an available local service and the required inputs",
                    "cost": "Reserved when you start · " + " · ".join(costs),
                    "time": f"0 min to start · {recipe['duration_minutes']} min of service",
                    "risk": "The item is unavailable during service. The work can be interrupted.",
                    "next_step": "Check service progress and the item before equipping it again.",
                }))
    return choices


def _maintenance_job_offers(engine, db, cid, aid, loc, jobs):
    maintenance = EquipmentMaintenanceKernel(engine)
    choices = []
    for job in jobs:
        row = db.execute(
            f"""SELECT d.name FROM item_defs d JOIN inventories i
                ON i.campaign_id=d.campaign_id AND i.item_id=d.id
                WHERE d.campaign_id=? AND d.id=? AND i.owner_kind='character' AND i.owner_id=?
                  AND i.qty>0 AND {public_visibility_sql('d.metadata_json')}
                  AND {public_visibility_sql('i.metadata_json')}""", (cid, job["item_id"], aid),
        ).fetchone()
        label = f"{job['action']} · {row['name']}" if row else "item maintenance"
        choices.append(_choice(f"Cancel {label}", "equipment.interact", action="cancel_maintenance",
                               job_id=job["job_id"], review={
            "prerequisites": "Your active or interrupted maintenance job",
            "cost": "Releases the reserved inputs",
            "risk": "The job ends and the item does not receive the scheduled service.",
            "next_step": "Check the item's availability and released inputs.",
        }))
        if job["status"] != "interrupted" or row is None:
            continue
        try:
            service = maintenance._service_db(
                db, cid, job["service_id"], location_id=loc, service_kind=job["service_kind"],
                include_job_id=job["job_id"], require_public=True,
                public_actor_kind="character", public_actor_id=aid,
            )
        except ActionContractError:
            continue
        choices.append(_choice(f"Resume {label} at {service['name']} · {job['remaining_minutes']} min remaining",
                               "equipment.interact", action="resume_maintenance", job_id=job["job_id"], review={
            "prerequisites": "Your interrupted maintenance job at its service site",
            "cost": "Keeps the original inputs reserved",
            "time": f"0 min to resume · {job['remaining_minutes']} min of service remaining",
            "risk": "Service can be interrupted again.",
            "next_step": "Check the updated service progress before using the item.",
        }))
    return choices


def _visible_maps(engine, db, cid, aid):
    maps = {row["id"]: row for row in db.execute("SELECT * FROM spatial_maps WHERE campaign_id=?", (cid,))
            if _visible(engine._loads(row["metadata_json"]))}
    return WorldSystemsKernel(engine)._viewer_route_maps_db(db, cid, maps, "character", aid)


def _map_offers(engine, db, cid, maps):
    if not maps:
        return []
    choices = []
    connected = set()

    def accessible(point):
        tile = db.execute(
            "SELECT walkable,state_json FROM spatial_tiles WHERE campaign_id=? AND map_id=? AND x=? AND y=? AND z=?",
            (cid, point["map_id"], point["x"], point["y"], point["z"])).fetchone()
        if tile is None:
            return bool(maps[point["map_id"]]["default_walkable"])
        return bool(tile["walkable"]) and _visible(engine._loads(tile["state_json"]))

    for row in db.execute("SELECT * FROM spatial_portals WHERE campaign_id=? AND enabled=1 ORDER BY id", (cid,)):
        metadata = engine._loads(row["metadata_json"])
        if not _visible(metadata) or row["from_map_id"] not in maps or row["to_map_id"] not in maps:
            continue
        start, goal = ({"map_id": row[f"{p}_map_id"], **{k: row[f"{p}_{k}"] for k in ("x", "y", "z")}}
                       for p in ("from", "to"))
        if not accessible(start) or not accessible(goal):
            continue
        connected.update((start["map_id"], goal["map_id"]))
        directions = [(start, goal), (goal, start)] if row["bidirectional"] else [(start, goal)]
        for origin, destination in directions:
            locations = [f"{maps[point['map_id']]['name']} ({point['x']}, {point['y']}, {point['z']})"
                         for point in (origin, destination)]
            choices.append(_choice("Preview map route · " + " to ".join(locations), "space.route",
                                   mode="map", start=origin, goal=destination))
    # A standalone local map can contain a public walking path without
    # portals. Preview a short crossing of a real path tile. Never imply
    # these coordinates are the character's position or move the actor.
    for mid in sorted(maps.keys() - connected):
        area = maps[mid]
        for tile in db.execute(
            """SELECT x,y,z,state_json FROM spatial_tiles WHERE campaign_id=? AND map_id=?
               AND walkable=1 AND terrain IN ('path','road','trail') ORDER BY x,y,z""", (cid, mid)):
            if not _visible(engine._loads(tile["state_json"])):
                continue
            point = {k: tile[k] for k in ("x", "y", "z")}
            for axis in ("x", "y"):
                if not area["min_" + axis] < tile[axis] < area["max_" + axis]:
                    continue
                ends = [dict(point, map_id=mid, **{axis: point[axis]+delta}) for delta in (-1, 1)]
                if all(accessible(end) for end in ends):
                    label = " to ".join(f"({p['x']}, {p['y']}, {p['z']})" for p in ends)
                    choices.append(_choice(f"Preview path across {area['name']} · {label}", "space.route",
                                           mode="map", start=ends[0], goal=ends[1]))
                    break
            else:
                continue
            break
    return choices


def _environment_offers(engine, db, cid, aid, loc, maps):
    choices = [_choice("Inspect the current environment", "environment.interact", action="inspect",
                       target={"type": "location", "id": loc})]
    local_maps = {mid for mid, row in maps.items() if row["scope_type"] == "location" and row["scope_id"] == loc}
    if not local_maps:
        return choices
    kernel = EnvironmentKernel(engine)
    effects = {row["target_key"] for row in db.execute(
        f"""SELECT e.target_key FROM environment_effects e JOIN environment_targets t
            ON e.campaign_id=t.campaign_id AND e.target_key=t.target_key
            WHERE e.campaign_id=? AND t.location_id=? AND e.active=1 AND e.effect_type='fire'
              AND {public_visibility_sql('t.state_json')} AND {public_visibility_sql('e.state_json')}
              AND json_type(t.state_json,'$.private') IS NOT 'true'
              AND json_type(e.state_json,'$.private') IS NOT 'true'""", (cid, loc))}
    targets = []
    for tile in db.execute(
        f"""SELECT * FROM spatial_tiles WHERE campaign_id=? AND {public_visibility_sql('state_json')}
            AND json_type(state_json,'$.private') IS NOT 'true'
            AND map_id IN ({','.join('?' for _ in local_maps)}) ORDER BY map_id,z,y,x""",
        (cid, *sorted(local_maps)),
    ):
        coords = {key: tile[key] for key in ("map_id", "x", "y", "z")}
        key = kernel._target_key("tile", "", **coords)
        if tile["terrain_hp"] is None and key not in effects:
            continue
        label = f"{tile['terrain']} · {maps[tile['map_id']]['name']} ({tile['x']}, {tile['y']}, {tile['z']})"
        targets.append((label, {"type": "tile", **coords}, key in effects))
    if not targets:
        return choices
    sources = _environment_sources(kernel, db, cid, aid, loc)
    for label, target, burning in targets:
        choices.append(_choice(f"Inspect {label}", "environment.interact", action="inspect", target=target))
        for action, method, name, source in sources:
            if (action == "ignite") == burning:
                continue
            details = {"method": method} if method else {}
            choices.append(_choice(f"{action.capitalize()} {label} with {name} · {ENVIRONMENT_TIME.default_minutes} min",
                                   "environment.interact", action=action, target=target, source=source, **details))
    return choices


def _environment_sources(kernel, db, cid, aid, loc):
    sources = []
    for row in db.execute(
        f"""SELECT d.id,d.name FROM item_defs d JOIN inventories i ON i.campaign_id=d.campaign_id AND i.item_id=d.id
            WHERE d.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0
              AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}
              AND json_type(d.metadata_json,'$.private') IS NOT 'true'
              AND json_type(i.metadata_json,'$.private') IS NOT 'true'
            ORDER BY d.name,d.id""", (cid, aid),
    ):
        source = {"type": "item", "item_id": row["id"]}
        for action, purpose, method in (("ignite", "ignite", None), ("extinguish", "extinguish", None),
                                        ("douse", "extinguish", "water")):
            try:
                kernel._validate_public_source_db(db, cid, aid, loc, source, purpose=purpose, method=method)
            except (KeyError, ValueError, PermissionError):
                continue
            sources.append((action, method if action == "extinguish" else None, row["name"], source))
    return sources


def _visual_offers(db, cid, aid, loc, state_options, caps, preferences):
    choices = []
    if preferences["character_reference"]:
        choices.append(_choice("Prepare your character illustration", "visual.cue",
                               trigger_type="character_reference", entity_id=aid))
    if preferences["major_npc_reference"]:
        for npc in db.execute(
            f"""SELECT id,name FROM npcs WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
                AND importance='major' AND {public_visibility_sql('stats_json')}
                AND json_type(stats_json,'$.private') IS NOT 'true' ORDER BY name,id""", (cid, loc),
        ):
            choices.append(_choice(f"Prepare an illustration of {npc['name']}", "visual.cue",
                                   trigger_type="npc_reference", entity_id=npc["id"]))
    # A manual establishing shot can be requested again for the current place.
    # Leave automatic first-arrival decisions and caching to the cue provider.
    if preferences["new_location"] and loc:
        choices.append(_choice("Prepare an arrival view of this location", "visual.cue",
                               trigger_type="new_location", location_id=loc))
    decision_actions = {"actor.move", "combat.start", "combat.end"}
    labels = list(dict.fromkeys(choice["label"][:200] for choice in state_options
                                if choice["capability"] in decision_actions and choice["capability"] in caps))[:5]
    if len(labels) < 2:
        # Stay grounded in current published actions even in a single room.
        for choice in state_options:
            if choice["capability"] in caps and choice["capability"] in {
                    "player.wilderness.interact", "world.advance", "player.interact"}:
                label = choice["label"][:200]
                if label not in labels:
                    labels.append(label)
                if len(labels) == 2:
                    break
    if preferences["event_choice"] and len(labels) >= 2:
        choices.append(_choice("Prepare an illustration of your current choices", "visual.cue",
                               trigger_type="event_choice", choice_options=labels))
    return choices
