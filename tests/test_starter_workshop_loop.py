"""Verify the opt-in starter workshop using generated assets and public turns."""

import pytest

import standalone_player
from standalone_options import local_options
from standalone_player import PlayerSession, _binding
from test_standalone_production import _choice
from world_engine import WorldEngine
from world_engine.business_operating_costs import BUSINESS_OPERATING_COST_KEY
from world_engine.business_setup import new_game_starter_business
from world_engine.economy import EconomyKernel
from world_engine.procedural import ProceduralWorldGenerator


CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 1,
}
NAMESPACE = "workshop"
SEED = "starter-workshop-receipt"
BUSINESS = "player.business.interact"
MARKET = "economy.interact"


def _producer(payload):
    return next(
        row for row in payload["economy_producers"]
        if row["id"].endswith("__producer_starter_business")
    )


def test_only_current_opt_in_generates_inert_workshop_terms():
    def generate(profile):
        return ProceduralWorldGenerator().generate(
            SEED, CONFIG, namespace=NAMESPACE, starter_business_profile=profile
        )["payload"]

    assert all(
        not row["id"].endswith("__producer_starter_business")
        for row in generate(None)["economy_producers"]
    )
    legacy = _producer(generate({"contract": "starter_business_sale_v1"}))
    assert BUSINESS_OPERATING_COST_KEY not in legacy["state"]
    current = _producer(generate(new_game_starter_business()))
    assert not current["active"]
    assert current["state"][BUSINESS_OPERATING_COST_KEY]["overhead"] == [{
        "line_id": "workshop_upkeep",
        "label": "Workshop upkeep",
        "payee_kind": "location",
        "payee_id": current["location_id"],
        "amount": 1.0,
    }]


@pytest.fixture
def generated_workshop(tmp_path):
    engine = WorldEngine(tmp_path / "generated-workshop.sqlite3")
    engine.ensure_campaign("shop", "Workshop witness", "1492-01-01T00:00:00+00:00")
    staged = engine.stage_generated_world(
        "shop", "generated", SEED, CONFIG, namespace=NAMESPACE,
        starter_business_profile=new_game_starter_business(),
    )
    payload = staged["generation"]["payload"]
    actor = payload["characters"][0]["id"]
    validation = engine.author_validate("shop", "generated")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("shop", "generated", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("shop", "generated")["status"] == "promoted"
    engine.ensure_save_slot_for_campaign("shop", active_character_id=actor, activate=True)

    def turn(key, capability, **parameters):
        result = engine.resolve_turn(
            "shop", actor_kind="character", actor_id=actor,
            mode="execute", enforce_pbem=True, idempotency_key=key,
            intents=[{"capability": capability, "parameters": parameters}],
        )
        assert result["status"] == "completed", result
        return result["steps"][0]["result"]

    return engine, payload, turn


def test_generated_workshop_public_purchase_supply_operate_upkeep_and_sale(generated_workshop):
    engine, payload, turn = generated_workshop
    actor = payload["characters"][0]["id"]
    producer = _producer(payload)
    producer_id = producer["id"]
    location = producer["location_id"]
    market = next(row["id"] for row in payload["economy_markets"] if row["location_id"] == location)
    recipe = next(row for row in payload["recipes"] if row["id"] == producer["recipe_id"])
    grain, grain_per_batch = next(iter(recipe["inputs"].items()))
    output = recipe["output_item_id"]

    def business(key, action):
        return turn(key, BUSINESS, action=action, producer_id=producer_id)

    def balance(kind, owner):
        with engine._db() as db:
            return EconomyKernel(engine)._balance_db(db, "shop", kind, owner, "gp")

    offer, = turn("options", BUSINESS, action="options")["acquisition_offers"]
    assert offer["producer_id"] == producer_id and offer["affordable"]
    target = {"producer_id": producer_id, "offer_id": offer["offer_id"]}
    quoted = turn("quote", BUSINESS, action="quote", **target)
    assert quoted["offer"]["price"] == 25
    buyer_before_sale = balance("character", actor)
    seller_before_sale = balance("location", location)
    purchased = turn("purchase", BUSINESS, action="purchase", **target)
    assert purchased["owner_id"] == actor
    assert balance("character", actor) == buyer_before_sale - 25
    assert balance("location", location) == seller_before_sale + 25

    turn("buy-grain", MARKET, action="buy", market_id=market, item_id=grain, qty=2 * grain_per_batch)
    assert business("resume", "resume")["active"]
    status = business("status-before-enable", "status")["business"]
    assert "enable_lifecycle" in status["actions"]
    choices, _, lines, _ = local_options(engine, engine.get_active_save_slot(), {BUSINESS}, [], [])
    enable = _choice({"options": choices}, BUSINESS, action="enable_lifecycle", producer_id=producer_id)
    assert "1 gp every 24 h" in enable["label"]
    assert any("1 gp every 24 h" in line and "not enabled" in line for line in lines)
    assert not status["operating_lifecycle"]["enabled"]

    # Allow the hourly economy boundary after the producer's full day of work.
    turn("wait-unenrolled", "world.advance", minutes=1260)
    free = business("produce-unenrolled", "operate")
    assert free["production_batches"] == 1, free
    assert {delta["key"]: delta["delta"] for delta in free["inventory_deltas"]} == {
        grain: -grain_per_batch,
        output: recipe["output_qty"],
    }
    assert not free["balance_deltas"]

    funds_after_production = balance("character", actor)
    enabled = business("enable", "enable_lifecycle")["operating_lifecycle"]
    assert enabled["enabled"]
    assert enabled["overhead_per_period"] == 1
    assert balance("character", actor) == funds_after_production

    turn("wait-enrolled", "world.advance", minutes=1260)
    payee_before = balance("location", location)
    paid = business("produce-enrolled", "operate")
    assert paid["production_batches"] == 1, paid
    assert balance("character", actor) == funds_after_production - 1
    assert balance("location", location) == payee_before + 1
    assert business("produce-enrolled", "operate") == paid
    assert balance("character", actor) == funds_after_production - 1
    with engine._db() as db:
        receipts = db.execute(
            """SELECT status,total FROM economy_business_cost_receipts
               WHERE campaign_id='shop' AND producer_id=?""", (producer_id,),
        ).fetchall()
        assert [tuple(receipt) for receipt in receipts] == [("settled", 1.0)]

    before_revenue = balance("character", actor)
    sold = turn("sell-provisions", MARKET, action="sell", market_id=market, item_id=output, qty=2)
    assert sold["total"] > 0
    assert balance("character", actor) == pytest.approx(before_revenue + sold["total"])


def test_player_approval_reports_workshop_net_deltas(generated_workshop, tmp_path, monkeypatch):
    import app

    engine, payload, turn = generated_workshop
    producer = _producer(payload)
    producer_id = producer["id"]
    market = next(row["id"] for row in payload["economy_markets"] if row["location_id"] == producer["location_id"])
    recipe = next(row for row in payload["recipes"] if row["id"] == producer["recipe_id"])
    grain, grain_per_batch = next(iter(recipe["inputs"].items()))
    output = recipe["output_item_id"]

    offer, = turn("options", BUSINESS, action="options")["acquisition_offers"]
    turn("purchase", BUSINESS, action="purchase", producer_id=producer_id, offer_id=offer["offer_id"])
    turn("buy-grain", MARKET, action="buy", market_id=market, item_id=grain, qty=grain_per_batch)
    turn("resume", BUSINESS, action="resume", producer_id=producer_id)
    turn("enable", BUSINESS, action="enable_lifecycle", producer_id=producer_id)
    turn("wait", "world.advance", minutes=1260)

    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    state = player.resume(engine.get_active_save_slot()["slot_id"])
    option = _choice(state, BUSINESS, action="operate", producer_id=producer_id)
    proposal = dict(_binding(state), capability=option["capability"], parameters=option["parameters"])
    pending = player.stage_turn(proposal)
    proposal_id = pending["proposal_id"]
    receipt = player.approve(proposal_id)

    assert receipt["status"] == "completed", receipt
    assert receipt["result"]["production_batches"] == 1, receipt
    assert {row["key"]: row["delta"] for row in receipt["result"]["inventory_deltas"]} == {
        grain: -grain_per_batch,
        output: recipe["output_qty"],
    }
    assert receipt["result"]["balance_deltas"] == [{"key": "gp", "delta": -1}]
    assert "Completed 1 production batch." in receipt["summary"]
    assert f"{-grain_per_batch:+g} {grain}" in receipt["summary"]
    assert f"{recipe['output_qty']:+g} {output}" in receipt["summary"]
    assert "Net -1 gp." in receipt["summary"]
    assert player.approve(proposal_id) == player.get_receipt(proposal_id) == receipt
