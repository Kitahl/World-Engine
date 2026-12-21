"""Public bootstrap and strict-authoring witnesses for paid player freight."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel, _registered_service_interior_id
from world_engine.economy import EconomyKernel
from world_engine.living_defaults import new_game_demographics
from world_engine.player_possessions import (
    PlayerPossessionKernel,
    _shipping_settlement_world_time,
)
from world_engine.procedural import ProceduralWorldGenerator
from world_engine.world_systems import WorldSystemsKernel

CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 2,
    "quest_count": 1,
}


def _authoritative_turn_result(body: dict) -> dict:
    packet = body.get("_narrative_render_packet")
    if isinstance(packet, dict):
        return packet["authority"]["authoritative_state"]["turn_result"]
    return body


def _http_turn(
    client: TestClient,
    campaign_id: str,
    actor_id: str,
    capability: str,
    parameters: dict,
    key: str,
) -> dict:
    response = client.post("/api/turn", json={
        "mode": "execute",
        "campaign_id": campaign_id,
        "actor_kind": "character",
        "actor_id": actor_id,
        "idempotency_key": key,
        "intents": [{"capability": capability, "parameters": parameters}],
    })
    assert response.status_code == 200, response.text
    result = _authoritative_turn_result(response.json())
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def _move(client: TestClient, campaign_id: str, actor_id: str, destination: str, key: str) -> dict:
    response = client.post("/api/turn", json={
        "mode": "execute", "campaign_id": campaign_id,
        "actor_kind": "character", "actor_id": actor_id,
        "idempotency_key": key,
        "intents": [{"capability": "actor.move", "parameters": {"destination": destination}}],
    })
    assert response.status_code == 200, response.text
    result = _authoritative_turn_result(response.json())
    assert result["status"] == "completed", result
    return result


def test_public_new_game_rents_dispatches_delivers_reopens_and_retrieves(
    tmp_path, monkeypatch,
) -> None:
    path = tmp_path / "public-freight.sqlite3"
    engine = WorldEngine(path)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    key = "isolated-paid-freight-test-key-not-a-real-secret"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)

    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post("/api/turn", json={
            "mode": "new_game", "save_name": "Freight QA",
            "idempotency_key": "freight-slot",
        })
        assert created.status_code == 200, created.text
        slot = created.json()
        boot = client.post("/api/turn", json={
            "mode": "bootstrap",
            "campaign_id": slot["campaign_id"],
            "save_slot_id": slot["save_slot_id"],
            "campaign_setup": {
                "seed": "public-paid-freight",
                "namespace": "freightqa",
                "title": "Public Paid Freight",
                "player_name": "Courier",
                "config": CONFIG,
                "spatial_brief": {
                    "starting_terrain": "tundra",
                    "starting_climate": "arctic",
                    "relationship_scale": "nearby",
                },
            },
        })
        assert boot.status_code == 200, boot.text
        ready = boot.json()
        assert ready["status"] == "ready", ready
        campaign_id, actor_id = ready["campaign_id"], ready["actor_id"]

        observed = client.post("/api/turn", json=ready["next_request"])
        assert observed.status_code == 200, observed.text
        source_id = observed.json()["context_packet"]["location_id"]
        engine.configure_narrative(campaign_id, mode="enforce")

        # The offer is publicly discoverable but unavailable until the player
        # has physically visited and paid for the remote depot lease.
        initial = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "freight-before-rent",
        )
        assert initial["shipping_offers"] == []
        assert len(initial["shipping_requirements"]) == 1
        requirement = initial["shipping_requirements"][0]
        assert requirement["status"] == "destination_rental_required"
        assert requirement["destination"]["name"]
        assert requirement["destination"]["depot_name"]
        parent_id = requirement["destination"]["location_id"]
        depot_id = requirement["destination"]["depot_location_id"]
        storage_id = requirement["rental"]["storage_id"]
        # The structured ids above survived the real enforce-mode authority
        # packet; no raw context or database lookup supplied the route.

        # Every destination used below came from the public freight-office
        # requirement, rather than fixture state or map probing.
        _move(client, campaign_id, actor_id, parent_id, "travel-to-depot-town")
        _move(client, campaign_id, actor_id, depot_id, "enter-depot")

        depot_options = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "depot-options",
        )
        assert len(depot_options["storages"]) == 1
        assert depot_options["storages"][0]["storage_id"] == storage_id
        rented = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "rent", "storage_id": storage_id}, "rent-depot",
        )
        assert rented["amount"] > 0

        _move(client, campaign_id, actor_id, parent_id, "leave-depot")
        _move(client, campaign_id, actor_id, source_id, "return-to-freight-office")

        # Options must forecast the provider-owned dispatch minute.  A lease
        # that covers physical ETA but not the canonical hourly settlement is
        # a renewal requirement, never an offer execution is guaranteed to reject.
        with engine._write_db() as db:
            now = datetime.fromisoformat(str(db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()["world_time"]))
            estimated = now + timedelta(
                minutes=1, hours=float(requirement["travel_hours"])
            )
            settlement = estimated.replace(minute=0, second=0, microsecond=0)
            if settlement < estimated:
                settlement += timedelta(hours=1)
            assert estimated < settlement
            expiry = estimated + (settlement - estimated) / 2
            db.execute(
                "UPDATE player_possession_access SET expires_world_time=? "
                "WHERE campaign_id=? AND storage_id=? AND character_id=?",
                (expiry.isoformat(), campaign_id, storage_id, actor_id),
            )
        renewal = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "freight-near-expiry",
        )
        assert renewal["shipping_offers"] == []
        assert len(renewal["shipping_requirements"]) == 1
        renewal_requirement = renewal["shipping_requirements"][0]
        assert renewal_requirement["service_id"] == requirement["service_id"]
        assert renewal_requirement["destination"] == requirement["destination"]
        assert renewal_requirement["settlement_cadence"] == "canonical_utc_hour"

        # Strictly after the forecast settlement is sufficient; equality is
        # intentionally not, because access must still cover the arrival step.
        accepted_settlement = datetime.fromisoformat(
            renewal_requirement["settlement_world_time"]
        )
        with engine._write_db() as db:
            db.execute(
                "UPDATE player_possession_access SET expires_world_time=? "
                "WHERE campaign_id=? AND storage_id=? AND character_id=?",
                (
                    accepted_settlement.isoformat(),
                    campaign_id, storage_id, actor_id,
                ),
            )
        equality_rejected = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "freight-settlement-equality",
        )
        assert equality_rejected["shipping_offers"] == []
        assert len(equality_rejected["shipping_requirements"]) == 1
        with engine._write_db() as db:
            db.execute(
                "UPDATE player_possession_access SET expires_world_time=? "
                "WHERE campaign_id=? AND storage_id=? AND character_id=?",
                (
                    (accepted_settlement + timedelta(minutes=1)).isoformat(),
                    campaign_id, storage_id, actor_id,
                ),
            )
        boundary_accepted = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "freight-settlement-covered",
        )
        assert len(boundary_accepted["shipping_offers"]) == 1
        assert boundary_accepted["shipping_requirements"] == []
        _move(client, campaign_id, actor_id, parent_id, "renewal-to-depot-town")
        _move(client, campaign_id, actor_id, depot_id, "renewal-enter-depot")
        _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "rent", "storage_id": storage_id}, "renew-depot",
        )
        _move(client, campaign_id, actor_id, parent_id, "renewal-leave-depot")
        _move(client, campaign_id, actor_id, source_id, "renewal-return-office")
        available = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "options"}, "freight-after-rent",
        )
        assert len(available["shipping_offers"]) == 1
        assert available["shipping_requirements"] == []
        offer = available["shipping_offers"][0]
        service_id = offer["service_id"]
        item_id = offer["items"][0]["item_id"]
        shipment = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "dispatch", "service_id": service_id, "item_id": item_id, "qty": 1},
            "dispatch-paid-freight",
        )
        assert shipment["status"] == "in_transit"
        assert shipment["shipping_cost"] > 0
        assert shipment["eta_world_time"] == offer["estimated_arrival_world_time"]
        assert shipment["settlement_world_time"] == offer["settlement_world_time"]
        assert shipment["settlement_cadence"] == offer["settlement_cadence"]
        minutes = math.ceil(float(offer["travel_hours"]) * 60)
        advance_index = 0
        while minutes:
            chunk = min(minutes, 1_440)
            _http_turn(
                client, campaign_id, actor_id, "world.advance",
                {"minutes": chunk}, f"deliver-paid-freight-{advance_index}",
            )
            minutes -= chunk
            advance_index += 1
        reopened = WorldEngine(path)
        monkeypatch.setattr(api, "engine", reopened)
        pending = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "shipment_status", "shipment_id": shipment["shipment_id"]},
            "reopened-freight-status",
        )
        assert (pending["status"], pending["title_state"]) == (
            "in_transit", "reserved"
        )
        assert pending["settlement_cadence"] == "canonical_utc_hour"
        now = datetime.fromisoformat(reopened.get_campaign(campaign_id)["world_time"])
        eta = datetime.fromisoformat(pending["eta_world_time"])
        settlement = datetime.fromisoformat(pending["settlement_world_time"])
        assert eta <= now < settlement
        settlement_minutes = math.ceil((settlement - now).total_seconds() / 60)
        _http_turn(
            client, campaign_id, actor_id, "world.advance",
            {"minutes": settlement_minutes}, "deliver-at-canonical-settlement",
        )
        status = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "shipment_status", "shipment_id": shipment["shipment_id"]},
            "delivered-freight-status",
        )
        assert (status["status"], status["title_state"]) == ("delivered", "owned")
        _move(client, campaign_id, actor_id, parent_id, "reopened-to-parent")
        _move(client, campaign_id, actor_id, depot_id, "reopened-enter-depot")
        retrieved = _http_turn(
            client, campaign_id, actor_id, "player.possessions.interact",
            {"action": "retrieve", "storage_id": storage_id, "item_id": item_id, "qty": 1},
            "retrieve-delivered-freight",
        )
        assert retrieved["qty"] == 1

        with reopened._db() as db:
            storage = db.execute(
                "SELECT location_id,visibility,controller_character_id FROM player_possession_storages "
                "WHERE campaign_id=? AND id=?", (campaign_id, storage_id),
            ).fetchone()
            assert tuple(storage) == (storage_id, "public", None)
            assert db.execute(
                "SELECT 1 FROM economy_markets WHERE campaign_id=? AND location_id=?",
                (campaign_id, storage_id),
            ).fetchone() is None
            assert db.execute(
                "SELECT 1 FROM inventories WHERE campaign_id=? AND owner_kind='location' "
                "AND owner_id=? AND qty>0", (campaign_id, storage_id),
            ).fetchone() is None


def _setup_document() -> dict:
    return {
        "id": "setup",
        "source_location_id": "source",
        "destination_location_id": "destination",
        "operator_id": "carrier",
        "depot_operator_id": "keeper",
        "depot_service_id": "depot-service",
        "depot_name": "Destination Freight Depot",
        "storage_label": "Destination Freight Depot",
        "shipping_service_id": "freight-service",
        "shipping_service_name": "Road Freight",
        "route_id": "freight-route",
        "item_ids": ["grain"],
        "max_qty": 10.0,
        "currency_key": "gp",
        "rent_amount": 2.0,
        "rent_minutes": 1440,
        "travel_hours": 1.0,
        "capacity_qty_per_day": 10.0,
        "risk": 0.0,
        "cost_per_qty": 1.0,
    }


def test_authoring_rejects_market_collision_and_nonfinite_resource_fields(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "freight-authoring-negative.sqlite3")
    engine.ensure_campaign("c", "Freight authoring")
    engine.upsert_location("c", "source", "Source")
    engine.upsert_location("c", "destination", "Destination")
    engine.save_location_link("c", "source", "destination", travel_hours=1)
    engine.upsert_npc("c", "carrier", "Carrier", location="source")
    engine.upsert_npc("c", "keeper", "Keeper", location="destination")
    engine.save_item_def("c", "grain", "Grain")
    derived = _registered_service_interior_id("c", "depot-service")
    engine.upsert_location("c", derived, "Conflicting Market")
    EconomyKernel(engine).save_market("c", "collision-market", derived, "Collision Market")
    kernel = AuthoringKernel(engine)
    kernel.stage("c", "collision", {"player_freight_setups": [_setup_document()]}, mode="expansion")
    collision = kernel.validate("c", "collision")
    assert collision["valid"] is False
    assert any(
        row["path"].endswith(".depot_service_id")
        and "collides" in row["message"]
        for row in collision["errors"]
    )

    duplicate_two = {
        **_setup_document(),
        "id": "setup-two",
        "depot_service_id": "depot-service-two",
    }
    kernel.stage(
        "c", "duplicate-bindings",
        {"player_freight_setups": [_setup_document(), duplicate_two]},
        mode="expansion",
    )
    duplicates = kernel.validate("c", "duplicate-bindings")
    assert duplicates["valid"] is False
    assert any("service ids must be new" in row["message"] for row in duplicates["errors"])
    assert any("route id must be new" in row["message"] for row in duplicates["errors"])

    staged = WorldEngine(tmp_path / "staged-location-collision.sqlite3")
    staged.ensure_campaign("c", "Staged collision")
    staged.upsert_location("c", "source", "Source")
    staged.upsert_location("c", "destination", "Destination")
    staged.save_location_link("c", "source", "destination", travel_hours=1)
    staged.upsert_npc("c", "carrier", "Carrier", location="source")
    staged.upsert_npc("c", "keeper", "Keeper", location="destination")
    staged.save_item_def("c", "grain", "Grain")
    staged_derived = _registered_service_interior_id("c", "depot-service")
    AuthoringKernel(staged).stage(
        "c", "staged-collision",
        {
            "locations": [{"id": staged_derived, "name": "Conflicting place"}],
            "player_freight_setups": [_setup_document()],
        },
        mode="expansion",
    )
    staged_collision = AuthoringKernel(staged).validate("c", "staged-collision")
    assert staged_collision["valid"] is False
    assert any(
        row["path"].endswith(".depot_service_id")
        and "collides" in row["message"]
        for row in staged_collision["errors"]
    )

    bad_resource = {
        "items": [{"id": "crop", "name": "Crop"}],
        "locations": [{"id": "farm", "name": "Farm"}],
        "resource_nodes": [{
            "id": "plot", "location_id": "farm", "item_id": "crop",
            "qty": 0, "qty_max": 10, "regen_per_day": "NaN",
        }],
    }
    other = WorldEngine(tmp_path / "nonfinite-resource.sqlite3")
    other.ensure_campaign("c", "Nonfinite")
    AuthoringKernel(other).stage("c", "nan", bad_resource)
    rejected = AuthoringKernel(other).validate("c", "nan")
    assert rejected["valid"] is False
    assert any(
        row["path"] == "resource_nodes[0].regen_per_day"
        and "finite" in row["message"]
        for row in rejected["errors"]
    )


def test_shipping_offer_requires_paid_parseable_lease_covering_settlement(tmp_path) -> None:
    assert _shipping_settlement_world_time(
        "2020-01-01T01:00:00+00:00"
    ).isoformat() == "2020-01-01T01:00:00+00:00"
    assert _shipping_settlement_world_time(
        "2020-01-01T00:22:54+00:00"
    ).isoformat() == "2020-01-01T01:00:00+00:00"
    engine = WorldEngine(tmp_path / "lease-boundary.sqlite3")
    engine.ensure_campaign("c", "Lease boundary", "2020-01-01T00:00:00+00:00")
    for location in ("source", "destination"):
        engine.upsert_location("c", location, location.title())
    engine.save_location_link("c", "source", "destination", travel_hours=0, bidirectional=True)
    engine.upsert_character("c", "hero", "Hero", location="source", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "grain", "Grain")
    engine.set_inventory_item("c", "character", "hero", "grain", 2)
    economy = EconomyKernel(engine)
    economy.save_route(
        "c", "road", "source", "destination", travel_hours=2,
        cost_per_qty=1, carrier_owner_kind="location", carrier_owner_id="source",
    )
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 20)
    PlayerPossessionKernel(engine).save_storage(
        "c", "destination", location_id="destination", kind="warehouse",
        label="Paid depot", visibility="public", controller_character_id=None,
        terms={"rent_amount": 2, "rent_minutes": 1440, "currency_key": "gp"},
    )
    WorldSystemsKernel(engine).save_service(
        "c", "freight", "source", "freight", "Road freight",
        state={
            "active": True, "visibility": "public",
            "shipping_offer": {
                "version": "player-shipping-offer.v1", "route_id": "road",
                "destination_storage_id": "destination", "item_ids": ["grain"],
                "max_qty": 2, "currency_key": "gp",
            },
        },
    )

    def turn(parameters: dict, key: str, capability: str = "player.possessions.interact") -> dict:
        return engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero", mode="execute",
            expected_revision=engine.get_campaign("c")["revision"],
            idempotency_key=key, enforce_pbem=True, pbem_policy_enabled=False,
            intents=[{"capability": capability, "parameters": parameters}],
        )

    no_lease = turn({"action": "options"}, "no-lease")["steps"][0]["result"]
    assert no_lease["shipping_offers"] == []
    # Ordinary public storage is not enough to advertise a destination.  Only
    # the strict authored-depot binding may enter the requirement projection.
    assert no_lease["shipping_requirements"] == []
    turn({"destination": "destination"}, "to-rent", "actor.move")
    turn({"action": "rent", "storage_id": "destination"}, "paid-rent")
    turn({"destination": "source"}, "to-source", "actor.move")
    assert turn({"action": "options"}, "valid-lease")["steps"][0]["result"]["shipping_offers"]

    for label, expiry, source in (
        ("malformed", "not-a-time", "public_rental"),
        (
            "too-short",
            (datetime.fromisoformat(engine.get_campaign("c")["world_time"]) + timedelta(hours=2)).isoformat(),
            "public_rental",
        ),
        (
            "wrong-source",
            (datetime.fromisoformat(engine.get_campaign("c")["world_time"]) + timedelta(days=1)).isoformat(),
            "legacy_grant",
        ),
    ):
        with engine._write_db() as db:
            db.execute(
                "UPDATE player_possession_access SET expires_world_time=?,source=? "
                "WHERE campaign_id='c' AND storage_id='destination' AND character_id='hero'",
                (expiry, source),
            )
        options = turn({"action": "options"}, f"options-{label}")
        assert options["steps"][0]["result"]["shipping_offers"] == []
        assert options["steps"][0]["result"]["shipping_requirements"] == []
        before = engine.get_campaign("c")
        denied = turn(
            {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 1},
            f"dispatch-{label}",
        )
        assert denied["status"] == "failed"
        assert engine.get_campaign("c") == before


def test_low_level_generator_contract_remains_unchanged_without_public_profiles() -> None:
    generator = ProceduralWorldGenerator()
    baseline = generator.generate("same", CONFIG)
    explicit = generator.generate("same", CONFIG, demographic_profile=None)
    assert explicit == baseline
    assert "player_freight_setups" not in baseline["payload"]
    current = generator.generate(
        "same", CONFIG, demographic_profile=new_game_demographics()
    )
    assert len(current["payload"]["player_freight_setups"]) == 1
    assert all(row["kind"] == "lodging" for row in current["payload"]["town_services"])
