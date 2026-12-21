"""Public competition for workshop ore and the paid, delayed wholesale response."""

from datetime import datetime, timedelta

import pytest
from test_commission_blockers import _blocked, _ledger, _offer, _site
from test_starter_workshop_loop import BUSINESS, MARKET
from test_starter_workshop_loop import generated_workshop as workshop_fixture

from world_engine.economy import EconomyKernel

generated_workshop = workshop_fixture


def _measure(engine, payload, item):
    market, terms, _ = _site(payload)
    now = _ledger(engine, payload)
    with engine._db() as db:
        now["wholesaler"] = EconomyKernel(engine)._balance_db(
            db, "shop", "location", terms["destination_id"], "gp"
        )
        now["pressure"] = db.execute(
            """SELECT demand_pressure FROM economy_market_items
               WHERE campaign_id='shop' AND market_id=? AND item_id=?""",
            (market["id"], item),
        ).fetchone()[0]
        now["shipments"] = [
            dict(s)
            for s in db.execute(
                """SELECT s.* FROM economy_shipments s JOIN economy_supply_links l
                   ON l.campaign_id=s.campaign_id AND l.id=s.supply_link_id
                   WHERE s.campaign_id='shop' AND l.dest_market_id=?
                   AND json_type(l.state_json,'$.workshop_restock_v1') IS NOT NULL""",
                (market["id"],),
            )
        ]
    return now


@pytest.mark.parametrize("case", ["active", "stocked", "cancelled"])
def test_generated_workshop_orders_only_for_live_shortage(generated_workshop, case):
    engine, payload, turn = generated_workshop
    market, terms, _ = _site(payload)
    recipe = next(r for r in payload["recipes"] if r["id"] == terms["recipe_ids"][0])
    ore = next(k for k in recipe["inputs"] if k.endswith("__item_ore"))
    trade = {"market_id": market["id"], "item_id": ore}

    def quote(key):
        return turn(key, MARKET, action="quote", **trade)

    def measure():
        return _measure(engine, payload, ore)

    start = measure()["time"]
    turn("order", BUSINESS, **_offer(turn, "browse", "place_commission"))
    prepare = _offer(turn, "available", "prepare_commission")
    opening = quote("initial")
    assert opening["stock"] == pytest.approx(21.56)
    if case != "stocked":
        sale = turn("buy-all", MARKET, action="buy", qty=opening["stock"], **trade)
        assert sale["market_stock"] == 0
    if case == "cancelled":
        turn("cancel", BUSINESS, **_offer(turn, "cancel-options", "cancel_commission"))

    before = measure()
    assert before["shipments"] == []
    previous = quote("before-demand")
    turn("first-hour", "world.advance", minutes=60 if case == "stocked" else 50)
    current = quote("after-demand")
    first = measure()
    assert first["time"] == start + timedelta(hours=1)
    assert (
        first["customer"] == before["customer"] and first["worker"] == before["worker"]
    )
    if case == "stocked":
        assert current["stock"] >= recipe["inputs"][ore]
        assert first["pressure"] <= before["pressure"]
        assert first["shipments"] == []
        assert _offer(turn, "still-available", "prepare_commission") == prepare
        return

    # Hold displayed stock constant to distinguish unmet demand from scarcity alone.
    assert previous["stock"] == current["stock"] == 0
    assert current["buy_price"] > previous["buy_price"]
    assert first["pressure"] > before["pressure"]
    if case == "cancelled":
        assert first["shipments"] == []
        assert first["supplier"] == before["supplier"]
        assert first["wholesaler"] == before["wholesaler"]
        return

    (ship,) = first["shipments"]
    assert (
        ship["item_id"] == ore and ship["qty"] == 4 and ship["status"] == "in_transit"
    )
    assert (ship["from_owner_kind"], ship["from_owner_id"]) == (
        "location",
        terms["destination_id"],
    )
    assert (ship["to_owner_kind"], ship["to_owner_id"]) == (
        "location",
        market["location_id"],
    )
    assert datetime.fromisoformat(ship["depart_world_time"]) == start + timedelta(
        hours=1
    )
    assert datetime.fromisoformat(ship["eta_world_time"]) == start + timedelta(hours=3)
    cost = ship["goods_value"]
    assert cost > 0 and ship["shipping_cost"] == 0 and ship["currency_key"] == "gp"
    assert first["supplier"] == pytest.approx(before["supplier"] - cost)
    assert first["wholesaler"] == pytest.approx(before["wholesaler"] + cost)

    turn("in-flight", "world.advance", minutes=60)
    _blocked(engine, payload, "too-early", prepare)
    (waiting,) = turn("await-freight", BUSINESS, action="options")["commissions"]
    assert "in transit" in waiting["guidance"]
    pending = measure()
    assert pending["shipments"] == [ship]
    assert pending["materials"][ore] == pending["parts"] == 0

    turn("arrival", "world.advance", minutes=60)
    arrived = measure()
    (delivered,) = arrived["shipments"]
    assert delivered["id"] == ship["id"] and delivered["status"] == "delivered"
    assert arrived["time"] == start + timedelta(hours=3)
    for key in ("customer", "worker", "supplier", "wholesaler"):
        assert arrived[key] == pytest.approx(first[key])
    # Consumption follows arrival at the same hour, so slightly less than four remains.
    stock = quote("delivered")["stock"]
    assert stock == pytest.approx(arrived["materials"][ore], abs=1e-6)
    assert recipe["inputs"][ore] <= stock <= ship["qty"]
    ready = _offer(turn, "resupplied", "prepare_commission")
    assert ready == prepare
    turn("work", BUSINESS, **ready)
    made = measure()
    assert made["parts"] == recipe["output_qty"]
    assert made["materials"][ore] == pytest.approx(
        arrived["materials"][ore] - recipe["inputs"][ore]
    )
    assert made["worker"] == pytest.approx(arrived["worker"] + terms["wage_gp"])
    assert made["customer"] == pytest.approx(arrived["customer"] - terms["wage_gp"])
    assert made["time"] == arrived["time"] + timedelta(minutes=30)
