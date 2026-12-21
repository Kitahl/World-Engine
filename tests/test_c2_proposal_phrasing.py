"""Public discovery must preserve the player's target, pace and refusal."""

from test_action_proposals import _database_dump, _world
from world_engine.action_proposals import propose_actions


def test_negative_never_turns_into_a_candidate_or_combat_fallback(tmp_path):
    engine = _world(tmp_path / "negative.sqlite3")
    before = _database_dump(engine)
    for query in ("Don't walk to North Gate", "Do not talk to Mira about weather",
                  "Never browse Open Stall", "Avoid construction", "Don’t attack Mira"):
        result = propose_actions(engine, "c", "hero", query)
        assert result["candidates"] == []
        assert result["discovery_actions"]
        assert not result["missing_inputs"] and not result["ambiguous_targets"]
    topic, = propose_actions(engine, "c", "hero", "Ask Mira about why not to run")["candidates"]
    assert topic["parameters"] == {"npc_id": "guide", "topic": "why not to run"}
    assert _database_dump(engine) == before

    engine.start_combat("c", "fight", "square", [
        {"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guide"},
    ])
    assert not propose_actions(engine, "c", "hero", "Do not fight")["candidates"]


def test_explicit_paces_use_current_travel_terms_or_no_offer(tmp_path):
    engine = _world(tmp_path / "pace.sqlite3")
    engine.save_location_link("c", "square", "north-gate", 1, metadata={"travel_toll_gp": 3})
    before = _database_dump(engine)
    quotes = propose_actions(engine, "c", "hero", "Go to North Gate")["candidates"]
    assert {offer["parameters"]["pace"] for offer in quotes} == {"walk", "run", "cautious"}
    for command, pace, minutes in (("Go on foot to", "walk", 60), ("Run to", "run", 45),
                                   ("Walk cautiously to", "cautious", 75)):
        choice, = propose_actions(engine, "c", "hero", f"{command} North Gate")["candidates"]
        assert choice in quotes
        assert choice == {
            "capability": "actor.move",
            "label": f"{pace.title()} · North Gate · {minutes} min · toll 3 gp",
            "parameters": {"destination": "north-gate", "reason": "moved", "pace": pace, "accepted_toll_gp": 3},
        }
    assert _database_dump(engine) == before
    engine.save_location_link("c", "square", "north-gate", 1, metadata={
        "travel_modes_only": True, "travel_modes": [{"mode": "transit", "fare_gp": 4}],
    })
    assert not propose_actions(engine, "c", "hero", "Run to North Gate")["candidates"]
    transit, = propose_actions(engine, "c", "hero", "Go to North Gate")["candidates"]
    assert transit["parameters"]["pace"] == "transit"
    assert transit["parameters"]["accepted_toll_gp"] == 4 and "fare 4 gp" in transit["label"]
    engine.save_location_link("c", "square", "north-gate", 1, metadata={"travel_closed": True})
    assert not propose_actions(engine, "c", "hero", "Go to North Gate")["candidates"]


def test_move_uses_visible_destination_and_clarifies_before_limiting(tmp_path):
    engine = _world(tmp_path / "places.sqlite3")
    engine.upsert_location("c", "gate", "Weather Market 7")
    engine.save_location_link("c", "square", "gate", 1)
    for query in ("Go to East Gate", "Go to North Gate 60", "Run to Weather Market 8"):
        assert not propose_actions(engine, "c", "hero", query)["candidates"]
    choice, = propose_actions(engine, "c", "hero", "Head for Weather Market 7", limit=1)["candidates"]
    assert choice["parameters"] == {"destination": "gate", "reason": "player travel"}
    engine.upsert_location("c", "other-gate", "North Gate")
    engine.save_location_link("c", "square", "other-gate", 1)
    result = propose_actions(engine, "c", "hero", "Sprint to North Gate", limit=1)
    assert not result["candidates"]
    group, = result["ambiguous_targets"]
    assert {x["id"] for x in group["choices"]} == {"north-gate", "other-gate"}
