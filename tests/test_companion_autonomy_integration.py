"""Disposable-db qualification for opt-in companion autonomy."""
from __future__ import annotations

from world_engine import WorldEngine
from world_engine.npc_life import NpcLifeKernel
from world_engine.player_companions import PlayerCompanionKernel


def _turn(engine: WorldEngine, capability: str, parameters: dict, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def test_public_recruitment_snapshots_opt_in_and_elapsed_review_withdraws(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "companion-autonomy.sqlite3")
    engine.ensure_campaign("c", "Companion autonomy", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location="square"
    )
    engine.upsert_npc(
        "c",
        "guide",
        "Guide",
        hp=10,
        max_hp=10,
        location="square",
        stats={
            "companion_offer": {
                "version": 2,
                "willing": True,
                "fee": 0,
                "currency_key": "gold",
                "autonomy_policy": {
                    "version": 1,
                    "review_interval_hours": 24,
                    "join_min_score": -20,
                    "stay_min_score": -40,
                },
            }
        },
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )

    recruited = _turn(
        engine,
        "player.companions.interact",
        {"action": "recruit", "npc_id": "guide"},
        "recruit-guide",
    )
    assert recruited["status"] == "completed", recruited
    assert recruited["steps"][0]["result"]["consent_terms"] == {
        "version": 1,
        "review_interval_hours": 24,
        "join_min_score": -20,
        "stay_min_score": -40,
        "formula": "relationship_need_memory_v1",
    }
    with engine._db() as db:
        assert NpcLifeKernel(engine).has_job_activity_db(db, "c") is True
        snapshot = db.execute(
            """SELECT consent_terms_json,last_autonomy_review_world_time
                 FROM player_companion_contracts
                WHERE campaign_id='c' AND npc_id='guide'"""
        ).fetchone()
        assert engine._loads(snapshot["consent_terms_json"])["stay_min_score"] == -40
        assert snapshot["last_autonomy_review_world_time"] is None

    for index in range(5):
        social = _turn(
            engine,
            "player.social.interact",
            {"action": "attempt", "npc_id": "guide", "approach": "insult"},
            f"insult-{index}",
        )
        assert social["status"] == "completed", social

    # Reading options/status cannot perform the elapsed consent review.
    before_elapsed = PlayerCompanionKernel(engine).status_for_actor("c", "hero")
    assert [row["npc_id"] for row in before_elapsed["companions"]] == ["guide"]
    assert before_elapsed["recent_withdrawals"] == []

    # Reviews run on the existing daily owner boundary. Recruitment happened
    # after midnight, so the first midnight is slightly before the 24-hour
    # consent interval and the following boundary is the first due review.
    engine.advance_world("c", 2 * 24 * 60, "companion consent review")

    status = PlayerCompanionKernel(engine).status_for_actor("c", "hero")
    assert status["companions"] == []
    assert len(status["recent_withdrawals"]) == 1
    withdrawal = status["recent_withdrawals"][0]
    assert (withdrawal["npc_id"], withdrawal["reason_band"]) == (
        "guide",
        "adverse_history",
    )
    assert withdrawal["ended_world_time"] == "2020-01-03T00:00:00+00:00"
    with engine._db() as db:
        row = db.execute(
            """SELECT status,pause_reason,consent_terms_json
                 FROM player_companion_contracts
                WHERE campaign_id='c' AND npc_id='guide'"""
        ).fetchone()
        assert (row["status"], row["pause_reason"]) == (
            "dismissed",
            "npc_withdrew:adverse_history",
        )
        assert engine._loads(row["consent_terms_json"])["version"] == 1
        memories = engine._loads(
            db.execute(
                "SELECT memory_json FROM npcs WHERE campaign_id='c' AND id='guide'"
            ).fetchone()["memory_json"]
        )
        assert len(
            [item for item in memories if item.get("kind") == "player_social_attempt"]
        ) == 5
