"""Trace a public crop sale into the next population tick."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

import standalone_player
from standalone_player import PlayerSession, _binding
from test_crop_lifecycle_public import START, _turn, _world
from test_standalone_production import TRADE, _choice
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.population import PopulationKernel


def _advance_to_population_tick(engine):
    now = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    minutes = int((START + timedelta(days=1) - now).total_seconds() / 60)
    result = engine.advance_world("c", minutes, "Next population tick")
    assert result["simulation"]["population_settlements"] == 1


def _food(engine):
    population = PopulationKernel(engine)
    with engine._db() as db:
        reserve = population.controlled_food_reserve_db(db, "c", "farm", 1)
        snapshot = population.snapshot_db(db, "c", location_id="farm")
        state = snapshot["population_state"]
        metrics = snapshot["metrics"]
        return {
            "reserve": reserve["food_units"],
            "reserve_days": reserve["reserve_days"],
            "capacity": metrics["food_capacity"],
            "ratio": metrics["food_ratio"],
            "authored_capacity": state["food_capacity"],
            "recorded_ratio": state["state"].get("food_ratio"),
            "recorded_pressure": state["migration_pressure"],
        }


def _stock(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return (
            economy._inventory_qty_db(db, "c", "character", "hero", "grain"),
            economy._inventory_qty_db(db, "c", "npc", "thief", "grain"),
            economy._inventory_qty_db(db, "c", "location", "farm", "grain"),
        )


def test_public_farm_sale_changes_next_tick_food_pressure_without_filling_reserves(tmp_path, monkeypatch):
    import app

    replenished = _world(tmp_path)
    replenished.set_simulation_seed("c", 80)
    replenished.save_item_def("c", "grain", "Grain", base_price=4, metadata={"population_food_units": 8})
    replenished.save_item_def("c", "provisions", "Provisions", metadata={"population_food_units": 4})
    replenished.set_inventory_item("c", "location", "farm", "provisions", 1)
    economy = EconomyKernel(replenished)
    for market in ("farm-market", "second-stall"):
        economy.save_market("c", market, "farm", market, owner_kind="npc", owner_id="thief",
                            buy_markup=1, sell_discount=1)
        economy.set_market_item("c", market, "grain", target_stock=0, demand_per_day=0)
    economy.set_market_item("c", "farm-market", "seed", target_stock=0, demand_per_day=0)
    replenished.set_inventory_item("c", "npc", "thief", "seed", 50)
    with replenished._write_db() as db:
        economy._set_balance_db(db, "c", "npc", "thief", "gp", 20)
    population = PopulationKernel(replenished)
    population.save_settlement("c", "farm", housing_capacity=20, water_capacity=20)
    population.save_cohort(
        "c", "farm-adults", "farm", count=20, age_band="adult",
        birth_rate_annual=0, death_rate_annual=0, replace_legacy=True,
    )

    for action in ("prepare_soil", "plant", "irrigate"):
        assert _turn(replenished, action, action)["status"] == "completed"
    replenished.advance_world("c", 60, "Crop matures")
    for step in range(2):
        harvest = _turn(replenished, "harvest", f"harvest-{step}")
        assert harvest["steps"][0]["result"]["extraction"]["qty"] == 1
    assert _stock(replenished) == (2, 0, 0)

    # Both branches start after the same harvest, with identical population,
    # controlled reserves and market inventory. Only one sells the grain.
    short_path = tmp_path / "short.sqlite3"
    with replenished._db() as source, closing(sqlite3.connect(short_path)) as target:
        source.backup(target)
    short = WorldEngine(short_path)
    assert _food(replenished) == _food(short)
    assert _food(short)["ratio"] == pytest.approx(0.2)

    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", replenished)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    state = player.resume(replenished.get_active_save_slot()["slot_id"])
    sale = _choice(state, TRADE, action="sell", market_id="farm-market", item_id="grain", qty=2)
    pending = player.stage_turn(dict(_binding(state), capability=TRADE, parameters=sale["parameters"]))
    assert _stock(replenished) == (2, 0, 0)
    receipt = player.approve(pending["proposal_id"])
    assert (receipt["status"], receipt["result"]["total"], receipt["minutes"]) == ("completed", 8, 10)
    assert player.approve(pending["proposal_id"]) == receipt
    short.advance_world("c", receipt["minutes"], "Same elapsed time without selling")
    assert _stock(replenished) == (0, 2, 0)
    assert _stock(short) == (2, 0, 0)
    assert _food(replenished)["recorded_ratio"] is _food(short)["recorded_ratio"] is None
    assert replenished.get_campaign("c")["world_time"] == short.get_campaign("c")["world_time"]

    _advance_to_population_tick(replenished)
    _advance_to_population_tick(short)
    sold, held = _food(replenished), _food(short)
    assert (sold["capacity"], held["capacity"]) == (20, 4)
    assert (sold["ratio"], held["ratio"]) == pytest.approx((1, 0.2))
    assert (sold["recorded_ratio"], held["recorded_ratio"]) == pytest.approx((1, 0.2))
    assert sold["recorded_pressure"] < held["recorded_pressure"]
    assert sold["authored_capacity"] == held["authored_capacity"] == 0
    assert sold["reserve"] == held["reserve"] == 4
    assert sold["reserve_days"] == held["reserve_days"] == pytest.approx(0.2)
    assert _stock(replenished) == (0, 2, 0)
    assert _stock(short) == (2, 0, 0)

    # The public estimate sees only listed public-market stock. Stock on a
    # private market and unlisted stock held by a public trader stay private.
    state = player.resume(replenished.get_active_save_slot()["slot_id"])
    inspect = _choice(state, "population.inspect")
    observation = player.stage_turn(dict(
        _binding(state), capability=inspect["capability"], parameters=inspect["parameters"]
    ))
    observed = player.approve(observation["proposal_id"])
    assert observed["status"] == "completed" and observed["minutes"] == 0
    assert observed["result"]["settlement"]["food"] == "strained"
    assert _food(replenished) == sold
    short_population = PopulationKernel(short)
    assert short_population.public_snapshot("c", location_id="farm")["settlement"]["food"] == "unavailable"
    short.upsert_npc("c", "private-trader", "Private Trader", location="farm")
    short_market = EconomyKernel(short)
    short_market.save_market("c", "private-market", "farm", "Private Market",
                             owner_kind="npc", owner_id="private-trader", visibility="private")
    short_market.set_market_item("c", "private-market", "grain")
    short.set_inventory_item("c", "npc", "private-trader", "grain", 20)
    short.set_inventory_item("c", "npc", "thief", "provisions", 20)
    assert _food(short)["capacity"] == 244
    assert short_population.public_snapshot("c", location_id="farm")["settlement"]["food"] == "unavailable"
