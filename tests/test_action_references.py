"""Actor-scoped, non-mutating public action-reference regressions."""

# ruff: noqa: I001  # world_engine must initialize before pytest/sqlite imports.
from __future__ import annotations

from pathlib import Path

from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references
from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine
from world_engine.pbem import PBEMPolicy
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel
from world_engine.world_systems import WorldSystemsKernel

import pytest


def _resolve(engine: WorldEngine, capability_id: str, parameters: dict) -> dict:
    return resolve_action_references(
        engine,
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id=capability_id,
        parameters=parameters,
    ).parameters


def _not_available(engine: WorldEngine, capability_id: str, parameters: dict) -> None:
    with pytest.raises(ActionContractError) as raised:
        _resolve(engine, capability_id, parameters)
    assert raised.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert raised.value.stage == "availability"
    assert raised.value.public_detail() == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Action references", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_location("c", "undiscovered", "Undiscovered")
    engine.save_location_link("c", "home", "remote", travel_hours=1)
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.upsert_character("c", "other", "Other", location="remote")
    engine.upsert_npc("c", "trader", "Trader", location="home")
    engine.upsert_npc("c", "remote-npc", "Remote NPC", location="remote")
    engine.upsert_npc("c", "teacher", "Teacher", location="home", hp=12, max_hp=12)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO spatial_discoveries(
                   campaign_id,viewer_id,location_id,discovered_at,metadata_json)
               VALUES(?,?,?,?,?)""",
            ("c", "hero", "remote", engine._now(), "{}"),
        )

    systems = WorldSystemsKernel(engine)
    bounds = {"min_x": 0, "max_x": 0, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0}
    systems.save_map("c", "home-map", "Home", scope_id="home", bounds=bounds)
    systems.save_map(
        "c", "hidden-map", "Hidden", scope_id="home", bounds=bounds,
        metadata={"visibility": "hidden"},
    )

    engine.save_item_def("c", "ration", "Ration", base_price=1)
    economy = EconomyKernel(engine)
    economy.save_market("c", "home-market", "home", "Home market", owner_kind="npc", owner_id="trader", visibility="public")
    economy.set_market_item("c", "home-market", "ration")
    economy.save_market("c", "private-market", "home", "Private market", owner_kind="npc", owner_id="trader", visibility="private")
    economy.set_market_item("c", "private-market", "ration")

    rules = RulesKernel(engine)
    rules.define_object("c", "rope-craft", "Rope craft", "other")
    rules.grant_object("c", "npc", "teacher", "rope-craft")
    TrainingKernel(engine).save_offering(
        "c", "rope-course", educator_id="teacher", location_id="home",
        rule_object_id="rope-craft", required_minutes=120, session_minutes=60,
        price=1, currency_key="gold", waiver_policy_id="bursary",
        waiver_source_id="fixture", waiver_reason="fixture waiver",
    )
    return engine


def _database_dump(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return list(db.iterdump())


def test_reference_resolution_is_actor_scoped_and_non_mutating(tmp_path: Path) -> None:
    engine = _world(tmp_path / "references.sqlite3")
    before = _database_dump(engine)
    economy_parameters = {
        "action": "quote", "market_id": "home-market", "item_id": "ration", "qty": 0.5,
    }
    assert _resolve(engine, "economy.interact", economy_parameters) == economy_parameters
    assert _resolve(engine, "actor.move", {"destination": "remote"}) == {"destination": "remote"}
    assert _resolve(engine, "npc.dialogue.context", {"npc_id": "trader"}) == {"npc_id": "trader"}
    assert _resolve(
        engine,
        "institutions.interact",
        {"action": "start_teaching", "offering_id": "rope-course", "payment_mode": "paid"},
    )["offering_id"] == "rope-course"
    assert _resolve(engine, "population.inspect", {"limit": 5}) == {
        "location_id": "home", "limit": 5,
    }
    assert _resolve(
        engine,
        "environment.interact",
        {"action": "inspect", "target": {"type": "location", "id": "home"}},
    )["target"]["id"] == "home"
    assert _database_dump(engine) == before


def test_forged_hidden_remote_and_stale_references_share_not_available(tmp_path: Path) -> None:
    engine = _world(tmp_path / "unavailable.sqlite3")
    route = {
        "start": {"map_id": "home-map", "x": 0, "y": 0, "z": 0},
        "goal": {"map_id": "hidden-map", "x": 0, "y": 0, "z": 0},
        "max_expanded": 50_000,
        "allow_diagonal": False,
    }
    _not_available(engine, "space.route", route)
    _not_available(engine, "npc.dialogue.context", {"npc_id": "remote-npc"})
    _not_available(engine, "actor.move", {"destination": "undiscovered"})
    _not_available(engine, "actor.move", {"destination": "not-a-location"})
    _not_available(
        engine,
        "economy.interact",
        {"action": "quote", "market_id": "private-market", "item_id": "ration", "qty": 1.0},
    )
    _not_available(
        engine,
        "economy.interact",
        {"action": "quote", "market_id": "home-market", "item_id": "forged-item", "qty": 1.0},
    )
    _not_available(
        engine,
        "agency.affordance.execute",
        {"affordance_id": "forged-affordance"},
    )

    engine.move_actor("c", "character", "hero", "remote")
    _not_available(
        engine,
        "institutions.interact",
        {"action": "start_teaching", "offering_id": "rope-course", "payment_mode": "paid"},
    )

    engine.move_actor("c", "character", "hero", "home")
    assert _resolve(
        engine,
        "economy.interact",
        {"action": "quote", "market_id": "home-market", "item_id": "ration", "qty": 1.0},
    )["item_id"] == "ration"

    with engine._write_db() as db:
        db.execute(
            "UPDATE economy_market_items SET enabled=0 WHERE campaign_id=? AND market_id=? AND item_id=?",
            ("c", "home-market", "ration"),
        )
    _not_available(
        engine,
        "economy.interact",
        {"action": "quote", "market_id": "home-market", "item_id": "ration", "qty": 1.0},
    )


def test_public_scene_exit_authorizes_a_first_journey_only(tmp_path: Path) -> None:
    engine = _world(tmp_path / "first-journey.sqlite3")
    with engine._write_db() as db:
        db.execute(
            """DELETE FROM spatial_discoveries
               WHERE campaign_id=? AND viewer_id=? AND location_id=?""",
            ("c", "hero", "remote"),
        )

    exits = engine.get_world_context("c", "home")["player_scene"]["exits"]
    assert [exit_["destination_id"] for exit_ in exits] == ["remote"]
    assert _resolve(engine, "actor.move", {"destination": "remote"}) == {
        "destination": "remote"
    }
    _not_available(engine, "actor.move", {"destination": "undiscovered"})


def test_active_save_slot_binds_public_pbem_to_its_character(tmp_path: Path) -> None:
    engine = _world(tmp_path / "save-binding.sqlite3")
    policy = PBEMPolicy(engine)
    move = {"destination": "remote"}

    # Old standalone engine fixtures have no save-slot principal and retain
    # their historical direct-PBEM behavior.
    assert policy.evaluate(
        "c", actor_kind="character", actor_id="other", capability_id="actor.move", parameters=move
    ).allowed

    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    forged = policy.evaluate(
        "c", actor_kind="character", actor_id="other", capability_id="actor.move", parameters=move
    )
    assert (forged.decision, forged.code) == ("deny", "PBEM_ACTIVE_SAVE_CHARACTER_MISMATCH")
    assert forged.public()["error"] == {
        "code": "PBEM_ACTIVE_SAVE_CHARACTER_MISMATCH",
        "stage": "authorization",
        "retryable": False,
        "recovery": {"action": "correct_request_from_current_contract"},
    }
    assert policy.evaluate(
        "c", actor_kind="character", actor_id="hero", capability_id="actor.move", parameters=move
    ).allowed


def test_provider_feasibility_is_a_separate_move_route_stage(tmp_path: Path) -> None:
    engine = _world(tmp_path / "provider-feasibility.sqlite3")
    policy = PBEMPolicy(engine)
    allowed = policy.evaluate(
        "c", actor_kind="character", actor_id="hero", capability_id="actor.move", parameters={"destination": "remote"}
    )
    assert allowed.code == "PBEM_ACTOR_BOUND_MOVE"
    assert policy.preflight_provider_feasibility(
        "c", actor_kind="character", actor_id="hero", capability_id="actor.move", parameters=allowed.effective_parameters
    ).code == "PBEM_MOVE_ROUTE_REACHABLE"
    denied = policy.preflight_provider_feasibility(
        "c", actor_kind="character", actor_id="hero", capability_id="actor.move", parameters={"destination": "undiscovered"}
    )
    assert (denied.decision, denied.code) == ("deny", "PBEM_MOVE_ROUTE_UNREACHABLE")
    assert denied.public()["error"] == {
        "code": "PBEM_MOVE_ROUTE_UNREACHABLE",
        "stage": "feasibility",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
