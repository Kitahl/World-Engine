"""Public-turn coverage for actor-scoped knowledge and strict local telling."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.player_knowledge import KNOWLEDGE_PROVIDER, TELL_DURATION_MINUTES
from world_engine.turn_router import TurnRouter

START = datetime(1492, 1, 1, tzinfo=timezone.utc)
CANONICAL_CANARY = "CANONICAL-BRIDGE-SAFE"
HERO_BELIEF = "The bridge is haunted"
FOREIGN_BELIEF = "FOREIGN-ACTOR-ONLY-CANARY"


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "player-knowledge.sqlite3")
    engine.ensure_campaign("c", "Knowledge", START.isoformat())
    engine.upsert_location("c", "square", "Square")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_location("c", "bridge", "Bridge")
    engine.upsert_character(
        "c", "hero", "Hero", location="square", hp=10, max_hp=10
    )
    engine.upsert_character(
        "c", "other", "Other", location="square", hp=10, max_hp=10
    )
    engine.upsert_npc("c", "local", "Local", location="square", hp=8, max_hp=8)
    engine.upsert_npc(
        "c",
        "hidden",
        "HIDDEN-NPC-CANARY",
        location="square",
        hp=8,
        max_hp=8,
        stats={"hidden": True, "visibility": "hidden"},
    )
    engine.upsert_npc("c", "remote", "Remote", location="far", hp=8, max_hp=8)
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    router = TurnRouter(engine)
    router.assert_fact(
        "c",
        "location:bridge",
        "condition",
        CANONICAL_CANARY,
        fact_id="fact.bridge",
    )
    router.set_belief(
        "c",
        "character:hero",
        "fact.bridge",
        belief_value=HERO_BELIEF,
        confidence=0.42,
        status="believes",
    )
    router.assert_fact(
        "c",
        "location:far",
        "private_condition",
        "FOREIGN-CANONICAL-CANARY",
        fact_id="fact.foreign",
    )
    router.set_belief(
        "c",
        "character:other",
        "fact.foreign",
        belief_value=FOREIGN_BELIEF,
        confidence=0.9,
        status="believes",
    )
    router.assert_fact(
        "c",
        "location:bridge",
        "rumor",
        "CANONICAL-DOUBT-CANARY",
        fact_id="fact.doubt",
    )
    router.set_belief(
        "c",
        "character:hero",
        "fact.doubt",
        belief_value="Perhaps the bridge toll was waived",
        confidence=0.23,
        status="doubts",
    )
    return engine


def _turn(
    engine: WorldEngine,
    parameters: dict,
    key: str,
    *,
    mode: str = "execute",
    actor_id: str = "hero",
) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        mode=mode,
        intents=[
            {
                "capability": KNOWLEDGE_PROVIDER.capability_id,
                "parameters": parameters,
            }
        ],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def _transfer_count(engine: WorldEngine) -> int:
    with engine._db() as db:
        return int(
            db.execute(
                "SELECT COUNT(*) FROM we4_information_transfers WHERE campaign_id='c'"
            ).fetchone()[0]
        )


def test_journal_and_options_are_actor_scoped_belief_views(tmp_path) -> None:
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    before_transfers = _transfer_count(engine)

    journal_turn = _turn(engine, {"action": "journal"}, "journal")
    assert journal_turn["status"] == "completed", journal_turn
    journal = journal_turn["steps"][0]["result"]
    assert journal["action"] == "journal"
    assert journal["duration_minutes"] == 0
    assert {entry["fact_id"] for entry in journal["entries"]} == {
        "fact.bridge",
        "fact.doubt",
    }
    bridge = next(
        entry for entry in journal["entries"] if entry["fact_id"] == "fact.bridge"
    )
    assert bridge["belief_value"] == HERO_BELIEF
    assert bridge["uncertainty"] == {"status": "believes", "confidence": 0.42}
    assert bridge["epistemic_authority"] == "BELIEF"
    doubt = next(
        entry for entry in journal["entries"] if entry["fact_id"] == "fact.doubt"
    )
    assert doubt["uncertainty"] == {"status": "doubts", "confidence": 0.23}
    assert CANONICAL_CANARY not in str(journal)
    assert FOREIGN_BELIEF not in str(journal)
    assert CANONICAL_CANARY not in str(journal_turn)
    assert FOREIGN_BELIEF not in str(journal_turn)
    assert "HIDDEN-NPC-CANARY" not in str(journal_turn)
    assert "provenance" not in str(journal)
    assert "source_key" not in str(journal)

    options_turn = _turn(engine, {"action": "options"}, "options")
    options = options_turn["steps"][0]["result"]
    assert options["local_recipients"] == [{"npc_id": "local", "name": "Local"}]
    assert "remote" not in str(options)
    assert CANONICAL_CANARY not in str(options_turn)
    assert FOREIGN_BELIEF not in str(options_turn)
    assert "HIDDEN-NPC-CANARY" not in str(options_turn)
    assert options_turn["action_time"]["entries"][0]["applied_minutes"] == 0
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    assert _transfer_count(engine) == before_transfers


def test_tell_uses_sender_belief_private_event_exact_time_and_replays(tmp_path) -> None:
    engine = _world(tmp_path)
    before_time = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    request = {"action": "tell", "npc_id": "local", "fact_id": "fact.bridge"}

    planned = _turn(engine, request, "tell-plan", mode="plan")
    assert planned["status"] == "planned", planned
    assert planned["action_time"]["entries"][0]["planned_minutes"] == TELL_DURATION_MINUTES
    assert engine.get_campaign("c")["world_time"] == before_time.isoformat()
    assert _transfer_count(engine) == 0

    told = _turn(engine, request, "tell")
    assert told["status"] == "completed", told
    result = told["steps"][0]["result"]
    assert result["transmitted"] is True
    assert result["idempotent_replay"] is False
    assert told["action_time"]["entries"][0]["planned_minutes"] == TELL_DURATION_MINUTES
    assert told["action_time"]["entries"][0]["applied_minutes"] == TELL_DURATION_MINUTES
    assert datetime.fromisoformat(result["world_time"]) == before_time + timedelta(
        minutes=TELL_DURATION_MINUTES
    )
    assert CANONICAL_CANARY not in str(result)
    assert HERO_BELIEF not in str(result)
    assert "subject_key" not in str(result)
    assert "provenance" not in str(result)
    assert "confidence" not in str(result)
    assert "status" not in str(result)
    assert "belief_value" not in str(result)
    assert CANONICAL_CANARY not in str(told)
    assert FOREIGN_BELIEF not in str(told)
    assert "HIDDEN-NPC-CANARY" not in str(told)

    with engine._db() as db:
        received = db.execute(
            """SELECT belief_value_json,confidence,status,acquired_world_time
                 FROM we4_beliefs
                WHERE campaign_id='c' AND believer_key='npc:local'
                  AND fact_id='fact.bridge'"""
        ).fetchone()
        assert engine._loads(received["belief_value_json"]) == HERO_BELIEF
        assert float(received["confidence"]) == 0.42
        assert str(received["acquired_world_time"]) == result["world_time"]
        event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id,world_time
                 FROM events WHERE campaign_id='c' AND event_type='information_transfer'
                 ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        assert tuple(event) == (
            "PRIVATE",
            "ENTITY",
            "npc",
            "local",
            result["world_time"],
        )

    after = engine.get_campaign("c")
    replay = _turn(engine, request, "tell")
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == after
    assert _transfer_count(engine) == 1

    reopened = WorldEngine(engine.db_path)
    assert reopened.get_campaign("c") == after
    with reopened._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM we4_beliefs
                WHERE campaign_id='c' AND believer_key='npc:local'
                  AND fact_id='fact.bridge'"""
        ).fetchone()[0] == 1


def test_tell_rejects_foreign_remote_uncertain_and_caller_authored_truth(tmp_path) -> None:
    engine = _world(tmp_path)
    before = engine.get_campaign("c")
    cases = (
        ({"action": "tell", "npc_id": "remote", "fact_id": "fact.bridge"}, "remote"),
        ({"action": "tell", "npc_id": "hidden", "fact_id": "fact.bridge"}, "hidden"),
        ({"action": "tell", "npc_id": "missing", "fact_id": "fact.bridge"}, "missing"),
        ({"action": "tell", "npc_id": "local", "fact_id": "fact.foreign"}, "foreign"),
        ({"action": "tell", "npc_id": "local", "fact_id": "fact.doubt"}, "doubt"),
    )
    for parameters, key in cases:
        denied = _turn(engine, parameters, key)
        assert denied["status"] == "failed", denied
        assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert denied["steps"][0]["error"]["stage"] == "availability"

    with pytest.raises(ActionContractError) as forged:
        _turn(
            engine,
            {
                "action": "tell",
                "npc_id": "local",
                "fact_id": "fact.bridge",
                "belief_value": "caller says this is true",
            },
            "forged-truth",
        )
    assert forged.value.code == "ACTION_SCHEMA_INVALID"
    assert forged.value.stage == "schema"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    assert _transfer_count(engine) == 0


def test_tell_rolls_back_time_when_fact_expires_during_authored_duration(tmp_path) -> None:
    engine = _world(tmp_path)
    router = TurnRouter(engine)
    router.assert_fact(
        "c",
        "location:bridge",
        "short_lived_rumor",
        "CANONICAL-EXPIRING-CANARY",
        fact_id="fact.expiring",
        valid_to=(START + timedelta(minutes=3)).isoformat(),
    )
    router.set_belief(
        "c",
        "character:hero",
        "fact.expiring",
        belief_value="The bell may ring soon",
        confidence=0.8,
        status="believes",
    )
    before = engine.get_campaign("c")

    denied = _turn(
        engine,
        {"action": "tell", "npc_id": "local", "fact_id": "fact.expiring"},
        "expires-during-tell",
    )

    assert denied["status"] == "failed", denied
    assert engine.get_campaign("c") == before
    assert _transfer_count(engine) == 0
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM we4_beliefs
                WHERE campaign_id='c' AND believer_key='npc:local'
                  AND fact_id='fact.expiring'"""
        ).fetchone()[0] == 0
