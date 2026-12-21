"""Local social choices. No population cohort or aggregate stock represents a child."""
from __future__ import annotations

from hashlib import sha256

from .creature_body import bind_db, load, occupied
from .creature_habitat import provisions, sign
from .public_visibility import animal_actor, is_publicly_visible


def trust(b, source, target):
    row = b.db.execute("""SELECT trust FROM relationships WHERE campaign_id=? AND
        source_id=? AND target_id=?""", (b.cid, source, target)).fetchone()
    return row[0] if row else 0


def change_trust(b, source, target, delta, reason):
    from .simulation import SimulationKernel
    SimulationKernel(b.engine)._relationship_delta_in_txn(
        b.db, b.cid, source, target, {"trust": delta}, reason, b.revision,
        b.when.isoformat(), "creature_social")


def nearby(b):
    """Bound the actor's social scan to living, visible occupants of the site."""
    for kind, table, field in (("npc", "npcs", "stats_json"), ("character", "characters", "notes_json")):
        for row in b.db.execute(f"""SELECT id,{field},conditions_json FROM {table}
            WHERE campaign_id=? AND location=? AND status='alive' AND hp>0 AND id<>?
            ORDER BY id LIMIT 16""", (b.cid, b.location, b.aid)):
            meta = b.engine._loads(row[field])
            if not is_publicly_visible(meta) or meta.get("private"):
                continue
            other = load(b.engine, b.db, b.cid, kind, row["id"], b.when)
            if other:
                if other.available() and not other.state.get("travel"):
                    yield row["id"], meta, other
            elif kind == "npc" and not animal_actor(meta) and not b.engine._loads(row["conditions_json"]):
                yield row["id"], meta, None


def eligible_pair(b, other):
    if (b.profile["species"] != other.profile["species"]
            or not b.profile["reproduce"] or not other.profile["reproduce"]
            or b.profile["sex"] == other.profile["sex"]
            or b.stage != "adult" or other.stage != "adult"
            or b.injured or other.injured
            or (other.kind == "character" and not other.delegated)):
        return False
    for actor, mate in ((b, other), (other, b)):
        if (actor.state["expecting"] or actor.state.get("recover_until", 0) > actor.age
                or mate.aid in actor.state["parents"]
                or max(actor.state[k] for k in ("hunger", "thirst", "fatigue")) >= 50):
            return False
    return not set(b.state["parents"]).intersection(other.state["parents"])


def _rival(b, other):
    return bool(other and b.profile["species"] == other.profile["species"]
                and b.state["pack"] and other.state["pack"] and b.state["pack"] != other.state["pack"])


def danger_nearby(b):
    return any(meta.get("creature_threat") is True or _rival(b, other) or trust(b, b.aid, aid) < 0
               for aid, meta, other in nearby(b))


def social_options(b, offer):
    """Return whether a nearby rival presents a threat and the strongest local bond."""
    s = b.state
    danger = False
    strongest = 0
    independent = b.stage != "dependent"
    if independent and s["pack"]:
        offer("leave_pack", -1, "Leave the pack.", s["pack"])
    for aid, meta, other in nearby(b):
        bond = trust(b, b.aid, aid)
        strongest = max(strongest, bond)
        hostile = bond < 0 or meta.get("creature_threat") is True
        danger |= hostile
        if other is None:
            if not hostile and meta.get("creature_care") is True and not occupied(b, "npc", aid):
                for need, item in provisions(b, "npc", aid):
                    if s[need] > 0:
                        offer("seek_care", s[need] - 25, "Accept offered care.", aid,
                              item=item, need=need)
        elif b.profile["species"] == other.profile["species"]:
            pack = other.state["pack"]
            if _rival(b, other) or hostile:
                danger = True
                if (s["territory"] == b.location and b.stage == "adult" and not b.injured
                        and s["rank"] >= other.state["rank"] and s["fatigue"] < 70
                        and b.age >= s.get("defend_after", 0)):
                    offer("defend", 125, "Defend occupied territory.", aid)
                if pack and pack == s["pack"]:
                    offer("leave_pack", 115, "Leave a hostile pack.", pack)
                continue
            consent = trust(b, aid, b.aid)
            if (other.stage == "dependent" and b.aid in other.state["parents"] and independent
                    and max(s["hunger"], s["thirst"]) < 77):
                pressure = max(other.state["hunger"], other.state["thirst"])
                if pressure >= 20:
                    offer("nurse", pressure, "Feed dependent young.", aid, kind=other.kind)
            if (independent and other.stage != "dependent" and b.profile["pack_enabled"]
                    and other.profile["pack_enabled"] and not s["pack"]
                    and (other.kind == "npc" or other.delegated)
                    and bond >= 10 and consent >= 10):
                offer("join_pack", 19, "Join a trusted companion.", aid, kind=other.kind)
            if bond >= 20 and consent >= 20 and eligible_pair(b, other):
                offer("mate", 16, "Seek a receptive mate.", aid, kind=other.kind)
        if bond > 0 or hostile:
            offer("withdraw", 60 if hostile and bond > -20 else -1,
                  "Withdraw from contact.", aid)
        if not hostile and independent and bond < 40:
            offer("bond", 8 if bond < 20 else 3, "Build trust through contact.", aid)
    return danger, strongest


def interact(b, choice):
    action, aid = choice["action"], choice["target"]
    if action in {"bond", "seek_care", "withdraw", "defend"}:
        delta = {"bond": 10, "seek_care": 15, "withdraw": -20, "defend": -25}[action]
        change_trust(b, b.aid, aid, delta, action)
        if action == "defend":
            sign(b, "territory")
            b.state["defend_after"] = b.age + 6
            b.state["fatigue"] += 14
            change_trust(b, aid, b.aid, -25, "Territorial warning")
        return {"trust_delta": delta}
    if action == "leave_pack":
        b.state.update(pack="", rank=0)
        return {"pack_member": False}
    other = load(b.engine, b.db, b.cid, choice["kind"], aid, b.when)
    if (not other or not other.available() or other.location != b.location
            or other.state.get("travel") or b.profile["species"] != other.profile["species"]
            or (action in {"join_pack", "mate"} and other.kind == "character" and not other.delegated)):
        raise ValueError("The other creature is unavailable.")
    if action == "join_pack":
        # Joining cannot enroll another player. A solitary partner is the
        # reference for a prospective group until they independently join.
        pack = other.state["pack"] or f"group_{sha256(aid.encode()).hexdigest()[:16]}"
        b.state.update(pack=pack, rank=max(0, other.state["rank"] - 1))
        return {"pack_member": True, "rank": b.state["rank"]}
    if action == "mate":
        if not eligible_pair(b, other):
            raise ValueError("The other creature is unavailable.")
        mother = b if b.profile["sex"] == "female" else other
        father = other if mother is b else b
        due = mother.profile["gestation_hours"]
        mother.state["expecting"] = {"father": father.aid, "due_age": mother.age + due}
        for actor in (b, other):
            actor.state["fatigue"] += 10
            actor.state["recover_until"] = actor.age + due + mother.profile["wean_hours"]
        other.save()
        return {"gestation_hours": due}
    if action == "nurse":
        for need in ("hunger", "thirst"):
            amount = min(other.state[need], 32)
            other.state[need] -= amount
            b.state[need] += amount / 2
        other.save()
        change_trust(b, aid, b.aid, 10, "Parental care")
        return {"dependent_hunger": other.state["hunger"], "dependent_thirst": other.state["thirst"]}
    raise ValueError("Unknown creature interaction.")


def birth_if_due(b):
    pending = b.state["expecting"]
    if not pending or pending["due_age"] > b.age:
        return
    # Deterministic across retries. Binding a newborn never grants a human
    # loadout, a property right, a job, an account or a supply of food.
    identity = b.engine._dumps([*b.key, b.age, pending["father"]])
    token = sha256(identity.encode()).hexdigest()
    aid = "young_" + token[:24]
    profile = dict(b.profile, age_hours=0, sex="female" if int(token[-1], 16) % 2 else "male",
                   pack=b.state["pack"], rank=0, hunger=24, thirst=24, fatigue=0)
    hp = max(1, b.actor["max_hp"] // 3)
    b.db.execute("""INSERT INTO npcs(campaign_id,id,name,hp,max_hp,location,stats_json,updated_at)
        VALUES(?,?,?,?,?,?,?,?)""", (b.cid, aid, "Young " + profile["species"], hp, b.actor["max_hp"],
                                     b.location, b.engine._dumps({"wilderness_creature": True}), b.engine._now()))
    bind_db(b.engine, b.db, b.cid, "npc", aid, profile)
    child = load(b.engine, b.db, b.cid, "npc", aid, b.when)
    b.db.execute("""UPDATE creature_state SET last_tick=? WHERE campaign_id=? AND actor_kind=? AND actor_id=?""",
                 (b.when.isoformat(), *child.key))
    child.state["parents"] = [b.aid, pending["father"]]
    child.record("born", "Born dependent.", b.aid, hp=hp)
    child.save()
    b.state.update(expecting=None, last_birth=b.age)
    b.state["fatigue"] += 16
    b.record("birth", "Gestation completed.", aid, child_stage="dependent")
