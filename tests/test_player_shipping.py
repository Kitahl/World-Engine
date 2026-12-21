from __future__ import annotations

from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.equipment import EquipmentKernel
from world_engine.player_possessions import PlayerPossessionKernel
from world_engine.world_systems import WorldSystemsKernel

START = "2020-01-01T23:59:00+00:00"
OFFER_VERSION = "player-shipping-offer.v1"


def _offer(route: str = "road", storage: str = "destination") -> dict:
    return {
        "active": True,
        "visibility": "public",
        "shipping_offer": {
            "version": OFFER_VERSION,
            "route_id": route,
            "destination_storage_id": storage,
            "item_ids": ["grain"],
            "max_qty": 2.5,
            "currency_key": "gp",
        },
    }


def _world(path: Path, *, risk: float = 0.0, bind_one: bool = False) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Player shipping", START)
    engine.upsert_location("c", "source", "Source")
    engine.upsert_location("c", "destination", "Destination")
    engine.upsert_location("c", "other-destination", "Other destination")
    engine.upsert_character(
        "c", "hero", "Hero", location="source", hp=10, max_hp=10
    )
    engine.upsert_character(
        "c", "other", "Other", location="source", hp=10, max_hp=10
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def(
        "c", "grain", "Grain",
        metadata={"unit_increment": 0.25, "mass_kg": 0.5},
    )
    engine.set_inventory_item("c", "character", "hero", "grain", 2.5)
    economy = EconomyKernel(engine)
    economy.save_route(
        "c", "road", "source", "destination", travel_hours=1,
        capacity_qty_per_day=2.5, risk=risk, cost_per_qty=2,
        carrier_owner_kind="location", carrier_owner_id="source",
    )
    economy.save_route(
        "c", "other-road", "source", "other-destination", travel_hours=1,
        capacity_qty_per_day=10, risk=0,
    )
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 10)
        economy._set_balance_db(db, "c", "location", "source", "gp", 0)
    possessions = PlayerPossessionKernel(engine)
    possessions.save_storage(
        "c", "destination", location_id="destination", kind="warehouse",
        label="Hero warehouse", visibility="private",
        controller_character_id="hero",
    )
    possessions.save_storage(
        "c", "other-destination", location_id="other-destination",
        kind="warehouse", label="Other warehouse", visibility="private",
        controller_character_id="other",
    )
    services = WorldSystemsKernel(engine)
    services.save_service(
        "c", "freight", "source", "freight", "Road freight", state=_offer()
    )
    if bind_one:
        equipment = EquipmentKernel(engine)
        equipment.define_item_profile("c", "grain")
        with engine._write_db() as db:
            equipment._bind_unit_db(
                db, "c", "character", "hero", "grain", "bound-grain",
                equipment._profile_db(db, "c", "grain"), None,
            )
    return engine


def _turn(
    engine: WorldEngine, parameters: dict, key: str, *, mode: str = "execute",
    capability: str = "player.possessions.interact",
) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key=key, enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _qty(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", kind, owner_id, "grain"
        )


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(
            db, "c", kind, owner_id, "gp"
        )


def _shipping_state(engine: WorldEngine) -> tuple:
    with engine._db() as db:
        return (
            engine.get_campaign("c")["world_time"],
            _qty(engine, "character", "hero"),
            _qty(engine, "location", "destination"),
            _balance(engine, "character", "hero"),
            _balance(engine, "location", "source"),
            db.execute(
                "SELECT COUNT(*) FROM economy_shipments WHERE campaign_id='c'"
            ).fetchone()[0],
            db.execute(
                "SELECT COUNT(*) FROM player_possession_claims WHERE campaign_id='c'"
            ).fetchone()[0],
        )


def test_public_fractional_dispatch_replay_reopen_delivery_and_title(tmp_path: Path) -> None:
    path = tmp_path / "shipping.sqlite3"
    engine = _world(path, bind_one=True)
    options = _turn(engine, {"action": "options"}, "shipping-options")
    assert options["status"] == "completed", options
    assert options["steps"][0]["result"]["shipping_offers"] == [{
        "service_id": "freight", "name": "Road freight",
        "destination": {
            "storage_id": "destination", "label": "Hero warehouse",
            "location_id": "destination",
        },
        "items": [{
            "item_id": "grain", "name": "Grain", "available_qty": 1.5,
            "max_qty": 1.5,
        }],
        "currency_key": "gp", "cost_per_qty": 2.0,
        "travel_hours": 1.0, "risk": 0.0,
        "estimated_arrival_world_time": "2020-01-02T01:00:00+00:00",
        "settlement_world_time": "2020-01-02T01:00:00+00:00",
        "settlement_cadence": "canonical_utc_hour",
    }]

    before_plan = _shipping_state(engine)
    planned = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.5},
        "shipping-plan", mode="plan",
    )
    assert planned["status"] == "planned", planned
    assert _shipping_state(engine) == before_plan

    # One physical unit is already bound to equipment, so a two-unit freight
    # withdrawal is rejected by the shared inventory/equipment reservation gate.
    rejected_before = _shipping_state(engine)
    rejected = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 2},
        "shipping-bound",
    )
    assert rejected["status"] == "failed", rejected
    assert _shipping_state(engine) == rejected_before

    sent = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.5},
        "shipping-send",
    )
    assert sent["status"] == "completed", sent
    shipment = sent["steps"][0]["result"]
    assert shipment["status"] == "in_transit"
    assert shipment["shipping_cost"] == 1
    assert _qty(engine, "character", "hero") == 2
    assert _qty(engine, "location", "destination") == 0
    assert (_balance(engine, "character", "hero"), _balance(engine, "location", "source")) == (9, 1)
    after_send = _shipping_state(engine)
    replay = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.5},
        "shipping-send",
    )
    assert replay["idempotent_replay"] is True
    assert _shipping_state(engine) == after_send

    reopened = WorldEngine(path)
    before_status = _shipping_state(reopened)
    status = _turn(
        reopened,
        {"action": "shipment_status", "shipment_id": shipment["shipment_id"]},
        "shipping-status-before",
    )
    assert status["steps"][0]["result"]["status"] == "in_transit"
    assert _shipping_state(reopened) == before_status
    advanced = _turn(
        reopened, {"minutes": 60}, "shipping-arrival",
        capability="world.advance",
    )
    assert advanced["status"] == "completed", advanced
    assert _qty(reopened, "location", "destination") == 0.5
    delivered = _turn(
        reopened,
        {"action": "shipment_status", "shipment_id": shipment["shipment_id"]},
        "shipping-status-after",
    )["steps"][0]["result"]
    assert (delivered["status"], delivered["title_state"]) == ("delivered", "owned")
    with reopened._db() as db:
        claim = db.execute(
            "SELECT state,owner_kind,owner_id,terms_json FROM player_possession_claims "
            "WHERE campaign_id='c' AND holder_kind='location' "
            "AND holder_id='destination' AND item_id='grain'"
        ).fetchone()
        provenance = db.execute(
            "SELECT event_kind FROM player_possession_provenance "
            "WHERE campaign_id='c' AND holder_id='destination' ORDER BY id"
        ).fetchall()
    assert tuple(claim[:3]) == ("owned", "character", "hero")
    assert reopened._loads(claim["terms_json"]) == {
        "shipment_id": shipment["shipment_id"], "service_id": "freight"
    }
    assert [row[0] for row in provenance] == ["shipment_dispatched", "shipment_delivered"]
    _turn(reopened, {"minutes": 60}, "shipping-next-tick", capability="world.advance")
    assert _qty(reopened, "location", "destination") == 0.5


def test_shipping_loss_is_terminal_idempotent_and_does_not_create_title(tmp_path: Path) -> None:
    engine = _world(tmp_path / "lost.sqlite3", risk=1)
    sent = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.25},
        "lost-send",
    )["steps"][0]["result"]
    assert _turn(engine, {"minutes": 60}, "lost-arrival", capability="world.advance")["status"] == "completed"
    status = _turn(
        engine, {"action": "shipment_status", "shipment_id": sent["shipment_id"]},
        "lost-status",
    )["steps"][0]["result"]
    assert (status["status"], status["title_state"]) == ("lost", "lost")
    assert _qty(engine, "location", "destination") == 0
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM player_possession_claims WHERE campaign_id='c' "
            "AND holder_id='destination' AND item_id='grain'"
        ).fetchone() is None
        assert db.execute(
            "SELECT COUNT(*) FROM player_possession_provenance WHERE campaign_id='c' "
            "AND event_kind='shipment_lost'"
        ).fetchone()[0] == 1
    _turn(engine, {"minutes": 60}, "lost-next-tick", capability="world.advance")
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_possession_provenance WHERE campaign_id='c' "
            "AND event_kind='shipment_lost'"
        ).fetchone()[0] == 1


@pytest.mark.parametrize(
    ("action", "quantity", "expected"),
    [("retrieve", 0.5, 0.75), ("store", 0.25, 1.5)],
)
def test_existing_owned_destination_stock_remains_usable_in_transit(
    tmp_path: Path, action: str, quantity: float, expected: float
) -> None:
    engine = _world(tmp_path / f"live-{action}.sqlite3")
    EconomyKernel(engine).save_route(
        "c", "road", "source", "destination", travel_hours=3,
        capacity_qty_per_day=2.5, risk=0, cost_per_qty=2,
        carrier_owner_kind="location", carrier_owner_id="source",
    )
    engine.save_location_link(
        "c", "source", "destination", travel_hours=0, bidirectional=True
    )
    engine.set_inventory_item("c", "location", "destination", "grain", 1)
    possessions = PlayerPossessionKernel(engine)
    with engine._write_db() as db:
        possessions._claim_db(
            db, "c", holder_kind="location", holder_id="destination",
            item_id="grain", state="owned", owner_kind="character",
            owner_id="hero", terms={}, event_kind="seeded_own_title",
        )
    shipment = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.25},
        f"live-{action}-send",
    )["steps"][0]["result"]
    moved = _turn(
        engine, {"destination": "destination"}, f"live-{action}-move",
        capability="actor.move",
    )
    assert moved["status"] == "completed", moved
    changed = _turn(
        engine,
        {"action": action, "storage_id": "destination", "item_id": "grain", "qty": quantity},
        f"live-{action}-change",
    )
    assert changed["status"] == "completed", changed
    arrived = _turn(
        engine, {"minutes": 240}, f"live-{action}-arrival",
        capability="world.advance",
    )
    assert arrived["status"] == "completed", arrived
    assert _qty(engine, "location", "destination") == expected
    status = _turn(
        engine,
        {"action": "shipment_status", "shipment_id": shipment["shipment_id"]},
        f"live-{action}-status",
    )["steps"][0]["result"]
    assert (status["status"], status["title_state"]) == ("delivered", "owned")


def test_offer_authority_and_destination_collisions_fail_closed(tmp_path: Path) -> None:
    engine = _world(tmp_path / "authority.sqlite3")
    services = WorldSystemsKernel(engine)
    hidden = _offer()
    hidden["hidden"] = 1
    services.save_service("c", "hidden", "source", "freight", "Secret freight", state=hidden)
    services.save_service(
        "c", "foreign", "source", "freight", "Foreign freight",
        state=_offer("other-road", "other-destination"),
    )
    services.save_service("c", "malformed", "source", "freight", "Broken freight", state=_offer())
    with engine._write_db() as db:
        db.execute(
            "UPDATE town_services SET state_json='{' WHERE campaign_id='c' AND id='malformed'"
        )
    options = _turn(engine, {"action": "options"}, "authority-options")
    wire = str(options["steps"][0]["result"])
    assert "Road freight" in wire
    assert "Secret freight" not in wire
    assert "Foreign freight" not in wire
    assert "Broken freight" not in wire

    possessions = PlayerPossessionKernel(engine)
    engine.set_inventory_item("c", "location", "destination", "grain", 1)
    with engine._write_db() as db:
        possessions._claim_db(
            db, "c", holder_kind="location", holder_id="destination",
            item_id="grain", state="owned", owner_kind="character",
            owner_id="other", terms={}, event_kind="seeded_foreign_title",
        )
    before = _shipping_state(engine)
    denied = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.25},
        "foreign-title",
    )
    assert denied["status"] == "failed", denied
    assert _shipping_state(engine) == before

    # A pre-existing pending shipment protects the same destination/item stack,
    # regardless of who sent it.
    engine.set_inventory_item("c", "location", "destination", "grain", 0)
    with engine._write_db() as db:
        db.execute(
            "DELETE FROM player_possession_claims WHERE campaign_id='c' "
            "AND holder_id='destination' AND item_id='grain'"
        )
    engine.set_inventory_item("c", "character", "other", "grain", 0.25)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "character", "other", "gp", 1
        )
    # set_inventory_item owns its own transaction, so create the shipment in a
    # separate canonical write after seeding the source inventory.
    with engine._write_db() as db:
        EconomyKernel(engine)._create_shipment_db(
            db, "c", "foreign-pending", from_owner_kind="character",
            from_owner_id="other", to_owner_kind="location",
            to_owner_id="destination", from_location_id="source",
            to_location_id="destination", item_id="grain", qty=0.25,
            route_id="road", currency_key="gp", state={"automatic": True},
        )
    before_pending = _shipping_state(engine)
    denied_pending = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.25},
        "pending-title",
    )
    assert denied_pending["status"] == "failed", denied_pending
    assert _shipping_state(engine) == before_pending


def test_delivery_reconciliation_failure_and_marker_only_claim_roll_back(tmp_path: Path, monkeypatch) -> None:
    engine = _world(tmp_path / "rollback.sqlite3")
    sent = _turn(
        engine,
        {"action": "dispatch", "service_id": "freight", "item_id": "grain", "qty": 0.25},
        "rollback-send",
    )["steps"][0]["result"]

    def fail_reconcile(self, db, shipment, status):
        raise RuntimeError("injected title callback failure")

    monkeypatch.setattr(
        PlayerPossessionKernel, "reconcile_shipping_shipment_db", fail_reconcile
    )
    before = _shipping_state(engine)
    failed = _turn(
        engine, {"minutes": 60}, "rollback-arrival", capability="world.advance"
    )
    assert failed["status"] == "failed", failed
    assert _shipping_state(engine) == before
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM economy_shipments WHERE campaign_id='c' AND id=?",
            (sent["shipment_id"],),
        ).fetchone()[0] == "in_transit"

    monkeypatch.undo()
    forged = _world(tmp_path / "forged.sqlite3")
    forged.set_inventory_item("c", "character", "other", "grain", 0.25)
    with forged._write_db() as db:
        EconomyKernel(forged)._set_balance_db(
            db, "c", "character", "other", "gp", 1
        )
        EconomyKernel(forged)._create_shipment_db(
            db, "c", "forged", from_owner_kind="character", from_owner_id="other",
            to_owner_kind="location", to_owner_id="destination",
            from_location_id="source", to_location_id="destination",
            item_id="grain", qty=0.25, route_id="road", currency_key="gp",
            state={
                "owner": "player.possessions.shipping.v1", "actor_id": "other",
                "service_id": "freight", "command_id": "missing-command",
                "destination_storage_id": "destination",
            },
        )
        db.execute(
            "UPDATE economy_shipments SET eta_world_time='2020-01-02T00:00:00+00:00' "
            "WHERE campaign_id='c' AND id='forged'"
        )
    forged_before = _shipping_state(forged)
    forged_result = _turn(
        forged, {"minutes": 60}, "forged-arrival", capability="world.advance"
    )
    assert forged_result["status"] == "failed", forged_result
    assert _shipping_state(forged) == forged_before
    with forged._db() as db:
        assert db.execute(
            "SELECT status FROM economy_shipments WHERE campaign_id='c' AND id='forged'"
        ).fetchone()[0] == "in_transit"
        assert db.execute(
            "SELECT 1 FROM player_possession_claims WHERE campaign_id='c' "
            "AND holder_id='destination' AND item_id='grain'"
        ).fetchone() is None
