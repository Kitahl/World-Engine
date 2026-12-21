from datetime import date, datetime, timezone


def age_years(birth_date, world_time):
    if not isinstance(birth_date, str) or not isinstance(world_time, str):
        return None
    try:
        born = date.fromisoformat(birth_date)
        if born.isoformat() != birth_date:
            return None
        moment = datetime.fromisoformat(world_time)
        if moment.utcoffset() is None:
            return None
        today = moment.astimezone(timezone.utc).date()
    except (ValueError, OverflowError):
        return None
    if born > today:
        return None
    # February 29 birthdays advance on March 1 in non-leap years.
    return today.year - born.year - (
        (today.month, today.day) < (born.month, born.day)
    )


def health_effects(age, conditions):
    active = {conditions} if isinstance(conditions, str) else set(conditions or ())
    fatigue = 2 if type(age) is int and age >= 65 else 0
    fatigue += 8 if "poisoned" in active else 0
    fatigue += 6 if "diseased" in active else 0
    fatigue += 4 if "lasting_injury" in active else 0
    return dict(
        fatigue_per_day=fatigue,
        pace_penalty_pct=25 if "lasting_injury" in active else 0,
    )

AILMENTS = ("wounded", "poisoned", "diseased", "lasting_injury")


def health_db(engine, db, cid, aid, when=None):
    row = db.execute("""SELECT notes_json, conditions_json, hp, max_hp, characters.status, world_time
                        FROM characters JOIN campaigns ON campaigns.id=characters.campaign_id
                        WHERE campaign_id=? AND characters.id=?""",
                     (cid, aid)).fetchone()
    if not row or row["status"] != "alive" or row["hp"] <= 0:
        return {}
    notes = engine._loads(row["notes_json"])
    birth = notes.get("birth_date") if isinstance(notes, dict) else None
    age = age_years(birth, when or row["world_time"])
    conditions = engine._loads(row["conditions_json"])
    active = [k for k in AILMENTS if k in conditions]
    if row["hp"] < row["max_hp"] and "wounded" not in active:
        active.append("wounded")
    if not active and age is None:
        return {}
    return dict(ailments=active, **({"age_years": age} if age is not None else {}),
                **health_effects(age, active))


def treat_db(engine, db, cid, aid, kind):
    if kind not in health_db(engine, db, cid, aid).get("ailments", ()):
        raise ValueError("Treatment is unavailable")
    actor = engine._get_character_db(db, cid, aid)
    remaining = [x for x in actor["conditions"] if x != kind]
    gain = min(3, actor["max_hp"] - actor["hp"]) if kind == "wounded" else 0
    db.execute("UPDATE characters SET conditions_json=?,hp=hp+?,updated_at=? WHERE campaign_id=? AND id=?",
               (engine._dumps(remaining), gain, engine._now(), cid, aid))
    return {"treated": kind, "hp_restored": gain}

