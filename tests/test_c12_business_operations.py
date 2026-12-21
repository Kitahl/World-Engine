"""Public business receipts tied to canonical stock, money, work and time."""

from test_business_staffing import POST
from test_commission_blockers import _ledger as commission_ledger
from test_player_business_controls import _producer, _qty, _world
from test_starter_workshop_loop import generated_workshop as workshop_fixture
from world_engine import WorldEngine
from world_engine.business_operating_costs import BUSINESS_OPERATING_COST_KEY
from world_engine.economy import EconomyKernel


CAP = "player.business.interact"
MILL = "hero-mill"
generated_workshop = workshop_fixture


def _execute(engine, key, parameters, *, campaign="c", actor="hero", capability=CAP):
    return engine.resolve_turn(
        campaign, actor_kind="character", actor_id=actor, mode="execute",
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _completed(turn, action, minutes):
    assert turn["status"] == "completed", turn
    assert turn["authoritative"] and turn["public_boundary_enforced"]
    step, = turn["steps"]
    assert step["status"] == "completed" and step["action_time"]["applied_minutes"] == minutes
    result = step["result"]
    assert result["action"] == action
    return result


def _balances(engine, campaign, owners):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return tuple(economy._balance_db(db, campaign, kind, actor, "gp") for kind, actor in owners)


def _mill(engine, action, minutes=0, *, key=None, **terms):
    return _completed(_execute(engine, key or action, {"action": action, "producer_id": MILL, **terms}),
                      action, minutes)


def test_production_and_vacancy_receipts_follow_owned_producer(tmp_path):
    engine, _ = _world(tmp_path / "production-receipts.sqlite3")
    opening = engine.get_campaign("c")
    before = _producer(engine, MILL)
    assert _mill(engine, "status")["business"]["active"] is True
    assert engine.get_campaign("c") == opening and _producer(engine, MILL) == before

    assert _mill(engine, "pause")["active"] is False and _producer(engine, MILL)["active"] == 0
    blocked = _execute(engine, "operate-paused", {"action": "operate", "producer_id": MILL})
    assert blocked["status"] == "failed"
    assert _qty(engine, "character", "hero", "grain") == 10
    assert _qty(engine, "character", "hero", "flour") == 0
    assert engine.get_campaign("c")["world_time"] == opening["world_time"]
    assert _mill(engine, "resume")["active"] is True and _producer(engine, MILL)["active"] == 1

    posted = _completed(_execute(engine, "post", POST), "post_vacancy", 0)
    job = posted["job_id"]
    open_vacancy, = posted["staffing"]["vacancies"]
    assert open_vacancy["job_id"] == job and open_vacancy["wage_amount"] == 2
    closed = _mill(engine, "close_vacancy", job_id=job)
    assert closed["status"] == "vacancy_closed" and closed["staffing"]["vacancies"] == []
    with engine._db() as db:
        assert db.execute("SELECT status FROM npc_jobs WHERE campaign_id='c' AND id=?", (job,)).fetchone()[0] == "cancelled"
    assert _balances(engine, "c", [("character", "hero")]) == (7,)
    assert engine.get_campaign("c")["world_time"] == opening["world_time"]

    operation = _mill(engine, "operate", 60)
    assert operation["production_batches"] == 1
    assert (_qty(engine, "character", "hero", "grain"), _qty(engine, "character", "hero", "flour")) == (8, 1)
    engine = WorldEngine(engine.db_path)
    replay = _execute(engine, "operate", {"action": "operate", "producer_id": MILL})
    assert replay["idempotent_replay"] is True and _completed(replay, "operate", 60) == operation
    assert (_qty(engine, "character", "hero", "grain"), _qty(engine, "character", "hero", "flour")) == (8, 1)


def test_overhead_recovery_pays_once_before_disabling_future_costs(tmp_path):
    engine, _ = _world(tmp_path / "lifecycle-receipts.sqlite3")
    economy = EconomyKernel(engine)
    economy.save_producer("c", MILL, "town", "character", "hero", "milling", batches_per_day=24, state={
        BUSINESS_OPERATING_COST_KEY: {
            "cadence_hours": 1, "currency_key": "gp", "max_catch_up_periods": 1,
            "overhead": [{"line_id": "rent", "label": "Rent", "payee_kind": "character",
                          "payee_id": "member", "amount": 8}],
        },
    })
    owners = [("character", "hero"), ("character", "member"), ("faction", "guild")]
    enabled = _mill(engine, "enable_lifecycle")
    assert enabled["operating_lifecycle"]["status"] == "active" and enabled["charged"] == 0
    assert _balances(engine, "c", owners) == (7, 0, 11)
    elapsed = _execute(engine, "first-due", {"minutes": 60}, capability="world.advance")
    assert elapsed["status"] == "completed"
    blocked = _mill(engine, "status", key="unpaid-overhead")["business"]
    assert not blocked["active"] and blocked["operating_lifecycle"]["status"] == "insolvent"
    refused = _execute(engine, "disable-with-debt", {"action": "disable_lifecycle", "producer_id": MILL})
    assert refused["status"] == "failed" and _balances(engine, "c", owners) == (7, 0, 11)

    with engine._write_db() as db:
        economy._transfer_balance_db(db, "c", "faction", "guild", "character", "hero", "gp", 1)
    recovered = _mill(engine, "recover")
    assert recovered["charged"] == 8 and recovered["operating_lifecycle"]["status"] == "active"
    assert _balances(engine, "c", owners) == (0, 8, 10) and _producer(engine, MILL)["active"] == 1
    disabled = _mill(engine, "disable_lifecycle")
    assert disabled["changed"] and disabled["operating_lifecycle"]["enabled"] is False

    engine = WorldEngine(engine.db_path)
    replay = _execute(engine, "recover", {"action": "recover", "producer_id": MILL})
    assert replay["idempotent_replay"] is True and _completed(replay, "recover", 0) == recovered
    assert _execute(engine, "next-hour", {"minutes": 60}, capability="world.advance")["status"] == "completed"
    assert _balances(engine, "c", owners) == (0, 8, 10)
    current = _mill(engine, "status", key="after-disable")["business"]
    assert current["active"] and current["operating_lifecycle"]["enabled"] is False


def test_paid_commission_cancellation_and_workshop_acquisition_receipts(generated_workshop):
    engine, payload, _ = generated_workshop
    actor = payload["characters"][0]["id"]

    def turn(key, parameters, minutes=0):
        return _completed(_execute(engine, key, parameters, campaign="shop", actor=actor), parameters["action"], minutes)

    def options(key):
        return turn(key, {"action": "options"})

    def commission(key, operation):
        choice, = [choice for row in options(key)["commissions"] for choice in row["actions"]
                   if choice["parameters"]["action"] == operation]
        return choice["parameters"]

    turn("place", commission("find-order-offer", "place_commission"))
    prepared = turn("prepare", commission("find-preparation", "prepare_commission"), 30)
    paid = commission_ledger(engine, payload)
    assert prepared["paid_gp"] > 0 and paid["parts"] == 2
    cancel = commission("find-cancellation", "cancel_commission")
    cancelled = turn("cancel", cancel)
    assert cancelled["status"] == "cancelled" and cancelled["paid_gp"] == prepared["paid_gp"]
    assert cancelled["cost_gp"] == 0 and commission_ledger(engine, payload) == paid
    replay = _execute(engine, "cancel", cancel, campaign="shop", actor=actor)
    assert replay["idempotent_replay"] is True and _completed(replay, "cancel_commission", 0) == cancelled

    offer, = options("find-acquisition")["acquisition_offers"]
    identity = {key: offer[key] for key in ("producer_id", "offer_id")}
    before_quote = engine.get_campaign("shop")
    quoted = turn("quote", {"action": "quote", **identity})["offer"]
    assert quoted["price"] == 25 and engine.get_campaign("shop") == before_quote
    before = commission_ledger(engine, payload)
    purchase = {"action": "purchase", **identity}
    acquired = turn("purchase", purchase)
    assert acquired["owner_id"] == actor and acquired["price"] == quoted["price"]
    after = commission_ledger(engine, payload)
    assert after == {**before, "customer": before["customer"] - 25, "supplier": before["supplier"] + 25}
    with engine._db() as db:
        owner = db.execute("SELECT owner_kind,owner_id FROM economy_producers WHERE campaign_id='shop' AND id=?",
                           (identity["producer_id"],)).fetchone()
        assert tuple(owner) == ("character", actor)
    engine = WorldEngine(engine.db_path)
    replay = _execute(engine, "purchase", purchase, campaign="shop", actor=actor)
    assert replay["idempotent_replay"] is True and _completed(replay, "purchase", 0) == acquired
    assert commission_ledger(engine, payload) == after
