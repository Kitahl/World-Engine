"""Opt-in vessel upkeep and provisioned crew on canonical party contracts."""

from .action_contracts import ActionContractError
from .economy import EconomyKernel
from .item_constraints import validate_inventory_quantity_db
from .party_logistics import (
    _active_contracts_db, _identifier, _public_item_db, accepted_party_terms_db,
    carried_supplies_db, offers_for_npc,
)


def _can_spend(engine, db, cid, kind, owner, item, amount):
    qty = EconomyKernel(engine)._inventory_qty_db(db, cid, kind, owner, item)
    if qty < amount:
        return False
    try:
        EconomyKernel.require_visible_trade_stack_db(db, cid, kind, owner, item)
        validate_inventory_quantity_db(engine, db, cid, kind, owner, item, qty - amount)
    except (ValueError, KeyError):
        return False
    return True


def plan_db(engine, db, cid, aid, path, ship, spec):
    """Return public voyage costs and a private roster, or no lawful voyage."""
    from .justice import JusticeKernel
    from .player_companions import MAX_ACTIVE_COMPANIONS, MAX_FOLLOW_ROUTE_LEGS, PlayerCompanionKernel

    legs = len(path) - 1
    if not 1 <= legs <= MAX_FOLLOW_ROUTE_LEGS or not isinstance(spec, dict):
        return None
    items = ("ration_item", "equipment_item", "maintenance_item")
    if set(spec) != {"crew_min", *items}:
        return None
    minimum = spec["crew_min"]
    if type(minimum) is not int or not 1 <= minimum <= MAX_ACTIVE_COMPANIONS:
        return None
    if any(not _identifier(engine, spec[k]) or not _public_item_db(engine, db, cid, spec[k]) for k in items):
        return None
    ration, gear, upkeep = [spec[k] for k in items]
    if len({ship, ration, gear, upkeep}) != 4 or not _can_spend(engine, db, cid, "character", aid, upkeep, legs):
        return None

    party = PlayerCompanionKernel(engine)
    crew = []
    for contract in _active_contracts_db(db, cid, aid):
        if contract["status"] != "active" or contract["duty_job_id"]:
            continue
        terms = accepted_party_terms_db(engine, db, cid, contract)
        if not terms or terms.get("crew_ship_id") != ship or terms["wage"] <= 0:
            continue
        npc_id = contract["npc_id"]
        npc = db.execute(
            """SELECT id,stats_json FROM npcs WHERE campaign_id=? AND id=? AND location=?
               AND status='alive' AND hp>0""", (cid, npc_id, path[0])
        ).fetchone()
        if not npc or offers_for_npc(engine, npc).get(terms["term_id"]) != terms:
            continue
        offer = party._offer(npc)
        if not offer or party._in_combat_db(db, cid, "npc", npc_id):
            continue
        if db.execute(
            "SELECT 1 FROM npc_job_reservations WHERE campaign_id=? AND npc_id=? AND status='active'",
            (cid, npc_id),
        ).fetchone():
            continue
        if JusticeKernel(engine).actor_restrictions_db(db, cid, actor_kind="npc", actor_id=npc_id)["in_custody"]:
            continue
        score, _ = party._autonomy_state_db(db, cid, npc_id, aid)
        policy = engine._loads(contract["consent_terms_json"] or "{}") or {}
        if score < max(terms["min_score"], policy.get("stay_min_score", -300)):
            continue
        stock = {s["item_id"]: s["qty"] for s in carried_supplies_db(db, cid, aid, npc_id)}
        if stock.get(gear, 0) < 1 or stock.get(ration, 0) < legs:
            continue
        try:
            EconomyKernel.require_visible_trade_stack_db(db, cid, "npc", npc_id, gear)
        except KeyError:
            continue
        if EconomyKernel(engine)._inventory_qty_db(db, cid, "npc", npc_id, gear) < 1:
            continue
        if not _can_spend(engine, db, cid, "npc", npc_id, ration, legs):
            continue
        if any(not engine._actor_can_enter_location_db(db, cid, "npc", npc_id, site) for site in path[1:]):
            continue
        crew.append(npc_id)
        if len(crew) == minimum:
            return {
                "crew_count": minimum, "ration_item": ration, "rations_used": minimum * legs,
                "equipment_item": gear, "maintenance_item": upkeep, "maintenance_used": legs,
            }, crew
    return None


def settle_db(engine, db, cid, aid, movement, costs, crew):
    """Only settle once every selected crew member has followed the same route."""
    followed = {row["npc_id"] for row in movement.get("companions", []) if row["status"] == "followed"}
    if len(crew) != costs["crew_count"] or not followed.issuperset(crew):
        raise ActionContractError("ACTION_TRAVEL_ROUTE_CHANGED", stage="feasibility")
    economy = EconomyKernel(engine)
    legs = costs["maintenance_used"]
    economy._adjust_inventory_db(db, cid, "character", aid, costs["maintenance_item"], -legs)
    for npc_id in crew:
        item = costs["ration_item"]
        used = db.execute(
            """UPDATE party_carried_supplies SET qty=qty-? WHERE campaign_id=? AND character_id=?
               AND npc_id=? AND item_id=? AND qty>=?""", (legs, cid, aid, npc_id, item, legs)
        ).rowcount
        if used != 1:
            raise ActionContractError("ACTION_TRAVEL_ROUTE_CHANGED", stage="feasibility")
        economy._adjust_inventory_db(db, cid, "npc", npc_id, item, -legs)
