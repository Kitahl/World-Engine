from __future__ import annotations

import copy
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel
from world_engine.procedural import ProceduralWorldGenerator


SETTING = {
    "locations": [
        {
            "name": "Hidden Leaf Village",
            "description": "A shinobi village beneath the 火影岩 monument.",
        },
        {
            "name": "Land of Waves",
            "description": "An island community rebuilding around its great bridge.",
        },
    ],
    "factions": [
        {
            "name": "Leaf Shinobi",
            "description": "A village-led organization of shinobi teams and mentors.",
        }
    ],
    "npcs": [
        {
            "name": "Kakashi Hatake",
            "description": "A masked veteran responsible for a newly formed team.",
        }
    ],
}


def test_custom_setting_labels_flow_through_deterministic_generated_world() -> None:
    generator = ProceduralWorldGenerator()
    supplied = copy.deepcopy(SETTING)
    baseline = generator.generate(
        "fanfiction-seed",
        namespace="fanfic",
        spatial_spec={"mode": "original"},
    )
    first = generator.generate(
        "fanfiction-seed",
        namespace="fanfic",
        setting_spec=supplied,
        spatial_spec={"mode": "original"},
    )
    second = generator.generate(
        "fanfiction-seed",
        namespace="fanfic",
        setting_spec=copy.deepcopy(SETTING),
        spatial_spec={"mode": "original"},
    )

    assert supplied == SETTING
    assert first == second
    assert first["content_digest"] != baseline["content_digest"]
    payload = first["payload"]
    assert payload["world_bible"]["setting_spec"] == {
        "locations": SETTING["locations"],
        "factions": SETTING["factions"],
        "npcs": SETTING["npcs"],
    }

    assert payload["locations"][0]["name"] == "Hidden Leaf Village"
    assert payload["locations"][0]["description"] == SETTING["locations"][0]["description"]
    assert payload["locations"][1]["name"] == "Land of Waves"
    assert payload["spatial"]["places"][0]["name"] == "Hidden Leaf Village"
    assert (
        payload["spatial"]["places"][0]["description"]
        == SETTING["locations"][0]["description"]
    )
    assert payload["factions"][0]["name"] == "Leaf Shinobi"
    assert payload["factions"][0]["state"]["description"] == SETTING["factions"][0]["description"]
    assert payload["npcs"][0]["name"] == "Kakashi Hatake"
    assert payload["npcs"][0]["description"] == SETTING["npcs"][0]["description"]
    assert payload["economy_markets"][0]["name"] == "Hidden Leaf Village Market"
    assert payload["quests"][0]["title"] == "Road to Land of Waves"
    assert payload["quests"][0]["objectives"][0]["text"] == "Speak with Kakashi Hatake"

    assert [row["id"] for row in payload["locations"]] == [
        row["id"] for row in baseline["payload"]["locations"]
    ]
    assert [
        (row["from_id"], row["to_id"], row["travel_hours"])
        for row in payload["location_links"]
    ] == [
        (row["from_id"], row["to_id"], row["travel_hours"])
        for row in baseline["payload"]["location_links"]
    ]
    assert [
        (row["id"], row["region"], row["x"], row["y"], row["state"])
        for row in payload["locations"]
    ] == [
        (row["id"], row["region"], row["x"], row["y"], row["state"])
        for row in baseline["payload"]["locations"]
    ]
    assert [
        (
            row["id"],
            row["location"],
            row["faction_id"],
            row["hp"],
            row["max_hp"],
            row["ac"],
            row["attitude"],
            row["importance"],
            row["goals"],
        )
        for row in payload["npcs"]
    ] == [
        (
            row["id"],
            row["location"],
            row["faction_id"],
            row["hp"],
            row["max_hp"],
            row["ac"],
            row["attitude"],
            row["importance"],
            row["goals"],
        )
        for row in baseline["payload"]["npcs"]
    ]


@pytest.mark.parametrize(
    ("setting_spec", "error"),
    [
        ([], TypeError),
        ({"places": []}, ValueError),
        ({"locations": ()}, TypeError),
        ({"locations": ["not an object"]}, TypeError),
        ({"locations": [{"description": "missing name"}]}, ValueError),
        ({"locations": [{"name": "A", "region": "forbidden"}]}, ValueError),
        ({"locations": [{"name": 7}]}, TypeError),
        ({"locations": [{"name": "   "}]}, ValueError),
        ({"locations": [{"name": "A" * 121}]}, ValueError),
        ({"locations": [{"name": "A", "description": 7}]}, TypeError),
        ({"locations": [{"name": "A", "description": "   "}]}, ValueError),
        ({"locations": [{"name": "A", "description": "D" * 1001}]}, ValueError),
        (
            {"locations": [{"name": str(index)} for index in range(4)]},
            ValueError,
        ),
        (
            {"factions": [{"name": str(index)} for index in range(3)]},
            ValueError,
        ),
        (
            {"npcs": [{"name": str(index)} for index in range(3)]},
            ValueError,
        ),
    ],
)
def test_custom_setting_contract_rejects_unbounded_or_mechanical_input(
    setting_spec, error
) -> None:
    with pytest.raises(error):
        ProceduralWorldGenerator().generate(
            "bounded",
            {
                "location_count": 3,
                "faction_count": 2,
                "npcs_per_faction": 1,
            },
            setting_spec=setting_spec,
        )


def test_custom_setting_uses_character_not_byte_limits_and_partial_prefixes() -> None:
    generator = ProceduralWorldGenerator()
    baseline = generator.generate("unicode", namespace="unicode")
    generated = generator.generate(
        "unicode",
        namespace="unicode",
        setting_spec={
            "locations": [
                {
                    "name": "界" * 120,
                    "description": "里" * 1000,
                }
            ]
        },
    )

    payload = generated["payload"]
    normalized = payload["world_bible"]["setting_spec"]
    assert normalized["locations"][0]["name"] == "界" * 120
    assert normalized["factions"] == []
    assert normalized["npcs"] == []
    assert [row["name"] for row in payload["locations"][1:]] == [
        row["name"] for row in baseline["payload"]["locations"][1:]
    ]
    assert [row["name"] for row in payload["factions"]] == [
        row["name"] for row in baseline["payload"]["factions"]
    ]
    assert [row["name"] for row in payload["npcs"]] == [
        row["name"] for row in baseline["payload"]["npcs"]
    ]


def test_custom_setting_generation_stages_and_validates(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "custom-setting.sqlite3")
    engine.ensure_campaign("c", "Custom setting")
    generation = ProceduralWorldGenerator().generate(
        "custom-validation",
        namespace="custom",
        setting_spec=SETTING,
        spatial_spec={"mode": "original"},
    )

    AuthoringKernel(engine).stage_generated(
        "c",
        "custom-setting",
        generation,
        expected_revision=engine.get_campaign("c")["revision"],
    )
    validation = engine.author_validate("c", "custom-setting")

    assert validation["valid"], validation
    staged = AuthoringKernel(engine).get_batch("c", "custom-setting")["payload"]
    assert staged["world_bible"]["setting_spec"]["locations"][0]["name"] == (
        "Hidden Leaf Village"
    )
    assert staged["_generation"]["content_digest"] == generation["content_digest"]
