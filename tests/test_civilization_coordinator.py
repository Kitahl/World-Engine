from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def make_world(path):
    e = WorldEngine(path)
    e.ensure_campaign("c", "Civilization test", START.isoformat())
    e.upsert_location("c", "town", "Town")
    e.upsert_faction("c", "council", "Council")
    with e._write_db() as db:
        db.execute("""INSERT INTO politics_territorial_control
            (campaign_id,location_id,controller_faction_id,since_world_time,revision,updated_at)
            VALUES('c','town','council',?,1,?)""", (START.isoformat(), e._now()))
        db.execute("""INSERT INTO owner_balances
            (campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
            VALUES('c','location','town','gp',1000,?)""", (e._now(),))
    return e


def configure(e, identifier="town-plan", *, cadence=1440, policy=None, when=START):
    scope = {"id": identifier, "domain": "settlement", "faction_id": "council",
             "location_id": "town", "policy": policy or {"cost": 1},
             "cadence_minutes": cadence}
    with e._write_db() as db:
        return CivilizationKernel(e).configure_scope_db(db, "c", scope, revision=2, when=when)


class CountingAdapter:
    """A test double for coordinator transactions, not a gameplay executor."""
    def propose_db(self, db, campaign, scope, when):
        return [{"id": "choice", "kind": "test_only", "score": 1,
                 "evidence": ["PRIVATE_CIVILIZATION_CANARY"], "arguments": scope["policy"]}]

    def execute_db(self, db, campaign, scope, candidate, *, revision, when, decision_key, emit=None):
        policy = candidate["arguments"]
        db.execute("UPDATE owner_balances SET amount=amount-? WHERE campaign_id=? "
                   "AND owner_kind='location' AND owner_id='town' AND currency_key='gp'",
                   (policy["cost"], campaign))
        payload = {"settled": True}
        if emit:
            emit("civ_test", "Test-only effect", payload, None, when,
                 sensitivity="PRIVATE", scope_type="ENTITY",
                 principal_kind="faction", principal_id=scope["faction_id"])
            payload["settled"] = False
        if policy.get("fail"):
            raise ValueError("test failure after mutation and emission")
        if policy.get("return_blocked"):
            return {"status": "blocked", "reason": "test rejection"}
        return {"status": "executed"}


def snapshot(e):
    with e._db() as db:
        return {
            "time": db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0],
            "funds": db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' "
                                "AND owner_kind='location' AND owner_id='town'").fetchone()[0],
            "scopes": [tuple(r) for r in db.execute("SELECT id,generation,next_due_world_time,last_decision_world_time "
                                                   "FROM civilization_scopes ORDER BY id")],
            "receipts": [tuple(r) for r in db.execute("SELECT decision_key,scope_id,generation,world_time,status,candidate_json,result_json "
                                                     "FROM civilization_decisions ORDER BY world_time,scope_id")],
        }


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(CivilizationKernel, "_adapter", lambda self, domain: CountingAdapter())


@pytest.mark.parametrize("failure", ["fail", "return_blocked"])
def test_failed_decision_rolls_back_assets_and_reaction_events(tmp_path, adapter, failure):
    e = make_world(tmp_path / "world.db")
    configure(e, policy={"cost": 7, failure: True})
    events = []
    with e._write_db() as db:
        result = CivilizationKernel(e).step_db(db, "c", 3, START + timedelta(days=1),
                                              emit=lambda *a, **k: events.append((a, k)))
    assert result["blocked"] == 1
    assert snapshot(e)["funds"] == 1000
    assert events == []
    assert snapshot(e)["receipts"][0][4] == "blocked"


def test_success_copies_emitted_payload_and_replay_is_inert(tmp_path, adapter):
    e = make_world(tmp_path / "world.db")
    configure(e, policy={"cost": 7})
    events = []
    k = CivilizationKernel(e)
    with e._write_db() as db:
        result = k.step_db(db, "c", 3, START + timedelta(days=1),
                           emit=lambda *a, **kw: events.append((a, kw)))
        again = k.step_db(db, "c", 3, START + timedelta(days=1))
    assert result["executed"] == 1 and again["scopes_examined"] == 0
    assert snapshot(e)["funds"] == 993
    assert len(events) == 1 and events[0][0][2] == {"settled": True}


def test_authority_is_checked_each_decision_without_mutating_player_state(tmp_path, adapter):
    e = make_world(tmp_path / "world.db")
    configure(e)
    with e._write_db() as db:
        db.execute("UPDATE politics_territorial_control SET occupation_state='contested'")
        result = CivilizationKernel(e).step_db(db, "c", 3, START + timedelta(days=1))
    assert result["blocked"] == 1 and snapshot(e)["funds"] == 1000


def test_policy_generation_and_disabled_configuration_are_explicit(tmp_path):
    e = make_world(tmp_path / "world.db")
    a = configure(e)
    b = configure(e, when=START + timedelta(hours=1))
    c = configure(e, policy={"cost": 2}, when=START + timedelta(hours=1))
    assert (a["generation"], b["generation"], c["generation"]) == (1, 1, 2)
    assert b["status"] == "replayed"
    assert a["next_due_world_time"] == b["next_due_world_time"] == c["next_due_world_time"]
    with e._write_db() as db:
        kernel = CivilizationKernel(e)
        kernel.configure_scope_db(db, "c", {"id": "town-plan", "domain": "settlement",
            "faction_id": "council", "location_id": "town", "policy": {"cost": 2},
            "enabled": False}, revision=3, when=START + timedelta(hours=1))
        assert not kernel.has_activity_db(db, "c")


def test_overdue_work_is_not_silently_skipped(tmp_path):
    e = make_world(tmp_path / "world.db")
    configure(e)
    with e._db() as db, pytest.raises(ValueError, match="OVERDUE"):
        CivilizationKernel(e).next_boundary_db(db, "c", START + timedelta(days=2), START + timedelta(days=3))


@pytest.mark.parametrize("days", [7, 30])
def test_bulk_and_daily_advances_match_including_restart(tmp_path, adapter, days):
    bulk = make_world(tmp_path / "bulk.db")
    daily = make_world(tmp_path / "daily.db")
    configure(bulk)
    configure(daily)
    bulk.advance_world("c", days * 1440)
    for index in range(days):
        if index == days // 2:
            daily = WorldEngine(tmp_path / "daily.db")
        daily.advance_world("c", 1440)
    assert snapshot(bulk) == snapshot(daily)
    assert snapshot(bulk)["funds"] == 1000 - days
    assert len(snapshot(bulk)["receipts"]) == days


def test_scope_batch_drain_does_not_starve_the_tail(tmp_path, adapter):
    e = make_world(tmp_path / "world.db")
    for index in range(70):
        configure(e, f"scope_{index:03}")
    e.advance_world("c", 1440)
    state = snapshot(e)
    assert len(state["receipts"]) == 70 and state["funds"] == 930
    assert all(row[2] == (START + timedelta(days=2)).isoformat() for row in state["scopes"])


def test_invalid_candidate_cannot_mutate_or_create_nan_receipts(tmp_path, monkeypatch):
    class BadAdapter(CountingAdapter):
        def propose_db(self, *args):
            result = super().propose_db(*args)
            result[0]["score"] = float("nan")
            return result
    monkeypatch.setattr(CivilizationKernel, "_adapter", lambda self, domain: BadAdapter())
    e = make_world(tmp_path / "world.db")
    configure(e)
    e.advance_world("c", 1440)
    state = snapshot(e)
    assert state["funds"] == 1000 and state["receipts"][0][4] == "blocked"
    assert json.loads(state["receipts"][0][-1])["error_type"] == "ValueError"


def test_disabled_campaign_has_no_new_decisions_and_additive_migration(tmp_path):
    path = tmp_path / "world.db"
    e = make_world(path)
    with e._write_db() as db:
        db.execute("DROP TABLE civilization_decisions")
        db.execute("DROP TABLE civilization_scopes")
        db.execute("PRAGMA user_version=27")
    upgraded = WorldEngine(path)
    assert snapshot(upgraded)["funds"] == 1000
    upgraded.advance_world("c", 1440)
    assert snapshot(upgraded)["receipts"] == []
    with upgraded._db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == WorldEngine.SCHEMA_VERSION
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
