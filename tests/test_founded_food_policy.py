"""Founding carries explicit source needs without inventing food or markets."""
from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_defaults import install_founded_civilization_db
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("configured", [True, False])
def test_founded_settlement_inherits_only_explicit_food_policy(tmp_path, configured):
    engine = WorldEngine(tmp_path / "food.sqlite3")
    engine.ensure_campaign("c", "Founding food", START.isoformat())
    engine.upsert_faction("c", "council", "Council")
    for location in ("source", "colony"):
        engine.upsert_location("c", location, location.title())
    engine.save_item_def("c", "provisions", "Provisions",
                         metadata={"population_food_units": 500})
    engine.set_inventory_item("c", "location", "colony", "provisions", 5)
    population = PopulationKernel(engine)
    population.save_settlement("c", "colony", housing_capacity=100, water_capacity=100)
    population.save_cohort("c", "colonists", "colony", count=20,
                           age_band="adult", replace_legacy=True)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        for location in ("source", "colony"):
            PoliticsKernel(engine).set_control_db(
                db, "c", location, "council", control=1,
                occupation_state="controlled", reason="fixture", revision=revision,
                when=START,
            )
        if configured:
            CivilizationKernel(engine).configure_scope_db(db, "c", {
                "id": "source-food", "domain": "economy", "faction_id": "council",
                "location_id": "source", "policy": {
                    "enabled": True, "allow_location_budget": True,
                    "allow_local_public_markets": False, "currency_key": "gp",
                    "food": {"daily_units_per_person": 2, "reserve_floor_days": 2,
                             "max_purchase_units_per_day": 0,
                             "market_demand_takeover": []},
                },
            }, revision=revision, when=START)
        install_founded_civilization_db(
            engine, db, "c", {"owner_faction_id": "council"},
            {"source_location_id": "source", "location_id": "colony"},
            revision=revision, when=START,
        )
        policies = db.execute(
            "SELECT policy_json FROM civilization_scopes WHERE campaign_id='c' "
            "AND location_id='colony'"
        ).fetchall()
        assert len(policies) == int(configured)
        if configured:
            assert engine._loads(policies[0][0])["food"]["daily_units_per_person"] == 2
        assert db.execute("SELECT COUNT(*) FROM economy_markets").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM economy_producers").fetchone()[0] == 0
    assert engine.get_inventory_items("c", "location", "colony")[0]["qty"] == 5
    engine.advance_world("c", 1440, "colony living costs")
    if configured:
        assert engine.get_inventory_items("c", "location", "colony")[0]["qty"] == pytest.approx(4.92)
    with engine._db() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
