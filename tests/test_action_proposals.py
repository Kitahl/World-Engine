"""Read-only, bounded player action proposal contracts."""

# ruff: noqa: I001  # world_engine must initialize before pytest/sqlite imports.
from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.action_contracts import validate_action
from world_engine.action_proposals import propose_actions
from world_engine.economy import EconomyKernel

import pytest


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Proposal world", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Town Square")
    engine.upsert_location("c", "north-gate", "North Gate")
    engine.upsert_location("c", "far-harbor", "Far Harbor")
    engine.save_location_link("c", "square", "north-gate", 1)
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.upsert_character("c", "other", "Other", location="far-harbor")
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.upsert_npc("c", "guide", "Mira", location="square")
    engine.upsert_npc("c", "merchant", "Oren", location="square")
    engine.upsert_npc("c", "foreign", "Hidden Traveler", location="far-harbor")
    engine.save_item_def("c", "ration", "Ration", base_price=2)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c", "open-stall", "square", "Open Stall",
        owner_kind="npc", owner_id="merchant", visibility="public",
    )
    economy.set_market_item("c", "open-stall", "ration")
    economy.save_market(
        "c", "private-ledger", "square", "Private Ledger",
        owner_kind="npc", owner_id="merchant", visibility="private",
    )
    economy.set_market_item("c", "private-ledger", "ration")
    return engine


def _candidate(result: dict, capability: str) -> list[dict]:
    return [
        item for item in result["candidates"]
        if item["capability"] == capability
    ]


def _database_dump(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return list(db.iterdump())


def test_proposals_do_not_advertise_disabled_capabilities(tmp_path: Path) -> None:
    from world_engine.turn_router import TurnRouter

    engine = _world(tmp_path / "disabled.sqlite3")
    router = TurnRouter(engine)
    disabled = {"actor.move", "npc.dialogue.context", "player.construction.interact"}
    for capability in disabled:
        router.set_capability_enabled("c", capability, False)
    before = _database_dump(engine)
    for text in ("", "construction", "talk", "travel"):
        result = propose_actions(engine, "c", "hero", text, limit=16)
        assert not disabled.intersection(
            item["capability"]
            for key in ("candidates", "discovery_actions")
            for item in result[key]
        )
        assert not {"dialogue", "move"}.intersection(
            item["family"]
            for key in ("missing_inputs", "ambiguous_targets")
            for item in result[key]
        )
    assert _database_dump(engine) == before


def test_unresolved_dialogue_choices_do_not_leak_hidden_npcs(tmp_path: Path) -> None:
    engine = _world(tmp_path / "private_choices.sqlite3")
    for index, stats in enumerate(({"hidden": True}, {"visibility": "private"})):
        engine.upsert_npc(
            "c", f"hidden-choice-{index}", f"SecretChoiceCanary{index}",
            location="square", stats=stats,
        )
    before = _database_dump(engine)
    result = propose_actions(engine, "c", "hero", "talk")
    assert "SecretChoiceCanary" not in repr(result)
    assert "hidden-choice-" not in repr(result)
    assert _database_dump(engine) == before


def test_empty_text_projects_only_bounded_local_public_candidates_without_writes(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "empty.sqlite3")
    before = _database_dump(engine)
    result = propose_actions(engine, "c", "hero", limit=16)
    after = _database_dump(engine)

    assert result["version"] == "WE-ACTION-PROPOSALS-1.3"
    assert result["actor"] == {
        "kind": "character", "id": "hero", "location": "square",
    }
    assert any(
        item["parameters"]["destination"] == "north-gate"
        for item in _candidate(result, "actor.move")
    )
    dialogue_ids = {
        item["parameters"]["npc_id"]
        for item in _candidate(result, "npc.dialogue.context")
    }
    assert dialogue_ids == {"guide", "merchant"}
    assert _candidate(result, "economy.interact") == [
        {
            "label": "Browse Open Stall",
            "capability": "economy.interact",
            "parameters": {"action": "browse", "market_id": "open-stall"},
        }
    ]
    assert _candidate(result, "equipment.interact")[0]["parameters"] == {
        "action": "snapshot"
    }
    discovery = {
        item["capability"]: item["parameters"]
        for item in result["discovery_actions"]
    }
    assert discovery["player.construction.interact"] == {"action": "options"}
    assert discovery["player.crafting.interact"] == {"action": "options"}
    assert discovery["player.organizations.interact"] == {"action": "options"}
    assert discovery["player.possessions.interact"] == {"action": "options"}
    assert discovery["player.survival.interact"] == {"action": "status"}
    assert discovery["player.wilderness.interact"] == {"action": "options"}
    institution_entries = [
        item["parameters"]
        for item in result["discovery_actions"]
        if item["capability"] == "institutions.interact"
    ]
    assert institution_entries == [
        {"action": "mission_offers"},
        {"action": "training_offerings"},
        {"action": "work_offers"},
    ]
    assert all(
        validate_action("institutions.interact", parameters) == parameters
        for parameters in institution_entries
    )
    discovery_pairs = [
        (item["capability"], tuple(sorted(item["parameters"].items())))
        for item in result["discovery_actions"]
    ]
    assert len(discovery_pairs) == len(set(discovery_pairs))
    serialized = repr(result)
    assert "foreign" not in serialized
    assert "Hidden Traveler" not in serialized
    assert "private-ledger" not in serialized
    assert "Private Ledger" not in serialized
    assert after == before


def test_dialogue_and_movement_require_named_unambiguous_local_targets(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "targets.sqlite3")

    dialogue = propose_actions(engine, "c", "hero", "talk to Mira about weather")
    assert dialogue["candidates"] == [
        {
            "label": "Talk with Mira",
            "capability": "npc.dialogue.context",
            "parameters": {"npc_id": "guide", "topic": "weather"},
        }
    ]
    travel = propose_actions(engine, "c", "hero", "travel to North Gate")
    assert travel["candidates"][0]["parameters"] == {
        "destination": "north-gate", "reason": "player travel",
    }

    missing = propose_actions(engine, "c", "hero", "talk")
    assert missing["candidates"] == []
    assert missing["missing_inputs"] == [
        {
            "family": "dialogue",
            "field": "npc_id",
            "choices": [
                {"id": "guide", "label": "Mira"},
                {"id": "merchant", "label": "Oren"},
            ],
        }
    ]

    engine.upsert_npc("c", "second-guide", "Mira", location="square")
    ambiguous = propose_actions(engine, "c", "hero", "talk to Mira")
    assert ambiguous["candidates"] == []
    assert ambiguous["ambiguous_targets"][0]["field"] == "npc_id"
    assert {item["id"] for item in ambiguous["ambiguous_targets"][0]["choices"]} == {
        "guide", "second-guide",
    }


def test_lookaround_and_unknown_verbs_recommend_read_only_context(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "read.sqlite3")
    look = propose_actions(engine, "c", "hero", "look around")
    assert [(c["capability"], c["parameters"]) for c in look["candidates"]] == [
        ("player.interact", {"action": "options"})
    ]
    assert look["recommendation"]["mode"] == "read"
    assert "read-only" in look["recommendation"]["reason"]

    unknown = propose_actions(engine, "c", "hero", "cast omnipotence")
    assert unknown["candidates"] == []
    assert unknown["missing_inputs"] == []
    assert unknown["ambiguous_targets"] == []
    assert unknown["recommendation"]["mode"] == "read"


def test_registered_provider_words_offer_the_contract_declared_read_entry(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "registered.sqlite3")
    construction = propose_actions(engine, "c", "hero", "construction")
    assert construction["recommendation"] is None
    assert _candidate(construction, "player.construction.interact") == [
        {
            "label": "Build and maintain a character-owned physical structure using server-quoted costs.",
            "capability": "player.construction.interact",
            "parameters": {"action": "options"},
        }
    ]
    institution_entries = [
        item["parameters"]
        for item in construction["discovery_actions"]
        if item["capability"] == "institutions.interact"
    ]
    assert institution_entries == [
        {"action": "mission_offers"},
        {"action": "training_offerings"},
        {"action": "work_offers"},
    ]


def test_active_combat_withholds_incompatible_scene_actions(tmp_path: Path) -> None:
    engine = _world(tmp_path / "combat.sqlite3")
    engine.start_combat(
        "c",
        "fight",
        "square",
        [
            {"kind": "character", "id": "hero"},
            {"kind": "npc", "id": "guide"},
        ],
    )
    result = propose_actions(engine, "c", "hero", limit=16)
    capabilities = {item["capability"] for item in result["candidates"]}
    assert "actor.move" not in capabilities
    assert "npc.dialogue.context" not in capabilities
    assert "economy.interact" not in capabilities
    assert "agency.affordance.execute" not in capabilities
    assert "equipment.interact" in capabilities
    assert "population.inspect" not in capabilities
    assert "combat.next" in capabilities


def test_active_save_binding_and_input_bounds_fail_closed(tmp_path: Path) -> None:
    engine = _world(tmp_path / "control.sqlite3")
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="other", activate=True
    )
    with pytest.raises(ActionContractError) as raised:
        propose_actions(engine, "c", "hero")
    assert raised.value.code == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"
    assert raised.value.stage == "authorization"
    with pytest.raises(ValueError, match="player_text exceeds"):
        propose_actions(engine, "c", "other", "x" * 501)
    with pytest.raises(ValueError, match="limit must be"):
        propose_actions(engine, "c", "other", limit=17)
