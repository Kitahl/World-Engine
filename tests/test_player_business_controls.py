"""End-to-end controls for existing character- and faction-owned producers."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel
from world_engine.player_business import (
    PlayerBusinessError,
    PlayerBusinessKernel,
)
from world_engine.save_slots import SaveSlotKernel
from world_engine.simulation import SimulationKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    actor_id: str,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        mode=mode,
        intents=[
            {"capability": "player.business.interact", "parameters": parameters}
        ],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def _world(path: Path) -> tuple[WorldEngine, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Business controls", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character(
        "c", "member", "Member", hp=10, max_hp=10, location="town"
    )
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.upsert_faction("c", "guild", "Guild")
    organizations = OrganizationKernel(engine)
    organizations.save_profile(
        "c", "guild", kind="guild", objectives=[], visibility="private"
    )
    organizations.save_role(
        "c", "guild", "director", title="Director", rank=10
    )
    organizations.set_membership(
        "c", "guild", "character", "hero", eligible_role_ids=["director"]
    )
    organizations.set_membership(
        "c", "guild", "character", "member", eligible_role_ids=["director"]
    )
    organizations.assign_role("c", "guild", "director", "character", "hero")

    engine.save_item_def("c", "grain", "Grain", base_price=1)
    engine.save_item_def("c", "flour", "Flour", base_price=3)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','milling','craft','{"grain":2}','flour',1,
                      NULL,10,1,NULL,'{}',?)""",
            (engine._now(),),
        )
        economy = EconomyKernel(engine)
        economy._set_inventory_qty_db(
            db, "c", "character", "hero", "grain", 10
        )
        economy._set_inventory_qty_db(db, "c", "faction", "guild", "grain", 10)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 7)
        economy._set_balance_db(db, "c", "faction", "guild", "gp", 11)

    economy = EconomyKernel(engine)
    economy.save_producer(
        "c",
        "hero-mill",
        "town",
        "character",
        "hero",
        "milling",
        batches_per_day=24,
        state={"source": "authored-character"},
    )
    economy.save_producer(
        "c",
        "guild-mill",
        "town",
        "faction",
        "guild",
        "milling",
        batches_per_day=24,
        active=False,
        state={"source": "authored-faction"},
    )
    return engine, "slot:c"


def _producer(engine: WorldEngine, producer_id: str) -> dict[str, Any]:
    with engine._db() as db:
        return dict(
            db.execute(
                "SELECT * FROM economy_producers WHERE campaign_id='c' AND id=?",
                (producer_id,),
            ).fetchone()
        )


def _qty(engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", owner_kind, owner_id, item_id
        )


def test_public_pause_resume_persists_and_changes_real_scheduler_output(
    tmp_path: Path,
) -> None:
    path = tmp_path / "business-controls.sqlite3"
    engine, _slot_id = _world(path)

    options = _turn(engine, "hero", {"action": "options"}, "options")["steps"][0][
        "result"
    ]
    assert [row["producer_id"] for row in options["producers"]] == [
        "guild-mill",
        "hero-mill",
    ]
    hero_option = next(
        row for row in options["producers"] if row["producer_id"] == "hero-mill"
    )
    assert hero_option["active"] is True
    assert hero_option["actions"] == ["status", "operate", "pause"]

    primed = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 5}}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key="prime-partial-production",
    )
    assert primed["status"] == "completed", primed

    before_plan = {
        "campaign": engine.get_campaign("c"),
        "producer": _producer(engine, "hero-mill"),
        "grain": _qty(engine, "character", "hero", "grain"),
        "flour": _qty(engine, "character", "hero", "flour"),
    }
    planned = _turn(
        engine,
        "hero",
        {"action": "pause", "producer_id": "hero-mill"},
        "plan-pause",
        mode="plan",
    )
    assert planned["status"] == "planned"
    assert planned["action_time"]["entries"][0]["planned_minutes"] == 0
    assert _producer(engine, "hero-mill") == before_plan["producer"]
    assert engine.get_campaign("c") == before_plan["campaign"]

    paused = _turn(
        engine,
        "hero",
        {"action": "pause", "producer_id": "hero-mill"},
        "pause",
    )
    assert paused["status"] == "completed", paused
    pause_result = paused["steps"][0]["result"]
    assert pause_result == {
        "version": "WE-PLAYER-BUSINESS-1.5",
        "action": "pause",
        "success": True,
        "status": "production_control_updated",
        "producer_id": "hero-mill",
        "owner_kind": "character",
        "owner_id": "hero",
        "active": False,
        "changed": True,
        "duration_minutes": 0,
        "revision": pause_result["revision"],
    }
    paused_row = _producer(engine, "hero-mill")
    assert paused_row["active"] == 0
    assert (
        paused_row["last_processed_world_time"]
        == before_plan["producer"]["last_processed_world_time"]
    )
    for column in (
        "owner_kind",
        "owner_id",
        "location_id",
        "recipe_id",
        "batches_per_day",
        "work_credit",
        "max_batches_per_step",
    ):
        assert paused_row[column] == before_plan["producer"][column]
    assert json.loads(paused_row["state_json"]) == {
        "source": "authored-character",
        "production_control_pause_v1": {
            "world_time": before_plan["campaign"]["world_time"]
        },
    }
    assert engine.get_campaign("c")["world_time"] == before_plan["campaign"][
        "world_time"
    ]
    assert _qty(engine, "character", "hero", "grain") == before_plan["grain"]
    assert _qty(engine, "character", "hero", "flour") == before_plan["flour"]

    waited = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 180}}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key="wait-paused",
    )
    assert waited["status"] == "completed", waited
    assert _qty(engine, "character", "hero", "grain") == before_plan["grain"]
    assert _qty(engine, "character", "hero", "flour") == before_plan["flour"]

    resumed = _turn(
        engine,
        "hero",
        {"action": "resume", "producer_id": "hero-mill"},
        "resume",
    )
    assert resumed["status"] == "completed", resumed
    assert resumed["steps"][0]["result"]["active"] is True
    resume_time = engine.get_campaign("c")["world_time"]
    resumed_row = _producer(engine, "hero-mill")
    paused_at = datetime.fromisoformat(before_plan["campaign"]["world_time"])
    last_processed = datetime.fromisoformat(
        before_plan["producer"]["last_processed_world_time"]
    )
    resumed_at = datetime.fromisoformat(resume_time)
    assert resumed_row["last_processed_world_time"] == (
        last_processed + (resumed_at - paused_at)
    ).isoformat()
    assert resumed_row["state_json"] == before_plan["producer"]["state_json"]

    reopened = WorldEngine(path)
    stale_replay = _turn(
        reopened,
        "hero",
        {"action": "pause", "producer_id": "hero-mill"},
        "pause",
    )
    assert stale_replay["idempotent_replay"] is True
    assert _producer(reopened, "hero-mill")["active"] == 1

    operated = _turn(
        reopened,
        "hero",
        {"action": "operate", "producer_id": "hero-mill"},
        "operate-after-resume",
    )
    assert operated["status"] == "completed", operated
    operation = operated["steps"][0]["result"]
    assert operation["production_batches"] == 1
    assert operation["inventory_deltas"] == [
        {"key": "flour", "before": 0.0, "after": 1.0, "delta": 1.0},
        {"key": "grain", "before": 10.0, "after": 8.0, "delta": -2.0},
    ]
    operated_row = _producer(reopened, "hero-mill")
    assert operated_row["work_credit"] == 0
    assert (
        datetime.fromisoformat(reopened.get_campaign("c")["world_time"])
        - datetime.fromisoformat(operated_row["last_processed_world_time"])
    ).total_seconds() == 5 * 60
    with reopened._db() as db:
        controls = db.execute(
            """SELECT COUNT(*) FROM economy_transactions
               WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero'
                 AND kind='player_business_control'"""
        ).fetchone()[0]
        assert controls == 2
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_faction_business_requires_current_resource_leader_and_uses_faction_ledger(
    tmp_path: Path,
) -> None:
    path = tmp_path / "faction-business.sqlite3"
    engine, slot_id = _world(path)
    slots = SaveSlotKernel(engine)

    slots.bind_character(slot_id, "member")
    member_options = _turn(
        engine, "member", {"action": "options"}, "member-options"
    )["steps"][0]["result"]
    assert member_options["producers"] == []
    denied = _turn(
        engine,
        "member",
        {"action": "resume", "producer_id": "guild-mill"},
        "member-resume",
    )
    assert denied["status"] == "failed"
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _producer(engine, "guild-mill")["active"] == 0

    slots.bind_character(slot_id, "hero")
    resumed = _turn(
        engine,
        "hero",
        {"action": "resume", "producer_id": "guild-mill"},
        "leader-resume",
    )
    assert resumed["status"] == "completed", resumed
    assert resumed["steps"][0]["result"]["owner_kind"] == "faction"
    assert resumed["steps"][0]["result"]["owner_id"] == "guild"

    stopped_personal = _turn(
        engine,
        "hero",
        {"action": "pause", "producer_id": "hero-mill"},
        "pause-personal-before-faction-operation",
    )
    assert stopped_personal["status"] == "completed", stopped_personal

    hero_grain = _qty(engine, "character", "hero", "grain")
    faction_grain = _qty(engine, "faction", "guild", "grain")
    operated = _turn(
        engine,
        "hero",
        {"action": "operate", "producer_id": "guild-mill"},
        "leader-operate",
    )
    assert operated["status"] == "completed", operated
    operation = operated["steps"][0]["result"]
    assert operation["owner_kind"] == "faction"
    assert operation["production_batches"] == 1
    assert _qty(engine, "faction", "guild", "grain") == faction_grain - 2
    assert _qty(engine, "faction", "guild", "flour") == 1
    assert _qty(engine, "character", "hero", "grain") == hero_grain
    assert _qty(engine, "character", "hero", "flour") == 0

    # Resolution is only a hint. Remove the hero's canonical leader authority
    # after it succeeds and prove commit revalidates instead of trusting it.
    kernel = PlayerBusinessKernel(engine)
    with engine._db() as db:
        kernel.validate_references_db(
            db,
            "c",
            "hero",
            {"action": "pause", "producer_id": "guild-mill"},
        )
    OrganizationKernel(engine).assign_role(
        "c", "guild", "director", "character", "member"
    )
    before = _producer(engine, "guild-mill")
    with pytest.raises(PlayerBusinessError, match="unavailable"):
        kernel.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "pause",
                "producer_id": "guild-mill",
                "_server_execution_key": "stale-leader-pause",
            },
        )
    assert _producer(engine, "guild-mill") == before

    slots.bind_character(slot_id, "member")
    paused = _turn(
        engine,
        "member",
        {"action": "pause", "producer_id": "guild-mill"},
        "current-leader-pause",
    )
    assert paused["status"] == "completed", paused
    reopened = WorldEngine(path)
    status = _turn(
        reopened,
        "member",
        {"action": "status", "producer_id": "guild-mill"},
        "reopened-status",
    )["steps"][0]["result"]["business"]
    assert status["active"] is False
    assert status["actions"] == ["status", "resume"]


def test_operation_rolls_back_if_scheduler_changes_producer_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _slot_id = _world(tmp_path / "identity-race.sqlite3")
    before = {
        "campaign": engine.get_campaign("c"),
        "producer": _producer(engine, "hero-mill"),
        "hero_grain": _qty(engine, "character", "hero", "grain"),
        "hero_flour": _qty(engine, "character", "hero", "flour"),
        "guild_grain": _qty(engine, "faction", "guild", "grain"),
        "guild_flour": _qty(engine, "faction", "guild", "flour"),
    }
    original_advance = SimulationKernel.advance_db

    def _advance_then_transfer(
        simulation: SimulationKernel,
        db: Any,
        campaign_id: str,
        minutes: int,
        **kwargs: Any,
    ) -> dict[str, Any]:
        result = original_advance(
            simulation, db, campaign_id, minutes, **kwargs
        )
        db.execute(
            """UPDATE economy_producers
                  SET owner_kind='faction',owner_id='guild'
                WHERE campaign_id=? AND id='hero-mill'""",
            (campaign_id,),
        )
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", _advance_then_transfer)
    with pytest.raises(PlayerBusinessError, match="changed during operation"):
        PlayerBusinessKernel(engine).dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "operate",
                "producer_id": "hero-mill",
                "_server_execution_key": "identity-race",
            },
        )

    assert engine.get_campaign("c") == before["campaign"]
    assert _producer(engine, "hero-mill") == before["producer"]
    assert _qty(engine, "character", "hero", "grain") == before["hero_grain"]
    assert _qty(engine, "character", "hero", "flour") == before["hero_flour"]
    assert _qty(engine, "faction", "guild", "grain") == before["guild_grain"]
    assert _qty(engine, "faction", "guild", "flour") == before["guild_flour"]
    with engine._db() as db:
        assert db.execute(
            """SELECT 1 FROM economy_transactions
                 WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero'
                   AND tx_key='identity-race'"""
        ).fetchone() is None
