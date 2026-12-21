from __future__ import annotations

import json

from scripts import headless_player_v511 as player
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.narrative import NarrativeKernel
from world_engine.population import PopulationKernel
from world_engine.world_systems import WorldSystemsKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "market-dialogue.sqlite3")
    engine.ensure_campaign("c", "Market dialogue QA")
    engine.upsert_location("c", "town", "Town", region="local")
    engine.upsert_location("c", "remote", "Remote", region="foreign")
    engine.upsert_character("c", "hero", "Hero", location="town")
    return engine


def _install_investigation_affordance(engine: WorldEngine) -> str:
    MechanismKernel(engine).save_operator(
        "c",
        {
            "id": "qa__operator_investigate",
            "name": "Investigate local concerns",
            "bindings": {"actor": {"kinds": ["character", "npc"]}},
            "effects": [
                {
                    "op": "world_state.set",
                    "key": "qa_investigated",
                    "value": True,
                    "reason": "procedural agency investigation",
                }
            ],
            "planning_effects": {"qa_investigated": True},
            "base_utility": 0.25,
            "cost_hours": 2.0,
            "tags": ["procedural", "qa", "agency"],
            "metadata": {"generated_namespace": "qa"},
        },
    )
    AgencyKernel(engine).save_affordance(
        "c",
        "qa__affordance_investigate_01",
        "qa__operator_investigate",
        source_kind="location",
        source_id="town",
        location_id="town",
        visibility="public",
        actor_kinds=["character", "npc"],
        permission={"max_travel_hours": 24.0},
        base_utility=0.25,
        value_modifiers={"curiosity": 0.2, "duty": 0.1},
        metadata={"generated_namespace": "qa"},
    )
    return "qa__affordance_investigate_01"


def test_generated_public_market_counts_as_service_and_is_a_scene_service(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    population = PopulationKernel(engine)
    economy = EconomyKernel(engine)
    engine.world_systems_dispatch(
        "set_population",
        "c",
        {"location_id": "town", "population": 300, "food_capacity": 300},
    )
    population.save_settlement(
        "c", "town", housing_capacity=300, water_capacity=300
    )
    engine.save_item_def("c", "grain", "Grain", base_price=3)
    economy.save_market(
        "c",
        "generated-market",
        "town",
        "Generated Market",
        state={
            "generated_namespace": "qa",
            "private_canary": "LOCAL_MARKET_PRIVATE_CANARY",
        },
    )
    economy.set_market_item("c", "generated-market", "grain", target_stock=91)
    engine.set_inventory_item("c", "location", "town", "grain", 37)
    economy.save_market(
        "c", "private-market", "town", "PRIVATE_MARKET_CANARY", visibility="private"
    )
    economy.save_market(
        "c", "inactive-market", "town", "INACTIVE_MARKET_CANARY", active=False
    )
    economy.save_market(
        "c", "remote-market", "remote", "REMOTE_MARKET_CANARY"
    )

    engine.population_dispatch("refresh", "c", {})

    with engine._db() as db:
        capacity = db.execute(
            """SELECT available_capacity,gap FROM settlement_service_needs
               WHERE campaign_id='c' AND location_id='town'
                 AND service_kind='food_market'"""
        ).fetchone()
        assert capacity is not None
        assert float(capacity["available_capacity"]) == 1.0
        assert float(capacity["gap"]) == 0.0
        assert db.execute(
            "SELECT COUNT(*) FROM town_services WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM settlement_capacity_contributions WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    scene = engine.get_world_context("c", "town")["player_scene"]
    assert scene["services"] == [
        {
            "id": "generated-market",
            "kind": "food_market",
            "name": "Generated Market",
            "available": True,
            "authority": "public_economy_market",
        }
    ]
    assert scene["buildings"] == []
    assert set(scene["services"][0]) == {
        "id",
        "kind",
        "name",
        "available",
        "authority",
    }
    encoded = json.dumps(scene, sort_keys=True)
    for forbidden in (
        "LOCAL_MARKET_PRIVATE_CANARY",
        "PRIVATE_MARKET_CANARY",
        "INACTIVE_MARKET_CANARY",
        "REMOTE_MARKET_CANARY",
    ):
        assert forbidden not in encoded
    service_encoded = json.dumps(scene["services"], sort_keys=True)
    for forbidden in (
        "target_stock",
        "stock",
        "price",
        "construction",
        "receipt",
    ):
        assert forbidden not in service_encoded


def test_dialogue_gets_separate_bounded_public_local_infrastructure_only(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "local", "Local Speaker", location="town")
    engine.upsert_npc("c", "foreign", "Foreign Speaker", location="remote")
    economy = EconomyKernel(engine)
    systems = WorldSystemsKernel(engine)
    for index in range(13):
        economy.save_market(
            "c", f"public-market-{index:02d}", "town", f"Public Market {index:02d}"
        )
        systems.save_service(
            "c",
            f"public-service-{index:02d}",
            "town",
            "healer",
            f"Public Service {index:02d}",
            state={"active": True},
        )
    economy.save_market(
        "c", "private-market", "town", "DIALOGUE_PRIVATE_MARKET_CANARY", visibility="private"
    )
    economy.save_market(
        "c", "inactive-market", "town", "DIALOGUE_INACTIVE_MARKET_CANARY", active=False
    )
    economy.save_market(
        "c", "foreign-market", "remote", "DIALOGUE_FOREIGN_MARKET_CANARY"
    )
    systems.save_service(
        "c",
        "private-service",
        "town",
        "guard",
        "DIALOGUE_PRIVATE_SERVICE_CANARY",
        state={"visibility": "private", "active": True},
    )
    systems.save_service(
        "c",
        "inactive-service",
        "town",
        "guard",
        "DIALOGUE_INACTIVE_SERVICE_CANARY",
        state={"active": False},
    )
    systems.save_service(
        "c", "foreign-service", "remote", "guard", "DIALOGUE_FOREIGN_SERVICE_CANARY"
    )
    fact = engine.turn_router_dispatch(
        "assert_fact",
        "c",
        {
            "subject": "location:town",
            "predicate": "road.status",
            "object_value": "open",
        },
    )
    engine.turn_router_dispatch(
        "set_belief",
        "c",
        {
            "believer": "npc:local",
            "fact_id": fact["fact_id"],
            "belief_value": "open",
            "confidence": 0.9,
        },
    )

    plan = NarrativeKernel(engine).plan_dialogue(
        "c",
        "local",
        listener_kind="character",
        listener_id="hero",
        topic="town",
        hint={"facts_to_reveal": [fact["fact_id"]]},
    )

    infrastructure = plan["public_local_infrastructure"]
    assert infrastructure["location_id"] == "town"
    assert len(infrastructure["markets"]) == 12
    assert len(infrastructure["services"]) == 12
    assert infrastructure["truncated"] == {"markets": True, "services": True}
    assert all(item["location_id"] == "town" for item in infrastructure["markets"])
    assert all(item["location_id"] == "town" for item in infrastructure["services"])
    assert {item["kind"] for item in infrastructure["markets"]} == {"food_market"}
    assert [item["fact_id"] for item in plan["facts_authorized_to_reveal"]] == [
        fact["fact_id"]
    ]
    assert plan["facts_to_reveal"] == [fact["fact_id"]]
    assert all("fact_id" not in item for item in infrastructure["markets"])
    assert all("fact_id" not in item for item in infrastructure["services"])
    encoded = json.dumps(infrastructure, sort_keys=True)
    for forbidden in (
        "DIALOGUE_PRIVATE_MARKET_CANARY",
        "DIALOGUE_INACTIVE_MARKET_CANARY",
        "DIALOGUE_FOREIGN_MARKET_CANARY",
        "DIALOGUE_PRIVATE_SERVICE_CANARY",
        "DIALOGUE_INACTIVE_SERVICE_CANARY",
        "DIALOGUE_FOREIGN_SERVICE_CANARY",
    ):
        assert forbidden not in encoded

    foreign_plan = NarrativeKernel(engine).plan_dialogue(
        "c",
        "foreign",
        listener_kind="character",
        listener_id="hero",
        topic="remote",
    )
    assert foreign_plan["public_local_infrastructure"] is None


def test_investigation_and_headless_result_share_the_closed_local_read_model(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    affordance_id = _install_investigation_affordance(engine)
    economy = EconomyKernel(engine)
    systems = WorldSystemsKernel(engine)
    economy.save_market("c", "open-market", "town", "Open Market")
    economy.save_market(
        "c", "hidden-market", "town", "INVESTIGATION_PRIVATE_MARKET", visibility="private"
    )
    economy.save_market(
        "c", "far-market", "remote", "INVESTIGATION_FOREIGN_MARKET"
    )
    systems.save_service("c", "open-clinic", "town", "healer", "Open Clinic")
    systems.save_service(
        "c",
        "hidden-clinic",
        "town",
        "healer",
        "INVESTIGATION_PRIVATE_SERVICE",
        state={"hidden": True},
    )
    systems.save_service(
        "c", "far-clinic", "remote", "healer", "INVESTIGATION_FOREIGN_SERVICE"
    )

    raw = AgencyKernel(engine).execute_public_affordance(
        "c",
        "character",
        "hero",
        affordance_id,
        server_execution_key="qa-investigation",
    )

    assert raw["discovery"]["markets"] == [
        {
            "id": "open-market",
            "kind": "food_market",
            "name": "Open Market",
            "location_id": "town",
        }
    ]
    assert raw["discovery"]["services"] == [
        {
            "id": "open-clinic",
            "kind": "healer",
            "name": "Open Clinic",
            "location_id": "town",
        }
    ]
    assert "service_needs" not in raw["discovery"]
    raw["discovery"]["markets"][0]["price"] = 999
    raw["discovery"]["services"][0]["private_note"] = "HEADLESS_PRIVATE_CANARY"
    projected = player._project_turn(
        {
            "steps": [
                {
                    "intent_id": "investigate",
                    "capability_id": "agency.affordance.execute",
                    "status": "completed",
                    "result": raw,
                }
            ]
        }
    )
    step = projected["steps"][0]
    assert step["mechanical_result"] == {"success": True}
    assert step["investigation_result"] == {
        "contract_version": "WE-INVESTIGATION-RESULT-1.0",
        "location_id": "town",
        "location_name": "Town",
        "markets": [
            {"id": "open-market", "name": "Open Market", "kind": "food_market"}
        ],
        "services": [
            {"id": "open-clinic", "name": "Open Clinic", "kind": "healer"}
        ],
        "discovered_count": 0,
        "observed_count": 2,
        "outcome": "no_new_discoveries",
    }
    encoded = json.dumps(step, sort_keys=True)
    for forbidden in (
        "INVESTIGATION_PRIVATE_MARKET",
        "INVESTIGATION_FOREIGN_MARKET",
        "INVESTIGATION_PRIVATE_SERVICE",
        "INVESTIGATION_FOREIGN_SERVICE",
        "HEADLESS_PRIVATE_CANARY",
        "price",
        "service_needs",
    ):
        assert forbidden not in encoded
