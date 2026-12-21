from __future__ import annotations

from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_organizations import (
    PlayerOrganizationError,
    PlayerOrganizationKernel,
)
from world_engine.save_slots import SaveSlotKernel


def _world(path: Path) -> tuple[WorldEngine, PlayerOrganizationKernel, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Resources", "1492-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character("c", "friend", "Friend", hp=10, max_hp=10, location="town")
    engine.upsert_character("c", "outsider", "Outsider", hp=10, max_hp=10, location="town")
    slot = SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "apple", "Apple")
    kernel = PlayerOrganizationKernel(engine)
    formed = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={
            "action": "form", "name": "Lantern Circle", "purpose": "Mutual aid.",
            "_server_execution_key": "form",
        },
    )
    faction_id = formed["organization"]["faction_id"]
    slots = SaveSlotKernel(engine)
    slots.bind_character(slot["slot_id"], "friend")
    kernel.dispatch(
        "c", actor_kind="character", actor_id="friend",
        payload={
            "action": "join", "faction_id": faction_id,
            "_server_execution_key": "friend-joins",
        },
    )
    slots.bind_character(slot["slot_id"], "hero")
    with engine._write_db() as db:
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "character", "friend", "gp", 100.0)
        economy._set_inventory_qty_db(db, "c", "character", "friend", "apple", 8.0)
    return engine, kernel, faction_id


def _bind(engine: WorldEngine, actor_id: str) -> None:
    SaveSlotKernel(engine).bind_character("slot:c", actor_id)


def _policy(kernel: PlayerOrganizationKernel, faction_id: str, *, labor: int = 60) -> dict:
    return kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={
            "action": "set_resource_policy", "faction_id": faction_id,
            "currency_key": "gp", "max_money_contribution": 50,
            "max_item_contribution_qty": 10, "max_labor_minutes": labor,
            "max_money_benefit": 50, "max_item_benefit_qty": 10,
            "_server_execution_key": f"policy-{labor}",
        },
    )


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", kind, owner_id, "gp")


def _qty(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(db, "c", kind, owner_id, "apple")


def test_player_resource_actions_use_canonical_ledgers_and_exact_once_labor(
    tmp_path: Path,
) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    _policy(kernel, faction_id)
    _bind(engine, "friend")

    money = kernel.dispatch(
        "c", actor_kind="character", actor_id="friend",
        payload={"action": "contribute_money", "faction_id": faction_id,
                 "currency_key": "gp", "amount": 25,
                 "_server_execution_key": "money"},
    )
    item = kernel.dispatch(
        "c", actor_kind="character", actor_id="friend",
        payload={"action": "contribute_item", "faction_id": faction_id,
                 "item_id": "apple", "qty": 3, "_server_execution_key": "item"},
    )
    assert money["organization_balance"] == 25.0
    assert item["organization_qty"] == 3.0
    assert kernel.quote_duration(
        "c", "friend", {"action": "contribute_labor", "faction_id": faction_id, "minutes": 30}
    ) == 30
    before_labor = engine.get_campaign("c")["world_time"]
    labor_payload = {"action": "contribute_labor", "faction_id": faction_id,
                     "minutes": 30, "_server_execution_key": "labor"}
    labor = kernel.dispatch("c", actor_kind="character", actor_id="friend", payload=labor_payload)
    after_labor = engine.get_campaign("c")["world_time"]
    assert labor["duration_minutes"] == 30
    assert labor["available_labor_minutes"] == 30.0
    assert before_labor != after_labor
    assert kernel.dispatch("c", actor_kind="character", actor_id="friend", payload=labor_payload) == labor
    assert engine.get_campaign("c")["world_time"] == after_labor

    _bind(engine, "hero")
    kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "grant_money", "faction_id": faction_id, "member_id": "friend",
                 "currency_key": "gp", "amount": 5, "_server_execution_key": "grant-money"},
    )
    kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "grant_item", "faction_id": faction_id, "member_id": "friend",
                 "item_id": "apple", "qty": 1, "_server_execution_key": "grant-item"},
    )
    _bind(engine, "friend")
    status = kernel.dispatch(
        "c", actor_kind="character", actor_id="friend",
        payload={"action": "resource_status", "faction_id": faction_id},
    )
    assert (_balance(engine, "character", "friend"), _balance(engine, "faction", faction_id)) == (80.0, 20.0)
    assert (_qty(engine, "character", "friend"), _qty(engine, "faction", faction_id)) == (6.0, 2.0)
    assert status["resources"]["available_labor_minutes"] == 30.0
    # The adapter projects only limits, never the policy author.
    assert set(status["policy"]) == {
        "currency_key", "max_money_contribution", "max_item_contribution_qty",
        "max_labor_minutes", "max_money_benefit", "max_item_benefit_qty",
    }


def test_resource_authority_and_labor_failure_do_not_move_time_or_property(
    tmp_path: Path,
) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    _policy(kernel, faction_id, labor=5)
    _bind(engine, "friend")
    with pytest.raises(PermissionError):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="friend",
            payload={"action": "set_resource_policy", "faction_id": faction_id,
                     "currency_key": "gp", "max_money_contribution": 1,
                     "max_item_contribution_qty": 1, "max_labor_minutes": 1,
                     "max_money_benefit": 1, "max_item_benefit_qty": 1,
                     "_server_execution_key": "friend-policy"},
        )
    before = engine.get_campaign("c")["world_time"]
    with pytest.raises(ValueError, match="labor contribution exceeds"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="friend",
            payload={"action": "contribute_labor", "faction_id": faction_id,
                     "minutes": 10, "_server_execution_key": "too-much-labor"},
        )
    assert engine.get_campaign("c")["world_time"] == before
    _bind(engine, "hero")
    with pytest.raises(PermissionError):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "grant_money", "faction_id": faction_id, "member_id": "outsider",
                     "currency_key": "gp", "amount": 1, "_server_execution_key": "outsider-grant"},
        )
    assert _balance(engine, "faction", faction_id) == 0.0


def test_resource_schema_is_closed_and_migrates_old_command_receipts(tmp_path: Path) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    with pytest.raises(PlayerOrganizationError, match="exact"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "contribute_money", "faction_id": faction_id,
                     "currency_key": "gp", "amount": 1, "unexpected": True,
                     "_server_execution_key": "extra"},
        )
    with pytest.raises(PlayerOrganizationError, match="minutes"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "contribute_labor", "faction_id": faction_id,
                     "minutes": 0, "_server_execution_key": "zero"},
        )
    with engine._write_db() as db:
        db.execute("DROP INDEX IF EXISTS idx_player_organization_invite_cooldown")
        db.execute("DROP TABLE player_organization_commands")
        db.execute(
            """CREATE TABLE player_organization_commands (
                   campaign_id TEXT NOT NULL, command_id TEXT NOT NULL,
                   request_digest TEXT NOT NULL, actor_id TEXT NOT NULL,
                   action TEXT NOT NULL CHECK(action IN ('form','invite')),
                   faction_id TEXT, target_npc_id TEXT,
                   duration_minutes INTEGER NOT NULL CHECK(duration_minutes IN (0,5)),
                   result_json TEXT NOT NULL, revision INTEGER NOT NULL,
                   world_time TEXT NOT NULL, created_at TEXT NOT NULL,
                   PRIMARY KEY(campaign_id,command_id))"""
        )
        db.execute(
            """INSERT INTO player_organization_commands VALUES
               ('c','legacy','digest','hero','form',NULL,NULL,0,'{}',1,
                '1492-01-01T08:00:00+00:00','1492-01-01T08:00:00+00:00')"""
        )
        kernel.install_schema_db(db)
        receipt = db.execute(
            "SELECT action FROM player_organization_commands WHERE campaign_id='c' AND command_id='legacy'"
        ).fetchone()
        schema = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='player_organization_commands'"
        ).fetchone()["sql"]
    assert receipt["action"] == "form"
    assert "'contribute_labor'" in schema
    assert "BETWEEN 0 AND 1440" in schema.upper()
