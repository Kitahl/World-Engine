"""The town sells a workshop input to the customer before the paid shift starts."""

from datetime import timedelta
from math import floor

import pytest
from test_commission_blockers import _blocked, _ledger, _offer, _site
from test_starter_workshop_loop import (
    BUSINESS,
    MARKET,
)
from test_starter_workshop_loop import (
    generated_workshop as workshop_fixture,
)

from world_engine.economy import EconomyKernel

generated_workshop = workshop_fixture


@pytest.mark.parametrize("material", ["ore", "timber"])
def test_public_purchase_shortage_and_resale_restore_work(generated_workshop, material):
    engine, payload, turn = generated_workshop
    market, terms, customer = _site(payload)
    recipe = next(
        row for row in payload["recipes"] if row["id"] == terms["recipe_ids"][0]
    )
    item = next(key for key in recipe["inputs"] if key.endswith("__item_" + material))
    trade = {"market_id": market["id"], "item_id": item}

    def held():
        with engine._db() as db:
            return EconomyKernel(engine)._inventory_qty_db(
                db, "shop", "character", customer, item
            )

    opening = _ledger(engine, payload)
    owned = held()
    placed = turn("order", BUSINESS, **_offer(turn, "browse", "place_commission"))
    prepare = _offer(turn, "available", "prepare_commission")
    assert prepare["order_id"] == placed["order_id"]
    assert _ledger(engine, payload) == opening

    quote = turn("initial", MARKET, action="quote", **trade)
    assert quote["stock"] == pytest.approx(opening["materials"][item])
    # Purchase whole units from the generated stock, leaving less than a batch.
    qty = floor(quote["stock"])
    assert qty >= recipe["inputs"][item] > quote["stock"] - qty
    assert opening["customer"] >= quote["buy_price"] * qty + terms["fee_gp"]
    bought = turn("buy", MARKET, action="buy", qty=qty, **trade)
    assert bought["total"] == pytest.approx(quote["buy_price"] * qty)
    scarce = turn("scarce", MARKET, action="quote", **trade)
    assert scarce["stock"] == pytest.approx(quote["stock"] - qty)
    assert scarce["buy_price"] > quote["buy_price"]
    assert scarce["sell_price"] > quote["sell_price"]

    shortage = _ledger(engine, payload)
    assert shortage["materials"][item] == pytest.approx(scarce["stock"])
    assert held() == pytest.approx(owned + qty)
    assert shortage["customer"] == pytest.approx(opening["customer"] - bought["total"])
    assert shortage["supplier"] == pytest.approx(opening["supplier"] + bought["total"])
    assert shortage["worker"] == opening["worker"]
    assert shortage["parts"] == 0 and shortage["tools"] == [0, 0]
    _blocked(engine, payload, "try-without-input", prepare)
    assert held() == pytest.approx(owned + qty)
    (waiting,) = turn("waiting", BUSINESS, action="options")["commissions"]
    assert waiting["order_id"] == placed["order_id"]
    assert all(
        choice["parameters"]["action"] != "prepare_commission"
        for choice in waiting["actions"]
    )

    sold = turn("sell", MARKET, action="sell", qty=qty, **trade)
    assert sold["total"] == pytest.approx(scarce["sell_price"] * qty)
    restored = turn("restored", MARKET, action="quote", **trade)
    assert restored["stock"] == pytest.approx(quote["stock"])
    assert restored["buy_price"] < scarce["buy_price"]
    assert held() == pytest.approx(owned)
    supplied = _ledger(engine, payload)
    assert supplied["materials"] == pytest.approx(opening["materials"])
    net = bought["total"] - sold["total"]
    assert supplied["customer"] == pytest.approx(opening["customer"] - net)
    assert supplied["supplier"] == pytest.approx(opening["supplier"] + net)
    assert supplied["worker"] == opening["worker"]

    ready = _offer(turn, "ready", "prepare_commission")
    assert ready == prepare
    turn("work", BUSINESS, **ready)
    done = _ledger(engine, payload)
    assert done["materials"] == pytest.approx(
        {
            key: stock - recipe["inputs"][key]
            for key, stock in opening["materials"].items()
        }
    )
    assert done["parts"] == recipe["output_qty"] and done["tools"] == [0, 0]
    assert done["customer"] == pytest.approx(supplied["customer"] - terms["wage_gp"])
    assert done["worker"] == pytest.approx(supplied["worker"] + terms["wage_gp"])
    assert done["supplier"] == pytest.approx(supplied["supplier"])
    assert done["time"] - opening["time"] == timedelta(minutes=50)
