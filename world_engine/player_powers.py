"""Local, actor-owned setting choices. Rules retains activation and cost authority."""
from .rules import RulesKernel


def _label(text):
    return " ".join(str(text or "").split())[:100]


def _costs(kernel, db, cid, aid, specs):
    costs = {}
    if not isinstance(specs, list) or len(specs) > 8:
        return None
    for spec in specs:
        if not isinstance(spec, dict):
            return None
        key = spec.get("resource")
        amount = spec.get("amount", 1)
        if key == "spell_slot":
            level = spec.get("minimum_level", 1)
            if type(level) is not int or not 1 <= level <= 9:
                return None
            key = f"spell_slot:{level}"
        if not isinstance(key, str) or not key or type(amount) is not int or amount <= 0:
            return None
        costs[key] = costs.get(key, 0) + amount
    labels = []
    for key, amount in costs.items():
        available = kernel.available_resource_db(db, cid, "character", aid, key)["available"]
        if available < amount:
            return None
        labels.append(f"{amount} {_label(key)} ({available} available)")
    return labels


def power_options(engine, cid, aid):
    """Only self-targeted healing and utility powers from trusted setting setup."""
    rules = RulesKernel(engine)
    options = []
    with engine._db() as db:
        actor = db.execute("SELECT hp,status FROM characters WHERE campaign_id=? AND id=?", (cid, aid)).fetchone()
        if not actor or actor["status"] != "alive" or actor["hp"] <= 0:
            return []
        if db.execute("""SELECT 1 FROM rule_effects e JOIN rule_activities a
                ON e.campaign_id=a.campaign_id AND e.source_activity_id=a.id
                WHERE e.campaign_id=? AND e.target_kind='character' AND e.target_id=? AND e.active=1
                AND json_type(a.special_json,'$._setting_rules_setup')='object' LIMIT 1""", (cid, aid)).fetchone():
            options.append({"label": "Investigate effects on yourself", "capability": "rules.generic",
                            "parameters": {"operation": "list_effects", "payload": {"active_only": True}}})
        version = rules._config_db(db, cid, create=False)["rules_version"]
        rows = db.execute("""SELECT a.* FROM rule_activities a JOIN rule_actor_objects g
            ON g.campaign_id=a.campaign_id AND g.object_id=a.object_id
            WHERE a.campaign_id=? AND g.actor_kind='character' AND g.actor_id=?
              AND a.enabled=1 AND a.rules_version IN ('both',?)
              AND a.activity_type IN ('heal','utility') AND a.activation='action'
              AND json_extract(a.targeting_json,'$.mode')='self'
              AND json_type(a.special_json,'$._setting_rules_setup')='object'
            ORDER BY a.id LIMIT 32""", (cid, aid, version))
        for row in rows:
            activity = rules._decode_activity(row)
            costs = _costs(rules, db, cid, aid, activity["consumption"])
            if costs is None:
                continue
            label = " · ".join(["Use " + _label(activity["name"]) + " on yourself", *costs])
            options.append({"label": label, "capability": "rules.generic",
                            "review": {"cost": "Spend " + " · ".join(costs) if costs else "No ability resources spent"},
                            "parameters": {"operation": "resolve_activity",
                                           "payload": {"activity_id": activity["id"], "targets": []}}})
    return options


def _effect(row):
    return {"name": _label(row.get("name")),
            "condition": _label(row.get("condition_name") or row.get("condition")),
            "resistances": [_label(x) for x in (row.get("modifiers") or {}).get("resistances", [])[:16]]}


def _strike_outcome(result, request):
    """Only report the one attack the player explicitly targeted in combat."""
    activity = result.get("activity") or {}
    rows = result.get("results") or []
    if (not request or not request.get("combat_id") or result.get("cancelled") is not False
            or request.get("activity_id") != activity.get("id")
            or activity.get("activity_type") != "attack"
            or (activity.get("targeting") or {}).get("mode") != "single" or len(rows) != 1):
        return {}
    target = rows[0].get("target") or {}
    if (target.get("kind") != "npc" or not target.get("id")
            or request.get("targets") != [{"kind": "npc", "id": target["id"]}]):
        return {}
    hit = rows[0].get("hit")
    if type(hit) is not bool:
        return {}
    detail = {"hit": hit}
    damage = rows[0].get("damage")
    if hit and isinstance(damage, dict):
        applied = damage.get("applied_total")
        if type(applied) is int and applied >= 0:
            detail["damage_applied"] = applied
    return detail


def power_receipt(result, *, request=None):
    """Do not copy caster identities, setting metadata, rolls or reaction internals."""
    if isinstance(result, list):
        return {"effects": [_effect(row) for row in result[:32] if isinstance(row, dict)]}
    if not isinstance(result, dict):
        return {}
    rows = result.get("results", [])
    return {**_strike_outcome(result, request),
            "activity_id": result.get("activity_id") or (result.get("activity") or {}).get("id"),
            "cancelled": bool(result.get("cancelled")),
            "consumption": [{k: entry[k] for k in ("resource", "amount", "remaining")}
                            for entry in result.get("consumption", [])[:8]],
            "healed": sum(row.get("healing", {}).get("actual_healing", 0) for row in rows),
            "effects": [_effect(e) for row in rows for e in row.get("effects", [])][:32]}
