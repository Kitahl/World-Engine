"""Employment exercised through public admission, time and replay machinery."""
from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.npc_life import NpcLifeKernel


def fixture_world(tmp_path):
    engine = WorldEngine(tmp_path / "public-jobs.sqlite3")
    engine.ensure_campaign("c", "Public employment QA", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    with engine._write_db() as db:
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','location','town','gp',20,?)", (engine._now(),))
    NpcLifeKernel(engine).create_job("c", "job", "local_labor", "Local work", location_id="town", metadata={
        "advertisement": {"visibility": "public"},
        "employment_terms": {"employer_kind": "location", "employer_id": "town", "currency_key": "gp", "wage_amount": 2,
                             "shift_minutes": 60, "wage_mode": "completed_shift", "max_commute_hours": 0},
    })
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    return engine


def act(engine, parameters, key, mode="execute"):
    return engine.resolve_turn("c", actor_kind="character", actor_id="hero", mode=mode,
        intents=[{"capability": "institutions.interact", "parameters": parameters}],
        enforce_pbem=True, idempotency_key=key)


def test_public_offer_then_shift_pays_once_with_exact_time(tmp_path):
    engine = fixture_world(tmp_path)
    before = engine.get_campaign("c")
    offers = act(engine, {"action": "work_offers"}, "offers")
    assert offers["status"] == "completed", offers
    assert offers["steps"][0]["result"]["offers"][0]["job_id"] == "job"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    planned = act(engine, {"action": "work_shift", "job_id": "job"}, "plan", mode="plan")
    assert planned["status"] == "planned"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    result = act(engine, {"action": "work_shift", "job_id": "job"}, "work")
    assert result["status"] == "completed", result
    shift = result["steps"][0]["result"]["shift"]
    assert shift["status"] == "completed", shift
    after = engine.get_campaign("c")
    assert (datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"])).total_seconds() == 3600
    with engine._db() as db:
        balances = {row["owner_id"]: row["amount"] for row in db.execute("SELECT owner_id,amount FROM owner_balances WHERE campaign_id='c'")}
    assert balances == {"hero": 2, "town": 18}
    replay = act(engine, {"action": "work_shift", "job_id": "job"}, "work")
    assert replay["idempotent_replay"]
    assert engine.get_campaign("c") == after


@pytest.mark.parametrize("field,value", [("wage", 999), ("actor_id", "other"), ("minutes", 1)])
def test_public_job_contract_rejects_mechanics_forgery(tmp_path, field, value):
    from world_engine.action_errors import ActionContractError
    engine = fixture_world(tmp_path)
    with pytest.raises(ActionContractError) as caught:
        act(engine, {"action": "work_shift", "job_id": "job", field: value}, "forged")
    assert caught.value.stage == "schema"
