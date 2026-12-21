"""Focused qualification for bounded autonomous production stock targets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import world_engine  # noqa: F401 - preload the repository's private SQLite policy
from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine
from world_engine.item_policies import ItemPolicyKernel
from world_engine.item_strategy import (
    AUTONOMOUS_CRAFTING_CONTRACT,
    ItemStrategyKernel,
)

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
CRAFTING = {
    "contract": AUTONOMOUS_CRAFTING_CONTRACT,
    "work_mode": "producer_clock",
    "required_body_tags": ["humanoid"],
    "required_manipulators": {"hand": 1},
}


def _world(
    path: Path,
    *,
    body_tags: list[str] | None = None,
    manipulators: dict[str, int] | None = None,
    recipe_contract: dict | None = CRAFTING,
    cadence_hours: int = 1,
) -> tuple[WorldEngine, ItemStrategyKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Item strategy", START.isoformat())
    engine.upsert_location("c", "forge", "Forge")
    engine.upsert_npc("c", "smith", "Smith", location="forge", hp=8, max_hp=8, ac=10)
    engine.save_item_def("c", "ore", "Ore", base_price=2, metadata={"mass_kg": 0.1})
    engine.save_item_def("c", "ingot", "Ingot", base_price=5, metadata={"mass_kg": 0.2})
    engine.set_inventory_item("c", "npc", "smith", "ore", 4)
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "npc",
        "smith",
        body_tags=body_tags if body_tags is not None else ["humanoid"],
        slot_capacities={"hands": 2},
        manipulators=manipulators if manipulators is not None else {"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    metadata = (
        {"autonomous_crafting": recipe_contract} if recipe_contract is not None else {}
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','smelt','craft',?,'ingot',1,NULL,10,1,'smithy',?,?)""",
            (engine._dumps({"ore": 2}), engine._dumps(metadata), engine._now()),
        )
    engine.world_systems_dispatch(
        "save_service",
        "c",
        {
            "service_id": "smithy",
            "location_id": "forge",
            "kind": "smithy",
            "name": "Smithy",
            "state": {"active": True},
        },
    )
    EconomyKernel(engine).save_producer(
        "c",
        "smith-smelter",
        "forge",
        "npc",
        "smith",
        "smelt",
        batches_per_day=0,
        state={"process": "furnace"},
    )
    strategy = ItemStrategyKernel(engine)
    strategy.configure_production(
        "c",
        "smith-ingots",
        "smith",
        "smith-smelter",
        target_qty=2,
        reorder_point=0,
        active_batches_per_day=24,
        cadence_hours=cadence_hours,
    )
    return engine, strategy


def _stock(engine: WorldEngine) -> dict[str, float]:
    return {
        str(row["item_id"]): float(row["qty"])
        for row in engine.get_inventory_items("c", "npc", "smith")
    }


def _rate(engine: WorldEngine) -> tuple[float, float]:
    with engine._db() as db:
        row = db.execute(
            """SELECT p.batches_per_day,s.managed_rate
               FROM economy_producers AS p
               JOIN item_strategy_production_policies AS s
                 ON s.campaign_id=p.campaign_id AND s.producer_id=p.id
               WHERE p.campaign_id='c' AND p.id='smith-smelter'"""
        ).fetchone()
    return float(row["batches_per_day"]), float(row["managed_rate"])


def _strategy_step(
    engine: WorldEngine, strategy: ItemStrategyKernel, when: datetime
) -> dict[str, int]:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return strategy.step_db(db, "c", revision, when)


def _production_step(engine: WorldEngine, when: datetime) -> int:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return EconomyKernel(engine)._producer_step_db(db, "c", revision, when, None)


def test_configuration_and_plan_are_inert_bounded_and_costed(tmp_path: Path) -> None:
    engine, strategy = _world(tmp_path / "plan.sqlite3")
    economy = EconomyKernel(engine)
    engine.set_inventory_item("c", "location", "forge", "ore", 10)
    economy.save_market("c", "ore-market", "forge", "Ore market")
    economy.set_market_item("c", "ore-market", "ore", target_stock=10)
    before = _stock(engine)

    with engine._db() as db:
        plan = strategy.plan_db(db, "c", "smith-ingots", START + timedelta(hours=1))

    assert _stock(engine) == before == {"ore": 4.0}
    assert _rate(engine) == (0.0, 0.0)
    assert plan["decision"] == "start_production"
    assert plan["executable"] is True
    assert plan["owner_call"] == {
        "kernel": "EconomyKernel",
        "method": "set_producer_rate_db",
        "producer_id": "smith-smelter",
        "expected_rate": 0.0,
        "new_rate": 24.0,
        "effective_world_time": (START + timedelta(hours=1)).isoformat(),
    }
    assert plan["input_costs"][0]["item_id"] == "ore"
    assert plan["input_costs"][0]["quote"]["market_id"] == "ore-market"
    assert plan["input_opportunity_cost"] is not None
    assert plan["existing_owner_refs"]["storage"] == {
        "available": False,
        "reason": "no_canonical_timed_storage_transfer_owner",
    }


def test_rate_controller_uses_economy_clock_conserves_inputs_and_idles_at_target(
    tmp_path: Path,
) -> None:
    path = tmp_path / "production.sqlite3"
    engine, strategy = _world(path)
    one = START + timedelta(hours=1)

    first = _strategy_step(engine, strategy, one)
    assert first["production_started"] == 1
    assert _rate(engine) == (24.0, 24.0)
    assert _production_step(engine, one) == 0
    assert _stock(engine) == {"ore": 4.0}
    replay = strategy.configure_production(
        "c",
        "smith-ingots",
        "smith",
        "smith-smelter",
        target_qty=2,
        reorder_point=0,
        active_batches_per_day=24,
    )
    assert replay["changed"] is False
    assert replay["idempotent_replay"] is True
    assert _rate(engine) == (24.0, 24.0)

    # Reopen between boundaries: the persisted managed rate remains the CAS
    # authority and the same owner production clock completes the second batch.
    reopened = WorldEngine(path)
    reopened_strategy = ItemStrategyKernel(reopened)
    two = START + timedelta(hours=2)
    second = _strategy_step(reopened, reopened_strategy, two)
    assert second["production_continued"] == 1
    assert _production_step(reopened, two) == 0
    assert _stock(reopened) == {"ingot": 1.0, "ore": 2.0}

    three = START + timedelta(hours=3)
    third = _strategy_step(reopened, reopened_strategy, three)
    assert third["production_idled"] == 1
    assert _rate(reopened) == (0.0, 0.0)
    assert _production_step(reopened, three) == 0
    assert _stock(reopened) == {"ingot": 2.0, "ore": 0.0}


def test_actor_commitment_and_station_loss_prevent_or_stop_production(
    tmp_path: Path,
) -> None:
    engine, strategy = _world(tmp_path / "availability.sqlite3")
    one = START + timedelta(hours=1)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO sim_agent_state(
                   campaign_id,npc_id,last_action,last_score,last_decision_time,
                   committed_until,updated_at)
               VALUES('c','smith','work',1,?,?,?)""",
            (
                START.isoformat(),
                (START + timedelta(hours=2)).isoformat(),
                engine._now(),
            ),
        )
    busy = _strategy_step(engine, strategy, one)
    assert busy["blocked"] == 1
    assert busy["production_started"] == 0
    assert _rate(engine) == (0.0, 0.0)

    two = START + timedelta(hours=2)
    assert _strategy_step(engine, strategy, two)["production_started"] == 1
    assert _production_step(engine, two) == 0
    # The old rate earns exactly the interval ending at the next strategy
    # boundary; station loss then idles the future interval.
    with engine._write_db() as db:
        db.execute(
            """UPDATE town_services SET state_json=?
               WHERE campaign_id='c' AND id='smithy'""",
            (engine._dumps({"active": False}),),
        )
    three = START + timedelta(hours=3)
    stopped = _strategy_step(engine, strategy, three)
    assert stopped["production_idled"] == 1
    assert stopped["blocked"] == 1
    assert _rate(engine) == (0.0, 0.0)
    assert _production_step(engine, three) == 0
    assert _stock(engine) == {"ingot": 1.0, "ore": 2.0}


@pytest.mark.parametrize(
    ("body_tags", "manipulators", "recipe_contract", "message"),
    [
        (["quadruped"], {"mouth": 1}, CRAFTING, "body profile"),
        (["humanoid"], {"mouth": 1}, CRAFTING, "manipulators"),
        (["humanoid"], {"hand": 2}, None, "explicit autonomous_crafting"),
    ],
)
def test_configuration_fails_closed_for_incompatible_or_implicit_recipes(
    tmp_path: Path,
    body_tags: list[str],
    manipulators: dict[str, int],
    recipe_contract: dict | None,
    message: str,
) -> None:
    # Build the records manually up to the producer because the helper performs
    # configuration as its final step.
    path = tmp_path / f"invalid-{message.replace(' ', '-')}.sqlite3"
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Invalid strategy", START.isoformat())
    engine.upsert_location("c", "forge", "Forge")
    engine.upsert_npc("c", "smith", "Smith", location="forge", hp=8, max_hp=8)
    engine.save_item_def("c", "ore", "Ore")
    engine.save_item_def("c", "ingot", "Ingot")
    ItemPolicyKernel(engine).configure_actor_profile(
        "c",
        "npc",
        "smith",
        body_tags=body_tags,
        slot_capacities={},
        manipulators=manipulators,
        diet={"accepted_item_tags": ["food"]},
    )
    metadata = (
        {"autonomous_crafting": recipe_contract} if recipe_contract is not None else {}
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','smelt','craft','{"ore":1}','ingot',1,NULL,10,1,NULL,?,?)""",
            (engine._dumps(metadata), engine._now()),
        )
    EconomyKernel(engine).save_producer(
        "c", "p", "forge", "npc", "smith", "smelt", batches_per_day=0
    )

    with pytest.raises(ValueError, match=message):
        ItemStrategyKernel(engine).configure_production(
            "c",
            "policy",
            "smith",
            "p",
            target_qty=2,
            reorder_point=0,
            active_batches_per_day=24,
        )
    with engine._db() as db:
        table = db.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type='table' AND name='item_strategy_production_policies'"""
        ).fetchone()
        assert (
            table is None
            or db.execute(
                "SELECT COUNT(*) FROM item_strategy_production_policies"
            ).fetchone()[0]
            == 0
        )


def test_external_rate_change_is_never_overwritten_or_zeroed(tmp_path: Path) -> None:
    engine, strategy = _world(tmp_path / "cas.sqlite3")
    one = START + timedelta(hours=1)
    _strategy_step(engine, strategy, one)
    with engine._write_db() as db:
        db.execute(
            """UPDATE economy_producers SET batches_per_day=12
               WHERE campaign_id='c' AND id='smith-smelter'"""
        )
    with engine._db() as db:
        plan = strategy.plan_db(db, "c", "smith-ingots", one + timedelta(hours=1))
    assert plan["decision"] == "conflicting_rate_controller"
    assert plan["executable"] is False

    conflict_step = _strategy_step(engine, strategy, one + timedelta(hours=1))
    assert conflict_step["blocked"] == 1
    assert _rate(engine) == (12.0, 24.0)

    with pytest.raises(ValueError, match="conflicting producer rate controller"):
        strategy.disable("c", "smith-ingots")
    with engine._db() as db:
        producer = db.execute(
            """SELECT batches_per_day FROM economy_producers
               WHERE campaign_id='c' AND id='smith-smelter'"""
        ).fetchone()
        policy = db.execute(
            """SELECT enabled,managed_rate FROM item_strategy_production_policies
               WHERE campaign_id='c' AND policy_id='smith-ingots'"""
        ).fetchone()
    assert float(producer["batches_per_day"]) == 12.0
    assert (bool(policy["enabled"]), float(policy["managed_rate"])) == (True, 24.0)


def test_disable_settles_old_rate_once_before_releasing_control(tmp_path: Path) -> None:
    engine, strategy = _world(tmp_path / "disable.sqlite3")
    one = START + timedelta(hours=1)
    two = START + timedelta(hours=2)
    assert _strategy_step(engine, strategy, one)["production_started"] == 1
    with engine._write_db() as db:
        db.execute(
            "UPDATE campaigns SET world_time=? WHERE id='c'", (two.isoformat(),)
        )

    receipt = strategy.disable("c", "smith-ingots")

    assert receipt["production_batches_settled"] == 1
    assert _rate(engine) == (0.0, 0.0)
    assert _stock(engine) == {"ingot": 1.0, "ore": 2.0}
    assert _production_step(engine, two) == 0


def test_rate_seam_validates_before_settling_elapsed_production(tmp_path: Path) -> None:
    engine, strategy = _world(tmp_path / "invalid-rate.sqlite3")
    one = START + timedelta(hours=1)
    two = START + timedelta(hours=2)
    assert _strategy_step(engine, strategy, one)["production_started"] == 1

    with engine._write_db() as db:
        with pytest.raises(ValueError, match="new producer rate"):
            EconomyKernel(engine).set_producer_rate_db(
                db,
                "c",
                "smith-smelter",
                expected_location_id="forge",
                expected_owner_kind="npc",
                expected_owner_id="smith",
                expected_rate=24,
                new_rate=-1,
                revision=99,
                effective_world_time=two,
            )
        producer = db.execute(
            """SELECT last_processed_world_time FROM economy_producers
               WHERE campaign_id='c' AND id='smith-smelter'"""
        ).fetchone()
        assert datetime.fromisoformat(producer["last_processed_world_time"]) == one

    assert _stock(engine) == {"ore": 4.0}
    assert _production_step(engine, two) == 1
    assert _stock(engine) == {"ingot": 1.0, "ore": 2.0}


def test_rate_change_settles_only_the_managed_producer(tmp_path: Path) -> None:
    engine, strategy = _world(tmp_path / "targeted-rate.sqlite3")
    engine.upsert_npc(
        "c", "baker", "Baker", location="forge", hp=8, max_hp=8, ac=10
    )
    engine.save_item_def("c", "grain", "Grain")
    engine.save_item_def("c", "bread", "Bread")
    engine.set_inventory_item("c", "npc", "baker", "grain", 2)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','bake','craft','{"grain":2}','bread',1,
                      NULL,10,1,NULL,'{}',?)""",
            (engine._now(),),
        )
    EconomyKernel(engine).save_producer(
        "c", "baker-oven", "forge", "npc", "baker", "bake", batches_per_day=24
    )

    one = START + timedelta(hours=1)
    assert _strategy_step(engine, strategy, one)["production_started"] == 1

    with engine._db() as db:
        unrelated = db.execute(
            """SELECT last_processed_world_time,work_credit
               FROM economy_producers
               WHERE campaign_id='c' AND id='baker-oven'"""
        ).fetchone()
    assert datetime.fromisoformat(unrelated["last_processed_world_time"]) == START
    assert float(unrelated["work_credit"]) == 0.0
    assert {
        str(row["item_id"]): float(row["qty"])
        for row in engine.get_inventory_items("c", "npc", "baker")
    } == {"grain": 2.0}

    assert _production_step(engine, one) == 1
    assert {
        str(row["item_id"]): float(row["qty"])
        for row in engine.get_inventory_items("c", "npc", "baker")
    } == {"bread": 1.0, "grain": 0.0}


def test_boundaries_use_absolute_grids_and_overdue_work_remains_due(
    tmp_path: Path,
) -> None:
    engine, strategy = _world(tmp_path / "boundaries.sqlite3", cadence_hours=2)
    with engine._db() as db:
        assert strategy.next_boundary_db(
            db, "c", START, START + timedelta(hours=2)
        ) == START + timedelta(hours=2)
    late = START + timedelta(hours=5, minutes=17)
    result = _strategy_step(engine, strategy, late)
    assert result["policies_processed"] == 1
    with engine._db() as db:
        row = db.execute(
            """SELECT next_due_world_time,last_processed_world_time
               FROM item_strategy_production_policies
               WHERE campaign_id='c' AND policy_id='smith-ingots'"""
        ).fetchone()
    assert datetime.fromisoformat(row["next_due_world_time"]) == START + timedelta(
        hours=6
    )
    assert datetime.fromisoformat(row["last_processed_world_time"]) == late


def test_schema_stage_30_installs_additively_and_campaign_cascade_is_valid(
    tmp_path: Path,
) -> None:
    path = tmp_path / "schema.sqlite3"
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Schema", START.isoformat())
    with engine._write_db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 31
        assert db.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type='table' AND name='item_strategy_production_policies'"""
        ).fetchone()
        feature = db.execute(
            """SELECT feature_version,details_json FROM we42_schema_features
               WHERE feature_id='autonomous_item_strategy'"""
        ).fetchone()
        assert feature["feature_version"] == "WE-ITEM-STRATEGY-1.0"
        assert engine._loads(feature["details_json"])["schema_stage"] == 30
        db.execute("DROP TABLE item_strategy_production_policies")
        db.execute(
            "DELETE FROM we42_schema_features WHERE feature_id='autonomous_item_strategy'"
        )
        db.execute("PRAGMA user_version=29")

    reopened = WorldEngine(path)
    with reopened._db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 31
        assert db.execute(
            """SELECT COUNT(*) FROM item_strategy_production_policies"""
        ).fetchone()[0] == 0

    cascade, _strategy = _world(tmp_path / "cascade.sqlite3")
    with cascade._write_db() as db:
        db.execute("DELETE FROM campaigns WHERE id='c'")
        assert db.execute(
            "SELECT COUNT(*) FROM item_strategy_production_policies"
        ).fetchone()[0] == 0


def test_world_scheduler_starts_without_retroactive_output_then_reopens(
    tmp_path: Path,
) -> None:
    path = tmp_path / "scheduler.sqlite3"
    engine, _strategy = _world(path)

    first = engine.advance_world("c", 60, "first strategy boundary")
    assert first["simulation"]["item_strategy_production_started"] == 1
    assert first["simulation"]["economy_production"] == 0
    assert _stock(engine) == {"ore": 4.0}
    assert _rate(engine) == (24.0, 24.0)

    reopened = WorldEngine(path)
    second = reopened.advance_world("c", 60, "persisted managed rate")
    assert second["simulation"]["economy_production"] == 1
    assert second["simulation"]["item_strategy_production_continued"] == 1
    assert _stock(reopened) == {"ingot": 1.0, "ore": 2.0}


def test_world_scheduler_item_strategy_is_whole_chunk_replay_equivalent(
    tmp_path: Path,
) -> None:
    whole, _ = _world(tmp_path / "whole.sqlite3")
    chunked, _ = _world(tmp_path / "chunked.sqlite3")

    whole_result = whole.advance_world("c", 180, "whole")
    chunk_tallies = [
        chunked.advance_world("c", 30, f"chunk-{index}")["simulation"]
        for index in range(6)
    ]

    def persisted_state(engine: WorldEngine) -> tuple:
        with engine._db() as db:
            producer = db.execute(
                """SELECT batches_per_day,work_credit,last_processed_world_time
                   FROM economy_producers
                   WHERE campaign_id='c' AND id='smith-smelter'"""
            ).fetchone()
            policy = db.execute(
                """SELECT next_due_world_time,last_processed_world_time,
                          managed_rate,last_decision,attempt_count
                   FROM item_strategy_production_policies
                   WHERE campaign_id='c' AND policy_id='smith-ingots'"""
            ).fetchone()
        return (
            _stock(engine),
            tuple(producer),
            tuple(policy),
        )

    assert persisted_state(whole) == persisted_state(chunked)
    assert _stock(whole) == {"ingot": 2.0, "ore": 0.0}
    assert _rate(whole) == (0.0, 0.0)
    for key in (
        "item_strategy_boundaries",
        "item_strategy_policies_processed",
        "item_strategy_rates_changed",
        "item_strategy_production_started",
        "item_strategy_production_idled",
        "item_strategy_production_continued",
        "economy_production",
    ):
        assert whole_result["simulation"][key] == sum(
            int(tally[key]) for tally in chunk_tallies
        )


def test_scheduler_defers_policy_overflow_to_a_bounded_future_boundary(
    tmp_path: Path,
) -> None:
    engine, strategy = _world(tmp_path / "bounded.sqlite3")
    economy = EconomyKernel(engine)
    for index in range(1, 65):
        producer_id = f"smelter-{index:02d}"
        policy_id = f"ingots-{index:02d}"
        economy.save_producer(
            "c", producer_id, "forge", "npc", "smith", "smelt", batches_per_day=0
        )
        strategy.configure_production(
            "c",
            policy_id,
            "smith",
            producer_id,
            target_qty=2,
            reorder_point=0,
            active_batches_per_day=1,
        )

    result = engine.advance_world("c", 60, "bounded strategy boundary")

    assert result["simulation"]["item_strategy_boundaries"] == 1
    assert result["simulation"]["item_strategy_policies_processed"] == 64
    assert result["simulation"]["item_strategy_deferred"] == 1
    assert result["simulation"]["economy_production"] == 0
    with engine._db() as db:
        next_due = db.execute(
            """SELECT MIN(next_due_world_time) FROM item_strategy_production_policies
               WHERE campaign_id='c' AND enabled=1"""
        ).fetchone()[0]
    assert datetime.fromisoformat(next_due) == START + timedelta(hours=2)


def test_unattended_station_interval_settles_once_then_dead_actor_stops_future_work(
    tmp_path: Path,
) -> None:
    engine, _strategy = _world(tmp_path / "death-boundary.sqlite3")
    engine.advance_world("c", 60, "start unattended station process")
    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET status='dead',hp=0 WHERE campaign_id='c' AND id='smith'"
        )

    stopped = engine.advance_world("c", 60, "actor unavailable at boundary")
    assert stopped["simulation"]["economy_production"] == 1
    assert stopped["simulation"]["item_strategy_production_idled"] == 1
    assert stopped["simulation"]["item_strategy_blocked"] == 1
    assert _stock(engine) == {"ingot": 1.0, "ore": 2.0}
    assert _rate(engine) == (0.0, 0.0)

    later = engine.advance_world("c", 60, "no post-stop production")
    assert later["simulation"]["economy_production"] == 0
    assert _stock(engine) == {"ingot": 1.0, "ore": 2.0}
