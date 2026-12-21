"""Speech is shared by local people. Creature listeners cannot receive human beliefs."""

import pytest
from test_player_knowledge import _transfer_count, _turn, _world

from world_engine.creature_policy import bind_db
from world_engine.player_knowledge import PlayerKnowledgeError, PlayerKnowledgeKernel
from world_engine.simulation import SimulationKernel


def test_creature_excluded_from_discovery_and_speech_validation(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    # Deliberately give one individual no legacy wildlife flag. Its explicit
    # profile is sufficient to classify it. A name by itself grants no profile.
    engine.upsert_npc("c", "aquatic", "Fish", location="square", stats={"wilderness_creature": True})
    engine.upsert_npc("c", "bound", "Marsh bird", location="square")
    engine.upsert_npc("c", "namesake", "Fish", location="square")
    with engine._write_db() as db:
        bind_db(engine, db, "c", "npc", "aquatic", {"species": "fish", "terrain": ["water"]})
        bind_db(engine, db, "c", "npc", "bound", {"species": "marsh_bird", "terrain": ["air"]})
    # Routine actor updates must not turn a bound creature into a listener.
    engine.upsert_npc("c", "bound", "Marsh bird", location="square", hp=2, max_hp=3)
    assert engine.get_actor("c", "npc", "bound")["stats"]["wilderness_creature"] is True
    monkeypatch.setattr("world_engine.player_knowledge.MAX_LOCAL_RECIPIENTS", 2)
    choices = _turn(engine, {"action": "options"}, "recipients")["steps"][0]["result"]
    assert {row["npc_id"] for row in choices["local_recipients"]} == {"local", "namesake"}
    assert choices["local_recipients_truncated"] is False
    before = engine.get_campaign("c")
    for npc in ("bound", "aquatic"):
        denied = _turn(engine, {"action": "tell", "npc_id": npc, "fact_id": "fact.bridge"}, f"deny-{npc}")
        assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert denied["steps"][0]["action_time"]["applied_minutes"] == 0
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    assert _transfer_count(engine) == 0
    told = _turn(engine, {"action": "tell", "npc_id": "namesake", "fact_id": "fact.bridge"}, "human")
    assert told["status"] == "completed"
    assert _transfer_count(engine) == 1


@pytest.mark.parametrize("stats", [{}, {"wilderness_creature": True}])
def test_public_dialogue_also_denies_bound_creatures(tmp_path, stats):
    engine = _world(tmp_path)
    engine.upsert_npc("c", "fish", "Fish", location="square", stats=stats)
    with engine._write_db() as db:
        bind_db(engine, db, "c", "npc", "fish", {"species": "fish", "terrain": ["water"]})
    before = engine.get_campaign("c")
    denied = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True, idempotency_key="speech",
        intents=[{"capability": "npc.dialogue.context", "parameters": {"npc_id": "fish", "topic": "hello"}}],
    )
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]


def test_recipient_rechecked_after_clock_and_transfer_rolled_back(tmp_path, monkeypatch):
    engine = _world(tmp_path)
    original = SimulationKernel.advance_db

    def change_listener(self, db, campaign_id, *args, **kwargs):
        result = original(self, db, campaign_id, *args, **kwargs)
        bind_db(engine, db, campaign_id, "npc", "local", {"species": "fish"})
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", change_listener)
    before = engine.get_campaign("c")
    with pytest.raises(PlayerKnowledgeError):
        PlayerKnowledgeKernel(engine).dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "tell", "npc_id": "local", "fact_id": "fact.bridge", "_server_execution_key": "late"},
        )
    assert engine.get_campaign("c") == before
    assert _transfer_count(engine) == 0
