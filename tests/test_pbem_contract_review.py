from __future__ import annotations

# ruff: noqa: I001 - world_engine must import before pytest/sqlite in this repository.

import importlib
from pathlib import Path
from typing import Any

from world_engine import WorldEngine

import pytest

from world_engine.action_contracts import (
    ACTION_CONTRACT_VERSION,
    PUBLIC_ACTION_CAPABILITIES,
    action_input_schema,
)
from world_engine.action_errors import ActionContractError
from world_engine.turn_router import TurnRouter
from world_engine.world_systems import WorldSystemsKernel


@pytest.fixture
def engine(tmp_path: Path) -> WorldEngine:
    value = WorldEngine(tmp_path / "pbem-contract-review.sqlite3")
    save = value.create_save_slot(
        "PBEM Contract Review",
        campaign_id_hint="c",
        world_time="1492-01-01T08:00:00+00:00",
        idempotency_key="create-review-save",
    )
    assert save["campaign_id"] == "c"
    value.set_simulation_seed("c", 613)
    value.upsert_location("c", "a", "A", region="r")
    value.upsert_location("c", "b", "B", region="r")
    value.upsert_location("c", "isolated", "Isolated", region="r")
    value.save_location_link("c", "a", "b", 1.0)
    value.upsert_character(
        "c",
        "hero",
        "Hero",
        location="a",
        hp=20,
        max_hp=20,
        ac=14,
        abilities={"str": 3, "dex": 2, "wis": 1, "int": 0, "cha": 0},
        proficiency_bonus=2,
    )
    value.ensure_save_slot_for_campaign("c", active_character_id="hero")
    with value._write_db() as db:
        db.execute(
            """INSERT INTO spatial_discoveries(
                   campaign_id,viewer_id,location_id,discovered_at,metadata_json)
               VALUES(?,?,?,?,?)""",
            ("c", "hero", "isolated", value._now(), "{}"),
        )
    value.upsert_npc("c", "guide", "Guide", location="a", hp=10, max_hp=10, ac=10)
    value.save_item_def("c", "bread", "Bread", base_price=5)
    value.economy_dispatch(
        "save_market",
        "c",
        {"market_id": "shop", "location_id": "a", "name": "A Shop"},
    )
    value.economy_dispatch(
        "set_market_item",
        "c",
        {"market_id": "shop", "item_id": "bread", "target_stock": 3},
    )
    value.world_systems_dispatch(
        "save_map",
        "c",
        {
            "map_id": "local_map",
            "name": "Local Map",
            "scope_id": "a",
            "bounds": {
                "min_x": 0,
                "max_x": 1,
                "min_y": 0,
                "max_y": 1,
                "min_z": 0,
                "max_z": 0,
            },
        },
    )
    value.world_systems_dispatch(
        "save_map",
        "c",
        {
            "map_id": "blocked_map",
            "name": "Blocked Map",
            "scope_id": "a",
            "bounds": {
                "min_x": 0,
                "max_x": 1,
                "min_y": 0,
                "max_y": 0,
                "min_z": 0,
                "max_z": 0,
            },
        },
    )
    value.world_systems_dispatch(
        "save_tile",
        "c",
        {
            "map_id": "blocked_map",
            "x": 1,
            "y": 0,
            "z": 0,
            "walkable": False,
        },
    )
    value.ensure_campaign("foreign", "Foreign")
    value.upsert_location("foreign", "foreign_location", "Foreign Location")
    value.save_item_def("foreign", "foreign_item", "Foreign Item", base_price=1)
    value.economy_dispatch(
        "save_market",
        "foreign",
        {
            "market_id": "foreign_market",
            "location_id": "foreign_location",
            "name": "Foreign Market",
        },
    )
    value.world_systems_dispatch(
        "save_map",
        "foreign",
        {
            "map_id": "foreign_map",
            "name": "Foreign Map",
            "scope_id": "foreign_location",
            "bounds": {
                "min_x": 0,
                "max_x": 0,
                "min_y": 0,
                "max_y": 0,
                "min_z": 0,
                "max_z": 0,
            },
        },
    )
    # Warm additive schemas/manifests and the compatibility graph before any
    # state-invariance assertion. Plan/execute calls still write audit records.
    value.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    TurnRouter(value).sync_existing_entities("c")
    return value


def _plan(engine: WorldEngine, intents: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=intents,
        mode="plan",
        idempotency_key=key,
        enforce_pbem=True,
    )


def _execute(engine: WorldEngine, intent: dict[str, Any], key: str) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[intent],
        mode="execute",
        idempotency_key=key,
        enforce_pbem=True,
    )


def _operational_state(engine: WorldEngine) -> dict[str, Any]:
    with engine._db() as db:
        campaign = db.execute(
            "SELECT revision,world_time,weather FROM campaigns WHERE id='c'"
        ).fetchone()
        sim = db.execute(
            "SELECT seed,rng_counter FROM sim_config WHERE campaign_id='c'"
        ).fetchone()
        return {
            "campaign": tuple(campaign),
            "sim": tuple(sim),
            "hero_location": db.execute(
                "SELECT location FROM characters WHERE campaign_id='c' AND id='hero'"
            ).fetchone()[0],
            "events": db.execute(
                "SELECT COUNT(*),COALESCE(MAX(id),0) FROM events WHERE campaign_id='c'"
            ).fetchone(),
            "economy_transactions": db.execute(
                "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
            ).fetchone()[0],
            "population_flows": db.execute(
                "SELECT COUNT(*) FROM population_flows WHERE campaign_id='c'"
            ).fetchone()[0],
            "save_slots": [
                tuple(row)
                for row in db.execute(
                    "SELECT slot_id,campaign_id,active_character_id,status,last_played_at "
                    "FROM save_slots ORDER BY slot_id"
                ).fetchall()
            ],
            "save_selection": [
                tuple(row)
                for row in db.execute(
                    "SELECT singleton_id,active_slot_id FROM save_slot_selection ORDER BY singleton_id"
                ).fetchall()
            ],
            "save_requests": [
                tuple(row)
                for row in db.execute(
                    "SELECT idempotency_key,request_digest,slot_id FROM save_slot_create_requests "
                    "ORDER BY idempotency_key"
                ).fetchall()
            ],
        }


def test_capability_hints_and_executable_schemas_match_public_boundaries(engine: WorldEngine) -> None:
    invalid_intents = [
        {
            "intent_id": "dialogue-advertised-npc",
            "capability": "npc.dialogue.context",
            "parameters": {"npc": "guide", "topic": "Where am I?"},
        },
        {
            "intent_id": "environment-string-target",
            "capability": "environment.interact",
            "parameters": {"action": "inspect", "target": "a"},
        },
        {
            "intent_id": "market-wide-quote",
            "capability": "economy.interact",
            "parameters": {"action": "quote", "market_id": "shop"},
        },
        {
            "intent_id": "hidden-dc-range",
            "capability": "rules.check",
            "parameters": {"modifier": 0, "dc": 0},
        },
    ]
    before = _operational_state(engine)
    with engine._db() as db:
        audit_before = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]
    for intent in invalid_intents:
        with pytest.raises(ActionContractError) as rejected:
            _plan(engine, [intent], f"schema-{intent['intent_id']}")
        assert rejected.value.code == "ACTION_SCHEMA_INVALID"
        assert rejected.value.stage == "schema"
        assert rejected.value.intent_id == intent["intent_id"]
    assert _operational_state(engine) == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0] == audit_before

    valid_intents = [
        {
            "intent_id": "dialogue-canonical-target",
            "capability": "npc.dialogue.context",
            "parameters": {"npc_id": "guide", "topic": "Where am I?"},
        },
        {
            "intent_id": "environment-object-target",
            "capability": "environment.interact",
            "parameters": {"action": "inspect", "target": {"type": "location", "id": "a"}},
        },
        {
            "intent_id": "derived-ability-check",
            "capability": "rules.check",
            "parameters": {"ability": "str"},
        },
    ]
    result = _plan(engine, valid_intents, "contract-convergence")
    assert result["public_boundary_enforced"] is True
    assert result["action_boundary"]["rejections"] == []
    assert result["pbem"]["enforced"] is False
    assert result["pbem"]["decisions"] == []
    assert {
        row["intent_id"] for row in result["capability_plan"]
    } == {row["intent_id"] for row in valid_intents}

    catalog = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    assert catalog["action_contract_version"] == ACTION_CONTRACT_VERSION
    manifests = {row["capability_id"]: row for row in catalog["capabilities"]}
    assert set(manifests) == PUBLIC_ACTION_CAPABILITIES
    assert all(
        manifest["input_schema"] == action_input_schema(capability_id)
        for capability_id, manifest in manifests.items()
    )
    dialogue = manifests["npc.dialogue.context"]
    assert dialogue["requires"] == ["npc_id", "topic?"]
    assert dialogue["metadata"]["target"] == (
        "npc_id of a living, available NPC at the controlled character's current location"
    )
    environment = manifests["environment.interact"]
    assert environment["requires"] == ["action", "target", "source?"]
    assert environment["metadata"]["actions"] == ["inspect", "ignite", "extinguish", "douse"]
    economy = manifests["economy.interact"]
    assert economy["requires"] == ["action", "market_id", "item_id?", "qty?"]
    assert economy["metadata"]["conditional_required"] == {
        "quote": ["item_id"],
        "buy": ["item_id"],
        "sell": ["item_id"],
    }
    rules_check = manifests["rules.check"]
    assert rules_check["requires"] == ["ability?", "skill?", "dc?", "pbem_fpc?"]
    assert rules_check["metadata"]["public_parameters"]["dc"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 30,
        "default_with_ability_or_skill": 10,
    }


def test_dynamic_resource_preflight_differs_by_capability(engine: WorldEngine) -> None:
    before = _operational_state(engine)
    with engine._db() as db:
        audit_before = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]
    local_start = {"map_id": "local_map", "x": 0, "y": 0, "z": 0}
    local_goal = {"map_id": "local_map", "x": 1, "y": 1, "z": 0}
    blocked_start = {"map_id": "blocked_map", "x": 0, "y": 0, "z": 0}
    blocked_goal = {"map_id": "blocked_map", "x": 1, "y": 0, "z": 0}
    with pytest.raises(ActionContractError) as forged_viewer:
        _plan(
            engine,
            [
                {
                    "intent_id": "forged-route-viewer",
                    "capability": "space.route",
                    "parameters": {
                        "start": local_start,
                        "goal": local_goal,
                        "viewer_id": "other",
                    },
                }
            ],
            "forged-route-viewer",
        )
    assert forged_viewer.value.code == "ACTION_SCHEMA_INVALID"
    assert forged_viewer.value.stage == "schema"
    assert forged_viewer.value.intent_id == "forged-route-viewer"
    assert _operational_state(engine) == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0] == audit_before

    intents = [
        {
            "intent_id": "missing-route-goal",
            "capability": "space.route",
            "parameters": {
                "start": local_start,
                "goal": {"map_id": "missing_map", "x": 0, "y": 0, "z": 0},
            },
        },
        {
            "intent_id": "wrong-campaign-route-goal",
            "capability": "space.route",
            "parameters": {
                "start": local_start,
                "goal": {"map_id": "foreign_map", "x": 0, "y": 0, "z": 0},
            },
        },
        {
            "intent_id": "valid-route",
            "capability": "space.route",
            "parameters": {"start": local_start, "goal": local_goal},
        },
        {
            "intent_id": "budget-limited-route",
            "capability": "space.route",
            "parameters": {
                "start": local_start,
                "goal": {"map_id": "local_map", "x": 1, "y": 0, "z": 0},
                "max_expanded": 1,
            },
        },
        {
            "intent_id": "out-of-bounds-route",
            "capability": "space.route",
            "parameters": {
                "start": local_start,
                "goal": {"map_id": "local_map", "x": 2, "y": 0, "z": 0},
            },
        },
        {
            "intent_id": "valid-unreachable-route",
            "capability": "space.route",
            "parameters": {"start": blocked_start, "goal": blocked_goal},
        },
        {
            "intent_id": "missing-market",
            "capability": "economy.interact",
            "parameters": {"action": "browse", "market_id": "missing_market"},
        },
        {
            "intent_id": "wrong-campaign-market",
            "capability": "economy.interact",
            "parameters": {"action": "browse", "market_id": "foreign_market"},
        },
        {
            "intent_id": "valid-market",
            "capability": "economy.interact",
            "parameters": {"action": "browse", "market_id": "shop"},
        },
        {
            "intent_id": "missing-population-location",
            "capability": "population.inspect",
            "parameters": {"location_id": "missing_location"},
        },
        {
            "intent_id": "remote-population-location",
            "capability": "population.inspect",
            "parameters": {"location_id": "b"},
        },
        {
            "intent_id": "default-local-population",
            "capability": "population.inspect",
            "parameters": {},
        },
        {
            "intent_id": "verified-local-population",
            "capability": "population.inspect",
            "parameters": {"location_id": "a"},
        },
        {
            "intent_id": "unreachable-move",
            "capability": "actor.move",
            "parameters": {"destination": "isolated"},
        },
    ]
    result = _plan(engine, intents, "dynamic-resource-preflight")
    assert result["public_boundary_enforced"] is True
    assert result["pbem"]["enforced"] is False
    assert result["pbem"]["decisions"] == []
    assert result["pbem"]["rejected_intents"] == []
    rejections = {
        row["intent_id"]: row for row in result["action_boundary"]["rejections"]
    }

    for intent_id in ("missing-route-goal", "wrong-campaign-route-goal"):
        assert rejections[intent_id]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    for intent_id in (
        "valid-route",
        "budget-limited-route",
        "out-of-bounds-route",
        "valid-unreachable-route",
    ):
        assert intent_id not in rejections

    for intent_id in ("missing-market", "wrong-campaign-market"):
        assert rejections[intent_id]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "valid-market" not in rejections

    for intent_id in ("missing-population-location", "remote-population-location"):
        assert rejections[intent_id]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "default-local-population" not in rejections
    assert "verified-local-population" not in rejections
    assert rejections["unreachable-move"]["error"] == {
        "code": "PBEM_MOVE_ROUTE_UNREACHABLE",
        "stage": "feasibility",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert set(rejections) == {
        "missing-route-goal",
        "wrong-campaign-route-goal",
        "missing-market",
        "wrong-campaign-market",
        "missing-population-location",
        "remote-population-location",
        "unreachable-move",
    }

    provider = WorldSystemsKernel(engine)
    budget_limited = provider.find_path(
        "c", local_start, {"map_id": "local_map", "x": 1, "y": 0, "z": 0},
        max_expanded=1, viewer_kind="character", viewer_id="hero",
    )
    assert budget_limited["found"] is False
    assert budget_limited["path"] == []
    assert budget_limited["cost"] is None
    assert budget_limited["budget_exhausted"] is True
    unreachable = provider.find_path(
        "c", blocked_start, blocked_goal,
        viewer_kind="character", viewer_id="hero",
    )
    assert unreachable["found"] is False
    assert unreachable["path"] == []
    assert unreachable["cost"] is None
    assert unreachable["budget_exhausted"] is False
    with pytest.raises(ValueError, match="route endpoint outside map bounds"):
        provider.find_path(
            "c", local_start,
            {"map_id": "local_map", "x": 2, "y": 0, "z": 0},
            viewer_kind="character", viewer_id="hero",
        )
    assert _operational_state(engine) == before
    with engine._db() as db:
        audit_after = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]
    assert audit_after == audit_before + 1

def test_pathfinder_rejects_invalid_portal_costs(tmp_path: Path) -> None:
    value = WorldEngine(tmp_path / "invalid-portal-cost.sqlite3")
    value.ensure_campaign("c", "Invalid portal cost")
    value.upsert_location("c", "a", "A")
    value.upsert_location("c", "b", "B")
    bounds = {"min_x": 0, "max_x": 0, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0}
    for map_id, location_id in (("a-map", "a"), ("b-map", "b")):
        value.world_systems_dispatch(
            "save_map",
            "c",
            {"map_id": map_id, "name": map_id, "scope_id": location_id, "bounds": bounds},
        )
    value.world_systems_dispatch(
        "save_portal",
        "c",
        {
            "portal_id": "invalid-cost",
            "from_map_id": "a-map",
            "from_pos": [0, 0, 0],
            "to_map_id": "b-map",
            "to_pos": [0, 0, 0],
            "cost": -1,
        },
    )
    with pytest.raises(ValueError, match="portal cost must be finite and non-negative"):
        value.world_systems_dispatch(
            "find_path",
            "c",
            {
                "start": {"map_id": "a-map", "x": 0, "y": 0, "z": 0},
                "goal": {"map_id": "b-map", "x": 0, "y": 0, "z": 0},
            },
        )


def test_execution_rechecks_resources_and_preserves_operational_state(engine: WorldEngine) -> None:
    before = _operational_state(engine)
    with engine._db() as db:
        audit_before = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]

    results = [
        _execute(
            engine,
            {
                "capability": "space.route",
                "parameters": {
                    "start": {"map_id": "local_map", "x": 0, "y": 0, "z": 0},
                    "goal": {"map_id": "missing_map", "x": 0, "y": 0, "z": 0},
                },
            },
            "execute-missing-route",
        ),
        _execute(
            engine,
            {
                "capability": "economy.interact",
                "parameters": {"action": "browse", "market_id": "missing_market"},
            },
            "execute-missing-market",
        ),
        _execute(
            engine,
            {
                "capability": "population.inspect",
                "parameters": {"location_id": "missing_location"},
            },
            "execute-missing-population-location",
        ),
        _execute(
            engine,
            {
                "capability": "actor.move",
                "parameters": {"destination": "isolated"},
            },
            "execute-unreachable-move",
        ),
    ]

    assert results[0]["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert results[1]["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert results[2]["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert all(
        result["steps"][0]["error"]["stage"] == "availability"
        for result in results[:3]
    )
    assert results[3]["steps"][0]["error"] == {
        "code": "PBEM_MOVE_ROUTE_UNREACHABLE",
        "stage": "feasibility",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert _operational_state(engine) == before

    with engine._db() as db:
        audit_after = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]
    assert audit_after == audit_before + len(results)

def test_public_capabilities_catalog_hides_forbidden_operations(
    engine: WorldEngine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient-app.sqlite3"))
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "engine", engine)

    catalog = api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="capabilities"))
    advertised = {row["capability_id"] for row in catalog["capabilities"]}
    assert catalog["catalog_scope"] == "public_player"
    assert {
        "world.state.set",
        "knowledge.fact.assert",
        "entity.relation.write",
        "author.content",
        "narrative.manage",
        "actor.resources",
        "progression.manage",
    }.isdisjoint(advertised)
    assert {"space.route", "economy.interact", "population.inspect"} <= advertised

    with pytest.raises(api.HTTPException) as forbidden:
        api.resolve_turn(
            api.ResolveTurnRequest(
                campaign_id="c",
                actor_kind="character",
                actor_id="hero",
                mode="plan",
                intents=[
                    api.TurnIntentRequest(
                        capability="world.state.set",
                        parameters={
                            "scope_type": "world",
                            "scope_id": "c",
                            "state_key": "forged",
                            "value": True,
                        },
                    )
                ],
            )
        )
    assert forbidden.value.status_code == 403
    assert forbidden.value.detail == "PUBLIC_TURN_CAPABILITY_NOT_ALLOWED"

    before = _operational_state(engine)
    with engine._db() as db:
        audit_before = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]

    def unexpected_pbem(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("PBEM ran before direct-consequence schema rejection")

    monkeypatch.setattr("world_engine.turn_router.PBEMPolicy.evaluate", unexpected_pbem)
    with pytest.raises(ActionContractError) as direct_consequence:
        api.resolve_turn(
            api.ResolveTurnRequest(
                campaign_id="c",
                actor_kind="character",
                actor_id="hero",
                mode="plan",
                intents=[
                    api.TurnIntentRequest(
                        capability="actor.resources",
                        parameters={"resource_delta": {"gold": 999}},
                    )
                ],
            )
        )
    assert direct_consequence.value.code == "ACTION_CAPABILITY_NOT_CONTRACTED"
    assert direct_consequence.value.stage == "schema"
    assert direct_consequence.value.field == "capability"
    assert _operational_state(engine) == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0] == audit_before
