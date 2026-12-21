"""Opt-in, fixed-budget starts. Installed in the bootstrap promotion transaction."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .economy import EconomyKernel
from .justice import JusticeKernel

Ability = Literal["str", "dex", "con", "int", "wis", "cha"]


class OriginProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    circumstance: Literal["poor", "wealthy", "indebted", "employed", "imprisoned", "politically_connected"]
    background: Literal["artisan", "scholar", "scout"] = "scout"
    abilities: list[Ability] = Field(default_factory=lambda: ["str", "dex", "con"], min_length=3, max_length=3)
    equipment: Literal["provisions", "supplies"] = "provisions"

    @field_validator("abilities")
    @classmethod
    def distinct(cls, value):
        if len(set(value)) != 3:
            raise ValueError("Choose three different strengths")
        return sorted(value)


def install_origin_db(engine, db, cid, aid, origin, revision):
    row = db.execute("SELECT location,notes_json FROM characters WHERE campaign_id=? AND id=?", (cid, aid)).fetchone()
    town = row["location"]
    notes = engine._loads(row["notes_json"])
    notes["origin"] = origin.model_dump()
    namespace = notes["generated_namespace"]
    abilities = {key: int(key in origin.abilities) for key in ("str", "dex", "con", "int", "wis", "cha")}
    db.execute("UPDATE characters SET notes_json=?,abilities_json=? WHERE campaign_id=? AND id=?",
               (engine._dumps(notes), engine._dumps(abilities), cid, aid))
    economy = EconomyKernel(engine)
    for key, count in (({"artisan": "ore", "scholar": "herbs", "scout": "grain"}[origin.background], 1),
                       ("grain" if origin.equipment == "provisions" else "timber", 2)):
        economy._adjust_inventory_db(db, cid, "character", aid, namespace + "__item_" + key, count)
    start = origin.circumstance
    cash = {"poor": 1, "wealthy": 80, "indebted": 2, "imprisoned": 0}.get(start, 10)
    economy._set_balance_db(db, cid, "character", aid, "gp", cash)
    reserve = economy._balance_db(db, cid, "location", town, "gp")
    economy._set_balance_db(db, cid, "location", town, "gp", reserve + 30)
    db.execute("""INSERT INTO personal_accounts(campaign_id,actor_id,location_id,debt,tax_due)
                  VALUES(?,?,?,?,?)""", (cid, aid, town, 8 if start == "indebted" else 0, 1))
    faction = db.execute("SELECT id FROM factions WHERE campaign_id=? ORDER BY id LIMIT 1", (cid,)).fetchone()
    if start == "politically_connected":
        from .simulation import SimulationKernel
        from .social_lifecycle import introduction_db
        from .public_visibility import PERSON_STATS_SQL, public_visibility_sql
        leader = db.execute(f"""SELECT id FROM npcs WHERE campaign_id=? AND faction_id=?
            AND id=(SELECT leader_id FROM factions WHERE campaign_id=? AND id=?)
            AND status='alive' AND hp>0 AND {PERSON_STATS_SQL} AND {public_visibility_sql("stats_json")}""",
            (cid, faction["id"], cid, faction["id"])).fetchone()
        if not leader:
            raise ValueError("Political origin requires an available faction leader")
        when = JusticeKernel(engine)._world_time_db(db, cid)
        SimulationKernel(engine)._relationship_delta_in_txn(
            db, cid, leader["id"], aid, {"trust": 10, "respect": 5},
            "Prior acquaintance with a faction leader", revision, when, "origin_acquaintance")
        introduction_db(engine, db, cid, aid, leader["id"], when)
        db.execute("UPDATE factions SET reputation=min(10,reputation+4), updated_at=? WHERE campaign_id=? AND id=?",
                   (engine._now(), cid, faction["id"]))
    elif start == "employed":
        terms = {"employer_kind": "location", "employer_id": town, "currency_key": "gp", "wage_amount": 2,
                 "shift_minutes": 60, "wage_mode": "completed_shift", "max_commute_hours": 0}
        metadata = {"employment_terms": terms, "advertisement": {"visibility": "public"}, "employee_character": aid}
        db.execute("""INSERT INTO npc_jobs(campaign_id,id,kind,title,location_id,metadata_json,created_world_time,updated_at)
                      VALUES(?,?,'local_labor','Town clerk (your appointment)',?,?,?,?)""",
                   (cid, "origin_clerk", town, engine._dumps(metadata), JusticeKernel(engine)._world_time_db(db, cid), engine._now()))
    elif start == "imprisoned":
        justice = JusticeKernel(engine)
        when = justice._world_time_db(db, cid)
        db.execute("""INSERT INTO crimes(campaign_id,id,offender_kind,offender_id,jurisdiction,offense,status,world_time,updated_at)
                      VALUES(?,'origin_crime','character',?,?,'trespass','closed',?,?)""",
                   (cid, aid, town, when, engine._now()))
        db.execute("""INSERT INTO justice_cases(campaign_id,id,location_id,authority_faction_id,offender_kind,
                      offender_id,source_crime_id,offense,severity,evidence,status,opened_world_time,revision,updated_at,
                      disposition_json) VALUES(?,'origin_case',?,?,'character',?,'origin_crime','trespass',1,1,
                      'adjudicated',?,?,?,?)""", (cid, town, faction["id"], aid, when, revision, engine._now(),
                                                  engine._dumps({"kind": "imprisonment", "days": 1})))
        justice._comply_db(db, cid, "character", aid, {"case_id": "origin_case"}, revision)
