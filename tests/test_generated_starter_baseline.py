"""Generated bootstrap keeps a neutral class baseline and real starter resources."""

from __future__ import annotations

from world_engine import WorldEngine
from world_engine.living_defaults import new_game_demographics
from world_engine.procedural import ProceduralWorldGenerator


def test_generated_bootstrap_seeds_classless_character_and_canonical_provisions(tmp_path):
    engine = WorldEngine(tmp_path / "starter-baseline.sqlite3")
    engine.ensure_campaign("c", "Starter Baseline")
    engine.set_simulation_seed("c", 1702)

    staged = engine.stage_generated_world(
        "c",
        "generated",
        "starter-baseline-seed",
        namespace="baseline",
        mode="bootstrap",
        expected_revision=engine.get_campaign("c")["revision"],
        demographic_profile=new_game_demographics(),
    )
    payload = staged["generation"]["payload"]
    character = payload["characters"][0]
    character_id = character["id"]
    provisions_id = "baseline__item_provisions"

    assert character["notes"]["mechanical_baseline"] == "classless"
    assert "class_id" not in character
    assert "inventory" not in character
    assert [
        row for row in payload["economy_inventories"]
        if row["owner_kind"] == "character" and row["owner_id"] == character_id
    ] == [{
        "owner_kind": "character",
        "owner_id": character_id,
        "item_id": provisions_id,
        "qty": 3.0,
        "metadata": {
            "generated_namespace": "baseline",
            "starter_resource": True,
        },
    }]

    validation = engine.author_validate("c", "generated")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "generated", days=1)
    assert dry_run["passed"], dry_run
    promoted = engine.author_promote("c", "generated")
    assert promoted["status"] == "promoted"

    sheet = engine.get_character_sheet("c", character_id)
    assert "class_id" not in sheet
    assert sheet["notes"]["mechanical_baseline"] == "classless"
    assert sheet["inventory_ledger"] == [{
        "item_id": provisions_id,
        "qty": 3.0,
        "metadata": {
            "generated_namespace": "baseline",
            "starter_resource": True,
        },
    }]


def test_low_level_wegen_2_default_does_not_receive_current_starter_package():
    payload = ProceduralWorldGenerator().generate(
        "starter-baseline-legacy", namespace="baseline"
    )["payload"]
    character = payload["characters"][0]

    assert "mechanical_baseline" not in character["notes"]
    assert not [
        row for row in payload["economy_inventories"]
        if row["owner_kind"] == "character" and row["owner_id"] == character["id"]
    ]
