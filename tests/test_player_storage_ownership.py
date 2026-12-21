"""Public storage access and ownership are separate from container visibility."""

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine


def _world(tmp_path, kind="container"):
    engine = WorldEngine(tmp_path / "storage.sqlite3")
    engine.ensure_campaign(
        "c", "Storage", datetime(1492, 1, 1, tzinfo=timezone.utc).isoformat()
    )
    engine.upsert_location("c", "store", "Store")
    for actor in ("hero", "other"):
        engine.upsert_character("c", actor, actor.title(), location="store")
    slot = engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "grain", "Grain", metadata={"mass_kg": 1})
    engine.set_inventory_item("c", "character", "hero", "grain", 4)
    engine.set_inventory_item("c", "character", "other", "grain", 4)
    engine.save_possession_storage(
        "c", "store", location_id="store", kind=kind, label=kind
    )
    return engine, slot["slot_id"]


def _turn(engine, actor, action, key, **parameters):
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor,
        mode="execute",
        intents=[
            {
                "capability": "player.possessions.interact",
                "parameters": {"action": action, **parameters},
            }
        ],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


@pytest.mark.parametrize("kind", ["container", "home", "cache", "warehouse"])
def test_four_storage_kinds_preserve_ownership_reopen_and_retrieval(tmp_path, kind):
    engine, slot = _world(tmp_path, kind)
    started = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    put = _turn(
        engine, "hero", "store", "put", storage_id="store", item_id="grain", qty=2
    )
    assert put["status"] == "completed", put
    assert (
        datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - started
    ).total_seconds() == 60
    with engine._db() as db:
        event = db.execute(
            "SELECT sensitivity,scope_type,principal_id FROM events WHERE event_type='player_possessions' AND campaign_id='c'"
        ).fetchone()
        assert tuple(event) == ("PRIVATE", "ENTITY", "hero")
    engine.bind_save_slot_character(slot, "other")
    before = engine.get_campaign("c")
    for action in ("retrieve", "store"):
        rejected = _turn(
            engine,
            "other",
            action,
            "other-" + action,
            storage_id="store",
            item_id="grain",
            qty=1,
        )
        assert rejected["status"] == "failed"
        assert rejected["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_campaign("c") == before
    options = _turn(engine, "other", "options", "other-options")
    assert options["steps"][0]["result"]["storages"][0]["items"] == []
    engine.bind_save_slot_character(slot, "hero")
    engine = WorldEngine(engine.db_path)
    retrieved = _turn(
        engine, "hero", "retrieve", "get", storage_id="store", item_id="grain", qty=2
    )
    assert retrieved["status"] == "completed", retrieved
    assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 4
    before_replay = engine.get_campaign("c")
    replay = _turn(
        engine, "hero", "retrieve", "get", storage_id="store", item_id="grain", qty=2
    )
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == before_replay


def test_time_failure_rolls_back_possessions_and_receipt(tmp_path, monkeypatch):
    from world_engine.player_possessions import PlayerPossessionKernel
    from world_engine.simulation import SimulationKernel

    engine, _ = _world(tmp_path)
    before = engine.get_campaign("c")

    def fail(*args, **kwargs):
        raise RuntimeError("clock failure")

    monkeypatch.setattr(SimulationKernel, "advance_db", fail)
    with pytest.raises(RuntimeError, match="clock failure"):
        PlayerPossessionKernel(engine).interact(
            "c",
            "store",
            "character",
            "hero",
            {
                "storage_id": "store",
                "item_id": "grain",
                "qty": 2,
                "_server_execution_key": "rollback",
            },
        )
    assert engine.get_campaign("c") == before
    assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 4
    with engine._db() as db:
        for table in (
            "player_possession_commands",
            "player_possession_claims",
            "player_possession_provenance",
        ):
            assert db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] == 0


def test_gift_hidden_target_is_unavailable_without_mutation(tmp_path):
    engine, _ = _world(tmp_path)
    engine.upsert_npc("c", "hidden", "Hidden", location="store")
    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET stats_json=? WHERE campaign_id='c' AND id='hidden'",
            ('{"hidden":true}',),
        )
    before = engine.get_campaign("c")
    rejected = _turn(
        engine, "hero", "gift", "hidden-gift", npc_id="hidden", item_id="grain", qty=1
    )
    assert rejected["status"] == "failed"
    assert rejected["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_campaign("c") == before
    assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 4


def test_minimum_rental_starts_at_action_completion(tmp_path):
    from world_engine.economy import EconomyKernel

    engine, _ = _world(tmp_path)
    engine.save_possession_storage(
        "c",
        "store",
        location_id="store",
        kind="container",
        label="Locker",
        terms={"rent_amount": 1, "rent_minutes": 1, "currency_key": "gp"},
    )
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 2)
    rented = _turn(engine, "hero", "rent", "rent", storage_id="store")
    assert rented["status"] == "completed", rented
    expiry = datetime.fromisoformat(rented["steps"][0]["result"]["expires_world_time"])
    assert (
        expiry - datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    ).total_seconds() == 60
    options = _turn(engine, "hero", "options", "after-rent")
    assert options["steps"][0]["result"]["storages"][0]["leased"] is True


@pytest.mark.parametrize("state", ["lost", "abandoned"])
def test_lost_retains_title_but_abandoned_can_be_lawfully_recovered(tmp_path, state):
    engine, slot = _world(tmp_path)
    assert (
        _turn(
            engine, "hero", "store", "put", storage_id="store", item_id="grain", qty=2
        )["status"]
        == "completed"
    )
    marked = _turn(
        engine, "hero", "mark", "mark", storage_id="store", item_id="grain", state=state
    )
    assert marked["status"] == "completed", marked
    with engine._db() as db:
        claim = db.execute(
            "SELECT state,owner_id FROM player_possession_claims WHERE holder_kind='location' AND campaign_id='c'"
        ).fetchone()
        assert claim["state"] == state
        assert claim["owner_id"] == ("hero" if state == "lost" else None)
    engine.bind_save_slot_character(slot, "other")
    result = _turn(
        engine,
        "other",
        "retrieve",
        "recover-other",
        storage_id="store",
        item_id="grain",
        qty=2,
    )
    assert result["status"] == ("failed" if state == "lost" else "completed"), result
    if state == "lost":
        engine.bind_save_slot_character(slot, "hero")
        assert (
            _turn(
                engine,
                "hero",
                "retrieve",
                "recover-owner",
                storage_id="store",
                item_id="grain",
                qty=2,
            )["status"]
            == "completed"
        )
