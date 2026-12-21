"""Qualify a finite crop through local player approval and public trade."""

from datetime import datetime, timedelta

import pytest

import standalone_player
from standalone_player import PlayerSession, _binding
from test_crop_lifecycle_public import PROFILE, START, _world
from world_engine.economy import EconomyKernel


FARM = "player.farming.interact"
TRADE = "economy.interact"


def _choice(state, capability, **parameters):
    return next(
        option for option in state["options"]
        if option["capability"] == capability
        and all(option["parameters"].get(key) == value for key, value in parameters.items())
    )


def _ledger(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        owners = {"player": ("character", "hero"), "merchant": ("location", "farm")}
        cycle = db.execute(
            """SELECT phase,cycle_no,yield_materialized FROM economy_crop_cycles
               WHERE campaign_id='c' AND resource_node_id='field'"""
        ).fetchone()
        return {
            **{
                side: {
                    **{
                        item: economy._inventory_qty_db(db, "c", *owner, item)
                        for item in ("seed", "water", "grain")
                    },
                    "gp": economy._balance_db(db, "c", *owner, "gp"),
                }
                for side, owner in owners.items()
            },
            "node": db.execute(
                "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='field'"
            ).fetchone()[0],
            "cycle": tuple(cycle) if cycle else None,
            "trades": db.execute(
                """SELECT count(*) FROM economy_transactions WHERE campaign_id='c'
                   AND kind IN ('market_buy','market_sell')"""
            ).fetchone()[0],
            "campaign": tuple(db.execute(
                "SELECT world_time,revision FROM campaigns WHERE id='c'"
            ).fetchone()),
        }


def test_standalone_harvest_to_public_sale(tmp_path, monkeypatch):
    import app

    engine = _world(tmp_path)
    economy = EconomyKernel(engine)
    engine.upsert_location("c", "remote", "Remote")
    economy.save_market("c", "farm-market", "farm", "Farm Market", buy_markup=1, sell_discount=1)
    economy.save_market("c", "private-market", "farm", "Private Market",
                        owner_kind="npc", owner_id="thief", visibility="private")
    economy.save_market("c", "remote-market", "remote", "Remote Market")
    for item, price in (("seed", 2), ("water", 3), ("grain", 4)):
        engine.save_item_def("c", item, item.title(), base_price=price)
        for market_id in ("farm-market", "private-market", "remote-market"):
            economy.set_market_item("c", market_id, item, target_stock=0, demand_per_day=0)
    with engine._write_db() as db:
        for item in ("seed", "water"):
            economy._set_inventory_qty_db(db, "c", "character", "hero", item, 0)
            economy._set_inventory_qty_db(db, "c", "location", "farm", item, 4)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 40)
        economy._set_balance_db(db, "c", "location", "farm", "gp", 40)

    # Keep the HTTP controller and local inbox on disposable stores even when
    # this test shares a process with tests that import the HTTP module.
    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    slot_id = engine.get_active_save_slot()["slot_id"]
    state = player.resume(slot_id)

    def approve(choice, minutes):
        nonlocal state
        before = _ledger(engine)
        proposal = dict(_binding(state), capability=choice["capability"], parameters=choice["parameters"])
        pending = player.stage_turn(proposal)
        pid = pending["proposal_id"]
        assert player.stage_turn(proposal) == pending
        assert _ledger(engine) == before
        receipt = player.approve(pid)
        assert (receipt["status"], receipt["minutes"]) == ("completed", minutes), receipt
        state = player.get_state()
        committed = _ledger(engine)
        assert datetime.fromisoformat(committed["campaign"][0]) - datetime.fromisoformat(
            before["campaign"][0]
        ) == timedelta(minutes=minutes)
        assert player.approve(pid) == player.get_receipt(pid) == receipt
        assert _ledger(engine) == committed
        return receipt

    approve(_choice(state, FARM, action="prepare_soil", extractor_id="hero-a"), 10)
    seed = _choice(state, TRADE, action="buy", market_id="farm-market", item_id="seed", qty=PROFILE["seed_qty"])
    assert seed["label"].endswith("Farm Market")
    approve(seed, 10)
    planted = approve(_choice(state, FARM, action="plant", extractor_id="hero-a"), 10)
    assert planted["result"]["crop"]["phase"] == "planted"
    assert _ledger(engine)["player"]["seed"] == 0
    assert not any(o["capability"] == FARM and o["parameters"].get("action") == "harvest" for o in state["options"])
    water = _choice(state, TRADE, action="buy", market_id="farm-market", item_id="water", qty=PROFILE["water_qty"])
    assert water["label"].endswith("Farm Market")
    approve(water, 10)
    approve(_choice(state, FARM, action="irrigate", extractor_id="hero-a"), 10)
    assert _ledger(engine)["player"]["water"] == 0

    approve(_choice(state, "world.advance", minutes=60), 60)
    ready = _ledger(engine)
    assert (ready["player"]["grain"], ready["node"], ready["cycle"][2]) == (0, 0, 0)
    for grain, remaining in ((1, 1), (2, 0)):
        collected = approve(_choice(state, FARM, action="harvest", extractor_id="hero-a"), 60)
        assert collected["result"]["extraction"]["inventory_after"] == grain
        harvested = _ledger(engine)
        assert (harvested["player"]["grain"], harvested["node"]) == (grain, remaining)
    assert harvested["cycle"] == ("fallow", 1, 1)
    assert not any(o["capability"] == FARM and o["parameters"].get("action") == "harvest" for o in state["options"])

    grain_sales = [
        o for o in state["options"] if o["capability"] == TRADE
        and o["parameters"].get("action") == "sell" and o["parameters"].get("item_id") == "grain"
    ]
    assert len(grain_sales) == 1, grain_sales
    sale = grain_sales[0]
    assert sale["parameters"]["qty"] == PROFILE["yield_qty"]
    assert sale["parameters"]["market_id"] == "farm-market"
    assert sale["label"] == "Sell 2 Grain · 8 gp · Farm Market"
    sale_state = state
    receipt = approve(sale, 10)
    assert "Grain in stock · 0 → 2" in state["scene"], state["scene"]
    assert receipt["summary"] == "Received 8 gp. 10 minutes elapsed."
    sold = _ledger(engine)
    assert sold["player"]["gp"] - harvested["player"]["gp"] == pytest.approx(receipt["result"]["total"])
    assert harvested["merchant"]["gp"] - sold["merchant"]["gp"] == pytest.approx(receipt["result"]["total"])
    assert sold["player"] == {"seed": 0, "water": 0, "grain": 0, "gp": pytest.approx(40)}
    assert sold["merchant"] == {"seed": 3, "water": 2, "grain": 2, "gp": pytest.approx(40)}
    assert sold["trades"] == 3
    assert datetime.fromisoformat(state["world_time"]) == START + timedelta(minutes=240)
    assert not any(o["capability"] == TRADE and o["parameters"].get("action") == "sell"
                   and o["parameters"].get("item_id") == "grain" for o in state["options"])

    reopened = PlayerSession()
    reopened.resume(slot_id)
    assert reopened.approve(receipt["proposal_id"]) == reopened.get_receipt(receipt["proposal_id"]) == receipt
    replay = app.resolve_turn(app.ResolveTurnRequest(
        mode="execute",
        actor_kind="character",
        actor_id="hero",
        campaign_id="c",
        expected_revision=sale_state["expected_revision"],
        expected_catalog_hash=sale_state["expected_catalog_hash"],
        idempotency_key=receipt["proposal_id"],
        intents=[{"capability": sale["capability"], "parameters": sale["parameters"]}],
    ))
    assert replay["idempotent_replay"] is True
    assert _ledger(engine) == sold
