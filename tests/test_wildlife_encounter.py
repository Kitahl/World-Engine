"""Exercise public approaches to hostile animals through the canonical rules."""

from datetime import datetime, timedelta

import pytest

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine
from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.rules import RulesKernel


def test_authorized_approach_runs_one_hostile_wildlife_reaction(tmp_path):
    engine = _engine(tmp_path)
    engine.set_simulation_seed("c", 7)
    engine.upsert_location("c", "remote", "Remote")
    rules = RulesKernel(engine)
    rules.define_object("c", "tusk", "Tusk", "other")
    rules.define_activity(
        "c", "boar-charge", "Boar charge", "attack", object_id="tusk",
        attack={"ability": "str", "proficient": False, "bonus": 30},
        damage=[{"formula": "2", "type": "piercing"}],
        targeting={"mode": "single", "max_targets": 1, "range_cells": 1},
    )
    for npc_id, location, hidden in (
        ("boar", "woods", False), ("hidden-boar", "woods", True),
        ("remote-boar", "remote", False), ("unowned-boar", "woods", False),
    ):
        engine.upsert_npc("c", npc_id, npc_id.title(), location=location, stats={
            "wilderness_creature": True, "wilderness_hostile_attack_id": "boar-charge", "hidden": hidden,
        })
        if npc_id != "unowned-boar":
            rules.grant_object("c", "npc", npc_id, "tusk", source="authored")

    proposal = {"action": "approach_wildlife", "npc_id": "boar"}
    options = _turn(engine, {"action": "options"}, "encounter-options")["steps"][0]["result"]
    assert [(option["label"], option["parameters"]) for option in options["wildlife_actions"]] == [
        ("Approach hostile Boar", proposal),
    ]
    before = engine.get_campaign("c")
    hp = engine.get_character("c", "hero")["hp"]
    for target in ("hidden-boar", "remote-boar", "unowned-boar"):
        denied = _turn(engine, dict(proposal, npc_id=target), "denied-" + target)
        assert denied["status"] in {"failed", "rejected_by_action_boundary"}, denied
    with pytest.raises(ActionContractError):
        validate_action("player.wilderness.interact", dict(proposal, damage=1000))
    assert _turn(engine, proposal, "approach-plan", mode="plan")["status"] == "planned"
    assert engine.get_campaign("c") == before
    assert engine.get_character("c", "hero")["hp"] == hp

    action = _turn(engine, proposal, "approach-execute")
    assert action["status"] == "completed", action
    result = action["steps"][0]["result"]
    assert (result["outcome"], result["npc_id"], result["hit"], result["damage_applied"]) == (
        "attacked", "boar", True, 2,
    )
    assert "attack_id" not in result and "attack" not in result
    after = engine.get_campaign("c")
    assert datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"]) == timedelta(minutes=10)
    assert engine.get_character("c", "hero")["hp"] == hp - result["damage_applied"]
    assert engine.get_actor("c", "npc", "boar")["location"] == "woods"

    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, proposal, "approach-execute")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == result
    assert engine.get_campaign("c") == after
    assert engine.get_character("c", "hero")["hp"] == hp - 2
    with engine._db() as db:
        events = db.execute(
            "SELECT payload_json FROM events WHERE campaign_id='c' AND event_type='rule_activity' AND actor_id='boar'"
        ).fetchall()
    assert len(events) == 1
    event = engine._loads(events[0]["payload_json"])["results"][0]
    assert event["hit"] == result["hit"] and event["damage"]["applied_total"] == result["damage_applied"]
