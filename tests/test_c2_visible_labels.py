"""Views use public names and route estimates. Execution keeps the original terms."""

import pytest

from standalone_player import PlayerSession, _binding
from standalone_presentation import choice_text, scene_text, visible_exits_text
from test_commission_delivery import _desktop
from test_player_presentation_contract import _engine, _install_public_local_affordance
from world_engine.action_proposals import propose_actions


@pytest.mark.parametrize("hours,expected", [
    (0, "no travel time"),
    (0.001, "about 1 minute"),
    (0.5, "about 30 minutes"),
    (1, "about 1 hour"),
    (4.26693, "about 4 hours 17 minutes"),
])
def test_old_and_current_exit_lists_render_once_after_story(hours, expected):
    exits = [dict(destination_name="North Gate", travel_hours=hours)]
    routes = visible_exits_text(exits)
    assert routes == f"• North Gate — {expected}"
    for inline in (routes, f"• North Gate — {hours:g} h"):
        state = dict(scene=f"Town Square. Ways out:\n{inline} It starts raining.", exits=exits)
        text = scene_text(state, "Turn completed")
        assert text.count("North Gate") == 1 and text.endswith(routes)
        assert text.index("raining") < text.index("Visible exits")


def test_public_investigation_and_direct_walk_use_original_references(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    _install_public_local_affordance(engine)
    engine.save_location_link("c", "square", "gate", 4.26693, bidirectional=False)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    player, state = _desktop(engine, tmp_path, monkeypatch)
    cap = "agency.affordance.execute"
    proposal, = propose_actions(engine, "c", "hero", "Investigate local services", capability_id=cap)["candidates"]
    assert proposal["label"] == "Investigate local services"
    assert proposal["parameters"] == {"affordance_id": "presentation__affordance_investigate_01"}
    choice, = [option for option in state["options"] if option["capability"] == cap]
    assert choice["parameters"] == proposal["parameters"]
    assert choice["label"] == proposal["label"] and "presentation__" not in choice_text(choice)
    assert "120 min" in choice_text(choice)
    assert "North Gate — about 4 hours 17 minutes" in state["scene"]
    assert state["exits"][0]["travel_hours"] == 4.26693
    walk = next(option for option in state["options"] if option["capability"] == "actor.move"
                and option["parameters"].get("pace") == "walk")
    bridge = PlayerSession(bridge=True)
    for question in ("go to North Gate", "move to North Gate", "travel to North Gate", "head north"):
        matches = bridge.get_state(query=question)["options"]
        assert walk in matches
        assert all(o["capability"] == "actor.move" and o["parameters"]["destination"] == "gate"
                   for o in matches)
    assert bridge.get_state(query="walk to North Gate")["options"] == [walk]
    for question in ("don't go to North Gate", "go to North Gate 257", "go to East Gate"):
        assert not bridge.get_state(query=question)["options"]
    pending = player.stage_turn(dict(_binding(state), capability="actor.move", parameters=walk["parameters"]))
    receipt = player.approve(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 257
    assert player.get_state()["location_id"] == "gate"
    assert not bridge.get_state(query="go to North Gate")["options"]
