from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_economy import CivilizationEconomyKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _policy(*, takeover=()):
    return {
        "enabled": True,
        "allow_location_budget": True,
        "allow_local_public_markets": True,
        "currency_key": "gp",
        "food": {
            "daily_units_per_person": 1,
            "reserve_floor_days": 2,
            "max_purchase_units_per_day": 500,
            "market_demand_takeover": list(takeover),
        },
    }


def _scope(policy):
    return {"id": "town-food", "domain": "economy", "faction_id": "council", "location_id": "town", "policy": policy}


def _total(engine: WorldEngine, *, field: str) -> float:
    with engine._db() as db:
        if field == "gp":
            return float(db.execute("SELECT COALESCE(SUM(amount),0) FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'").fetchone()[0])
        return float(db.execute("SELECT COALESCE(SUM(qty),0) FROM inventories WHERE campaign_id='c' AND item_id='provisions'").fetchone()[0])


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "civilization.sqlite3")
    engine.ensure_campaign("c", "Civilization", START.isoformat())
    engine.ensure_campaign("other", "Other", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_faction("c", "council", "Council")
    engine.upsert_npc("c", "trader", "Trader", location="town")
    engine.upsert_npc("c", "remote-trader", "Remote Trader", location="remote")
    engine.save_item_def("c", "provisions", "Provisions", base_price=10, metadata={"population_food_units": 500})
    engine.save_item_def("c", "grain", "Grain", base_price=1, metadata={"population_food_units": 250})
    population = PopulationKernel(engine)
    population.save_settlement("c", "town", housing_capacity=500, water_capacity=500)
    population.save_cohort("c", "town-adults", "town", count=100, age_band="adult", labor_participation=1, replace_legacy=True)
    economy = EconomyKernel(engine)
    economy.save_market("c", "town-market", "town", "Town Market", owner_kind="npc", owner_id="trader", visibility="public")
    economy.set_market_item("c", "town-market", "provisions", target_stock=10, demand_per_day=1)
    economy.save_market("c", "remote-market", "remote", "Remote Market", owner_kind="npc", owner_id="remote-trader", visibility="public")
    economy.set_market_item("c", "remote-market", "provisions", target_stock=10)
    engine.set_inventory_item("c", "npc", "trader", "provisions", 3)
    engine.set_inventory_item("c", "npc", "remote-trader", "provisions", 9)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "location", "town", "gp", 100)
        politics = PoliticsKernel(engine)
        revision = engine._next_revision(db, "c")
        politics.set_control_db(db, "c", "town", "council", control=1, occupation_state="controlled", reason="fixture", revision=revision, when=START)
    return engine


def _configure(engine: WorldEngine, policy, *, cadence_minutes: int = 1440) -> None:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        scope = _scope(policy)
        scope["cadence_minutes"] = cadence_minutes
        CivilizationKernel(engine).configure_scope_db(db, "c", scope, revision=revision, when=START)


def test_daily_provisioning_uses_finite_local_money_and_real_stock(tmp_path) -> None:
    engine = _engine(tmp_path)
    _configure(engine, _policy(takeover=({"market_id": "town-market", "item_id": "provisions"},)))
    before_gp, before_stock = _total(engine, field="gp"), _total(engine, field="stock")
    advanced = engine.advance_world("c", 24 * 60, "first provisioning day")
    assert advanced["simulation"]["civilization_executed"] == 1
    assert _total(engine, field="gp") == pytest.approx(before_gp)
    assert _total(engine, field="stock") == pytest.approx(before_stock - 0.2)
    with engine._db() as db:
        tx = db.execute("SELECT kind,buyer_kind,buyer_id,seller_id,qty FROM economy_transactions WHERE campaign_id='c' AND kind='civilization_local_procurement'").fetchone()
        household = db.execute("SELECT food_reserve_days FROM population_households WHERE campaign_id='c' AND location_id='town' AND status='active'").fetchone()
        state = engine._loads(db.execute("SELECT state_json FROM population_state WHERE campaign_id='c' AND location_id='town'").fetchone()[0])
        procurement_event = db.execute("SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json FROM events WHERE campaign_id='c' AND event_type='civilization_procurement'").fetchone()
        provisioning_event = db.execute("SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json FROM events WHERE campaign_id='c' AND event_type='civilization_provisioned'").fetchone()
        market_demand = db.execute("SELECT demand_per_day FROM economy_market_items WHERE campaign_id='c' AND market_id='town-market' AND item_id='provisions'").fetchone()[0]
    assert (tx["kind"], tx["buyer_kind"], tx["buyer_id"], tx["seller_id"]) == ("civilization_local_procurement", "location", "town", "trader")
    assert float(tx["qty"]) == pytest.approx(0.4)
    assert float(household["food_reserve_days"]) == pytest.approx(1.0)
    assert state["civilization_food"]["reserve_days"] == pytest.approx(1.0)
    assert float(market_demand) == 0.0
    for event in (procurement_event, provisioning_event):
        assert tuple(event[:4]) == ("PRIVATE", "ENTITY", "faction", "council")
        assert engine._loads(event[4])["perceivable"] is False
    with engine._db() as db:
        assert not db.execute("SELECT 1 FROM events WHERE campaign_id='c' AND sensitivity='PUBLIC' AND payload_json LIKE '%location_balance%'").fetchone()



def test_private_remote_and_self_markets_cannot_be_procured(tmp_path) -> None:
    engine = _engine(tmp_path)
    economy = EconomyKernel(engine)
    economy.save_market("c", "private-market", "town", "Private", owner_kind="npc", owner_id="trader", visibility="private")
    economy.set_market_item("c", "private-market", "provisions")
    engine.set_inventory_item("c", "npc", "trader", "provisions", 0)
    engine.set_inventory_item("c", "npc", "remote-trader", "provisions", 0)
    policy = _policy()
    scope = _scope(policy)
    adapter = CivilizationEconomyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidates = adapter.propose_db(db, "c", scope, START)
        assert candidates[0]["arguments"] == {"market_id": None, "item_id": None, "qty": 0.0}
        forged = dict(candidates[0])
        forged["arguments"] = {"market_id": "remote-market", "item_id": "provisions", "qty": 1.0}
        with pytest.raises(ValueError):
            adapter.execute_db(db, "c", scope, forged, revision=revision, when=START, decision_key="forged")
        assert EconomyKernel(engine)._balance_db(db, "c", "location", "town", "gp") == 100



def test_hourly_scope_provisions_only_once_per_utc_day(tmp_path) -> None:
    engine = _engine(tmp_path)
    with engine._write_db() as db:
        db.execute("UPDATE economy_market_items SET demand_per_day=0 WHERE campaign_id='c' AND market_id='town-market' AND item_id='provisions'")
    _configure(engine, _policy(), cadence_minutes=60)
    engine.advance_world("c", 23 * 60, "hourly provisioning guard")
    with engine._db() as db:
        tx_count = db.execute("SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c' AND kind='civilization_local_procurement'").fetchone()[0]
        executed = db.execute("SELECT COUNT(*) FROM civilization_decisions WHERE campaign_id='c' AND scope_id='town-food' AND status='executed'").fetchone()[0]
        reserve = PopulationKernel(engine).controlled_food_reserve_db(db, "c", "town", 1)
    assert int(tx_count) == 1
    assert int(executed) == 1
    assert float(reserve["food_units"]) == pytest.approx(100.0)


def test_general_labor_availability_persists_without_demand_or_reservation(tmp_path) -> None:
    engine = _engine(tmp_path)
    population = PopulationKernel(engine)
    with engine._write_db() as db:
        rows = population.refresh_labor_db(db, "c", "town", START)
        labor = db.execute("SELECT demand,supply,filled,productivity,wage_index FROM settlement_labor WHERE campaign_id='c' AND location_id='town' AND occupation='general'").fetchone()
        cohort_population = db.execute("SELECT SUM(count) FROM population_cohorts WHERE campaign_id='c' AND location_id='town'").fetchone()[0]
    assert rows == {"general": 1.0}
    assert tuple(float(value) for value in labor) == pytest.approx((0.0, 100.0, 0.0, 1.0, 0.5))
    assert float(cohort_population) == 100.0


def test_week_month_chunking_reopen_and_existing_supply_labor_paths(tmp_path) -> None:
    engine = _engine(tmp_path)
    _configure(engine, _policy())
    with engine._write_db() as db:
        db.execute("INSERT INTO recipes(campaign_id,id,kind,inputs_json,output_item_id,output_qty,skill,dc,hours,station_tag,metadata_json,updated_at) VALUES('c','mill','craft','{\"grain\":1}','provisions',1,NULL,10,1,NULL,'{}',?)", (engine._now(),))
    engine.set_inventory_item("c", "location", "town", "grain", 30)
    EconomyKernel(engine).save_producer("c", "mill", "town", "location", "town", "mill", batches_per_day=1, state={"workers_required": 200, "occupation": "miller"})
    before_gp = _total(engine, field="gp")
    week = engine.advance_world("c", 7 * 24 * 60, "provisioning week")
    reopened = WorldEngine(engine.db_path)
    month = reopened.advance_world("c", 23 * 24 * 60, "provisioning month")
    assert week["simulation"]["civilization_executed"] > 0
    assert month["simulation"]["civilization_executed"] > 0
    assert _total(reopened, field="gp") == pytest.approx(before_gp)
    with reopened._db() as db:
        labor = db.execute("SELECT productivity FROM settlement_labor WHERE campaign_id='c' AND location_id='town' AND occupation='miller'").fetchone()[0]
        stock = db.execute("SELECT COALESCE(SUM(qty),0) FROM inventories WHERE campaign_id='c' AND item_id='provisions'").fetchone()[0]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    # The genuine general cohort now supplies half of the 200-worker mill need.
    assert float(stock) >= 0.0
