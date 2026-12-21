"""Consent-bound companion pay, sale shares, and conserved custody."""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible


LOGISTICS_MINUTES = 5
LOGISTICS_ACTIONS = frozenset({"negotiate_terms", "share_supply", "return_supply"})

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS party_logistics_terms (
        campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, npc_id TEXT NOT NULL,
        agreement_time TEXT NOT NULL, term_id TEXT NOT NULL, terms_json TEXT NOT NULL,
        negotiated_world_time TEXT NOT NULL,
        PRIMARY KEY(campaign_id,character_id,npc_id,agreement_time),
        FOREIGN KEY(campaign_id,npc_id) REFERENCES player_companion_contracts(campaign_id,npc_id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS party_carried_supplies (
        campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, npc_id TEXT NOT NULL,
        item_id TEXT NOT NULL, qty REAL NOT NULL CHECK(qty>=0),
        PRIMARY KEY(campaign_id,character_id,npc_id,item_id),
        FOREIGN KEY(campaign_id,npc_id) REFERENCES player_companion_contracts(campaign_id,npc_id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS party_logistics_breaches (
        campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, npc_id TEXT NOT NULL,
        revision INTEGER NOT NULL, world_time TEXT NOT NULL, supplies_json TEXT NOT NULL,
        PRIMARY KEY(campaign_id,character_id,npc_id,revision),
        FOREIGN KEY(campaign_id,npc_id) REFERENCES player_companion_contracts(campaign_id,npc_id) ON DELETE CASCADE
    )""",
)


class PartyLogisticsError(ValueError):
    pass


def install_party_logistics_db(db):
    for schema in _SCHEMA:
        db.execute(schema)


def _identifier(engine, value):
    try:
        return isinstance(value, str) and value == engine._clean_id(value)
    except (TypeError, ValueError):
        return False


def _number(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum


def offers_for_npc(engine, npc):
    """Only this NPC's public, well-formed author-controlled terms are offers."""
    stats = engine._loads(npc["stats_json"])
    raw = stats.get("party_logistics_offers") if is_publicly_visible(stats) else None
    if not isinstance(raw, list):
        return {}
    offers = {}
    for terms in raw:
        if not is_publicly_visible(terms):
            continue
        term_id, currency = terms.get("id"), terms.get("currency_key")
        share, wage = terms.get("share_bps"), terms.get("wage")
        items, limit = terms.get("carry_items"), terms.get("carry_limit")
        score, jobs = terms.get("min_score", 0), terms.get("duty_job_ids")
        betrayal = terms.get("betray_on_withdrawal", False)
        ship = terms.get("crew_ship_id")
        if not (
            _identifier(engine, term_id) and _identifier(engine, currency)
            and type(share) is int and 0 <= share <= 10_000
            and _number(wage, 0, EconomyKernel.MAX_PRICE)
            and ("crew_ship_id" not in terms or (_identifier(engine, ship) and wage > 0))
            and isinstance(items, list) and all(_identifier(engine, item) for item in items)
            and _number(limit, 0, EconomyKernel.MAX_QUANTITY)
            and type(score) is int and -300 <= score <= 300 and type(betrayal) is bool
            and (jobs is None or isinstance(jobs, list) and all(_identifier(engine, job) for job in jobs))
        ):
            continue
        offers.setdefault(term_id, {
            "term_id": term_id, "currency_key": currency, "wage": float(wage), "share_bps": share,
            "carry_items": sorted(set(items)), "carry_limit": float(limit), "min_score": score,
            "duty_job_ids": sorted(set(jobs)) if jobs is not None else None, "betray_on_withdrawal": betrayal,
            **({"crew_ship_id": ship} if ship else {}),
        })
    return offers


def accepted_party_terms_db(engine, db, campaign_id, contract):
    row = db.execute(
        """SELECT terms_json FROM party_logistics_terms
           WHERE campaign_id=? AND character_id=? AND npc_id=? AND agreement_time=?""",
        (campaign_id, contract["character_id"], contract["npc_id"], contract["accepted_world_time"]),
    ).fetchone()
    return engine._loads(row["terms_json"]) if row else None


def carried_supplies_db(db, campaign_id, actor_id, npc_id):
    return [dict(row) for row in db.execute(
        """SELECT item_id,qty FROM party_carried_supplies WHERE campaign_id=? AND character_id=? AND npc_id=?
           AND qty>0 ORDER BY item_id""", (campaign_id, actor_id, npc_id),
    )]


def public_party_terms(terms):
    # Only duty_options may disclose a particular eligible job.
    jobs = terms["duty_job_ids"]
    return {
        **{key: terms[key] for key in ("term_id", "currency_key", "wage", "share_bps", "carry_items", "carry_limit")},
        "duty_scope": "eligible" if jobs is None else "restricted" if jobs else "none",
        **({"crew_ship_id": terms["crew_ship_id"]} if terms.get("crew_ship_id") else {}),
    }


def _active_contracts_db(db, campaign_id, actor_id):
    return db.execute(
        """SELECT * FROM player_companion_contracts WHERE campaign_id=? AND character_id=?
           AND status IN ('active','paused') ORDER BY npc_id""", (campaign_id, actor_id),
    ).fetchall()


def _public_item_db(engine, db, campaign_id, item_id):
    item = db.execute("SELECT name,metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, item_id)).fetchone()
    return item["name"] if item and is_publicly_visible(engine._loads(item["metadata_json"])) else None


class PartyLogisticsKernel:
    def __init__(self, engine):
        self.e = engine
        self.economy = EconomyKernel(engine)

    def target_db(self, db, campaign_id, actor_id, npc, contract, parameters):
        action, npc_id = parameters["action"], npc["id"]
        supplies = carried_supplies_db(db, campaign_id, actor_id, npc_id)
        current = accepted_party_terms_db(self.e, db, campaign_id, contract)
        if action == "negotiate_terms":
            terms = offers_for_npc(self.e, npc).get(parameters.get("term_id"))
            if terms is None or (current and terms == current):
                raise PartyLogisticsError("companion logistics terms are unavailable")
            used = sum(terms_other["share_bps"] for other in _active_contracts_db(db, campaign_id, actor_id)
                       if other["npc_id"] != npc_id
                       and (terms_other := accepted_party_terms_db(self.e, db, campaign_id, other))
                       and terms_other["currency_key"] == terms["currency_key"])
            jobs = terms["duty_job_ids"]
            if (used + terms["share_bps"] > 10_000
                    or terms.get("crew_ship_id") and not _public_item_db(self.e, db, campaign_id, terms["crew_ship_id"])
                    or any(not _public_item_db(self.e, db, campaign_id, item) for item in terms["carry_items"])
                    or jobs is not None and contract["duty_job_id"] and contract["duty_job_id"] not in jobs
                    or any(stock["item_id"] not in terms["carry_items"] for stock in supplies)
                    or sum(stock["qty"] for stock in supplies) > terms["carry_limit"]):
                raise PartyLogisticsError("companion logistics terms are unavailable")
            return terms

        item, qty = parameters.get("item_id"), parameters.get("qty")
        if not _identifier(self.e, item) or not _number(qty, 0, EconomyKernel.MAX_QUANTITY) or qty == 0:
            raise PartyLogisticsError("companion supply quantity is unavailable")
        if not _public_item_db(self.e, db, campaign_id, item):
            raise PartyLogisticsError("companion supplies are unavailable")
        if action == "share_supply":
            if (not current or item not in current["carry_items"]
                    or sum(stock["qty"] for stock in supplies) + qty > current["carry_limit"]):
                raise PartyLogisticsError("companion supplies are unavailable")
            source, destination = ("character", actor_id), ("npc", npc_id)
        else:
            owned = next((stock["qty"] for stock in supplies if stock["item_id"] == item), 0)
            if qty > owned:
                raise PartyLogisticsError("companion supplies are unavailable")
            source, destination = ("npc", npc_id), ("character", actor_id)
        available = self.economy._inventory_qty_db(db, campaign_id, *source, item)
        receiving = self.economy._inventory_qty_db(db, campaign_id, *destination, item)
        if available < qty or receiving + qty > EconomyKernel.MAX_QUANTITY:
            raise PartyLogisticsError("companion supplies are unavailable")
        from .item_constraints import validate_inventory_quantity_db
        try:
            # Apply the same increment, equipment, mass and bulk rules to
            # discovery and planning as to the actual inventory writes.
            for owner, quantity in ((source, available - qty), (destination, receiving + qty)):
                self.economy.require_visible_trade_stack_db(db, campaign_id, *owner, item)
                validate_inventory_quantity_db(self.e, db, campaign_id, *owner, item, quantity)
        except (ValueError, KeyError) as exc:
            raise PartyLogisticsError("companion supplies are unavailable") from exc
        return current

    def apply_db(self, db, campaign_id, actor_id, npc_id, contract, parameters, terms, score, world_time):
        action = parameters["action"]
        if action == "negotiate_terms":
            if score < terms["min_score"] or self.economy._balance_db(
                db, campaign_id, "character", actor_id, terms["currency_key"],
            ) < terms["wage"]:
                return {"success": False, "outcome": "terms_refused", "term_id": terms["term_id"],
                        "reason_band": "unwilling" if score < terms["min_score"] else "insufficient_pay"}
            if terms["wage"]:
                self.economy._transfer_balance_db(db, campaign_id, "character", actor_id, "npc", npc_id,
                                                  terms["currency_key"], terms["wage"])
            db.execute(
                """INSERT INTO party_logistics_terms VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,character_id,npc_id,agreement_time) DO UPDATE SET
                     term_id=excluded.term_id,terms_json=excluded.terms_json,negotiated_world_time=excluded.negotiated_world_time""",
                (campaign_id, actor_id, npc_id, contract["accepted_world_time"], terms["term_id"], self.e._dumps(terms), world_time),
            )
            return {"success": True, "outcome": "terms_agreed", "logistics": public_party_terms(terms), "wage_paid": terms["wage"]}

        item, qty = parameters["item_id"], parameters["qty"]
        if action == "share_supply":
            source, destination = ("character", actor_id), ("npc", npc_id)
            db.execute(
                """INSERT INTO party_carried_supplies VALUES(?,?,?,?,?)
                   ON CONFLICT(campaign_id,character_id,npc_id,item_id) DO UPDATE SET qty=qty+excluded.qty""",
                (campaign_id, actor_id, npc_id, item, qty),
            )
        else:
            source, destination = ("npc", npc_id), ("character", actor_id)
            db.execute("UPDATE party_carried_supplies SET qty=qty-? WHERE campaign_id=? AND character_id=? AND npc_id=? AND item_id=?",
                       (qty, campaign_id, actor_id, npc_id, item))
        self.economy._adjust_inventory_db(db, campaign_id, *source, item, -qty)
        self.economy._adjust_inventory_db(db, campaign_id, *destination, item, qty)
        return {"success": True, "outcome": "supply_shared" if action == "share_supply" else "supply_returned",
                "item_id": item, "qty": qty, "carried_supplies": carried_supplies_db(db, campaign_id, actor_id, npc_id)}


def distribute_party_sale_db(engine, db, campaign_id, *, actor_id, location_id, currency_key, proceeds, revision, world_time):
    """Settle accepted shares inside the transaction granting actual proceeds."""
    if proceeds <= 0:
        return []
    actor = db.execute("SELECT location,status,hp FROM characters WHERE campaign_id=? AND id=?", (campaign_id, actor_id)).fetchone()
    if not actor or actor["location"] != location_id or actor["status"] != "alive" or actor["hp"] <= 0:
        return []
    economy = EconomyKernel(engine)
    shares = []
    for contract in _active_contracts_db(db, campaign_id, actor_id):
        if contract["status"] != "active" or contract["duty_job_id"]:
            continue
        npc_id = contract["npc_id"]
        npc = db.execute("SELECT location,status,hp,stats_json FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone()
        if (not npc or npc["location"] != location_id or npc["status"] != "alive" or npc["hp"] <= 0
                or not is_publicly_visible(engine._loads(npc["stats_json"]))):
            continue
        terms = accepted_party_terms_db(engine, db, campaign_id, contract)
        if not terms or terms["currency_key"] != currency_key or not terms["share_bps"]:
            continue
        amount = float((Decimal(str(proceeds)) * terms["share_bps"] / 10_000).quantize(Decimal("0.000001"), rounding=ROUND_DOWN))
        if amount > 0:
            economy._transfer_balance_db(db, campaign_id, "character", actor_id, "npc", npc_id, currency_key, amount)
            shares.append({"npc_id": npc_id, "amount": amount, "currency_key": currency_key})
    if shares:
        engine._insert_event(
            db, campaign_id, revision, "party_sale_shared", "A party shared local sale proceeds.",
            actor_id=actor_id, region=location_id, payload={"party_shares": shares}, world_time_override=world_time,
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
        )
    return shares


def record_party_breach_db(engine, db, campaign_id, contract, *, reason, revision, world_time):
    """Retain actual entrusted stock only on an explicitly opted-in adverse withdrawal."""
    terms = accepted_party_terms_db(engine, db, campaign_id, contract)
    if not terms or not terms["betray_on_withdrawal"] or reason not in {"mistrust", "adverse_history"}:
        return []
    actor_id, npc_id = contract["character_id"], contract["npc_id"]
    economy = EconomyKernel(engine)
    retained = []
    for supply in carried_supplies_db(db, campaign_id, actor_id, npc_id):
        qty = min(supply["qty"], economy._inventory_qty_db(db, campaign_id, "npc", npc_id, supply["item_id"]))
        if qty > 0:
            db.execute("UPDATE party_carried_supplies SET qty=qty-? WHERE campaign_id=? AND character_id=? AND npc_id=? AND item_id=?",
                       (qty, campaign_id, actor_id, npc_id, supply["item_id"]))
            retained.append({"item_id": supply["item_id"], "qty": qty})
    if retained:
        db.execute("INSERT INTO party_logistics_breaches VALUES(?,?,?,?,?,?)",
                   (campaign_id, actor_id, npc_id, revision, world_time, engine._dumps(retained)))
    return retained
