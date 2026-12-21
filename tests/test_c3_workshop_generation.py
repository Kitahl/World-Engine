"""Check generation prerequisites before promotion. Never seed additional funds."""

from copy import deepcopy

import pytest

from test_starter_workshop_loop import CONFIG, NAMESPACE, SEED, _producer
from world_engine.business_setup import new_game_starter_business
from world_engine.commission_setup import add_commission
from world_engine.procedural import ProceduralWorldGenerator


def _base():
    # Version 2 includes a workshop with overhead but no commission.
    return ProceduralWorldGenerator().generate(
        SEED, CONFIG, namespace=NAMESPACE,
        starter_business_profile={"contract": "starter_business_sale_v2"},
    )["payload"]


@pytest.mark.parametrize("seed", [SEED, "c3-orchard", "c3-river"])
def test_generated_sites_report_real_terms_without_changing_old_profiles(seed, record_property):
    def generate():
        return ProceduralWorldGenerator().generate(
            seed, CONFIG, namespace=NAMESPACE, starter_business_profile=new_game_starter_business()
        )
    world = generate()
    report = world["manifest"]["workshop_commission"]
    payload = world["payload"]
    assert report == generate()["manifest"]["workshop_commission"]
    assert "workshop_commission" not in payload["_generation"]
    source = _producer(payload)["location_id"]
    assert report["status"] == "configured", report
    assert report["location_id"] == source != report["destination_id"]
    market, = [row for row in payload["economy_markets"] if "commission" in row["state"]]
    terms = market["state"]["commission"]
    assert terms["destination_id"] == report["destination_id"]
    assert any(row["id"] == terms["worker_id"] and row["location"] == source
               for row in payload["npcs"])
    assert any(r["id"] == terms["route_id"] and r["travel_hours"] == report["travel_hours"]
               for r in payload["economy_routes"])
    record_property("seed", seed)
    record_property("site", str(report))


@pytest.mark.parametrize("reason", [
    "no_open_delivery_route", "insufficient_materials", "no_eligible_worker",
    "customer_cannot_pay", "unfunded_labor", "missing_public_material",
])
def test_blocked_site_does_not_fabricate_a_commission(reason):
    payload = _base()
    source = _producer(payload)["location_id"]
    ore = f"{NAMESPACE}__item_ore"
    if reason == "no_open_delivery_route":
        for link in payload["location_links"]:
            link.setdefault("metadata", {})["travel_closed"] = True
    elif reason == "insufficient_materials":
        for row in payload["economy_inventories"]:
            if row["owner_id"] == source and row["item_id"] == ore:
                row["qty"] = 1.5
    elif reason == "missing_public_material":
        for item in payload["items"]:
            if item["id"] == ore:
                item.setdefault("metadata", {})["hidden"] = True
    elif reason == "no_eligible_worker":
        for npc in payload["npcs"]:
            npc.setdefault("stats", {})["commission_worker"] = False
    else:
        payer = source if reason == "unfunded_labor" else payload["characters"][0]["id"]
        for row in payload["economy_balances"]:
            if row["owner_id"] == payer:
                row["amount"] = 0
    before = deepcopy(payload)
    assert add_commission(payload, NAMESPACE, restock=True) == {"status": "blocked", "reason": reason}
    assert before == payload


def test_return_journey_must_be_usable_independently_of_outbound():
    payload = _base()
    source = _producer(payload)["location_id"]
    end = next(loc["id"] for loc in payload["locations"] if loc["id"] != source)
    out = dict(from_id=source, to_id=end, travel_hours=2, bidirectional=False)
    back = dict(out, from_id=end, to_id=source, metadata={"travel_closed": True})
    payload["location_links"] = [out, back]
    report = add_commission(payload, NAMESPACE, restock=True)
    assert report["status"] == "configured" and report["restock"] == "no_open_return_route"
    assert not any(link["id"].startswith(f"{NAMESPACE}__workshop_input_")
                   for link in payload["economy_supply_links"])
