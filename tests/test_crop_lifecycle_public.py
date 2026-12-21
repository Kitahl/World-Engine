"""Public and autonomous qualification for the shared crop lifecycle gate."""
from __future__ import annotations

from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_farming import FARMING_PROVIDER
from world_engine.simulation import SimulationKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)
PROFILE = {
    "seed_item_id": "seed",
    "seed_qty": 1,
    "water_item_id": "water",
    "water_qty": 2,
    "prepare_minutes": 10,
    "plant_minutes": 10,
    "irrigate_minutes": 10,
    "growth_minutes": 60,
    "yield_qty": 2,
}


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "crop.sqlite3")
    engine.ensure_campaign("c", "Crop cycle", START.isoformat())
    engine.upsert_location("c", "farm", "Farm", tags=["outdoors"])
    engine.upsert_character("c", "hero", "Hero", location="farm")
    engine.upsert_npc("c", "thief", "Thief", location="farm")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for item_id in ("grain", "seed", "water"):
        engine.save_item_def("c", item_id, item_id.title())
    engine.set_inventory_item("c", "character", "hero", "seed", 1)
    engine.set_inventory_item("c", "character", "hero", "water", 2)
    engine.save_resource_node(
        "c", "field", "farm", "grain", qty=0, qty_max=2, regen_per_day=0,
        metadata={
            "farm_public_action_enabled": True,
            "crop_profile_v1": PROFILE,
            # A managed crop must remain ineligible even if authoring also
            # advertises the generic wilderness seam.
            "wilderness_observable": True,
            "wilderness_methods": ["harvest"],
        },
    )
    engine.save_resource_node(
        "c", "hidden-field", "farm", "grain", qty=1, qty_max=1, regen_per_day=0,
        metadata={"farm_public_action_enabled": True, "hidden": True},
    )
    economy = EconomyKernel(engine)
    economy.save_extractor(
        "c", "a-thief", "farm", "npc", "thief", "field",
        units_per_day=24, max_units_per_step=10,
    )
    economy.save_extractor(
        "c", "hero-a", "farm", "character", "hero", "field",
        units_per_day=24, max_units_per_step=10,
    )
    economy.save_extractor(
        "c", "hero-b", "farm", "character", "hero", "field",
        units_per_day=24, max_units_per_step=10,
    )
    economy.save_extractor(
        "c", "hidden-extractor", "farm", "character", "hero", "hidden-field",
        units_per_day=24, max_units_per_step=10, active=False,
    )
    return engine


def _turn(engine: WorldEngine, action: str, key: str, *, extractor_id: str = "hero-a", mode: str = "execute") -> dict:
    parameters = {"action": action}
    if action != "status":
        parameters["extractor_id"] = extractor_id
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        intents=[{"capability": FARMING_PROVIDER.capability_id, "parameters": parameters}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
    )


def _inventory(engine: WorldEngine, item_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", "character", "hero", item_id
        )


def test_public_prepare_plant_irrigate_harvest_is_finite_replayable_and_reopens(tmp_path):
    engine = _world(tmp_path)

    status = _turn(engine, "status", "status")
    visible = status["steps"][0]["result"]["extractors"]
    assert [row["id"] for row in visible] == ["hero-a", "hero-b"]
    plot = next(row for row in visible if row["id"] == "hero-a")
    assert plot["crop"]["phase"] == "fallow"
    assert plot["available_actions"] == ["prepare_soil", "pause"]
    assert "wilderness_observable" not in str(plot)

    prepared = _turn(engine, "prepare_soil", "prepare")
    assert prepared["status"] == "completed", prepared
    assert prepared["action_time"]["entries"][0]["applied_minutes"] == 10
    assert prepared["steps"][0]["result"]["crop"]["phase"] == "prepared"

    plan = _turn(engine, "plant", "plant-plan", mode="plan")
    assert plan["status"] == "planned"
    assert _inventory(engine, "seed") == 1
    planted = _turn(engine, "plant", "plant")
    assert planted["status"] == "completed", planted
    assert _inventory(engine, "seed") == 0

    early = _turn(engine, "harvest", "early")
    assert early["status"] in {"failed", "rejected_by_action_boundary"}
    assert _inventory(engine, "grain") == 0

    irrigated = _turn(engine, "irrigate", "irrigate")
    assert irrigated["status"] == "completed", irrigated
    assert _inventory(engine, "water") == 0

    advanced = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 50}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="grow",
    )
    assert advanced["status"] == "completed", advanced
    # Ordinary world time can mature the crop, but it cannot perform the
    # controlled character's harvest or materialize its yield.
    with engine._db() as db:
        assert _inventory(engine, "grain") == 0
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT yield_materialized FROM economy_crop_cycles WHERE campaign_id='c' AND resource_node_id='field'"
        ).fetchone()[0] == 0

    harvested = _turn(engine, "harvest", "harvest-first")
    assert harvested["status"] == "completed", harvested
    # The selected extractor receives exactly its paid one-hour capacity:
    # 24 units/day * 1/24 day = 1.  Idle growth time is not labour credit,
    # and the other same-owner extractor is not implicitly authorized.
    assert _inventory(engine, "grain") == 1
    assert harvested["steps"][0]["result"]["extraction"]["qty"] == 1
    assert harvested["steps"][0]["result"]["crop"]["phase"] == "mature"
    replay_first = _turn(engine, "harvest", "harvest-first")
    assert replay_first["idempotent_replay"] is True
    assert _inventory(engine, "grain") == 1

    harvested_remaining = _turn(engine, "harvest", "harvest-second")
    assert harvested_remaining["status"] == "completed", harvested_remaining
    assert harvested_remaining["steps"][0]["result"]["extraction"]["qty"] == 1
    assert _inventory(engine, "grain") == 2
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM inventories WHERE campaign_id='c' AND owner_kind='npc' AND owner_id='thief' AND item_id='grain'"
        ).fetchone() is None
        cycle = db.execute(
            "SELECT phase,cycle_no,yield_materialized,owner_kind,owner_id FROM economy_crop_cycles WHERE campaign_id='c' AND resource_node_id='field'"
        ).fetchone()
        assert tuple(cycle) == ("fallow", 1, 1, "character", "hero")
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()[0] == 0
        extraction_ids = [
            engine._loads(row["payload_json"])["extractor_id"]
            for row in db.execute(
                "SELECT payload_json FROM events WHERE campaign_id='c' AND event_type='economy_resource_extracted' ORDER BY id"
            )
        ]
        assert extraction_ids == ["hero-a", "hero-a"]

    replay_second = _turn(engine, "harvest", "harvest-second")
    assert replay_second["idempotent_replay"] is True
    reopened = WorldEngine(engine.db_path)
    assert _inventory(reopened, "grain") == 2
    assert _turn(reopened, "status", "reopen-status")["status"] == "completed"


def test_crop_profile_blocks_generic_stock_growth_and_wilderness_harvest(tmp_path):
    engine = _world(tmp_path)
    # Deliberately invalid authored regeneration remains fail-closed in the
    # generic stock integrator; malformed crop state must not mint yield.
    engine.save_resource_node(
        "c", "invalid-crop", "farm", "grain", qty=0, qty_max=10, regen_per_day=10,
        metadata={"crop_profile_v1": PROFILE, "wilderness_observable": True},
    )
    SimulationKernel(engine).save_rule(
        "c", "all-stock", "stock", cadence="hour", target="resource_nodes.qty"
    )
    advanced = engine.advance_world("c", 24 * 60, "generic stock must skip crops")
    assert advanced["simulation"]["stock"] == 0
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='invalid-crop'"
        ).fetchone()[0] == 0
    options = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "player.wilderness.interact", "parameters": {"action": "options"}}],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="wild-options",
    )
    assert options["status"] == "completed", options
    assert options["steps"][0]["result"]["targets"] == []


def test_malformed_resource_metadata_never_falls_back_to_generic_regeneration(tmp_path):
    engine = _world(tmp_path)
    engine.save_resource_node(
        "c", "corrupt-node", "farm", "grain", qty=0, qty_max=10, regen_per_day=10,
        metadata={},
    )
    with engine._write_db() as db:
        db.execute(
            "UPDATE resource_nodes SET metadata_json='{' WHERE campaign_id='c' AND id='corrupt-node'"
        )
    SimulationKernel(engine).save_rule(
        "c", "all-stock", "stock", cadence="hour", target="resource_nodes.qty"
    )

    advanced = engine.advance_world("c", 24 * 60, "malformed metadata must fail closed")

    assert advanced["simulation"]["stock"] == 0
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='corrupt-node'"
        ).fetchone()[0] == 0


def test_crop_action_durations_match_canonical_advance_cap_but_growth_may_exceed_it(tmp_path):
    engine = _world(tmp_path)
    with engine._write_db() as db:
        row = db.execute(
            "SELECT metadata_json FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()
        metadata = engine._loads(row["metadata_json"])
        metadata["crop_profile_v1"]["prepare_minutes"] = 43_201
        metadata["crop_profile_v1"]["growth_minutes"] = 5_256_000
        db.execute(
            "UPDATE resource_nodes SET metadata_json=? WHERE campaign_id='c' AND id='field'",
            (engine._dumps(metadata),),
        )

    status = _turn(engine, "status", "duration-status")
    field = next(
        row for row in status["steps"][0]["result"]["extractors"]
        if row["id"] == "hero-a"
    )
    assert field["crop"] == {"phase": "invalid", "ready_to_harvest": False}
    assert field["available_actions"] == ["pause"]
    denied = _turn(engine, "prepare_soil", "duration-too-long", mode="plan")
    # A turn in plan mode always has a planned envelope; the proposed action is
    # rejected during the public reference/quote preflight inside that envelope.
    assert denied["status"] == "planned"
    assert len(denied["action_boundary"]["rejections"]) == 1
    denial_time = denied["action_time"]["plan_entries"][0]
    assert denial_time["mode"] == "policy_denied"
    assert denial_time["planned_minutes"] == 0

    with engine._write_db() as db:
        row = db.execute(
            "SELECT metadata_json FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()
        metadata = engine._loads(row["metadata_json"])
        metadata["crop_profile_v1"]["prepare_minutes"] = 43_200
        db.execute(
            "UPDATE resource_nodes SET metadata_json=? WHERE campaign_id='c' AND id='field'",
            (engine._dumps(metadata),),
        )

    planned = _turn(engine, "prepare_soil", "duration-at-cap", mode="plan")
    assert planned["status"] == "planned", planned
    assert planned["action_time"]["entries"][0]["planned_minutes"] == 43_200


def test_crop_profile_drift_and_event_failure_roll_back_time_inputs_and_cycle(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    assert _turn(engine, "prepare_soil", "prepare")["status"] == "completed"
    before = engine.get_campaign("c")
    original = engine._insert_event

    def fail_crop_event(db, campaign_id, revision, event_type, *args, **kwargs):
        if event_type == "player_crop_lifecycle":
            raise RuntimeError("injected crop event failure")
        return original(db, campaign_id, revision, event_type, *args, **kwargs)

    monkeypatch.setattr(engine, "_insert_event", fail_crop_event)
    failed = _turn(engine, "plant", "plant-fail")
    assert failed["status"] == "failed"
    assert engine.get_campaign("c") == before
    assert _inventory(engine, "seed") == 1
    with engine._db() as db:
        assert db.execute(
            "SELECT phase FROM economy_crop_cycles WHERE campaign_id='c' AND resource_node_id='field'"
        ).fetchone()[0] == "prepared"
        assert db.execute(
            "SELECT COUNT(*) FROM player_farming_executions WHERE campaign_id='c' AND execution_key='plant-fail'"
        ).fetchone()[0] == 0

    monkeypatch.setattr(engine, "_insert_event", original)
    assert _turn(engine, "plant", "plant")["status"] == "completed"
    with engine._write_db() as db:
        node = db.execute(
            "SELECT metadata_json FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()
        metadata = engine._loads(node["metadata_json"])
        metadata["crop_profile_v1"]["growth_minutes"] = 61
        db.execute(
            "UPDATE resource_nodes SET metadata_json=? WHERE campaign_id='c' AND id='field'",
            (engine._dumps(metadata),),
        )
    engine.advance_world("c", 24 * 60, "profile drift")
    assert _inventory(engine, "grain") == 0
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='field'"
        ).fetchone()[0] == 0
