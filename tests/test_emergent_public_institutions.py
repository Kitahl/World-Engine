from __future__ import annotations

import importlib
import json
from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.institutions import InstitutionKernel
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel


@pytest.fixture
def engine(tmp_path):
    e = WorldEngine(tmp_path / "institutions.db")
    for cid in ("c", "elsewhere"):
        e.ensure_campaign(cid, cid, "1492-01-01T08:00:00+00:00")
        e.upsert_location(cid, "town", "Town")
        e.upsert_location(cid, "remote", "Remote")
        for actor in ("hero", "other"):
            e.upsert_character(cid, actor, actor, location="town", hp=12, max_hp=12)
        e.upsert_npc(cid, "teacher", "Teacher", location="town", hp=12, max_hp=12)
        rules = RulesKernel(e)
        rules.define_object(cid, "rope_craft", "Rope craft", "other")
        rules.grant_object(cid, "npc", "teacher", "rope_craft")
        TrainingKernel(e).save_offering(
            cid, "rope_course", educator_id="teacher", location_id="town",
            rule_object_id="rope_craft", required_minutes=120, session_minutes=60,
            price=10, currency_key="gold", waiver_policy_id="bursary",
            waiver_source_id="PRIVATE_SOURCE_CANARY", waiver_reason="PRIVATE_REASON_CANARY",
            metadata={"private": "PRIVATE_METADATA_CANARY"},
        )
        with e._write_db() as db:
            for kind, owner, amount in (("character", "hero", 40), ("character", "other", 40), ("npc", "teacher", 100)):
                db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES(?,?,?,'gold',?,?)",
                           (cid, kind, owner, amount, e._now()))
    return e


def _call(e, action, *, key="command", cid="c", actor="hero", **values):
    return e.institution_interact(cid, action, "character", actor,
                                  {"action": action, "_server_execution_key": key, **values})


def _balance(e, owner, kind="character", cid="c"):
    with e._db() as db:
        return db.execute("SELECT amount FROM owner_balances WHERE campaign_id=? AND owner_kind=? AND owner_id=? AND currency_key='gold'",
                          (cid, kind, owner)).fetchone()[0]


def test_catalogue_is_read_only_local_and_allowlisted(engine):
    before = engine.get_campaign("c")
    result = _call(engine, "training_offerings")
    assert [row["id"] for row in result["offerings"]] == ["rope_course"]
    assert result["offerings"][0]["waiver_available"] is True
    assert "PRIVATE_" not in json.dumps(result)
    assert "waiver_policy_id" not in json.dumps(result)
    assert engine.get_campaign("c") == before
    with engine._write_db() as db:
        db.execute("UPDATE characters SET location='remote' WHERE campaign_id='c' AND id='hero'")
    assert _call(engine, "training_offerings")["offerings"] == []


def test_public_lesson_payment_elapsed_completion_and_exact_restart_replay(engine):
    started = _call(engine, "start_teaching", offering_id="rope_course")
    enrollment_id = started["enrollment"]["id"]
    assert started["enrollment"]["completed_minutes"] == 0
    assert _balance(engine, "hero") == 30
    assert _balance(engine, "teacher", "npc") == 100
    assert "PRIVATE_" not in json.dumps(started)
    assert "commitment_id" not in json.dumps(started)
    engine.advance_world("c", 59)
    assert _call(engine, "get_teaching", enrollment_id=enrollment_id)["enrollment"]["completed_minutes"] == 0
    engine.advance_world("c", 61)
    completed = _call(engine, "get_teaching", enrollment_id=enrollment_id)["enrollment"]
    assert completed["status"] == "completed"
    assert completed["completed_minutes"] == 120
    assert _balance(engine, "hero") == 30
    assert _balance(engine, "teacher", "npc") == 110
    assert _balance(engine, "hero", cid="elsewhere") == 40
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM rule_actor_objects WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero' AND object_id='rope_craft'").fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    before = engine.get_campaign("c")
    reopened = WorldEngine(engine.db_path)
    assert _call(reopened, "start_teaching", offering_id="rope_course") == started
    assert reopened.get_campaign("c") == before
    assert _balance(reopened, "teacher", "npc") == 110


def test_cancel_is_owned_refunded_once_and_replay_conflicts_fail(engine):
    started = _call(engine, "start_teaching", offering_id="rope_course")
    eid = started["enrollment"]["id"]
    for action in ("get_teaching", "cancel_teaching"):
        with pytest.raises(KeyError):
            _call(engine, action, key="outsider", actor="other", enrollment_id=eid)
        with pytest.raises(KeyError):
            _call(engine, action, key="other-world", cid="elsewhere", enrollment_id=eid)
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        _call(engine, "start_teaching", offering_id="rope_course", payment_mode="waived")
    cancelled = _call(engine, "cancel_teaching", key="cancel", enrollment_id=eid)
    assert cancelled["enrollment"]["status"] == "cancelled"
    assert _balance(engine, "hero") == 40
    before = engine.get_campaign("c")
    assert _call(engine, "cancel_teaching", key="cancel", enrollment_id=eid) == cancelled
    assert engine.get_campaign("c") == before
    engine.advance_world("c", 180)
    assert _balance(engine, "hero") == 40
    assert _balance(engine, "teacher", "npc") == 100


def test_waiver_requires_explicit_choice_and_never_moves_money(engine):
    started = _call(engine, "start_teaching", offering_id="rope_course", payment_mode="waived")
    assert started["enrollment"]["payment_mode"] == "waived"
    engine.advance_world("c", 120)
    assert _call(engine, "get_teaching", enrollment_id=started["enrollment"]["id"])["enrollment"]["status"] == "completed"
    assert _balance(engine, "hero") == 40
    assert _balance(engine, "teacher", "npc") == 100


@pytest.mark.parametrize("override", [
    {"student_id": "other"}, {"educator_id": "other"}, {"amount": 0},
    {"waiver_policy_id": "bursary"}, {"metadata": {"admin": True}},
])
def test_public_adapter_rejects_authority_overrides(engine, override):
    before = engine.get_campaign("c")
    with pytest.raises(ValueError, match="unsupported"):
        _call(engine, "start_teaching", offering_id="rope_course", **override)
    assert engine.get_campaign("c") == before
    assert _balance(engine, "hero") == 40


def _mission(e):
    kernel = InstitutionKernel(e)
    template = {
        "template_id": "public_need", "visibility": "public", "bindings": {"patron": {"kind": "npc"}},
        "quest": {"id": "public_need", "title": "Help the town", "status": "inactive",
                  "owner_id": "$patron.id", "region": "town", "objectives": ["Resolve the public need"]},
        "nodes": [{"id": "done", "status": "active", "success": {"event": {
            "event_type": "public_need_done", "sensitivity": "PUBLIC", "scope_type": "WORLD"}},
            "state": {"terminal": True}}], "edges": [],
    }
    with e._write_db() as db:
        kernel.register_mission_template_db(db, "c", "public_need", template, condition_event_type="public_need")
        revision = e._next_revision(db, "c")
        event = e._insert_event(db, "c", revision, "public_need", "The town needs help", region="town", sensitivity="PUBLIC", scope_type="WORLD")
        return kernel.propose_mission_db(db, "c", "mission_one", template_id="public_need", source_event_id=event,
                                        patron_kind="npc", patron_id="teacher", currency_key="gold", amount=25,
                                        bindings={"patron": "npc:teacher"}, revision=revision,
                                        when=datetime.fromisoformat(db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]))


def test_public_mission_offer_acceptance_exact_replay_and_no_other_actor_takeover(engine):
    _mission(engine)
    offered = _call(engine, "mission_offers")["missions"]
    assert len(offered) == 1
    assert offered[0]["proposal_id"] == "mission_one"
    assert "commitment" not in json.dumps(offered)
    assert "source_identity" not in json.dumps(offered)
    accepted = _call(engine, "accept_mission", mission_id="mission_one")
    assert accepted["mission"]["status"] == "accepted"
    before = engine.get_campaign("c")
    assert _call(engine, "accept_mission", mission_id="mission_one") == accepted
    assert engine.get_campaign("c") == before
    assert _call(engine, "mission_offers")["missions"] == []
    with pytest.raises(ValueError):
        _call(engine, "accept_mission", key="steal", actor="other", mission_id="mission_one")


def test_real_public_turn_advertises_routes_and_progresses_a_lesson(engine, monkeypatch):
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "engine", engine)
    before = engine.get_campaign("c")["world_time"]
    result = api.resolve_turn(api.ResolveTurnRequest(
        campaign_id="c", actor_kind="character", actor_id="hero", mode="execute",
        idempotency_key="public-lesson", intents=[{"type": "institutions", "parameters": {
            "action": "start_teaching", "offering_id": "rope_course",
        }}],
    ))
    step = result["steps"][0]
    assert step["status"] == "completed", step
    assert step["result"]["enrollment"]["status"] == "active"
    assert engine.get_campaign("c")["world_time"] == before
    waited = api.resolve_turn(api.ResolveTurnRequest(
        campaign_id="c", actor_kind="character", actor_id="hero", mode="execute",
        idempotency_key="public-study", intents=[{"type": "advance_time", "parameters": {"minutes": 120}}],
    ))
    assert waited["steps"][0]["status"] == "completed", waited["steps"][0]
    assert _call(engine, "get_teaching", enrollment_id=step["result"]["enrollment"]["id"])["enrollment"]["status"] == "completed"
