import pytest

from world_engine.travel_modes import mode_offers


def leg(*offers):
    return {"travel_modes": list(offers)}


def test_multileg_requires_common_mode_and_rounds_canonical_time_once():
    sneak = {"mode": "sneak"}
    assert mode_offers(1.01, [leg(sneak, {"mode": "crawl"}), leg(sneak)], {}, 0) == [
        {"mode": "sneak", "minutes": 91, "extra_fatigue": 4, "fare_gp": 0, "item_id": None}
    ]
    assert mode_offers(1, [leg(sneak), {}], {}, 0) == []


def test_same_inventory_item_and_strictest_load_limit():
    first = {"mode": "mount", "item_id": "pony", "max_load": 0.8}
    second = first | {"max_load": 0.5}
    route = [leg(first), leg(second)]
    assert mode_offers(1, route, {"pony": 1}, 0.5)[0]["item_id"] == "pony"
    assert mode_offers(1, route, {"pony": 1}, 0.6) == []
    assert mode_offers(1, route, {"pony": True}, 0.5) == []
    assert mode_offers(1, [leg(first), leg(second | {"item_id": "horse"})],
                       {"pony": 1, "horse": 1}, 0) == []


def test_transit_requires_real_fares_and_sums_each_leg():
    paid = {"mode": "transit", "fare_gp": 10}
    assert mode_offers(1, [leg(paid), leg(paid | {"fare_gp": 20})], {}, 0)[0]["fare_gp"] == 30
    assert mode_offers(1, [leg(paid), leg({"mode": "transit"})], {}, 0) == []
    expensive = leg(paid | {"fare_gp": 600_000})
    assert mode_offers(1, [expensive, expensive], {}, 0) == []


def test_bad_and_conflicting_rows_leave_other_modes_available():
    route = leg(
        {"mode": "climb", "fare_gp": 1},
        {"mode": "climb", "fare_gp": 2},
        {"mode": "swim", "max_load": True},
        {"mode": "jump", "speed": 100},
        {"mode": "ship"},
        {"mode": "crawl"},
        {"mode": "crawl"},
    )
    assert [offer["mode"] for offer in mode_offers(1, [route], {}, 0)] == ["crawl"]


def test_load_saturates_and_oversized_time_is_not_truncated():
    route = [leg({"mode": "vehicle", "item_id": "cart", "max_load": 1})]
    assert mode_offers(1440, route, {"cart": 1}, 1.2)[0]["minutes"] == 43_200
    assert mode_offers(1441, route, {"cart": 1}, 1.2) == []


@pytest.mark.parametrize("hours, load", [
    (0, 0), (-1, 0), (True, 0), (float("inf"), 0), (1, float("nan")), (1, False),
])
def test_invalid_inputs_offer_no_advanced_mode(hours, load):
    assert mode_offers(hours, [leg({"mode": "crawl"})], {}, load) == []


@pytest.mark.parametrize("mode", ["mount", "vehicle", "ship", "transit"])
@pytest.mark.parametrize("field,key", [("max_cargo_kg", "mass_kg"), ("max_cargo_l", "bulk_l")])
def test_cargo_private_unknown_extra_carrier_and_independent_dimensions(mode, field, key):
    method = {"mode": mode, "fare_gp": 1, field: 2}
    if mode != "transit":
        method["item_id"] = "carrier"

    def fits(qty, private):
        cargo = [("carrier", qty, {key: 20}), ("box", 1, private)]
        return bool(mode_offers(1, [leg(method)], {"carrier": qty}, 0, cargo=cargo))

    qty = 0 if mode == "transit" else 1
    assert fits(qty, {key: 2, "hidden": True})
    assert not fits(qty, {"hidden": True})
    assert not fits(qty, {key: 3, "hidden": True})
    assert not fits(qty + 1, {key: 0})
    method[field] = True
    assert not fits(qty, {key: 0})
