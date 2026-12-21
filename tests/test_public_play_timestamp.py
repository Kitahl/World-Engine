"""Committed play updates its own save; inspection and replay do not."""

import importlib

from world_engine import WorldEngine
from world_engine.save_slots import SaveSlotKernel


def test_play_touch_is_bound_to_campaign_and_character(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "play.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    save = engine.create_save_slot("Play", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "a", "A")
    engine.upsert_character("c", "hero", "Hero", location="a", hp=10, max_hp=10, ac=10)
    engine.bind_save_slot_character(save["slot_id"], "hero")

    with engine._db() as db:
        original_updated = db.execute("SELECT updated_at FROM save_slots WHERE campaign_id='c'").fetchone()[0]
    monkeypatch.setattr(SaveSlotKernel, "_now", staticmethod(lambda: "2099-01-01T00:00:00+00:00"))
    engine.bind_save_slot_character(save["slot_id"], "hero")
    with engine._db() as db:
        assert db.execute("SELECT updated_at FROM save_slots WHERE campaign_id='c'").fetchone()[0] == original_updated

    def stamp():
        with engine._db() as db:
            return db.execute("SELECT last_played_at FROM save_slots WHERE campaign_id='c'").fetchone()[0]

    monkeypatch.setattr(SaveSlotKernel, "_now", staticmethod(lambda: "2026-09-05T12:00:00+00:00"))
    original = stamp()
    SaveSlotKernel(engine).record_public_play("c", "not_the_player")
    assert stamp() == original
    api.resolve_turn(api.ResolveTurnRequest(campaign_id="c", mode="context_only", actor_kind="character", actor_id="hero"))
    assert stamp() == original
    request = api.ResolveTurnRequest(
        campaign_id="c", mode="execute", actor_kind="character", actor_id="hero",
        idempotency_key="wait-once", intents=[{"capability": "world.advance", "parameters": {"minutes": 1}}],
    )
    result = api.resolve_turn(request)
    assert result["completed_intents"]
    assert stamp() == "2026-09-05T12:00:00+00:00"
    monkeypatch.setattr(SaveSlotKernel, "_now", staticmethod(lambda: "2026-09-06T12:00:00+00:00"))
    replay = api.resolve_turn(request)
    assert replay["idempotent_replay"] is True
    assert stamp() == "2026-09-05T12:00:00+00:00"
