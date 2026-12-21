"""Focused review probes for player-scene state cascades.

Every test uses a disposable database.  These regressions express the intended
cross-projection contract rather than treating external QA reports as authority.
"""

from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.quests import QuestRuntimeKernel
from world_engine.turn_router import TurnRouter


def _engine(tmp_path: Path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "player-scene-cascades.sqlite3")
    engine.ensure_campaign("c", "Cascade review", "1492-07-01T05:00:00+00:00")
    engine.upsert_location(
        "c",
        "ash_gate",
        "Ash Gate",
        region="high_cross",
        tags=["outdoors", "settlement"],
    )
    engine.upsert_character(
        "c", "hero", "Hero", hp=20, max_hp=20, ac=15, location="ash_gate"
    )
    return engine


def _bind_road_quest(engine: WorldEngine, quest_id: str) -> QuestRuntimeKernel:
    engine.upsert_npc(
        "c", "mara", "Mara Harrow", hp=10, max_hp=10, ac=10, location="ash_gate"
    )
    engine.upsert_location("c", "high_cross", "High Cross", region="high_cross")
    engine.save_location_link("c", "ash_gate", "high_cross", 1.0)
    runtime = QuestRuntimeKernel(engine)
    runtime.bind_template(
        "c",
        {
            "template_id": f"{quest_id}_template",
            "visibility": "public",
            "bindings": {
                "owner": {"kind": "character"},
                "contact": {"kind": "npc"},
                "place": {"kind": "location"},
            },
            "quest": {
                "id": quest_id,
                "title": "Road to High Cross",
                "status": "active",
                "owner_id": "$owner.id",
                "region": "high_cross",
                "objectives": ["Speak with Mara Harrow", "Reach High Cross"],
            },
            "nodes": [
                {
                    "id": "contact",
                    "status": "active",
                    "success": {
                        "event": {
                            "event_type": "npc_interaction",
                            "target_id": "$contact.id",
                        }
                    },
                    "state": {"branch_mode": "first"},
                },
                {
                    "id": "arrival",
                    "status": "inactive",
                    "success": {
                        "event": {
                            "event_type": "movement",
                            "actor_id": "$owner.id",
                            "payload": {"kind": "character", "to": "$place.id"},
                        }
                    },
                    "state": {"terminal": True},
                },
            ],
            "edges": [
                {
                    "from_node": "contact",
                    "to_node": "arrival",
                    "condition": {},
                    "priority": 100,
                }
            ],
        },
        {
            "owner": "character:hero",
            "contact": "npc:mara",
            "place": "location:high_cross",
        },
        dry_run=False,
    )
    return runtime


def _quest_freshness_block(context_packet: dict) -> dict:
    matches = [
        item
        for item in context_packet["context"]["HOT"]
        if item["kind"] == "quest_projection_freshness"
    ]
    assert len(matches) == 1
    assert matches[0]["principal_scope"] == {
        "type": "ENTITY",
        "entity_kind": "character",
        "entity_id": "hero",
    }
    return matches[0]["payload"]


def test_scene_image_weather_uses_location_weather_over_campaign_default(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "ash_gate",
            "climate": "temperate",
            "season": "summer",
            "weather_weights": {"rain": 1.0},
            "state": {"auto_weather": True},
        },
    )
    engine.advance_world("c", 60, "generate local weather")
    engine.start_scene("c", "arrival", "ash_gate")

    context = engine.get_world_context("c", "ash_gate")
    local_weather = next(
        row["condition"]
        for row in context["environment"]["weather"]
        if row["scope_type"] == "location" and row["scope_id"] == "ash_gate"
    )
    cue = engine.build_image_cue(
        "c",
        trigger_type="scene_start",
        location_id="ash_gate",
        scene_key="cascade-weather-review",
        force=True,
    )

    assert engine.get_campaign("c")["weather"] == "clear"
    assert local_weather == "rain"
    assert cue["visual_context"]["weather"] == local_weather
    assert f"Weather: {local_weather}." in cue["prompt"]


def test_move_leaves_one_active_location_relation_and_closes_history(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    engine.upsert_location("c", "high_cross", "High Cross", region="high_cross")
    router = TurnRouter(engine)
    router.sync_existing_entities("c")
    router.upsert_relation(
        "c",
        "character:hero",
        "located_in",
        "region:high_cross",
        create_missing=True,
        provenance={"source": "authored_coarse_location"},
    )

    engine.move_actor("c", "character", "hero", "high_cross", "walk uphill")
    active_location_edges = router.relations_for(
        "c", "character:hero", direction="out", relation_type="located_in"
    )
    active_targets = [
        edge["target_key"]
        for edge in active_location_edges
        if edge["target_key"].startswith("location:")
    ]

    assert engine.get_actor("c", "character", "hero")["location"] == "high_cross"
    assert active_targets == ["location:high_cross"]
    assert "region:high_cross" in {
        edge["target_key"] for edge in active_location_edges
    }

    with engine._db() as db:
        previous = db.execute(
            """SELECT valid_from,valid_to FROM we4_relations
               WHERE campaign_id=? AND source_key=? AND relation_type=? AND target_key=?""",
            ("c", "character:hero", "located_in", "location:ash_gate"),
        ).fetchone()
    assert previous is not None
    assert previous["valid_to"] is not None

    with engine._db() as db:
        current_before_repeat = db.execute(
            """SELECT relation_id,valid_from,updated_at FROM we4_relations
               WHERE campaign_id=? AND source_key=? AND relation_type=?
                 AND target_key=? AND valid_to IS NULL""",
            ("c", "character:hero", "located_in", "location:high_cross"),
        ).fetchone()
    revision_before_repeat = engine.get_campaign("c")["revision"]
    router.sync_existing_entities("c")
    with engine._db() as db:
        current_after_repeat = db.execute(
            """SELECT relation_id,valid_from,updated_at FROM we4_relations
               WHERE campaign_id=? AND source_key=? AND relation_type=?
                 AND target_key=? AND valid_to IS NULL""",
            ("c", "character:hero", "located_in", "location:high_cross"),
        ).fetchone()
    assert dict(current_after_repeat) == dict(current_before_repeat)
    assert current_after_repeat["valid_from"] is not None
    assert engine.get_campaign("c")["revision"] == revision_before_repeat

    engine.move_actor("c", "character", "hero", "ash_gate", "walk downhill")
    returned_edges = router.relations_for(
        "c", "character:hero", direction="out", relation_type="located_in"
    )
    assert [
        edge["target_key"]
        for edge in returned_edges
        if edge["target_key"].startswith("location:")
    ] == ["location:ash_gate"]
    assert "region:high_cross" in {edge["target_key"] for edge in returned_edges}
    with engine._db() as db:
        ash_periods = db.execute(
            """SELECT valid_from,valid_to FROM we4_relations
               WHERE campaign_id=? AND source_key=? AND relation_type=? AND target_key=?
               ORDER BY created_at,relation_id""",
            ("c", "character:hero", "located_in", "location:ash_gate"),
        ).fetchall()
        high_cross_history = db.execute(
            """SELECT valid_to FROM we4_relations
               WHERE campaign_id=? AND source_key=? AND relation_type=? AND target_key=?""",
            ("c", "character:hero", "located_in", "location:high_cross"),
        ).fetchone()
    assert len(ash_periods) == 2
    assert ash_periods[0]["valid_to"] is not None
    assert ash_periods[1]["valid_from"] is not None
    assert ash_periods[1]["valid_to"] is None
    assert high_cross_history["valid_to"] is not None


def test_same_location_move_consumes_no_time_revision_or_movement_event(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    before_campaign = engine.get_campaign("c")
    with engine._db() as db:
        movement_events_before = db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id=? AND event_type=?",
            ("c", "movement"),
        ).fetchone()[0]

    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[
            {
                "intent_id": "stay-put",
                "type": "move",
                "parameters": {"destination": "ash_gate"},
            }
        ],
        idempotency_key="cascade-same-location",
        enforce_pbem=True,
    )

    after_campaign = engine.get_campaign("c")
    with engine._db() as db:
        movement_events_after = db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id=? AND event_type=?",
            ("c", "movement"),
        ).fetchone()[0]
    time = result["steps"][0]["action_time"]
    assert result["status"] == "completed"
    assert time["mode"] == "canonical_route"
    assert time["planned_minutes"] == time["applied_minutes"] == 0
    assert result["revision_delta"] == result["steps"][0]["revision_delta"] == 0
    assert after_campaign["world_time"] == before_campaign["world_time"]
    assert after_campaign["revision"] == before_campaign["revision"]
    assert movement_events_after == movement_events_before


def test_arrival_before_dialogue_does_not_bypass_quest_prerequisite(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    runtime = _bind_road_quest(engine, "road_prerequisite")

    move = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "move", "parameters": {"destination": "high_cross"}}],
        idempotency_key="arrive-before-dialogue",
    )
    projected = runtime.public_projection("c", "road_prerequisite")
    node_status = {node["id"]: node["status"] for node in projected["nodes"]}

    assert move["status"] == "completed"
    assert engine.get_actor("c", "character", "hero")["location"] == "high_cross"
    assert node_status == {"arrival": "inactive", "contact": "active"}
    assert "QUEST_RUNTIME_BACKLOG_REMAINS" not in {
        warning["code"] for warning in move.get("runtime_warnings", [])
    }


def test_active_arrival_completes_before_post_move_player_projection(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    runtime = _bind_road_quest(engine, "road_arrival")

    dialogue = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "interact", "parameters": {"npc_id": "mara"}}],
        idempotency_key="finish-dialogue-prerequisite",
    )
    after_dialogue = runtime.public_projection("c", "road_arrival")
    dialogue_status = {
        node["id"]: node["status"] for node in after_dialogue["nodes"]
    }
    assert dialogue["status"] == "completed"
    assert dialogue_status == {"arrival": "active", "contact": "completed"}

    move = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "move", "parameters": {"destination": "high_cross"}}],
        idempotency_key="complete-active-arrival",
    )
    after_arrival = runtime.public_projection("c", "road_arrival")
    arrival_status = {node["id"]: node["status"] for node in after_arrival["nodes"]}
    active_context_ids = {
        quest["id"] for quest in engine.get_world_context("c", "high_cross")["active_quests"]
    }

    assert move["status"] == "completed"
    assert after_arrival["status"] == "completed"
    assert arrival_status == {"arrival": "completed", "contact": "completed"}
    assert "road_arrival" not in active_context_ids
    assert "QUEST_RUNTIME_BACKLOG_REMAINS" not in {
        warning["code"] for warning in move.get("runtime_warnings", [])
    }


def test_large_backlog_warns_then_bounded_recovery_completes_arrival_once(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    runtime = _bind_road_quest(engine, "road_backlog")
    dialogue = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "interact", "parameters": {"npc_id": "mara"}}],
        idempotency_key="backlog-dialogue-prerequisite",
    )
    assert dialogue["status"] == "completed"
    assert {
        node["id"]: node["status"]
        for node in runtime.public_projection("c", "road_backlog")["nodes"]
    } == {"arrival": "active", "contact": "completed"}

    # Four quest-sync batches process at most 4 * 256 events.  Keep the
    # authoritative movement beyond that unrelated history boundary.
    for index in range(1_025):
        engine.commit_event(
            "c",
            "ambient_observation",
            f"Unrelated observation {index}",
            payload={"index": index},
        )
    move = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "move", "parameters": {"destination": "high_cross"}}],
        idempotency_key="arrival-after-large-backlog",
    )
    projected = runtime.public_projection("c", "road_backlog")

    assert engine.get_actor("c", "character", "hero")["location"] == "high_cross"
    assert projected["status"] == "active"
    assert {node["id"]: node["status"] for node in projected["nodes"]} == {
        "arrival": "active",
        "contact": "completed",
    }
    assert "QUEST_RUNTIME_BACKLOG_REMAINS" in {
        warning["code"] for warning in move.get("runtime_warnings", [])
    }
    stale = {"freshness": "stale", "backlog_remaining": True, "bounded": True}
    assert move["quest_projection_freshness"] == stale
    assert _quest_freshness_block(move["context_packet"]) == stale
    assert set(stale) == {"freshness", "backlog_remaining", "bounded"}
    projected_in_context = next(
        quest
        for quest in engine.get_world_context("c", "high_cross")["active_quests"]
        if quest["id"] == "road_backlog"
    )
    assert not ({"stale", "backlog", "backlog_remaining"} & projected_in_context.keys())

    recovery = runtime.step_if_active("c", max_batches=4)
    recovered = runtime.public_projection("c", "road_backlog")
    receipts_after_recovery = runtime.list_receipts(
        "c", quest_id="road_backlog", limit=100
    )
    completion_receipts = [
        receipt
        for receipt in receipts_after_recovery
        if receipt["transition_kind"] == "quest_completed"
    ]
    assert recovery["more_events"] is False
    assert recovered["status"] == "completed"
    assert len(completion_receipts) == 1

    caught_up = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="context_only",
    )
    assert caught_up["quest_projection_freshness"] == {
        "freshness": "fresh",
        "backlog_remaining": False,
        "bounded": True,
    }

    receipt_count = len(receipts_after_recovery)
    repeated = runtime.step_if_active("c", max_batches=4)
    assert repeated.get("skipped") == "no_active_quests"
    assert len(runtime.list_receipts("c", quest_id="road_backlog", limit=100)) == receipt_count


def test_future_event_does_not_make_public_quest_projection_stale(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    runtime = _bind_road_quest(engine, "road_future_event")
    caught_up = runtime.step_if_active("c", max_batches=4)
    assert caught_up["more_events"] is False
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        engine._insert_event(
            db,
            "c",
            revision,
            "future_observation",
            "An observation that has not happened yet",
            payload={},
            world_time_override="1492-07-02T05:00:00+00:00",
        )

    context = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="context_only",
    )
    fresh = {"freshness": "fresh", "backlog_remaining": False, "bounded": True}
    assert context["quest_projection_freshness"] == fresh
    assert _quest_freshness_block(context["context_packet"]) == fresh
