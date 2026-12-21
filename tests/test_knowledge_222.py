"""Public claims, private statements, correction, and replay in a disposable campaign."""

from datetime import datetime, timedelta

import pytest

from standalone_discovery import DISCOVERY, KNOWLEDGE, observation_receipt
from test_major_warfare_connection import _public_action, _select_character
from test_observation_choices import _choices
from test_player_discovery import _target
from test_player_knowledge import CANONICAL_CANARY, FOREIGN_BELIEF, _turn, _world, _transfer_count
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.turn_router import TurnRouter


def _speech(action, fact="fact.gate", npc="local"):
    return {"action": action, "fact_id": fact, "npc_id": npc}


def _result(turn):
    assert turn["status"] == "completed", turn
    for private in (CANONICAL_CANARY, FOREIGN_BELIEF, "HIDDEN-NPC-CANARY", "OTHER-PRIVATE"):
        assert private not in repr(turn)
    return turn["steps"][0]["result"]


def _read(engine, kind, value):
    TurnRouter(engine).assert_fact("c", "location:square", kind, value, fact_id=f"fact.{kind}")
    _target(engine, kind, actions=["read"], fact_id=f"fact.{kind}")
    with engine._write_db() as db:
        db.execute("UPDATE player_discovery_targets SET claim_kind=? WHERE campaign_id='c' AND id=?", (kind, kind))
    _result(_public_action(engine, "hero", {"action": "read", "target_id": kind}, f"read-{kind}", capability=DISCOVERY))


def _belief(engine, actor, fact):
    with engine._db() as db:
        row = db.execute("SELECT belief_value_json,confidence FROM we4_beliefs WHERE campaign_id='c' AND believer_key=? AND fact_id=?",
                         (actor, fact)).fetchone()
        return engine._loads(row[0]), row[1]


def test_discovered_fact_secret_and_rumor_stay_distinct(tmp_path):
    engine = _world(tmp_path)
    for kind in ("fact", "secret", "rumor"):
        _read(engine, kind, f"local {kind}")
    report = _result(_turn(engine, {"action": "journal"}, "journal"))
    entries = {item["fact_id"]: item for item in report["entries"]}
    for kind in ("fact", "secret", "rumor"):
        assert entries[f"fact.{kind}"]["source_kind"] == kind
        assert entries[f"fact.{kind}"]["epistemic_authority"] == "BELIEF"
    options = _choices(engine, caps=[KNOWLEDGE], people=[{"id": "local"}])
    for kind, action, confidence in (("secret", "share_secret", .8), ("rumor", "spread_rumor", .4)):
        request = _speech(action, f"fact.{kind}")
        assert request in [o["parameters"] for o in options]
        receipt = _result(_turn(engine, request, action))
        assert observation_receipt(KNOWLEDGE, receipt) == {"action": action, "transmitted": True}
        assert _belief(engine, "npc:local", f"fact.{kind}") == (f"local {kind}", confidence)
        assert _turn(engine, request, action)["idempotent_replay"]
    assert _transfer_count(engine) == 2
    _select_character(engine, "other")
    foreign = _turn(engine, {"action": "journal"}, "other-journal", actor_id="other")
    assert foreign["status"] == "completed" and "local secret" not in repr(foreign)
    assert "share_secret" not in repr(foreign["steps"][0]["result"])


def test_lie_does_not_change_sender_or_world_and_correction_is_listener_scoped(tmp_path):
    engine = _world(tmp_path)
    router = TurnRouter(engine)
    router.assert_fact("c", "location:square", "gate_open", "OTHER-PRIVATE", fact_id="fact.gate")
    router.set_belief("c", "character:hero", "fact.gate", belief_value=True, confidence=.8)
    engine.upsert_npc("c", "bystander", "Bystander", location="square", hp=8, max_hp=8)
    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    assert _turn(engine, _speech("contradict"), "before")["status"] == "failed"
    assert _result(_turn(engine, _speech("lie"), "false"))["transmitted"]
    assert _belief(engine, "npc:local", "fact.gate")[0] is False
    assert _belief(engine, "character:hero", "fact.gate") == (True, .8)
    engine = WorldEngine(engine.db_path)
    assert _turn(engine, _speech("lie"), "false")["idempotent_replay"]
    assert _turn(engine, _speech("contradict", npc="bystander"), "wrong-listener")["status"] == "failed"
    choices = _choices(engine, caps=[KNOWLEDGE], people=[{"id": "local"}, {"id": "bystander"}])
    assert [row["parameters"] for row in choices if row["parameters"]["action"] == "contradict"] == [_speech("contradict")]
    corrected = _result(_turn(engine, _speech("contradict"), "correct"))
    assert corrected["action"] == "contradict" and _belief(engine, "npc:local", "fact.gate") == (True, .8)
    assert _turn(engine, _speech("contradict"), "correct")["idempotent_replay"]
    assert _turn(engine, _speech("contradict"), "already-corrected")["status"] == "failed"
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) == before + timedelta(minutes=10)
    journal = observation_receipt(KNOWLEDGE, _result(_turn(engine, {"action": "journal"}, "journal")))
    gate = next(entry for entry in journal["entries"] if entry["predicate"] == "gate_open")
    assert [s["action"] for s in gate["statements"]] == ["contradict", "lie"]
    assert gate["belief_value"] is True
    with engine._db() as db:
        assert db.execute("SELECT object_value_json FROM we4_facts WHERE campaign_id='c' AND fact_id='fact.gate'").fetchone()[0] == '"OTHER-PRIVATE"'
        assert db.execute("SELECT count(*) FROM events WHERE campaign_id='c' AND event_type='information_transfer' AND sensitivity='PRIVATE' AND principal_id='local'").fetchone()[0] == 2


def test_no_unheld_private_claim_or_forged_lie(tmp_path):
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    for i, request in enumerate((
        _speech("lie", "fact.bridge"), _speech("spread_rumor", "fact.foreign"),
        _speech("spread_rumor", "fact.doubt"), _speech("share_secret", "fact.bridge"),
        _speech("spread_rumor", "fact.bridge", "hidden"), _speech("spread_rumor", "fact.bridge", "remote"),
    )):
        denied = _turn(engine, request, f"denied-{i}")
        assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    with pytest.raises(ActionContractError):
        _turn(engine, {**_speech("lie"), "belief_value": False}, "forged")
    assert engine.get_campaign("c") == before and _transfer_count(engine) == 0

