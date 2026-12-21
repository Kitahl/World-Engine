"""Independent root checks for the employment/MOP authority boundary."""

import json

import pytest

from world_engine import WorldEngine
from world_engine.mechanisms import MechanismKernel
from world_engine.npc_life import NpcLifeKernel


@pytest.fixture
def world(tmp_path):
    engine = WorldEngine(tmp_path / "employment-contract.sqlite3")
    engine.ensure_campaign("c", "Contract", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "work", "Work")
    engine.upsert_npc("c", "worker", "Worker", location="home")
    engine.upsert_character("c", "worker", "Player with same textual ID", location="home")
    return engine


def employment_operator(op="employment.reserve", kind="npc"):
    return {
        "id": "test_employment",
        "bindings": {"actor": {"kind": kind}, "job": {"kind": "job"}},
        "effects": [{"op": op, "binding": "actor", "job_id": "$job.id"}],
    }


@pytest.mark.parametrize("field,value", [("binding", False), ("binding", []), ("job_id", 3), ("job_id", {}), ("job_id", " ")])
def test_employment_effect_fields_are_typed(field, value):
    document = employment_operator()
    document["effects"][0][field] = value
    with pytest.raises(ValueError):
        MechanismKernel.validate_operator_document(document)


def test_employment_effect_cannot_supply_money_or_elapsed_time():
    for field in ("wage_amount", "employer_id", "minutes", "owner_kind", "npc_id"):
        document = employment_operator()
        document["effects"][0][field] = "forged"
        with pytest.raises(ValueError, match="unsupported fields"):
            MechanismKernel.validate_operator_document(document)


def test_same_text_character_is_not_an_employment_npc(world):
    life = NpcLifeKernel(world)
    life.create_job("c", "job", "labor", "PRIVATE_JOB_CANARY", location_id="home")
    kernel = MechanismKernel(world)
    kernel.save_operator("c", employment_operator(kind="character"))
    result = kernel.evaluate_operator("c", "test_employment", {
        "actor": {"kind": "character", "id": "worker"},
        "job": {"kind": "job", "id": "job"},
    })
    assert not result["eligible"]
    with world._db() as db:
        assert db.execute("SELECT COUNT(*) FROM npc_job_reservations").fetchone()[0] == 0


def test_successful_reserve_has_no_public_default_mechanism_event(world):
    life = NpcLifeKernel(world)
    life.create_job("c", "job", "labor", "PRIVATE_JOB_CANARY", location_id="home")
    kernel = MechanismKernel(world)
    kernel.save_operator("c", employment_operator())
    result = kernel.execute_operator("c", "test_employment", bindings={
        "actor": {"kind": "npc", "id": "worker"},
        "job": {"kind": "job", "id": "job"},
    }, idempotency_key="reserve-once")
    with world._db() as db:
        for event_id in result["event_ids"]:
            row = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            assert row["sensitivity"] == "PRIVATE"
            assert row["scope_type"] == "ENTITY"
            assert row["principal_kind"] == "npc"
            assert row["principal_id"] == "worker"
            assert json.loads(row["payload_json"])["perceivable"] is False
        public = db.execute("SELECT payload_json FROM events WHERE sensitivity='PUBLIC'").fetchall()
        assert "PRIVATE_JOB_CANARY" not in json.dumps([list(row) for row in public])


def test_scheduler_preflight_and_apply_see_the_same_boundary(world):
    kernel = MechanismKernel(world)
    kernel.save_operator("c", {"id": "boundary", "effects": [
        {"op": "world_state.set", "scope_type": "world", "scope_id": "global", "key": "clock", "value": "$world_time"},
    ]})
    calls = []
    original = world._mechanism_apply_effect_db

    def checked(*args, **kwargs):
        calls.append((kwargs["phase"], kwargs["world_time"]))
        return original(*args, **kwargs)

    world._mechanism_apply_effect_db = checked
    when = "1492-01-02T00:00:00+00:00"
    with world._write_db() as db:
        revision = world._next_revision(db, "c")
        result = kernel.execute_operator_db(db, "c", "boundary", revision=revision,
            world_time=when, execution_scope="scheduler", step_identity="day:2",
            idempotency_key="day2")
    assert result["world_time"] == when
    assert calls == [("preflight", when), ("apply", when)]
    assert world.get_world_state("c")[0]["value"] == when
    assert world.get_campaign("c")["world_time"] == "1492-01-01T00:00:00+00:00"


def test_public_movement_keeps_legacy_noop_and_event_contract(world):
    before = world.get_campaign("c")["revision"]
    world.move_actor("c", "npc", "worker", "home")
    assert world.get_campaign("c")["revision"] == before
    world.move_actor("c", "npc", "worker", "work", reason="Test journey")
    assert world.get_campaign("c")["revision"] == before + 1
    with world._db() as db:
        event = db.execute("SELECT * FROM events WHERE campaign_id='c' AND event_type='movement' ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(event["payload_json"]) == {"kind": "npc", "from": "home", "to": "work"}
