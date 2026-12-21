"""An explicit context limit must never produce a second execution."""
from test_c2_http_discovery import http_world, _call
from test_player_knowledge import _world, CANONICAL_CANARY, FOREIGN_BELIEF
from test_public_movement_commit import _world as road, _public_move
from world_engine.action_errors import ContextBudgetError
from world_engine.turn_router import TurnRouter


def test_crowded_knowledge_has_safe_recovery_and_same_key_retry(http_world, tmp_path, monkeypatch):
    import app
    client, _ = http_world
    engine = _world(tmp_path)
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(app, "engine", engine)
    router = TurnRouter(engine)
    for i in range(9):
        engine.upsert_npc("c", f"visitor-{i}", f"Visitor {i}", location="square", hp=5, max_hp=5)
    for i in range(26):
        key = f"note.{i}"
        router.assert_fact("c", "location:bridge", "notice", "PRIVATE-SOURCE", fact_id=key)
        router.set_belief("c", "character:hero", key, belief_value="A public notice", confidence=.8)
    params = dict(action="tell", npc_id="local", fact_id="fact.bridge")
    args = client, "player.knowledge.interact", params, "crowded-knowledge"
    before = engine.get_campaign("c")
    refused = _call(*args)
    assert refused.status_code == 422, refused.text[:180]
    detail = refused.json()["detail"]
    assert detail["code"] == "CONTEXT_BUDGET_UNSAT" and detail["field"] == "max_context_chars"
    assert detail["recovery"]["maximum"] == "60000"
    assert "mandatory exact projection" not in refused.text
    assert engine.get_campaign("c") == before
    done = _call(*args, max_context_chars=60000)
    assert done.status_code == 200 and done.json()["status"] == "completed", done.text[:180]
    after = engine.get_campaign("c")
    replay = _call(*args, max_context_chars=60000)
    assert replay.json()["idempotent_replay"] and engine.get_campaign("c") == after
    for response in (refused, done, replay):
        assert all(marker not in response.text for marker in (CANONICAL_CANARY, FOREIGN_BELIEF, "PRIVATE-SOURCE"))
    print("Knowledge HTTP bytes", [len(r.content) for r in (refused, done, replay)])


def test_committed_move_retains_receipt_after_context_overflow(tmp_path, monkeypatch):
    engine = road(tmp_path / "move.db")
    original = TurnRouter.compile_context

    def crowded(router, *args, **kwargs):
        if engine.get_character("c", "hero")["location"] == "road":
            raise ContextBudgetError(14000)
        return original(router, *args, **kwargs)

    monkeypatch.setattr(TurnRouter, "compile_context", crowded)
    first = _public_move(engine, key="go")
    assert first["status"] == "completed" and first["context_refresh_required"]
    assert first["context_packet"]["context"] == {}
    after = engine.get_campaign("c")
    replay = _public_move(engine, key="go")
    assert replay["idempotent_replay"] and replay["steps"] == first["steps"]
    assert engine.get_campaign("c") == after
    assert "raise" not in ContextBudgetError(60_000).public_detail()["recovery"]["action"]
