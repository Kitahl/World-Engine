"""Transactional authority checks for player-invoked rule activities."""

from __future__ import annotations

import pytest

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.action_errors import ActionContractError
from world_engine.rules import RulesKernel


@pytest.fixture()
def rule_world(tmp_path):
    engine = WorldEngine(tmp_path / "public-rules.sqlite3")
    engine.ensure_campaign("c", "Public rules")
    engine.set_simulation_seed("c", 7719)
    engine.upsert_location("c", "arena", "Arena")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character(
        "c", "hero", "Hero", location="arena", hp=20, max_hp=20,
        abilities={"str": 3}, proficiency_bonus=2,
    )
    engine.upsert_character("c", "other", "Other", location="arena", hp=20, max_hp=20)
    engine.upsert_npc("c", "local", "Local foe", location="arena", hp=20, max_hp=20)
    engine.upsert_npc("c", "outsider", "Outsider", location="arena", hp=20, max_hp=20)
    engine.upsert_npc("c", "remote", "Remote foe", location="remote", hp=20, max_hp=20)
    rules = RulesKernel(engine)
    rules.define_object("c", "hero_blade", "Hero blade", "other")
    rules.define_activity(
        "c",
        "hero_strike",
        "Hero strike",
        "attack",
        object_id="hero_blade",
        attack={"ability": "str", "proficient": True, "bonus": 30},
        damage=[{"formula": "1", "type": "force"}],
        targeting={"mode": "single"},
    )
    rules.grant_object("c", "character", "hero", "hero_blade", source="test")
    return engine, rules


def _logical_dump(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return list(db.iterdump())


def _public_resolve(rules: RulesKernel, **overrides):
    payload = {
        "activity_id": "hero_strike",
        "actor_kind": "character",
        "actor_id": "hero",
        "targets": [{"kind": "npc", "id": "local"}],
        **overrides,
    }
    return rules.dispatch(
        "resolve_activity",
        "c",
        payload,
        public_actor_kind="character",
        public_actor_id="hero",
    )


def test_public_contract_rejects_caller_owned_activity_roll_mode():
    with pytest.raises(ActionContractError) as rejected:
        validate_action(
            "rules.generic",
            {
                "operation": "resolve_activity",
                "payload": {
                    "activity_id": "hero_strike",
                    "targets": [{"kind": "npc", "id": "local"}],
                    "mode": "advantage",
                },
            },
        )
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.field is not None
    assert rejected.value.field.endswith("mode")


def test_public_local_owned_activity_uses_domain_derived_normal_roll(rule_world):
    engine, rules = rule_world
    result = _public_resolve(rules)
    attack = result["results"][0]["attack"]
    assert attack["mode"] == "normal"
    assert len(attack["d20_rolls"]) == 1
    assert engine.get_npc("c", "local")["hp"] == 19


def test_public_activity_honors_authoritative_advantage_effect(rule_world):
    _engine, rules = rule_world
    rules.define_activity(
        "c",
        "focused_aim",
        "Focused aim",
        "utility",
        targeting={"mode": "self"},
        effects=[
            {
                "name": "Focused aim",
                "modifiers": {"advantage": ["attack"]},
                "duration": {"unit": "manual"},
            }
        ],
    )
    rules.resolve_activity("c", "focused_aim", "character", "hero")

    result = _public_resolve(rules)
    attack = result["results"][0]["attack"]
    assert attack["mode"] == "advantage"
    assert len(attack["d20_rolls"]) == 2

def test_trusted_activity_retains_explicit_advantage(rule_world):
    _engine, rules = rule_world
    result = rules.resolve_activity(
        "c",
        "hero_strike",
        "character",
        "hero",
        targets=[{"kind": "npc", "id": "local"}],
        mode="advantage",
    )
    attack = result["results"][0]["attack"]
    assert attack["mode"] == "advantage"
    assert len(attack["d20_rolls"]) == 2


@pytest.mark.parametrize(
    "overrides",
    [
        {"targets": [{"kind": "npc", "id": "remote"}]},
        {"actor_id": "other"},
    ],
)
def test_public_remote_target_and_wrong_actor_are_rejected_without_writes(
    rule_world, overrides
):
    engine, rules = rule_world
    before = _logical_dump(engine)
    with pytest.raises(ActionContractError) as rejected:
        _public_resolve(rules, **overrides)
    assert rejected.value.public_detail() == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert _logical_dump(engine) == before


def test_public_activity_rechecks_object_ownership_without_writes(rule_world):
    engine, rules = rule_world
    rules.define_object("c", "foreign_blade", "Foreign blade", "other")
    rules.define_activity(
        "c",
        "foreign_strike",
        "Foreign strike",
        "attack",
        object_id="foreign_blade",
        attack={"ability": "str", "proficient": True, "bonus": 30},
        damage=[{"formula": "1", "type": "force"}],
        targeting={"mode": "single"},
    )
    before = _logical_dump(engine)
    with pytest.raises(ActionContractError) as rejected:
        _public_resolve(rules, activity_id="foreign_strike")
    assert rejected.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _logical_dump(engine) == before


@pytest.mark.parametrize(
    "overrides",
    [
        {"combat_id": "fight", "targets": [{"kind": "npc", "id": "outsider"}]},
        {"targets": [{"kind": "npc", "id": "local"}]},
    ],
)
def test_public_active_combat_requires_matching_combat_and_target_membership(
    rule_world, overrides
):
    engine, rules = rule_world
    engine.start_combat(
        "c",
        "fight",
        "arena",
        [
            {"kind": "character", "id": "hero"},
            {"kind": "npc", "id": "local"},
        ],
    )
    before = _logical_dump(engine)
    with pytest.raises(ActionContractError) as rejected:
        _public_resolve(rules, **overrides)
    assert rejected.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _logical_dump(engine) == before


def test_public_short_rest_hit_die_spending_is_explicitly_unsupported():
    schema_text = repr(action_input_schema("rules.generic"))
    assert "no authoritative character hit-die formula is persisted" in schema_text
    assert validate_action(
        "rules.generic",
        {"operation": "rest", "payload": {"rest_type": "short"}},
    ) == {
        "operation": "rest",
        "payload": {"rest_type": "short", "hit_dice_count": 0},
    }
    with pytest.raises(ActionContractError):
        validate_action(
            "rules.generic",
            {
                "operation": "rest",
                "payload": {"rest_type": "short", "hit_dice_count": 1},
            },
        )


def test_public_router_passes_server_actor_to_rules_provider(rule_world):
    engine, _rules = rule_world
    revision = engine.get_campaign("c")["revision"]
    turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=revision,
        idempotency_key="public-owned-local-strike",
        enforce_pbem=True,
        intents=[
            {
                "intent_id": "strike",
                "capability": "rules.generic",
                "parameters": {
                    "operation": "resolve_activity",
                    "payload": {
                        "activity_id": "hero_strike",
                        "targets": [{"kind": "npc", "id": "local"}],
                    },
                },
            }
        ],
    )
    assert turn["status"] == "completed"
    assert turn["steps"][0]["status"] == "completed"
    attack = turn["steps"][0]["result"]["results"][0]["attack"]
    assert attack["mode"] == "normal"
    assert len(attack["d20_rolls"]) == 1