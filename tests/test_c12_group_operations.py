"""Public companion agreements, member benefits and command handoff on isolated saves."""

from datetime import datetime, timedelta

from test_major_warfare_connection import _public_action
from test_player_companion_duties import _author_duty, _reservation, _world as duty_world
from test_player_organization_resources_public_domain import _balance, _bind, _qty, _world as group_world
from test_warfare_logistics import _campaign
from world_engine import WorldEngine
from world_engine.rules import RulesKernel


COMPANIONS = "player.companions.interact"
GROUP = "player.organizations.interact"
COMMAND = "player.organization_warfare.interact"


def _apply(engine, actor, capability, action, *, cost=0, key=None, **fields):
    parameters = {"action": action, **fields}
    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    turn = _public_action(engine, actor, parameters, key or action, capability=capability)
    assert turn["authoritative"] and turn["public_boundary_enforced"]
    assert not turn["pbem"]["enforced"] and not turn["idempotent_replay"]
    step, = turn["steps"]
    assert turn["status"] == step["status"] == "completed", step.get("error")
    assert step["capability_id"] == capability and step["result"]["action"] == action
    assert step["action_time"]["planned_minutes"] == step["action_time"]["applied_minutes"] == cost
    after = engine.get_campaign("c")
    assert datetime.fromisoformat(after["world_time"]) == before + timedelta(minutes=cost)
    if action not in {"status", "options", "resource_status"}:
        replay = _public_action(engine, actor, parameters, key or action, capability=capability)
        assert replay["idempotent_replay"] and replay["steps"] == turn["steps"]
        assert engine.get_campaign("c") == after
    return step["result"]


def test_companion_ends_duty_then_leaves_without_a_second_payment(tmp_path):
    engine = duty_world(tmp_path / "watch.db")
    _apply(engine, "hero", COMPANIONS, "recruit", npc_id="guide", cost=5)
    _author_duty(engine)
    _apply(engine, "hero", COMPANIONS, "accept_duty", npc_id="guide", job_id="watch-square", cost=5)
    assert _reservation(engine)["status"] == "active"
    result = _apply(engine, "hero", COMPANIONS, "end_duty", npc_id="guide")
    assert result["reservation_released"] and result["following_status"] == "active"
    assert _reservation(engine)["status"] == "released"
    dismissed = _apply(engine, "hero", COMPANIONS, "dismiss", npc_id="guide")
    assert dismissed["fee_refunded"] == 0
    reopened = WorldEngine(engine.db_path)
    assert _apply(reopened, "hero", COMPANIONS, "status")["companions"] == []
    assert _reservation(reopened)["status"] == "released"


def test_combat_consent_can_end_without_dismissing_the_companion(tmp_path):
    engine = duty_world(tmp_path / "consent.db")
    engine.upsert_npc("c", "guide", "Guide", location="square", hp=10, max_hp=10, stats={
        "companion_offer": {
            "version": 3, "willing": True, "fee": 0, "currency_key": "gp",
            "autonomy_policy": {"version": 1, "review_interval_hours": 24,
                                "join_min_score": -300, "stay_min_score": -300},
            "combat_consent": {"version": 1, "role": "player_side"},
        },
    })
    rules = RulesKernel(engine)
    rules.define_object("c", "staff", "Staff", "other")
    rules.define_activity("c", "strike", "Staff strike", "attack", object_id="staff",
                          attack={"ability": "str", "proficient": False, "bonus": 1},
                          damage=[{"formula": "1", "type": "bludgeoning"}],
                          targeting={"mode": "single", "max_targets": 1, "range_cells": 1})
    rules.grant_object("c", "npc", "guide", "staff", source="fixture")
    _apply(engine, "hero", COMPANIONS, "recruit", npc_id="guide", cost=5)
    accepted = _apply(engine, "hero", COMPANIONS, "accept_combat_role", npc_id="guide", cost=5)
    assert accepted["role"] == "player_side"
    ready, = _apply(engine, "hero", COMPANIONS, "status", key="ready")["companions"]
    assert ready["combat_role_ready"] and ready["combat_role"] == "player_side"
    _apply(engine, "hero", COMPANIONS, "end_combat_role", npc_id="guide")
    guide, = _apply(WorldEngine(engine.db_path), "hero", COMPANIONS, "status")["companions"]
    assert guide["npc_id"] == "guide" and "combat_role" not in guide


def test_member_labor_and_grants_balance_after_reopening(tmp_path):
    engine, _, faction = group_world(tmp_path / "group.db")
    _apply(engine, "hero", GROUP, "set_resource_policy", faction_id=faction, currency_key="gp",
           max_money_contribution=50, max_item_contribution_qty=10, max_labor_minutes=60,
           max_money_benefit=50, max_item_benefit_qty=10)
    _bind(engine, "friend")
    _apply(engine, "friend", GROUP, "contribute_money", faction_id=faction, currency_key="gp", amount=25)
    _apply(engine, "friend", GROUP, "contribute_item", faction_id=faction, item_id="apple", qty=3)
    labor = _apply(engine, "friend", GROUP, "contribute_labor", faction_id=faction, minutes=30, cost=30)
    assert labor["available_labor_minutes"] == 30
    assert _balance(engine, "faction", faction) == 25 and _qty(engine, "faction", faction) == 3
    _bind(engine, "hero")
    _apply(engine, "hero", GROUP, "grant_money", faction_id=faction, member_id="friend", currency_key="gp", amount=5)
    _apply(engine, "hero", GROUP, "grant_item", faction_id=faction, member_id="friend", item_id="apple", qty=1)
    reopened = WorldEngine(engine.db_path)
    assert (_balance(reopened, "character", "friend"), _balance(reopened, "faction", faction)) == (80, 20)
    assert (_qty(reopened, "character", "friend"), _qty(reopened, "faction", faction)) == (6, 2)
    status = _apply(reopened, "hero", GROUP, "resource_status", faction_id=faction)
    assert status["resources"]["available_labor_minutes"] == 30


def test_releasing_command_restores_autonomous_policy_without_an_order(tmp_path):
    engine = _campaign(tmp_path)
    scope, = _apply(engine, "captain", COMMAND, "options", key="before-release")["scopes"]
    assert scope["command_mode"] == "player" and "release_command" in scope["available_actions"]
    released = _apply(engine, "captain", COMMAND, "release_command", scope_id=scope["scope_id"])
    assert released["command_mode"] == "autonomous"
    after, = _apply(WorldEngine(engine.db_path), "captain", COMMAND, "options", key="after-release")["scopes"]
    assert after["scope_id"] == scope["scope_id"] and after["command_mode"] == "autonomous"
    assert after["available_actions"] == ["take_command"] and not after["candidates"]
    assert after["forces"] == scope["forces"]
