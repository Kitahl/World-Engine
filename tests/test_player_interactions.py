from __future__ import annotations

import pytest

from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine
from world_engine.player_interactions import (
    PlayerInteractionError,
    PlayerInteractionKernel,
)
from world_engine.world_systems import WorldSystemsKernel


def _world(tmp_path) -> tuple[WorldEngine, PlayerInteractionKernel]:
    engine = WorldEngine(tmp_path / "interactions.sqlite3")
    engine.ensure_campaign("c", "Interactions")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "elsewhere", "Elsewhere")
    engine.upsert_character("c", "hero", "Hero", hp=12, max_hp=12, location="town", abilities={"dex": 3})
    engine.upsert_npc("c", "local", "Local", hp=8, max_hp=8, location="town", stats={"wis_mod": 1})
    engine.upsert_npc("c", "remote", "Remote", hp=8, max_hp=8, location="elsewhere")
    engine.save_item_def("c", "bread", "Bread", metadata={"portable": True})
    return engine, PlayerInteractionKernel(engine)


def _inventory(engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(db, "c", owner_kind, owner_id, item_id)


def _balance(engine: WorldEngine, owner_kind: str, owner_id: str, key: str = "gp") -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", owner_kind, owner_id, key)


def _seed_inventory(engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str, qty: float) -> None:
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", owner_kind, owner_id, item_id, qty)


def _seed_balance(engine: WorldEngine, owner_kind: str, owner_id: str, amount: float) -> None:
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", owner_kind, owner_id, "gp", amount)


def test_gift_is_atomic_and_conserves_real_inventory(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _seed_inventory(engine, "character", "hero", "bread", 3)

    result = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={
        "action": "gift", "npc_id": "local", "item_id": "bread", "qty": 2,
    })

    assert result["success"] is True
    assert result["duration_minutes"] == 1
    assert _inventory(engine, "character", "hero", "bread") == 1
    assert _inventory(engine, "npc", "local", "bread") == 2
    with pytest.raises(PlayerInteractionError):
        kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={
            "action": "gift", "npc_id": "local", "item_id": "bread", "qty": 2,
        })
    assert _inventory(engine, "character", "hero", "bread") == 1
    assert _inventory(engine, "npc", "local", "bread") == 2


def test_quote_rejects_nonlocal_npc_without_mutation(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _seed_inventory(engine, "character", "hero", "bread", 1)

    with pytest.raises(PlayerInteractionError):
        kernel.quote("c", "hero", {"action": "gift", "npc_id": "remote", "item_id": "bread", "qty": 1})

    assert _inventory(engine, "character", "hero", "bread") == 1
    assert _inventory(engine, "npc", "remote", "bread") == 0


def test_pickpocket_detection_keeps_assets_and_records_crime(tmp_path, monkeypatch) -> None:
    engine, kernel = _world(tmp_path)
    _seed_inventory(engine, "npc", "local", "bread", 2)
    monkeypatch.setattr(kernel, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 2}, True))

    result = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "pickpocket", "npc_id": "local"})

    assert result["success"] is False
    assert result["detected"] is True
    assert "asset_key" not in result
    assert _inventory(engine, "npc", "local", "bread") == 2
    assert _inventory(engine, "character", "hero", "bread") == 0
    with engine._db() as db:
        crime = db.execute("SELECT offense,offender_id,witnesses_json FROM crimes WHERE campaign_id='c'").fetchone()
    assert crime is not None
    assert crime["offense"] == "theft"
    assert crime["offender_id"] == "hero"


def test_pickpocket_success_uses_real_asset_without_private_inventory_leak(tmp_path, monkeypatch) -> None:
    engine, kernel = _world(tmp_path)
    _seed_inventory(engine, "npc", "local", "bread", 2)
    monkeypatch.setattr(kernel, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 21}, False))

    result = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "pickpocket", "npc_id": "local"})

    assert result["success"] is True
    assert result["asset_kind"] == "item"
    assert result["amount"] == 1
    assert "bread" not in result.values()
    assert _inventory(engine, "npc", "local", "bread") == 1
    assert _inventory(engine, "character", "hero", "bread") == 1


def test_sneak_and_authored_lodging_are_bounded_and_conservative(tmp_path, monkeypatch) -> None:
    engine, kernel = _world(tmp_path)
    _seed_balance(engine, "character", "hero", 5)
    WorldSystemsKernel(engine).save_service(
        "c", "inn", "town", "lodging", "The Inn",
        state={
            "visibility": "public",
            "active": True,
            "lodging": {
                "price": 2,
                "currency_key": "gp",
                "capacity": 1,
                "duration_minutes": 480,
                "credit_owner": {"kind": "location", "id": "town"},
                "reservations": [],
            },
        },
    )
    monkeypatch.setattr(kernel, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 20}, False))

    sneak = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "sneak", "npc_id": "local"})
    assert sneak["success"] is True
    assert "sneaking" not in engine.get_character("c", "hero")["conditions"]
    options = kernel.quote("c", "hero", {"action": "options"})
    assert options["services"] == [{
        "id": "inn", "kind": "lodging", "name": "The Inn", "price": 2.0,
        "currency_key": "gp", "duration_minutes": 480, "available_beds": 1,
    }]

    rental = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "rent_lodging", "service_id": "inn"})
    assert rental["duration_minutes"] == 480
    assert rental["occupancy"] == 1
    assert _balance(engine, "character", "hero") == 3
    assert _balance(engine, "location", "town") == 2
    with pytest.raises(PlayerInteractionError):
        kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "rent_lodging", "service_id": "inn"})
    assert _balance(engine, "character", "hero") == 3
    assert _balance(engine, "location", "town") == 2
