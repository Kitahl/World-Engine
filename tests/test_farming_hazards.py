import pytest

from test_seasonal_crop import _farm, _status, _wait, fixture
from world_engine import WorldEngine
from world_engine.environment import EnvironmentKernel


def plant(tmp_path):
    engine = fixture._world(tmp_path)
    for action in ("prepare_soil", "plant", "irrigate"):
        _farm(engine, action, action)
    return engine


def test_local_blight_and_partial_harvest(tmp_path):
    engine = plant(tmp_path)
    target = {"type": "location", "id": "farm"}
    env = EnvironmentKernel(engine)
    env.apply_effect("c", "blight", target, intensity=.6)
    _wait(engine, 50, "grow")
    crop = _status(engine, "damage")["crop"]
    assert crop["hazards"] == ["blight"]
    assert 0 < crop["lost_qty"] < 1
    env.clear_effect("c", "blight", target)
    engine = WorldEngine(engine.db_path)
    _farm(engine, "harvest", "first")
    assert fixture._turn(engine, "harvest", "first")["idempotent_replay"]
    _farm(engine, "harvest", "second")
    assert fixture._inventory(engine, "grain") == pytest.approx(2 - crop["lost_qty"])
    assert _status(engine, "after")["crop"]["phase"] == "fallow"
    assert _farm(engine, "prepare_soil", "fresh")["crop"]["lost_qty"] == 0


def test_field_spoilage_after_maturity(tmp_path):
    engine = plant(tmp_path)
    _wait(engine, 1440, "day")
    assert not _status(engine, "no-loss")["crop"]["hazards"]
    _wait(engine, 90, "late")
    crop = _status(engine, "overripe")["crop"]
    assert crop["hazards"] == ["spoilage"]
    assert crop["lost_qty"] == pytest.approx(.05)


def test_hot_humid_storm_changes_public_harvest(tmp_path):
    engine = plant(tmp_path)
    with engine._write_db() as db:
        db.execute("""INSERT INTO environment_weather
            (campaign_id,scope_type,scope_id,condition,temperature_c,humidity,severity,generated_world_time,updated_at)
            VALUES('c','location','farm','storm',25,.9,.8,?,?)""",
            (fixture.START.isoformat(), engine._now()))
    _wait(engine, 50, "storm")
    crop = _status(engine, "after-storm")["crop"]
    assert crop["hazards"] == ["pests", "severe weather"]
    assert crop["lost_qty"] == pytest.approx(.12)
    with engine._write_db() as db:
        db.execute("UPDATE environment_weather SET humidity=.3,severity=0,condition='clear' WHERE campaign_id='c'")
    _farm(engine, "harvest", "first")
    _farm(engine, "harvest", "last")
    assert fixture._inventory(engine, "grain") == pytest.approx(1.88)
