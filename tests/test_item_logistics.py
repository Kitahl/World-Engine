from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.item_logistics import ItemLogisticsKernel
from world_engine.organizations import OrganizationKernel


START = datetime(1492, 7, 1, tzinfo=timezone.utc)


def _balance(engine: WorldEngine, kind: str, owner_id: str, amount: float) -> None:
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES('c',?,?,'gp',?,?)
               ON CONFLICT(campaign_id,owner_kind,owner_id,currency_key)
               DO UPDATE SET amount=excluded.amount,updated_at=excluded.updated_at""",
            (kind, owner_id, amount, engine._now()),
        )


def _world(path: Path) -> tuple[WorldEngine, EconomyKernel, ItemLogisticsKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Logistics", START.isoformat())
    engine.upsert_location("c", "source", "Source")
    engine.upsert_location("c", "destination", "Destination")
    engine.upsert_npc("c", "merchant", "Merchant", location="source")
    engine.upsert_npc("c", "buyer", "Buyer", location="source")
    engine.save_item_def("c", "ration", "Ration", base_price=5)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c",
        "shop",
        "source",
        "Shop",
        owner_kind="npc",
        owner_id="merchant",
    )
    economy.set_market_item("c", "shop", "ration", target_stock=10)
    engine.set_inventory_item("c", "npc", "merchant", "ration", 10)
    _balance(engine, "npc", "merchant", 0)
    logistics = ItemLogisticsKernel(engine)
    with engine._write_db() as db:
        logistics.install_schema_db(db)
        OrganizationKernel(engine).install_schema_db(db)
    return engine, economy, logistics


def _make_due(engine: WorldEngine, target_id: str, when: datetime = START) -> None:
    with engine._write_db() as db:
        db.execute(
            """UPDATE item_logistics_targets SET next_due_world_time=?
               WHERE campaign_id='c' AND id=?""",
            (when.isoformat(), target_id),
        )


def _step(
    engine: WorldEngine, logistics: ItemLogisticsKernel, when: datetime = START
) -> dict[str, int]:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return logistics.step_db(db, "c", revision, when)


def test_local_npc_restock_uses_real_wallet_stock_and_transaction(tmp_path: Path) -> None:
    engine, _economy, logistics = _world(tmp_path / "local.sqlite3")
    _balance(engine, "npc", "buyer", 100)
    saved = logistics.save_supply_target(
        "c",
        "buyer-rations",
        owner_kind="npc",
        owner_id="buyer",
        location_id="source",
        item_id="ration",
        target_qty=4,
        reorder_point=1,
        order_qty=2,
        source_market_id="shop",
        reserve_balance=50,
    )
    assert saved["authorized_member_ids"] == ["buyer"]
    _make_due(engine, "buyer-rations")
    tally = _step(engine, logistics)
    assert tally["local_purchases"] == 1
    assert engine.get_inventory_items("c", "npc", "buyer")[0]["qty"] == 2
    assert engine.get_inventory_items("c", "npc", "merchant")[0]["qty"] == 8
    with engine._db() as db:
        buyer_balance = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind='npc' AND owner_id='buyer'"""
        ).fetchone()[0]
        tx = db.execute(
            """SELECT kind,buyer_kind,buyer_id,actor_id FROM economy_transactions
               WHERE campaign_id='c' AND tx_key='item-logistics:buyer-rations:1'"""
        ).fetchone()
        event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id
               FROM events WHERE campaign_id='c'
                 AND event_type='item_logistics_target_saved'"""
        ).fetchone()
    assert 50 <= float(buyer_balance) < 100
    assert tuple(tx) == ("item_logistics_procurement", "npc", "buyer", "buyer")
    assert tuple(event) == ("PRIVATE", "ENTITY", "npc", "buyer")


def test_remote_faction_supply_is_absent_until_canonical_delivery(tmp_path: Path) -> None:
    engine, economy, logistics = _world(tmp_path / "remote.sqlite3")
    engine.upsert_faction("c", "guild", "Guild")
    engine.upsert_npc("c", "quartermaster", "Quartermaster", location="source")
    economy.save_route(
        "c",
        "road",
        "source",
        "destination",
        travel_hours=6,
        capacity_qty_per_day=20,
        risk=0,
    )
    _balance(engine, "faction", "guild", 100)
    _balance(engine, "npc", "quartermaster", 7)
    with engine._write_db() as db:
        OrganizationKernel(engine).install_schema_db(db)
        db.execute(
            """INSERT INTO organization_profiles(
                   campaign_id,faction_id,kind,status,updated_at)
               VALUES('c','guild','guild','active',?)""",
            (engine._now(),),
        )
        db.execute(
            """INSERT INTO organization_memberships(
                   campaign_id,faction_id,actor_kind,actor_id,status,
                   eligible_role_ids_json,joined_world_time,updated_at)
               VALUES('c','guild','npc','quartermaster','active','[]',?,?)""",
            (START.isoformat(), engine._now()),
        )
    logistics.save_supply_target(
        "c",
        "guild-rations",
        owner_kind="faction",
        owner_id="guild",
        location_id="destination",
        item_id="ration",
        target_qty=6,
        reorder_point=2,
        order_qty=4,
        source_market_id="shop",
        route_id="road",
        reserve_balance=25,
        authorized_member_ids=["quartermaster"],
    )
    _make_due(engine, "guild-rations")
    tally = _step(engine, logistics)
    assert tally["shipments_created"] == 1
    assert engine.get_inventory_items("c", "location", "destination") == []
    assert engine.get_inventory_items("c", "npc", "quartermaster") == []
    with engine._db() as db:
        shipment = db.execute(
            """SELECT id,status,eta_world_time,to_owner_kind,to_owner_id
               FROM economy_shipments WHERE campaign_id='c'"""
        ).fetchone()
        personal_balance = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind='npc'
                 AND owner_id='quartermaster'"""
        ).fetchone()[0]
    assert tuple(shipment[1:]) == (
        "in_transit",
        (START.replace(hour=6)).isoformat(),
        "location",
        "destination",
    )
    assert float(personal_balance) == 7
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        delivered, lost = economy._shipment_delivery_step_db(
            db, "c", revision, START.replace(hour=6), None
        )
    assert (delivered, lost) == (1, 0)
    assert engine.get_inventory_items("c", "location", "destination")[0]["qty"] == 4


def test_role_loss_and_missing_route_block_without_money_or_goods(tmp_path: Path) -> None:
    engine, _economy, logistics = _world(tmp_path / "blocked.sqlite3")
    engine.upsert_faction("c", "guild", "Guild")
    engine.upsert_npc("c", "quartermaster", "Quartermaster", location="source")
    _balance(engine, "faction", "guild", 100)
    with engine._write_db() as db:
        OrganizationKernel(engine).install_schema_db(db)
        db.execute(
            """INSERT INTO organization_profiles(
                   campaign_id,faction_id,kind,status,updated_at)
               VALUES('c','guild','guild','active',?)""",
            (engine._now(),),
        )
        db.execute(
            """INSERT INTO organization_memberships(
                   campaign_id,faction_id,actor_kind,actor_id,status,
                   eligible_role_ids_json,joined_world_time,updated_at)
               VALUES('c','guild','npc','quartermaster','active','[]',?,?)""",
            (START.isoformat(), engine._now()),
        )
    logistics.save_supply_target(
        "c",
        "blocked-rations",
        owner_kind="faction",
        owner_id="guild",
        location_id="destination",
        item_id="ration",
        target_qty=4,
        reorder_point=1,
        order_qty=2,
        source_market_id="shop",
        authorized_member_ids=["quartermaster"],
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE organization_memberships SET status='ended'
               WHERE campaign_id='c' AND faction_id='guild'"""
        )
    _make_due(engine, "blocked-rations")
    tally = _step(engine, logistics)
    assert tally["blocked"] == 1
    snapshot = logistics.snapshot("c")
    assert snapshot["targets"][0]["last_blocker"] == "authorization_unavailable"
    assert snapshot["orders"][0]["status"] == "blocked"
    assert engine.get_inventory_items("c", "location", "destination") == []
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM economy_shipments WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    # Authorization is checked again on every attempt.  Restoring membership
    # gets as far as route feasibility, which remains an explicit safe blocker
    # and still cannot move money or goods.
    with engine._write_db() as db:
        db.execute(
            """UPDATE organization_memberships SET status='active'
               WHERE campaign_id='c' AND faction_id='guild'"""
        )
    _make_due(engine, "blocked-rations")
    rerun = _step(engine, logistics)
    assert rerun["blocked"] == 1
    assert logistics.snapshot("c")["targets"][0]["last_blocker"] == "route_unavailable"
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM economy_shipments WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def test_player_automation_and_reserved_budget_spend_are_rejected(tmp_path: Path) -> None:
    engine, _economy, logistics = _world(tmp_path / "controls.sqlite3")
    engine.upsert_character("c", "hero", "Hero", location="source")
    with pytest.raises(ValueError, match="npc or faction"):
        logistics.save_supply_target(
            "c",
            "player-rations",
            owner_kind="character",
            owner_id="hero",
            location_id="source",
            item_id="ration",
            target_qty=2,
            reorder_point=1,
            order_qty=1,
            source_market_id="shop",
        )
    _balance(engine, "npc", "buyer", 10)
    logistics.save_supply_target(
        "c",
        "reserve-rations",
        owner_kind="npc",
        owner_id="buyer",
        location_id="source",
        item_id="ration",
        target_qty=3,
        reorder_point=1,
        order_qty=2,
        source_market_id="shop",
        reserve_balance=10,
    )
    _make_due(engine, "reserve-rations")
    tally = _step(engine, logistics)
    assert tally["blocked"] == 1
    assert logistics.snapshot("c")["targets"][0]["last_blocker"] == "reserve_budget_unavailable"
    assert engine.get_inventory_items("c", "npc", "buyer") == []


def test_overflow_is_deferred_strictly_after_cursor(tmp_path: Path) -> None:
    engine, _economy, logistics = _world(tmp_path / "bounded.sqlite3")
    _balance(engine, "npc", "buyer", 1_000)
    logistics.save_supply_target(
        "c",
        "base",
        owner_kind="npc",
        owner_id="buyer",
        location_id="source",
        item_id="ration",
        target_qty=1,
        reorder_point=0,
        order_qty=1,
        source_market_id="shop",
    )
    with engine._write_db() as db:
        row = db.execute(
            "SELECT * FROM item_logistics_targets WHERE campaign_id='c' AND id='base'"
        ).fetchone()
        columns = [item[1] for item in db.execute("PRAGMA table_info(item_logistics_targets)")]
        for index in range(1, 34):
            values = [row[column] for column in columns]
            values[columns.index("id")] = f"copy-{index:02d}"
            values[columns.index("next_due_world_time")] = START.isoformat()
            db.execute(
                f"INSERT INTO item_logistics_targets({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                values,
            )
        db.execute(
            "UPDATE item_logistics_targets SET next_due_world_time=? WHERE id='base'",
            (START.isoformat(),),
        )
        revision = engine._next_revision(db, "c")
        tally = logistics.step_db(db, "c", revision, START, max_targets=1)
        next_boundary = logistics.next_boundary_db(
            db, "c", START, START.replace(hour=2)
        )
    assert tally["targets_processed"] == 1
    assert tally["deferred"] == 33
    assert next_boundary == START.replace(hour=1)
