from __future__ import annotations

import json
from datetime import datetime

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.living_defaults import new_game_demographics
from world_engine.procedural import (
    ProceduralWorldGenerator,
    repair_generated_interactions_db,
)
from world_engine.public_infrastructure import public_local_infrastructure_db
from world_engine.world_systems import WorldSystemsKernel

CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 3,
    "quest_count": 1,
}
SETTING = {
    "locations": [
        {"name": "Thornwake", "description": "A village on the old road."},
        {
            "name": "Saint Orra's Roadhouse",
            "description": "A roadside inn used by travelers.",
        },
        {
            "name": "Hollow Lantern Mine",
            "description": "A remote working mine in the hills.",
        },
    ]
}


def _generated() -> dict:
    return ProceduralWorldGenerator().generate(
        "service-seed",
        CONFIG,
        namespace="probe",
        setting_spec=SETTING,
        demographic_profile=new_game_demographics(),
    )


def test_generation_seeds_local_people_market_providers_and_bounded_lodging() -> None:
    first = _generated()
    second = _generated()
    assert first == second

    payload = first["payload"]
    npcs_by_location: dict[str, list[dict]] = {}
    for npc in payload["npcs"]:
        npcs_by_location.setdefault(str(npc["location"]), []).append(npc)
    assert set(npcs_by_location) == {
        "probe__location_01",
        "probe__location_02",
        "probe__location_03",
    }
    assert len(payload["npcs"]) == 5

    for market in payload["economy_markets"]:
        assert market["owner_kind"] == "location"
        assert market["owner_id"] == market["location_id"]
        provider_id = market["state"]["provider_npc_id"]
        assert provider_id in {
            npc["id"] for npc in npcs_by_location[market["location_id"]]
        }
    assert all(
        row["owner_kind"] == "location"
        for row in payload["economy_inventories"]
        if row["owner_id"].startswith("probe__location_")
    )
    assert all(
        row["owner_kind"] == "location"
        for row in payload["economy_balances"]
        if row["owner_id"].startswith("probe__location_")
    )

    lodging = payload["town_services"]
    assert [row["location_id"] for row in lodging] == [
        "probe__location_01",
        "probe__location_02",
    ]
    assert all(row["kind"] == "lodging" for row in lodging)
    for service in lodging:
        state = service["state"]
        provider_id = state["provider_npc_id"]
        assert service["operator_id"] == provider_id
        assert state["lodging"]["credit_owner"] == {
            "kind": "npc",
            "id": provider_id,
        }
        assert state["lodging"]["price"] > 0
        assert 1 <= state["lodging"]["capacity"] <= 12
        assert state["lodging"]["reservations"] == []
        assert state["lodging"]["duration_minutes"] == 480
        assert state["building"]["access"] == "public"
    assert "Hollow Lantern Mine" not in json.dumps(lodging)


def test_generation_preserves_authored_roles_when_selecting_service_providers() -> None:
    setting = dict(SETTING)
    setting["npcs"] = [
        {"name": "Edda Rook", "description": "The settlement marshal."},
        {
            "name": "Harl Kest",
            "description": "A caravan trader who handles market goods.",
        },
    ]
    generated = ProceduralWorldGenerator().generate(
        "service-seed",
        CONFIG,
        namespace="roles",
        setting_spec=setting,
        demographic_profile=new_game_demographics(),
    )["payload"]
    markets = {row["location_id"]: row for row in generated["economy_markets"]}
    lodging = {row["location_id"]: row for row in generated["town_services"]}

    # A lexically earlier local marshal is not silently recast as a merchant.
    assert markets["roles__location_01"]["state"]["provider_npc_id"] == (
        "roles__npc_provider_01"
    )
    # The authored caravan role does support market service, but not innkeeping.
    assert markets["roles__location_02"]["state"]["provider_npc_id"] == (
        "roles__npc_02"
    )
    assert lodging["roles__location_02"]["operator_id"] == (
        "roles__npc_provider_02"
    )


def test_fresh_generated_services_validate_promote_and_reach_public_scene(
    tmp_path,
) -> None:
    engine = WorldEngine(tmp_path / "promoted-services.sqlite3")
    engine.ensure_campaign("c", "Promoted services")
    engine.stage_generated_world(
        "c",
        "current",
        "service-seed",
        CONFIG,
        namespace="probe",
        setting_spec=SETTING,
        demographic_profile=new_game_demographics(),
    )
    validation = engine.author_validate("c", "current")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "current", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", "current")["status"] == "promoted"

    with engine._db() as db:
        service = db.execute(
            """SELECT operator_id,state_json FROM town_services
               WHERE campaign_id='c' AND id='probe__lodging_01'"""
        ).fetchone()
        assert service is not None
        state = engine._loads(service["state_json"])
        assert state["provider_npc_id"] == service["operator_id"]
        assert state["lodging"]["reservations"] == []
        market = db.execute(
            """SELECT owner_kind,owner_id,state_json FROM economy_markets
               WHERE campaign_id='c' AND id='probe__market_01'"""
        ).fetchone()
        assert market["owner_kind"] == "location"
        assert market["owner_id"] == "probe__location_01"
        assert engine._loads(market["state_json"])["provider_npc_id"] == service[
            "operator_id"
        ]

    scene = engine.get_world_context("c", "probe__location_01")["player_scene"]
    lodging = next(
        row for row in scene["services"] if row["id"] == "probe__lodging_01"
    )
    assert lodging["provider"]["id"] == service["operator_id"]
    assert lodging["lodging"]["available_capacity"] > 0
    assert any(
        candidate.get("parameters")
        == {"action": "rent_lodging", "service_id": "probe__lodging_01"}
        for candidate in scene["actor_scenes"][0]["action_candidates"]
    )

    character_id = "probe__character_start"
    provider_id = str(service["operator_id"])
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id=character_id, activate=True
    )
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)

    def balance(owner_kind: str, owner_id: str) -> float:
        with engine._db() as db:
            row = db.execute(
                """SELECT amount FROM owner_balances
                   WHERE campaign_id='c' AND owner_kind=? AND owner_id=?
                   AND currency_key='gp'""",
                (owner_kind, owner_id),
            ).fetchone()
        return float(row["amount"]) if row is not None else 0.0

    before_time = engine.get_campaign("c")["world_time"]
    before_character_gp = balance("character", character_id)
    before_provider_gp = balance("npc", provider_id)
    price = float(state["lodging"]["price"])
    rented = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        mode="execute",
        intents=[
            {
                "capability": "player.interact",
                "parameters": {
                    "action": "rent_lodging",
                    "service_id": "probe__lodging_01",
                },
            }
        ],
        enforce_pbem=True,
        idempotency_key="generated-lodging-rental",
    )
    assert rented["status"] == "completed", rented
    assert rented["steps"][0]["result"]["success"] is True
    assert balance("character", character_id) == before_character_gp - price
    assert balance("npc", provider_id) == before_provider_gp + price
    assert (
        datetime.fromisoformat(engine.get_campaign("c")["world_time"])
        - datetime.fromisoformat(before_time)
    ).total_seconds() == 480 * 60

    updated_scene = engine.get_world_context("c", "probe__location_01")[
        "player_scene"
    ]
    updated_lodging = next(
        row
        for row in updated_scene["services"]
        if row["id"] == "probe__lodging_01"
    )
    # The receipt records occupancy at check-in; this public turn also advances
    # the complete stay, so the following scene is already at checkout.
    assert rented["steps"][0]["result"]["occupancy"] == 1
    assert rented["steps"][0]["result"]["ends_at"] == engine.get_campaign("c")["world_time"]
    assert updated_lodging["lodging"]["available_capacity"] == lodging["lodging"]["available_capacity"]


def _scene_engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "services.sqlite3")
    engine.ensure_campaign("c", "Local services")
    engine.upsert_location("c", "town", "Town", region="local")
    engine.upsert_location("c", "remote", "Remote", region="foreign")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_npc("c", "keeper", "Local Keeper", location="town", hp=8, max_hp=8)
    engine.upsert_npc("c", "foreign", "Foreign Keeper", location="remote", hp=8, max_hp=8)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c",
        "market",
        "town",
        "Town Market",
        state={
            "provider_npc_id": "keeper",
            "private_note": "MARKET_PRIVATE_CANARY",
        },
    )
    economy.save_market(
        "c",
        "bad-market",
        "town",
        "Unstaffed Market",
        state={"provider_npc_id": "foreign"},
    )
    WorldSystemsKernel(engine).save_service(
        "c",
        "inn",
        "town",
        "lodging",
        "Town Inn",
        operator_id="keeper",
        state={
            "active": True,
            "visibility": "public",
            "provider_npc_id": "keeper",
            "private_note": "SERVICE_PRIVATE_CANARY",
            "lodging": {
                "price": 2.5,
                "currency_key": "gp",
                "capacity": 4,
                "reservations": [{"character_id": "other", "until": "tomorrow"}],
                "duration_minutes": 480,
                "credit_owner": {"kind": "npc", "id": "keeper"},
                "private_note": "LODGING_PRIVATE_CANARY",
            },
            "building": {
                "kind": "lodging",
                "access": "public",
                "description": "The public entrance to Town Inn.",
                "private_note": "BUILDING_PRIVATE_CANARY",
            },
        },
    )
    return engine


def test_public_scene_exposes_only_valid_local_providers_lodging_and_actions(
    tmp_path,
) -> None:
    engine = _scene_engine(tmp_path)
    with engine._db() as db:
        infrastructure = public_local_infrastructure_db(engine, db, "c", "town")

    market = next(row for row in infrastructure["markets"] if row["id"] == "market")
    assert market["provider"] == {
        "kind": "npc",
        "id": "keeper",
        "name": "Local Keeper",
    }
    bad_market = next(
        row for row in infrastructure["markets"] if row["id"] == "bad-market"
    )
    assert "provider" not in bad_market
    service = infrastructure["services"][0]
    assert service["provider"] == market["provider"]
    assert service["lodging"] == {
        "price": 2.5,
        "currency_key": "gp",
        "capacity": 4,
        "available_capacity": 3,
        "duration_minutes": 480,
    }
    assert service["building"] == {
        "kind": "lodging",
        "access": "public",
        "description": "The public entrance to Town Inn.",
        "interior_location_id": service["building"]["interior_location_id"],
    }
    interior_id = service["building"]["interior_location_id"]
    assert interior_id.startswith("constructed-interior:")
    encoded = json.dumps(infrastructure, sort_keys=True)
    for canary in (
        "MARKET_PRIVATE_CANARY",
        "SERVICE_PRIVATE_CANARY",
        "LODGING_PRIVATE_CANARY",
        "BUILDING_PRIVATE_CANARY",
    ):
        assert canary not in encoded

    scene = engine.get_world_context("c", "town")["player_scene"]
    assert next(row for row in scene["services"] if row["id"] == "inn")[
        "lodging"
    ]["available_capacity"] == 3
    building = next(row for row in scene["buildings"] if row["id"] == "inn")
    assert building["authority"] == "registered_service_access_point"
    assert building["description"] == "The public entrance to Town Inn."
    assert building["interior_location_id"] == interior_id
    exits = {row["destination_id"] for row in scene["exits"]}
    assert interior_id in exits
    candidates = scene["actor_scenes"][0]["action_candidates"]
    dialogue = next(
        row
        for row in candidates
        if row.get("basis") == "registered_local_provider"
        and row["parameters"].get("topic") == "Ask about Town Inn"
    )
    assert dialogue["capability"] == "npc.dialogue.context"
    assert dialogue["parameters"] == {
        "npc_id": "keeper",
        "topic": "Ask about Town Inn",
    }
    rental = next(
        row for row in candidates if row.get("basis") == "registered_lodging_service"
    )
    assert rental["capability"] == "player.interact"
    assert rental["parameters"] == {"action": "rent_lodging", "service_id": "inn"}
    assert rental["quote"] == {
        "price": 2.5,
        "currency_key": "gp",
        "duration_minutes": 480,
    }


def test_registered_service_closure_evacuates_and_reopen_restores_interior(
    tmp_path,
) -> None:
    engine = _scene_engine(tmp_path)
    systems = WorldSystemsKernel(engine)
    with engine._db() as db:
        row = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='inn'"
        ).fetchone()
        active_state = engine._loads(row["state_json"])
    interior_id = active_state["building"]["interior_location_id"]
    engine.upsert_npc("c", "guest", "Guest", location=interior_id)

    closed_state = dict(active_state)
    closed_state["active"] = False
    systems.save_service("c", "inn", "town", "lodging", "Town Inn", state=closed_state)
    interior_state = engine.get_location("c", interior_id)["state"][
        "constructed_interior"
    ]
    assert interior_state["status"] == "inactive"
    assert interior_state["active"] is False
    assert engine.get_npc("c", "guest")["location"] == "town"
    assert not any(
        interior_id in {row["from_id"], row["to_id"]}
        for row in engine.get_location_links("c")
    )

    reopened_state = dict(active_state)
    reopened_state["active"] = True
    reopened_state["building"] = {
        key: value
        for key, value in reopened_state["building"].items()
        if key not in {"interior_location_id", "interior_receipt_id"}
    }
    systems.save_service("c", "inn", "town", "lodging", "Town Inn", state=reopened_state)
    assert engine.get_location("c", interior_id)["state"]["constructed_interior"][
        "active"
    ] is True
    assert sum(
        interior_id in {row["from_id"], row["to_id"]}
        for row in engine.get_location_links("c")
    ) == 2


def test_private_registered_service_interior_is_owner_only(tmp_path) -> None:
    engine = _scene_engine(tmp_path)
    engine.upsert_character("c", "owner", "Owner", location="town")
    engine.upsert_character("c", "intruder", "Intruder", location="town")
    WorldSystemsKernel(engine).save_service(
        "c",
        "private-workshop",
        "town",
        "workshop",
        "Private Workshop",
        state={
            "active": True,
            "building": {
                "kind": "workshop",
                "access": "private_owner",
                "owner_kind": "character",
                "owner_id": "owner",
                "description": "A locked private workshop.",
            },
        },
    )
    with engine._db() as db:
        service = db.execute(
            """SELECT state_json FROM town_services
               WHERE campaign_id='c' AND id='private-workshop'"""
        ).fetchone()
        interior_id = engine._loads(service["state_json"])["building"][
            "interior_location_id"
        ]
        assert engine._actor_can_enter_location_db(
            db, "c", "character", "owner", interior_id
        )
        assert not engine._actor_can_enter_location_db(
            db, "c", "character", "intruder", interior_id
        )
        infrastructure = public_local_infrastructure_db(engine, db, "c", "town")
    private_service = next(
        row for row in infrastructure["services"] if row["id"] == "private-workshop"
    )
    assert "building" not in private_service


def test_malformed_legacy_service_building_does_not_block_database_open(tmp_path) -> None:
    engine = _scene_engine(tmp_path)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,inventory_json,
                   schedule_json,state_json,updated_at)
               VALUES('c','bad-private','town','workshop','Bad Private',
                      '[]','{}',?,?)""",
            (
                engine._dumps(
                    {
                        "active": True,
                        "building": {"kind": "workshop", "access": "private"},
                    }
                ),
                engine._now(),
            ),
        )
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,inventory_json,
                   schedule_json,state_json,updated_at)
               VALUES('c','bad-json','town','workshop','Bad JSON',
                      '[]','{}','{not-json',?)""",
            (engine._now(),),
        )

    before_revision = engine.get_campaign("c")["revision"]
    reopened = WorldEngine(engine.db_path)
    assert reopened.get_campaign("c")["id"] == "c"
    assert reopened.get_campaign("c")["revision"] == before_revision
    reopened_again = WorldEngine(engine.db_path)
    assert reopened_again.get_campaign("c")["revision"] == before_revision
    with reopened._db() as db:
        state = reopened._loads(
            db.execute(
                """SELECT state_json FROM town_services
                   WHERE campaign_id='c' AND id='bad-private'"""
            ).fetchone()["state_json"]
        )
    assert "interior_location_id" not in state["building"]


def test_explicit_generated_save_repair_is_idempotent_and_preserves_authored_rows(
    tmp_path,
) -> None:
    engine = WorldEngine(tmp_path / "repair.sqlite3")
    engine.ensure_campaign("c", "Repair")
    with engine._write_db() as db:
        db.execute(
            "INSERT INTO world_bible(campaign_id,bible_json,canon_version,updated_at) VALUES(?,?,?,?)",
            (
                "c",
                engine._dumps(
                    {
                        "generation_seed": "service-seed",
                        "generation_namespace": "probe",
                        "generation_config": CONFIG,
                    }
                ),
                1,
                engine._now(),
            ),
        )
    for index, location in enumerate(SETTING["locations"], 1):
        engine.upsert_location(
            "c",
            f"probe__location_{index:02d}",
            location["name"],
            description=location["description"],
            state={"population": 200},
        )
    engine.upsert_faction("c", "probe__faction_01", "Faction One")
    engine.upsert_faction("c", "probe__faction_02", "Faction Two")
    engine.upsert_npc(
        "c",
        "probe__npc_00",
        "The Marshal",
        location="probe__location_01",
        stats={"role": "marshal"},
    )
    engine.upsert_npc(
        "c",
        "probe__npc_01",
        "Market Trader",
        location="probe__location_01",
        stats={"provider_roles": ["market"]},
    )
    engine.upsert_npc(
        "c",
        "probe__npc_02",
        "Roadhouse Keeper",
        location="probe__location_02",
        stats={"provider_roles": ["market", "lodging"]},
    )
    economy = EconomyKernel(engine)
    for index in range(1, 4):
        economy.save_market(
            "c",
            f"probe__market_{index:02d}",
            f"probe__location_{index:02d}",
            f"Market {index}",
            owner_kind="location",
            owner_id=f"probe__location_{index:02d}",
            state={"generated_namespace": "probe", "authored_note": f"keep-{index}"},
        )
    WorldSystemsKernel(engine).save_service(
        "c",
        "authored-inn",
        "probe__location_01",
        "lodging",
        "Authored Inn",
        state={"authored": True},
    )

    with engine._write_db() as db:
        first = repair_generated_interactions_db(engine, db, "c")
    assert first["eligible"] is True
    assert first["changed"] is True
    assert first["providers_created"] == 1
    assert first["providers_profiled"] == 0
    assert first["markets_linked"] == 3
    assert first["lodging_created"] == 1
    assert first["conflicts"] == []

    before_second = engine.get_campaign("c")["revision"]
    with engine._write_db() as db:
        second = repair_generated_interactions_db(engine, db, "c")
    assert second == {
        "campaign_id": "c",
        "eligible": True,
        "changed": False,
        "providers_created": 0,
        "providers_profiled": 0,
        "markets_linked": 0,
        "lodging_created": 0,
        "conflicts": [],
        "revision": None,
    }
    assert engine.get_campaign("c")["revision"] == before_second

    with engine._db() as db:
        authored = db.execute(
            "SELECT name,state_json FROM town_services WHERE campaign_id='c' AND id='authored-inn'"
        ).fetchone()
        assert authored["name"] == "Authored Inn"
        assert engine._loads(authored["state_json"]) == {"authored": True}
        generated = db.execute(
            "SELECT operator_id,state_json FROM town_services WHERE campaign_id='c' AND id='probe__lodging_02'"
        ).fetchone()
        generated_state = engine._loads(generated["state_json"])
        assert generated["operator_id"] == "probe__npc_02"
        assert generated_state["lodging"]["credit_owner"] == {
            "kind": "npc",
            "id": "probe__npc_02",
        }
        assert db.execute(
            "SELECT COUNT(*) FROM town_services WHERE campaign_id='c' AND location_id='probe__location_03'"
        ).fetchone()[0] == 0
        for index in range(1, 4):
            market = db.execute(
                "SELECT owner_kind,owner_id,state_json FROM economy_markets WHERE campaign_id='c' AND id=?",
                (f"probe__market_{index:02d}",),
            ).fetchone()
            assert market["owner_kind"] == "location"
            assert market["owner_id"] == f"probe__location_{index:02d}"
            market_state = engine._loads(market["state_json"])
            assert market_state["authored_note"] == f"keep-{index}"
            if index == 1:
                assert market_state["provider_npc_id"] == "probe__npc_01"


def test_reopen_backfills_legacy_registered_building_with_canonical_interior(
    tmp_path,
) -> None:
    engine = WorldEngine(tmp_path / "legacy-building.sqlite3")
    engine.ensure_campaign("c", "Legacy")
    engine.upsert_location("c", "town", "Town")
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,inventory_json,
                   schedule_json,state_json,updated_at)
               VALUES('c','legacy-inn','town','lodging','Legacy Inn','[]','{}',?,?)""",
            (
                engine._dumps(
                    {
                        "active": True,
                        "building": {
                            "kind": "lodging",
                            "access": "public",
                            "description": "An established public inn.",
                        },
                    }
                ),
                engine._now(),
            ),
        )

    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        service = db.execute(
            "SELECT state_json FROM town_services WHERE campaign_id='c' AND id='legacy-inn'"
        ).fetchone()
        state = reopened._loads(service["state_json"])
        interior_id = state["building"]["interior_location_id"]
        assert db.execute(
            "SELECT 1 FROM locations WHERE campaign_id='c' AND id=?", (interior_id,)
        ).fetchone()
        assert db.execute(
            """SELECT COUNT(*) n FROM location_links WHERE campaign_id='c'
               AND ((from_id='town' AND to_id=?) OR (from_id=? AND to_id='town'))""",
            (interior_id, interior_id),
        ).fetchone()["n"] == 2

    again = WorldEngine(engine.db_path)
    assert again.get_location("c", interior_id)["state"]["constructed_interior"][
        "active"
    ] is True
