"""Actor-owned public quest continuity across regional context windows."""

from __future__ import annotations

import copy
import json

from world_engine import WorldEngine
from world_engine.quests import QuestRuntimeKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "public-owned-quests.sqlite3")
    engine.ensure_campaign("c", "Owned Quest Context")
    engine.upsert_location("c", "home", "Home", region="near")
    engine.upsert_location("c", "distant", "Distant", region="far")
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.upsert_character("c", "other", "Other", location="home")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    return engine


def _context_items(result: dict) -> list[dict]:
    return [
        item
        for tier in result["context_packet"]["context"].values()
        for item in tier
    ]


def _private_owned_quest(engine: WorldEngine) -> None:
    QuestRuntimeKernel(engine).bind_template(
        "c",
        {
            "template_id": "private_owned",
            "visibility": "private",
            "bindings": {},
            "quest": {
                "id": "private_owned",
                "title": "PRIVATE OWNED CANARY",
                "status": "active",
                "owner_id": "hero",
                "region": "far",
                "objectives": ["Never disclose"],
            },
            "nodes": [{"id": "private_node", "status": "active"}],
            "edges": [],
        },
        {},
    )


def _gameplay_snapshot(engine: WorldEngine) -> dict:
    with engine._db() as db:
        return {
            "campaign": dict(
                db.execute(
                    "SELECT revision,world_time FROM campaigns WHERE id='c'"
                ).fetchone()
            ),
            "characters": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM characters WHERE campaign_id='c' ORDER BY id"
                ).fetchall()
            ],
            "quests": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM quests WHERE campaign_id='c' ORDER BY id"
                ).fetchall()
            ],
            "saves": [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM save_slots WHERE campaign_id='c' ORDER BY slot_id"
                ).fetchall()
            ],
        }


def test_context_only_includes_remote_owned_and_local_unowned_public_quests(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_quest(
        "c", "owned_remote", "Owned distant quest",
        owner_id="hero", region="far", objectives=["Reach Goal"],
    )
    engine.upsert_quest(
        "c", "local_unowned", "Local public quest",
        owner_id=None, region="near", objectives=["Help nearby"],
    )
    engine.upsert_quest(
        "c", "other_local", "OTHER ACTOR CANARY",
        owner_id="other", region="near",
    )
    engine.upsert_quest(
        "c", "foreign_unowned", "FOREIGN UNOWNED CANARY",
        owner_id=None, region="far",
    )
    engine.upsert_quest(
        "c", "completed_owned", "COMPLETED OWNED CANARY",
        status="completed", owner_id="hero", region="far",
    )
    _private_owned_quest(engine)

    result = engine.resolve_turn(
        "c",
        mode="context_only",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
    )
    items = _context_items(result)
    text = json.dumps(items, sort_keys=True)

    assert "Owned distant quest" in text
    assert "Local public quest" in text
    for canary in (
        "OTHER ACTOR CANARY",
        "FOREIGN UNOWNED CANARY",
        "COMPLETED OWNED CANARY",
        "PRIVATE OWNED CANARY",
    ):
        assert canary not in text

    owned = next(
        item
        for item in items
        if item["item_id"] == "quests:owned:character:hero"
    )
    local = next(item for item in items if item["item_id"] == "quests:active")
    assert owned["tier"] == "HOT"
    assert [quest["id"] for quest in owned["payload"]] == ["owned_remote"]
    assert [quest["id"] for quest in local["payload"]] == ["local_unowned"]
    assert any(item["kind"] == "quest_projection_freshness" for item in items)


def test_public_quest_projection_has_stable_bounded_window(tmp_path):
    engine = _engine(tmp_path)
    for index in range(55):
        engine.upsert_quest(
            "c",
            f"owned_{index:02d}",
            f"Owned quest {index:02d}",
            owner_id="hero",
            region="far",
        )
    for index in range(5):
        engine.upsert_quest(
            "c",
            f"local_{index:02d}",
            f"Local quest {index:02d}",
            owner_id=None,
            region="near",
        )

    result = engine.resolve_turn(
        "c",
        mode="context_only",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
        max_context_chars=60_000,
    )
    items = _context_items(result)
    owned = next(
        item
        for item in items
        if item["item_id"] == "quests:owned:character:hero"
    )
    window = next(item for item in items if item["kind"] == "quest_window")["payload"]

    assert len(owned["payload"]) == 50
    assert window == {
        "limit": 50,
        "total_count": 60,
        "returned_count": 50,
        "owned_total_count": 55,
        "local_unowned_total_count": 5,
        "truncated": True,
    }
    assert not any(item["item_id"] == "quests:active" for item in items)


def test_public_plan_and_context_reads_do_not_mutate_gameplay_state(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_quest(
        "c", "owned_remote", "Owned distant quest",
        owner_id="hero", region="far", objectives=["Reach Goal"],
    )
    before = _gameplay_snapshot(engine)
    rng_before = copy.deepcopy(engine.rng.getstate())
    with engine._db() as db:
        audit_before = int(
            db.execute("SELECT COUNT(*) FROM context_compile_receipts").fetchone()[0]
        )

    engine.resolve_turn(
        "c", mode="plan", actor_kind="character", actor_id="hero",
        enforce_pbem=True, intents=[],
    )
    engine.resolve_turn(
        "c", mode="context_only", actor_kind="character", actor_id="hero",
        enforce_pbem=True,
    )

    assert _gameplay_snapshot(engine) == before
    assert engine.rng.getstate() == rng_before
    with engine._db() as db:
        audit_after = int(
            db.execute("SELECT COUNT(*) FROM context_compile_receipts").fetchone()[0]
        )
    assert audit_after > audit_before
