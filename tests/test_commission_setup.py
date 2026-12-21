"""Generated workshop opening terms, prior to any customer purchase."""

from copy import deepcopy

import pytest

from test_starter_workshop_loop import CONFIG, NAMESPACE, SEED
from world_engine import WorldEngine
from world_engine.business_setup import new_game_starter_business
from world_engine.commission_recipes import describe_db
from world_engine.commission_setup import add_commission
from world_engine.commission_transport import route_db
from world_engine.economy import EconomyKernel
from world_engine.living_defaults import new_game_demographics
from world_engine.procedural import ProceduralWorldGenerator


def _generate(profile, **kwargs):
    return ProceduralWorldGenerator().generate(
        SEED,
        CONFIG,
        namespace=NAMESPACE,
        starter_business_profile=profile,
        **kwargs,
    )["payload"]


def test_opt_in_adds_definitions_without_minting_cash_or_inventory():
    default, legacy = (
        _generate(None),
        _generate({"contract": "starter_business_sale_v1"}),
    )
    for payload in (default, legacy):
        before = deepcopy(payload)
        add_commission(payload, NAMESPACE)
        assert before == payload
        assert all(
            "commission" not in row["state"] for row in payload["economy_markets"]
        )
    older = _generate({"contract": "starter_business_sale_v2"})
    assert not any("commission" in m["state"] for m in older["economy_markets"])
    original = _generate({"contract": "starter_business_sale_v3"})
    assert any("commission" in m["state"] for m in original["economy_markets"])
    assert original["economy_supply_links"] == default["economy_supply_links"]
    current = _generate(new_game_starter_business())
    assert current == _generate(new_game_starter_business())
    for key in ("economy_inventories", "economy_balances", "economy_market_items"):
        assert current[key] == default[key]
    for key, count in (
        ("items", 2),
        ("recipes", 2),
        ("economy_routes", 2),
        ("economy_supply_links", 2),
        ("npcs", 0),
    ):
        assert len(current[key]) == len(default[key]) + count
    before = deepcopy(current)
    add_commission(current, NAMESPACE)
    assert current == before


@pytest.mark.parametrize(
    "profile", [None, new_game_demographics()], ids=["workshop", "new-game"]
)
def test_generated_order_terms_survive_validation_promotion_and_reopen(
    tmp_path, profile
):
    engine = WorldEngine(tmp_path / "commission.sqlite3")
    engine.ensure_campaign("shop", "Tools", "1492-01-01T00:00:00+00:00")
    generated = engine.stage_generated_world(
        "shop",
        "generated",
        SEED,
        CONFIG,
        namespace=NAMESPACE,
        demographic_profile=profile,
        starter_business_profile=new_game_starter_business(),
    )["generation"]
    payload = generated["payload"]
    (market,) = [m for m in payload["economy_markets"] if "commission" in m["state"]]
    offer = market["state"]["commission"]
    workshop = next(
        p
        for p in payload["economy_producers"]
        if p["id"].endswith("__producer_starter_business")
    )
    source = payload["characters"][0]["location"]
    customer = payload["characters"][0]["id"]
    assert source != offer["destination_id"]
    assert (
        (market["owner_kind"], market["owner_id"])
        == (workshop["owner_kind"], workshop["owner_id"])
        == ("location", source)
    )
    validation = engine.author_validate("shop", "generated")
    assert validation["valid"], validation
    dry = engine.author_dry_run("shop", "generated", days=1)
    assert dry["passed"], dry
    assert engine.author_promote("shop", "generated")["status"] == "promoted"
    if profile is None:
        # The starter workshop is for sale. Its buyer does not own the market.
        engine.ensure_save_slot_for_campaign(
            "shop", active_character_id=customer, activate=True
        )
        sale = workshop["state"]["player_business_sale_offer"]
        purchase = engine.resolve_turn(
            "shop",
            actor_kind="character",
            actor_id=customer,
            mode="execute",
            enforce_pbem=True,
            pbem_policy_enabled=False,
            idempotency_key="buy-separate-workshop",
            intents=[
                {
                    "capability": "player.business.interact",
                    "parameters": {
                        "action": "purchase",
                        "producer_id": workshop["id"],
                        "offer_id": sale["offer_id"],
                    },
                }
            ],
        )
        assert purchase["status"] == "completed", purchase
        assert purchase["steps"][0]["result"]["owner_id"] == customer
    engine = WorldEngine(engine.db_path)
    economy = EconomyKernel(engine)
    order = dict(
        offer,
        customer_id=customer,
        location_id=source,
        source_market_id=market["id"],
        owner_kind="location",
        owner_id=source,
    )
    with engine._db() as db:
        row = db.execute(
            "SELECT state_json FROM economy_markets WHERE campaign_id='shop' AND id=?",
            (market["id"],),
        ).fetchone()
        assert engine._loads(row[0])["commission"] == offer
        worker = db.execute(
            "SELECT * FROM npcs WHERE campaign_id='shop' AND id=?",
            (offer["worker_id"],),
        ).fetchone()
        assert (
            worker["location"] == source
            and worker["status"] == "alive"
            and worker["hp"] > 0
        )
        assert engine._loads(worker["stats_json"])["commission_worker"] is True
        assert (
            economy._balance_db(db, "shop", "location", source, "gp")
            >= 2 * offer["wage_gp"]
            == 4
        )
        assert (
            economy._balance_db(db, "shop", "character", customer, "gp")
            >= offer["fee_gp"]
            == 8
        )
        terms = describe_db(engine, db, "shop", order)
        assert terms["minutes"] == [30, 30]
        assert terms["quantity"] == terms["intermediate_qty"] == 2
        assert terms["first_inputs"] == {
            NAMESPACE + "__item_ore": 2,
            NAMESPACE + "__item_timber": 2,
        }
        for item, qty in terms["first_inputs"].items():
            assert (
                economy._inventory_qty_db(db, "shop", "location", source, item) >= qty
            )
        for location in (source, offer["destination_id"]):
            for field in ("intermediate_item_id", "output_item_id"):
                assert (
                    economy._inventory_qty_db(
                        db, "shop", "location", location, terms[field]
                    )
                    == 0
                )
        route = route_db(engine, db, "shop", {**order, **terms})
        assert route["id"] == offer["route_id"] and route["capacity_qty_per_day"] == 2
        road = db.execute(
            """SELECT travel_hours FROM location_links WHERE campaign_id='shop'
                             AND from_id=? AND to_id=?""",
            (source, offer["destination_id"]),
        ).fetchone()
        assert route["travel_hours"] == road[0] > 0
