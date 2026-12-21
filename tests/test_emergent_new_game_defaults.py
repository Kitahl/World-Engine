"""Exercise shipped defaults through the actual public save/bootstrap workflow."""
from __future__ import annotations

import importlib
import json

from world_engine import WorldEngine


def test_public_new_game_enables_funded_work_and_explicit_aging_without_touching_other_save(tmp_path, monkeypatch):
    api = importlib.import_module("app")
    path = tmp_path / "new-game.db"
    e = WorldEngine(path)
    monkeypatch.setattr(api, "engine", e)
    untouched = e.create_save_slot("Existing", idempotency_key="existing")
    e.upsert_location(untouched["campaign_id"], "home", "Home")
    e.upsert_character(untouched["campaign_id"], "existing_hero", "Existing hero", location="home")
    before = e.get_campaign(untouched["campaign_id"])
    created = api.resolve_turn(api.ResolveTurnRequest(mode="new_game", save_name="Living Coast", idempotency_key="living-new"))
    request = api.ResolveTurnRequest(
        mode="bootstrap", campaign_id=created["campaign_id"], save_slot_id=created["save_slot_id"],
        campaign_setup=api.CampaignBootstrapRequest(
            seed="living-public-defaults", namespace="living", title="Living Coast",
            player_name="Ada Reed", player_concept="level one courier", premise="Life in a coastal town",
            config=api.CampaignBootstrapConfig(location_count=3, faction_count=2, npcs_per_faction=2, resource_count=1, quest_count=1),
        ),
    )
    boot = api.resolve_turn(request)
    assert boot["status"] == "ready"
    cid = boot["campaign_id"]
    assert e.get_character(cid, boot["actor_id"])["level"] == 1
    with e._db() as db:
        cohorts = [dict(row) for row in db.execute("SELECT * FROM population_cohorts WHERE campaign_id=?", (cid,))]
        jobs = [dict(row) for row in db.execute("SELECT * FROM npc_jobs WHERE campaign_id=?", (cid,))]
        assert {row["age_band"] for row in cohorts} == {"child", "adult", "elder"}
        assert all(row["death_rate_annual"] > 0 for row in cohorts)
        assert all(row["next_cohort_id"] and row["transition_rate_annual"] > 0 for row in cohorts if row["age_band"] != "elder")
        assert jobs
        domains = {row[0] for row in db.execute("SELECT DISTINCT domain FROM civilization_scopes WHERE campaign_id=?", (cid,))}
        assert {"economy", "settlement", "society", "strategy", "research", "culture"} <= domains
        for job in jobs:
            metadata = json.loads(job["metadata_json"])
            terms = metadata["employment_terms"]
            assert metadata["advertisement"]["visibility"] == "public"
            payer = db.execute("SELECT amount FROM owner_balances WHERE campaign_id=? AND owner_kind=? AND owner_id=? AND currency_key=?",
                               (cid, terms["employer_kind"], terms["employer_id"], terms["currency_key"])).fetchone()
            assert payer is not None and payer["amount"] >= terms["wage_amount"]
            assert terms["wage_mode"] == "completed_shift"
            assert terms["shift_minutes"] == 480
        counts = tuple(db.execute(f"SELECT COUNT(*) FROM {table} WHERE campaign_id=?", (cid,)).fetchone()[0]
                       for table in ("npcs", "characters", "population_cohorts", "npc_jobs", "civilization_scopes"))
    replay = api.resolve_turn(request)
    assert replay["status"] == "ready"
    assert replay["idempotent_replay"] is True
    reopened = WorldEngine(path)
    monkeypatch.setattr(api, "engine", reopened)
    resume = api.resolve_turn(api.ResolveTurnRequest(mode="resume", save_slot_id=created["save_slot_id"]))
    assert resume["actor_id"] == boot["actor_id"]
    assert resume["campaign_id"] == cid
    with reopened._db() as db:
        assert counts == tuple(db.execute(f"SELECT COUNT(*) FROM {table} WHERE campaign_id=?", (cid,)).fetchone()[0]
                               for table in ("npcs", "characters", "population_cohorts", "npc_jobs", "civilization_scopes"))
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert reopened.get_campaign(untouched["campaign_id"]) == before
    assert reopened.get_character(untouched["campaign_id"], "existing_hero")["location"] == "home"
