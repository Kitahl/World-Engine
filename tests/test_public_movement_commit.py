"""Public movement must recheck reachability in its committing transaction."""

# world_engine must initialize before pytest/sqlite imports.
from __future__ import annotations

from pathlib import Path

from world_engine.engine import WorldEngine


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Public movement", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "road", "Road")
    engine.save_location_link("c", "home", "road", travel_hours=1)
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.save_item_def("c", "ration", "Ration", base_price=1)
    engine.set_inventory_item("c", "character", "hero", "ration", 2)
    # One-time capability installation is not part of either assertion.
    engine.resolve_turn("c", mode="capabilities")
    return engine


def _public_move(engine: WorldEngine, *, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "move", "parameters": {"destination": "road"}}],
        enforce_pbem=True,
        idempotency_key=key,
    )


def test_public_move_commits_a_valid_reachable_journey(tmp_path: Path) -> None:
    engine = _world(tmp_path / "reachable.sqlite3")
    before = engine.get_campaign("c")

    result = _public_move(engine, key="reachable")

    assert result["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "road"
    assert engine.get_campaign("c")["world_time"] != before["world_time"]
    assert result["context_phase"] == "post_commit"
    assert result["context_packet"]["location_id"] == "road"
    actor = next(
        item["payload"]
        for item in result["context_packet"]["context"]["HOT"]
        if item["item_id"] == "actor:character:hero"
    )
    assert actor["location"] == "road"
    assert any(
        item["item_id"] == "player_scene:character:hero"
        and item["payload"]["location_id"] == "road"
        for item in result["context_packet"]["context"]["HOT"]
    )


def test_public_move_rechecks_link_after_preflight_before_commit(
    tmp_path: Path, monkeypatch
) -> None:
    engine = _world(tmp_path / "removed-after-preflight.sqlite3")
    before_campaign = engine.get_campaign("c")
    before_inventory = engine.get_inventory_items("c", "character", "hero")
    original_move = engine.move_actor

    def remove_edge_then_commit(*args, **kwargs):
        # This wrapper is reached only after the public PBEM preflight.  It
        # models another writer withdrawing the route before the provider's
        # own transaction begins.
        with engine._write_db() as db:
            db.execute(
                "DELETE FROM location_links WHERE campaign_id=? AND from_id=? AND to_id=?",
                ("c", "home", "road"),
            )
        return original_move(*args, **kwargs)

    monkeypatch.setattr(engine, "move_actor", remove_edge_then_commit)
    result = _public_move(engine, key="edge-removed")

    step = result["steps"][0]
    assert step["status"] == "failed"
    assert engine.get_character("c", "hero")["location"] == "home"
    assert engine.get_campaign("c")["world_time"] == before_campaign["world_time"]
    assert engine.get_inventory_items("c", "character", "hero") == before_inventory


def test_public_move_rechecks_active_combat_after_preflight_before_commit(
    tmp_path: Path, monkeypatch
) -> None:
    engine = _world(tmp_path / "combat-started-after-preflight.sqlite3")
    engine.upsert_npc("c", "guide", "Guide", location="home")
    before_campaign = engine.get_campaign("c")
    before_inventory = engine.get_inventory_items("c", "character", "hero")
    original_move = engine.move_actor

    def start_combat_then_commit(*args, **kwargs):
        # This wrapper runs after public PBEM preflight.  A combat that starts
        # between that read and provider commit must still make travel fail.
        engine.start_combat(
            "c", "fight", "home", [
                {"kind": "character", "id": "hero"},
                {"kind": "npc", "id": "guide"},
            ]
        )
        return original_move(*args, **kwargs)

    monkeypatch.setattr(engine, "move_actor", start_combat_then_commit)
    result = _public_move(engine, key="combat-started")

    step = result["steps"][0]
    assert step["status"] == "failed"
    assert step["error"]["code"] == "PBEM_WORLD_MOVE_NOT_ALLOWED_IN_COMBAT"
    assert engine.get_character("c", "hero")["location"] == "home"
    assert engine.get_campaign("c")["world_time"] == before_campaign["world_time"]
    assert engine.get_inventory_items("c", "character", "hero") == before_inventory


def test_trusted_move_keeps_teleport_semantics_without_opt_in(tmp_path: Path) -> None:
    engine = _world(tmp_path / "trusted-teleport.sqlite3")
    with engine._write_db() as db:
        db.execute(
            "DELETE FROM location_links WHERE campaign_id=? AND from_id=? AND to_id=?",
            ("c", "home", "road"),
        )

    engine.move_actor("c", "character", "hero", "road", "trusted relocation")

    assert engine.get_character("c", "hero")["location"] == "road"
