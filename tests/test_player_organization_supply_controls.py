"""Public, actor-bound controls for existing association supply targets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.item_logistics import ItemLogisticsKernel
from world_engine.organizations import OrganizationKernel
from world_engine.player_organizations import PlayerOrganizationKernel
from world_engine.save_slots import SaveSlotKernel


START = datetime(1492, 7, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    parameters: dict[str, Any],
    key: str,
    *,
    mode: str = "execute",
    capability: str = "player.organizations.interact",
) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode=mode,
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def _balance(engine: WorldEngine, owner_kind: str, owner_id: str) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind=? AND owner_id=?
                 AND currency_key='gp'""",
            (owner_kind, owner_id),
        ).fetchone()
    return float(row[0]) if row is not None else 0.0


def _qty(
    engine: WorldEngine, owner_kind: str, owner_id: str, item_id: str = "ration"
) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", owner_kind, owner_id, item_id
        )


def _target(engine: WorldEngine, target_id: str = "guild-rations") -> dict[str, Any]:
    with engine._db() as db:
        row = db.execute(
            """SELECT * FROM item_logistics_targets
               WHERE campaign_id='c' AND id=?""",
            (target_id,),
        ).fetchone()
    assert row is not None
    return dict(row)


def _world(path: Path) -> tuple[WorldEngine, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Supply controls", START.isoformat())
    engine.ensure_campaign("other", "Foreign campaign", START.isoformat())
    engine.upsert_location("c", "source", "Source")
    engine.upsert_location("c", "destination", "Destination")
    engine.upsert_location("other", "source", "Other Source")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location="source"
    )
    engine.upsert_npc(
        "c", "quartermaster", "Quartermaster", hp=8, max_hp=8,
        location="source",
    )
    engine.upsert_npc(
        "c", "merchant", "Merchant", hp=8, max_hp=8, location="source"
    )
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "ration", "Ration", base_price=5)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c", "shop", "source", "Shop", owner_kind="npc", owner_id="merchant"
    )
    economy.set_market_item("c", "shop", "ration", target_stock=10)
    economy.save_route(
        "c", "road", "source", "destination", travel_hours=1,
        capacity_qty_per_day=20, risk=0, cost_per_qty=0,
    )
    engine.set_inventory_item("c", "npc", "merchant", "ration", 10)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "npc", "merchant", "gp", 0)

    formed = _turn(
        engine,
        {"action": "form", "name": "Lantern Circle", "purpose": "Mutual aid."},
        "form-supply-association",
    )
    assert formed["status"] == "completed", formed
    faction_id = str(
        formed["steps"][0]["result"]["organization"]["faction_id"]
    )
    OrganizationKernel(engine).set_membership(
        "c", faction_id, "npc", "quartermaster",
        eligible_role_ids=[], visibility="public", state={},
    )
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "faction", faction_id, "gp", 100)
        economy._set_balance_db(db, "c", "npc", "quartermaster", "gp", 7)
    ItemLogisticsKernel(engine).save_supply_target(
        "c",
        "guild-rations",
        owner_kind="faction",
        owner_id=faction_id,
        location_id="destination",
        item_id="ration",
        target_qty=6,
        reorder_point=2,
        order_qty=4,
        source_market_id="shop",
        route_id="road",
        reserve_balance=25,
        authorized_member_ids=["quartermaster"],
        cadence_hours=1,
    )
    return engine, faction_id


def test_public_status_pause_resume_drives_real_remote_procurement_and_delivery(
    tmp_path: Path,
) -> None:
    path = tmp_path / "supply.sqlite3"
    engine, faction_id = _world(path)

    status = _turn(
        engine, {"action": "supply_status", "faction_id": faction_id}, "status"
    )
    assert status["status"] == "completed", status
    public = status["steps"][0]["result"]
    assert public["targets"] == [
        {
            "target_id": "guild-rations",
            "enabled": True,
            "location_id": "destination",
            "item_id": "ration",
            "schedule": {
                "cadence_hours": 1,
                "next_due_world_time": (START + timedelta(hours=1)).isoformat(),
            },
            "blocker": None,
        }
    ]
    assert not ({"state", "route_id", "source_market_id", "reserve_balance",
                 "authorized_member_ids", "authorized_role_ids"} & set(public["targets"][0]))

    before_pause = _target(engine)
    paused = _turn(
        engine,
        {"action": "supply_pause", "faction_id": faction_id,
         "target_id": "guild-rations"},
        "pause",
    )
    assert paused["status"] == "completed", paused
    assert paused["steps"][0]["action_time"]["applied_minutes"] == 0
    assert paused["steps"][0]["result"]["changed"] is True
    after_pause = _target(engine)
    assert after_pause["enabled"] == 0
    for field in set(before_pause) - {"enabled", "updated_at"}:
        assert after_pause[field] == before_pause[field]

    balances_before = (_balance(engine, "faction", faction_id),
                       _balance(engine, "npc", "merchant"))
    stock_before = (_qty(engine, "npc", "merchant"),
                    _qty(engine, "location", "destination"))
    waited = _turn(
        engine, {"minutes": 120}, "wait-while-paused", capability="world.advance"
    )
    assert waited["status"] == "completed", waited
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM economy_shipments WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert balances_before == (_balance(engine, "faction", faction_id),
                               _balance(engine, "npc", "merchant"))
    assert stock_before == (_qty(engine, "npc", "merchant"),
                            _qty(engine, "location", "destination"))

    resumed_at = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    resumed = _turn(
        engine,
        {"action": "supply_resume", "faction_id": faction_id,
         "target_id": "guild-rations"},
        "resume",
    )
    assert resumed["status"] == "completed", resumed
    assert resumed["steps"][0]["result"]["target"]["schedule"][
        "next_due_world_time"
    ] == (resumed_at + timedelta(hours=1)).isoformat()

    due = _turn(
        engine, {"minutes": 60}, "advance-to-procurement", capability="world.advance"
    )
    assert due["status"] == "completed", due
    assert _qty(engine, "location", "destination") == 0
    with engine._db() as db:
        shipment = db.execute(
            """SELECT id,status,eta_world_time FROM economy_shipments
               WHERE campaign_id='c'"""
        ).fetchone()
        tx = db.execute(
            """SELECT total FROM economy_transactions
               WHERE campaign_id='c' AND kind='item_logistics_procurement'"""
        ).fetchone()
    assert shipment is not None and shipment["status"] == "in_transit"
    assert datetime.fromisoformat(shipment["eta_world_time"]) >= datetime.fromisoformat(
        engine.get_campaign("c")["world_time"]
    )

    delivered = _turn(
        engine, {"minutes": 60}, "advance-to-delivery", capability="world.advance"
    )
    assert delivered["status"] == "completed", delivered["steps"][0].get("error")
    assert _qty(engine, "npc", "merchant") == 6
    assert _qty(engine, "location", "destination") == 4
    assert sum(stock_before) == (
        _qty(engine, "npc", "merchant")
        + _qty(engine, "location", "destination")
    )
    goods_value = float(tx["total"])
    shipping_cost = 0.0
    assert shipping_cost == 0
    assert _balance(engine, "faction", faction_id) == balances_before[0] - goods_value
    assert _balance(engine, "npc", "merchant") == balances_before[1] + goods_value
    assert sum(balances_before) == (
        _balance(engine, "faction", faction_id)
        + _balance(engine, "npc", "merchant")
    )
    assert _balance(engine, "npc", "quartermaster") == 7

    balances_after = (_balance(engine, "faction", faction_id),
                      _balance(engine, "npc", "merchant"))
    settled = _turn(
        engine, {"minutes": 60}, "advance-after-delivery", capability="world.advance"
    )
    assert settled["status"] == "completed", settled["steps"][0].get("error")
    assert balances_after == (_balance(engine, "faction", faction_id),
                              _balance(engine, "npc", "merchant"))
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM economy_transactions
               WHERE campaign_id='c' AND kind='item_logistics_procurement'"""
        ).fetchone()[0] == 1
        order = db.execute(
            """SELECT status,shipment_id FROM item_logistics_orders
               WHERE campaign_id='c' AND target_id='guild-rations'"""
        ).fetchone()
    assert tuple(order) == ("completed", shipment["id"])


def test_public_replay_noop_plan_and_reopen_are_exact_and_nonmutating(
    tmp_path: Path,
) -> None:
    path = tmp_path / "replay.sqlite3"
    engine, faction_id = _world(path)
    parameters = {
        "action": "supply_pause", "faction_id": faction_id,
        "target_id": "guild-rations",
    }
    before_plan = (engine.get_campaign("c"), _target(engine))
    planned = _turn(engine, parameters, "plan-pause", mode="plan")
    assert planned["status"] == "planned", planned
    assert (engine.get_campaign("c"), _target(engine)) == before_plan

    first = _turn(engine, parameters, "pause-once")
    assert first["status"] == "completed", first
    snapshot = (engine.get_campaign("c"), _target(engine))
    with engine._db() as db:
        event_count = db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='player_organization_supply_control'"""
        ).fetchone()[0]
    replay = _turn(engine, parameters, "pause-once")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == first["steps"]
    assert (engine.get_campaign("c"), _target(engine)) == snapshot

    no_op = _turn(engine, parameters, "pause-again")
    assert no_op["status"] == "completed", no_op
    assert no_op["steps"][0]["result"]["changed"] is False
    assert (engine.get_campaign("c"), _target(engine)) == snapshot
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='player_organization_supply_control'"""
        ).fetchone()[0] == event_count

    reopened = WorldEngine(path)
    reopened_status = _turn(
        reopened,
        {"action": "supply_status", "faction_id": faction_id},
        "status-after-reopen",
    )
    assert reopened_status["status"] == "completed", reopened_status
    assert reopened_status["steps"][0]["result"]["targets"][0]["enabled"] is False
    reopened_replay = _turn(reopened, parameters, "pause-once")
    assert reopened_replay["steps"] == first["steps"]
    assert reopened_replay["idempotent_replay"] is True


def test_controls_require_current_leader_and_exact_faction_target(
    tmp_path: Path,
) -> None:
    engine, faction_id = _world(tmp_path / "authority.sqlite3")
    engine.upsert_faction("c", "outsiders", "Outsiders")
    ItemLogisticsKernel(engine).save_supply_target(
        "c", "merchant-rations", owner_kind="npc", owner_id="merchant",
        location_id="source", item_id="ration", target_qty=2,
        reorder_point=1, order_qty=1, source_market_id="shop", cadence_hours=1,
    )
    with engine._write_db() as db:
        # A foreign target row is sufficient to prove exact owner scoping; its
        # scheduler configuration remains trusted setup, not caller input.
        source = db.execute(
            """SELECT * FROM item_logistics_targets
               WHERE campaign_id='c' AND id='guild-rations'"""
        ).fetchone()
        columns = [row[1] for row in db.execute("PRAGMA table_info(item_logistics_targets)")]
        values = [source[column] for column in columns]
        values[columns.index("id")] = "outsider-rations"
        values[columns.index("owner_id")] = "outsiders"
        db.execute(
            f"INSERT INTO item_logistics_targets({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            values,
        )

    before = _target(engine)
    errors = []
    for index, target_id in enumerate(
        ("missing-rations", "outsider-rations", "merchant-rations")
    ):
        denied = _turn(
            engine,
            {"action": "supply_pause", "faction_id": faction_id,
             "target_id": target_id},
            f"denied-target-{index}",
        )
        assert denied["steps"][0]["status"] == "rejected_by_action_boundary"
        errors.append(denied["steps"][0]["error"]["code"])
    assert len(set(errors)) == 1
    assert _target(engine) == before

    planned = _turn(
        engine,
        {"action": "supply_pause", "faction_id": faction_id,
         "target_id": "guild-rations"},
        "authorized-plan",
        mode="plan",
    )
    assert planned["status"] == "planned", planned
    organizations = OrganizationKernel(engine)
    organizations.set_membership(
        "c", faction_id, "npc", "quartermaster",
        eligible_role_ids=["founder"], visibility="public", state={},
    )
    organizations.assign_role(
        "c", faction_id, "founder", "npc", "quartermaster"
    )
    revoked = _turn(
        engine,
        {"action": "supply_pause", "faction_id": faction_id,
         "target_id": "guild-rations"},
        "execute-after-revocation",
    )
    assert revoked["steps"][0]["status"] == "rejected_by_action_boundary"
    assert _target(engine) == before


def test_in_transit_guard_and_injected_failure_roll_back_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, faction_id = _world(tmp_path / "guards.sqlite3")
    advanced = _turn(
        engine, {"minutes": 60}, "create-shipment", capability="world.advance"
    )
    assert advanced["status"] == "completed", advanced
    target_before = _target(engine)
    with engine._db() as db:
        order_before = dict(db.execute(
            "SELECT * FROM item_logistics_orders WHERE campaign_id='c'"
        ).fetchone())
        shipment_before = dict(db.execute(
            "SELECT * FROM economy_shipments WHERE campaign_id='c'"
        ).fetchone())
    blocked = _turn(
        engine,
        {"action": "supply_pause", "faction_id": faction_id,
         "target_id": "guild-rations"},
        "pause-in-transit",
    )
    assert blocked["steps"][0]["status"] == "failed"
    assert _target(engine) == target_before
    with engine._db() as db:
        assert dict(db.execute(
            "SELECT * FROM item_logistics_orders WHERE campaign_id='c'"
        ).fetchone()) == order_before
        assert dict(db.execute(
            "SELECT * FROM economy_shipments WHERE campaign_id='c'"
        ).fetchone()) == shipment_before

    engine2, faction_id2 = _world(tmp_path / "rollback.sqlite3")
    revision_before = engine2.get_campaign("c")["revision"]
    target_before = _target(engine2)
    original = ItemLogisticsKernel.set_target_enabled_db

    def fail_after_update(self: ItemLogisticsKernel, *args: Any, **kwargs: Any):
        original(self, *args, **kwargs)
        raise RuntimeError("injected supply control failure")

    monkeypatch.setattr(ItemLogisticsKernel, "set_target_enabled_db", fail_after_update)
    failed = _turn(
        engine2,
        {"action": "supply_pause", "faction_id": faction_id2,
         "target_id": "guild-rations"},
        "rollback-pause",
    )
    assert failed["steps"][0]["status"] == "failed"
    assert _target(engine2) == target_before
    assert engine2.get_campaign("c")["revision"] == revision_before
    with engine2._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND action='supply_pause'"""
        ).fetchone()[0] == 0
        assert db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='player_organization_supply_control'"""
        ).fetchone()[0] == 0


def test_schema_widening_preserves_old_receipts(tmp_path: Path) -> None:
    engine, _faction_id = _world(tmp_path / "migration.sqlite3")
    with engine._write_db() as db:
        legacy = db.execute(
            """SELECT * FROM player_organization_commands
               WHERE campaign_id='c' AND action='form'"""
        ).fetchone()
        assert legacy is not None
        db.execute("DROP INDEX IF EXISTS idx_player_organization_invite_cooldown")
        db.execute("ALTER TABLE player_organization_commands RENAME TO commands_new")
        db.execute(
            """CREATE TABLE player_organization_commands (
                   campaign_id TEXT NOT NULL, command_id TEXT NOT NULL,
                   request_digest TEXT NOT NULL, actor_id TEXT NOT NULL,
                   action TEXT NOT NULL CHECK(action IN ('form','invite')),
                   faction_id TEXT, target_npc_id TEXT,
                   duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 0 AND 1440),
                   result_json TEXT NOT NULL, revision INTEGER NOT NULL,
                   world_time TEXT NOT NULL, created_at TEXT NOT NULL,
                   PRIMARY KEY(campaign_id,command_id))"""
        )
        columns = tuple(legacy.keys())
        db.execute(
            f"INSERT INTO player_organization_commands({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            tuple(legacy),
        )
        db.execute("DROP TABLE commands_new")
        PlayerOrganizationKernel.install_schema_db(db)
    with engine._db() as db:
        preserved = db.execute(
            """SELECT result_json FROM player_organization_commands
               WHERE campaign_id=? AND command_id=?""",
            (legacy["campaign_id"], legacy["command_id"]),
        ).fetchone()
        sql = db.execute(
            """SELECT sql FROM sqlite_master
               WHERE type='table' AND name='player_organization_commands'"""
        ).fetchone()[0]
    assert preserved["result_json"] == legacy["result_json"]
    assert "'supply_pause'" in sql and "'supply_resume'" in sql
