"""One set of visible operations for profiled actors across public controllers."""
from .creature_policy import LABELS, view_db

WILDERNESS = "player.wilderness.interact"
WAIT = "world.advance"


def current(db, engine, cid, aid):
    view = view_db(engine, db, cid, "character", aid)
    if view is None and db.execute(
        "SELECT 1 FROM creature_state WHERE campaign_id=? AND actor_kind='character' AND actor_id=?",
        (cid, aid),
    ).fetchone():
        from .action_errors import ActionContractError
        raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE", stage="availability")
    return view


def permits(view, capability, params):
    if capability == WAIT:
        return view["alive"] and not params.get("activity_id") and params.get("minutes", 0) > 0
    if capability != WILDERNESS:
        return False
    if params.get("action") == "options":
        return True
    return params.get("action") == "creature" and any(
        c["action"] == params.get("behavior") for c in view["choices"]
    )


def offers(view, available):
    result = []
    if WILDERNESS in available:
        result.extend({"label": c["label"] + " · 60 min", "capability": WILDERNESS,
                       "parameters": {"action": "creature", "behavior": c["action"]}}
                      for c in view["choices"])
    if WAIT in available and view["alive"]:
        result.append({"label": "Wait 1 hour", "capability": WAIT, "parameters": {"minutes": 60}})
    return result


def nearby(db, engine, cid, location):
    """Observers see local activity only. Do not reveal a subject's reasons or destination."""
    from .public_visibility import is_publicly_visible
    result = []
    for name, meta, profile, state in db.execute("""
        SELECT n.name,n.stats_json,c.profile_json,c.state_json
        FROM npcs n JOIN creature_state c ON c.campaign_id=n.campaign_id
            AND c.actor_kind='npc' AND c.actor_id=n.id
        WHERE n.campaign_id=? AND n.location=? AND c.dead=0 AND n.status='alive' AND n.hp>0
        ORDER BY n.id LIMIT 16""", (cid, location)):
        info = engine._loads(meta)
        if is_publicly_visible(info) and not info.get("private"):
            result.append({"name": name, "species": engine._loads(profile)["species"],
                           "activity": LABELS.get(engine._loads(state)["last_action"], "In view")})
    return result
