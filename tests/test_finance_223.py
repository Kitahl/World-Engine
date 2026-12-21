"""Public actor-scoped credit, tax and arrears at the local treasury."""
import pytest
from test_public_player_jobs_loop import fixture_world
from test_origins_223 import turn
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel


def open_account(tmp_path, *, cash=10, debt=0):
    e = fixture_world(tmp_path)
    with e._write_db() as db:
        db.execute("""INSERT INTO personal_accounts(campaign_id,actor_id,location_id,debt,tax_due)
                      VALUES ('c','hero','town',?,1)""", (debt,))
        EconomyKernel(e)._set_balance_db(db, "c", "character", "hero", "gp", cash)
    return e


def act(e, key, **params):
    return turn(e, "c", "hero", "economy.interact", key, **params)


def done(reply):
    assert reply["status"] == "completed", reply
    return reply["steps"][0]["result"]


def quote(status, action):
    row = next(o for o in status["obligations"] if o["action"] == action)
    return {"action": action, "obligation_id": row["obligation_id"]}


def test_tax_loans_replay_and_conservation(tmp_path):
    e = open_account(tmp_path)
    status = done(act(e, "read", action="finances"))
    assert status["balance"] == 10 and status["tax_due"] == 1
    stale = quote(status, "borrow")
    for action, expected, debt, credit in [("pay_tax", 9, 0, 0), ("borrow", 14, 5, 0), ("repay", 9, 0, 0),
                                         ("lend", 4, 0, 5), ("collect", 9, 0, 0)]:
        args = quote(status, action)
        status = done(act(e, action, **args))
        assert status["balance"] == expected and status["debt"] == debt and status["credit"] == credit
        assert status["tax_due"] == 0
        assert done(act(e, action, **args)) == status
        assert act(e, action + "-duplicate", **args)["status"] != "completed"
        with e._db() as db:
            assert EconomyKernel(e)._balance_db(db, "c", "location", "town", "gp") == 30 - expected
    e = WorldEngine(tmp_path / "public-jobs.sqlite3")
    assert done(act(e, "reopen", action="finances"))["balance"] == 9
    assert act(e, "stale", **stale)["status"] != "completed"
    fresh = quote(status, "borrow")
    with pytest.raises(ActionContractError, match="ACTION_SCHEMA_INVALID"):
        act(e, "forged", amount=999, **fresh)
    e.upsert_location("c", "away", "Away")
    e.upsert_character("c", "hero", "Hero", location="away")
    assert act(e, "away", **fresh)["status"] != "completed"


def test_insolvency_and_recovery(tmp_path):
    e = open_account(tmp_path, cash=2, debt=8)
    status = done(act(e, "read", action="finances"))
    assert status["insolvent"] and status["debt"] == 8
    assert not any(o["action"] == "borrow" for o in status["obligations"])
    assert act(e, "insufficient", **quote(status, "repay"))["status"] != "completed"
    assert act(e, "no-loan", **quote(status, "lend"))["status"] != "completed"
    for i in range(4):
        done(turn(e, "c", "hero", "institutions.interact", f"shift-{i}", action="work_shift", job_id="job"))
    status = done(act(e, "now", action="finances"))
    assert status["balance"] == 10 and not status["insolvent"]
    result = done(act(e, "repayment", **quote(status, "repay")))
    assert result["balance"] == 2 and result["debt"] == 0
