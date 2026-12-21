from __future__ import annotations

import pytest

from app import PublishPresentationRequest
from world_engine import WorldEngine


PROSE = (
    "Rain gathers along the inn window while Hero studies the road beyond the stable yard. "
    "Mara folds the map beside a low lamp and points toward the bridge, tracing the old stones with one careful finger. "
    "A kettle hisses near the hearth, and a mule stamps outside beneath the awning. "
    "The eastern track remains open, though fresh mud darkens the wheel ruts near the gate. "
    "Mara sets a brass compass on the table, watches its needle settle, and waits without pressing for an answer."
)
CHOICES = ["Ask Mara about the bridge"]


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "presentation-image.sqlite3")
    engine.ensure_campaign("c", "Campaign")
    engine.ensure_campaign("other", "Other")
    engine.upsert_location("c", "inn", "Wayfarer's Inn", region="coast")
    engine.upsert_character("c", "hero", "Hero", location="inn", hp=18, max_hp=18, ac=14)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    engine.upsert_npc("c", "mara", "Mara", location="inn", hp=8, max_hp=8, ac=12)
    engine.configure_narrative(
        "c", quality_config={"semantic_authority_review_required": False}
    )
    return engine


def _packet(engine: WorldEngine, key: str) -> dict:
    intents = [{"type": "interact", "parameters": {"npc_id": "mara", "topic": "road"}}]
    turn = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", raw_player_text="Ask Mara.",
        intents=intents, idempotency_key=key,
    )
    return engine.build_narrative_packet(
        "c", turn_result=turn, task="dialogue", actor_kind="character", actor_id="hero",
        intents=intents, raw_player_text="Ask Mara.", choice_options=CHOICES,
        mode_override="enforce",
    )


def _publish(engine: WorldEngine, packet: dict, **extra) -> dict:
    return engine.publish_presentation(
        "c", "pres_" + packet["packet_id"][-16:], packet["packet_id"], PROSE,
        expected_revision=packet["authority"]["authoritative_state"]["campaign"]["revision"],
        turn_id=packet["turn_id"], choices=CHOICES, **extra,
    )


def _record(engine: WorldEngine, packet: dict, *, campaign_id: str = "c", turn_id: str | None = None) -> dict:
    return engine.record_image_generation(
        campaign_id, "new_location", f"turn:{turn_id or packet['turn_id']}:new_location:before",
        title="Wayfarer's Inn — Arrival", prompt="recorded visual cue", status="generated",
        # Deliberately absent: this record has no pixels or retrievable provider URL.
        image_ref=None,
    )


def test_later_attachment_preserves_text_acceptance_and_projects_opaque_metadata(tmp_path):
    engine = _engine(tmp_path)
    packet = _packet(engine, "presentation-image-later")
    first = _publish(engine, packet)
    assert first["status"] == "accepted", first
    assert "image_generation" not in first

    image = _record(engine, packet)
    attached = _publish(engine, packet, image_generation_id=image["id"])

    assert attached["replayed"] is True
    assert attached["presentation"]["narration"] == PROSE
    assert attached["image_generation"] == {
        "image_generation_id": image["id"], "actor_key": "character:hero",
        "trigger_type": "new_location", "scene_key": image["scene_key"],
        "title": image["title"], "aspect_ratio": "4:3", "status": "generated",
        "image_ref": None, "attached_at": attached["image_generation"]["attached_at"],
    }
    assert "prompt" not in attached["image_generation"]
    assert "visual_context" not in attached["image_generation"]
    latest = engine.latest_accepted_presentation("c")
    assert latest["presentation"]["narration"] == PROSE
    assert latest["image_generation"]["image_ref"] is None
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM we43_narrative_packet_acceptances").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM we43_presentation_image_associations").fetchone()[0] == 1


def test_initial_image_attachment_is_not_replayed_but_identical_retry_is(tmp_path):
    engine = _engine(tmp_path)
    packet = _packet(engine, "presentation-image-initial")
    image = _record(engine, packet)

    first = _publish(engine, packet, image_generation_id=image["id"])
    assert first["replayed"] is False
    assert first["image_generation"]["image_generation_id"] == image["id"]

    replay = _publish(engine, packet, image_generation_id=image["id"])
    assert replay["replayed"] is True
    assert replay["image_generation"] == first["image_generation"]


def test_image_attachment_rejects_campaign_and_turn_mismatches_without_association(tmp_path):
    engine = _engine(tmp_path)
    packet = _packet(engine, "presentation-image-scope")
    assert _publish(engine, packet)["status"] == "accepted"
    wrong_turn = _record(engine, packet, turn_id="different-turn")
    with pytest.raises(ValueError, match="PRESENTATION_IMAGE_TURN_MISMATCH"):
        _publish(engine, packet, image_generation_id=wrong_turn["id"])

    other = _record(engine, packet, campaign_id="other")
    with pytest.raises(ValueError, match="PRESENTATION_IMAGE_CAMPAIGN_MISMATCH"):
        _publish(engine, packet, image_generation_id=other["id"])
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM we43_presentation_image_associations").fetchone()[0] == 0


def test_invalid_initial_image_attachment_does_not_accept_prose(tmp_path):
    engine = _engine(tmp_path)
    packet = _packet(engine, "presentation-image-invalid-initial")

    with pytest.raises(KeyError, match="IMAGE_GENERATION_NOT_FOUND"):
        _publish(engine, packet, image_generation_id=999999)

    assert engine.latest_accepted_presentation("c") == {
        "campaign_id": "c", "presentation": None,
    }
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we43_narrative_packet_acceptances"
        ).fetchone()[0] == 0


def test_public_presentation_hides_missing_and_foreign_image_ids(tmp_path, monkeypatch):
    import importlib
    from fastapi.testclient import TestClient

    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "presentation-image-http-fixture-key-123456")
    api = importlib.import_module("app")
    engine = _engine(tmp_path)
    monkeypatch.setattr(api, "engine", engine)
    packet = _packet(engine, "presentation-image-public-scope")
    foreign = _record(engine, packet, campaign_id="other")
    payload = {
        "campaign_id": "c",
        "presentation_id": "pres_" + packet["packet_id"][-16:],
        "packet_id": packet["packet_id"],
        "turn_id": packet["turn_id"],
        "expected_revision": packet["authority"]["authoritative_state"]["campaign"]["revision"],
        "narration": PROSE,
        "choices": CHOICES,
    }
    headers = {"Authorization": "Bearer presentation-image-http-fixture-key-123456"}
    with TestClient(api.app) as client:
        details = []
        for image_id in (999999, foreign["id"]):
            response = client.post(
                "/api/presentation", headers=headers,
                json={**payload, "image_generation_id": image_id},
            )
            assert response.status_code == 422, response.text
            details.append(response.json()["detail"])
    assert details[0] == details[1]
    assert details[0]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert engine.latest_accepted_presentation("c")["presentation"] is None


def test_no_image_remains_legacy_public_shape_and_request_bounds_id(tmp_path):
    engine = _engine(tmp_path)
    packet = _packet(engine, "presentation-image-none")
    assert _publish(engine, packet)["status"] == "accepted"
    latest = engine.latest_accepted_presentation("c")
    assert set(latest) == {"campaign_id", "presentation", "content_sha256", "accepted_at"}
    assert PublishPresentationRequest(
        presentation_id="p", packet_id="packet", turn_id="turn", expected_revision=0,
        narration="text", image_generation_id=1,
    ).image_generation_id == 1
    with pytest.raises(ValueError):
        PublishPresentationRequest(
            presentation_id="p", packet_id="packet", turn_id="turn", expected_revision=0,
            narration="text", image_generation_id=0,
        )


def test_pending_cue_recovers_only_same_actor_revision_and_location(tmp_path):
    engine = _engine(tmp_path)
    before = engine.get_campaign("c")
    cue = {
        "should_generate": True, "location_id": "inn", "title": "Inn", "prompt": "exact",
        "visual_context": {"source_revision": engine.get_campaign("c")["revision"]},
    }
    cached = engine.cache_pending_image_cue("c", "hero", cue, "token-1")
    after_cache = engine.get_campaign("c")
    assert (after_cache["revision"], after_cache["world_time"]) == (before["revision"], before["world_time"])
    reopened = WorldEngine(engine.db_path)
    recovered = reopened.recover_pending_image_cue("c", "hero")
    assert recovered["cue_id"] == cached["cue_id"]
    assert recovered["cue_token"] == "token-1"
    assert recovered["prompt"] == "exact"
    with pytest.raises((KeyError, ValueError)):
        reopened.recover_pending_image_cue("c", "missing")
    reopened.upsert_character("c", "other", "Other", location="inn", hp=1, max_hp=1, ac=10)
    with pytest.raises(ValueError, match="IMAGE_CUE_RECOVERY_NOT_AVAILABLE"):
        reopened.recover_pending_image_cue("c", "other")
    with pytest.raises(ValueError, match="IMAGE_CUE_RECOVERY_NOT_AVAILABLE"):
        reopened.recover_pending_image_cue("c", "hero")
    reopened.upsert_location("c", "elsewhere", "Elsewhere")
    reopened.move_actor("c", "character", "hero", "elsewhere", reason="test")
    with pytest.raises(ValueError, match="IMAGE_CUE_RECOVERY_NOT_AVAILABLE"):
        reopened.recover_pending_image_cue("c", "hero")


def test_pending_cue_consumption_is_scoped_to_the_issued_actor(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_character("c", "other", "Other", location="inn", hp=1, max_hp=1, ac=10)
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    cue = {
        "should_generate": True,
        "location_id": "inn",
        "title": "Inn",
        "prompt": "exact",
        "visual_context": {"source_revision": engine.get_campaign("c")["revision"]},
    }
    hero_cache = engine.cache_pending_image_cue("c", "hero", cue, "shared-token")
    engine.bind_save_slot_character(slot["slot_id"], "other")
    engine.cache_pending_image_cue("c", "other", cue, "shared-token")

    engine.consume_pending_image_cue(
        "c", "shared-token", actor_id="other"
    )
    engine.bind_save_slot_character(slot["slot_id"], "hero")

    assert engine.recover_pending_image_cue("c", "hero")["cue_id"] == hero_cache["cue_id"]
    engine.bind_save_slot_character(slot["slot_id"], "other")
    with pytest.raises(ValueError, match="IMAGE_CUE_RECOVERY_NOT_AVAILABLE"):
        engine.recover_pending_image_cue("c", "other")


def test_public_cue_recovery_and_consumption_are_actor_scoped(tmp_path, monkeypatch):
    import importlib
    from fastapi.testclient import TestClient

    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "pending-cue-http-fixture-key-123456")
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "pending-cue-http.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    engine.ensure_campaign("c", "Cache")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    headers = {"Authorization": "Bearer pending-cue-http-fixture-key-123456"}
    with TestClient(api.app) as client:
        cue = client.post("/api/visual/cue", headers=headers, json={
            "campaign_id": "c", "trigger_type": "scene_start", "recover_current": False,
        })
        assert cue.status_code == 200, cue.text
        issued = cue.json()
        assert issued["cue_id"] and issued["cue_token"]
        recovered = client.post("/api/visual/cue", headers=headers, json={
            "campaign_id": "c", "recover_current": True,
        })
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["cue_token"] == issued["cue_token"]
        invalid_mix = client.post("/api/visual/cue", headers=headers, json={
            "campaign_id": "c", "recover_current": True, "location_id": "home",
        })
        assert invalid_mix.status_code == 422
        record = client.post("/api/visual/record", headers=headers, json={
            "campaign_id": "c", "trigger_type": issued["trigger_type"],
            "scene_key": issued["scene_key"], "title": issued["title"],
            "prompt": issued["prompt"], "aspect_ratio": issued["aspect_ratio"],
            "location_id": issued["location_id"], "visual_context": issued["visual_context"],
            "set_as_primary_reference": issued["set_as_primary_reference"],
            "cue_id": issued["cue_id"],
            "cue_token": issued["cue_token"], "observed_title": "Home at Dawn",
        })
        assert record.status_code == 200, record.text
        missing = client.post("/api/visual/cue", headers=headers, json={
            "campaign_id": "c", "recover_current": True,
        })
        assert missing.status_code == 422
        assert missing.json()["detail"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
