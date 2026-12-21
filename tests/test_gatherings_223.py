"""Association events use real members, private memories and host funds."""
from datetime import datetime, timedelta

import pytest

from standalone_options import local_options
from test_player_organizations import _form, _invite, _world
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel

CAP = "player.organizations.interact"
EVENTS = {"meeting": (15, 1), "ceremony": (30, 2), "performance": (60, 3), "festival": (120, 5)}


def _turn(engine, parameters, key, mode="execute"):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode, enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key=key, intents=[{"capability": CAP, "parameters": parameters}],
    )


def _circle(tmp_path):
    engine, kernel = _world(tmp_path / "events.sqlite3")
    fid = _form(kernel)["organization"]["faction_id"]
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 11)
    assert _invite(kernel, fid, "willing", key="join-only")["accepted"]
    return engine, kernel, fid


def _guest(engine, kernel, fid):
    engine.upsert_npc("c", "guest", "Guest", location="town", stats={
        "player_organization_willingness": {"version": 1, "status": "willing"},
        "gathering_consent": list(EVENTS),
    })
    assert _invite(kernel, fid, "guest", key="guest-invite")["accepted"]


def test_gatherings_public_costs_participation_memory_replay_and_reopen(tmp_path):
    engine, kernel, fid = _circle(tmp_path)
    _guest(engine, kernel, fid)
    options = _turn(engine, {"action": "options"}, "discover")["steps"][0]["result"]["gatherings"]["actions"]
    assert len(options) == 4
    desktop = local_options(engine, engine.get_active_save_slot(), [CAP], [], [])[0]
    assert all(o in desktop for o in options)
    for kind, (minutes, fee) in EVENTS.items():
        parameters = {"action": "hold_" + kind, "faction_id": fid}
        choice = next(o for o in options if o["parameters"] == parameters)
        assert f"{minutes} min" in choice["label"] and f"{fee} gp" in choice["label"]
        before = engine.get_campaign("c")
        plan = _turn(engine, parameters, "plan-" + kind, "plan")
        assert plan["action_time"]["entries"][0]["planned_minutes"] == minutes
        assert engine.get_campaign("c") == before
        turn = _turn(engine, parameters, kind)
        assert turn["status"] == "completed", turn
        step = turn["steps"][0]
        assert step["result"]["attendance"] == 2 and step["result"]["cost_gp"] == fee
        assert step["action_time"]["applied_minutes"] == minutes
        assert _turn(engine, parameters, kind)["idempotent_replay"]
        elapsed = datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - datetime.fromisoformat(before["world_time"])
        assert elapsed == timedelta(minutes=minutes)
    engine = WorldEngine(engine.db_path)
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert economy._balance_db(db, "c", "character", "hero", "gp") == 0
        assert economy._balance_db(db, "c", "location", "town", "gp") == 11
        for npc in ("guest", "willing"):
            memories = engine._loads(db.execute("SELECT memory_json FROM npcs WHERE campaign_id='c' AND id=?", (npc,)).fetchone()[0])
            attended = [m["gathering"] for m in memories if isinstance(m, dict) and m.get("kind") == "organization_gathering"]
            assert attended == (list(EVENTS) if npc == "guest" else [])
    assert _turn(engine, parameters, "no-funds")["status"] == "failed"


def test_gatherings_require_local_authority_and_real_consent(tmp_path):
    engine, kernel, fid = _circle(tmp_path)
    parameters = {"action": "hold_meeting", "faction_id": fid}
    before = engine.get_campaign("c")
    assert _turn(engine, parameters, "no-consent")["status"] == "failed"
    with pytest.raises(ActionContractError):
        _turn(engine, dict(parameters, attendance=100), "forged")
    assert engine.get_campaign("c") == before
    _guest(engine, kernel, fid)
    engine.upsert_npc("c", "guest", "Guest", location="far", stats={"gathering_consent": ["meeting"]})
    before = engine.get_campaign("c")
    assert _turn(engine, parameters, "absent")["status"] == "failed"
    assert engine.get_campaign("c") == before
    engine.upsert_npc("c", "guest", "Guest", location="town", stats={"gathering_consent": ["meeting"]})
    assert _turn(engine, {"action": "step_down", "faction_id": fid, "npc_id": "guest"}, "handover")["status"] == "completed"
    before = engine.get_campaign("c")
    assert _turn(engine, parameters, "not-leader")["status"] == "failed"
    assert engine.get_campaign("c") == before
