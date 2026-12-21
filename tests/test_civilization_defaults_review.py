"""Independent regression review for the optional civilization new-game profile."""
from __future__ import annotations

from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.civilization_culture import CivilizationCultureKernel
from world_engine.civilization_defaults import (
    CIVILIZATION_PROFILE,
    new_game_civilization,
)
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.procedural import ProceduralWorldGenerator

START = datetime(1492, 1, 1, tzinfo=timezone.utc)
CONFIG = {"location_count": 3, "faction_count": 2, "npcs_per_faction": 2, "resource_count": 6, "quest_count": 1}
SEED = "defaults-review"


def _stage(engine: WorldEngine, batch_id: str) -> None:
    engine.stage_generated_world(
        "c", batch_id, SEED, CONFIG, namespace="review",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
    )


def test_profile_prepares_public_state_before_digest_and_promotion(tmp_path) -> None:
    legacy = ProceduralWorldGenerator().generate("review", CONFIG)
    assert legacy == ProceduralWorldGenerator().generate("review", CONFIG, civilization_profile=None)
    generated = ProceduralWorldGenerator().generate(
        SEED, CONFIG, namespace="review", spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
    )["payload"]
    prepared = {
        row["id"]: row["state"]["public_affiliations"]["culture_affiliations"]
        for row in generated["population_cohorts"]
    }
    assert prepared and all(sum(shares.values()) == 1.0 for shares in prepared.values())
    assert all(item["metadata"]["food_unit_profile"] == CIVILIZATION_PROFILE for item in generated["items"] if item["id"].endswith(("__item_provisions", "__item_grain")))

    tampered = WorldEngine(tmp_path / "tampered.db")
    tampered.ensure_campaign("c", "Review", START.isoformat())
    _stage(tampered, "tampered")
    with tampered._write_db() as db:
        payload = tampered._loads(db.execute("SELECT payload_json FROM authoring_batches WHERE campaign_id='c' AND id='tampered'").fetchone()[0])
        payload["population_cohorts"][0]["state"]["public_affiliations"]["culture_affiliations"] = {"itinerant_trade_tradition": 1.0, "local_craft_tradition": 0.0}
        db.execute("UPDATE authoring_batches SET payload_json=? WHERE campaign_id='c' AND id='tampered'", (tampered._dumps(payload),))
    validation = tampered.author_validate("c", "tampered")
    assert not validation["valid"]
    assert any(item["path"] == "_generation.content_digest" for item in validation["errors"])

    engine = WorldEngine(tmp_path / "promoted.db")
    engine.ensure_campaign("c", "Review", START.isoformat())
    _stage(engine, "promoted")
    assert engine.author_validate("c", "promoted")["valid"]
    assert engine.author_dry_run("c", "promoted", days=1)["passed"]
    assert engine.author_promote("c", "promoted")["status"] == "promoted"
    with engine._db() as db:
        rows = db.execute("SELECT id,state_json FROM population_cohorts WHERE campaign_id='c' ORDER BY id").fetchall()
        actual = {row["id"]: engine._loads(row["state_json"])["public_affiliations"]["culture_affiliations"] for row in rows}
        culture_policies = [engine._loads(row[0]) for row in db.execute("SELECT policy_json FROM civilization_scopes WHERE campaign_id='c' AND domain='culture'").fetchall()]
    assert actual == prepared
    assert culture_policies
    for policy in culture_policies:
        CivilizationCultureKernel(engine)._policy(policy)


def test_generated_defaults_start_a_funded_project_and_record_real_labor_scarcity(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "boundary.db")
    engine.ensure_campaign("c", "Review", START.isoformat())
    _stage(engine, "boundary")
    assert engine.author_validate("c", "boundary")["valid"]
    assert engine.author_dry_run("c", "boundary", days=1)["passed"]
    engine.author_promote("c", "boundary")
    advanced = engine.advance_world("c", 1440, "defaults review boundary")
    assert advanced["simulation"]["civilization_executed"] > 0
    with engine._db() as db:
        settlement_rows = db.execute(
            """SELECT s.location_id,d.status,d.result_json FROM civilization_decisions d
               JOIN civilization_scopes s ON s.campaign_id=d.campaign_id AND s.id=d.scope_id
               WHERE d.campaign_id='c' AND s.domain='settlement'
               ORDER BY s.location_id"""
        ).fetchall()
        construction_projects = db.execute(
            """SELECT id,location_id,metadata_json FROM politics_projects
               WHERE campaign_id='c' AND project_kind='construction.v1' AND status='active'
               ORDER BY id"""
        ).fetchall()
        labor_commitments = db.execute(
            """SELECT location_id,amount,purpose_id FROM politics_commitments
               WHERE campaign_id='c' AND resource_kind='labor' AND status='reserved'
               ORDER BY location_id,purpose_id"""
        ).fetchall()
        non_settlement_blocks = db.execute(
            """SELECT s.domain,d.result_json FROM civilization_decisions d
               JOIN civilization_scopes s ON s.campaign_id=d.campaign_id AND s.id=d.scope_id
               WHERE d.campaign_id='c' AND s.domain!='settlement' AND d.status='blocked'
               ORDER BY s.domain,s.location_id"""
        ).fetchall()
        domains = {row[0] for row in db.execute("SELECT DISTINCT domain FROM civilization_scopes WHERE campaign_id='c'").fetchall()}
    assert len(construction_projects) == 1
    project = construction_projects[0]
    construction = engine._loads(project["metadata_json"])["construction"]
    assert construction["funding"]["municipal_budget"] is True
    started_location = project["location_id"]
    assert any(row["location_id"] == started_location and row["status"] == "executed" for row in settlement_rows)
    assert any(row["location_id"] == started_location and float(row["amount"]) == 4.0 for row in labor_commitments)
    blocked = [row for row in settlement_rows if row["status"] == "blocked"]
    assert blocked
    for row in blocked:
        receipt = engine._loads(row["result_json"])
        assert receipt["status"] == "blocked"
        assert receipt["reason"] == "no_executable_candidate"
        assert receipt["rejected_candidates"]
        assert {item["reason"] for item in receipt["rejected_candidates"]} == {"insufficient uncommitted labor: general"}
        assert row["location_id"] != started_location
        assert not any(commitment["location_id"] == row["location_id"] and commitment["purpose_id"].startswith("civproj:") for commitment in labor_commitments)
    assert not non_settlement_blocks, [
        (row["domain"], engine._loads(row["result_json"])) for row in non_settlement_blocks
    ]
    assert {"economy", "settlement", "society", "strategy", "research", "culture"} <= domains
