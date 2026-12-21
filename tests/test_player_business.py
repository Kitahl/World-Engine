from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.save_slots import SaveSlotKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
) -> dict[str, Any]:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode=mode,
        intents=[{"capability": "player.business.interact", "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )
    assert result["status"] == ("planned" if mode == "plan" else "completed")
    return result


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Player business", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_npc("c", "rival", "Rival", hp=10, max_hp=10, location="town")
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "grain", "Grain", base_price=1)
    engine.save_item_def("c", "flour", "Flour", base_price=3)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','milling','craft','{"grain":2}','flour',1,
                      NULL,10,1,NULL,'{}',?)""",
            (now,),
        )
        economy = EconomyKernel(engine)
        economy._set_inventory_qty_db(db, "c", "character", "hero", "grain", 4)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 7)
        economy._set_inventory_qty_db(db, "c", "npc", "rival", "grain", 4)

    economy = EconomyKernel(engine)
    economy.save_producer(
        "c", "hero-mill", "town", "character", "hero", "milling", batches_per_day=24
    )
    economy.save_producer(
        "c", "idle-mill", "town", "character", "hero", "milling", batches_per_day=0
    )
    economy.save_producer(
        "c", "remote-mill", "remote", "character", "hero", "milling", batches_per_day=0
    )
    economy.save_producer(
        "c", "rival-mill", "town", "npc", "rival", "milling", batches_per_day=0
    )
    economy.save_market(
        "c", "hero-shop", "town", "Hero Shop", owner_kind="character", owner_id="hero"
    )
    economy.set_market_item("c", "hero-shop", "flour", demand_per_day=0)
    economy.save_market(
        "c",
        "remote-shop",
        "remote",
        "Remote Shop",
        owner_kind="character",
        owner_id="hero",
    )
    economy.set_market_item("c", "remote-shop", "flour", demand_per_day=0)
    economy.save_market(
        "c", "rival-shop", "town", "Rival Shop", owner_kind="npc", owner_id="rival"
    )
    economy.set_market_item("c", "rival-shop", "flour", demand_per_day=0)
    return engine


def _state(engine: WorldEngine) -> dict[str, Any]:
    with engine._db() as db:
        economy = EconomyKernel(engine)
        campaign = db.execute(
            "SELECT world_time,revision FROM campaigns WHERE id='c'"
        ).fetchone()
        return {
            "campaign": tuple(campaign),
            "grain": economy._inventory_qty_db(db, "c", "character", "hero", "grain"),
            "flour": economy._inventory_qty_db(db, "c", "character", "hero", "flour"),
            "gp": economy._balance_db(db, "c", "character", "hero", "gp"),
            "transactions": db.execute(
                """SELECT COUNT(*) FROM economy_transactions
                    WHERE campaign_id='c' AND kind='player_business_operation'"""
            ).fetchone()[0],
        }


def test_public_owned_business_operates_one_real_funded_recipe_batch(
    tmp_path: Path,
) -> None:
    path = tmp_path / "business.sqlite3"
    engine = _world(path)

    options = _turn(engine, {"action": "options"}, "business-options")["steps"][0][
        "result"
    ]
    assert [row["producer_id"] for row in options["producers"]] == [
        "hero-mill",
        "idle-mill",
    ]
    assert [row["market_id"] for row in options["markets"]] == ["hero-shop"]
    assert options["producers"][0]["available"] is True
    assert options["producers"][0]["recipe"]["funded"] is True
    assert options["producers"][0]["recipe"]["inputs"] == [
        {
            "item_id": "grain",
            "name": "Grain",
            "quantity": 2.0,
            "owned_quantity": 4.0,
            "available": True,
        }
    ]

    before_plan = _state(engine)
    planned = _turn(
        engine,
        {"action": "operate", "producer_id": "hero-mill"},
        "plan-mill",
        mode="plan",
    )
    assert planned["action_time"]["entries"][0]["planned_minutes"] == 60
    assert _state(engine) == before_plan

    result = _turn(
        engine, {"action": "operate", "producer_id": "hero-mill"}, "operate-mill"
    )
    operation = result["steps"][0]["result"]
    assert operation["success"] is True
    assert operation["status"] == "completed_interval"
    assert operation["producer_id"] == "hero-mill"
    assert operation["produced"] is True
    assert operation["production_batches"] == 1
    assert operation["duration_minutes"] == 60
    after = _state(engine)
    assert after["grain"] == pytest.approx(before_plan["grain"] - 2)
    assert after["flour"] == pytest.approx(before_plan["flour"] + 1)
    assert after["gp"] == pytest.approx(before_plan["gp"])
    assert after["transactions"] == before_plan["transactions"] + 1
    assert operation["inventory_deltas"] == [
        {"key": "flour", "before": 0.0, "after": 1.0, "delta": 1.0},
        {"key": "grain", "before": 4.0, "after": 2.0, "delta": -2.0},
    ]
    assert operation["balance_deltas"] == []
    before_time = datetime.fromisoformat(before_plan["campaign"][0])
    after_time = datetime.fromisoformat(after["campaign"][0])
    assert (after_time - before_time).total_seconds() == 60 * 60

    reopened = WorldEngine(path)
    replay = _turn(
        reopened, {"action": "operate", "producer_id": "hero-mill"}, "operate-mill"
    )
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == result["steps"]
    assert _state(reopened) == after

    status = _turn(
        reopened, {"action": "status", "producer_id": "hero-mill"}, "business-status"
    )["steps"][0]["result"]["business"]
    assert status["recipe"]["inputs"][0]["owned_quantity"] == pytest.approx(2)
    assert status["recipe"]["output"]["quantity"] == pytest.approx(1)
    with reopened._db() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize(
    "producer_id,deplete", [("idle-mill", False), ("hero-mill", True)]
)
def test_public_business_interval_can_complete_without_output(
    tmp_path: Path, producer_id: str, deplete: bool
) -> None:
    engine = _world(tmp_path / f"no-output-{producer_id}.sqlite3")
    if producer_id == "idle-mill":
        with engine._write_db() as db:
            db.execute(
                """UPDATE economy_producers SET active=0
                    WHERE campaign_id='c' AND id='hero-mill'"""
            )
    if deplete:
        with engine._write_db() as db:
            EconomyKernel(engine)._set_inventory_qty_db(
                db, "c", "character", "hero", "grain", 0
            )
    before = _state(engine)
    completed = _turn(
        engine,
        {"action": "operate", "producer_id": producer_id},
        f"operate-{producer_id}",
    )["steps"][0]["result"]
    after = _state(engine)
    assert completed["status"] == "completed_interval"
    assert completed["produced"] is False
    assert completed["production_batches"] == 0
    assert completed["inventory_deltas"] == []
    assert completed["balance_deltas"] == []
    assert after["grain"] == pytest.approx(before["grain"])
    assert after["flour"] == pytest.approx(before["flour"])
    assert after["gp"] == pytest.approx(before["gp"])
    assert after["transactions"] == before["transactions"] + 1
    assert (
        datetime.fromisoformat(after["campaign"][0])
        - datetime.fromisoformat(before["campaign"][0])
    ).total_seconds() == 60 * 60


@pytest.mark.parametrize("producer_id", ["rival-mill", "remote-mill", "missing-mill"])
def test_public_business_hides_foreign_remote_and_unknown_producers(
    tmp_path: Path, producer_id: str
) -> None:
    engine = _world(tmp_path / f"{producer_id}.sqlite3")
    before = _state(engine)
    denied = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[
            {
                "capability": "player.business.interact",
                "parameters": {"action": "operate", "producer_id": producer_id},
            }
        ],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=f"deny-{producer_id}",
    )
    assert denied["status"] == "failed"
    assert denied["steps"][0]["error"] == {
        "code": "ACTION_REFERENCE_NOT_AVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert _state(engine) == before
