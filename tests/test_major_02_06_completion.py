"""Focused completion evidence for production sales and actor-safe travel."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_farming import FARMING_PROVIDER
from world_engine.save_slots import SaveSlotKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    capability: str,
    parameters: dict[str, Any],
    key: str,
    *,
    max_context_chars: int = 14_000,
) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
        max_context_chars=max_context_chars,
    )


def _economy_world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Production sale evidence", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_npc("c", "merchant", "Merchant", location="town")
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "ore", "Ore", base_price=1)
    engine.save_item_def("c", "ingot", "Ingot", base_price=4)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','smelting','craft','{"ore":0.5}','ingot',0.75,
                      NULL,10,1,NULL,'{}',?)""",
            (engine._now(),),
        )
        economy = EconomyKernel(engine)
        economy._set_inventory_qty_db(
            db, "c", "character", "hero", "ingot", 1.25
        )
        economy._set_balance_db(db, "c", "character", "hero", "gp", 2)
        economy._set_balance_db(db, "c", "npc", "merchant", "gp", 20)

    economy = EconomyKernel(engine)
    economy.save_producer(
        "c",
        "hero-smelter",
        "town",
        "character",
        "hero",
        "smelting",
        batches_per_day=24,
    )
    for market_id, location, visibility, owner_kind, owner_id in (
        ("local-market", "town", "public", "npc", "merchant"),
        ("private-market", "town", "private", "npc", "merchant"),
        ("remote-market", "remote", "public", "npc", "merchant"),
        ("self-market", "town", "public", "character", "hero"),
    ):
        economy.save_market(
            "c",
            market_id,
            location,
            market_id,
            owner_kind=owner_kind,
            owner_id=owner_id,
            visibility=visibility,
        )
        economy.set_market_item("c", market_id, "ingot", target_stock=10)
    return engine


def _trade_state(engine: WorldEngine) -> dict[str, Any]:
    with engine._db() as db:
        economy = EconomyKernel(engine)
        return {
            "revision": int(
                db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0]
            ),
            "hero_stock": economy._inventory_qty_db(
                db, "c", "character", "hero", "ingot"
            ),
            "merchant_stock": economy._inventory_qty_db(
                db, "c", "npc", "merchant", "ingot"
            ),
            "hero_gp": economy._balance_db(
                db, "c", "character", "hero", "gp"
            ),
            "merchant_gp": economy._balance_db(
                db, "c", "npc", "merchant", "gp"
            ),
            "sales": int(
                db.execute(
                    """SELECT COUNT(*) FROM economy_transactions
                       WHERE campaign_id='c' AND kind='market_sell'"""
                ).fetchone()[0]
            ),
        }


def test_business_output_discovery_quotes_and_sells_fractional_stock_once(
    tmp_path: Path,
) -> None:
    path = tmp_path / "business-output-sale.sqlite3"
    engine = _economy_world(path)

    direct_quote = EconomyKernel(engine).quote("c", "local-market", "ingot")
    assert direct_quote["market_id"] == "local-market"
    assert direct_quote["item_id"] == "ingot"

    status = _turn(
        engine,
        "player.business.interact",
        {"action": "status", "producer_id": "hero-smelter"},
        "business-status",
    )
    discovery = status["steps"][0]["result"]["business"]["sales_discovery"]
    assert discovery["item"] == {
        "item_id": "ingot",
        "name": "Ingot",
        "owned_quantity": 1.25,
        "suggested_quantity": 0.75,
    }
    assert [row["parameters"]["market_id"] for row in discovery["actions"]] == [
        "local-market",
        "local-market",
    ]
    quote_action, sell_action = discovery["actions"]
    assert quote_action["parameters"] == {
        "action": "quote",
        "market_id": "local-market",
        "item_id": "ingot",
        "qty": 0.75,
    }
    assert sell_action["parameters"]["qty"] == 0.75
    assert {
        "self-market", "private-market", "remote-market"
    }.isdisjoint(str(discovery))

    before_quote = _trade_state(engine)
    quoted = _turn(
        engine,
        quote_action["capability"],
        quote_action["parameters"],
        "quote-output",
    )
    assert quoted["status"] == "completed"
    assert quoted["steps"][0]["result"]["sell_price"] == pytest.approx(
        direct_quote["sell_price"]
    )
    assert _trade_state(engine) == before_quote

    sold = _turn(
        engine,
        sell_action["capability"],
        sell_action["parameters"],
        "sell-output",
    )
    assert sold["status"] == "completed", sold
    result = sold["steps"][0]["result"]
    assert result["action"] == "sell"
    assert result["qty"] == pytest.approx(0.75)
    after = _trade_state(engine)
    assert after["hero_stock"] == pytest.approx(0.5)
    assert after["merchant_stock"] == pytest.approx(0.75)
    assert after["hero_gp"] - before_quote["hero_gp"] == pytest.approx(
        result["total"]
    )
    assert before_quote["merchant_gp"] - after["merchant_gp"] == pytest.approx(
        result["total"]
    )
    assert after["sales"] == before_quote["sales"] + 1

    reopened = WorldEngine(path)
    replay = _turn(
        reopened,
        sell_action["capability"],
        sell_action["parameters"],
        "sell-output",
    )
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == sold["steps"]
    assert _trade_state(reopened) == after

    with reopened._write_db() as db:
        EconomyKernel(reopened)._set_balance_db(
            db, "c", "npc", "merchant", "gp", 0
        )
    refreshed = _turn(
        reopened,
        "player.business.interact",
        {"action": "status", "producer_id": "hero-smelter"},
        "business-status-after-sale",
    )["steps"][0]["result"]["business"]["sales_discovery"]
    insolvent_sale = next(
        row for row in refreshed["actions"] if row["parameters"]["action"] == "sell"
    )
    before_failed_sale = _trade_state(reopened)
    failed = _turn(
        reopened,
        insolvent_sale["capability"],
        insolvent_sale["parameters"],
        "merchant-insolvent",
    )
    assert failed["status"] == "failed"
    assert failed["steps"][0]["error"]["code"] == "ACTION_REJECTED"
    assert _trade_state(reopened) == before_failed_sale


def test_farm_work_exposes_real_harvest_sale_through_canonical_market(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "farm-output-sale.sqlite3")
    engine.ensure_campaign("c", "Farm sale evidence", START.isoformat())
    engine.upsert_location("c", "farm", "Farm")
    engine.upsert_character("c", "hero", "Hero", location="farm")
    engine.upsert_npc("c", "merchant", "Merchant", location="farm")
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "grain", "Grain", base_price=2)
    engine.save_resource_node(
        "c",
        "field",
        "farm",
        "grain",
        qty=3,
        qty_max=3,
        regen_per_day=0,
        metadata={"farm_public_action_enabled": True},
    )
    economy = EconomyKernel(engine)
    economy.save_extractor(
        "c",
        "harvest",
        "farm",
        "character",
        "hero",
        "field",
        units_per_day=24,
        max_units_per_step=1,
    )
    economy.save_market(
        "c",
        "farm-market",
        "farm",
        "Farm Market",
        owner_kind="npc",
        owner_id="merchant",
    )
    economy.set_market_item("c", "farm-market", "grain")
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "npc", "merchant", "gp", 10)

    worked = _turn(
        engine,
        FARMING_PROVIDER.capability_id,
        {"action": "work", "extractor_id": "harvest"},
        "farm-work",
    )
    assert worked["status"] == "completed", worked
    assert worked["steps"][0]["result"]["inventory_after"] == pytest.approx(1)

    status = _turn(
        engine,
        FARMING_PROVIDER.capability_id,
        {"action": "status"},
        "farm-status",
    )
    sales = status["steps"][0]["result"]["sales_discovery"]
    assert len(sales["items"]) == 1
    assert sales["items"][0]["item"]["owned_quantity"] == pytest.approx(1)
    sell = next(
        row
        for row in sales["items"][0]["actions"]
        if row["parameters"]["action"] == "sell"
    )
    sold = _turn(engine, sell["capability"], sell["parameters"], "sell-harvest")
    assert sold["status"] == "completed", sold
    assert sold["steps"][0]["result"]["qty"] == pytest.approx(1)
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()[0] == pytest.approx(2)
        assert economy._inventory_qty_db(
            db, "c", "character", "hero", "grain"
        ) == pytest.approx(0)
        assert economy._inventory_qty_db(
            db, "c", "npc", "merchant", "grain"
        ) == pytest.approx(1)


def _discover(engine: WorldEngine, *location_ids: str) -> None:
    with engine._write_db() as db:
        for location_id in location_ids:
            db.execute(
                """INSERT INTO spatial_discoveries(
                       campaign_id,viewer_id,location_id,discovered_at,metadata_json)
                   VALUES('c','hero',?,?, '{}')""",
                (location_id, engine._now()),
            )


def _context_world_graph(turn: dict[str, Any]) -> dict[str, Any]:
    for tier in ("HOT", "WARM", "COLD", "ARCHIVE"):
        for item in turn["context_packet"]["context"][tier]:
            if item["kind"] == "world_graph":
                return item["payload"]
    raise AssertionError("world_graph context was not included")


def test_public_travel_redacts_unknown_intermediate_but_preserves_totals(
    tmp_path: Path,
) -> None:
    engine = WorldEngine(tmp_path / "actor-safe-travel.sqlite3")
    engine.ensure_campaign("c", "Travel evidence", START.isoformat())
    for location_id in ("home", "known-road", "secret-cut", "goal", "unmeasured", "goal-2"):
        engine.upsert_location("c", location_id, location_id.replace("-", " ").title())
    engine.upsert_character("c", "hero", "Hero", location="home")
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_location_link(
        "c", "home", "known-road", 0.5, metadata={"distance_miles": 1.25}
    )
    engine.save_location_link(
        "c", "known-road", "secret-cut", 1, metadata={"distance_miles": 2.5}
    )
    engine.save_location_link(
        "c", "secret-cut", "goal", 1.5, metadata={"distance_miles": 3.75}
    )
    engine.save_location_link(
        "c", "known-road", "unmeasured", 2
    )
    engine.save_location_link(
        "c", "unmeasured", "goal-2", 1, metadata={"distance_miles": 1}
    )
    # Fill the player-scene exit bound, then add one access-only edge that must
    # not reappear in actor-scoped world_graph.neighbors or LOD.
    for index in range(23):
        location_id = f"visible-{index:02d}"
        engine.upsert_location("c", location_id, location_id)
        engine.save_location_link("c", "home", location_id, 1 + index / 100)
    engine.upsert_location("c", "overflow-hidden", "Overflow Hidden")
    engine.save_location_link("c", "home", "overflow-hidden", 99)
    _discover(engine, "goal", "goal-2")

    travel = _turn(
        engine,
        "space.route",
        {"mode": "travel", "destination": "goal"},
        "preview-goal",
        max_context_chars=60_000,
    )
    assert travel["status"] == "completed", travel
    preview = travel["steps"][0]["result"]
    assert preview["travel_hours"] == pytest.approx(3)
    assert preview["hops"] == 3
    assert preview["distance_miles"] == pytest.approx(7.5)
    assert preview["distance_complete"] is True
    assert preview["path"] == ["home", "goal"]
    assert preview["path_complete"] is False
    assert preview["route_detail"] == "partially_undiscovered"
    assert preview["legs"] == [
        {
            "from": "home",
            "to": "known-road",
            "travel_hours": 0.5,
            "road_quality": "road",
            "distance_miles": 1.25,
        }
    ]
    assert "secret-cut" not in str(preview)

    graph = _context_world_graph(travel)
    assert "secret-cut" not in str(graph)
    assert "overflow-hidden" not in str(graph)
    assert {row["location_id"] for row in graph["lod_tiers"]} >= {
        "home",
        "known-road",
        "goal",
    }

    direct = _turn(
        engine,
        "space.route",
        {"mode": "travel", "destination": "known-road"},
        "preview-visible-exit",
    )["steps"][0]["result"]
    assert direct["path"] == ["home", "known-road"]
    assert direct["path_complete"] is True
    assert direct["legs"][0]["distance_miles"] == pytest.approx(1.25)

    unmeasured = _turn(
        engine,
        "space.route",
        {"mode": "travel", "destination": "goal-2"},
        "preview-unmeasured",
    )["steps"][0]["result"]
    assert unmeasured["distance_miles"] is None
    assert unmeasured["distance_complete"] is False
    assert (
        unmeasured["distance_unavailable_reason"]
        == "selected_route_has_unmeasured_leg"
    )
