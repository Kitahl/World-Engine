"""Public lifecycle evidence for interruptible character construction work."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.player_construction import PlayerConstructionKernel
from world_engine.politics import PoliticsKernel
from world_engine.world_systems import WorldSystemsKernel


START = datetime(1492, 1, 1, 8, tzinfo=timezone.utc)


def _turn(engine: WorldEngine, capability: str, parameters: dict, key: str, *, mode: str = "execute") -> dict:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode=mode,
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )
    assert result["status"] in {"completed", "planned"}, result["steps"][0].get("error")
    return result


def _world(tmp_path: object) -> tuple[WorldEngine, str]:
    engine = WorldEngine(tmp_path / "activity-lifecycle.sqlite3")
    engine.ensure_campaign("c", "Activity lifecycle", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "sponsor", "Sponsor")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "wood", "Wood", base_price=2, tags=["resource"])
    WorldSystemsKernel(engine).save_map(
        "c", "town-grid", "Town", scope_type="location", scope_id="town",
        bounds={"min_x": 0, "max_x": 9, "min_y": 0, "max_y": 9, "min_z": 0, "max_z": 0},
    )
    settlement = Settlement(
        width=100, height=100, name="Town", footprint=[(0, 0), (20, 0), (20, 20), (0, 20)],
        wards=[Ward(id=1, polygon=[(0, 0), (20, 0), (20, 20), (0, 20)], center=(10, 10), name="Town", kind="residential")],
    )
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO spatial_atlases(campaign_id,atlas_id,contract_version,mode,name,width_units,height_units,miles_per_unit,bounds_json,terrain_json,features_json,provenance_json,semantic_digest,created_at,updated_at)
               VALUES('c','atlas','WESPACE-1.0','original','Atlas',10,10,1,'{}','{}','[]','{}','fixture',?,?)""",
            (now, now),
        )
        db.execute(
            """INSERT INTO spatial_local_maps(campaign_id,map_id,atlas_id,location_id,width_units,height_units,settlement_json,metadata_json,updated_at)
               VALUES('c','local:town','atlas','town',100,100,?,?,?)""",
            (json.dumps(settlement.to_dict(), sort_keys=True), "{}", now),
        )
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 50)
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", "character", "hero", "wood", 4)
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        politics.set_control_db(db, "c", "town", "sponsor", reason="fixture", revision=engine._next_revision(db, "c"), when=START)
        PlayerConstructionKernel(engine).issue_right_db(
            db, "c", "hero", right_id="right", sponsor_faction_id="sponsor", location_id="town",
            blueprint={
                "id": "shed", "name": "Shed",
                "requirements": [{"kind": "currency", "key": "gp", "amount": 10}, {"kind": "inventory", "key": "wood", "amount": 4}],
                "work_required": 2, "work_session_minutes": 120, "work_per_session": 1,
            },
            construction={
                "map_id": "local:town", "ward_id": 1, "footprint": [[1, 1], [4, 1], [4, 4], [1, 4]],
                "physical": {"map_id": "town-grid", "x": 2, "y": 2, "z": 0, "terrain": "shed", "terrain_hp": 20, "material_id": "wood"},
                "service": {"kind": "storage", "name": "Shed", "capacity": 1},
            },
            revision=engine._next_revision(db, "c"), expires_world_time=START + timedelta(days=1),
        )
    # The actual simulation scheduler, not a patched clock, produces a visible
    # interruption at every real hour boundary.
    engine.save_simulation_rule(
        "c", "interrupt", "chance", cadence="hour", params={
            "p": 1.0, "event_type": "work_bell", "summary": "Work bell",
            "location_id": "town", "payload": {"interrupts_activity": True, "visibility": "public"},
        },
    )
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True, pbem_policy_enabled=False)
    quote = _turn(engine, "player.construction.interact", {"action": "quote", "right_id": "right", "blueprint_id": "shed"}, "quote")
    started = _turn(engine, "player.construction.interact", {"action": "start", "right_id": "right", "blueprint_id": "shed", "quote_id": quote["steps"][0]["result"]["quote_id"]}, "start")
    return engine, started["steps"][0]["result"]["structure"]["structure_id"]


def test_public_construction_cancel_reopens_from_project_progress_without_reusing_terminal_activity(tmp_path) -> None:
    engine, structure_id = _world(tmp_path)
    first = _turn(engine, "player.construction.interact", {"action": "work", "structure_id": structure_id}, "first-work")
    first_step = first["steps"][0]
    assert first_step["result"]["activity"]["status"] == "interrupted"
    assert first_step["result"]["applied_minutes"] == 60
    assert first_step["result"]["structure"]["progress"] == 0.5
    activity_id = first_step["result"]["activity"]["id"]

    before_cancel = engine.get_campaign("c")
    cancelled = _turn(engine, "world.advance", {"minutes": 0, "activity_id": activity_id}, "cancel-work")
    assert cancelled["steps"][0]["result"]["activity"]["status"] == "cancelled"
    assert engine.get_campaign("c") == before_cancel

    reopened = WorldEngine(engine.db_path)
    second = _turn(reopened, "player.construction.interact", {"action": "work", "structure_id": structure_id}, "reopen-work")
    assert second["steps"][0]["result"]["activity"]["status"] == "interrupted"
    assert second["steps"][0]["action_time"]["planned_minutes"] == 120
    assert second["steps"][0]["result"]["applied_minutes"] == 60
    assert second["steps"][0]["result"]["structure"]["progress"] == 1.0
    resumed = _turn(reopened, "player.construction.interact", {"action": "work", "structure_id": structure_id}, "resume-work")
    assert resumed["steps"][0]["result"]["applied_minutes"] == 60
    assert resumed["steps"][0]["result"]["structure"]["progress"] == 1.5
    finished = _turn(reopened, "player.construction.interact", {"action": "work", "structure_id": structure_id}, "finish-work")
    assert finished["steps"][0]["result"]["applied_minutes"] == 60
    assert finished["steps"][0]["result"]["structure"]["status"] == "completed"
    assert finished["steps"][0]["result"]["structure"]["progress"] == 2.0
    assert finished["steps"][0]["result"]["activity"]["status"] == "completed"
    assert "next_intent" not in finished["steps"][0]["result"]
    assert reopened.get_campaign("c")["world_time"] == (START + timedelta(minutes=240)).isoformat()

    replay = _turn(reopened, "player.construction.interact", {"action": "work", "structure_id": structure_id}, "finish-work")
    assert replay["idempotent_replay"]
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(*) FROM ownership WHERE campaign_id='c' AND asset_kind='player_structure'").fetchone()[0] == 1
        local = db.execute(
            "SELECT metadata_json FROM spatial_local_maps WHERE campaign_id='c' AND map_id='local:town'"
        ).fetchone()
        receipts = reopened._loads(local["metadata_json"])["construction_receipts"]
        assert len(receipts) == 1
        assert next(iter(receipts.values()))["project_id"] == finished["steps"][0]["result"]["structure"]["project_id"]
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c' AND id LIKE 'player-construction-interior:%'").fetchone()[0] == 1


def test_public_job_interrupts_and_resumes_the_exact_residual_with_one_payment(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "job-activity-lifecycle.sqlite3")
    engine.ensure_campaign("c", "Job activity lifecycle", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "location", "town", "gp", 20)
    NpcLifeKernel(engine).create_job(
        "c", "job", "labor", "Public labor", location_id="town", metadata={
            "advertisement": {"visibility": "public"},
            "employment_terms": {
                "employer_kind": "location", "employer_id": "town", "currency_key": "gp",
                "wage_amount": 2, "shift_minutes": 120, "wage_mode": "completed_shift", "max_commute_hours": 0,
            },
        },
    )
    engine.save_simulation_rule(
        "c", "interrupt", "chance", cadence="hour", params={
            "p": 1.0, "event_type": "work_bell", "summary": "Work bell", "location_id": "town",
            "payload": {"interrupts_activity": True, "visibility": "public"},
        },
    )
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True, pbem_policy_enabled=False)

    first = _turn(engine, "institutions.interact", {"action": "work_shift", "job_id": "job"}, "job-work")
    first_step = first["steps"][0]
    assert first_step["result"]["shift"]["status"] == "interrupted"
    assert first_step["result"]["activity"]["remaining_minutes"] == 60
    assert first_step["action_time"]["applied_minutes"] == 60
    shift_id = first_step["result"]["shift"]["shift_id"]

    reopened = WorldEngine(engine.db_path)
    resumed = _turn(reopened, "institutions.interact", {"action": "resume_work_shift", "shift_id": shift_id}, "job-resume")
    resumed_step = resumed["steps"][0]
    assert resumed_step["result"]["shift"]["status"] == "completed"
    assert resumed_step["result"]["applied_minutes"] == 60
    assert resumed_step["action_time"]["planned_minutes"] == 60
    assert reopened.get_campaign("c")["world_time"] == (START + timedelta(minutes=120)).isoformat()

    replay = _turn(reopened, "institutions.interact", {"action": "resume_work_shift", "shift_id": shift_id}, "job-resume")
    assert replay["idempotent_replay"]
    with reopened._db() as db:
        economy = EconomyKernel(reopened)
        assert economy._balance_db(db, "c", "character", "hero", "gp") == 2
        assert economy._balance_db(db, "c", "location", "town", "gp") == 18
        assert db.execute("SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='player_employment_payment'").fetchone()[0] == 1
