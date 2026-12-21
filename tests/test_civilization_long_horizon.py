from __future__ import annotations

import random
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization_defaults import new_game_civilization
from world_engine.living_defaults import new_game_demographics, new_game_employment

CONFIG = {"location_count": 3, "faction_count": 2, "npcs_per_faction": 2,
          "resource_count": 6, "quest_count": 1}


def _world(path, config=None):
    e = WorldEngine(path)
    e.ensure_campaign("c", "Causal civilization", datetime(1492, 1, 1, tzinfo=timezone.utc).isoformat())
    e.set_simulation_seed("c", 985)
    e.stage_generated_world("c", "start", "civilization-release-test", config or CONFIG,
        namespace="living", spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(), employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization())
    assert e.author_validate("c", "start")["valid"]
    assert e.author_dry_run("c", "start", days=1)["passed"]
    assert e.author_promote("c", "start")["status"] == "promoted"
    return e


def _canonical(e):
    # Compare gameplay values, not API revision or wall-clock audit timestamps.
    selections = {
        "campaigns": "id,world_time",
        "npcs": "id,hp,status,location",
        "characters": "id,hp,status,location,level,inventory_json",
        "population_state": "location_id,population",
        "population_cohorts": "id,location_id,species,culture,age_band,count,health,wealth,state_json",
        "inventories": "owner_kind,owner_id,item_id,qty",
        "owner_balances": "owner_kind,owner_id,currency_key,amount",
        "politics_projects": "id,owner_faction_id,location_id,status,progress,work_required,started_world_time,completed_world_time",
        "politics_proposals": "id,proposer_faction_id,recipient_faction_id,status,terms_json",
        "economy_shipments": "id,from_location_id,to_location_id,item_id,qty,status,depart_world_time,eta_world_time",
        "civilization_scopes": "id,generation,next_due_world_time,last_decision_world_time",
        "civilization_decisions": "decision_key,scope_id,world_time,status,candidate_json",
        "civilization_adoptions": "scope_id,program_id,research_project_id",
    }
    result = {}
    with e._db() as db:
        for table, fields in selections.items():
            where = "id='c'" if table == "campaigns" else "campaign_id='c'"
            records = db.execute(f"SELECT {fields} FROM {table} WHERE {where}").fetchall()
            result[table] = sorted(tuple(round(v, 8) if isinstance(v, float) else v for v in row) for row in records)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    return result


@pytest.mark.parametrize("days", [7, 30])
def test_generated_civilization_whole_vs_irregular_chunks_and_reopen(tmp_path, days):
    whole = _world(tmp_path / "whole.db")
    chunked = _world(tmp_path / "chunked.db")
    started = time.perf_counter()
    whole.advance_world("c", days * 1440)
    whole_seconds = time.perf_counter() - started
    remaining = days * 1440
    rng = random.Random(843)
    chunks = 0
    started = time.perf_counter()
    while remaining:
        minutes = min(remaining, rng.choice((17, 1439, 1560, 2880, 731)))
        chunked.advance_world("c", minutes)
        remaining -= minutes
        chunks += 1
        if chunks == 3:
            chunked = WorldEngine(tmp_path / "chunked.db")
    chunked_seconds = time.perf_counter() - started
    a, b = _canonical(whole), _canonical(chunked)
    for domain in a:
        assert a[domain] == b[domain], (domain, a[domain], b[domain])
    print({"days": days, "whole_seconds": whole_seconds, "chunks": chunks,
           "chunked_seconds": chunked_seconds, "decision_receipts": len(a["civilization_decisions"])})


def test_represented_population_does_not_create_person_rows(tmp_path):
    e = _world(tmp_path / "aggregate.db")
    with e._write_db() as db:
        before_npcs = db.execute("SELECT COUNT(*) FROM npcs").fetchone()[0]
        before_cohorts = db.execute("SELECT COUNT(*) FROM population_cohorts").fetchone()[0]
        # Extreme-density scenario; shortage and migration remain real. Do not
        # grant matching free food/housing just to make this fixture green.
        db.execute("UPDATE population_cohorts SET count=count*10000 WHERE campaign_id='c'")
    started = time.perf_counter()
    e.advance_world("c", 7 * 1440)
    elapsed = time.perf_counter() - started
    with e._db() as db:
        after_npcs = db.execute("SELECT COUNT(*) FROM npcs").fetchone()[0]
        after_cohorts = db.execute("SELECT COUNT(*) FROM population_cohorts").fetchone()[0]
        people = db.execute("SELECT SUM(count) FROM population_cohorts").fetchone()[0]
        assert after_npcs == before_npcs
        # Migration can form aggregate destination cohorts; it cannot expand
        # represented population into millions of entity records.
        assert after_cohorts <= before_cohorts * CONFIG["location_count"] * 3
        assert db.execute("SELECT COUNT(*) FROM inventories WHERE qty < -0.000001").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM owner_balances WHERE amount < -0.000001").fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    print({"scenario": "10000x_cohort_count", "seconds": elapsed, "people": people,
           "named_npcs": after_npcs, "aggregate_cohorts": after_cohorts})


def test_twenty_settlement_week_drains_multiple_scope_batches(tmp_path):
    e = _world(tmp_path / "twenty-towns.db", {**CONFIG, "location_count": 20, "faction_count": 4})
    end = datetime(1492, 1, 8, tzinfo=timezone.utc)
    with e._db() as db:
        rows = db.execute(
            "SELECT next_due_world_time,cadence_minutes FROM civilization_scopes WHERE enabled=1"
        ).fetchall()
        scopes = len(rows)
        assert scopes > 64
    expected_by_boundary = Counter()
    for row in rows:
        due = datetime.fromisoformat(row["next_due_world_time"])
        cadence = timedelta(minutes=int(row["cadence_minutes"]))
        while due <= end:
            expected_by_boundary[due.isoformat()] += 1
            due += cadence
    assert max(expected_by_boundary.values()) > 64
    started = time.perf_counter()
    e.advance_world("c", 7 * 1440)
    elapsed = time.perf_counter() - started
    with e._db() as db:
        decisions = db.execute("SELECT COUNT(*) FROM civilization_decisions").fetchone()[0]
        actual_by_boundary = dict(db.execute(
            "SELECT world_time,COUNT(*) FROM civilization_decisions GROUP BY world_time"
        ).fetchall())
        assert actual_by_boundary == dict(expected_by_boundary)
        assert decisions == sum(expected_by_boundary.values())
        assert db.execute("SELECT COUNT(*) FROM civilization_scopes WHERE next_due_world_time <= "
                          "(SELECT world_time FROM campaigns WHERE id='c')").fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    print({"scenario": "twenty_settlements_week", "seconds": elapsed,
           "enabled_scopes": scopes, "decision_receipts": decisions})
