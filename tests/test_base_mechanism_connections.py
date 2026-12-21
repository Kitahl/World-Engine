"""Generated-world scheduler connections, exercised only through ``advance_world``.

This is deliberately a connection regression rather than a helper test.  It
does not author a post-completion supply link: a completed civilization road
must become usable by the existing autonomous Economy supply mechanism.
"""

from __future__ import annotations

from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.civilization_defaults import new_game_civilization
from world_engine.economy import EconomyKernel
from world_engine.item_defaults import new_game_items
from world_engine.living_defaults import new_game_demographics, new_game_employment


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 4,
    "resource_count": 6,
    "quest_count": 1,
}


def _stage_current_generated_world(engine: WorldEngine) -> None:
    engine.stage_generated_world(
        "c",
        "base-connections",
        "base-mechanism-connections",
        CONFIG,
        namespace="base_connections",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
        item_management_profile=new_game_items(),
    )
    validation = engine.author_validate("c", "base-connections")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "base-connections", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", "base-connections")["status"] == "promoted"


def _balance_snapshot(engine: WorldEngine) -> tuple[tuple[str, float], ...]:
    with engine._db() as db:
        return tuple(
            # SQLite stores the canonical ledger in IEEE-754 REAL.  Compare at
            # the engine's displayed money precision so aggregation order cannot
            # turn an exact transfer into a binary-rounding false negative.
            (str(row["currency_key"]), round(float(row["amount"]), 9))
            for row in db.execute(
                """SELECT currency_key, SUM(amount) AS amount
                   FROM owner_balances WHERE campaign_id='c'
                   GROUP BY currency_key ORDER BY currency_key"""
            )
        )


def test_generated_week_month_connects_production_society_and_completed_road_to_supply(
    tmp_path,
) -> None:
    """A real generated campaign must connect its scheduler-owned mechanisms.

    The negative control is intentionally observed before construction: an
    authorized supply policy can use only its pre-existing detour. The test
    does not author any trade policy after completion; normal Economy scheduling
    must choose the newly completed road for that already-authorized policy.
    """

    engine = WorldEngine(tmp_path / "base-mechanism-connections.sqlite3")
    engine.ensure_campaign("c", "Base mechanism connections", START.isoformat())
    engine.set_simulation_seed("c", 985)
    _stage_current_generated_world(engine)

    with engine._db() as db:
        need_before = {
            (str(row["npc_id"]), str(row["need"])): float(row["value"])
            for row in db.execute(
                "SELECT npc_id,need,value FROM npc_needs WHERE campaign_id='c'"
            )
        }
        assert need_before

    week = engine.advance_world("c", 7 * 24 * 60, "generated connection week")
    assert week["simulation"]["item_strategy_production_started"] >= 1
    assert week["simulation"]["civilization_executed"] >= 1

    with engine._db() as db:
        assert db.execute(
            """SELECT 1 FROM events WHERE campaign_id='c'
               AND event_type='economy_production' LIMIT 1"""
        ).fetchone()
        need_after_week = {
            (str(row["npc_id"]), str(row["need"])): float(row["value"])
            for row in db.execute(
                "SELECT npc_id,need,value FROM npc_needs WHERE campaign_id='c'"
            )
        }
        assert any(
            value != need_before[key] for key, value in need_after_week.items()
        )
        organizations = db.execute(
            """SELECT kind, faction_id FROM organization_profiles
               WHERE campaign_id='c' AND status='active' ORDER BY kind,faction_id"""
        ).fetchall()
        # Government formation is eligible and succeeds in this generated run.
        # The generated guild policy is also scheduled, but correctly remains
        # conditional on a measured local service gap and finite contributors.
        assert "polity" in {str(row["kind"]) for row in organizations}
        assert db.execute(
            """SELECT 1 FROM civilization_scopes
               WHERE campaign_id='c' AND domain='society' LIMIT 1"""
        ).fetchone()
        assert db.execute(
            """SELECT 1 FROM organization_memberships
               WHERE campaign_id='c' AND status='active' LIMIT 1"""
        ).fetchone()
        road = db.execute(
            """SELECT id,owner_faction_id,metadata_json FROM politics_projects WHERE campaign_id='c'
               AND project_kind='infrastructure.transport.v1' AND status='active'"""
        ).fetchone()
        assert road is not None
        route = engine._loads(road["metadata_json"])["civilization_infrastructure"]["contract"]["route"]
        road_project_id = str(road["id"])
        road_route_id = str(route["id"])
        road_owner_faction_id = str(road["owner_faction_id"])
        source_location = str(route["from_id"])
        destination_location = str(route["to_id"])
        # Negative control: an active project cannot be silently used by Economy
        # before Politics has materialized the road's route.
        assert not db.execute(
            "SELECT 1 FROM economy_routes WHERE campaign_id='c' AND id LIKE 'civroad:%'"
        ).fetchone()

    # This is an existing authorized demand, configured while the old (real
    # multi-hop) world route is the only option. It is intentionally opt-in:
    # building a road does not itself grant trade authority.
    old_route = engine.route_locations("c", source_location, destination_location)
    assert old_route["reachable"]
    assert len(old_route["path"]) > 2
    with engine._db() as db:
        source_market = db.execute(
            "SELECT id FROM economy_markets WHERE campaign_id='c' AND location_id=?",
            (source_location,),
        ).fetchone()
        destination_market = db.execute(
            "SELECT id FROM economy_markets WHERE campaign_id='c' AND location_id=?",
            (destination_location,),
        ).fetchone()
        assert source_market is not None and destination_market is not None
        item = db.execute(
            """SELECT item_id FROM economy_market_items
               WHERE campaign_id='c' AND market_id=? ORDER BY item_id LIMIT 1""",
            (source_market["id"],),
        ).fetchone()
        assert item is not None

    economy = EconomyKernel(engine)
    economy.save_route(
        "c",
        "base-connection-authorized-detour",
        source_location,
        destination_location,
        travel_hours=float(old_route["travel_hours"]),
        capacity_qty_per_day=50,
        risk=0.05,
        cost_per_qty=0.1,
        carrier_owner_kind="faction",
        carrier_owner_id=road_owner_faction_id,
    )
    economy.save_supply_link(
        "c",
        "base-connection-authorized-supply",
        str(source_market["id"]),
        str(destination_market["id"]),
        str(item["item_id"]),
        reorder_point=1_000_000,
        reorder_qty=0.1,
        source_reserve=0,
        route_id="base-connection-authorized-detour",
        settle=True,
        state={"route_policy": "fastest_feasible"},
    )

    engine.advance_world("c", 23 * 24 * 60, "generated connection month")

    with engine._db() as db:
        road_route = db.execute(
            """SELECT id,from_location_id,to_location_id FROM economy_routes
               WHERE campaign_id='c' AND id=?""",
            (f"{road_route_id}:forward",),
        ).fetchone()
        assert road_route is not None
        assert db.execute(
            """SELECT 1 FROM politics_projects WHERE campaign_id='c' AND id=?
               AND status='completed'""",
            (road_project_id,),
        ).fetchone()
        assert db.execute(
            """SELECT 1 FROM economy_shipments WHERE campaign_id='c'
               AND supply_link_id='base-connection-authorized-supply'
               AND route_id='base-connection-authorized-detour' LIMIT 1"""
        ).fetchone()
        shipment_before = db.execute(
            """SELECT COUNT(*) FROM economy_shipments
               WHERE campaign_id='c' AND supply_link_id=?""",
            ("base-connection-authorized-supply",),
        ).fetchone()[0]

    balances_before = _balance_snapshot(engine)
    # No direct Economy helper call: normal hourly scheduling must consume the
    # already-authorized link and settle a shipment on the completed road.
    engine.advance_world("c", 24 * 60, "completed-road normal economy window")

    with engine._db() as db:
        shipment = db.execute(
            """SELECT status,qty,goods_value,route_id FROM economy_shipments
               WHERE campaign_id='c' AND supply_link_id=? AND route_id=?
                 AND status='delivered'
               ORDER BY eta_world_time DESC,id DESC LIMIT 1""",
            ("base-connection-authorized-supply", road_route["id"]),
        ).fetchone()
        assert shipment is not None
        assert int(shipment_before) + 1 <= db.execute(
            """SELECT COUNT(*) FROM economy_shipments
               WHERE campaign_id='c' AND supply_link_id=?""",
            ("base-connection-authorized-supply",),
        ).fetchone()[0]
        assert str(shipment["route_id"]) == str(road_route["id"])
        assert str(shipment["status"]) == "delivered"
        assert float(shipment["qty"]) > 0
        assert float(shipment["goods_value"]) > 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute(
            "SELECT COUNT(*) FROM owner_balances WHERE amount < -0.000001"
        ).fetchone()[0] == 0

    # Economy transfers balances between existing owners; it must not mint or
    # discard any currency while consuming the newly connected road.
    assert _balance_snapshot(engine) == balances_before
