"""Public rules, combat, and visual references fail closed before providers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from world_engine import WorldEngine
from world_engine.pbem import PBEMDecision, PBEMPolicy
from world_engine.rules import RulesKernel


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Public target references")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=20, max_hp=20)
    engine.upsert_character("c", "ally", "Ally", location="home", hp=20, max_hp=20)
    engine.upsert_character(
        "c", "remote-character", "Remote Character", location="remote", hp=20, max_hp=20
    )
    engine.upsert_npc("c", "local-npc", "Local NPC", location="home", hp=20, max_hp=20)
    engine.upsert_npc("c", "remote-npc", "Remote NPC", location="remote", hp=20, max_hp=20)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)

    rules = RulesKernel(engine)
    rules.define_object("c", "owned-object", "Owned", "other")
    rules.grant_object("c", "character", "hero", "owned-object")
    rules.define_activity(
        "c",
        "owned-activity",
        "Owned Activity",
        "attack",
        object_id="owned-object",
        attack={"ability": "strength", "proficiency": 0},
        damage=[{"formula": "1", "type": "bludgeoning"}],
    )
    rules.define_object("c", "unowned-object", "Unowned", "other")
    rules.define_activity(
        "c", "unowned-activity", "Unowned Activity", "utility", object_id="unowned-object"
    )
    return engine


def _decision(
    engine: WorldEngine, capability_id: str, parameters: dict[str, Any]
) -> PBEMDecision:
    return PBEMPolicy(engine).evaluate(
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id=capability_id,
        parameters=parameters,
    )


def _unavailable(decision: PBEMDecision) -> None:
    assert (decision.decision, decision.code) == (
        "deny",
        "ACTION_REFERENCE_NOT_AVAILABLE",
    )
    assert decision.public()["error"] == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }


def _start_owned_combat(engine: WorldEngine) -> None:
    engine.start_combat(
        "c",
        "owned-combat",
        "home",
        [
            {"kind": "character", "id": "hero"},
            {"kind": "npc", "id": "local-npc"},
        ],
    )


def _start_remote_combat(engine: WorldEngine) -> None:
    engine.start_combat(
        "c",
        "remote-combat",
        "remote",
        [
            {"kind": "character", "id": "remote-character"},
            {"kind": "npc", "id": "remote-npc"},
        ],
    )


def test_rules_generic_resolves_owned_local_activity_targets_and_combats(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "rules-references.sqlite3")
    revision = engine.get_campaign("c")["revision"]
    base = {
        "operation": "resolve_activity",
        "payload": {
            "activity_id": "owned-activity",
            "targets": [{"kind": "npc", "id": "local-npc"}],
        },
    }
    assert _decision(engine, "rules.generic", base).code == "PBEM_RULE_OPERATION_ALLOWED"

    unavailable = [
        {
            "operation": "resolve_activity",
            "payload": {"activity_id": "missing-activity", "targets": []},
        },
        {
            "operation": "resolve_activity",
            "payload": {"activity_id": "unowned-activity", "targets": []},
        },
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [{"kind": "npc", "id": "missing-npc"}],
            },
        },
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [{"kind": "npc", "id": "remote-npc"}],
            },
        },
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [],
                "center": {"location_id": "remote"},
            },
        },
    ]
    for parameters in unavailable:
        _unavailable(_decision(engine, "rules.generic", parameters))

    _start_owned_combat(engine)
    _start_remote_combat(engine)
    valid_combat = {
        "operation": "resolve_activity",
        "payload": {
            "activity_id": "owned-activity",
            "targets": [{"kind": "npc", "id": "local-npc"}],
            "combat_id": "owned-combat",
        },
    }
    assert _decision(engine, "rules.generic", valid_combat).allowed
    for parameters in (
        base,  # An active combat cannot be bypassed by omitting combat_id.
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [],
                "combat_id": "missing-combat",
            },
        },
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [],
                "combat_id": "remote-combat",
            },
        },
        {
            "operation": "resolve_activity",
            "payload": {
                "activity_id": "owned-activity",
                "targets": [{"kind": "character", "id": "ally"}],
                "combat_id": "owned-combat",
            },
        },
        {"operation": "move", "payload": {"combat_id": "missing-combat", "path": [{"x": 1, "y": 0}]}},
        {"operation": "move", "payload": {"combat_id": "remote-combat", "path": [{"x": 1, "y": 0}]}},
    ):
        _unavailable(_decision(engine, "rules.generic", parameters))
    assert _decision(
        engine,
        "rules.generic",
        {"operation": "move", "payload": {"combat_id": "owned-combat", "path": [{"x": 1, "y": 0}]}},
    ).allowed
    assert engine.get_campaign("c")["revision"] == revision + 2


def test_combat_lifecycle_uses_one_actor_scoped_availability_outcome(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "combat-references.sqlite3")
    valid_start = {
        "combat_id": "new-combat",
        "location": "home",
        "participants": [
            {"kind": "character", "id": "hero"},
            {"kind": "npc", "id": "local-npc"},
        ],
    }
    assert _decision(engine, "combat.start", valid_start).code == "PBEM_COMBAT_START_ACTOR_BOUND"
    for parameters in (
        {**valid_start, "location": "remote"},
        {**valid_start, "participants": [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "remote-npc"}]},
        {**valid_start, "participants": [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "missing-npc"}]},
        {**valid_start, "participants": [{"kind": "character", "id": "ally"}, {"kind": "npc", "id": "local-npc"}]},
    ):
        _unavailable(_decision(engine, "combat.start", parameters))

    _start_owned_combat(engine)
    _start_remote_combat(engine)
    for capability_id in ("combat.next", "combat.end"):
        assert _decision(engine, capability_id, {"combat_id": "owned-combat"}).allowed
        _unavailable(_decision(engine, capability_id, {"combat_id": "missing-combat"}))
        _unavailable(_decision(engine, capability_id, {"combat_id": "remote-combat"}))

    reused_hidden = {**valid_start, "combat_id": "remote-combat"}
    _unavailable(_decision(engine, "combat.start", reused_hidden))


def test_visual_cues_are_bound_to_the_controlled_characters_local_scene(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "visual-references.sqlite3")
    _start_owned_combat(engine)
    _start_remote_combat(engine)

    local_scene = _decision(
        engine, "visual.cue", {"trigger_type": "scene_start", "location_id": "home"}
    )
    assert local_scene.code == "PBEM_VISUAL_CUE_ACTOR_SCOPED"
    assert local_scene.effective_parameters["location_id"] == "home"

    local_choice = _decision(
        engine,
        "visual.cue",
        {
            "trigger_type": "event_choice",
            "scene_key": "choice",
            "choice_options": ["Wait"],
        },
    )
    assert local_choice.allowed
    assert local_choice.effective_parameters["location_id"] == "home"

    for parameters in (
        {"trigger_type": "new_location", "location_id": "remote"},
        {"trigger_type": "new_location", "location_id": "missing-location"},
        {"trigger_type": "character_reference", "entity_id": "remote-character"},
        {"trigger_type": "character_reference", "entity_id": "missing-character"},
        {"trigger_type": "npc_reference", "entity_id": "remote-npc"},
        {"trigger_type": "npc_reference", "entity_id": "missing-npc"},
        {"trigger_type": "battle_start", "combat_id": "remote-combat"},
        {"trigger_type": "battle_start", "combat_id": "missing-combat"},
        {
            "trigger_type": "event_choice",
            "scene_key": "remote-choice",
            "choice_options": ["Wait"],
            "location_id": "remote",
        },
    ):
        _unavailable(_decision(engine, "visual.cue", parameters))

    assert _decision(
        engine, "visual.cue", {"trigger_type": "character_reference", "entity_id": "hero"}
    ).allowed
    assert _decision(
        engine, "visual.cue", {"trigger_type": "npc_reference", "entity_id": "local-npc"}
    ).allowed
    assert _decision(
        engine, "visual.cue", {"trigger_type": "battle_start", "combat_id": "owned-combat"}
    ).allowed

    actorless = PBEMPolicy(engine).evaluate(
        "c",
        actor_kind=None,
        actor_id=None,
        capability_id="visual.cue",
        parameters={"trigger_type": "scene_start", "location_id": "home"},
    )
    assert (actorless.decision, actorless.code) == (
        "deny",
        "PBEM_CONTROLLED_CHARACTER_REQUIRED",
    )


def test_public_plan_rejects_unavailable_reference_before_provider_execution(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "router-preflight.sqlite3")
    hp_before = engine.get_npc("c", "remote-npc")["hp"]
    revision_before = engine.get_campaign("c")["revision"]
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[
            {
                "capability": "rules.generic",
                "parameters": {
                    "operation": "resolve_activity",
                    "payload": {
                        "activity_id": "owned-activity",
                        "targets": [{"kind": "npc", "id": "remote-npc"}],
                    },
                },
            }
        ],
        mode="execute",
        idempotency_key="remote-target-preflight",
        enforce_pbem=True,
    )
    assert result["status"] == "failed"
    assert result["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert result["steps"][0]["error"]["stage"] == "availability"
    assert engine.get_npc("c", "remote-npc")["hp"] == hp_before
    assert engine.get_campaign("c")["revision"] == revision_before
