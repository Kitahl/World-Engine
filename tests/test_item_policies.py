"""Focused later-run coverage for recurring item-policy ownership."""

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.item_policies import ItemPolicyKernel, prepare_item_policy_schema_db
from world_engine.simulation import SimulationKernel

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
PROFILE = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"hands": 2},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["consumable"]},
}
OPTION = {"item_id": "bread", "need": "hunger", "min_need": 70,
          "quantity": 1, "relief": 20, "utility": 5}


def _world(tmp_path):
    engine = WorldEngine(tmp_path / "policies.sqlite3")
    engine.ensure_campaign("c", "Policies", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_npc("c", "ada", "Ada", location="home", hp=5, max_hp=5)
    engine.upsert_character("c", "hero", "Hero", location="home", hp=5, max_hp=5)
    engine.save_item_def("c", "bread", "Bread", tags=["consumable"])
    engine.set_inventory_item("c", "npc", "ada", "bread", 2)
    SimulationKernel(engine).save_need("c", "ada", "hunger", 80, baseline=80)
    with engine._write_db() as db:
        prepare_item_policy_schema_db(db)
    return engine


def test_due_policy_registers_one_idempotent_episode_and_never_controls_player(tmp_path):
    engine = _world(tmp_path)
    kernel = ItemPolicyKernel(engine)
    kernel.configure_actor_profile("c", "npc", "ada", **PROFILE)
    kernel.configure_actor_profile("c", "character", "hero", **PROFILE)
    policy = kernel.configure("c", "ada_hunger", "ada", need="hunger", options=[OPTION])
    due = datetime.fromisoformat(policy["next_due_world_time"])

    with engine._write_db() as db:
        result = kernel.advance_db(db, "c", due, revision=1)
        episode = db.execute("SELECT * FROM item_policy_episodes WHERE campaign_id='c'").fetchone()
        assert result["registered"] == 1
        assert episode["npc_id"] == "ada"
        assert episode["status"] == "registered"
        assert db.execute("SELECT COUNT(*) FROM item_policy_episodes WHERE campaign_id='c'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c' AND actor_id='hero'").fetchone()[0] == 0


def test_missing_profile_rejects_policy_and_stock_retry_reuses_episode_identity(tmp_path):
    engine = _world(tmp_path)
    kernel = ItemPolicyKernel(engine)
    with pytest.raises(ValueError, match="explicit actor profile"):
        kernel.configure("c", "ada_hunger", "ada", need="hunger", options=[OPTION])
    kernel.configure_actor_profile("c", "npc", "ada", **PROFILE)
    engine.set_inventory_item("c", "npc", "ada", "bread", 0)
    policy = kernel.configure("c", "ada_hunger", "ada", need="hunger", options=[OPTION])
    first_due = datetime.fromisoformat(policy["next_due_world_time"])
    with engine._write_db() as db:
        first = kernel.advance_db(db, "c", first_due, revision=1)
        episode = db.execute("SELECT generation,request_id,status FROM item_policy_episodes WHERE campaign_id='c'").fetchone()
        assert first["blocked_stock"] == 1
    engine.set_inventory_item("c", "npc", "ada", "bread", 1)
    with engine._write_db() as db:
        second = kernel.advance_db(db, "c", first_due + timedelta(days=1), revision=2)
        retried = db.execute("SELECT generation,request_id,status FROM item_policy_episodes WHERE campaign_id='c'").fetchone()
        assert second["registered"] == 1
        assert dict(retried)["generation"] == dict(episode)["generation"]
        assert dict(retried)["request_id"] == dict(episode)["request_id"]


def test_dead_npc_disables_policy_and_cancels_open_episode(tmp_path):
    engine = _world(tmp_path)
    kernel = ItemPolicyKernel(engine)
    kernel.configure_actor_profile("c", "npc", "ada", **PROFILE)
    policy = kernel.configure("c", "ada_hunger", "ada", need="hunger", options=[OPTION])
    due = datetime.fromisoformat(policy["next_due_world_time"])
    engine.set_actor_status("c", "npc", "ada", "dead", reason="policy death")
    with engine._write_db() as db:
        result = kernel.advance_db(db, "c", due, revision=1)
        stored = db.execute("SELECT enabled FROM item_need_policies WHERE campaign_id='c' AND id='ada_hunger'").fetchone()
        assert result["disabled_dead"] == 1
        assert stored["enabled"] == 0


def test_post_agency_reconciliation_rearms_only_from_committed_low_need(tmp_path):
    engine = _world(tmp_path)
    kernel = ItemPolicyKernel(engine)
    kernel.configure_actor_profile("c", "npc", "ada", **PROFILE)
    policy = kernel.configure("c", "ada_hunger", "ada", need="hunger", options=[OPTION])
    due = datetime.fromisoformat(policy["next_due_world_time"])
    with engine._write_db() as db:
        kernel.advance_db(db, "c", due, revision=1)
        episode = db.execute("SELECT goal_id FROM item_policy_episodes WHERE campaign_id='c'").fetchone()
        db.execute("UPDATE agency_goals SET status='completed' WHERE campaign_id='c' AND id=?", (episode["goal_id"],))
        db.execute("UPDATE npc_needs SET value=20 WHERE campaign_id='c' AND npc_id='ada' AND need='hunger'")
        result = kernel.after_agency_db(db, "c", due, revision=1)
        armed = db.execute("SELECT armed FROM item_need_policies WHERE campaign_id='c' AND id='ada_hunger'").fetchone()
        goals = db.execute("SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'").fetchone()

        assert result["completed"] == 1
        assert result["rearmed"] == 1
        assert armed["armed"] == 1
        assert goals[0] == 1


def test_same_boundary_can_be_drained_in_bounded_batches(tmp_path):
    engine = _world(tmp_path)
    engine.upsert_npc("c", "bea", "Bea", location="home", hp=5, max_hp=5)
    engine.set_inventory_item("c", "npc", "bea", "bread", 2)
    SimulationKernel(engine).save_need("c", "bea", "hunger", 80, baseline=80)
    kernel = ItemPolicyKernel(engine)
    for npc_id in ("ada", "bea"):
        kernel.configure_actor_profile("c", "npc", npc_id, **PROFILE)
        kernel.configure("c", f"{npc_id}_hunger", npc_id, need="hunger", options=[OPTION])
    with engine._write_db() as db:
        first_due = datetime.fromisoformat(db.execute(
            "SELECT MIN(next_due_world_time) FROM item_need_policies WHERE campaign_id='c'"
        ).fetchone()[0])
        first = kernel.advance_db(db, "c", first_due, revision=1, limit=1)
        second = kernel.advance_db(db, "c", first_due, revision=1, limit=1)

        assert first["examined"] == 1
        assert first["remaining_due"] == 1
        assert second["examined"] == 1
        assert second["remaining_due"] == 0
