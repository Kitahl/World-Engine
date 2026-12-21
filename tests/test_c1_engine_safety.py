"""Shared public turn admission, durable replay and read-only projections."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from multiprocessing import get_context
from threading import Barrier

import pytest

from test_player_wilderness import _engine, _inventory, _node_qty, _turn
from test_registered_time_recovery import (
    _crash_before_registered_time, _qty, _request, engine,
)
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.action_proposals import propose_actions
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.turn_router import TurnRouter, _shared_turn_lock


def _read_state(value):
    with value._db() as db:
        return value.get_campaign("c"), value.rng.getstate(), {
            table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} WHERE campaign_id='c'")]
            for table in ("sim_config", "inventories", "owner_balances", "characters", "resource_nodes")
        }


def _public(value, mode, key, intents=(), **kwargs):
    return value.resolve_turn(
        "c", mode=mode, actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key=key, intents=intents, **kwargs,
    )


def _wait_turn(value):
    return _public(value, "execute", "shared-clock", [
        {"capability": "world.advance", "parameters": {"minutes": 3}}
    ])


def _clock_worker(path, channel):
    # Construct the child engine first, so startup locking cannot pass this
    # test in the absence of the turn lock.
    with channel:
        value = WorldEngine(path)
        channel.send("ready")
        assert channel.poll(60) and channel.recv() == "start"
        channel.send("attempting")
        result = _wait_turn(value)
        channel.send((result["idempotent_replay"], result["turn_id"]))


def test_process_clock_guard_is_reentrant_and_scoped_to_one_file(engine, tmp_path):
    other = _engine(tmp_path)
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=_clock_worker, args=(engine.db_path, child))
    worker.start()
    child.close()
    try:
        with parent:
            assert parent.poll(60) and parent.recv() == "ready"
            before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
            with _shared_turn_lock(engine):
                parent.send("start")
                assert parent.poll(30) and parent.recv() == "attempting"
                with ThreadPoolExecutor(1) as pool:
                    other_turn = pool.submit(_wait_turn, other).result(timeout=45)
                assert other_turn["status"] == "completed"
                assert not parent.poll(0.2)
                winner = _wait_turn(engine)
                assert winner["status"] == "completed" and not winner["idempotent_replay"]
            assert parent.poll(60) and parent.recv() == (True, winner["turn_id"])
        worker.join(timeout=30)
        assert worker.exitcode == 0
        after = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
        assert after - before == timedelta(minutes=3)
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=10)
        worker.close()


def test_read_modes_leave_interrupted_craft_pending_until_execution(engine):
    request = _request(engine)
    _crash_before_registered_time(engine, request)
    before = _read_state(engine)
    for mode in ("plan", "context_only"):
        assert _public(engine, mode, mode)["status"] == "planned"
        assert _read_state(engine) == before
    recovered = engine.resolve_turn("c", **request)
    assert recovered["recovery"]["time_charge"] == "applied_once"
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0, 1)
    assert recovered["action_time"]["entries"][0]["applied_minutes"] == 120
    after = _read_state(engine)
    assert engine.resolve_turn("c", **request)["steps"] == recovered["steps"]
    assert _read_state(engine) == after


@pytest.mark.parametrize("mode", ["context_only", "plan", "execute"])
def test_receipt_is_private_after_character_switch(engine, mode):
    intents = [{"capability": "player.crafting.interact", "parameters": {"action": "options"}}]
    original = _public(engine, mode, "private", intents)
    engine.upsert_character("c", "other", "Other", location="camp")
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="other")
    before = _read_state(engine)
    with pytest.raises(ActionContractError) as exc:
        _public(engine, mode, "private", intents)
    assert exc.value.code == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"
    if mode == "execute":
        denied = _public(engine, mode, "new", intents)
        assert denied["steps"][0]["error"]["code"] == exc.value.code
        assert not denied["context_packet"].get("context")
    else:
        with pytest.raises(ActionContractError):
            _public(engine, mode, "new", intents)
    assert _read_state(engine) == before
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    replay = _public(engine, mode, "private", intents)
    assert replay["idempotent_replay"] and replay["steps"] == original["steps"]


def test_archived_slot_is_not_a_legacy_campaign(engine):
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    engine.set_save_slot_archived(slot["slot_id"])
    before = _read_state(engine)
    with pytest.raises(ActionContractError):
        propose_actions(engine, "c", "hero", "craft bread")
    denied = engine.resolve_turn("c", **_request(engine))
    assert denied["steps"][0]["error"]["code"] == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"
    assert _read_state(engine) == before


def test_duplicate_after_initial_lookup_cannot_replace_committed_turn(engine, monkeypatch):
    # Freeze a precise two-connection interleaving. The first reader misses,
    # another connection commits, then the first tries to claim that same key.
    other = WorldEngine(engine.db_path)
    original = TurnRouter._turn_record
    winner = {}
    intents = [{"capability": "world.advance", "parameters": {"minutes": 3}}]
    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])

    def race(router, campaign_id, turn_id):
        record = original(router, campaign_id, turn_id)
        if router.e is engine and not winner:
            assert record is None
            winner.update(_public(other, "execute", "same", intents))
        return record

    monkeypatch.setattr(TurnRouter, "_turn_record", race)
    result = _public(engine, "execute", "same", intents)
    assert winner["status"] == "completed"
    assert result["idempotent_replay"] and result["steps"] == winner["steps"]
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - before == timedelta(minutes=3)
    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        _public(engine, "execute", "same", [{**intents[0], "parameters": {"minutes": 5}}])


def test_every_registered_entry_reaches_read_only_planning(tmp_path):
    value = _engine(tmp_path)
    value.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    before = _read_state(value)
    response = _public(value, "plan", "entries", raw_player_text="What can I do here?")
    offers = response["action_proposals"]["discovery_actions"]
    assert {entry["capability"] for entry in offers} == {p.capability_id for p in PUBLIC_ACTION_REGISTRY}
    for i in range(0, len(offers), 4):
        intents = [{k: entry[k] for k in ("capability", "parameters")} for entry in offers[i:i+4]]
        plan = _public(value, "plan", f"read-{i}", intents)
        assert not plan["action_boundary"]["rejections"]
        assert plan["action_time"]["aggregate_planned_minutes"] == 0
    assert _read_state(value) == before


def test_lone_patch_has_one_winner_and_stable_failure_after_reopen(tmp_path):
    value = _engine(tmp_path)
    other = WorldEngine(value.db_path)
    proposal = _public(value, "plan", "ask", raw_player_text="What can I forage in the wilderness?")
    offer = next(x for x in proposal["action_proposals"]["candidates"]
                 if x["capability"] == "player.wilderness.interact")
    options = _turn(value, offer["parameters"], "options")["steps"][0]["result"]
    target, = options["targets"]
    observed = _turn(value, {"action": "observe"}, "observe")["steps"][0]["result"]
    discovery, = observed["discoveries"]
    assert discovery["target_id"] == target["target_id"]
    action = {"action": "forage", "discovery_id": discovery["discovery_id"], "qty": discovery["available_qty"]}
    before = _read_state(value)
    assert _turn(value, action, "cancel", mode="plan")["status"] == "planned"
    assert _read_state(value) == before  # no approval
    start = Barrier(2)

    def attempt(connection, key):
        start.wait(timeout=15)
        return _turn(connection, action, key)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, (value, other), ("a", "b")))
    assert sorted(r["status"] for r in results) == ["completed", "failed"]
    winner, = [r for r in results if r["status"] == "completed"]
    loser, = [r for r in results if r["status"] == "failed"]
    assert winner["action_time"]["aggregate_applied_minutes"] == 60
    assert loser["steps"][0]["error"]["code"] == "WILDERNESS_STOCK_UNAVAILABLE"
    assert loser["action_time"]["aggregate_applied_minutes"] == 0
    assert (_node_qty(value), _inventory(value)) == (0, 3)
    reopened = WorldEngine(value.db_path)
    after = _read_state(reopened)
    for key, result in zip(("a", "b"), results):
        replay = _turn(reopened, action, key)
        assert replay["idempotent_replay"] and replay["steps"] == result["steps"]
    assert _turn(reopened, offer["parameters"], "refresh")["steps"][0]["result"]["targets"] == []
    assert _read_state(reopened) == after
