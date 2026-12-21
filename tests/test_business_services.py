"""Exercise an owned inn through real player management and guest rental."""

from datetime import datetime, timedelta

from test_player_business_controls import START, _turn, _world
from world_engine import WorldEngine
from world_engine.business_services import PLAYER_LODGING_PAYMENT
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel
from world_engine.world_systems import WorldSystemsKernel


INN = "hero-inn"
EXISTING_STAY = {"actor_id": "booked", "ends_at": (START + timedelta(hours=3)).isoformat()}


def _inn(engine, service_id=INN, *, with_ownership=True):
    WorldSystemsKernel(engine).save_service(
        "c", service_id, "town", "lodging", "Waterside Inn", operator_id="hero",
        state={"visibility": "public", "active": True, "lodging": {
            "price": 2, "currency_key": "gp", "capacity": 2, "duration_minutes": 60,
            "credit_owner": {"kind": "character", "id": "hero"}, "reservations": [EXISTING_STAY],
        }},
    )
    if with_ownership:
        engine.save_ownership("c", "town_service", service_id, "character", "hero")


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _interact(engine, actor, key, **parameters):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id=actor, mode="execute",
        intents=[{"capability": "player.interact", "parameters": parameters}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    )


def _terms(engine, actor, key, *, service_id=INN, open=True, price=4):
    return _turn(engine, actor, {"action": "set_service_terms", "service_id": service_id,
                                 "price": price, "open": open}, key)


def _ledger(engine):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        balances = tuple(economy._balance_db(db, "c", "character", actor, "gp") for actor in ("hero", "member"))
        revenue = [tuple(row) for row in db.execute(
            """SELECT buyer_id,seller_id,qty,unit_price,total FROM economy_transactions
                WHERE campaign_id='c' AND kind=? ORDER BY id""", (PLAYER_LODGING_PAYMENT,),
        )]
        state = engine._loads(db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id=?", (INN,),
        ).fetchone()[0])
    return balances, revenue, state["lodging"]["reservations"]


def _denied(packet):
    assert packet["status"] == "failed", packet
    assert packet["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def test_owned_inn_sets_terms_and_earns_real_customer_payment_once(tmp_path):
    path = tmp_path / "inn.sqlite3"
    engine, slot = _world(path)
    _inn(engine)
    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "member", "gp", 9)
    before = _ledger(engine)
    assert before == ((7, 9), [], [EXISTING_STAY])
    initial = _result(_turn(engine, "hero", {"action": "options"}, "initial-owner-options"))["services"]
    assert [(service["service_id"], service["price"], service["available_beds"]) for service in initial] == [(INN, 2, 1)]
    assert initial[0]["actions"][0]["parameters"]["open"] is False
    closed = _result(_terms(engine, "hero", "close", open=False))
    assert closed["service"]["open"] is False
    assert _ledger(engine) == before
    slots = SaveSlotKernel(engine)
    slots.bind_character(slot, "member")
    _denied(_interact(engine, "member", "while-closed", action="rent_lodging", service_id=INN))
    _denied(_terms(engine, "member", "nonowner"))
    slots.bind_character(slot, "hero")
    opened = _result(_terms(engine, "hero", "open"))
    assert opened["service"]["price"] == 4
    _denied(_interact(engine, "hero", "self-rent", action="rent_lodging", service_id=INN))
    assert _ledger(engine) == before

    slots.bind_character(slot, "member")
    offers = _result(_interact(engine, "member", "guest-options", action="options"))["services"]
    assert [(offer["id"], offer["price"], offer["available_beds"]) for offer in offers] == [(INN, 4, 1)]
    scene = engine.get_world_context("c", "town", viewer_kind="character", viewer_id="member")["player_scene"]
    visible = next(row for row in scene["services"] if row["id"] == INN)
    assert visible["lodging"]["price"] == 4
    rented = _interact(engine, "member", "rent", action="rent_lodging", service_id=INN)
    booking = _result(rented)
    assert (booking["duration_minutes"], booking["occupancy"], booking["price"]) == (60, 2, 4)
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) == START + timedelta(minutes=60)
    assert booking["ends_at"] == engine.get_campaign("c")["world_time"]
    after = _ledger(engine)
    assert after == ((11, 5), [("member", "hero", 1, 4, 4)], [
        EXISTING_STAY, {"actor_id": "member", "ends_at": booking["ends_at"]},
    ])

    engine = WorldEngine(path)
    replay = _interact(engine, "member", "rent", action="rent_lodging", service_id=INN)
    assert replay["idempotent_replay"] is True
    assert _result(replay) == booking
    assert _ledger(engine) == after
    SaveSlotKernel(engine).bind_character(slot, "hero")
    business = _result(_turn(engine, "hero", {"action": "options"}, "owner-feedback"))["services"][0]
    assert (business["rental_count"], business["rental_revenue"], business["available_beds"]) == (1, 4, 1)
    previous = _terms(engine, "hero", "open")
    assert previous["idempotent_replay"] is True
    assert _result(previous) == opened
    assert _ledger(engine) == after


def test_service_credit_requires_matching_ownership_and_local_operator(tmp_path):
    engine, slot = _world(tmp_path / "unavailable-inn.sqlite3")
    _inn(engine, with_ownership=False)
    _denied(_terms(engine, "hero", "unowned"))
    SaveSlotKernel(engine).bind_character(slot, "member")
    _denied(_interact(engine, "member", "unowned-credit", action="rent_lodging", service_id=INN))
    engine.save_ownership("c", "town_service", INN, "character", "hero")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="remote")
    _denied(_interact(engine, "member", "absent-credit", action="rent_lodging", service_id=INN))
    assert _ledger(engine) == ((7, 0), [], [EXISTING_STAY])


def test_player_interactions_hide_wilderness_creatures(tmp_path):
    engine, _ = _world(tmp_path / "wildlife.sqlite3")
    engine.upsert_npc("c", "deer", "Deer", location="town", stats={"wilderness_creature": True})
    engine.upsert_npc("c", "keeper", "Keeper", location="town")
    options = _result(_interact(engine, "hero", "people", action="options"))
    assert [row["id"] for row in options["npcs"]] == ["keeper"]
    _denied(_interact(engine, "hero", "gift-deer", action="gift", npc_id="deer", item_id="grain", qty=1))
