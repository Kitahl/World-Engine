"""Regression coverage for the release qualification's quest-following policy."""

from __future__ import annotations

import json

from scripts.headless_life_qualification_v540 import _select_playable_generated_quest


class _Routes:
    def route_locations(self, campaign_id: str, origin: str, destination: str):
        assert campaign_id == "c"
        assert origin == "start"
        return {
            "from": origin,
            "to": destination,
            "reachable": True,
            "travel_hours": {"quest_a_place": 426.0, "quest_b_place": 224.0}[destination],
            "path": [origin, "junction", destination],
        }


def test_qualification_follows_one_quest_instead_of_mixing_first_npc_and_road() -> None:
    npcs = [
        {"id": "quest_a_contact", "location": "start"},
        {"id": "quest_b_contact", "location": "elsewhere"},
    ]
    quests = [
        {
            "id": "quest_a",
            "objectives_json": json.dumps(
                [
                    {"target_kind": "npc", "target_id": "quest_a_contact"},
                    {"target_kind": "location", "target_id": "quest_a_place"},
                ]
            ),
        },
        {
            "id": "quest_b",
            "objectives_json": json.dumps(
                [
                    {"target_kind": "npc", "target_id": "quest_b_contact"},
                    {"target_kind": "location", "target_id": "quest_b_place"},
                ]
            ),
        },
    ]

    selected = _select_playable_generated_quest(_Routes(), "c", "start", npcs, quests)

    assert selected is not None
    assert selected["quest_id"] == "quest_a"
    assert selected["npc"]["id"] == "quest_a_contact"
    assert selected["destination"] == "quest_a_place"
    assert selected["route"]["travel_hours"] == 426.0
