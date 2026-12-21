"""Deferred focused coverage for trusted recurring NPC maintenance policies.

This file is intentionally authored without execution during the expansion
wave. The release gate runs it after all scheduler integrations are frozen.
"""

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.equipment import EquipmentKernel
from world_engine.equipment_maintenance import EquipmentMaintenanceKernel
from world_engine.item_maintenance_policies import ItemMaintenancePolicyKernel
from world_engine.item_policies import ItemPolicyKernel

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
HUMANOID = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"hands": 2},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["food"]},
}


def _world(tmp_path, *, second_npc=False):
    engine = WorldEngine(tmp_path / "maintenance-policies.sqlite3")
    engine.ensure_campaign("c", "Maintenance policies", START.isoformat())
    engine.upsert_location("c", "forge", "Forge")
    engine.upsert_npc(
        "c", "worker", "Worker", location="forge", hp=8, max_hp=8, ac=10
    )
    engine.upsert_npc(
        "c", "smith", "Smith", location="forge", hp=8, max_hp=8, ac=10
    )
    profiles = ItemPolicyKernel(engine)
    profiles.configure_actor_profile("c", "npc", "worker", **HUMANOID)
    if second_npc:
        engine.upsert_npc(
            "c", "worker2", "Worker Two", location="forge", hp=8, max_hp=8, ac=10
        )
        profiles.configure_actor_profile("c", "npc", "worker2", **HUMANOID)
    engine.save_item_def("c", "tool", "Tool", tags=["tool"])
    engine.save_item_def("c", "repair-kit", "Repair kit", tags=["material"])
    equipment = EquipmentKernel(engine)
    profile = equipment.define_item_profile(
        "c",
        "tool",
        required_body_tags=["humanoid"],
        durability_max=10,
        maintenance_actions={
            "repair": {
                "duration_minutes": 180,
                "restore_amount": 5,
                "material_costs": {"repair-kit": 1},
                "rule_resource_costs": {},
                "service_kind": "smithy",
            }
        },
    )
    actors = ["worker", "worker2"] if second_npc else ["worker"]
    for actor_id in actors:
        engine.set_inventory_item("c", "npc", actor_id, "tool", 1)
        engine.set_inventory_item("c", "npc", actor_id, "repair-kit", 1)
    with engine._write_db() as db:
        for actor_id in actors:
            unit, created = equipment._bind_unit_db(
                db,
                "c",
                "npc",
                actor_id,
                "tool",
                f"fixture:{actor_id}",
                profile,
                None,
            )
            assert created is True
            db.execute(
                """UPDATE equipment_units SET durability_remaining=2
                   WHERE campaign_id='c' AND unit_id=?""",
                (unit["unit_id"],),
            )
    engine.world_systems_dispatch(
        "save_service",
        "c",
        {
            "service_id": "smithy",
            "location_id": "forge",
            "kind": "smithy",
            "name": "Smithy",
            "operator_id": "smith",
            "state": {"active": True, "maintenance_capacity": 4},
        },
    )
    return engine, ItemMaintenancePolicyKernel(engine)


def _configure(policy, policy_id="worker-maintenance", npc_id="worker"):
    return policy.configure(
        "c",
        policy_id,
        npc_id,
        candidates=[
            {"item_id": "tool", "action": "repair", "trigger_below": 5}
        ],
        cadence_hours=1,
    )


def _step(engine, policy, when, *, limit=64):
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return policy.step_db(db, "c", revision, when, limit=limit)


def test_policy_starts_one_canonical_reserved_job_and_waits_while_open(tmp_path):
    engine, policy = _world(tmp_path)
    configured = _configure(policy)
    due = datetime.fromisoformat(configured["next_due_world_time"])

    first = _step(engine, policy, due)
    assert first == {
        "policies_processed": 1,
        "jobs_started": 1,
        "jobs_waiting": 0,
        "no_eligible_unit": 0,
        "blocked": 0,
        "deferred": 0,
    }
    with engine._db() as db:
        job = db.execute(
            "SELECT * FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()
        reservation = db.execute(
            "SELECT * FROM equipment_material_reservations WHERE campaign_id='c'"
        ).fetchone()
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        ).fetchone()
    assert (job["actor_kind"], job["actor_id"], job["status"]) == (
        "npc",
        "worker",
        "active",
    )
    assert reservation["job_id"] == job["job_id"]
    assert float(stock["qty"]) == 1.0  # reserved now; consumed only on completion

    waiting = _step(engine, policy, due + timedelta(hours=1))
    assert waiting["jobs_started"] == 0
    assert waiting["jobs_waiting"] == 1
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()[0] == 1


def test_combatant_is_deferred_without_starting_or_unequipping(tmp_path):
    engine, policy = _world(tmp_path)
    configured = _configure(policy)
    due = datetime.fromisoformat(configured["next_due_world_time"])
    engine.start_combat(
        "c",
        "fight",
        "forge",
        [{"kind": "npc", "id": "worker"}, {"kind": "npc", "id": "smith"}],
    )

    result = _step(engine, policy, due)
    assert result["blocked"] == 1
    assert result["jobs_started"] == 0
    with engine._db() as db:
        stored = db.execute(
            """SELECT last_decision,next_due_world_time FROM item_maintenance_policies
               WHERE campaign_id='c' AND policy_id='worker-maintenance'"""
        ).fetchone()
        unit = db.execute(
            "SELECT equipped FROM equipment_units WHERE campaign_id='c'"
        ).fetchone()
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert stored["last_decision"] == "actor_unavailable"
    assert datetime.fromisoformat(stored["next_due_world_time"]) == due + timedelta(
        hours=1
    )
    assert unit["equipped"] == 0


def test_expected_blocker_rolls_back_target_savepoint_and_records_private_receipt(
    tmp_path,
):
    engine, policy = _world(tmp_path)
    configured = _configure(policy)
    due = datetime.fromisoformat(configured["next_due_world_time"])

    def reject_after_mutation(db, *args, **kwargs):
        db.execute(
            """UPDATE inventories SET qty=0 WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        )
        raise ActionContractError(
            "EQUIPMENT_MAINTENANCE_NOT_AVAILABLE",
            stage="feasibility",
            field="service_id",
        )

    policy.maintenance.start_db = reject_after_mutation
    result = _step(engine, policy, due)
    assert (result["jobs_started"], result["blocked"]) == (0, 1)
    with engine._db() as db:
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        ).fetchone()
        stored = db.execute(
            """SELECT last_decision,last_receipt_json
               FROM item_maintenance_policies
               WHERE campaign_id='c' AND policy_id='worker-maintenance'"""
        ).fetchone()
    assert float(stock["qty"]) == 1.0
    assert stored["last_decision"] == "service_or_capacity_unavailable"
    assert engine._loads(stored["last_receipt_json"])["decision"] == (
        "service_or_capacity_unavailable"
    )


def test_boundary_is_strict_future_and_overflow_defers_one_hour_fairly(tmp_path):
    engine, policy = _world(tmp_path, second_npc=True)
    first = _configure(policy)
    second = _configure(policy, "worker2-maintenance", "worker2")
    due = datetime.fromisoformat(first["next_due_world_time"])
    assert second["next_due_world_time"] == first["next_due_world_time"]

    with engine._db() as db:
        assert policy.next_boundary_db(db, "c", START, due) == due
    result = _step(engine, policy, due, limit=1)
    assert result["policies_processed"] == 1
    assert result["deferred"] == 1
    with engine._db() as db:
        next_boundary = policy.next_boundary_db(db, "c", due, due + timedelta(hours=1))
        rows = db.execute(
            """SELECT policy_id,next_due_world_time,last_processed_world_time
               FROM item_maintenance_policies WHERE campaign_id='c'
               ORDER BY policy_id"""
        ).fetchall()
    assert next_boundary == due + timedelta(hours=1)
    assert [row["next_due_world_time"] for row in rows] == [
        (due + timedelta(hours=1)).isoformat(),
        (due + timedelta(hours=1)).isoformat(),
    ]
    assert sum(row["last_processed_world_time"] is None for row in rows) == 1


def test_maintenance_replay_reserves_stock_and_settles_once_on_exact_due_boundary(
    tmp_path,
):
    """A replay cannot double-reserve or double-spend the completion materials."""

    engine, _policy = _world(tmp_path)
    equipment = EquipmentKernel(engine)
    maintenance = EquipmentMaintenanceKernel(engine)
    with engine._db() as db:
        unit_id = db.execute(
            "SELECT unit_id FROM equipment_units WHERE campaign_id='c'"
        ).fetchone()[0]

    started = maintenance.start(
        "c",
        "repair-once",
        "npc",
        "worker",
        unit_id,
        "repair",
        "smithy",
        autonomous=True,
    )
    replay = maintenance.start(
        "c",
        "repair-once",
        "npc",
        "worker",
        unit_id,
        "repair",
        "smithy",
        autonomous=True,
    )
    assert replay["idempotent_replay"] is True
    assert replay["job_id"] == started["job_id"]

    with engine._db() as db:
        assert equipment.physical_item_balance_db(
            db, "c", "npc", "worker", "repair-kit"
        ) == {
            "quantity": 1.0,
            "bound_units": 0,
            "reserved_quantity": 1.0,
            "available": 0.0,
        }
        assert db.execute(
            "SELECT COUNT(*) FROM equipment_material_reservations WHERE campaign_id='c'"
        ).fetchone()[0] == 1
        assert db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='equipment_maintenance_started'"""
        ).fetchone()[0] == 1
    active = equipment.snapshot("c", "npc", "worker")
    assert active["units"][0]["maintenance_locked"] is True
    assert active["maintenance"]["jobs"][0]["job_id"] == started["job_id"]
    with pytest.raises(ValueError, match="bound"):
        engine.set_inventory_item("c", "npc", "worker", "repair-kit", 0)

    # The due instant is inclusive, including when it is the terminal advance
    # boundary. The scheduler consumes the reservation exactly once there.
    engine.advance_world("c", 180, "settle exact maintenance due time")
    with engine._db() as db:
        job = db.execute(
            """SELECT status,remaining_minutes,due_world_time FROM equipment_maintenance_jobs
               WHERE campaign_id='c' AND job_id=?""",
            (started["job_id"],),
        ).fetchone()
        unit = db.execute(
            """SELECT durability_remaining FROM equipment_units
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        ).fetchone()
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        ).fetchone()
        reservations = db.execute(
            "SELECT COUNT(*) FROM equipment_material_reservations WHERE campaign_id='c'"
        ).fetchone()[0]
        completed = db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='equipment_maintenance_completed'"""
        ).fetchone()[0]
    assert (job["status"], job["remaining_minutes"], job["due_world_time"]) == (
        "completed",
        0,
        None,
    )
    assert int(unit["durability_remaining"]) == 7
    assert float(stock["qty"]) == 0.0
    assert reservations == 0
    assert completed == 1
    assert equipment.snapshot("c", "npc", "worker")["units"][0][
        "maintenance_locked"
    ] is False

    engine.advance_world("c", 60, "prove settled job does not drain twice")
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM events WHERE campaign_id='c'
               AND event_type='equipment_maintenance_completed'"""
        ).fetchone()[0] == 1


def test_maintenance_completion_is_preserved_across_advance_chunks(tmp_path):
    """A due job remains reserved between chunks and settles at the later boundary."""

    engine, _policy = _world(tmp_path)
    maintenance = EquipmentMaintenanceKernel(engine)
    with engine._db() as db:
        unit_id = db.execute(
            "SELECT unit_id FROM equipment_units WHERE campaign_id='c'"
        ).fetchone()[0]
    maintenance.start(
        "c",
        "repair-chunked",
        "npc",
        "worker",
        unit_id,
        "repair",
        "smithy",
        autonomous=True,
    )

    engine.advance_world("c", 90, "first maintenance chunk")
    with engine._db() as db:
        active = db.execute(
            """SELECT status FROM equipment_maintenance_jobs
               WHERE campaign_id='c'"""
        ).fetchone()
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        ).fetchone()
    assert active["status"] == "active"
    assert float(stock["qty"]) == 1.0

    engine.advance_world("c", 90, "second maintenance chunk reaches due time")
    with engine._db() as db:
        job = db.execute(
            "SELECT status FROM equipment_maintenance_jobs WHERE campaign_id='c'"
        ).fetchone()
        unit = db.execute(
            """SELECT durability_remaining FROM equipment_units
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        ).fetchone()
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='worker' AND item_id='repair-kit'"""
        ).fetchone()
    assert job["status"] == "completed"
    assert int(unit["durability_remaining"]) == 7
    assert float(stock["qty"]) == 0.0
