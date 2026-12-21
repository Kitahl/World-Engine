"""Actor-scoped privacy for constructed-interior locations."""

from __future__ import annotations

from pathlib import Path
import json

import pytest

from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references
from world_engine.action_time import ActionTimeError, plan_action_times
from world_engine.agency import AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.pbem import PBEMPolicy
from world_engine.simulation import SimulationKernel


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Interior access", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Town square")
    engine.upsert_location(
        "c",
        "owner_home",
        "Owner home",
        state={
            "constructed_interior": {
                "status": "active",
                "parent_location_id": "square",
                "owner_kind": "character",
                "owner_id": "owner",
            }
        },
    )
    engine.upsert_location("c", "beyond_home", "Back garden")
    engine.upsert_location("c", "changes_during_travel", "Mutable door")
    engine.save_location_link("c", "square", "owner_home", travel_hours=0)
    engine.save_location_link("c", "owner_home", "beyond_home", travel_hours=1)
    engine.save_location_link("c", "square", "changes_during_travel", travel_hours=1)
    engine.upsert_character("c", "owner", "Owner", location="square")
    engine.upsert_character("c", "foreign", "Foreign", location="square")
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,operator_id,
                   inventory_json,schedule_json,state_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                "c", "owner_home_service", "square", "home", "Owner's home", None,
                "[]", "{}",
                engine._dumps(
                    {
                        "visibility": "public",
                        "access": "private_owner",
                        "owner_kind": "character",
                        "owner_id": "owner",
                    }
                ),
                engine._now(),
            ),
        )
    return engine


def _scene(engine: WorldEngine, actor_id: str) -> dict:
    with engine._db() as db:
        agency = AgencyKernel(engine).public_snapshot_db(
            db, "c", "character", actor_id
        )
        return engine._player_scene_projection_db(db, "c", "square", [agency])


def _move_reference(engine: WorldEngine, actor_id: str, destination: str) -> dict:
    return resolve_action_references(
        engine,
        "c",
        actor_kind="character",
        actor_id=actor_id,
        capability_id="actor.move",
        parameters={"destination": destination},
    ).parameters


def test_owner_sees_and_can_enter_private_interior_but_foreign_actor_cannot(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "visibility.sqlite3")

    owner_scene = _scene(engine, "owner")
    foreign_scene = _scene(engine, "foreign")
    assert "owner_home" in {item["destination_id"] for item in owner_scene["exits"]}
    assert "owner_home" not in {
        item["destination_id"] for item in foreign_scene["exits"]
    }
    assert [item["id"] for item in owner_scene["services"]] == [
        "owner_home_service"
    ]
    assert foreign_scene["services"] == []

    assert _move_reference(engine, "owner", "owner_home") == {
        "destination": "owner_home"
    }
    with pytest.raises(ActionContractError) as raised:
        _move_reference(engine, "foreign", "owner_home")
    assert raised.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"

    assert engine.route_locations_for_actor(
        "c", "character", "owner", "square", "owner_home"
    )["reachable"]
    assert not engine.route_locations_for_actor(
        "c", "character", "foreign", "square", "owner_home"
    )["reachable"]


def test_compiled_player_context_is_anchored_to_actor_and_hides_foreign_home(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "compiled-context.sqlite3")

    owner_packet = engine.compile_turn_context(
        "c",
        actor_kind="character",
        actor_id="owner",
        location_id="square",
        max_chars=60_000,
        enforce_action_contracts=True,
    )
    foreign_packet = engine.compile_turn_context(
        "c",
        actor_kind="character",
        actor_id="foreign",
        # A public caller cannot turn an explicit foreign location into a
        # remote-scene oracle. The character's actual location wins.
        location_id="owner_home",
        max_chars=60_000,
        enforce_action_contracts=True,
    )

    owner_text = json.dumps(owner_packet, sort_keys=True)
    foreign_text = json.dumps(foreign_packet, sort_keys=True)
    assert "owner_home" in owner_text
    assert foreign_packet["location_id"] == "square"
    assert "owner_home" not in foreign_text
    assert "owner_home_service" not in foreign_text

    world_graph = next(
        item["payload"]
        for tier in foreign_packet["context"].values()
        for item in tier
        if item["item_id"] == "world:graph"
    )
    assert "metadata" not in world_graph["neighbors"][0]
    assert "owner_home" not in {
        item["location_id"] for item in world_graph["lod_tiers"]
    }


def test_private_interior_cannot_be_used_as_a_foreign_route_transit(tmp_path: Path) -> None:
    engine = _world(tmp_path / "transit.sqlite3")

    # The generic graph remains useful to trusted simulation/admin callers;
    # actor-scoped public routing must not expose this private shortcut.
    assert engine.route_locations("c", "square", "beyond_home")["reachable"]
    assert engine.route_locations_for_actor(
        "c", "character", "owner", "square", "beyond_home"
    )["reachable"]
    assert not engine.route_locations_for_actor(
        "c", "character", "foreign", "square", "beyond_home"
    )["reachable"]

    engine.move_actor(
        "c", "character", "owner", "owner_home", require_reachable=True
    )
    # Leaving is deliberately allowed even if a stale/non-owner character has
    # somehow been placed inside the private child location.
    engine.move_actor("c", "character", "foreign", "owner_home")
    engine.move_actor(
        "c", "character", "foreign", "square", require_reachable=True
    )
    assert engine.get_character("c", "foreign")["location"] == "square"


def test_inactive_interior_is_not_enterable_even_if_a_stale_link_survives(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "inactive.sqlite3")
    with engine._write_db() as db:
        db.execute(
            "UPDATE locations SET state_json=? WHERE campaign_id='c' AND id='owner_home'",
            (
                engine._dumps(
                    {
                        "constructed_interior": {
                            "status": "destroyed",
                            "active": False,
                            "parent_location_id": "square",
                            "owner_kind": "character",
                            "owner_id": "owner",
                        }
                    }
                ),
            ),
        )

    assert not engine.route_locations_for_actor(
        "c", "character", "owner", "square", "owner_home"
    )["reachable"]


def test_planning_and_optional_pbem_feasibility_share_actor_scoped_routes(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "planning.sqlite3")
    intent = {
        "intent_id": "move-home",
        "intent_type": "move",
        "capability_id": "actor.move",
        "parameters": {"destination": "owner_home"},
        "depends_on": [],
        "optional": False,
    }

    owner_plan = plan_action_times(
        engine, "c", "character", "owner", [intent]
    )
    assert owner_plan["entries"][0]["route"]["to"] == "owner_home"
    with pytest.raises(ActionTimeError, match="canonical route"):
        plan_action_times(engine, "c", "character", "foreign", [intent])

    denied = PBEMPolicy(engine).preflight_provider_feasibility(
        "c",
        actor_kind="character",
        actor_id="foreign",
        capability_id="actor.move",
        parameters={"destination": "owner_home"},
    )
    assert (denied.decision, denied.code) == (
        "deny",
        "PBEM_MOVE_ROUTE_UNREACHABLE",
    )


def test_committing_move_rechecks_access_after_time_cascades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _world(tmp_path / "changed-access.sqlite3")
    before = engine.get_campaign("c")["world_time"]
    original_advance = SimulationKernel.advance_db

    def make_destination_private(*args, **kwargs):
        result = original_advance(*args, **kwargs)
        db = args[1]
        db.execute(
            "UPDATE locations SET state_json=? WHERE campaign_id=? AND id=?",
            (
                engine._dumps(
                    {
                        "constructed_interior": {
                            "status": "active",
                            "parent_location_id": "square",
                            "owner_kind": "character",
                            "owner_id": "owner",
                        }
                    }
                ),
                "c",
                "changes_during_travel",
            ),
        )
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", make_destination_private)
    with pytest.raises(ValueError, match="not currently reachable"):
        engine.move_actor(
            "c",
            "character",
            "foreign",
            "changes_during_travel",
            require_reachable=True,
            travel_minutes=1,
        )

    assert engine.get_character("c", "foreign")["location"] == "square"
    assert engine.get_campaign("c")["world_time"] == before
    # The access update happened inside the failed travel transaction too.
    assert engine.get_location("c", "changes_during_travel")["state"] == {}
