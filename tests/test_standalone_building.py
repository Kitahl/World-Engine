"""Exercise standalone building offers with the existing disposable fixture worlds."""

import pytest

from standalone_building import building_options
from test_player_housing import _issue
from test_player_housing import _world as housing_world
from test_public_player_construction import _world as construction_world
from world_engine.economy import EconomyKernel


def _find(options, action):
    return next(option for option in options if option["parameters"]["action"] == action)


def _resolve(engine, option, key):
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{
            "capability": option["capability"],
            "parameters": option["parameters"],
        }],
        enforce_pbem=True,
        idempotency_key=key,
    )
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


@pytest.mark.parametrize("domain", ["housing", "construction"])
def test_building_offers_use_real_quotes_and_advance_projects(tmp_path, domain):
    if domain == "housing":
        engine, kernel = housing_world(tmp_path)
        _issue(engine, kernel)
    else:
        engine, _ = construction_world(tmp_path)

    def options():
        return building_options(engine, "c", "hero", "town")

    before = engine.get_campaign("c")
    offered = options()
    assert engine.get_campaign("c") == before
    assert building_options(engine, "c", "hero", "far") == []
    assert building_options(engine, "c", "foreign", "town") == []
    quote = _find(offered, "quote")
    start = _find(offered, "start")
    assert start["capability"] == f"player.{domain}.interact"
    assert "10 gp" in start["label"] and "4 wood" in start["label"]
    assert start["parameters"]["quote_id"] == _resolve(engine, quote, "quote")["quote_id"]
    _resolve(engine, start, "start")

    for step in range(2 if domain == "housing" else 1):
        work = _find(options(), "work")
        assert "60 min" in work["label"]
        _resolve(engine, work, f"work-{step}")
    finished = options()
    assert "completed" in _find(finished, "status")["label"]
    assert not any(option["parameters"]["action"] == "work" for option in finished)
    if domain == "housing":
        _resolve(engine, _find(finished, "occupy"), "occupy")
        _resolve(engine, _find(options(), "vacate"), "vacate")
        _find(options(), "occupy")


def test_unfunded_local_right_remains_quotable(tmp_path):
    engine, _ = construction_world(tmp_path)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", "character", "hero", "wood", 1)

    offered = building_options(engine, "c", "hero", "town")
    assert [option["parameters"]["action"] for option in offered] == ["quote"]
    engine.move_actor("c", "character", "hero", "far", require_reachable=False)
    assert building_options(engine, "c", "hero", "far") == []
