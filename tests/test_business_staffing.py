"""Exercise business vacancies through public turns and canonical NPC wages."""

from test_player_business_controls import _turn, _world
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel


PRODUCER = "hero-mill"
POST = {"action": "post_vacancy", "producer_id": PRODUCER, "wage_amount": 2, "shift_minutes": 60}


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _denied(turn):
    assert turn["status"] == "failed", turn
    assert turn["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def _staffing(engine, key):
    return _result(_turn(engine, "hero", {"action": "status", "producer_id": PRODUCER}, key))["business"]["staffing"]


def _wait(engine, minutes, key):
    return _result(engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": minutes}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    ))


def _ledger(engine, job_id):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        balances = (
            economy._balance_db(db, "c", "character", "hero", "gp"),
            economy._balance_db(db, "c", "npc", "worker", "gp"),
        )
        reservations = tuple(tuple(row) for row in db.execute(
            """SELECT npc_id,status,total_work_minutes,paid_amount FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id=? ORDER BY npc_id""", (job_id,),
        ))
        payments = tuple(
            event["amount"] for row in db.execute(
                "SELECT payload_json FROM events WHERE campaign_id='c' AND event_type='employment_payment' ORDER BY id"
            ) if (event := engine._loads(row[0]))["job_id"] == job_id
        )
    return balances, reservations, payments


def test_local_npc_takes_funded_vacancy_and_is_paid_once(tmp_path):
    path = tmp_path / "staffing.sqlite3"
    engine, _ = _world(path)
    engine.upsert_npc("c", "worker", "Worker", location="town", hp=10, max_hp=10)
    engine.save_npc_need("c", "worker", "wealth", 90)
    engine.upsert_location("c", "remote", "Remote")
    engine.save_location_link("c", "remote", "town", 1)
    engine.upsert_npc("c", "distant", "Distant", location="remote", hp=10, max_hp=10)
    engine.save_npc_need("c", "distant", "wealth", 90)

    post = _turn(engine, "hero", POST, "post")
    posted = _result(post)
    job_id = posted["job_id"]
    assert posted["status"] == "vacancy_posted"
    assert _ledger(engine, job_id) == ((7, 0), (), ())
    assert posted["staffing"]["vacancies"] == [{
        "job_id": job_id, "status": "open", "active_workers": 0, "paid_amount": 0,
        "wage_amount": 2, "currency_key": "gp", "shift_minutes": 60,
    }]
    assert _turn(engine, "hero", POST, "post")["idempotent_replay"] is True
    _denied(_turn(engine, "hero", POST, "duplicate"))

    _wait(engine, 1440, "first-day")
    assert _staffing(engine, "after-agency")["vacancies"][0]["status"] == "filled"
    _denied(_turn(engine, "hero", {"action": "close_vacancy", "producer_id": PRODUCER, "job_id": job_id}, "close-filled"))
    # Have supervision cross the next daily employment settlement boundary.
    _wait(engine, 1380, "before-payroll")
    assert _ledger(engine, job_id) == ((7, 0), (("worker", "active", 0, 0),), ())
    operating = {"action": "operate", "producer_id": PRODUCER}
    supervised = _turn(engine, "hero", operating, "supervise")
    result = _result(supervised)
    assert result["duration_minutes"] == 60
    assert result["balance_deltas"] == [{"key": "gp", "before": 7, "after": 5, "delta": -2}]
    balances, reservations, payments = _ledger(engine, job_id)
    assert reservations == (("worker", "active", 60, 2),)
    assert balances == (5, 2)
    assert sum(payments) == 2

    engine = WorldEngine(path)
    replay = _turn(engine, "hero", operating, "supervise")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == supervised["steps"]
    assert _ledger(engine, job_id) == (balances, reservations, payments)


def test_vacancy_close_is_local_funded_and_owner_scoped(tmp_path):
    engine, slot = _world(tmp_path / "close.sqlite3")
    engine.upsert_location("c", "remote", "Remote")
    EconomyKernel(engine).save_producer("c", "hero-second", "town", "character", "hero", "milling")
    _denied(_turn(engine, "hero", {**POST, "wage_amount": 8}, "over-budget"))
    initial = _staffing(engine, "before-post")
    assert initial["actions"][0]["parameters"]["action"] == "post_vacancy"
    job_id = _result(_turn(engine, "hero", POST, "post"))["job_id"]
    close = {"action": "close_vacancy", "producer_id": PRODUCER, "job_id": job_id}
    assert _staffing(engine, "after-post")["actions"][0]["parameters"] == close
    second = {**POST, "producer_id": "hero-second", "wage_amount": 6}
    _denied(_turn(engine, "hero", second, "funds-already-promised"))

    slots = SaveSlotKernel(engine)
    slots.bind_character(slot, "member")
    _denied(_turn(engine, "member", close, "wrong-owner"))
    _denied(_turn(engine, "member", {**POST, "producer_id": "guild-mill"}, "wrong-leader"))
    slots.bind_character(slot, "hero")
    _denied(_turn(engine, "hero", {**close, "producer_id": "guild-mill"}, "wrong-business"))
    engine.upsert_character("c", "hero", "Hero", location="remote", hp=10, max_hp=10)
    _denied(_turn(engine, "hero", close, "remote-owner"))
    engine.upsert_character("c", "hero", "Hero", location="town", hp=10, max_hp=10)

    receipt = _turn(engine, "hero", close, "close")
    assert _result(receipt)["status"] == "vacancy_closed"
    assert _result(receipt)["staffing"]["vacancies"] == []
    assert _turn(engine, "hero", close, "close")["idempotent_replay"] is True
    assert _ledger(engine, job_id) == ((7, 0), (), ())
    with engine._db() as db:
        assert db.execute("SELECT status FROM npc_jobs WHERE campaign_id='c' AND id=?", (job_id,)).fetchone()[0] == "cancelled"
    assert _result(_turn(engine, "hero", second, "after-freeing-funds"))["status"] == "vacancy_posted"
