"""Withdrawn consent, contested stock and a supplier changing hands mid-order."""

from datetime import datetime, timedelta

import pytest

from test_starter_workshop_loop import BUSINESS, generated_workshop as workshop_fixture
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel


generated_workshop = workshop_fixture


def _offer(turn, key, action):
    rows = turn(key, BUSINESS, action="options")["commissions"]
    (choice,) = [
        choice
        for row in rows
        for choice in row["actions"]
        if choice["parameters"]["action"] == action
    ]
    assert choice["capability"] == BUSINESS
    return choice["parameters"]


def _site(payload):
    (market,) = [m for m in payload["economy_markets"] if "commission" in m["state"]]
    terms = market["state"]["commission"]
    return market, terms, payload["characters"][0]["id"]


def _ledger(engine, payload):
    market, terms, actor = _site(payload)
    source = market["location_id"]
    destination = terms["destination_id"]
    recipes = {r["id"]: r for r in payload["recipes"]}
    first, second = [recipes[key] for key in terms["recipe_ids"]]
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return {
            "time": datetime.fromisoformat(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id='shop'"
                ).fetchone()[0]
            ),
            "customer": economy._balance_db(db, "shop", "character", actor, "gp"),
            "worker": economy._balance_db(db, "shop", "npc", terms["worker_id"], "gp"),
            "supplier": economy._balance_db(db, "shop", "location", source, "gp"),
            "materials": {
                item: economy._inventory_qty_db(db, "shop", "location", source, item)
                for item in first["inputs"]
            },
            "parts": economy._inventory_qty_db(
                db, "shop", "location", source, first["output_item_id"]
            ),
            "tools": [
                economy._inventory_qty_db(
                    db, "shop", "location", place, second["output_item_id"]
                )
                for place in (source, destination)
            ],
            "freight": db.execute(
                "SELECT count(*) FROM economy_shipments WHERE campaign_id='shop'"
            ).fetchone()[0],
        }


def _blocked(engine, payload, key, parameters, *, actor=None):
    before = _ledger(engine, payload)
    result = engine.resolve_turn(
        "shop",
        actor_kind="character",
        actor_id=actor or payload["characters"][0]["id"],
        mode="execute",
        enforce_pbem=True,
        idempotency_key=key,
        intents=[{"capability": BUSINESS, "parameters": parameters}],
    )
    assert result["status"] != "completed", result
    assert _ledger(engine, payload) == before


def _consent(engine, worker, willing):
    with engine._write_db() as db:
        stats = engine._loads(
            db.execute(
                "SELECT stats_json FROM npcs WHERE campaign_id='shop' AND id=?",
                (worker,),
            ).fetchone()[0]
        )
        stats["commission_worker"] = willing
        db.execute(
            "UPDATE npcs SET stats_json=? WHERE campaign_id='shop' AND id=?",
            (engine._dumps(stats), worker),
        )


def test_worker_withdrawal_cancel_reorder_and_keep_earned_wages(generated_workshop):
    engine, payload, turn = generated_workshop
    market, terms, actor = _site(payload)
    opening = _ledger(engine, payload)
    assert opening["tools"] == [0, 0] and opening["parts"] == 0
    turn("place", BUSINESS, **_offer(turn, "browse", "place_commission"))
    stale = _offer(turn, "placed", "prepare_commission")
    assert _ledger(engine, payload) == opening

    cancel = _offer(turn, "our-order", "cancel_commission")
    engine.upsert_character("shop", "other", "Visitor", location=market["location_id"])
    slot = engine.get_active_save_slot()["slot_id"]
    engine.bind_save_slot_character(slot, "other")
    _blocked(engine, payload, "foreign-cancel", cancel, actor="other")
    engine.bind_save_slot_character(slot, actor)

    _consent(engine, terms["worker_id"], False)
    _blocked(engine, payload, "no-consent", stale)
    turn("cancel", BUSINESS, **_offer(turn, "withdrawn", "cancel_commission"))
    assert _ledger(engine, payload) == opening

    _consent(engine, terms["worker_id"], True)
    turn("reorder", BUSINESS, **_offer(turn, "fresh", "place_commission"))
    fresh = _offer(turn, "placed-again", "prepare_commission")
    assert stale != fresh
    _blocked(engine, payload, "cancelled-order", stale)
    turn("prepare", BUSINESS, **fresh)
    paid = _ledger(engine, payload)
    assert paid["parts"] == 2 and paid["tools"] == [0, 0]
    assert paid["time"] == opening["time"] + timedelta(minutes=30)
    assert paid["worker"] == opening["worker"] + terms["wage_gp"]
    assert paid["customer"] == opening["customer"] - terms["wage_gp"]
    _blocked(engine, payload, "repeat-stage", fresh)
    finish = _offer(turn, "ready-to-finish", "finish_commission")
    turn(
        "cancel-after-work",
        BUSINESS,
        **_offer(turn, "partly-made", "cancel_commission"),
    )
    assert _ledger(engine, payload) == paid
    _blocked(engine, payload, "finish-cancelled", finish)


def test_competing_owner_stock_and_dispatch_after_supplier_change(generated_workshop):
    engine, payload, turn = generated_workshop
    market, terms, _ = _site(payload)
    turn("place", BUSINESS, **_offer(turn, "browse", "place_commission"))
    prepare = _offer(turn, "placed", "prepare_commission")
    economy = EconomyKernel(engine)
    source = market["location_id"]
    competitor = terms["destination_id"]
    material, qty = next(iter(_ledger(engine, payload)["materials"].items()))
    assert qty >= 2

    def transfer(origin, destination):
        with engine._write_db() as db:
            economy._adjust_inventory_db(db, "shop", "location", origin, material, -qty)
            economy._adjust_inventory_db(
                db, "shop", "location", destination, material, qty
            )

    transfer(source, competitor)
    _blocked(engine, payload, "inputs-gone", prepare)
    transfer(competitor, source)
    turn("prepare", BUSINESS, **_offer(turn, "restocked", "prepare_commission"))
    turn("finish", BUSINESS, **_offer(turn, "prepared", "finish_commission"))
    dispatch = _offer(turn, "finished", "dispatch_commission")
    assert _ledger(engine, payload)["tools"] == [2, 0]
    with engine._write_db() as db:
        db.execute(
            "UPDATE economy_markets SET owner_id=? WHERE campaign_id='shop' AND id=?",
            (competitor, market["id"]),
        )
    _blocked(engine, payload, "wrong-owner", dispatch)


def test_requote_funding_lapse_and_reopened_road(generated_workshop):
    engine, payload, turn = generated_workshop
    market, terms, actor = _site(payload)
    source, destination = market["location_id"], terms["destination_id"]
    stale = _offer(turn, "original-price", "place_commission")

    # A cheaper valid offer still requires separate approval.
    with engine._write_db() as db:
        state = engine._loads(
            db.execute(
                "SELECT state_json FROM economy_markets WHERE campaign_id='shop' AND id=?",
                (market["id"],),
            ).fetchone()[0]
        )
        state["commission"]["fee_gp"] -= 1
        db.execute(
            "UPDATE economy_markets SET state_json=? WHERE campaign_id='shop' AND id=?",
            (engine._dumps(state), market["id"]),
        )
    _blocked(engine, payload, "price-changed", stale)
    fresh = _offer(turn, "new-price", "place_commission")
    assert fresh["offer_id"] != stale["offer_id"]
    placed = turn("accept-price", BUSINESS, **fresh)
    assert placed["fee_gp"] == terms["fee_gp"] - 1

    prepare = _offer(turn, "funded", "prepare_commission")
    available = _ledger(engine, payload)["supplier"]
    assert available >= terms["wage_gp"]

    def transfer_funds(origin, target):
        with engine._write_db() as db:
            EconomyKernel(engine)._transfer_balance_db(
                db, "shop", "location", origin, "location", target, "gp", available
            )

    transfer_funds(source, destination)
    _blocked(engine, payload, "unfunded", prepare)
    transfer_funds(destination, source)
    turn("make-parts", BUSINESS, **_offer(turn, "refunded", "prepare_commission"))
    turn("make-tools", BUSINESS, **_offer(turn, "parts-made", "finish_commission"))
    dispatch = _offer(turn, "tools-made", "dispatch_commission")
    finished = _ledger(engine, payload)
    assert finished["tools"] == [2, 0]

    link = "campaign_id='shop' AND from_id=? AND to_id=?"
    with engine._write_db() as db:
        original = db.execute(
            "SELECT metadata_json FROM location_links WHERE " + link,
            (source, destination),
        ).fetchone()[0]
        closed = dict(engine._loads(original), travel_closed=True)
        db.execute(
            "UPDATE location_links SET metadata_json=? WHERE " + link,
            (engine._dumps(closed), source, destination),
        )
    _blocked(engine, payload, "closed-road", dispatch)

    reopened = WorldEngine(engine.db_path)

    def public(key, capability, **parameters):
        result = reopened.resolve_turn(
            "shop",
            actor_kind="character",
            actor_id=actor,
            mode="execute",
            enforce_pbem=True,
            idempotency_key=key,
            intents=[{"capability": capability, "parameters": parameters}],
        )
        assert result["status"] == "completed", result
        return result["steps"][0]["result"]

    (waiting,) = public("still-closed", BUSINESS, action="options")["commissions"]
    assert [a["parameters"]["action"] for a in waiting["actions"]] == [
        "cancel_commission"
    ]
    with reopened._write_db() as db:
        db.execute(
            "UPDATE location_links SET metadata_json=? WHERE " + link,
            (original, source, destination),
        )
    ready = _offer(public, "road-restored", "dispatch_commission")
    assert ready == dispatch
    sent = public("send", BUSINESS, **ready)
    assert sent["status"] == "in_transit" and sent["cost_gp"] == 0
    assert public("send", BUSINESS, **ready) == sent
    assert _ledger(reopened, payload) == dict(
        finished, tools=[0, 0], freight=finished["freight"] + 1
    )


@pytest.mark.parametrize("participant", ["customer", "worker"])
def test_combat_during_supervision_aborts_shift_then_allows_retry(
    generated_workshop, monkeypatch, participant
):
    """Inject a combat at the clock boundary inside the normal business write."""
    from world_engine.simulation import SimulationKernel

    engine, payload, turn = generated_workshop
    market, terms, actor = _site(payload)
    turn("order", BUSINESS, **_offer(turn, "start", "place_commission"))
    prepare = _offer(turn, "placed", "prepare_commission")
    opening = _ledger(engine, payload)
    original = SimulationKernel.advance_db
    interruptions = []

    def interrupt(kernel, db, cid, minutes, **kwargs):
        result = original(kernel, db, cid, minutes, **kwargs)
        if kwargs.get("reason") == "Supervised workshop commission":
            interruptions.append(minutes)
            other = next(n["id"] for n in payload["npcs"] if n["id"] != terms["worker_id"])
            participants = [
                {"kind": "character", "id": actor} if participant == "customer"
                else {"kind": "npc", "id": terms["worker_id"]},
                {"kind": "npc", "id": other},
            ]
            db.execute(
                """INSERT INTO combats (campaign_id, id, location, participants_json,
                       initiative_json, created_at, updated_at)
                   VALUES (?, 'interruption', ?, ?, '[]', ?, ?)""",
                (cid, market["location_id"], engine._dumps(participants),
                 engine._now(), engine._now()),
            )
        return result

    with monkeypatch.context() as patch:
        patch.setattr(SimulationKernel, "advance_db", interrupt)
        _blocked(engine, payload, "interrupted", prepare)
    assert interruptions == [30]
    with engine._db() as db:
        assert not db.execute(
            "SELECT 1 FROM combats WHERE campaign_id='shop' AND id='interruption'"
        ).fetchone()
    assert _offer(turn, "refresh", "prepare_commission") == prepare
    result = turn("retry", BUSINESS, **prepare)
    assert result["status"] == "prepared"
    assert turn("retry", BUSINESS, **prepare) == result
    after = _ledger(engine, payload)
    assert after["time"] == opening["time"] + timedelta(minutes=30)
    assert after["worker"] == opening["worker"] + terms["wage_gp"]
    assert after["customer"] == opening["customer"] - terms["wage_gp"]
    assert after["supplier"] == opening["supplier"]
    assert after["parts"] == 2


def test_two_public_requests_compete_for_one_preparation(generated_workshop):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    engine, payload, turn = generated_workshop
    market, terms, actor = _site(payload)
    turn("order", BUSINESS, **_offer(turn, "start", "place_commission"))
    prepare = _offer(turn, "placed", "prepare_commission")
    recipe = next(r for r in payload["recipes"] if r["id"] == terms["recipe_ids"][0])
    for item, qty in recipe["inputs"].items():
        engine.set_inventory_item("shop", "location", market["location_id"], item, qty)
    before = _ledger(engine, payload)
    start = Barrier(2, timeout=20)

    def submit(client, key):
        return client.resolve_turn(
            "shop", actor_kind="character", actor_id=actor, mode="execute",
            enforce_pbem=True, idempotency_key=key,
            intents=[{"capability": BUSINESS, "parameters": prepare}],
        )

    def attempt(client, key):
        start.wait()
        return key, submit(client, key)

    clients = [engine, WorldEngine(engine.db_path)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(attempt, clients, ["competing-1", "competing-2"]))
    (winner,) = [(k, t) for k, t in attempts if t["status"] == "completed"]
    assert sum(t["status"] != "completed" for _, t in attempts) == 1
    after = _ledger(engine, payload)
    assert after["time"] == before["time"] + timedelta(minutes=30)
    assert after["worker"] == before["worker"] + terms["wage_gp"]
    assert after["customer"] == before["customer"] - terms["wage_gp"]
    assert after["supplier"] == before["supplier"]
    assert after["parts"] == 2 and not any(after["materials"].values())
    replay = submit(clients[1], winner[0])
    assert replay["idempotent_replay"]
    assert replay["steps"][0]["result"] == winner[1]["steps"][0]["result"]
    assert _ledger(engine, payload) == after
