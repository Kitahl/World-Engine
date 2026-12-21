"""Exercise wildlife response and habitat regeneration through public turns."""

from datetime import datetime, timedelta

import pytest

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine
from world_engine.simulation import SimulationKernel


def _elapsed(engine, before):
    return datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - datetime.fromisoformat(before)


def _options(engine, key):
    return _turn(engine, {"action": "options"}, key)["steps"][0]["result"]["wildlife_actions"]


def _wait(engine, key):
    response = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, mode="execute", idempotency_key=key,
        intents=[{"capability": "world.advance", "parameters": {"minutes": 1440}}],
    )
    assert response["status"] == "completed", response


def test_approach_causes_real_retreat_and_preserves_a_private_refuge(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_location("c", "reeds", "Reeds")
    engine.upsert_location("c", "secret-den", "PRIVATE-DEN", state={"hidden": True})
    engine.save_location_link("c", "woods", "reeds", 0.1)
    engine.save_location_link("c", "woods", "secret-den", 0.1)
    for npc, name, refuge, hidden in (
        ("otter", "Otter", "reeds", False),
        ("hare", "Hare", "secret-den", False),
        ("hidden-otter", "HIDDEN-OTTER", "reeds", True),
    ):
        engine.upsert_npc("c", npc, name, location="woods", stats={
            "wilderness_creature": True,
            "wilderness_retreat_location": refuge,
            "hidden": hidden,
        })

    choices = _options(engine, "approach-options")
    assert [choice["parameters"] for choice in choices] == [{"action": "approach_wildlife", "npc_id": "otter"}]
    before = engine.get_campaign("c")
    for target in ("hare", "hidden-otter", "unknown"):
        rejected = _turn(engine, {"action": "approach_wildlife", "npc_id": target}, f"reject-{target}")
        assert rejected["status"] in {"failed", "rejected_by_action_boundary"}, rejected
    assert engine.get_campaign("c") == before
    intent = choices[0]["parameters"]
    assert _turn(engine, intent, "approach-plan", mode="plan")["status"] == "planned"
    assert engine.get_campaign("c") == before
    assert engine.get_actor("c", "npc", "otter")["location"] == "woods"

    approved = _turn(engine, intent, "approach")
    assert approved["status"] == "completed", approved
    assert _elapsed(engine, before["world_time"]) == timedelta(minutes=10)
    result = approved["steps"][0]["result"]
    assert (result["npc_id"], result["outcome"]) == ("otter", "retreated")
    assert "refuge" not in result and "destination_id" not in result
    assert engine.get_actor("c", "npc", "otter")["location"] == "reeds"
    assert engine.get_actor("c", "npc", "hare")["location"] == "woods"
    assert engine.get_actor("c", "character", "hero")["location"] == "woods"
    observed = _turn(engine, {"action": "observe_wildlife"}, "after-retreat")["steps"][0]["result"]
    assert observed["visible_creatures"] == [{"npc_id": "hare", "name": "Hare"}]

    saved = engine.get_campaign("c")
    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, intent, "approach")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == result
    assert engine.get_campaign("c") == saved
    assert _options(engine, "approach-options-after") == []


def test_habitat_damage_stops_regrowth_and_protection_restores_it(tmp_path):
    engine = _engine(tmp_path)
    engine.save_item_def("c", "trout", "Trout stock")
    for target, metadata in (
        ("pool", {}),
        ("hidden-pool", {"hidden": True}),
        ("restricted-pool", {"wilderness_permitted_actor_ids": ["other"]}),
    ):
        engine.save_resource_node(
            "c", target, "woods", "trout", qty=2, qty_max=10, regen_per_day=2,
            metadata={"wilderness_aggregate_wildlife": True, "wilderness_habitat_regen_per_day": 2, **metadata},
        )
    engine.save_simulation_rule("c", "trout-growth", "stock", cadence="day",
                                target="resource_nodes.qty", params={"item_id": "trout"})
    damage = {"action": "damage_habitat", "resource_id": "pool"}
    protect = {"action": "protect_habitat", "resource_id": "pool"}

    def qty(node="pool"):
        return SimulationKernel(engine).get_resource_node("c", node)["qty"]

    assert [offer["parameters"] for offer in _options(engine, "healthy-options")] == [damage]
    before = engine.get_campaign("c")
    for target in ("hidden-pool", "restricted-pool"):
        rejected = _turn(engine, dict(damage, resource_id=target), "damage-" + target)
        assert rejected["status"] in {"failed", "rejected_by_action_boundary"}, rejected
    assert engine.get_campaign("c") == before
    damaged = _turn(engine, damage, "damage")
    assert damaged["status"] == "completed", damaged
    assert _elapsed(engine, before["world_time"]) == timedelta(minutes=10)
    result = damaged["steps"][0]["result"]
    assert (result["outcome"], result["regeneration_before"], result["regeneration_after"]) == ("habitat_damaged", 2, 0)
    baseline, hidden_baseline = qty(), qty("hidden-pool")
    _wait(engine, "damaged-wait")
    assert qty() == baseline
    assert qty("hidden-pool") == pytest.approx(hidden_baseline + 2)
    assert [offer["parameters"] for offer in _options(engine, "damaged-options")] == [protect]

    engine = WorldEngine(engine.db_path)
    protected = _turn(engine, protect, "protect")
    assert protected["status"] == "completed", protected
    assert protected["steps"][0]["result"]["regeneration_after"] == 2
    assert qty() == baseline
    _wait(engine, "protected-wait")
    assert qty() == pytest.approx(baseline + 2)
    surveyed = _turn(engine, {"action": "observe_wildlife"}, "survey-protected")["steps"][0]["result"]
    assert surveyed["aggregate_wildlife"][0] == {"resource_id": "pool", "name": "Trout stock", "qty": qty()}
    assert "hidden-pool" not in str(surveyed)

    saved = engine.get_campaign("c")
    replay = _turn(engine, damage, "damage")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == result
    assert engine.get_campaign("c") == saved
    assert qty() == pytest.approx(baseline + 2)
