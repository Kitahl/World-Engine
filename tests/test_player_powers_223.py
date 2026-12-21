"""Trusted content establishes powers. Only bounded player turns activate the ward."""
import pytest

from test_setting_rules_setup_integration import _setup
from world_engine import WorldEngine
from world_engine.player_powers import power_options, power_receipt
from world_engine.rules import RulesKernel
from world_engine.setting_rules_setup import register_setting_rules_setup_db


def make_world(tmp_path):
    engine = WorldEngine(tmp_path / "ward.sqlite3")
    now = "2020-01-01T08:00:00+00:00"
    engine.ensure_campaign("c", "Ash Coast", now)
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", hp=20, max_hp=20, location="town")
    engine.upsert_npc("c", "teacher", "Keeper", hp=10, max_hp=10, location="town")
    setup = _setup("hero", "teacher", "town")
    ward = setup["activities"][0]
    ward.update(name="River seal", tags=["chakra"], consumption=[{"resource": "chakra", "amount": 2}],
                effects=[{"name": "Ember seal", "stacking": "replace", "modifiers": {"resistances": ["fire"]}}])
    setup["activities"].extend([
        dict(ward, id="rules__setting.curse", name="Ember curse", object_id="rules__setting.taught",
             targeting={"mode": "single"}, consumption=[], effects=[{"name": "Ember seal",
             "condition": "scorched", "modifiers": {"vulnerabilities": ["fire"]}}]),
        dict(ward, id="rules__setting.flare", name="Flare", object_id="rules__setting.taught",
             targeting={"mode": "single"}, consumption=[], effects=[], activity_type="damage",
             damage=[{"formula": "8", "type": "fire"}]),
        dict(ward, id="rules__setting.private", name="Private canary", object_id="rules__setting.taught"),
    ])
    with engine._write_db() as db:
        register_setting_rules_setup_db(engine, db, "c", setup, revision=engine._next_revision(db, "c"), world_time=now)
    RulesKernel(engine).set_resource("c", "character", "hero", "chakra", 2, 2)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    return engine


def act(e, option, key):
    return e.resolve_turn("c", actor_kind="character", actor_id="hero", idempotency_key=key,
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": "rules.generic", "parameters": option["parameters"]}])


def accepted(e, option, key):
    turn = act(e, option, key)
    assert turn["status"] == "completed", turn
    return power_receipt(turn["steps"][0]["result"])


def test_grant_finite_cost_reopen_and_replay(tmp_path):
    engine = make_world(tmp_path)
    options = power_options(engine, "c", "hero")
    assert len(options) == 1 and "2 chakra" in options[0]["label"] and "canary" not in str(options)
    stolen = {"parameters": {"operation": "resolve_activity", "payload": {"activity_id": "rules__setting.private"}}}
    assert act(engine, stolen, "unowned")["status"] != "completed"
    result = accepted(engine, options[0], "ward")
    assert result["consumption"] == [{"resource": "chakra", "amount": 2, "remaining": 0}]
    engine = WorldEngine(tmp_path / "ward.sqlite3")
    assert accepted(engine, options[0], "ward") == result
    assert options[0] not in power_options(engine, "c", "hero")
    assert act(engine, options[0], "empty")["status"] != "completed"
    assert RulesKernel(engine).get_resource("c", "character", "hero", "chakra")["current_value"] == 0


def test_investigate_counter_and_resist(tmp_path):
    engine = make_world(tmp_path)
    rules = RulesKernel(engine)
    targets = [{"kind": "character", "id": "hero"}]
    rules.resolve_activity("c", "rules__setting.curse", "npc", "teacher", targets=targets)
    inspect, ward = power_options(engine, "c", "hero")
    before = accepted(engine, inspect, "inspect")
    assert before["effects"] == [{"name": "Ember seal", "condition": "scorched", "resistances": []}]
    assert "teacher" not in str(before)
    accepted(engine, ward, "counter")
    assert "scorched" not in engine.get_character_sheet("c", "hero")["conditions"]
    after = accepted(engine, inspect, "inspect-again")
    assert after["effects"] == [{"name": "Ember seal", "condition": "", "resistances": ["fire"]}]
    hit = rules.resolve_activity("c", "rules__setting.flare", "npc", "teacher", targets=targets)
    assert hit["results"][0]["damage"]["applied_total"] == 4
    assert engine.get_character_sheet("c", "hero")["hp"] == 16


def test_overlapping_costs_resolve_slots_before_preflight(tmp_path):
    engine = make_world(tmp_path)
    rules = RulesKernel(engine)
    for level in (1, 2):
        rules.set_resource("c", "character", "hero", f"spell_slot:{level}", 2, 2)
    costs = [{"resource": "chakra"}, {"resource": "spell_slot", "minimum_level": 1},
             {"resource": "chakra"}, {"resource": "spell_slot:2", "amount": 2}]
    with engine._write_db() as db:
        def spend(specs, level):
            return rules._consume_resources_db(db, "c", "character", "hero", specs, slot_level=level)

        # Catch inside the transaction so rollback cannot hide an early write.
        with pytest.raises(ValueError, match="insufficient resource: spell_slot:2"):
            spend(costs, 2)
        with pytest.raises(ValueError, match="insufficient resource: chakra"):
            spend(costs + [{"resource": "chakra"}], 1)
        for key in ("chakra", "spell_slot:1", "spell_slot:2"):
            assert rules.available_resource_db(db, "c", "character", "hero", key)["current"] == 2
        # Without upcasting, the default slot and explicit level two stay distinct.
        assert spend(costs[:-1], None) == [
            {"resource": "chakra", "amount": 2, "remaining": 0},
            {"resource": "spell_slot:1", "amount": 1, "remaining": 1},
        ]
        assert spend([costs[1], {"resource": "spell_slot:2"}], 2) == [
            {"resource": "spell_slot:2", "amount": 2, "remaining": 0}]
    assert rules.get_resource("c", "character", "hero", "spell_slot:2")["current_value"] == 0
