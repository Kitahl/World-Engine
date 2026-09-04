"""Release-level multi-world and multi-character lifecycle qualification."""

from __future__ import annotations

import importlib
from datetime import datetime
from pathlib import Path

import pytest

from world_engine import WorldEngine


def test_three_public_games_resume_and_advance_without_cross_save_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "three-worlds.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    games: list[dict[str, object]] = []

    for index, archetype in enumerate(("courier", "guard", "herbalist"), start=1):
        created = api.resolve_turn(
            api.ResolveTurnRequest(
                mode="new_game",
                save_name=f"Release World {index}",
                idempotency_key=f"release-world-{index}",
            )
        )
        boot = api.resolve_turn(
            api.ResolveTurnRequest(
                mode="bootstrap",
                campaign_id=created["campaign_id"],
                save_slot_id=created["save_slot_id"],
                campaign_setup={
                    "seed": f"release-{archetype}-{index}",
                    "namespace": f"release_{archetype}_{index}",
                    "title": f"Release World {index}",
                    "player_name": f"Tester {index}",
                    "player_concept": f"random level 1 {archetype}",
                    "config": {
                        "location_count": 3,
                        "faction_count": 2,
                        "npcs_per_faction": 1,
                        "resource_count": 1,
                        "quest_count": 1,
                    },
                },
            )
        )
        assert boot["status"] == "ready"
        games.append(boot)

    listed = api.resolve_turn(api.ResolveTurnRequest(mode="campaigns"))
    assert listed["saves"]["count"] == 3
    assert len({str(game["campaign_id"]) for game in games}) == 3
    assert len({str(game["actor_id"]) for game in games}) == 3

    elapsed_minutes: list[int] = []
    for index, game in enumerate(games, start=1):
        resumed = api.resolve_turn(
            api.ResolveTurnRequest(
                mode="resume", save_slot_id=str(game["save_slot_id"])
            )
        )
        assert resumed["campaign_id"] == game["campaign_id"]
        assert resumed["actor_id"] == game["actor_id"]
        context = api.resolve_turn(
            api.ResolveTurnRequest.model_validate(resumed["next_request"])
        )
        assert context["mode"] == "context_only"
        before = datetime.fromisoformat(
            engine.get_campaign(str(game["campaign_id"]))["world_time"]
        )
        minutes = index * 10
        turn = api.resolve_turn(
            api.ResolveTurnRequest(
                mode="execute",
                campaign_id=str(game["campaign_id"]),
                actor_kind="character",
                actor_id=str(game["actor_id"]),
                player_text=f"I wait for {minutes} minutes.",
                intents=[
                    {
                        "intent_id": "wait",
                        "type": "advance_time",
                        "parameters": {"minutes": minutes},
                    }
                ],
                idempotency_key=f"release-wait-{index}",
            )
        )
        assert turn["status"] == "completed"
        after = datetime.fromisoformat(
            engine.get_campaign(str(game["campaign_id"]))["world_time"]
        )
        elapsed_minutes.append(int((after - before).total_seconds() // 60))

        own = engine.get_character(str(game["campaign_id"]), str(game["actor_id"]))
        assert own["level"] == 1
        for other in games:
            if other is game:
                continue
            with pytest.raises(KeyError):
                engine.get_character(
                    str(other["campaign_id"]), str(game["actor_id"])
                )

    assert elapsed_minutes == [10, 20, 30]
    with engine._db() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
