"""Measure the entire serialized public payload, not just its context slice."""

import importlib
import json

from world_engine import WorldEngine


def test_entire_public_catalog_and_context_are_measured(tmp_path, monkeypatch, record_property):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "transport.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    engine.create_save_slot("Transport", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "a", "A")
    engine.upsert_character("c", "hero", "Hero", location="a")
    for mode in ("capabilities", "context_only"):
        response = api.resolve_turn(api.ResolveTurnRequest(
            campaign_id="c", mode=mode, actor_kind="character", actor_id="hero",
        ))
        wire = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
        record_property(mode + "_whole_response_chars", len(wire))
        record_property(mode + "_whole_response_utf8_bytes", len(wire.encode("utf-8")))
        context = response.get("context_packet")
        if context is not None:
            context_wire = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
            assert len(wire) > len(context_wire)
            record_property(mode + "_context_slice_chars", len(context_wire))
        assert json.loads(wire) == response

    # These measurements are neither token counts nor evidence of LLM narrative
    # quality. Capability discovery is a separate response, never "free" context.
