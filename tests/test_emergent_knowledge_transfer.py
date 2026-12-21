from __future__ import annotations

import json

import pytest

from world_engine import WorldEngine
from world_engine.turn_router import TurnRouter


@pytest.fixture
def knowledge(tmp_path):
    e = WorldEngine(tmp_path / "knowledge.db")
    e.ensure_campaign("c", "C")
    e.upsert_location("c", "town", "Town")
    e.upsert_character("c", "hero", "Hero", location="town", hp=10, max_hp=10)
    e.upsert_npc("c", "teacher", "Teacher", location="town", hp=10, max_hp=10)
    router = TurnRouter(e)
    fact = router.assert_fact("c", "location:town", "bridge.cause", "SECRET_CANONICAL_VALUE")
    return e, router, fact["fact_id"]


def send(router, fact, **kwargs):
    return router.transfer_information("c", fact, "character:hero", sender="npc:teacher",
                                       transfer_id="lesson_info", require_sender_belief=True, **kwargs)


def test_uninformed_sender_cannot_copy_canonical_fact(knowledge):
    e, router, fact = knowledge
    before = e.get_campaign("c")["revision"]
    with pytest.raises(PermissionError, match="qualifying belief"):
        send(router, fact)
    assert e.get_campaign("c")["revision"] == before
    with e._db() as db:
        assert db.execute("SELECT count(*) FROM we4_information_transfers").fetchone()[0] == 0


@pytest.mark.parametrize("status,confidence", [("rejects", 1), ("doubts", 1), ("unknown", 1), ("believes", 0.01)])
def test_unqualified_belief_rejected(knowledge, status, confidence):
    _, router, fact = knowledge
    router.set_belief("c", "npc:teacher", fact, status=status, confidence=confidence)
    with pytest.raises(PermissionError):
        send(router, fact)


def test_mistaken_belief_transmits_as_belief_and_receipt_replays_exactly(knowledge):
    e, router, fact = knowledge
    router.set_belief("c", "npc:teacher", fact, belief_value="fallen tree", confidence=0.8)
    first = send(router, fact, credibility=0.5)
    assert first["receiver_belief"]["belief_value"] == "fallen tree"
    assert first["receiver_belief"]["confidence"] == pytest.approx(0.4)
    assert "SECRET_CANONICAL_VALUE" not in json.dumps(first)
    router.set_belief("c", "npc:teacher", fact, belief_value="something else", confidence=1)
    before = e.get_campaign("c")["revision"]
    assert send(router, fact, credibility=0.5) == first
    assert e.get_campaign("c")["revision"] == before
    with e._db() as db:
        row = db.execute("SELECT * FROM events WHERE event_type='information_transfer'").fetchone()
        assert (row["sensitivity"], row["scope_type"], row["principal_kind"], row["principal_id"]) == ("PRIVATE", "ENTITY", "character", "hero")
        assert db.execute("SELECT count(*) FROM events WHERE event_type='information_transfer'").fetchone()[0] == 1
    snap = router.knowledge_snapshot("c", believer="character:hero", fact_view="believer")
    assert "result_json" not in json.dumps(snap)
    assert "request_digest" not in json.dumps(snap)


def test_reused_transfer_key_with_changed_input_fails(knowledge):
    _, router, fact = knowledge
    router.set_belief("c", "npc:teacher", fact, belief_value="tree", confidence=1)
    send(router, fact)
    with pytest.raises(ValueError, match="idempotency conflict"):
        send(router, fact, credibility=0.2)


def test_no_injected_value_and_outer_rollback(knowledge):
    e, router, fact = knowledge
    router.set_belief("c", "npc:teacher", fact, belief_value="tree", confidence=1)
    with pytest.raises(ValueError, match="override"):
        send(router, fact, payload={"belief_value": "made up"})
    with pytest.raises(RuntimeError, match="later failure"):
        with e._write_db() as db:
            router.transfer_information_db(db, "c", fact, "character:hero", sender="npc:teacher", transfer_id="rollback")
            raise RuntimeError("later failure")
    with e._db() as db:
        assert db.execute("SELECT count(*) FROM we4_information_transfers").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM we4_beliefs WHERE believer_key='character:hero'").fetchone()[0] == 0


def test_parent_transfer_must_be_this_facts_delivery_to_sender(knowledge):
    _, router, fact = knowledge
    router.set_belief("c", "npc:teacher", fact, belief_value="tree", confidence=1)
    other = router.assert_fact("c", "location:town", "other", "different")
    parent = router.transfer_information("c", other["fact_id"], "npc:teacher", transfer_id="wrongparent")
    with pytest.raises(ValueError, match="parent transfer"):
        send(router, fact, parent_transfer_id=parent["transfer"]["transfer_id"])
