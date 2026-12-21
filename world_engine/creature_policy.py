"""Shared individual creature policies. Callers own campaign time and transactions."""

from .creature_body import (
    CREATURE_SCHEMA,
    NEEDS,
    bind_db,
    die,
    load,
    release_db,
    validate_profile,
)
from .creature_habitat import (
    cached,
    carrying,
    exits,
    feed,
    feeding_options,
    move,
    resources,
    scents,
    sign,
    site,
    weather,
    weather_signs,
)
from .creature_social import birth_if_due, danger_nearby, interact, social_options
from .npc_life import NpcLifeKernel

__all__ = ["CREATURE_SCHEMA", "LABELS", "act_db", "bind_db", "delegate_db", "release_db",
           "step_db", "validate_profile", "view_db"]

LABELS = {
    "drink": "Drink water", "eat": "Eat carried food", "forage": "Forage and eat",
    "carry": "Pick up food", "cache": "Hide food here", "recover": "Retrieve hidden food",
    "rest": "Rest here", "shelter": "Seek shelter", "flee": "Move away from danger",
    "defend": "Defend this territory", "mark": "Mark this territory",
    "follow_scent": "Follow a fresh scent", "explore": "Explore a nearby route",
    "bond": "Approach gently", "withdraw": "Withdraw from contact",
    "join_pack": "Join a pack", "leave_pack": "Leave the pack",
    "mate": "Seek a mate", "nurse": "Care for young", "seek_care": "Accept care",
    "stop_travel": "Stop travelling",
}


def view_db(engine, db, cid, kind, actor_id):
    b = load(engine, db, cid, kind, actor_id)
    # A missing or concealed player stays bound. Returning None there would
    # incorrectly hand public controllers an ordinary human action surface.
    if b is not None and (kind == "character" or (b.visible and b.actor["status"] != "missing")):
        return _status(b)


def step_db(engine, db, cid, when):
    actors = db.execute("""SELECT actor_kind,actor_id FROM creature_state WHERE campaign_id=?
        AND dead=0 AND (last_tick IS NULL OR last_tick<?) ORDER BY actor_kind,actor_id""",
                        (cid, when.isoformat())).fetchall()
    if not actors:
        return 0
    weather_signs(db, cid, when)
    offset = (when.toordinal() * 24 + when.hour) % len(actors)
    count = 0
    for kind, actor_id in actors[offset:] + actors[:offset]:
        b = load(engine, db, cid, kind, actor_id, when)
        if b is None:
            continue
        db.execute("UPDATE creature_state SET last_tick=? WHERE campaign_id=? AND actor_kind=? AND actor_id=?",
                   (when.isoformat(), *b.key))
        count += _hour(b)
    return count


def act_db(engine, db, cid, kind, actor_id, action):
    b = load(engine, db, cid, kind, actor_id)
    if b is None or b.delegated or b.kind != "character" or not isinstance(action, str):
        raise ValueError("Manual creature control is unavailable.")
    choice = _assess(b)[0].get(action)
    if not choice:
        raise ValueError("That creature action is unavailable.")
    _perform(b, choice, manual=True)
    return view_db(engine, db, cid, kind, actor_id)


def delegate_db(engine, db, cid, kind, actor_id, enabled):
    b = load(engine, db, cid, kind, actor_id)
    if (not b or kind != "character" or type(enabled) is not bool
            or (enabled and not b.available())):
        raise ValueError("Creature delegation is unavailable.")
    trip = b.state.get("travel")
    if not enabled and b.delegated and trip and trip.get("delegated"):
        b.state["travel"] = None
        b.record("interrupted", "Delegation ended.", trip["destination"], remaining=trip["remaining"])
    b.delegated = enabled
    b.save()
    return _status(b)


def _assess(b):
    """One read-only, bounded candidate set for discovery, planning and execution."""
    choices = {}
    senses = {"scent": "none", "sheltered": False, "threat": False, "rival_sign": False, "strongest_bond": 0}

    def offer(action, score, reason, target=None, **kwargs):
        if action not in choices or choices[action]["score"] < score:
            choices[action] = dict(action=action, reason=reason, score=score, target=target, **kwargs)

    here = site(b)
    if here is None or not b.available():
        return choices, senses
    s, p = b.state, b.profile
    wet, stress = weather(b)
    routes = exits(b)
    trail, destination, rival = scents(b, routes, wet)
    danger, bond = social_options(b, offer)
    danger |= here.get("creature_threat") is True
    den = here.get("creature_shelter") in p["shelter_tags"]
    sheltered = den and s["sheltered_at"] == b.location
    senses.update(scent=trail, sheltered=sheltered, threat=danger, rival_sign=rival, strongest_bond=bond)
    if s.get("travel"):
        choices.clear()
        offer("stop_travel", 0, "Stop the journey here.")
        return choices, senses
    feeding_options(b, offer)
    offer("rest", s["fatigue"] - (22 if sheltered else 35),
          "Rest under cover." if sheltered else "Recover from exertion.")
    if den and not sheltered:
        offer("shelter", 10 + stress, "Take cover here.", b.location)
    if b.stage != "dependent":
        if s["territory"] != b.location and not rival and not danger:
            offer("mark", 4 if not s["territory"] else -1, "Leave a territorial sign.", b.location)
        pressures = {"thirst": 0 if "drink" in choices else s["thirst"],
                     "hunger": 0 if {"eat", "forage", "recover"}.intersection(choices) else s["hunger"]}
        missing = max(pressures.values())
        for dest, (state, hours, duration) in routes.items():
            # Only the immediate public exit and local trail can justify a
            # direction. Never look ahead at another location's raw stock.
            cost = hours + 4 * int(b.injured)
            if danger or rival:
                offer("flee", (120 if danger else 35) - cost, "Avoid a threat.", dest, hours=hours, duration=duration)
            if not den and state.get("creature_shelter") in p["shelter_tags"]:
                offer("shelter", stress - cost, "Find cover nearby.", dest, hours=hours, duration=duration)
            if dest == destination:
                offer("follow_scent", max(missing - 20, 7) - cost, "Follow a fresh trail.", dest, hours=hours,
                      duration=duration)
            for need, pressure in pressures.items():
                if pressure >= 30 and b.recalls(need, dest):
                    reason = "Return to a familiar water source." if need == "thirst" else "Return to a familiar feeding site."
                    offer("explore", pressure - 20 - cost, reason, dest, hours=hours, duration=duration)
            offer("explore", missing - 35 - cost, "Search beyond this site.", dest, hours=hours, duration=duration)
    return choices, senses


def _status(b):
    choices, senses = _assess(b)
    s = b.state
    travel = s.get("travel")
    alive = b.actor["status"] == "alive" and not b.dead
    return dict(
        species=b.profile["species"], stage=b.stage, age_hours=b.age, alive=alive,
        delegated=b.delegated, mobile=b.mobile and bool(choices), carrying=carrying(b), cached=cached(b),
        carry_limit=b.capacity, cache_limit=b.profile["cache_limit"], rank=s["rank"] if s["pack"] else 0,
        pack_member=bool(s["pack"]), expecting=bool(s["expecting"]), territory=s["territory"] == b.location,
        last_action=s["last_action"], reason=s["reason"],
        travel=({"remaining_hours": travel["remaining"], "action": travel["action"]} if travel else None),
        choices=[{"action": name, "label": LABELS[name]} for name in choices] if not b.delegated else [],
        **{k: s[k] for k in NEEDS}, **senses,
    )


def _choose(choices, senses):
    candidates = dict(choices)
    reason = "The trail has faded." if senses["scent"] == "faded" else "No urgent opportunity."
    candidates["wait"] = {"action": "wait", "reason": reason, "score": 0, "target": None}
    # This is the same bounded planner used by AgencyKernel._create_plan_db.
    # Each candidate resolves one review interval. Minimize lost benefit
    # against the best eligible choice, including doing nothing.
    best = max(c["score"] for c in candidates.values())
    actions = [{"id": key, "effects": {"reviewed": True},
                    "cost": best - c["score"] + (0 if key == "wait" else 1)}
               for key, c in candidates.items()]
    plan = NpcLifeKernel.plan({}, {"reviewed": True}, actions, max_depth=1, max_expanded=2)
    return candidates[plan["plan"][0]]


def _perform(b, c, manual=False):
    s, action, target = b.state, c["action"], c["target"]
    result = {"hours": 1}
    before = {k: s[k] for k in NEEDS}
    if "hours" in c:
        # Manual actions run immediately before their paid clock interval.
        # Autonomous decisions run on the closing boundary of that interval.
        remaining = c["hours"] - int(not manual)
        s["sheltered_at"] = None
        if remaining:
            s["travel"] = {"action": action, "origin": b.location, "destination": target,
                           "hours": c["hours"], "remaining": remaining, "delegated": b.delegated,
                           "duration": c["duration"]}
        else:
            move(b, target, action)
        result["remaining"] = remaining
    elif action == "stop_travel":
        s["travel"] = None
    elif action == "shelter":
        s["sheltered_at"] = b.location
    elif action == "rest":
        s["fatigue"] -= 40 if s["sheltered_at"] == b.location else 22
    elif action == "mark":
        sign(b, "territory")
    elif "item" in c:
        feed(b, c)
        if "node" in c and "need" in c:
            b.remember(c["need"])
        result.update(item=c["item"], units=1)
        if action == "seek_care":
            result.update(interact(b, c))
    elif action != "wait":
        result.update(interact(b, c))
    result["need_delta"] = {k: min(100, max(0, s[k])) - before[k] for k in NEEDS}
    b.record(action, c["reason"], target, **result)
    b.save()


def _advance_trip(b, available):
    trip = b.state["travel"]
    dest, action = trip["destination"], trip["action"]
    here = site(b)
    link = exits(b).get(dest) if available and here is not None else None
    if (not link or b.location != trip["origin"] or link[1] != trip["hours"] or link[2] != trip.get("duration")
            or (action != "flee" and (here.get("creature_threat") is True or danger_nearby(b)))
            or (action == "follow_scent" and scents(b, {dest: link}, weather(b)[0])[1] != dest)
            or (action == "shelter" and link[0].get("creature_shelter") not in b.profile["shelter_tags"])):
        b.record("interrupted", "Travel conditions changed.", dest, remaining=trip["remaining"])
        b.state["travel"] = None
        return
    trip["remaining"] -= 1
    if not trip["remaining"]:
        move(b, dest, action)
        b.state["travel"] = None
        b.record(action, "Reached the destination.", dest, remaining=0, journey_hours=trip["hours"])


def _physiology(b):
    s = b.state
    old_stage = b.stage
    b.age += 1
    if s["territory"] and b.age - s.get("marked_age", 0) >= 24 * max(1, b.profile["scent_range"]):
        s["territory"] = None
        b.db.execute("""DELETE FROM creature_signs WHERE campaign_id=? AND actor_kind=?
                        AND actor_id=? AND sign='territory'""", b.key)
    if b.age >= b.profile["lifespan_hours"]:
        die(b, "Old age.")
        return False
    if b.stage != old_stage:
        b.record("growth", "Life stage changed.", stage=b.stage)
        # Growth repairs immature capacity without reviving a fallen actor.
        if old_stage in {"dependent", "juvenile"} and b.actor["hp"] > 0:
            b.actor["hp"] = min(b.actor["max_hp"], b.actor["hp"] + max(1, b.actor["max_hp"] // 3))
            b.db.execute(f"UPDATE {b.engine._actor_table(b.kind)} SET hp=?,updated_at=? WHERE campaign_id=? AND id=?",
                         (b.actor["hp"], b.engine._now(), b.cid, b.aid))
    here = site(b)
    remembered = s.get("sites", {})
    for need, memory in list(remembered.items()):
        if (not b.recalls(need, memory["location"])
                or (here is not None and b.location == memory["location"] and b.available()
                    and not any(k == need for k, _ in resources(b)))):
            del remembered[need]
    if (here is None or s["sheltered_at"] != b.location
            or here.get("creature_shelter") not in b.profile["shelter_tags"]):
        s["sheltered_at"] = None
    stress = 0 if s["sheltered_at"] else weather(b)[1]
    s["hunger"] += 3 if b.stage == "dependent" or s["expecting"] else 2
    s["thirst"] += 3 + stress // 30
    s["fatigue"] += 2 + int(b.stage == "old" or b.injured)
    for key in NEEDS:
        s[key] = min(100, s[key])
    cause = ("Dehydration." if s["thirst"] >= 100 else "Starvation." if s["hunger"] >= 100
             else "Exposure." if stress >= 70 and b.age % 6 == 0 else None)
    if cause:
        if b.actor["hp"] <= 1:
            die(b, cause)
            return False
        b.actor["hp"] -= 1
        b.db.execute(f"UPDATE {b.engine._actor_table(b.kind)} SET hp=?,updated_at=? WHERE campaign_id=? AND id=?",
                     (b.actor["hp"], b.engine._now(), b.cid, b.aid))
        b.record("injury", cause, hp=b.actor["hp"])
    birth_if_due(b)
    return True


def _hour(b):
    if b.actor["status"] == "dead":
        release_db(b.engine, b.db, *b.key)
        return 0
    if b.actor["status"] != "alive":
        if b.state.get("travel") or b.delegated:
            b.state["travel"] = None
            b.delegated = False
            b.record("interrupted", "Actor is absent.")
            b.save()
        return 0
    if not _physiology(b):
        return 0
    available = b.available()
    if b.state.get("travel"):
        _advance_trip(b, available)
    elif available and (b.kind == "npc" or b.delegated):
        choices, senses = _assess(b)
        _perform(b, _choose(choices, senses))
        return 1
    elif not available and (b.kind == "npc" or b.delegated):
        b.record("interrupted", "Unable to act.", hours=1)
    b.save()
    return 0
