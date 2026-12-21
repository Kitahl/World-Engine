"""Exercise the local Watch control and bridge switch on disposable saves."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

import standalone_player
from standalone_player import PlayerError, PlayerSession, _binding
from test_emergent_activity_interruptions import _chance_interrupt
from test_standalone_production import _choice, _ledger, _world
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.simulation import SimulationKernel


WAIT = "world.advance"
WILDERNESS = "player.wilderness.interact"
LOCAL_CHANGE = "Wild mint available · 2 → 5"


@pytest.fixture
def local_world(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)

    def open_player(engine, home):
        monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(home))
        monkeypatch.setattr(app, "engine", engine)
        monkeypatch.setattr(app, "PERSISTENT_DATA_DIR", home)
        slot_id = engine.get_active_save_slot()["slot_id"]
        player = PlayerSession()
        return player, player.resume(slot_id)

    return _world(tmp_path), open_player


def _proposal(state, choice):
    return dict(_binding(state), capability=choice["capability"], parameters=choice["parameters"])


def _approve(player, state, choice):
    proposal_id = player.stage_turn(_proposal(state, choice))["proposal_id"]
    return player.approve(proposal_id)


def _elapsed(before, after):
    return datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"])


def _turn_ledger(engine):
    with engine._db() as db:
        rows = db.execute(
            """SELECT actor_key,revision_before,revision_after,intents_json,result_json,status
               FROM we4_turn_records WHERE campaign_id='c' ORDER BY rowid"""
        ).fetchall()
    turns = []
    for row in rows:
        timing = []
        for step in json.loads(row["result_json"]).get("steps", []):
            action_time = dict(step.get("action_time") or {})
            # Each independent execution assigns its own activity ID.
            action_time.pop("activity_id", None)
            timing.append(action_time)
        turns.append((row["actor_key"], row["revision_before"], row["revision_after"],
                      json.loads(row["intents_json"]), row["status"], timing))
    return turns


def test_offline_watch_matches_local_wait_and_play_resumes(tmp_path, local_world):
    template, open_player = local_world
    for node, name, hidden in (("mint", "Wild mint", False), ("sage", "Hidden sage", True)):
        template.save_item_def("c", node, name)
        template.save_resource_node(
            "c", node, "farm", node, qty=2, qty_max=10, regen_per_day=72,
            metadata={"wilderness_observable": True, "hidden": hidden},
        )
        template.save_simulation_rule(
            "c", node + "-growth", "stock", cadence="hour", target="resource_nodes.qty",
            params={"item_id": node},
        )
    economy = EconomyKernel(template)
    with template._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 40)
        economy._set_balance_db(db, "c", "location", "farm", "gp", 55)

    snapshots = {}
    template_ledger = _ledger(template)
    for arm in ("wait", "watch"):
        home = tmp_path / arm
        home.mkdir()
        db_path = home / "world.sqlite3"
        with template._db() as source, closing(sqlite3.connect(db_path)) as target:
            source.backup(target)
        engine = WorldEngine(db_path)
        player, initial = open_player(engine, home)
        discovery = _approve(player, initial, _choice(initial, WILDERNESS, action="observe"))
        assert (discovery["status"], discovery["minutes"]) == ("completed", 0)
        before = player.get_state()
        before_ledger = _ledger(engine)
        assert LOCAL_CHANGE not in before["scene"]
        assert any("Wild mint" in option["label"] for option in before["options"])

        if arm == "watch":
            assert player.set_chatgpt_enabled(False) is False
            assert player.get_state() == before
            assert _ledger(engine) == before_ledger
            assert len(_turn_ledger(engine)) == 1
            with pytest.raises(PlayerError, match="(?i)ChatGPT.*(?:off|disabled)"):
                PlayerSession(bridge=True).get_state()
            tick = player.watch_step(before)
            assert tick["minutes"] == 60
            assert LOCAL_CHANGE in tick["summary"] and "Hidden sage" not in tick["summary"]
            assert not tick["stop_reason"]
            after = tick["state"]
            assert player.get_state() == after
            assert player.pending() == []
        else:
            receipt = _approve(player, before, _choice(before, WAIT, minutes=60))
            assert (receipt["status"], receipt["minutes"]) == ("completed", 60)
            after = player.get_state()

        assert _elapsed(before, after) == timedelta(hours=1)
        for field in ("save_slot_id", "actor_id", "location_id", "inventory"):
            assert after[field] == before[field]
        assert tuple(SimulationKernel(engine).get_resource_node("c", node)["qty"]
                     for node in ("mint", "sage")) == (5, 5)
        assert after["scene"].split("\nSince you last looked here\n")[1].splitlines() == [LOCAL_CHANGE]
        assert "Hidden sage" not in str(after)
        ledger = _ledger(engine)
        for owner in ("player", "merchant"):
            assert ledger[owner] == before_ledger[owner] == template_ledger[owner]
        turns = _turn_ledger(engine)
        assert len(turns) == 2
        intent, = turns[-1][3]
        assert (intent["capability"], intent["parameters"]["minutes"], turns[-1][4]) == (WAIT, 60, "completed")
        snapshots[arm] = ledger, turns, after["scene"]

    assert snapshots["watch"] == snapshots["wait"]
    assert _ledger(template) == template_ledger

    # Leaving Watch means no further tick. Reopen the same slot and choose a local action.
    reopened_engine = WorldEngine(db_path)
    reopened, resumed = open_player(reopened_engine, home)
    assert resumed["save_slot_id"] == after["save_slot_id"]
    assert resumed["world_time"] == after["world_time"]
    assert resumed["scene"] == after["scene"]
    assert reopened.chatgpt_enabled() is False
    assert _turn_ledger(reopened_engine) == turns
    receipt = _approve(reopened, resumed, reopened.suggest("wait 1 minute")[0])
    assert (receipt["status"], receipt["minutes"]) == ("completed", 1)
    assert _elapsed(resumed, reopened.get_state()) == timedelta(minutes=1)


def test_bridge_switch_blocks_all_three_tools_and_preserves_pending_choice(tmp_path, local_world):
    engine, open_player = local_world
    player, initial = open_player(engine, tmp_path / "player")
    bridge = PlayerSession(bridge=True)
    assert player.chatgpt_enabled() is True
    assert bridge.get_state() == initial
    proposal = _proposal(initial, _choice(initial, WAIT, minutes=60))
    pending = bridge.stage_turn(proposal)
    proposal_id = pending["proposal_id"]
    before = _ledger(engine)

    with pytest.raises(PlayerError, match="(?i)pending"):
        player.set_chatgpt_enabled(False)
    assert player.chatgpt_enabled() is True
    assert bridge.get_receipt(proposal_id)["status"] == "pending"
    assert player.pending() == [pending]
    assert _ledger(engine) == before
    declined = player.reject(proposal_id)

    assert player.set_chatgpt_enabled(False) is False
    reopened, state = open_player(engine, tmp_path / "player")
    assert reopened.chatgpt_enabled() is False
    proposal = _proposal(state, _choice(state, WAIT, minutes=60))
    for operation in (lambda: bridge.get_state(WAIT), lambda: bridge.stage_turn(proposal),
                      lambda: bridge.get_receipt(proposal_id)):
        with pytest.raises(PlayerError, match="(?i)ChatGPT.*(?:off|disabled)"):
            operation()
    assert reopened.get_receipt(proposal_id) == declined
    assert reopened.pending() == []
    assert _ledger(engine) == before

    assert reopened.set_chatgpt_enabled(True) is True
    assert bridge.get_state() == state
    assert bridge.get_receipt(proposal_id) == declined
    assert bridge.stage_turn(proposal)["status"] == "pending"


def test_watch_rejects_pending_proposals_stale_binding_and_combat(tmp_path, local_world):
    engine, open_player = local_world
    player, initial = open_player(engine, tmp_path / "player")
    player.set_chatgpt_enabled(False)
    proposal = player.stage_turn(_proposal(initial, _choice(initial, WAIT, minutes=60)))
    before = _ledger(engine)
    with pytest.raises(PlayerError, match="(?i)pending"):
        player.watch_step(initial)
    assert player.pending() == [proposal]
    assert _ledger(engine) == before
    player.reject(proposal["proposal_id"])

    receipt = _approve(player, initial, player.suggest("wait 1 minute")[0])
    assert receipt["status"] == "completed"
    fresh = player.get_state()
    before = _ledger(engine)
    with pytest.raises(PlayerError, match="(?i)changed|stale|refresh"):
        player.watch_step(initial)
    assert player.get_state() == fresh
    assert _ledger(engine) == before

    engine.start_combat("c", "fight", "farm", [
        {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "thief"},
    ])
    in_combat = player.resume(fresh["save_slot_id"])
    assert "Combat is in progress." in in_combat["scene"]
    before = _ledger(engine)
    with pytest.raises(PlayerError, match="(?i)combat"):
        player.watch_step(in_combat)
    assert _ledger(engine) == before


@pytest.mark.parametrize(("minutes", "status"), [(0, "cancelled"), (30, "completed")])
def test_watch_holds_on_interruption_until_player_decides(tmp_path, local_world, minutes, status):
    engine, open_player = local_world
    engine.advance_world("c", 30)
    _chance_interrupt(engine, region="farm")
    player, before = open_player(engine, tmp_path / "player")
    player.set_chatgpt_enabled(False)

    tick = player.watch_step(before)
    interrupted = tick["state"]
    assert tick["minutes"] == 30
    assert "interrupt" in tick["stop_reason"].lower()
    assert _elapsed(before, interrupted) == timedelta(minutes=30)
    with engine._db() as db:
        activity_id, activity_status, remaining = db.execute(
            """SELECT id,status,remaining_minutes FROM player_activities
               WHERE campaign_id='c' AND actor_id='hero'"""
        ).fetchone()
    assert (activity_status, remaining) == ("interrupted", 30)
    assert {opt["parameters"]["minutes"] for opt in interrupted["options"]
            if opt["capability"] == WAIT and opt["parameters"].get("activity_id") == activity_id} == {0, 30}
    assert not any(opt["capability"] == WAIT and opt["parameters"]["minutes"] == 60
                   for opt in interrupted["options"])
    ledger = _turn_ledger(engine)
    with pytest.raises(PlayerError, match="(?i)activity"):
        player.watch_step(interrupted)
    assert player.get_state() == interrupted
    assert _turn_ledger(engine) == ledger

    choice = _choice(interrupted, WAIT, minutes=minutes, activity_id=activity_id)
    receipt = _approve(player, interrupted, choice)
    assert (receipt["status"], receipt["minutes"]) == ("completed", minutes)
    assert _elapsed(interrupted, player.get_state()) == timedelta(minutes=minutes)
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM player_activities WHERE campaign_id='c' AND id=?", (activity_id,)
        ).fetchone()[0] == status
