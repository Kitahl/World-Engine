"""Verify a consenting companion and multiple foes take real public combat turns."""

from test_player_companions import _balance, _world
from test_public_npc_combat import _public

from world_engine import WorldEngine
from world_engine.rules import RulesKernel


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def test_recruited_companion_and_two_opponents_fight_and_reopen(tmp_path):
    engine = _world(tmp_path / "party.sqlite3")
    engine.set_simulation_seed("c", 7)
    engine.upsert_character("c", "hero", "Hero", location="square", hp=50, max_hp=50, abilities={"dex": 20})
    engine.upsert_npc("c", "guide", "Guide", location="square", hp=50, max_hp=50, stats={
        "dex_mod": -10,
        "companion_offer": {"version": 3, "willing": True, "fee": 3, "currency_key": "gold",
            "autonomy_policy": {"version": 1, "review_interval_hours": 24, "join_min_score": -300, "stay_min_score": -300},
            "combat_consent": {"version": 1, "role": "player_side"}},
    })
    for npc_id in ("first-foe", "second-foe"):
        engine.upsert_npc("c", npc_id, npc_id, location="square", hp=50, max_hp=50, stats={"dex_mod": -10})
    rules = RulesKernel(engine)
    rules.define_object("c", "fixture-attack", "Authored fixture attack", "other")
    rules.define_activity("c", "fixture-strike", "Fixture strike", "attack", object_id="fixture-attack",
        attack={"ability": "str", "proficient": False, "bonus": 30},
        damage=[{"formula": "1", "type": "bludgeoning"}],
        targeting={"mode": "single", "max_targets": 1, "range_cells": 20})
    participants = {"hero": "character", "guide": "npc", "first-foe": "npc", "second-foe": "npc"}
    for actor_id, kind in participants.items():
        rules.grant_object("c", kind, actor_id, "fixture-attack", source="encounter_fixture")

    companion_capability = "player.companions.interact"
    assert _result(_public(engine, companion_capability, {"action": "recruit", "npc_id": "guide"}, "recruit"))["fee_paid"] == 3
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (7, 3)
    _result(_public(engine, companion_capability, {"action": "accept_combat_role", "npc_id": "guide"}, "consent"))
    companions = _result(_public(engine, companion_capability, {"action": "status"}, "read-role"))["companions"]
    assert companions[0]["combat_role"] == "player_side" and companions[0]["combat_role_ready"]

    nominated = [{"kind": kind, "id": actor_id} for actor_id, kind in participants.items() if actor_id != "guide"]
    from standalone_party import encounter_options
    choices = encounter_options(engine, "c", "hero", "square",
        [dict(id=k, name=k) for k in participants if k != "hero"], [])
    assert len(choices) == 3 and choices[-1]["parameters"]["participants"] == nominated
    start = choices[-1]["parameters"]
    combat_id = start["combat_id"]
    invalid = _public(engine, "combat.start", {**start, "participants": [*nominated, {"kind": "npc", "id": "guide"}]}, "cannot-nominate-ally")
    assert invalid["status"] != "completed"
    combat = _result(_public(engine, "combat.start", start, "start-party"))
    assert combat["companion_join"]["joined"] == [{"npc_id": "guide", "status": "joined"}]
    assert {row["id"]: row["public_side"] for row in combat["participants"]} == {
        "hero": "player", "guide": "player", "first-foe": "opposition", "second-foe": "opposition",
    }
    assert {row["id"] for row in combat["initiative"]} == set(participants)
    assert len({(row["x"], row["y"]) for row in combat["positions"]}) == 4
    assert combat["current_turn"]["id"] == "hero"

    engine = WorldEngine(engine.db_path)
    persisted = engine.get_combat("c", combat_id)
    assert persisted["participants"] == combat["participants"] and persisted["initiative"] == combat["initiative"]
    strike = _result(_public(engine, "rules.generic", {"operation": "resolve_activity", "payload": {
        "activity_id": "fixture-strike", "combat_id": combat_id, "targets": [{"kind": "npc", "id": "first-foe"}],
    }}, "hero-strike"))["results"][0]
    assert strike["hit"] and strike["damage"]["applied_total"] > 0
    hp_before = {actor_id: engine.get_actor("c", kind, actor_id)["hp"] for actor_id, kind in participants.items()}
    next_payload = {"combat_id": combat_id}
    advanced = _public(engine, "combat.next", next_payload, "full-party-round")
    result = _result(advanced)
    responses = result["npc_responses"]
    assert len(responses) == 3 and {row["actor"]["id"] for row in responses} == set(participants) - {"hero"}
    hp_after = dict(hp_before)
    for response in responses:
        actor_id, target_id = response["actor"]["id"], response["target"]["id"]
        assert response["status"] == "responded" and response["hit"] and response["damage_applied"] > 0
        if actor_id == "guide":
            assert response["side"] == "player" and target_id in {"first-foe", "second-foe"}
        else:
            assert response["side"] == "opposition" and target_id in {"hero", "guide"}
        hp_after[target_id] -= response["damage_applied"]
    assert result["current_turn"]["id"] == "hero" and result["round"] == 2

    engine = WorldEngine(engine.db_path)
    assert {actor_id: engine.get_actor("c", kind, actor_id)["hp"] for actor_id, kind in participants.items()} == hp_after
    replay = _public(engine, "combat.next", next_payload, "full-party-round")
    assert replay["idempotent_replay"] and replay["steps"] == advanced["steps"]
    assert engine.get_combat("c", combat_id)["round"] == 2
    with engine._db() as db:
        events = db.execute("SELECT actor_id FROM events WHERE campaign_id='c' AND event_type='rule_activity' ORDER BY actor_id").fetchall()
        assert [row["actor_id"] for row in events] == sorted(participants)
