"""Run an authored NPC job and a player's operating policy through one ledger."""

from datetime import timedelta

from test_player_business_controls import START, _qty, _turn, _world

from world_engine import WorldEngine
from world_engine.business_operating_costs import (
    BUSINESS_EMPLOYMENT_PRODUCER_KEY,
    BUSINESS_OPERATING_COST_KEY,
)
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel


def _payroll_world(path):
    engine, _ = _world(path)
    economy = EconomyKernel(engine)
    economy.save_producer(
        "c", "hero-mill", "town", "character", "hero", "milling",
        batches_per_day=24,
        state={
            BUSINESS_OPERATING_COST_KEY: {
                "cadence_hours": 24,
                "currency_key": "gp",
                "max_catch_up_periods": 1,
                "overhead": [
                    {"line_id": "rent", "label": "Mill rent", "payee_kind": "character",
                     "payee_id": "member", "amount": 2},
                ],
            },
        },
    )
    engine.upsert_npc("c", "worker", "Worker", hp=5, max_hp=5, location="town")
    life = NpcLifeKernel(engine)
    life.create_job(
        "c", "mill-job", "labor", "Mill work", location_id="town",
        metadata={BUSINESS_EMPLOYMENT_PRODUCER_KEY: "hero-mill"},
    )
    life.save_employment_terms(
        "c", "mill-job", employer_kind="character", employer_id="hero",
        wage_amount=5, shift_minutes=480, wage_mode="completed_shift",
    )
    life.reserve_job("c", "mill-job", "worker")
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 9)
        economy._set_inventory_qty_db(db, "c", "character", "hero", "grain", 300)
    return engine


def _wait(engine, minutes, key):
    result = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": minutes}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    )
    assert result["status"] == "completed", result
    return result


def _business(engine, action, key):
    result = _turn(engine, "hero", {"action": action, "producer_id": "hero-mill"}, key)
    assert result["status"] == "completed", result
    return result


def _status(engine, key):
    return _business(engine, "status", key)["steps"][0]["result"]["business"]


def _ledger(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        balances = tuple(
            economy._balance_db(db, "c", kind, owner_id, "gp")
            for kind, owner_id in [
                ("character", "hero"), ("npc", "worker"),
                ("character", "member"), ("faction", "guild"),
            ]
        )
        wages = tuple(
            (row["world_time"], engine._loads(row["payload_json"])["amount"])
            for row in db.execute(
                """SELECT world_time,payload_json FROM events
                   WHERE campaign_id='c' AND event_type='employment_payment'
                   ORDER BY world_time"""
            )
        )
        paid_periods = tuple(
            row["due_world_time"] for row in db.execute(
                """SELECT due_world_time FROM economy_business_cost_receipts
                   WHERE campaign_id='c' AND producer_id='hero-mill' AND status='settled'
                   ORDER BY due_world_time"""
            )
        )
    return balances, wages, paid_periods


def test_authored_overhead_is_inert_until_the_player_enables_it(tmp_path):
    engine = _payroll_world(tmp_path / "inert.sqlite3")
    _wait(engine, 1440, "wait-first-shift")
    status = _status(engine, "read-not-enabled")["operating_lifecycle"]
    assert status["status"] == "not_enabled"
    assert status["payroll"]["paid_amount"] == 5
    assert _ledger(engine) == (
        (4, 5, 0, 11), (((START + timedelta(days=1)).isoformat(), 5),), (),
    )


def test_payroll_and_overhead_share_ledger_and_replay_after_reopen(tmp_path):
    path = tmp_path / "payroll.sqlite3"
    engine = _payroll_world(path)
    day_one, day_two, day_three = [
        (START + timedelta(days=day)).isoformat() for day in (1, 2, 3)
    ]
    _business(engine, "enable_lifecycle", "enable-costs")
    assert _ledger(engine) == ((9, 0, 0, 11), (), ())

    _wait(engine, 1440, "wait-first-shift")
    assert _ledger(engine) == ((2, 5, 2, 11), ((day_one, 5),), (day_one,))
    paid = _status(engine, "read-first-shift")["operating_lifecycle"]
    assert paid["payroll"] == {
        "linked_jobs": 1, "active_jobs": 1, "reservations": 1,
        "active_workers": 1, "insufficient_funds": 0, "paid_amount": 5,
    }
    assert paid["owner_balance"] == 2
    assert _qty(engine, "character", "hero", "flour") > 0

    _wait(engine, 1440, "wait-second-shift")
    assert _ledger(engine) == ((0, 5, 4, 11), ((day_one, 5),), (day_one, day_two))
    before_pause = _qty(engine, "character", "hero", "flour")
    _wait(engine, 60, "wait-for-payroll-pause")
    paused = _status(engine, "read-insolvent")
    assert not paused["active"]
    assert paused["operating_lifecycle"]["status"] == "insolvent"
    assert paused["operating_lifecycle"]["failure_code"] == "payroll_insufficient_funds"
    assert paused["operating_lifecycle"]["payroll"]["insufficient_funds"] == 1
    assert _qty(engine, "character", "hero", "flour") == before_pause

    engine = WorldEngine(path)
    blocked = _ledger(engine)
    campaign = engine.get_campaign("c")
    replay = _wait(engine, 1440, "wait-second-shift")
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == campaign
    assert _ledger(engine) == blocked

    # Restore liquidity with a real transfer. Only the next employment
    # boundary can clear the blocked reservation and pay the next shift.
    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        economy._transfer_balance_db(db, "c", "faction", "guild", "character", "hero", "gp", 6)
    _wait(engine, 1380, "wait-third-shift")
    restored = ((1, 10, 4, 5), ((day_one, 5), (day_three, 5)), (day_one, day_two))
    assert _ledger(engine) == restored
    assert _qty(engine, "character", "hero", "flour") == before_pause
    recover = _business(engine, "recover", "recover-after-payroll")
    assert _status(engine, "read-recovered")["active"] is True
    assert _ledger(engine) == restored

    engine = WorldEngine(path)
    replay = _business(engine, "recover", "recover-after-payroll")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == recover["steps"]
    assert _ledger(engine) == restored
