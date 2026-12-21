"""Adversarial invariants for the small player-interaction provider."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel
from world_engine.player_interactions import (
    PlayerInteractionError,
    PlayerInteractionKernel,
)
from world_engine.world_systems import WorldSystemsKernel


def _world(tmp_path) -> tuple[WorldEngine, PlayerInteractionKernel]:
    engine = WorldEngine(tmp_path / "player-interaction-adversarial.sqlite3")
    engine.ensure_campaign("c", "Interactions", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town", abilities={"dex": 3})
    engine.upsert_character("c", "other", "Other", location="town")
    engine.upsert_npc("c", "local", "Local", location="town")
    engine.upsert_npc("c", "keeper", "Keeper", location="town")
    engine.upsert_npc("c", "remote", "Remote", location="far")
    return engine, PlayerInteractionKernel(engine)


def _inventory(engine: WorldEngine, kind: str, owner_id: str, item_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(db, "c", kind, owner_id, item_id)


def _balance(engine: WorldEngine, kind: str, owner_id: str, key: str = "gp") -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", kind, owner_id, key)


def _set_inventory(
    engine: WorldEngine, kind: str, owner_id: str, item_id: str, qty: float
) -> None:
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", kind, owner_id, item_id, qty)


def _set_balance(engine: WorldEngine, kind: str, owner_id: str, amount: float) -> None:
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", kind, owner_id, "gp", amount)


def _public_act(engine: WorldEngine, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": "player.interact", "parameters": parameters}],
        enforce_pbem=True,
        idempotency_key=key,
    )


def _save_lodging(
    engine: WorldEngine,
    service_id: str,
    *,
    location: str = "town",
    visibility: str = "public",
    reservations: list[dict] | None = None,
    credit_owner: dict | None = None,
) -> None:
    WorldSystemsKernel(engine).save_service(
        "c",
        service_id,
        location,
        "lodging",
        service_id,
        operator_id="keeper",
        state={
            "visibility": visibility,
            "active": True,
            "provider_npc_id": "keeper",
            "lodging": {
                "price": 2,
                "currency_key": "gp",
                "capacity": 1,
                "duration_minutes": 480,
                "credit_owner": credit_owner or {"kind": "npc", "id": "keeper"},
                "reservations": list(reservations or []),
            },
        },
    )


def test_missing_remote_and_hidden_references_share_public_error(tmp_path) -> None:
    engine, _kernel = _world(tmp_path)
    _save_lodging(engine, "remote-inn", location="far")
    _save_lodging(engine, "hidden-inn", visibility="hidden")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)

    errors = []
    for index, service_id in enumerate(("missing-inn", "remote-inn", "hidden-inn")):
        result = _public_act(
            engine,
            {"action": "rent_lodging", "service_id": service_id},
            f"unavailable-{index}",
        )
        errors.append(result["steps"][0]["error"])

    assert errors == [errors[0]] * 3
    assert errors[0] == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "GIFT", "npc_id": "local", "item_id": "apple", "qty": 1.0},
        {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": "1"},
        {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": True},
        {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1_000_001},
        {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1.0, "dc": 0},
    ],
)
def test_direct_provider_rejects_parameters_outside_public_schema(tmp_path, payload) -> None:
    engine, kernel = _world(tmp_path)
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    _set_inventory(engine, "character", "hero", "apple", 2)
    with pytest.raises(PlayerInteractionError):
        kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    assert _inventory(engine, "character", "hero", "apple") == 2
    assert _inventory(engine, "npc", "local", "apple") == 0


def test_gift_cannot_transfer_equipment_bound_quantity(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.save_item_def("c", "sword", "Sword", metadata={"portable": True})
    _set_inventory(engine, "character", "hero", "sword", 1)
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "character",
        "hero",
        body_tags=["humanoid"],
        slot_capacities={"hands": 2},
        manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c", "sword", required_body_tags=["humanoid"], slot_requirements={"hands": 1}
    )
    equipment.equip("c", "equip-sword", "character", "hero", "sword")

    with pytest.raises(PlayerInteractionError, match="not feasible"):
        kernel.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={"action": "gift", "npc_id": "local", "item_id": "sword", "qty": 1.0},
        )
    assert _inventory(engine, "character", "hero", "sword") == 1
    assert _inventory(engine, "npc", "local", "sword") == 0


def test_pickpocket_uses_only_portable_unbound_units_and_discloses_transferred_item(
    tmp_path, monkeypatch
) -> None:
    engine, kernel = _world(tmp_path)
    engine.save_item_def("c", "anchored", "Anchored", metadata={"portable": False})
    engine.save_item_def("c", "bound", "Bound Blade", metadata={"portable": True})
    engine.save_item_def("c", "portable", "Pocket Apple", metadata={"portable": True})
    for item_id in ("anchored", "bound", "portable"):
        _set_inventory(engine, "npc", "local", item_id, 1)
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "npc",
        "local",
        body_tags=["humanoid"],
        slot_capacities={"hands": 2},
        manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c", "bound", required_body_tags=["humanoid"], slot_requirements={"hands": 1}
    )
    equipment.equip("c", "equip-bound", "npc", "local", "bound", autonomous=True)
    monkeypatch.setattr(
        kernel, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 30}, False)
    )

    result = kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "pickpocket", "npc_id": "local"},
    )

    assert result["success"] is True
    assert result["asset_kind"] == "item"
    assert result["asset"] == {
        "kind": "item",
        "item_id": "portable",
        "name": "Pocket Apple",
        "amount": 1.0,
    }
    assert _inventory(engine, "npc", "local", "anchored") == 1
    assert _inventory(engine, "npc", "local", "bound") == 1
    assert _inventory(engine, "npc", "local", "portable") == 0
    assert _inventory(engine, "character", "hero", "portable") == 1


def test_assetless_pickpocket_is_still_a_real_non_disclosing_attempt(
    tmp_path, monkeypatch
) -> None:
    engine, kernel = _world(tmp_path)
    calls = []
    monkeypatch.setattr(
        kernel,
        "_opposed_stealth_db",
        lambda *args, **kwargs: (calls.append(True) or {"total": 30}, False),
    )
    before_revision = engine.get_campaign("c")["revision"]

    result = kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "pickpocket", "npc_id": "local"},
    )

    assert calls == [True]
    assert result["success"] is False
    assert result["detected"] is False
    assert result["reason"] == "unsuccessful"
    assert "nothing_available" not in str(result)
    assert result["revision"] == before_revision + 1
    with engine._db() as db:
        event = db.execute(
            "SELECT event_type,payload_json FROM events WHERE campaign_id='c' AND revision=?",
            (result["revision"],),
        ).fetchone()
    assert event is not None
    assert event["event_type"] == "pickpocket_failed"
    assert "nothing_available" not in event["payload_json"]


def test_lodging_prunes_expiry_uses_authored_price_and_credits_authorized_owner(
    tmp_path,
) -> None:
    engine, kernel = _world(tmp_path)
    expired = datetime(2020, 1, 1, tzinfo=timezone.utc) - timedelta(minutes=1)
    _save_lodging(
        engine,
        "inn",
        reservations=[{"actor_id": "other", "ends_at": expired.isoformat()}],
    )
    _set_balance(engine, "character", "hero", 5)

    quote = kernel.quote("c", "hero", {"action": "rent_lodging", "service_id": "inn"})
    assert (quote["occupancy"], quote["available_beds"], quote["price"]) == (0, 1, 2.0)
    result = kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "rent_lodging", "service_id": "inn"},
    )
    assert result["price"] == 2.0
    assert _balance(engine, "character", "hero") == 3
    assert _balance(engine, "npc", "keeper") == 2


def test_lodging_rejects_credit_owner_unrelated_to_service(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _save_lodging(
        engine,
        "crooked-inn",
        credit_owner={"kind": "npc", "id": "remote"},
    )
    _set_balance(engine, "character", "hero", 5)

    with pytest.raises(PlayerInteractionError, match="credit owner"):
        kernel.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={"action": "rent_lodging", "service_id": "crooked-inn"},
        )
    assert _balance(engine, "character", "hero") == 5
    assert _balance(engine, "npc", "remote") == 0


def test_sneak_is_scoped_attempt_not_permanent_invisibility(tmp_path, monkeypatch) -> None:
    engine, kernel = _world(tmp_path)
    before = engine.get_character("c", "hero")["conditions"]
    monkeypatch.setattr(
        kernel, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 30}, False)
    )
    result = kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "sneak", "npc_id": "local"},
    )
    assert result["success"] is True
    assert engine.get_character("c", "hero")["conditions"] == before


def test_dispatch_rechecks_save_binding_after_quote(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    _set_inventory(engine, "character", "hero", "apple", 1)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    payload = {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1.0}
    assert kernel.quote("c", "hero", payload)["action"] == "gift"
    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c'"
        )

    with pytest.raises(PlayerInteractionError, match="active save"):
        kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    assert _inventory(engine, "character", "hero", "apple") == 1
    assert _inventory(engine, "npc", "local", "apple") == 0


def test_idempotency_is_public_turn_guarantee_not_direct_provider_claim(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    _set_inventory(engine, "character", "hero", "apple", 4)
    payload = {"action": "gift", "npc_id": "local", "item_id": "apple", "qty": 1.0}

    kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=payload)
    assert (_inventory(engine, "character", "hero", "apple"), _inventory(engine, "npc", "local", "apple")) == (2, 2)

    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    first = _public_act(engine, payload, "public-gift")
    replay = _public_act(engine, payload, "public-gift")
    assert first["idempotent_replay"] is False
    assert replay["idempotent_replay"] is True
    assert (_inventory(engine, "character", "hero", "apple"), _inventory(engine, "npc", "local", "apple")) == (1, 3)


def test_public_schema_rejects_forged_lodging_price(tmp_path) -> None:
    engine, _kernel = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    with pytest.raises(ActionContractError) as caught:
        _public_act(
            engine,
            {"action": "rent_lodging", "service_id": "inn", "price": 0},
            "forged-price",
        )
    assert caught.value.stage == "schema"
