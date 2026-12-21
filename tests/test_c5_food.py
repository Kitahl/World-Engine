"""Matched generated-town food experiment. Predictions are in docs/C5_FOOD.md."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import sqlite3

import pytest

from world_engine import WorldEngine
from world_engine.business_setup import new_game_starter_business
from world_engine.civilization_defaults import new_game_civilization
from world_engine.economy import EconomyKernel
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.population import PopulationKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
SEED = "starter-workshop-receipt"
CAMPAIGN = "c5-food"
NAMESPACE = "food"
PROVISIONS = f"{NAMESPACE}__item_provisions"
GRAIN = f"{NAMESPACE}__item_grain"
MARKET = "c5-separate-stall"
CONFIG = {
    "location_count": 3, "faction_count": 2, "npcs_per_faction": 2,
    "resource_count": 6, "quest_count": 1,
}


@dataclass(frozen=True)
class Fixture:
    town: str
    merchant: str
    town_market: str
    faction: str
    scope: str
    transferred_qty: float


def _rows(db, sql, *values):
    return [dict(row) for row in db.execute(sql, (CAMPAIGN, *values))]


def _source(path):
    engine = WorldEngine(path)
    engine.ensure_campaign(CAMPAIGN, "C5 generated town", START.isoformat())
    engine.set_simulation_seed(CAMPAIGN, 985)
    staged = engine.stage_generated_world(
        CAMPAIGN, "generated", SEED, CONFIG, namespace=NAMESPACE,
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
        starter_business_profile=new_game_starter_business(),
    )
    payload = staged["generation"]["payload"]
    assert engine.author_validate(CAMPAIGN, "generated")["valid"]
    assert engine.author_dry_run(CAMPAIGN, "generated", days=1)["passed"]
    assert engine.author_promote(CAMPAIGN, "generated")["status"] == "promoted"
    workshop, = [
        row for row in payload["economy_producers"]
        if row["id"].endswith("__producer_starter_business")
    ]
    town = workshop["location_id"]
    market, = [row for row in payload["economy_markets"] if row["location_id"] == town]
    economy = EconomyKernel(engine)
    population = PopulationKernel(engine)
    with engine._write_db() as db:
        merchant, = db.execute(
            """SELECT id FROM npcs WHERE campaign_id=? AND location=? AND status='alive'
               ORDER BY id LIMIT 1""", (CAMPAIGN, town),
        ).fetchone()
        scope = db.execute(
            """SELECT id,faction_id FROM civilization_scopes
               WHERE campaign_id=? AND location_id=? AND domain='economy'""",
            (CAMPAIGN, town),
        ).fetchone()
        reserve = population.controlled_food_reserve_db(db, CAMPAIGN, town, 1)
        # Install a counterparty without creating food. Two days plus one unit
        # keeps the stall fundable throughout the first day's finite purchase.
        transferred = math.ceil(2 * reserve["daily_need"] / 500) + 1
        assert next(item["qty"] for item in reserve["items"] if item["item_id"] == PROVISIONS) >= transferred
        prior_seller_stock = economy._inventory_qty_db(db, CAMPAIGN, "npc", merchant, PROVISIONS)
        economy._adjust_inventory_db(db, CAMPAIGN, "location", town, PROVISIONS, -transferred)
        economy._adjust_inventory_db(db, CAMPAIGN, "npc", merchant, PROVISIONS, transferred)
        final_reserve = population.controlled_food_reserve_db(db, CAMPAIGN, town, 1)
        assert final_reserve["food_units"] + transferred * 500 == pytest.approx(reserve["food_units"])
        assert economy._inventory_qty_db(db, CAMPAIGN, "npc", merchant, PROVISIONS) == (
            pytest.approx(prior_seller_stock + transferred)
        )
        assert final_reserve["reserve_days"] > 2.5
    economy.save_market(CAMPAIGN, MARKET, town, "Independent Provisions Stall",
                        owner_kind="npc", owner_id=merchant)
    economy.set_market_item(CAMPAIGN, MARKET, PROVISIONS, target_stock=transferred)
    return engine, Fixture(town, merchant, market["id"], scope["faction_id"], scope["id"], transferred)


def _clone(engine, target_path):
    with engine._db() as source, closing(sqlite3.connect(target_path)) as target:
        source.backup(target)
    return WorldEngine(target_path)


def _treatment(engine, fixture, *, inaccessible=False):
    with engine._write_db() as db:
        reserve = PopulationKernel(engine).controlled_food_reserve_db(db, CAMPAIGN, fixture.town, 1)
        # Direct setup mutation leaves the initial revision and clock identical.
        # This intervention is carried separately in the conservation accounts.
        for item in reserve["items"]:
            db.execute(
                """UPDATE inventories SET qty=0
                   WHERE campaign_id=? AND owner_kind='location' AND owner_id=? AND item_id=?""",
                (CAMPAIGN, fixture.town, item["item_id"]),
            )
        if inaccessible:
            db.execute(
                """UPDATE economy_market_items SET enabled=0
                   WHERE campaign_id=? AND market_id=? AND item_id=?""",
                (CAMPAIGN, MARKET, PROVISIONS),
            )
    return reserve


def _opening_controls(engine, fixture):
    with engine._db() as db:
        return {
            "campaign": engine.get_campaign(CAMPAIGN),
            "seed": _rows(db, "SELECT seed FROM sim_config WHERE campaign_id=?"),
            "policies": _rows(db, """SELECT id,generation,policy_digest,next_due_world_time
                                  FROM civilization_scopes WHERE campaign_id=? ORDER BY id"""),
            "routes": _rows(db, """SELECT * FROM economy_routes WHERE campaign_id=? ORDER BY id"""),
            "road_links": _rows(db, """SELECT * FROM location_links WHERE campaign_id=?
                                    ORDER BY from_id,to_id"""),
            "supply_links": _rows(db, """SELECT * FROM economy_supply_links
                                      WHERE campaign_id=? ORDER BY id"""),
            "population": _rows(db, """SELECT id,location_id,count,state_json FROM population_cohorts
                                       WHERE campaign_id=? ORDER BY id"""),
            "cash": _rows(db, """SELECT owner_kind,owner_id,currency_key,amount FROM owner_balances
                               WHERE campaign_id=? ORDER BY owner_kind,owner_id,currency_key"""),
            "untouched_stock": _rows(db, """SELECT owner_kind,owner_id,item_id,qty FROM inventories
                                          WHERE campaign_id=? AND NOT (
                                              owner_kind='location' AND owner_id=? AND item_id IN (?,?)
                                          ) ORDER BY owner_kind,owner_id,item_id""",
                                     fixture.town, PROVISIONS, GRAIN),
            "orders": _rows(db, """SELECT id,kind FROM economy_transactions
                                 WHERE campaign_id=? ORDER BY id"""),
        }


def _observe(engine, fixture, simulation=None):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        decisions = _rows(
            db, """SELECT d.decision_key,d.scope_id,s.domain,d.world_time,d.revision,d.status,
                          d.candidate_json,d.result_json
                   FROM civilization_decisions d JOIN civilization_scopes s
                     ON s.campaign_id=d.campaign_id AND s.id=d.scope_id
                   WHERE d.campaign_id=? AND s.location_id=?
                   ORDER BY d.world_time,s.domain,d.decision_key""", fixture.town,
        )
        for decision in decisions:
            decision["candidate"] = json.loads(decision.pop("candidate_json"))
            decision["result"] = json.loads(decision.pop("result_json"))
        listing = db.execute(
            "SELECT enabled FROM economy_market_items WHERE campaign_id=? AND market_id=? AND item_id=?",
            (CAMPAIGN, MARKET, PROVISIONS),
        ).fetchone()[0]
        return {
            "time": engine.get_campaign(CAMPAIGN)["world_time"],
            "reserve": PopulationKernel(engine).controlled_food_reserve_db(db, CAMPAIGN, fixture.town, 1),
            "town_quote": economy._quote_db(db, CAMPAIGN, fixture.town_market, PROVISIONS),
            "seller_quote": economy._quote_db(db, CAMPAIGN, MARKET, PROVISIONS) if listing else None,
            "town_cash": economy._balance_db(db, CAMPAIGN, "location", fixture.town, "gp"),
            "seller_cash": economy._balance_db(db, CAMPAIGN, "npc", fixture.merchant, "gp"),
            "seller_stock": economy._inventory_qty_db(db, CAMPAIGN, "npc", fixture.merchant, PROVISIONS),
            "location_provisions": {
                row["owner_id"]: row["qty"] for row in _rows(db, """SELECT owner_id,qty
                    FROM inventories WHERE campaign_id=? AND owner_kind='location' AND item_id=?""",
                    PROVISIONS)
            },
            "location_wallets": {
                row["owner_id"]: row["amount"] for row in _rows(db, """SELECT owner_id,amount
                    FROM owner_balances WHERE campaign_id=? AND owner_kind='location' AND currency_key='gp'""")
            },
            "transactions": _rows(db, """SELECT tx_key,kind,buyer_kind,buyer_id,seller_kind,
                                               seller_id,market_id,item_id,qty,unit_price,total,
                                               world_time,revision
                                        FROM economy_transactions
                                        WHERE campaign_id=? AND kind='civilization_local_procurement'
                                          AND buyer_id=? ORDER BY id""", fixture.town),
            "incoming": _rows(db, """SELECT id,route_id,status,depart_world_time,eta_world_time,
                                             from_owner_id,to_owner_id,item_id,qty,goods_value,shipping_cost
                                      FROM economy_shipments WHERE campaign_id=?
                                        AND to_location_id=? AND item_id=? ORDER BY depart_world_time,id""",
                              fixture.town, PROVISIONS),
            "migration": _rows(db, """SELECT origin_location_id,destination_location_id,count,world_time
                                       FROM population_flows WHERE campaign_id=? AND kind='migration'
                                         AND (origin_location_id=? OR destination_location_id=?)
                                       ORDER BY world_time,flow_key""", fixture.town, fixture.town),
            "decisions": decisions,
            "employment": {key: value for key, value in (simulation or {}).items()
                           if key.startswith("employment_")},
            "food_events": _rows(db, """SELECT id,event_type,revision,sensitivity,scope_type,
                                                principal_kind,principal_id,world_time,payload_json
                                          FROM events WHERE campaign_id=? AND (
                                              (region=? AND event_type IN ('civilization_procurement',
                                              'civilization_provisioned','economy_shipment_delivered',
                                              'economy_shipment_lost','economy_resource_extracted',
                                              'economy_production'))
                                              OR (event_type='economy_shipment_departed'
                                                  AND json_extract(payload_json,'$.to_location_id')=?)
                                          ) ORDER BY id""", fixture.town, fixture.town),
        }


def _summary(snapshot):
    return {
        "time": snapshot["time"],
        "food": round(snapshot["reserve"]["food_units"], 5),
        "population": round(snapshot["reserve"]["population"], 5),
        "town_price": snapshot["town_quote"]["buy_price"],
        "seller_price": snapshot["seller_quote"]["buy_price"] if snapshot["seller_quote"] else None,
        "town_cash": round(snapshot["town_cash"], 5),
        "seller_cash": round(snapshot["seller_cash"], 5),
        "seller_stock": round(snapshot["seller_stock"], 5),
        "purchases": [(row["world_time"], round(row["qty"], 5), round(row["total"], 5))
                      for row in snapshot["transactions"]],
        "shipments": [(row["status"], row["eta_world_time"], row["qty"]) for row in snapshot["incoming"]],
        "migration": [(row["origin_location_id"], row["destination_location_id"], round(row["count"], 5))
                      for row in snapshot["migration"]],
        "government": [(row["domain"], row["status"], row["result"].get("reason"))
                       for row in snapshot["decisions"] if row["domain"] != "economy"],
        "employment": {key: snapshot["employment"].get(key, 0)
                       for key in ("employment_settled", "employment_payments", "employment_work_minutes")},
    }


def _first_scope_outcome(snapshot, fixture):
    decision, = [row for row in snapshot["decisions"] if row["scope_id"] == fixture.scope]
    return decision


def test_generated_food_shortage_and_inaccessible_supplier(tmp_path):
    control, fixture = _source(tmp_path / "control.sqlite3")
    short = _clone(control, tmp_path / "short.sqlite3")
    blocked = _clone(control, tmp_path / "inaccessible.sqlite3")
    lost = _treatment(short, fixture)
    assert _treatment(blocked, fixture, inaccessible=True) == lost
    assert _opening_controls(control, fixture) == _opening_controls(short, fixture)
    assert _opening_controls(control, fixture) == _opening_controls(blocked, fixture)
    cases = {"control": control, "short": short, "inaccessible": blocked}
    results = {name: {0: _observe(engine, fixture)} for name, engine in cases.items()}
    assert lost["food_units"] == results["control"][0]["reserve"]["food_units"] > 0
    assert not results["short"][0]["reserve"]["food_units"]
    assert not results["inaccessible"][0]["reserve"]["food_units"]
    for snapshots in results.values():
        assert not snapshots[0]["transactions"]
        assert not snapshots[0]["incoming"]
        assert not snapshots[0]["decisions"]
    print("C5 fixture", json.dumps(fixture.__dict__, sort_keys=True))
    print("C5 food removed", json.dumps(lost, sort_keys=True))
    horizons = (60, 1439, 1440, 2880, 4320)
    for name, engine in cases.items():
        last = 0
        print("C5", name, 0, json.dumps(_summary(results[name][0]), sort_keys=True))
        for minutes in horizons:
            advanced = engine.advance_world(CAMPAIGN, minutes - last, "C5 elapsed time")
            snapshot = _observe(engine, fixture, advanced["simulation"])
            assert snapshot["time"] == (START + timedelta(minutes=minutes)).isoformat()
            results[name][minutes] = snapshot
            print("C5", name, minutes, json.dumps(_summary(snapshot), sort_keys=True))
            last = minutes

    control_day, short_day, blocked_day = (results[name][1440] for name in cases)
    control_receipt, short_receipt, blocked_receipt = (
        _first_scope_outcome(snapshot, fixture)
        for snapshot in (control_day, short_day, blocked_day)
    )
    assert all(receipt["status"] == "executed"
               for receipt in (control_receipt, short_receipt, blocked_receipt))
    assert control_receipt["result"]["purchase"] is None
    assert blocked_receipt["result"]["purchase"] is None
    assert control_receipt["result"]["consumption"]["unserved_food_units"] == pytest.approx(0)
    assert short_receipt["result"]["consumption"]["unserved_food_units"] == pytest.approx(0)
    assert blocked_receipt["result"]["consumption"]["unserved_food_units"] == pytest.approx(0)
    assert short_day["reserve"]["food_units"] > blocked_day["reserve"]["food_units"] > 0
    assert control_day["transactions"] == blocked_day["transactions"] == []
    transaction, = short_day["transactions"]
    assert (transaction["buyer_kind"], transaction["buyer_id"]) == ("location", fixture.town)
    assert (transaction["seller_kind"], transaction["seller_id"]) == ("npc", fixture.merchant)
    assert (transaction["market_id"], transaction["item_id"]) == (MARKET, PROVISIONS)
    assert transaction["tx_key"] == short_receipt["decision_key"]
    assert transaction["total"] == pytest.approx(transaction["qty"] * transaction["unit_price"])
    assert transaction["qty"] > 0
    assert short_day["seller_cash"] - blocked_day["seller_cash"] == pytest.approx(transaction["total"])
    assert blocked_day["seller_stock"] - short_day["seller_stock"] == pytest.approx(transaction["qty"])
    assert control_day["seller_stock"] == blocked_day["seller_stock"]
    for snapshot, receipt in zip((control_day, short_day, blocked_day),
                                 (control_receipt, short_receipt, blocked_receipt), strict=True):
        usage = receipt["result"]["consumption"]
        assert snapshot["reserve"]["food_units"] == pytest.approx(usage["remaining_food_units"])
        event, = [row for row in snapshot["food_events"] if row["event_type"] == "civilization_provisioned"]
        assert event["revision"] == receipt["revision"]
        assert (event["sensitivity"], event["scope_type"], event["principal_kind"], event["principal_id"]) == (
            "PRIVATE", "ENTITY", "faction", fixture.faction
        )
    purchase_event, = [row for row in short_day["food_events"] if row["event_type"] == "civilization_procurement"]
    assert purchase_event["revision"] == transaction["revision"]
    assert purchase_event["world_time"] == transaction["world_time"]
    assert (purchase_event["sensitivity"], purchase_event["scope_type"],
            purchase_event["principal_kind"], purchase_event["principal_id"]) == (
                "PRIVATE", "ENTITY", "faction", fixture.faction
            )
    assert json.loads(purchase_event["payload_json"])["total"] == pytest.approx(transaction["total"])
    short_usage = short_receipt["result"]["consumption"]
    blocked_usage = blocked_receipt["result"]["consumption"]
    delta_food_units = transaction["qty"] * 500
    assert short_usage["before_food_units"] == pytest.approx(blocked_usage["before_food_units"] + delta_food_units)
    assert short_usage["remaining_food_units"] == pytest.approx(blocked_usage["remaining_food_units"] + delta_food_units)
    assert short_usage["before_food_units"] == pytest.approx(short_usage["requested_food_units"] * 2)
    extractor_events = [
        json.loads(event["payload_json"]) for event in results["inaccessible"][60]["food_events"]
        if event["event_type"] == "economy_resource_extracted"
    ]
    grain, = [event for event in extractor_events if event["item_id"] == GRAIN]
    assert results["inaccessible"][60]["reserve"]["food_units"] == pytest.approx(grain["qty"] * 250)
    assert results["inaccessible"][60]["location_provisions"][fixture.town] == 0

    assert not results["control"][60]["incoming"]
    first_load, = results["short"][60]["incoming"]
    assert first_load["status"] == "in_transit"
    assert results["inaccessible"][60]["incoming"] == [first_load]
    assert first_load["to_owner_id"] == fixture.town
    sender = first_load["from_owner_id"]
    first_hour_control = results["control"][60]
    first_hour_short = results["short"][60]
    assert first_hour_control["location_provisions"][sender] - first_hour_short["location_provisions"][sender] == (
        pytest.approx(first_load["qty"])
    )
    assert first_hour_control["town_cash"] - first_hour_short["town_cash"] == pytest.approx(
        first_load["goods_value"] + first_load["shipping_cost"]
    )
    assert first_hour_short["location_wallets"][sender] - first_hour_control["location_wallets"][sender] == (
        pytest.approx(first_load["goods_value"])
    )
    departure, = [row for row in first_hour_short["food_events"] if row["event_type"] == "economy_shipment_departed"]
    assert json.loads(departure["payload_json"])["id"] == first_load["id"]
    assert departure["world_time"] == first_load["depart_world_time"]
    assert (departure["sensitivity"], departure["scope_type"]) == ("PUBLIC", "WORLD")
    assert results["short"][4320]["incoming"] == results["inaccessible"][4320]["incoming"] == [first_load]
    print("C5 day one", json.dumps({
        "transaction": transaction,
        "scope_receipt": short_receipt,
        "purchase_event": purchase_event,
        "first_dispatch": first_load,
        "first_dispatch_event": departure,
        "common_first_extraction": grain,
        "consumption": {name: receipt["result"]["consumption"] for name, receipt in
                        zip(cases, (control_receipt, short_receipt, blocked_receipt), strict=True)},
    }, sort_keys=True))

    eta = datetime.fromisoformat(first_load["eta_world_time"])
    due = eta.replace(minute=0, second=0, microsecond=0)
    if due < eta:
        due += timedelta(hours=1)
    due_minutes = int((due - START).total_seconds() // 60)
    for name, engine in cases.items():
        engine.advance_world(CAMPAIGN, due_minutes - 4321, "C5 pending freight")
        pending = _observe(engine, fixture)
        engine.advance_world(CAMPAIGN, 1, "C5 freight settlement")
        settled = _observe(engine, fixture)
        assert pending["time"] == (due - timedelta(minutes=1)).isoformat()
        assert settled["time"] == due.isoformat()
        print("C5 delivery", name, json.dumps(_summary(settled), sort_keys=True))
        if name == "control":
            assert not pending["incoming"] and not settled["incoming"]
            continue
        pending_load, = [row for row in pending["incoming"] if row["id"] == first_load["id"]]
        delivered_load, = [row for row in settled["incoming"] if row["id"] == first_load["id"]]
        assert pending_load["status"] == "in_transit"
        assert delivered_load == {**pending_load, "status": "delivered"}
        delivery, = [
            row for row in settled["food_events"] if row["event_type"] == "economy_shipment_delivered"
            and json.loads(row["payload_json"])["shipment_id"] == first_load["id"]
        ]
        assert delivery["world_time"] == due.isoformat()
        assert (delivery["sensitivity"], delivery["scope_type"]) == ("PUBLIC", "WORLD")
        assert json.loads(delivery["payload_json"])["qty"] == pytest.approx(first_load["qty"])
        assert settled["location_provisions"][fixture.town] - pending["location_provisions"][fixture.town] == (
            pytest.approx(first_load["qty"])
        )
        assert settled["town_cash"] == pytest.approx(pending["town_cash"])
        print("C5 delivery event", name, json.dumps(delivery, sort_keys=True))
