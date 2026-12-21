"""Once the shift is finished, a later journey must not destroy earned wages."""

import pytest

from standalone_player import PlayerSession, _binding
from test_commission_delivery import _desktop
from test_public_job_adversarial import _balance, _turn, _world
from world_engine.activities import ActivityKernel


@pytest.mark.parametrize("change", ["travel", "closure"])
def test_collect_after_reopening_without_working_a_second_time(tmp_path, monkeypatch, change):
    engine = _world(tmp_path)
    engine.save_location_link("c", "town", "elsewhere", 1)
    original = ActivityKernel.advance_wait_db

    def exhaust_after_work(kernel, db, *args, **kwargs):
        result = original(kernel, db, *args, **kwargs)
        db.execute("UPDATE owner_balances SET amount=0 WHERE campaign_id='c' "
                   "AND owner_kind='location' AND owner_id='town' AND currency_key='gp'")
        return result

    with monkeypatch.context() as fault:
        fault.setattr(ActivityKernel, "advance_wait_db", exhaust_after_work)
        worked = _turn(engine, "hero", "work_shift", "worked", job_id="job")
    shift = worked["steps"][0]["result"]["shift"]
    assert shift["status"] == "payment_due"
    completed_at = shift["completed_world_time"]
    assert completed_at == engine.get_campaign("c")["world_time"]
    assert _balance(engine, "hero") == 0
    player, state = _desktop(engine, tmp_path, monkeypatch)
    if change == "travel":
        walk = next(o for o in state["options"] if o["capability"] == "actor.move"
                    and o["parameters"].get("pace") == "walk")
        receipt = player.play_local(dict(_binding(state), capability="actor.move", parameters=walk["parameters"]))
        assert receipt["status"] == "completed" and player.get_state()["location_id"] == "elsewhere"
        assert player.get_state()["world_time"] != completed_at
    # A second claim while funds are unavailable keeps the original completion date.
    unpaid = _turn(engine, "hero", "resume_work_shift", "unfunded", shift_id=shift["shift_id"])
    due = unpaid["steps"][0]["result"]["shift"]
    assert due["status"] == "payment_due" and due["completed_world_time"] == completed_at
    assert _balance(engine, "hero") == 0
    with engine._write_db() as db:
        if change == "closure":
            db.execute("UPDATE npc_jobs SET status='cancelled' WHERE campaign_id='c' AND id='job'")
        db.execute("UPDATE owner_balances SET amount=10 WHERE campaign_id='c' "
                   "AND owner_kind='location' AND owner_id='town' AND currency_key='gp'")
    reopened = PlayerSession()
    state = reopened.resume(state["save_slot_id"])
    query = "collect pay"
    choices = reopened.suggest(query)
    option, = [o for o in choices if o["parameters"].get("shift_id") == shift["shift_id"]]
    assert option in PlayerSession(bridge=True).get_state(query=query)["options"]
    assert option["parameters"]["action"] == "resume_work_shift"
    claimed = reopened.play_local(dict(_binding(state), capability=option["capability"],
                                       parameters=option["parameters"]))
    assert claimed["minutes"] == 0
    assert claimed["result"]["shift"]["status"] == "completed"
    assert claimed["result"]["shift"]["payment"]["paid"]
    assert reopened.get_state()["world_time"] == state["world_time"]
    assert (_balance(engine, "hero"), _balance(engine, "town")) == (2, 8)
    check = _turn(engine, "hero", "get_work_shift", "verify", shift_id=shift["shift_id"])
    assert check["steps"][0]["result"]["shift"]["completed_world_time"] == completed_at
    assert check["steps"][0]["result"]["shift"]["payment"]["paid"]
    duplicate = _turn(engine, "hero", "resume_work_shift", "collect-again", shift_id=shift["shift_id"])
    assert duplicate["steps"][0]["status"] != "completed"
    assert (_balance(engine, "hero"), _balance(engine, "town")) == (2, 8)
    assert not any(o["parameters"].get("shift_id") == shift["shift_id"]
                   for o in reopened.get_state()["options"])
    with engine._db() as db:
        if change == "closure":
            assert db.execute("SELECT status FROM npc_jobs WHERE campaign_id='c' AND id='job'").fetchone()[0] == "cancelled"
        assert db.execute("SELECT COUNT(*) FROM events WHERE campaign_id='c' "
                          "AND event_type='player_employment_payment'").fetchone()[0] == 1
