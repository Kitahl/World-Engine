"""Qualify passive local ecology through an approved standalone wait."""

from datetime import datetime, timedelta

import pytest

import standalone_player
from standalone_player import PlayerError, PlayerSession, _binding
from test_standalone_production import _choice, _world
from world_engine import WorldEngine
from world_engine.simulation import SimulationKernel


WAIT = "world.advance"
WILDERNESS = "player.wilderness.interact"


def test_wait_reveals_only_discovered_local_regrowth(tmp_path, monkeypatch):
    db_path = tmp_path / "crop.sqlite3"
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WORLD_ENGINE_DB", str(db_path))
    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))

    import app

    engine = _world(tmp_path)
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(app, "PERSISTENT_DATA_DIR", tmp_path)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)

    engine.upsert_location("c", "remote", "Remote", tags=["outdoors"])
    engine.upsert_character("c", "guest", "Guest", location="farm")
    for node, location, name, hidden in (
        ("local-herbs", "farm", "Wild mint", False),
        ("hidden-herbs", "farm", "Hidden sage", True),
        ("remote-herbs", "remote", "Remote thyme", False),
    ):
        engine.save_item_def("c", node, name)
        engine.save_resource_node(
            "c", node, location, node, qty=2, qty_max=10, regen_per_day=3,
            metadata={"wilderness_observable": True, "hidden": hidden},
        )
        engine.save_simulation_rule(
            "c", node + "-growth", "stock", cadence="day", target="resource_nodes.qty",
            params={"item_id": node},
        )

    player = PlayerSession()
    slot_id = engine.get_active_save_slot()["slot_id"]
    initial = player.resume(slot_id)

    def stage(state, choice):
        return player.stage_turn(dict(_binding(state), capability=choice["capability"],
                                      parameters=choice["parameters"]))["proposal_id"]

    def world_snapshot():
        with engine._db() as db:
            return tuple(db.iterdump())

    def inbox_snapshot():
        with player._connection() as db:
            return tuple(db.iterdump())

    observe = stage(initial, _choice(initial, WILDERNESS, action="observe"))
    discovery = player.approve(observe)
    assert (discovery["status"], discovery["minutes"]) == ("completed", 0), discovery
    before = player.get_state()
    assert "Since you last looked here" not in before["scene"]
    assert any("Wild mint" in option["label"] for option in before["options"])
    assert all(SimulationKernel(engine).get_resource_node("c", node)["qty"] == 2
               for node in ("local-herbs", "hidden-herbs", "remote-herbs"))

    unchanged_world = world_snapshot()
    unchanged_inbox = inbox_snapshot()
    wait = player.suggest("wait 1 day")[0]
    assert (wait["capability"], wait["parameters"]) == (WAIT, {"minutes": 1440})
    assert player.get_state() == before
    assert player.get_receipt(observe) == discovery
    assert world_snapshot() == unchanged_world
    assert inbox_snapshot() == unchanged_inbox
    proposal_id = stage(before, wait)
    assert world_snapshot() == unchanged_world

    receipt = player.approve(proposal_id)
    after = player.get_state()
    assert (receipt["status"], receipt["minutes"]) == ("completed", 1440), receipt
    assert datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(
        before["world_time"]
    ) == timedelta(days=1)
    assert after["location_id"] == before["location_id"] == "farm"
    assert after["inventory"] == before["inventory"]
    assert all(SimulationKernel(engine).get_resource_node("c", node)["qty"] == 5
               for node in ("local-herbs", "hidden-herbs", "remote-herbs"))
    change = "Wild mint available · 2 → 5"
    assert after["scene"].split("\nSince you last looked here\n")[1].splitlines() == [change]
    assert "Hidden sage" not in str(after) and "Remote thyme" not in str(after)

    committed_world = world_snapshot()
    committed_inbox = inbox_snapshot()
    assert player.get_state() == after
    assert player.get_receipt(proposal_id) == player.approve(proposal_id) == receipt
    assert world_snapshot() == committed_world
    assert inbox_snapshot() == committed_inbox

    engine = WorldEngine(db_path)
    monkeypatch.setattr(app, "engine", engine)
    reopened = PlayerSession()
    resumed = reopened.resume(slot_id)
    assert resumed["scene"] == after["scene"]
    assert resumed["world_time"] == after["world_time"]
    assert reopened.get_receipt(proposal_id) == receipt

    engine.bind_save_slot_character(slot_id, "guest")
    guest = reopened.resume(slot_id)
    assert guest["actor_id"] == "guest" and guest["location_id"] == "farm"
    assert change not in guest["scene"]
    assert not any("Wild mint" in option["label"] for option in guest["options"])
    with pytest.raises(PlayerError):
        reopened.get_receipt(proposal_id)
