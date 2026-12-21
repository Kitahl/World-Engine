import pytest
from world_engine.travel_terms import travel_terms


def test_pace_load_and_terrain():
    assert travel_terms(1.25, {"terrain": "Swamp"}, "normal", 1)["minutes"] == 75
    assert travel_terms(1, {}, "cautious", 0.5)["minutes"] == 75
    assert travel_terms(1, {}, "run", 0.5)["minutes"] == 45
    assert travel_terms(1, {}, "run", 1)["minutes"] == 57
    assert travel_terms(0.001, {}, "normal", 0)["minutes"] == 1


def test_zero_defaults_and_fatigue_cap():
    terms = travel_terms(0, {"route_kind": "interior", "terrain": "custom"}, "run", 1)
    assert terms == dict(minutes=0, fatigue=0, terrain="unknown", route_kind="interior", pace="run")
    assert travel_terms(100, {}, "run", 1)["fatigue"] == 100


@pytest.mark.parametrize("bad", [
    {"hours": True}, {"hours": -1}, {"hours": float("inf")}, {"hours": 10**1000},
    {"load_ratio": float("nan")}, {"load_ratio": 1.1}, {"load_ratio": False},
    {"pace": "fast"}, {"metadata": []}, {"metadata": {"terrain": True}},
])
def test_rejects_invalid_input(bad):
    args = dict(hours=1, metadata={}, pace="normal", load_ratio=0)
    with pytest.raises((TypeError, ValueError)):
        travel_terms(**(args | bad))
