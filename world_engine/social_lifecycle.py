"""Authored local social offers and durable public standing."""

from __future__ import annotations

import math

from .economy import EconomyKernel
from .public_visibility import PERSON_STATS_SQL, is_publicly_visible, public_location, public_visibility_sql


SOCIAL_REPUTATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_social_reputation (
    campaign_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    standing INTEGER NOT NULL CHECK(standing BETWEEN -20 AND 20),
    PRIMARY KEY(campaign_id,character_id,location_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
)
"""

OFFER_APPROACHES = {"ask_directions", "request_help", "negotiate"}
APPROACH_LABELS = {
    "introduce": "Introduce yourself to", "persuade": "Persuade", "deceive": "Deceive",
    "intimidate": "Intimidate", "reassure": "Reassure", "apologize": "Apologize to",
    "insult": "Insult", "joke": "Joke with", "reconcile": "Reconcile with",
}


def bond_for(relation, introduced=False):
    trust, affection, respect, fear = (relation[key] for key in ("trust", "affection", "respect", "fear"))
    if trust <= -8 and affection <= -5:
        return "enmity"
    if trust <= -5 and respect >= 3:
        return "rivalry"
    if trust >= 6 and affection >= 5 and respect >= 2 and fear < 10:
        return "friendship"
    if trust < 0 or affection < 0:
        return "strained"
    return "acquaintance" if introduced else "unintroduced"


def introduction_db(engine, db, campaign_id, character_id, npc_id, world_time=None):
    record = db.execute(
        "SELECT notes_json FROM relationships WHERE campaign_id=? AND source_id=? AND target_id=?",
        (campaign_id, npc_id, character_id),
    ).fetchone()
    notes = engine._loads(record[0]) if record else {}
    notes = notes if isinstance(notes, dict) else {}
    if world_time and not notes.get("introduced_at"):
        notes["introduced_at"] = world_time
        db.execute("UPDATE relationships SET notes_json=? WHERE campaign_id=? AND source_id=? AND target_id=?",
                   (engine._dumps(notes), campaign_id, npc_id, character_id))
    return bool(notes.get("introduced_at"))


def reputation_db(db, campaign_id, actor_id, location_id):
    row = db.execute(
        "SELECT standing FROM player_social_reputation WHERE campaign_id=? AND character_id=? AND location_id=?",
        (campaign_id, actor_id, location_id),
    ).fetchone()
    score = row[0] if row else 0
    return "esteemed" if score >= 3 else "distrusted" if score <= -3 else "ordinary"


def witness_reputation_db(engine, db, campaign_id, actor_id, location_id, npc_id, valence):
    place = db.execute("SELECT state_json FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)).fetchone()
    if valence and place and public_location(engine._loads(place["state_json"])) and db.execute(
        f"""SELECT 1 FROM npcs WHERE campaign_id=? AND location=? AND id<>? AND status='alive' AND hp>0
            AND {public_visibility_sql('stats_json')} AND {PERSON_STATS_SQL} LIMIT 1""",
        (campaign_id, location_id, npc_id),
    ).fetchone():
        db.execute(
            """INSERT INTO player_social_reputation(campaign_id,character_id,location_id,standing) VALUES(?,?,?,?)
               ON CONFLICT(campaign_id,character_id,location_id) DO UPDATE SET
               standing=MAX(-20,MIN(20,player_social_reputation.standing+excluded.standing))""",
            (campaign_id, actor_id, location_id, valence),
        )
    return reputation_db(db, campaign_id, actor_id, location_id)


def _public_item_db(engine, db, campaign_id, item_id):
    if not isinstance(item_id, str):
        return None
    row = db.execute("SELECT name,metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, item_id)).fetchone()
    return row["name"] if row and is_publicly_visible(engine._loads(row["metadata_json"])) else None


def _positive(quantity):
    return type(quantity) in (int, float) and 0 < quantity < math.inf


def social_offers_db(engine, db, campaign_id, actor_id, npc, relation):
    stats = engine._loads(npc["stats_json"])
    explicit_routes = stats.get("social_known_directions")
    offers = []
    for link in db.execute(
        """SELECT l.to_id,l.travel_hours,l.metadata_json,d.name,d.state_json FROM location_links l
           JOIN locations d ON d.campaign_id=l.campaign_id AND d.id=l.to_id
           WHERE l.campaign_id=? AND l.from_id=? ORDER BY l.travel_hours,l.to_id LIMIT 24""",
        (campaign_id, npc["location"]),
    ):
        if (explicit_routes is not None and (not isinstance(explicit_routes, list) or link["to_id"] not in explicit_routes)):
            continue
        if not (is_publicly_visible(engine._loads(link["metadata_json"]))
                and public_location(engine._loads(link["state_json"]))
                and engine._actor_can_enter_location_db(db, campaign_id, "character", actor_id, link["to_id"])):
            continue
        offers.append(("ask_directions", link["to_id"], f"Ask {npc['name']} about the way to {link['name']}", {
            "destination_id": link["to_id"], "destination_name": link["name"], "travel_hours": link["travel_hours"],
        }))

    from .social_debts import outstanding, offer_key, promise_terms
    debt = outstanding(db, campaign_id, actor_id, npc["id"])
    if debt:
        item, qty, due = debt
        name = _public_item_db(engine, db, campaign_id, item)
        if name and EconomyKernel(engine)._inventory_qty_db(db, campaign_id, "character", actor_id, item) >= qty:
            terms = dict(item_id=item, qty=qty, due=due)
            offers.append(("negotiate", offer_key(npc["id"], "return", terms),
                           f"Return {qty:g} {name} to {npc['name']} · due {due}", terms))
    material = stats.get("social_offers")
    if not isinstance(material, list):
        return offers
    economy = EconomyKernel(engine)
    seen = set()
    for spec in material:
        if not is_publicly_visible(spec):
            continue
        approach, offer_id = spec.get("approach"), spec.get("id")
        if approach not in {"request_help", "negotiate"} or not isinstance(offer_id, str) or not offer_id:
            continue
        if offer_id.startswith("debt_") or (approach, offer_id) in seen:
            continue
        seen.add((approach, offer_id))
        try:
            engine._clean_id(offer_id)
        except (TypeError, ValueError):
            continue
        required = spec.get("min_trust", 0)
        if type(required) is not int or relation["trust"] < required:
            continue
        item, qty = spec.get("item_id"), spec.get("qty", 1)
        name = _public_item_db(engine, db, campaign_id, item)
        if not name or not _positive(qty) or economy._inventory_qty_db(db, campaign_id, "npc", npc["id"], item) < qty:
            continue
        terms = {"item_id": item, "qty": qty}
        if "promise" in spec:
            loan = promise_terms(spec, item, qty)
            if debt or not loan:
                continue
            terms.update(loan)
            offer_id = offer_key(npc["id"], offer_id, terms)
            label = f"Borrow {qty:g} {name} from {npc['name']} · promise return within {loan['due_hours']} hours"
        elif approach == "negotiate":
            price, cost = spec.get("exchange_item_id"), spec.get("exchange_qty", 1)
            price_name = _public_item_db(engine, db, campaign_id, price)
            if (item == price or not price_name or not _positive(cost)
                    or economy._inventory_qty_db(db, campaign_id, "character", actor_id, price) < cost):
                continue
            terms.update(exchange_item_id=price, exchange_qty=cost)
            label = f"Negotiate with {npc['name']} · {qty:g} {name} for {cost:g} {price_name}"
        else:
            label = f"Ask {npc['name']} for help · {qty:g} {name}"
        offers.append((approach, offer_id, label, terms))
    return offers


def deliver_social_offer_db(engine, db, campaign_id, actor_id, npc_id, terms):
    if "destination_id" in terms:
        return dict(terms)
    economy = EconomyKernel(engine)
    if "exchange_item_id" in terms:
        item, qty = terms["exchange_item_id"], terms["exchange_qty"]
        economy._adjust_inventory_db(db, campaign_id, "character", actor_id, item, -qty)
        economy._adjust_inventory_db(db, campaign_id, "npc", npc_id, item, qty)
    item, qty = terms["item_id"], terms["qty"]
    economy._adjust_inventory_db(db, campaign_id, "npc", npc_id, item, -qty)
    economy._adjust_inventory_db(db, campaign_id, "character", actor_id, item, qty)
    return dict(terms)
