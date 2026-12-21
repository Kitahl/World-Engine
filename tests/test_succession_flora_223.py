"""Observe authored wild plant cohorts through public turns."""

from test_player_wilderness import _engine
from test_wildlife_ecology import _observe, _world_turn
from world_engine import WorldEngine
from world_engine.simulation import SimulationKernel


def _patch(engine, resource="oak", location="woods", **metadata):
    engine.save_item_def("c", resource, resource.title())
    engine.save_resource_node(
        "c", resource, location, resource, qty=2, qty_max=4, regen_per_day=0,
        metadata={
            "wilderness_observable": True,
            "vegetation": {"capacity": 6, "stage_days": 1, "mature_plants": 1},
            **metadata,
        },
    )


def test_public_vegetation_reproduction_canopy_and_reopen_without_animals(tmp_path):
    engine = _engine(tmp_path)
    _patch(engine)
    initial = _observe(engine, "start")["vegetation"]
    assert initial == [dict(resource_id="oak", name="Oak", stage="grassland",
                            seedlings=0, saplings=0, mature_plants=1)]
    for day, (stage, seeds, young, adults) in enumerate([
        ("grassland", 1, 0, 1),
        ("scrub", 1, 1, 1),
        ("scrub", 1, 1, 2),
        ("woodland", 2, 1, 3),
    ], 1):
        _world_turn(engine, f"day-{day}", "world.advance", minutes=1440)
        assert _observe(engine, f"look-{day}")["vegetation"] == [
            dict(resource_id="oak", name="Oak", stage=stage,
                 seedlings=seeds, saplings=young, mature_plants=adults)
        ]
    engine = WorldEngine(engine.db_path)
    assert _world_turn(engine, "day-4", "world.advance", minutes=1440)["idempotent_replay"]
    assert _observe(engine, "new-look")["vegetation"] == _observe(engine, "look-4")["vegetation"]
    engine.advance_world("c", 7 * 1440)
    assert _observe(engine, "canopy")["vegetation"] == [
        dict(resource_id="oak", name="Oak", stage="woodland",
             seedlings=0, saplings=0, mature_plants=6)]
    assert SimulationKernel(engine).get_resource_node("c", "oak")["qty"] == 2


def test_vegetation_wait_partition_and_local_visibility(tmp_path):
    observations = []
    for index, waits in enumerate(([6 * 1440], [720, 1440, 3600, 2880])):
        path = tmp_path / str(index)
        path.mkdir()
        engine = _engine(path)
        engine.upsert_location("c", "ridge", "Ridge")
        _patch(engine, vegetation=dict(capacity=6, mature_plants=1, stage_days=2, private_note="secret"))
        _patch(engine, "pine", location="ridge")
        _patch(engine, "hidden", hidden=True)
        _patch(engine, "secret", vegetation=dict(capacity=4, mature_plants=1, visibility="private"))
        _patch(engine, "invalid", vegetation=dict(capacity=4, mature_plants=5))
        _patch(engine, "bad-period", vegetation=dict(capacity=4, stage_days=False))
        _patch(engine, "not-wild", wilderness_observable=False)
        _patch(engine, "empty", vegetation=dict(capacity=4, stage_days=1))
        for minutes in waits:
            engine.advance_world("c", minutes)
        observations.append(_observe(WorldEngine(engine.db_path), "read")["vegetation"])
    assert observations[0] == observations[1] == [
        dict(resource_id="empty", name="Empty", stage="grassland",
             seedlings=0, saplings=0, mature_plants=0),
        dict(resource_id="oak", name="Oak", stage="scrub", seedlings=1, saplings=1, mature_plants=2),
    ]
