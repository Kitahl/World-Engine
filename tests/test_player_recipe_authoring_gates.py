"""Authored player recipes must reach the same eligibility gates as runtime."""
import copy
import math

import pytest

from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel


@pytest.fixture
def world(tmp_path):
    engine = WorldEngine(tmp_path / "recipe-authoring.sqlite3")
    engine.ensure_campaign("c", "Crafting")
    engine.ensure_campaign("other", "Other")
    engine.save_item_def("other", "foreign_tool", "Foreign tool")
    return engine


def _payload():
    return {
        "items": [{"id": name, "name": name} for name in ("ore", "blade", "hammer")],
        "recipes": [{
            "id": "blade_recipe", "kind": "smith", "inputs": {"ore": 2},
            "output_item_id": "blade", "output_qty": 1, "hours": 1,
            "station_tag": "forge", "skill": "smithing",
            "metadata": {"player_craftable": True, "required_tool_item_id": "hammer"},
        }],
    }


def test_real_authoring_promotes_station_tool_qualification_recipe(world):
    world.author_stage("c", "crafts", _payload(), mode="bootstrap")
    assert world.author_validate("c", "crafts")["valid"]
    assert world.author_dry_run("c", "crafts", days=1)["passed"]
    assert world.author_promote("c", "crafts")["status"] == "promoted"
    with world._db() as db:
        recipe = db.execute("SELECT * FROM recipes WHERE campaign_id='c' AND id='blade_recipe'").fetchone()
    assert recipe["station_tag"] == "forge"
    assert recipe["skill"] == "smithing"
    assert world._loads(recipe["metadata_json"])["required_tool_item_id"] == "hammer"


@pytest.mark.parametrize("field,value,path", [
    ("station_tag", " ", ".station_tag"),
    ("station_tag", "forge!", ".station_tag"),
    ("skill", "", ".skill"),
    ("skill", "smith ing", ".skill"),
    ("skill", True, ".skill"),
    ("tool", "missing", ".metadata.required_tool_item_id"),
    ("tool", "foreign_tool", ".metadata.required_tool_item_id"),
    ("tool", "ore", ".metadata.required_tool_item_id"),
    ("tool", None, ".metadata.required_tool_item_id"),
])
def test_authoring_rejects_malformed_or_foreign_crafting_reference(world, field, value, path):
    payload = copy.deepcopy(_payload())
    recipe = payload["recipes"][0]
    if field == "tool":
        recipe["metadata"]["required_tool_item_id"] = value
    else:
        recipe[field] = value
    result = AuthoringKernel(world).validate_payload("c", payload)
    assert not result["valid"]
    assert any(error["path"] == "recipes[0]" + path for error in result["errors"]), result


@pytest.mark.parametrize("quantity", [math.nan, math.inf, True])
def test_authoring_rejects_nonfinite_player_crafting_input_quantities(world, quantity):
    """Authoring must not promote recipes the runtime will always reject."""
    payload = _payload()
    payload["recipes"][0]["inputs"] = {"ore": quantity}

    result = AuthoringKernel(world).validate_payload("c", payload)

    assert not result["valid"]
    assert any(error["path"] == "recipes[0].inputs" for error in result["errors"]), result


@pytest.mark.parametrize("inputs", [[], "ore"])
def test_authoring_rejects_non_mapping_player_crafting_inputs(world, inputs):
    payload = _payload()
    payload["recipes"][0]["inputs"] = inputs

    result = AuthoringKernel(world).validate_payload("c", payload)

    assert not result["valid"]
    assert any(error["path"] == "recipes[0].inputs" for error in result["errors"]), result
