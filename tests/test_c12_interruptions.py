"""Public interruption receipts preserve ownership, reservations and replay."""

from test_emergent_public_institutions import _balance, engine as teaching_fixture
from test_player_equipment_lifecycle import _quantity, _turn, _world
from world_engine import WorldEngine
from world_engine.equipment import EquipmentKernel


EQUIPMENT = "equipment.interact"
INSTITUTIONS = "institutions.interact"
teaching_engine = teaching_fixture


def _completed(engine, key, capability, params):
    packet = _turn(engine, capability, params, key)
    assert packet["status"] == "completed" and packet["public_boundary_enforced"], packet
    step, = packet["steps"]
    assert step["status"] == "completed"
    return packet, step


def _job_state(engine, job_id):
    with engine._db() as db:
        status, remaining = db.execute(
            "SELECT status,remaining_minutes FROM equipment_maintenance_jobs WHERE campaign_id='c' AND job_id=?",
            (job_id,),
        ).fetchone()
        materials = db.execute(
            "SELECT item_id,quantity FROM equipment_material_reservations WHERE campaign_id='c' AND job_id=?",
            (job_id,),
        ).fetchall()
    return status, remaining, [tuple(row) for row in materials]


def test_public_maintenance_resume_then_cancel_preserves_material_accounting(tmp_path):
    engine = _world(tmp_path)
    for item in ("device", "repair-kit", "energy-cell"):
        engine.set_inventory_item("c", "character", "hero", item, 1)
    _, equip = _completed(engine, "equip", EQUIPMENT, {"action": "equip", "item_id": "device"})
    unit = equip["result"]["unit_id"]
    _completed(engine, "use", EQUIPMENT, {"action": "use", "item_id": "device", "unit_id": unit,
                                          "use_action": "activate"})
    _completed(engine, "unequip", EQUIPMENT, {"action": "unequip", "unit_id": unit})

    _, start = _completed(engine, "repair", EQUIPMENT, {"action": "repair", "unit_id": unit, "service_id": "smithy"})
    job = start["result"]["job_id"]
    assert _job_state(engine, job) == ("active", 5, [("repair-kit", 1)])
    # Remove the service operator before the real scheduler reaches settlement.
    engine.upsert_npc("c", "smith", "Smith", location="remote", hp=10, max_hp=10)
    _completed(engine, "wait-away", "world.advance", {"minutes": 5})
    status, remaining, reserved = _job_state(engine, job)
    assert status == "interrupted" and 0 < remaining < 5 and reserved == [("repair-kit", 1)]
    assert _quantity(engine, "repair-kit") == 1

    resume = {"action": "resume_maintenance", "job_id": job}
    assert _turn(engine, EQUIPMENT, resume, "resume-unavailable")["status"] == "failed"
    assert _job_state(engine, job) == (status, remaining, reserved)
    engine.upsert_npc("c", "smith", "Smith", location="town", hp=10, max_hp=10)
    _, resumed = _completed(engine, "resume", EQUIPMENT, resume)
    assert resumed["action_time"]["applied_minutes"] == 0
    assert resumed["result"]["status"] == "active" and resumed["result"]["remaining_minutes"] == remaining
    assert _job_state(engine, job) == ("active", remaining, reserved)
    _completed(engine, "finish-repair", "world.advance", {"minutes": remaining})
    assert _job_state(engine, job) == ("completed", 0, []) and _quantity(engine, "repair-kit") == 0

    _, recharge = _completed(engine, "recharge", EQUIPMENT, {"action": "recharge", "unit_id": unit,
                                                             "service_id": "smithy"})
    recharge_job = recharge["result"]["job_id"]
    cancel = {"action": "cancel_maintenance", "job_id": recharge_job}
    _, cancelled = _completed(engine, "cancel", EQUIPMENT, cancel)
    assert cancelled["action_time"]["applied_minutes"] == 0 and cancelled["result"]["status"] == "cancelled"
    assert _job_state(engine, recharge_job) == ("cancelled", 5, [])
    _completed(engine, "wait-cancelled", "world.advance", {"minutes": 5})
    engine = WorldEngine(engine.db_path)
    replay, recorded = _completed(engine, "cancel", EQUIPMENT, cancel)
    assert replay["idempotent_replay"] and recorded == cancelled
    assert _quantity(engine, "energy-cell") == 1
    device, = EquipmentKernel(engine).snapshot("c", "character", "hero")["units"]
    assert (device["durability_remaining"], device["charges_remaining"], device["maintenance_locked"]) == (2, 1, False)


def test_public_teaching_cancel_refunds_once_and_prevents_late_settlement(teaching_engine):
    engine = teaching_engine
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    _, started = _completed(engine, "start-lesson", INSTITUTIONS, {"action": "start_teaching", "offering_id": "rope_course"})
    enrollment = started["result"]["enrollment"]["id"]
    assert _balance(engine, "hero") == 30 and _balance(engine, "teacher", "npc") == 100
    cancel = {"action": "cancel_teaching", "enrollment_id": enrollment}
    _, cancelled = _completed(engine, "cancel-lesson", INSTITUTIONS, cancel)
    assert cancelled["result"]["enrollment"]["status"] == "cancelled"
    assert cancelled["action_time"]["applied_minutes"] == 0 and _balance(engine, "hero") == 40

    _completed(engine, "past-class-end", "world.advance", {"minutes": 180})
    engine = WorldEngine(engine.db_path)
    replay, recorded = _completed(engine, "cancel-lesson", INSTITUTIONS, cancel)
    assert replay["idempotent_replay"] and recorded == cancelled
    assert _balance(engine, "hero") == 40 and _balance(engine, "teacher", "npc") == 100
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM rule_actor_objects WHERE campaign_id='c' AND actor_id='hero' AND object_id='rope_craft'"
        ).fetchone() is None
