import hashlib
import json
import math
from datetime import datetime, timedelta, timezone


def promise_terms(spec, item, qty):
    if not isinstance(spec, dict) or spec.get("approach") != "request_help":
        return None
    promise = spec.get("promise")
    if type(promise) is not dict or set(promise) != {"due_hours"}:
        return None
    hours = promise["due_hours"]
    if type(hours) is not int or not 1 <= hours <= 720:
        return None
    if type(item) is not str or not item.strip():
        return None
    if type(qty) not in (int, float) or not 0 < qty <= 1_000_000:
        return None
    if not math.isfinite(qty):
        return None
    return dict(due_hours=hours, return_qty=qty, item_id=item)


def offer_key(npc_id, offer_id, terms):
    payload = json.dumps(
        {"npc_id": npc_id, "offer_id": offer_id, "terms": terms},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return "debt_" + hashlib.sha256(payload).hexdigest()[:32]


def deadline(world_time, due_hours):
    if type(due_hours) is not int or not 1 <= due_hours <= 720:
        raise ValueError("Invalid promise duration")
    start = datetime.fromisoformat(world_time)
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("World time requires a UTC offset")
    return (
        start.astimezone(timezone.utc) + timedelta(hours=due_hours)
    ).isoformat()

SCHEMA = """CREATE TABLE IF NOT EXISTS social_debts (
    campaign_id TEXT NOT NULL, actor_id TEXT NOT NULL, npc_id TEXT NOT NULL,
    item_id TEXT NOT NULL, qty REAL NOT NULL CHECK(qty>0), due TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_id,npc_id)
)"""


def outstanding(db, campaign, actor, npc):
    return db.execute(
        "SELECT item_id,qty,due FROM social_debts WHERE campaign_id=? AND actor_id=? AND npc_id=?",
        (campaign, actor, npc),
    ).fetchone()


def settle(engine, db, campaign, actor, npc, terms, now):
    from .economy import EconomyKernel
    economy = EconomyKernel(engine)
    item, qty = terms["item_id"], terms["qty"]
    scope = (campaign, actor, npc)
    if "due" in terms:
        due = terms["due"]
        if db.execute("DELETE FROM social_debts WHERE campaign_id=? AND actor_id=? AND npc_id=? "
                      "AND item_id=? AND qty=? AND due=?", (*scope, item, qty, due)).rowcount != 1:
            raise ValueError("Promise unavailable")
        source, target = ("character", actor), ("npc", npc)
        status = "returned_late" if datetime.fromisoformat(now) > datetime.fromisoformat(due) else "kept"
    else:
        due = deadline(now, terms["due_hours"])
        db.execute("INSERT INTO social_debts(campaign_id,actor_id,npc_id,item_id,qty,due) VALUES(?,?,?,?,?,?)",
                   (*scope, item, qty, due))
        source, target = ("npc", npc), ("character", actor)
        status = "promised"
    economy._adjust_inventory_db(db, campaign, *source, item, -qty)
    economy._adjust_inventory_db(db, campaign, *target, item, qty)
    return dict(promise_status=status, due=due, item_id=item, qty=qty)

