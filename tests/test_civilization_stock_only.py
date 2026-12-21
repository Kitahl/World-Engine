from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization_economy import CivilizationEconomyKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _policy(*, budget: bool, markets: bool) -> dict:
    return {
        "enabled": True,
        "allow_location_budget": budget,
        "allow_local_public_markets": markets,
        "currency_key": "gp",
        "food": {
            "daily_units_per_person": 2,
            "reserve_floor_days": 2,
            "max_purchase_units_per_day": 500,
            "market_demand_takeover": [],
        },
    }


def _scope(policy: dict) -> dict:
    return {
        "id": "colony-food",
        "domain": "economy",
        "faction_id": "council",
        "location_id": "colony",
        "policy": policy,
    }


def _engine(tmp_path, *, stock: float) -> WorldEngine:
    engine = WorldEngine(tmp_path / "stock-only.sqlite3")
    engine.ensure_campaign("c", "Stock-only", START.isoformat())
    engine.upsert_location("c", "colony", "Colony")
    engine.upsert_faction("c", "council", "Council")
    engine.save_item_def(
        "c",
        "provisions",
        "Provisions",
        metadata={"population_food_units": 500},
    )
    engine.set_inventory_item("c", "location", "colony", "provisions", stock)
    population = PopulationKernel(engine)
    population.save_settlement(
        "c", "colony", housing_capacity=100, water_capacity=100
    )
    population.save_cohort(
        "c",
        "colonists",
        "colony",
        count=20,
        age_band="adult",
        replace_legacy=True,
    )
    with engine._write_db() as db:
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "colony",
            "council",
            control=1,
            occupation_state="controlled",
            reason="fixture",
            revision=engine._next_revision(db, "c"),
            when=START,
        )
    return engine


@pytest.mark.parametrize(
    ("budget", "markets"),
    [(False, False), (True, False), (False, True)],
)
def test_owned_food_consumption_needs_no_procurement_permission(
    tmp_path, budget: bool, markets: bool
) -> None:
    engine = _engine(tmp_path, stock=5)
    adapter = CivilizationEconomyKernel(engine)
    scope = _scope(_policy(budget=budget, markets=markets))
    with engine._write_db() as db:
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        assert candidate["arguments"] == {
            "market_id": None,
            "item_id": None,
            "qty": 0.0,
        }
        result = adapter.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=engine._next_revision(db, "c"),
            when=START,
            decision_key=f"stock-{budget}-{markets}",
        )
        assert result["purchase"] is None
        assert result["consumption"]["consumed_food_units"] == pytest.approx(40)
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert engine.get_inventory_items(
        "c", "location", "colony"
    )[0]["qty"] == pytest.approx(4.92)


@pytest.mark.parametrize(
    ("budget", "markets"),
    [(False, False), (True, False), (False, True)],
)
def test_valid_market_candidate_cannot_cross_a_denied_permission_boundary(
    tmp_path, budget: bool, markets: bool
) -> None:
    engine = _engine(tmp_path, stock=0)
    engine.upsert_npc("c", "trader", "Trader", location="colony")
    economy = EconomyKernel(engine)
    economy.save_market(
        "c",
        "public-market",
        "colony",
        "Public Market",
        owner_kind="npc",
        owner_id="trader",
        visibility="public",
    )
    economy.set_market_item("c", "public-market", "provisions")
    engine.set_inventory_item("c", "npc", "trader", "provisions", 3)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "location", "colony", "gp", 100)
        adapter = CivilizationEconomyKernel(engine)
        allowed = _scope(_policy(budget=True, markets=True))
        market_candidate = adapter.propose_db(db, "c", allowed, START)[0]
        assert market_candidate["arguments"]["market_id"] == "public-market"
        denied = _scope(_policy(budget=budget, markets=markets))
        before = (
            economy._balance_db(db, "c", "location", "colony", "gp"),
            economy._inventory_qty_db(
                db, "c", "npc", "trader", "provisions"
            ),
            economy._inventory_qty_db(
                db, "c", "location", "colony", "provisions"
            ),
        )
        with pytest.raises(ValueError, match="requires explicit.*permissions"):
            adapter.execute_db(
                db,
                "c",
                denied,
                market_candidate,
                revision=engine._next_revision(db, "c"),
                when=START,
                decision_key=f"forged-market-{budget}-{markets}",
            )
        after = (
            economy._balance_db(db, "c", "location", "colony", "gp"),
            economy._inventory_qty_db(
                db, "c", "npc", "trader", "provisions"
            ),
            economy._inventory_qty_db(
                db, "c", "location", "colony", "provisions"
            ),
        )
        assert after == before
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
