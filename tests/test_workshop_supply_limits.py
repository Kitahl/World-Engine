"""Controls for time, authority and bounded exposure on the generated supply link."""

from datetime import datetime, timedelta

from test_commission_blockers import _offer, _site
from test_commission_restock import _measure
from test_starter_workshop_loop import (
    BUSINESS,
    MARKET,
    generated_workshop as workshop_fixture,
)
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel

generated_workshop = workshop_fixture


def _deplete(workshop):
    engine, payload, turn = workshop
    market, terms, customer = _site(payload)
    ore = next(
        r["item_id"]
        for r in payload["economy_supply_links"]
        if r["item_id"].endswith("__item_ore")
    )
    turn("place", BUSINESS, **_offer(turn, "find", "place_commission"))
    trade = dict(market_id=market["id"], item_id=ore)
    qty = turn("on-hand", MARKET, action="quote", **trade)["stock"]
    turn("take-stock", MARKET, action="buy", qty=qty, **trade)
    return market["location_id"], terms["destination_id"], customer, ore


def test_wholesale_guards_leave_money_and_stock_unchanged(generated_workshop):
    engine, payload, turn = generated_workshop
    site, seller, customer, item = _deplete(generated_workshop)
    eco = EconomyKernel(engine)
    baseline = _measure(engine, payload, item)
    when = baseline["time"].replace(minute=0) + timedelta(hours=1)
    with engine._write_db() as db:

        def unchanged():
            prior = [tuple(db.execute(sql)) for sql in queries]
            assert eco._supply_step_db(db, "shop", 1, when, None) == 0
            assert prior == [tuple(db.execute(sql)) for sql in queries]

        queries = [
            "SELECT * FROM owner_balances",
            "SELECT * FROM inventories",
            "SELECT * FROM economy_shipments",
        ]
        # Compare independent counterfactuals with the same live order.
        for sql, params in [
            (
                "UPDATE economy_markets SET owner_kind='character',owner_id=? WHERE location_id=?",
                (customer, site),
            ),
            (
                "UPDATE economy_markets SET visibility='private' WHERE location_id=?",
                (seller,),
            ),
            (
                "UPDATE location_links SET metadata_json=? WHERE from_id=? AND to_id=?",
                ('{"travel_closed":true}', seller, site),
            ),
            (
                "UPDATE economy_routes SET active=0 WHERE id LIKE '%workshop_inbound'",
                (),
            ),
            (
                "UPDATE economy_routes SET capacity_qty_per_day=3 WHERE id LIKE '%workshop_inbound'",
                (),
            ),
            (
                "UPDATE economy_market_items SET demand_pressure=1,target_stock=10000 WHERE market_id IN (SELECT id FROM economy_markets WHERE location_id=?) AND item_id=?",
                (seller, item),
            ),
            (
                "UPDATE inventories SET qty=5 WHERE owner_kind='location' AND owner_id=? AND item_id=?",
                (seller, item),
            ),
            (
                "UPDATE owner_balances SET amount=? WHERE owner_kind='location' AND owner_id=?",
                (
                    4
                    * eco._quote_db(
                        db,
                        "shop",
                        next(
                            m["id"]
                            for m in payload["economy_markets"]
                            if m["location_id"] == seller
                        ),
                        item,
                    )["wholesale_price"]
                    + 3,
                    site,
                ),
            ),
            (
                "UPDATE npcs SET stats_json='{}' WHERE id=?",
                (_site(payload)[1]["worker_id"],),
            ),
        ]:
            db.execute("SAVEPOINT one_case")
            assert db.execute(sql, params).rowcount > 0
            unchanged()
            db.execute("ROLLBACK TO one_case")
            db.execute("RELEASE one_case")
        assert eco._supply_step_db(db, "shop", 1, when, None) == 1
        unchanged()


def test_single_advance_reopen_and_second_shortage_do_not_double_buy(
    generated_workshop,
):
    engine, payload, turn = generated_workshop
    _, _, actor, item = _deplete(generated_workshop)
    initial = _measure(engine, payload, item)
    turn("until-arrival", "world.advance", minutes=170)
    arrived = _measure(engine, payload, item)
    (ship,) = arrived["shipments"]
    assert ship["status"] == "delivered" and ship["qty"] == 4
    assert datetime.fromisoformat(ship["depart_world_time"]) == initial[
        "time"
    ] + timedelta(minutes=50)
    assert datetime.fromisoformat(ship["eta_world_time"]) == arrived["time"]
    reopened = WorldEngine(engine.db_path)

    def act(key, cap, **params):
        result = reopened.resolve_turn(
            "shop",
            actor_kind="character",
            actor_id=actor,
            enforce_pbem=True,
            idempotency_key=key,
            intents=[dict(capability=cap, parameters=params)],
        )
        assert result["status"] == "completed", result
        return result["steps"][0]["result"]

    assert _measure(reopened, payload, item) == arrived
    # Repeated depletion of the same unstarted order cannot authorize another debit.
    act(
        "buy-again",
        MARKET,
        action="buy",
        market_id=_site(payload)[0]["id"],
        item_id=item,
        qty=3,
    )
    depleted = _measure(reopened, payload, item)
    act("next-day", "world.advance", minutes=1440)
    end = _measure(reopened, payload, item)
    assert end["shipments"] == [ship]
    assert end["supplier"] == depleted["supplier"]
    assert end["wholesaler"] == depleted["wholesaler"]
