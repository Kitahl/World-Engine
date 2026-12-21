"""Focused compatibility and normal-flow activation for living-world defaults."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from world_engine import WorldEngine
from world_engine.civilization_defaults import (
    CIVILIZATION_PROFILE,
    LEGACY_CIVILIZATION_PROFILE,
    new_game_civilization,
    normalize_civilization_profile,
)
from world_engine.item_defaults import (
    ITEM_PROFILE,
    LEGACY_ITEM_PROFILE,
    new_game_items,
    normalize_item_profile,
)
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.procedural import ProceduralWorldGenerator

START = datetime(1492, 1, 1, tzinfo=timezone.utc)
DEFAULT_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 1,
}
REPRESENTATIVE_CONFIG = {**DEFAULT_CONFIG, "npcs_per_faction": 4}


def _generate(config, civilization_profile, item_profile):
    return ProceduralWorldGenerator().generate(
        "probe",
        config,
        namespace="probe",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=civilization_profile,
        item_management_profile=item_profile,
    )["payload"]


def _stage(engine, batch_id, config, civilization_profile, item_profile):
    engine.stage_generated_world(
        "c",
        batch_id,
        "probe",
        config,
        namespace="probe",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=civilization_profile,
        item_management_profile=item_profile,
    )
    validation = engine.author_validate("c", batch_id)
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", batch_id, days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", batch_id)["status"] == "promoted"


def _inventory_totals(payload):
    totals = defaultdict(float)
    for row in payload["economy_inventories"]:
        totals[row["item_id"]] += float(row["qty"])
    return dict(totals)


def _balance_total(payload):
    return sum(float(row["amount"]) for row in payload["economy_balances"])


def test_profile_versions_are_preserved_and_current_preparation_conserves_resources():
    legacy_civ = {"contract": LEGACY_CIVILIZATION_PROFILE}
    legacy_items = {"contract": LEGACY_ITEM_PROFILE}
    assert new_game_civilization() == {"contract": CIVILIZATION_PROFILE}
    assert new_game_items() == {"contract": ITEM_PROFILE}
    assert normalize_civilization_profile(legacy_civ) == legacy_civ
    assert normalize_item_profile(legacy_items) == legacy_items

    legacy = _generate(REPRESENTATIVE_CONFIG, legacy_civ, legacy_items)
    current = _generate(
        REPRESENTATIVE_CONFIG, new_game_civilization(), new_game_items()
    )

    assert legacy["_generation"]["civilization_profile"] == legacy_civ
    assert legacy["_generation"]["item_management_profile"] == legacy_items
    assert all(
        row["state"]["civilization_profile"] == LEGACY_CIVILIZATION_PROFILE
        for row in legacy["locations"]
    )
    assert _inventory_totals(current) == _inventory_totals(legacy)
    assert _balance_total(current) == _balance_total(legacy)
    assert not any(
        row.get("owner_kind") == "npc" for row in legacy["economy_producers"]
    )
    current_stations = [
        row for row in current["economy_producers"]
        if row.get("owner_kind") == "npc"
    ]
    assert 1 <= len(current_stations) <= len(current["locations"])
    assert all(float(row["batches_per_day"]) == 0.0 for row in current_stations)
    legacy_recipe = next(
        row for row in legacy["recipes"]
        if row["output_item_id"].endswith("__item_provisions")
    )
    current_recipe = next(
        row for row in current["recipes"]
        if row["output_item_id"].endswith("__item_provisions")
    )
    assert "autonomous_crafting" not in legacy_recipe["metadata"]
    assert (
        current_recipe["metadata"]["autonomous_crafting"]["contract"]
        == "WE-AUTONOMOUS-CRAFTING-1.0"
    )


def test_legacy_profiles_promote_without_new_adapters_or_production_strategy(tmp_path):
    engine = WorldEngine(tmp_path / "legacy.sqlite3")
    engine.ensure_campaign("c", "Legacy profiles", START.isoformat())
    _stage(
        engine,
        "legacy",
        DEFAULT_CONFIG,
        {"contract": LEGACY_CIVILIZATION_PROFILE},
        {"contract": LEGACY_ITEM_PROFILE},
    )

    with engine._db() as db:
        policies = [
            engine._loads(row["policy_json"])
            for row in db.execute(
                "SELECT policy_json FROM civilization_scopes WHERE campaign_id='c'"
            )
        ]
        assert not any(
            set(policy) & {"infrastructure", "polity", "expansion"} for policy in policies
        )
        assert db.execute(
            "SELECT COUNT(*) FROM item_strategy_production_policies "
            "WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def test_current_generated_defaults_execute_real_station_road_and_polity(tmp_path):
    engine = WorldEngine(tmp_path / "current.sqlite3")
    engine.ensure_campaign("c", "Current profiles", START.isoformat())
    _stage(
        engine,
        "current",
        REPRESENTATIVE_CONFIG,
        new_game_civilization(),
        new_game_items(),
    )

    with engine._db() as db:
        wrappers = [
            (row["domain"], engine._loads(row["policy_json"]))
            for row in db.execute(
                """SELECT domain,policy_json FROM civilization_scopes
                   WHERE campaign_id='c'
                     AND (policy_json LIKE '%infrastructure%'
                          OR policy_json LIKE '%polity%')
                   ORDER BY domain,id"""
            )
        ]
        assert any(domain == "settlement" and set(policy) == {"infrastructure"}
                   for domain, policy in wrappers)
        assert any(domain == "strategy" and set(policy) == {"polity"}
                   for domain, policy in wrappers)
        expansion_rows = db.execute(
            "SELECT cadence_minutes,policy_json FROM civilization_scopes "
            "WHERE campaign_id='c' AND json_type(policy_json,'$.expansion')='object'"
        ).fetchall()
        assert len(expansion_rows) == REPRESENTATIVE_CONFIG["location_count"]
        assert all(row["cadence_minutes"] == 10080 for row in expansion_rows)
        assert all(not engine._loads(row["policy_json"])["expansion"].get("sites")
                   for row in expansion_rows)
        for row in expansion_rows:
            expansion_policy = engine._loads(row["policy_json"])["expansion"]
            viability = expansion_policy["viability"]
            assert viability["minimum_elapsed_days"] == 60
            assert viability["cooldown_days"] == 180
            assert viability["minimum_source_food_days"] == 7
            assert viability["minimum_usable_cells"] == 3
            assert viability["require_freshwater"] is True
            assert viability["construction_material"]["amount"] == 20
            assert set(expansion_policy["allowed_biomes"]) <= {"plains", "forest", "hills"}
        assert db.execute(
            "SELECT COUNT(*) FROM item_strategy_production_policies "
            "WHERE campaign_id='c'"
        ).fetchone()[0] >= 1

    advanced = engine.advance_world("c", 1440, "living defaults boundary")
    assert advanced["simulation"]["item_strategy_production_started"] >= 1

    with engine._db() as db:
        road = db.execute(
            """SELECT id,status,metadata_json FROM politics_projects WHERE campaign_id='c'
               AND project_kind='infrastructure.transport.v1'"""
        ).fetchone()
        assert road is not None and road["status"] == "active"
        original_road_id = road["id"]
        original_route_id = engine._loads(road["metadata_json"])[
            "civilization_infrastructure"]["contract"]["route"]["id"]
        commitments = db.execute(
            """SELECT resource_kind,amount,status FROM politics_commitments
               WHERE campaign_id='c' AND purpose_id=? ORDER BY resource_kind""",
            (road["id"],),
        ).fetchall()
        assert {row["resource_kind"] for row in commitments} == {
            "currency", "inventory", "labor"
        }
        assert all(float(row["amount"]) > 0 and row["status"] == "reserved"
                   for row in commitments)
        polity = db.execute(
            """SELECT faction_id,state_json FROM organization_profiles
               WHERE campaign_id='c' AND kind='polity' AND status='active'"""
        ).fetchone()
        assert polity is not None
        polity_state = engine._loads(polity["state_json"])["civilization_polity"]
        assert polity_state["minimum_treasury"] == 50.0
        assert db.execute(
            """SELECT COUNT(*) FROM organization_memberships
               WHERE campaign_id='c' AND faction_id=? AND status='active'""",
            (polity["faction_id"],),
        ).fetchone()[0] >= 2
        input_targets = db.execute(
            """SELECT COUNT(*) FROM item_logistics_targets
               WHERE campaign_id='c'
                 AND json_extract(state_json,'$.purpose')
                     ='autonomous_production_input'"""
        ).fetchone()[0]
        assert input_targets >= 1
        assert db.execute(
            """SELECT COUNT(*) FROM item_strategy_production_policies
               WHERE campaign_id='c' AND managed_rate>0"""
        ).fetchone()[0] >= 1

    engine.advance_world("c", 29 * 1440, "living defaults completion")
    with engine._db() as db:
        assert db.execute(
            """SELECT status FROM politics_projects WHERE campaign_id='c'
               AND project_kind='infrastructure.transport.v1' AND id=?""",
            (original_road_id,),
        ).fetchone()["status"] == "completed"
        assert db.execute(
            """SELECT COUNT(*) FROM spatial_routes WHERE campaign_id='c'
               AND route_id=?""", (original_route_id,),
        ).fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        founding_projects = db.execute(
            "SELECT status,metadata_json FROM politics_projects WHERE campaign_id='c' "
            "AND project_kind='settlement.founding.v1'"
        ).fetchall()
        # The prior demonstration expected new towns inside 30 days. Real
        # founding now requires at least 60 days plus funding/land viability.
        # Positive hardened founding is exercised by its dedicated scheduler test.
        assert not any(row["status"] == "completed" for row in founding_projects)
        # Services create child rooms on promotion and later construction
        # may add more. Every location must be an original town or its child.
        towns = {f"probe__location_{i:02d}"
                 for i in range(1, REPRESENTATIVE_CONFIG["location_count"] + 1)}
        locations = {row["id"]: engine._loads(row["state_json"]) for row in db.execute(
            "SELECT id,state_json FROM locations WHERE campaign_id='c'"
        )}
        assert towns == {key for key, state in locations.items() if "constructed_interior" not in state}
        for key in locations.keys() - towns:
            assert locations[key]["constructed_interior"]["parent_location_id"] in towns


def test_reopening_an_unprofiled_campaign_does_not_seed_defaults(tmp_path):
    path = tmp_path / "old-save.sqlite3"
    engine = WorldEngine(path)
    engine.ensure_campaign("old", "Old save", START.isoformat())
    engine.upsert_location("old", "home", "Home")
    engine.upsert_faction("old", "locals", "Locals")
    reopened = WorldEngine(path)

    with reopened._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM civilization_scopes WHERE campaign_id='old'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM item_strategy_production_policies "
            "WHERE campaign_id='old'"
        ).fetchone()[0] == 0
