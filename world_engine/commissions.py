"""One open workshop commission per customer. Durable transitions use business receipts.

Work is supervised one batch at a time. The customer reimburses completed labor
only. Uncollected stock stays with the workshop or the receiving location.
"""

from datetime import datetime, timedelta
from hashlib import sha256

from .commission_recipes import check_batch_visibility_db, describe_db, run_stage_db
from .commission_transport import route_db, dispatch_db, status_db
from .npc_life import NpcLifeKernel
from .item_constraints import validate_inventory_quantity_db
from .public_visibility import animal_actor, is_publicly_visible
from .simulation import SimulationKernel

CAP = "player.business.interact"
PLACE = "place_commission"
CANCEL = "cancel_commission"
WORK = ("prepare_commission", "finish_commission")
SHIP = "dispatch_commission"
TAKE = "collect_commission"
NEXT = {"ordered": WORK[0], "prepared": WORK[1], "finished": SHIP, "delivered": TAKE}
ACTIONS = {PLACE, CANCEL, *NEXT.values()}


def _last(engine, db, cid, aid):
    row = db.execute(
        """SELECT metadata_json FROM economy_transactions
        WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND kind='workshop_commission'
        ORDER BY id DESC LIMIT 1""",
        (cid, aid),
    ).fetchone()
    if row:
        order = engine._loads(row[0])
        if order["status"] not in ("collected", "cancelled"):
            return order


def _worker(engine, db, cid, order, *, when=None):
    wid = order["worker_id"]
    row = db.execute(
        """SELECT stats_json FROM npcs WHERE campaign_id=? AND id=?
        AND location=? AND hp>0 AND status='alive'""",
        (cid, wid, order["location_id"]),
    ).fetchone()
    stats = engine._loads(row[0]) if row else {}
    if (
        not is_publicly_visible(stats)
        or stats.get("commission_worker") is not True
        or animal_actor(stats)
    ):
        raise ValueError("Workshop worker unavailable")
    from .action_references import _active_actor_combat_ids_db

    if _active_actor_combat_ids_db(engine, db, cid, wid, kind="npc"):
        raise ValueError("Workshop worker unavailable")
    busy = NpcLifeKernel(engine)._npc_activity_busy_through_db(db, cid, wid)
    if busy and datetime.fromisoformat(busy) > (when or _now(db, cid)):
        raise ValueError("Worker already committed")


def _now(db, cid):
    return datetime.fromisoformat(
        db.execute("SELECT world_time FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
    )


def _terms(engine, db, cid, actor, market, *, when=None):
    state = engine._loads(market["state_json"])
    if not is_publicly_visible(state):
        raise ValueError("Unavailable")
    spec = state.get("commission")
    if not isinstance(spec, dict) or set(spec) != {
        "route_id",
        "worker_id",
        "recipe_ids",
        "destination_id",
        "fee_gp",
        "wage_gp",
    }:
        raise ValueError("Unavailable")
    fee, wage = spec["fee_gp"], spec["wage_gp"]
    if (
        type(fee) is not int
        or type(wage) is not int
        or not 0 < 2 * wage <= fee <= 1000000
    ):
        raise ValueError("Invalid terms")
    for key in ("worker_id", "route_id", "destination_id"):
        if not isinstance(spec[key], str) or engine._clean_id(spec[key]) != spec[key]:
            raise ValueError("Invalid reference")
    order = dict(
        spec,
        source_market_id=market["id"],
        location_id=market["location_id"],
        customer_id=actor["id"],
        owner_kind=market["owner_kind"],
        owner_id=market["owner_id"],
    )
    if order["owner_kind"] != "location" or order["location_id"] != order["owner_id"]:
        raise ValueError("Workshop owner unavailable")
    order.update(describe_db(engine, db, cid, order))
    order["travel_hours"] = route_db(engine, db, cid, order, when=when)["travel_hours"]
    order["destination_name"] = db.execute(
        "SELECT name FROM locations WHERE campaign_id=? AND id=?",
        (cid, order["destination_id"]),
    ).fetchone()[0]
    return order


def _local_offers(engine, db, cid, actor):
    rows = db.execute(
        """SELECT * FROM economy_markets WHERE campaign_id=? AND location_id=?
        AND active=1 AND visibility='public' AND currency_key='gp'
        AND CASE WHEN json_valid(state_json) THEN json_type(state_json,'$.commission')='object' END
        ORDER BY id LIMIT 16""",
        (cid, actor["location"]),
    )
    for market in rows:
        try:
            yield _terms(engine, db, cid, actor, market)
        except (TypeError, ValueError, KeyError):
            continue


class _Shortage(ValueError):
    """The scoped recipe is valid but local stock is short."""


def _check_work(kernel, db, cid, order, index):
    _worker(kernel.e, db, cid, order)
    check_batch_visibility_db(kernel.e, db, cid, order, order, index)
    owner = order["owner_kind"], order["owner_id"]
    eco = kernel.economy
    if eco._balance_db(db, cid, *owner, "gp") < order["wage_gp"]:
        raise ValueError("Workshop cannot fund the shift")
    inputs = (
        order["first_inputs"]
        if index == 0
        else {order["intermediate_item_id"]: order["intermediate_qty"]}
    )
    if any(
        eco._inventory_qty_db(db, cid, *owner, item) < qty
        for item, qty in inputs.items()
    ):
        raise _Shortage("Workshop lacks materials")


def _choice(action, label, **fields):
    return {
        "capability": CAP,
        "parameters": {"action": action, **fields},
        "label": label,
    }


def _view(order):
    return {
        key: order[key]
        for key in (
            "name",
            "output_item_id",
            "quantity",
            "destination_id",
            "destination_name",
            "fee_gp",
            "wage_gp",
            "travel_hours",
            "minutes",
            "paid_gp",
            "status",
            "order_id",
        )
        if key in order
    }


def options_db(kernel, db, cid, actor):
    aid, here = actor["id"], actor["location"]
    eco = kernel.economy
    balance = eco._balance_db(db, cid, "character", aid, "gp")
    order = _last(kernel.e, db, cid, aid)
    if not order:
        offers = []
        for terms in _local_offers(kernel.e, db, cid, actor):
            try:
                _check_work(kernel, db, cid, terms, 0)
            except ValueError:
                continue
            fee, wage = terms["fee_gp"], terms["wage_gp"]
            label = (
                f"Commission {terms['quantity']:g} × {terms['name']} · delivery to {terms['destination_name']} "
                f"· {fee} gp total · {wage} per stage, {fee - 2 * wage} at pickup · "
                f"{sum(terms['minutes'])} min work, {terms['travel_hours']:g} h freight"
            )
            actions = (
                [
                    _choice(
                        PLACE,
                        label,
                        market_id=terms["source_market_id"],
                        quantity=terms["quantity"],
                        offer_id=eco._canonical_fingerprint(terms),
                    )
                ]
                if balance >= fee
                else []
            )
            offers.append(
                dict(
                    _view(terms),
                    status="offered",
                    actions=actions,
                    guidance=label if actions else f"Need {fee} gp for this order",
                )
            )
        return offers
    item = _view(order)
    oid = order["order_id"]
    actions = item["actions"] = []
    amount = order["fee_gp"] - order["paid_gp"]
    name = order["name"]
    if order.get("shipment_id"):
        state = status_db(db, cid, order)
        item["status"] = state
        item["guidance"] = (
            f"{name} · {state.replace('_', ' ')} · pickup at {order['destination_name']} · {amount} gp due"
        )
        if (
            state == "delivered"
            and here == order["destination_id"]
            and balance >= amount
        ):
            item_id = order["output_item_id"]
            before = eco._inventory_qty_db(db, cid, "location", here, item_id)
            carried = eco._inventory_qty_db(db, cid, "character", aid, item_id)
            if before < order["quantity"]:
                item["guidance"] += " · awaiting stock"
                return [item]
            try:
                validate_inventory_quantity_db(
                    kernel.e,
                    db,
                    cid,
                    "location",
                    here,
                    item_id,
                    before - order["quantity"],
                )
                validate_inventory_quantity_db(
                    kernel.e,
                    db,
                    cid,
                    "character",
                    aid,
                    item_id,
                    carried + order["quantity"],
                )
            except ValueError:
                item["guidance"] += " · check pickup stock and carrying capacity"
                return [item]
            actions.append(
                _choice(TAKE, f"Collect {name} · pay {amount} gp", order_id=oid)
            )
        return [item]
    item["guidance"] = f"{name} · {order['status']} · return to the workshop"
    if here != order["location_id"]:
        return [item]
    action = NEXT[order["status"]]
    item["guidance"] = (
        f"{name} · {order['status']} · workshop, funds or route unavailable"
    )
    for terms in _local_offers(kernel.e, db, cid, actor):
        if not all(order.get(k) == v for k, v in terms.items()):
            continue
        if action in WORK:
            i = WORK.index(action)
            try:
                _check_work(kernel, db, cid, order, i)
            except ValueError as exc:
                if not i and isinstance(exc, _Shortage):
                    from .commission_supply import shortage_guidance_db

                    item["guidance"] = shortage_guidance_db(
                        kernel.e, db, cid, order, eco
                    )
                break
            wage = order["wage_gp"]
            if balance < wage:
                break
            label = f"{'Prepare parts for' if not i else 'Finish'} {name} · {order['minutes'][i]} min · {wage} gp"
        else:
            if (
                eco._inventory_qty_db(
                    db,
                    cid,
                    order["owner_kind"],
                    order["owner_id"],
                    order["output_item_id"],
                )
                < order["quantity"]
            ):
                break
            label = f"Dispatch {name} to {order['destination_name']} · {order['travel_hours']:g} h freight"
        actions.append(_choice(action, label, order_id=oid))
        item["guidance"] = label
        break
    actions.append(
        _choice(
            CANCEL,
            f"Cancel {name} · {order['paid_gp']} gp spent on labor stays paid",
            order_id=oid,
        )
    )
    return [item]


def resolve_db(kernel, db, cid, actor, params):
    for view in options_db(kernel, db, cid, actor):
        if any(c["parameters"] == params for c in view["actions"]):
            action = params["action"]
            return view["minutes"][WORK.index(action)] if action in WORK else 0
    raise ValueError("Workshop order unavailable")


def execute_db(kernel, db, cid, aid, params, tx_key, fingerprint):
    engine, eco = kernel.e, kernel.economy
    actor = kernel._actor_db(db, cid, aid)
    minutes = resolve_db(kernel, db, cid, actor, params)
    action = params["action"]
    now = _now(db, cid)
    if action == PLACE:
        order = next(
            t
            for t in _local_offers(engine, db, cid, actor)
            if t["source_market_id"] == params["market_id"]
        )
        oid = sha256(engine._dumps([cid, aid, tx_key]).encode()).hexdigest()[:32]
        order.update(order_id=oid, paid_gp=0, status="ordered")
    else:
        order = _last(engine, db, cid, aid)
    owner = order["owner_kind"], order["owner_id"]
    customer = "character", aid
    cost = 0
    if action in WORK:
        i = WORK.index(action)
        cost = order["wage_gp"]
        worker = order["worker_id"]
        until = (now + timedelta(minutes=minutes)).isoformat()
        db.execute(
            """INSERT INTO sim_agent_state(campaign_id,npc_id,last_action,last_score,last_decision_time,
                    committed_until,updated_at) VALUES(?,?,'commission',0,?,?,?)
                    ON CONFLICT(campaign_id,npc_id) DO UPDATE SET last_action='commission',
                    committed_until=excluded.committed_until,updated_at=excluded.updated_at""",
            (cid, worker, now.isoformat(), until, engine._now()),
        )
        # Perform the transformation at the end of the supervised interval.
        # Loss of prerequisites aborts the entire transaction, including time.
        SimulationKernel(engine).advance_db(
            db, cid, minutes, reason="Supervised workshop commission"
        )
        kernel._require_not_in_combat_db(db, cid, aid)
        end_actor = kernel._actor_db(db, cid, aid)
        if end_actor["location"] != order["location_id"]:
            raise ValueError("Workshop no longer local")
        if not any(
            all(order.get(k) == v for k, v in terms.items())
            for terms in _local_offers(engine, db, cid, end_actor)
        ):
            raise ValueError("Workshop terms changed during work")
        _worker(engine, db, cid, order)
        run_stage_db(engine, db, cid, order, i)
        eco._transfer_balance_db(db, cid, *owner, "npc", worker, "gp", cost)
        eco._transfer_balance_db(db, cid, *customer, *owner, "gp", cost)
        order["status"] = ("prepared", "finished")[i]
    elif action == CANCEL:
        order["status"] = "cancelled"
    elif action == TAKE:
        cost = order["fee_gp"] - order["paid_gp"]
        eco._adjust_inventory_db(
            db,
            cid,
            "location",
            order["destination_id"],
            order["output_item_id"],
            -order["quantity"],
        )
        eco._adjust_inventory_db(
            db, cid, *customer, order["output_item_id"], order["quantity"]
        )
        eco._transfer_balance_db(db, cid, *customer, *owner, "gp", cost)
        order["status"] = "collected"
    revision = engine._next_revision(db, cid)
    if action == SHIP:
        order["shipment_id"] = dispatch_db(engine, db, cid, revision, now, order)
        order["status"] = "in_transit"
    order["paid_gp"] += cost
    result = dict(
        _view(order),
        action=action,
        success=True,
        duration_minutes=minutes,
        cost_gp=cost,
        revision=revision,
    )
    engine._insert_event(
        db,
        cid,
        revision,
        "workshop_commission",
        f"Workshop order {order['status'].replace('_', ' ')}.",
        region=actor["location"],
        actor_id=aid,
        payload={
            "order_id": order["order_id"],
            "action": action,
            "status": order["status"],
        },
        sensitivity="PRIVATE",
        scope_type="ENTITY",
        principal_kind="character",
        principal_id=aid,
    )
    eco._record_tx_db(
        db,
        cid,
        revision,
        kind="workshop_commission",
        market_id=order["source_market_id"],
        world_time=_now(db, cid).isoformat(),
        tx_key=tx_key,
        actor_kind="character",
        actor_id=aid,
        request_fingerprint=fingerprint,
        total=cost,
        currency_key="gp",
        result=result,
        metadata=order,
    )
    return result
