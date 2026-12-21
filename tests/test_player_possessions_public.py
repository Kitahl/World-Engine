"""Public possessions use canonical inventory rows and never client-owned terms."""
from __future__ import annotations

import importlib

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_possessions import PlayerPossessionKernel
from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError


def _storage_engine(tmp_path):
    engine = WorldEngine(tmp_path / "possessions-foundation.sqlite3")
    slot = engine.create_save_slot("Possessions foundation", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    return engine


def test_storage_default_state_is_active_and_explicit_state_is_retained(tmp_path):
    engine = _storage_engine(tmp_path)
    possessions = PlayerPossessionKernel(engine)

    possessions.save_storage("c", "town", location_id="town", kind="home", label="Hero's home")
    with engine._db() as db:
        row = db.execute(
            "SELECT state_json FROM player_possession_storages WHERE campaign_id='c' AND id='town'"
        ).fetchone()
        assert engine._loads(row["state_json"]) == {"active": True}

    possessions.save_storage(
        "c", "town", location_id="town", kind="home", label="Hero's home",
        state={"active": False, "reason": "destroyed"},
    )
    with engine._db() as db:
        row = db.execute(
            "SELECT state_json FROM player_possession_storages WHERE campaign_id='c' AND id='town'"
        ).fetchone()
        assert engine._loads(row["state_json"]) == {"active": False, "reason": "destroyed"}


def test_save_storage_db_joins_caller_transaction_and_rolls_back(tmp_path):
    engine = _storage_engine(tmp_path)
    possessions = PlayerPossessionKernel(engine)

    with pytest.raises(RuntimeError, match="abort"):
        with engine._write_db() as db:
            possessions.save_storage_db(
                db, "c", "town", location_id="town", kind="home", label="Hero's home"
            )
            raise RuntimeError("abort")
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM player_possession_storages WHERE campaign_id='c' AND id='town'"
        ).fetchone() is None


def test_save_storage_db_requires_caller_transaction(tmp_path):
    engine = _storage_engine(tmp_path)
    possessions = PlayerPossessionKernel(engine)

    with engine._db() as db:
        with pytest.raises(RuntimeError, match="outer transaction"):
            possessions.save_storage_db(
                db, "c", "town", location_id="town", kind="home", label="Hero's home"
            )


def test_inactive_storage_is_unavailable_at_reference_boundary(tmp_path):
    engine = _storage_engine(tmp_path)
    possessions = PlayerPossessionKernel(engine)
    possessions.save_storage(
        "c", "town", location_id="town", kind="home", label="Hero's home", state={"active": False}
    )

    with engine._db() as db:
        actor = possessions._actor_db(db, "c", "hero")
        with pytest.raises(KeyError, match="storage is not available"):
            possessions._storage_db(db, "c", actor, "town", mutate=False)
        with pytest.raises(KeyError, match="storage is not available"):
            possessions.validate_references_db(
                db, "c", "hero", {"action": "store", "storage_id": "town"}
            )


def test_possessions_contract_requires_exact_action_fields():
    assert validate_action("player.possessions.interact", {"action": "rent", "storage_id": "locker"}) == {"action": "rent", "storage_id": "locker"}
    assert validate_action("player.possessions.interact", {"action": "store", "storage_id": "locker", "item_id": "crate", "qty": 1})["qty"] == 1
    for payload in (
        {"action": "store", "storage_id": "locker"},
        {"action": "rent", "storage_id": "locker", "item_id": "crate"},
        {"action": "mark", "storage_id": "locker", "item_id": "crate", "state": "owned"},
    ):
        with pytest.raises(ActionContractError) as rejected:
            validate_action("player.possessions.interact", payload)
        assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    with pytest.raises(ActionContractError) as rejected:
        validate_action("player.possessions.interact", {"action": "borrow", "npc_id": "friend", "item_id": "crate"})
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"


def test_public_storage_transfer_rental_replay_and_private_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "possessions-public-test-key-2026")
    api = importlib.import_module("app")
    from fastapi.testclient import TestClient

    engine = WorldEngine(tmp_path / "possessions.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Possessions", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=8, max_hp=8)
    engine.upsert_character("c", "other", "Other", location="town", hp=8, max_hp=8)
    engine.upsert_npc("c", "friend", "Friend", location="town", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.save_item_def("c", "crate", "Crate", metadata={"mass_kg": 2.0})
    engine.set_inventory_item("c", "character", "hero", "crate", 3)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 10)
    engine.save_possession_storage("c", "town", location_id="town", kind="warehouse", label="Public locker", terms={"rent_amount": 2, "rent_minutes": 60, "currency_key": "gp"})
    engine.save_possession_storage("c", "far", location_id="far", kind="cache", label="Private cache", visibility="private", controller_character_id="other")
    headers = {"Authorization": "Bearer possessions-public-test-key-2026"}

    def call(parameters, key, *, actor="hero"):
        return {
            "campaign_id": "c", "mode": "execute", "actor_kind": "character", "actor_id": actor,
            "expected_revision": engine.get_campaign("c")["revision"], "idempotency_key": key,
            "intents": [{"capability": "player.possessions.interact", "parameters": parameters}],
        }

    with TestClient(api.app) as client:
        options = client.post("/api/turn", headers=headers, json=call({"action": "options"}, "options"))
        assert options.status_code == 200, options.text
        wire = options.json()
        assert "town" in str(wire) and "private-cache" not in str(wire)
        before = engine.get_campaign("c")
        stored = client.post("/api/turn", headers=headers, json=call({"action": "store", "storage_id": "town", "item_id": "crate", "qty": 2}, "store"))
        assert stored.status_code == 200, stored.text
        assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 1
        assert engine.get_inventory_items("c", "location", "town")[0]["qty"] == 2
        assert engine.get_campaign("c")["revision"] > before["revision"]
        replay = client.post("/api/turn", headers=headers, json=call({"action": "store", "storage_id": "town", "item_id": "crate", "qty": 2}, "store"))
        assert replay.status_code == 200, replay.text
        assert engine.get_inventory_items("c", "location", "town")[0]["qty"] == 2
        retrieved = client.post("/api/turn", headers=headers, json=call({"action": "retrieve", "storage_id": "town", "item_id": "crate", "qty": 1}, "retrieve"))
        assert retrieved.status_code == 200, retrieved.text
        assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 2
        assert engine.get_inventory_items("c", "location", "town")[0]["qty"] == 1
        gift = client.post("/api/turn", headers=headers, json=call({"action": "gift", "npc_id": "friend", "item_id": "crate", "qty": 1}, "gift"))
        assert gift.status_code == 200, gift.text
        assert engine.get_inventory_items("c", "npc", "friend")[0]["qty"] == 1
        rented = client.post("/api/turn", headers=headers, json=call({"action": "rent", "storage_id": "town"}, "rent"))
        assert rented.status_code == 200, rented.text
        with engine._db() as db:
            lease = db.execute("SELECT expires_world_time FROM player_possession_access WHERE campaign_id='c' AND storage_id='town' AND character_id='hero'").fetchone()
            provenance = db.execute("SELECT event_kind,state FROM player_possession_provenance WHERE campaign_id='c' ORDER BY id").fetchall()
            assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id='town'").fetchone() is not None
        assert lease is not None and provenance[-1][0] == "gift"

        hidden = client.post("/api/turn", headers=headers, json=call({"action": "store", "storage_id": "far", "item_id": "crate", "qty": 1}, "hidden"))
        assert hidden.status_code == 200, hidden.text
        assert hidden.json()["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_inventory_items("c", "location", "town")[0]["qty"] == 1

    reopened = WorldEngine(engine.db_path)
    assert reopened.get_inventory_items("c", "location", "town")[0]["qty"] == 1
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_possession_provenance WHERE campaign_id='c'").fetchone()[0] >= 3
