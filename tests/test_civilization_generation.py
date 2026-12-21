from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization_defaults import new_game_civilization
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.procedural import ProceduralWorldGenerator

CONFIG = {"location_count": 3, "faction_count": 2, "npcs_per_faction": 2,
          "resource_count": 6, "quest_count": 1}
START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def stage(e):
    return e.stage_generated_world("c", "civilization", "civilization-release-test", CONFIG,
        namespace="living", spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(), employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization())


def test_low_level_profile_omitted_preserves_output_and_profile_is_digest_bound():
    generator = ProceduralWorldGenerator()
    assert generator.generate("a", CONFIG) == generator.generate("a", CONFIG, civilization_profile=None)
    a = generator.generate("a", CONFIG, spatial_spec={"mode": "original"},
                           civilization_profile=new_game_civilization())
    b = generator.generate("a", CONFIG, spatial_spec={"mode": "original"},
                           civilization_profile=new_game_civilization())
    assert a == b
    assert a["payload"]["_generation"]["civilization_profile"] == new_game_civilization()
    assert len(a["payload"]["_generation"]["runtime"]["politics_controls"]) == 3
    with pytest.raises(ValueError, match="original"):
        generator.generate("a", CONFIG, civilization_profile=new_game_civilization())


@pytest.mark.parametrize("days", [7, 30])
def test_real_generated_week_selects_funds_completes_and_records_consequences(tmp_path, days):
    e = WorldEngine(tmp_path / "world.db")
    e.ensure_campaign("c", "Generated civilization", START.isoformat())
    e.set_simulation_seed("c", 985)
    stage(e)
    validation = e.author_validate("c", "civilization")
    assert validation["valid"], validation
    dry = e.author_dry_run("c", "civilization", days=1)
    assert dry["passed"], dry
    promotion = e.author_promote("c", "civilization")
    assert promotion["status"] == "promoted", promotion
    with e._db() as db:
        assert db.execute("SELECT COUNT(*) FROM civilization_scopes WHERE campaign_id='c'").fetchone()[0] >= 6
        assert db.execute("SELECT COUNT(*) FROM politics_territorial_control WHERE campaign_id='c'").fetchone()[0] == 3
        assert db.execute("SELECT COUNT(*) FROM civilization_decisions WHERE campaign_id='c'").fetchone()[0] == 0
        original_character = dict(db.execute("SELECT * FROM characters WHERE campaign_id='c'").fetchone())
    e.advance_world("c", days * 1440)
    with e._db() as db:
        rows = [dict(r) for r in db.execute("SELECT domain,status,COUNT(*) n FROM civilization_decisions d "
             "JOIN civilization_scopes s ON s.campaign_id=d.campaign_id AND s.id=d.scope_id "
             "WHERE d.campaign_id='c' GROUP BY domain,status")]
        failures = [dict(r) for r in db.execute("SELECT scope_id,result_json FROM civilization_decisions WHERE status='blocked' LIMIT 5")]
        assert any(r["domain"] == "economy" and r["status"] == "executed" and r["n"] >= 3 * days for r in rows), (rows, failures)
        assert any(r["domain"] == "settlement" and r["status"] == "executed" for r in rows), rows
        projects = [dict(r) for r in db.execute("SELECT id,status FROM politics_projects WHERE campaign_id='c'")]
        assert projects
        if days >= 9:
            assert any(r["status"] == "completed" for r in projects), projects
        if days >= 15:
            assert db.execute("SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'").fetchone()[0] >= 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT COUNT(*) FROM owner_balances WHERE amount < -0.000001").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM inventories WHERE qty < -0.000001").fetchone()[0] == 0
        player = dict(db.execute("SELECT * FROM characters WHERE campaign_id='c'").fetchone())
        for key in ("id", "location", "level", "hp", "inventory_json"):
            assert player[key] == original_character[key]
