from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.population import PopulationKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)
CAMPAIGN_ID = "employment-month"


def _clone_database(source: Path, destination: Path) -> None:
    with sqlite3.connect(source) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)


def _save_paid_job(
    engine: WorldEngine,
    campaign_id: str,
    *,
    funded: float,
    reserve: bool = False,
) -> None:
    life = NpcLifeKernel(engine)
    life.create_job(
        campaign_id,
        "shop-shift",
        "labor",
        "Private shop shift",
        location_id="shop",
        metadata={"advertisement": {"visibility": "public"}},
    )
    life.save_employment_terms(
        campaign_id,
        "shop-shift",
        employer_kind="location",
        employer_id="shop",
        wage_amount=1,
        shift_minutes=480,
        max_commute_hours=2,
        wage_mode="completed_shift",
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, campaign_id, "location", "shop", "gp", funded
        )
    if reserve:
        life.reserve_job(campaign_id, "shop-shift", "worker")


def _build_month_world(path: Path) -> None:
    engine = WorldEngine(path)
    engine.ensure_campaign(CAMPAIGN_ID, "Employment month", START.isoformat())
    engine.set_simulation_seed(CAMPAIGN_ID, 604)
    engine.upsert_location(CAMPAIGN_ID, "home", "Home")
    engine.upsert_location(CAMPAIGN_ID, "shop", "Shop")
    engine.save_location_link(CAMPAIGN_ID, "home", "shop", 0.5, bidirectional=True)
    engine.upsert_npc(
        CAMPAIGN_ID,
        "worker",
        "Worker",
        hp=5,
        max_hp=5,
        location="home",
    )
    EconomyKernel(engine).save_market(
        CAMPAIGN_ID, "shop-market", "shop", "Shop market"
    )
    population = PopulationKernel(engine)
    population.save_settlement(
        CAMPAIGN_ID,
        "shop",
        housing_capacity=200,
        water_capacity=200,
        sanitation=0.8,
        healthcare=0.8,
        prosperity=0.5,
        stability=0.8,
        attractiveness=0.5,
    )
    population.save_cohort(
        CAMPAIGN_ID,
        "stable-adults",
        "shop",
        count=100,
        age_band="adult",
        birth_rate_annual=0,
        death_rate_annual=0,
        labor_participation=0.5,
        transition_rate_annual=0,
        replace_legacy=True,
    )
    _save_paid_job(engine, CAMPAIGN_ID, funded=100)
    engine.save_npc_need(
        CAMPAIGN_ID,
        "worker",
        "wealth",
        90,
        baseline=90,
        drift_per_day=0,
    )


@pytest.fixture(scope="module")
def month_baseline(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("emergent-month") / "baseline.sqlite3"
    _build_month_world(path)
    return path


def _active_kernels(engine: WorldEngine, campaign_id: str) -> dict[str, bool]:
    with engine._db() as db:
        return {
            "economy": EconomyKernel(engine).has_activity_db(db, campaign_id),
            "population": PopulationKernel(engine).has_activity_db(db, campaign_id),
            "employment": NpcLifeKernel(engine).has_job_activity_db(db, campaign_id),
            "agency": AgencyKernel(engine).has_activity_db(db, campaign_id),
        }


def _canonical_month_state(engine: WorldEngine, campaign_id: str) -> dict:
    with engine._db() as db:
        economy = EconomyKernel(engine)
        return {
            "campaign": tuple(
                db.execute(
                    "SELECT id,world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()
            ),
            "npc": tuple(
                db.execute(
                    """SELECT id,hp,status,location FROM npcs
                       WHERE campaign_id=? AND id='worker'""",
                    (campaign_id,),
                ).fetchone()
            ),
            "balances": {
                "employer": economy._balance_db(
                    db, campaign_id, "location", "shop", "gp"
                ),
                "worker": economy._balance_db(
                    db, campaign_id, "npc", "worker", "gp"
                ),
            },
            "reservation": tuple(
                db.execute(
                    """SELECT status,reserved_world_time,last_settled_world_time,
                              total_work_minutes,paid_amount,remaining_commute_minutes,
                              unpaid_work_minutes,occupied_through_world_time,blocked_code
                       FROM npc_job_reservations
                       WHERE campaign_id=? AND job_id='shop-shift' AND npc_id='worker'""",
                    (campaign_id,),
                ).fetchone()
            ),
            "goal": [
                tuple(row)
                for row in db.execute(
                    """SELECT actor_id,status,desired_state_json,initial_state_json,
                              visibility,source_kind,source_id
                       FROM agency_goals WHERE campaign_id=? ORDER BY id""",
                    (campaign_id,),
                ).fetchall()
            ],
            "plan_steps": [
                tuple(row)
                for row in db.execute(
                    """SELECT s.operator_id,s.bindings_json,s.status,s.attempts,r.world_time
                       FROM agency_plan_steps s
                       LEFT JOIN mechanism_execution_receipts r
                         ON r.campaign_id=s.campaign_id AND r.execution_id=s.execution_id
                       WHERE s.campaign_id=? ORDER BY s.plan_id,s.step_index""",
                    (campaign_id,),
                ).fetchall()
            ],
            "payments": [
                tuple(row)
                for row in db.execute(
                    """SELECT world_time,sensitivity,scope_type,principal_kind,principal_id,payload_json
                       FROM events WHERE campaign_id=? AND event_type='employment_payment'
                       ORDER BY world_time,payload_json""",
                    (campaign_id,),
                ).fetchall()
            ],
            "population": [
                tuple(row)
                for row in db.execute(
                    """SELECT location_id,population FROM population_state
                       WHERE campaign_id=? ORDER BY location_id""",
                    (campaign_id,),
                ).fetchall()
            ],
        }


def _summed_simulation(results: list[dict], keys: tuple[str, ...]) -> dict[str, float]:
    return {
        key: sum(float(result["simulation"].get(key, 0)) for result in results)
        for key in keys
    }


def _need_value(engine: WorldEngine, campaign_id: str, npc_id: str, need: str) -> float:
    with engine._db() as db:
        return float(
            db.execute(
                """SELECT value FROM npc_needs
                   WHERE campaign_id=? AND npc_id=? AND need=?""",
                (campaign_id, npc_id, need),
            ).fetchone()["value"]
        )


@pytest.mark.parametrize(("days", "expected_payments"), [(7, 6), (30, 29)])
def test_real_week_and_month_are_whole_daily_equivalent(
    month_baseline: Path,
    tmp_path: Path,
    days: int,
    expected_payments: int,
) -> None:
    whole_path = tmp_path / f"whole-{days}.sqlite3"
    daily_path = tmp_path / f"daily-{days}.sqlite3"
    _clone_database(month_baseline, whole_path)
    _clone_database(month_baseline, daily_path)
    whole = WorldEngine(whole_path)
    daily = WorldEngine(daily_path)
    assert _active_kernels(whole, CAMPAIGN_ID) == {
        "economy": True,
        "population": True,
        "employment": True,
        "agency": True,
    }

    whole_result = whole.advance_world(
        CAMPAIGN_ID, days * 24 * 60, f"{days}-day whole employment"
    )
    daily_results = [
        daily.advance_world(CAMPAIGN_ID, 24 * 60, f"{days}-day daily {day}")
        for day in range(1, days + 1)
    ]

    metrics = (
        "agency_plans_created",
        "agency_plan_steps",
        "employment_attempted",
        "employment_settled",
        "employment_work_minutes",
        "employment_payments",
        "employment_blocked",
        "population_births",
        "population_deaths",
    )
    assert {
        key: float(whole_result["simulation"].get(key, 0)) for key in metrics
    } == _summed_simulation(daily_results, metrics)
    assert _canonical_month_state(whole, CAMPAIGN_ID) == _canonical_month_state(
        daily, CAMPAIGN_ID
    )
    state = _canonical_month_state(whole, CAMPAIGN_ID)
    assert state["balances"] == {
        "employer": pytest.approx(100 - expected_payments),
        "worker": pytest.approx(expected_payments),
    }
    assert len(state["payments"]) == expected_payments
    assert state["reservation"][3] == expected_payments * 480
    assert state["npc"][3] == "shop"


def _build_reserved_world(
    path: Path,
    campaign_id: str,
    *,
    funded: float,
) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign(campaign_id, campaign_id, START.isoformat())
    engine.upsert_location(campaign_id, "home", "Home")
    engine.upsert_location(campaign_id, "shop", "Shop")
    engine.save_location_link(campaign_id, "home", "shop", 0.5, bidirectional=True)
    engine.upsert_npc(
        campaign_id, "worker", "Worker", hp=5, max_hp=5, location="home"
    )
    _save_paid_job(engine, campaign_id, funded=funded, reserve=True)
    return engine


def test_simulation_mortality_and_unfunded_incapacity_recovery_boundaries(
    tmp_path: Path,
) -> None:
    recovery = _build_reserved_world(
        tmp_path / "recovery.sqlite3", "recovery", funded=0
    )
    first = recovery.advance_world("recovery", 12 * 60, "unfunded boundary")
    assert first["simulation"]["employment_blocked"] == 1
    with recovery._write_db() as db:
        EconomyKernel(recovery)._set_balance_db(
            db, "recovery", "location", "shop", "gp", 10
        )
        db.execute(
            "UPDATE npcs SET hp=0 WHERE campaign_id='recovery' AND id='worker'"
        )
    second = recovery.advance_world("recovery", 24 * 60, "incapacitated boundary")
    assert second["simulation"]["employment_blocked"] == 1
    with recovery._write_db() as db:
        db.execute(
            "UPDATE npcs SET hp=5 WHERE campaign_id='recovery' AND id='worker'"
        )
    third = recovery.advance_world("recovery", 24 * 60, "recovered boundary")
    assert third["simulation"]["employment_payments"] == 1
    with recovery._db() as db:
        economy = EconomyKernel(recovery)
        row = db.execute(
            """SELECT status,total_work_minutes,paid_amount,blocked_code
               FROM npc_job_reservations WHERE campaign_id='recovery'
                 AND job_id='shop-shift' AND npc_id='worker'"""
        ).fetchone()
        assert economy._balance_db(
            db, "recovery", "npc", "worker", "gp"
        ) == pytest.approx(1)
    assert tuple(row) == ("active", 480, pytest.approx(1), None)

    mortality = _build_reserved_world(
        tmp_path / "mortality.sqlite3", "mortality", funded=10
    )
    with mortality._write_db() as db:
        db.execute(
            """UPDATE npcs SET hp=0,status='dead'
               WHERE campaign_id='mortality' AND id='worker'"""
        )
    dead = mortality.advance_world("mortality", 12 * 60, "mortality boundary")
    assert dead["simulation"]["employment_released"] == 1
    with mortality._db() as db:
        status = db.execute(
            """SELECT status FROM npc_job_reservations
               WHERE campaign_id='mortality' AND job_id='shop-shift'
                 AND npc_id='worker'"""
        ).fetchone()[0]
    assert status == "released"


def _save_decide_marker(engine: WorldEngine, campaign_id: str) -> None:
    engine.save_npc_need(
        campaign_id, "worker", "marker", 0, baseline=0, drift_per_day=0
    )
    engine.save_npc_action(
        campaign_id,
        "worker",
        "decide-work",
        base_utility=10,
        effects=[{"type": "need", "need": "marker", "delta": 10}],
        cost_hours=2,
    )
    engine.save_simulation_rule(
        campaign_id,
        "daily-decision",
        "decide",
        cadence="day",
        priority=100,
        params={"top_k": 1},
    )


@pytest.mark.parametrize(
    ("agency_cost_hours", "expected_decide", "expected_marker"),
    [(2, 0, 0), (0, 1, 10)],
)
def test_decide_respects_agency_future_commitment_but_zero_time_is_free(
    tmp_path: Path,
    agency_cost_hours: float,
    expected_decide: int,
    expected_marker: float,
) -> None:
    campaign_id = f"agency-{int(agency_cost_hours)}"
    engine = WorldEngine(tmp_path / f"{campaign_id}.sqlite3")
    engine.ensure_campaign(campaign_id, campaign_id, START.isoformat())
    engine.upsert_location(campaign_id, "shop", "Shop")
    engine.upsert_npc(
        campaign_id, "worker", "Worker", hp=5, max_hp=5, location="shop"
    )
    _save_decide_marker(engine, campaign_id)
    MechanismKernel(engine).save_operator(
        campaign_id,
        {
            "id": "agency-work",
            "bindings": {"actor": {"required": True, "kinds": ["npc"]}},
            "effects": [
                {
                    "op": "world_state.set",
                    "key": "agency_done",
                    "value": True,
                    "reason": "month integration",
                }
            ],
            "planning_effects": {"agency_done": True},
            "cost_hours": agency_cost_hours,
        },
    )
    agency = AgencyKernel(engine)
    agency.save_affordance(
        campaign_id,
        "agency-work",
        "agency-work",
        source_kind="location",
        source_id="shop",
        location_id="shop",
        actor_kinds=["npc"],
    )
    agency.save_goal(
        campaign_id, "agency-goal", "npc", "worker", {"agency_done": True}
    )

    result = engine.advance_world(campaign_id, 12 * 60, "agency versus DECIDE")

    assert result["simulation"]["agency_plan_steps"] == 1
    assert result["simulation"]["decide"] == expected_decide
    assert _need_value(engine, campaign_id, "worker", "marker") == expected_marker


def test_paid_work_occupancy_blocks_same_boundary_decide(
    tmp_path: Path,
) -> None:
    engine = _build_reserved_world(
        tmp_path / "employment-decide.sqlite3", "employment-decide", funded=10
    )
    _save_decide_marker(engine, "employment-decide")

    result = engine.advance_world(
        "employment-decide", 12 * 60, "employment versus DECIDE"
    )

    assert result["simulation"]["employment_work_minutes"] == 480
    assert result["simulation"]["employment_payments"] == 1
    assert result["simulation"]["decide"] == 0
    assert _need_value(engine, "employment-decide", "worker", "marker") == 0
