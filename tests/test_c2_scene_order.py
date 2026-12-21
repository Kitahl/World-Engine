"""Play and Receipts callbacks with in-memory widgets and no display or profile."""

from unittest.mock import Mock

import pytest

from player_guide import Guide
from standalone_window import _PlayerWindow


def _scene():
    return dict(session="active", save_slot_id="slot", campaign_id="game", actor_id="hero",
                expected_revision=7, expected_catalog_hash="catalog", scene="You reach the ford.",
                exits=[dict(destination_name="East", travel_hours=2)],
                options=[dict(label="Walk east", capability="actor.move", parameters={})])


def _window(state):
    window = object.__new__(_PlayerWindow)
    controls = Mock()
    for name in ("character", "location", "clock", "scene", "watch_scene", "character_view",
                 "actions_title", "option_list", "option_preview", "proposal_list", "proposal_preview",
                 "receipt_id", "receipt_view", "receipt_toggle", "receipt_details", "status", "tabs",
                 "free_text", "watch_log"):
        setattr(window, name, getattr(controls, name))
    window.receipt_details.get.return_value = False
    window.option_list.curselection.return_value = ()
    window.proposal_list.curselection.return_value = ()
    window.play_tab, window.receipts_tab = "Play", "Receipts"
    window.view = _scene()
    window.proposals = []
    window.outcome = ""
    window.session = Mock()
    window.session.get_state.return_value = state
    window._submit = lambda job, finish, **kwargs: finish(job())
    return window, controls


def test_approved_failed_roll_precedes_exits_and_actions_without_a_success_label():
    window, controls = _window(dict(_scene(), expected_revision=8))
    receipt = dict(status="completed", revision_after=8, result={"success": False},
                   summary="Your check failed.")
    window._record_decision(window.view, "check", receipt, True)
    window.tabs.select.assert_called_once_with("Play")
    story = window.scene.insert.call_args.args[1]
    assert story.startswith("Attempt failed")
    assert story.index("Your check failed.") < story.index("ford") < story.index("Visible exits") < story.index("East")
    writes = [call[0] for call in controls.mock_calls if call[0] in ("scene.insert", "option_list.insert")]
    assert writes == ["scene.insert", "option_list.insert"]
    window.option_list.insert.assert_called_once_with("end", "Walk east")
    assert "Completed" not in window.receipt_view.insert.call_args.args[1]
    window.receipt_details.get.return_value = True
    window._render_receipt()
    assert "completed" in window.receipt_view.insert.call_args.args[1].lower()


def test_illustration_instructions_stay_in_receipts():
    window, _ = _window(_scene())
    brief = "Weather: snow. Player equipment: sword."
    receipt = dict(status="completed", revision_after=7, capability="visual.cue",
                   summary="Illustration brief ready. " + brief, result={"illustration_brief": brief})
    window._record_decision(window.view, "cue", receipt, True)
    assert window.scene.insert.call_args.args[1].startswith("You reach the ford.")
    assert brief not in window.scene.insert.call_args.args[1]
    assert brief in window.receipt_view.insert.call_args.args[1]
    assert "Receipts" in window.status.set.call_args.args[0]


def test_cached_cue_does_not_promise_an_image_or_a_new_brief():
    window, _ = _window(_scene())
    receipt = dict(status="completed", revision_after=7, capability="visual.cue",
                   result={"should_generate": False})
    window._record_decision(window.view, "cached", receipt, True)
    window.status.set.assert_called_with("No new illustration requested for this scene.")
    assert window.scene.insert.call_args.args[1].startswith("You reach the ford.")


@pytest.mark.parametrize("changed", [dict(session="refreshed"), dict(expected_revision=9)])
def test_unrelated_scene_does_not_inherit_completed_turn(changed):
    window, _ = _window(dict(_scene(), **changed))
    receipt = dict(status="completed", revision_after=7, summary="Earlier result.")
    window._record_decision(window.view, "earlier", receipt, True)
    assert "Earlier result" not in window.scene.insert.call_args.args[1]
    assert "Earlier result" in window.receipt_view.insert.call_args.args[1]
    window.tabs.select.assert_called_once_with("Receipts")


@pytest.mark.parametrize("field", ["save_slot_id", "actor_id", "campaign_id"])
def test_switching_player_clears_the_previous_receipt(field):
    window, _ = _window(dict(_scene(), **{field: "another"}))
    receipt = dict(status="completed", revision_after=7, summary="Earlier result.")
    window._record_decision(window.view, "earlier", receipt, True)
    assert window.receipt is None
    window.receipt_id.set.assert_called_with("")
    assert "Earlier result" not in window.receipt_view.insert.call_args.args[1]
    assert "Earlier result" not in window.scene.insert.call_args.args[1]


def test_codex_can_show_an_article_and_go_back_without_a_session():
    guide = object.__new__(Guide)
    guide.page, guide.back, guide.tree, guide.query = Mock(), Mock(), Mock(), Mock()
    guide.page.index.return_value = "1.0"
    guide.tree.selection.return_value = ()
    guide.query.get.return_value = ""
    guide.current, guide.history = None, []
    guide.show(1)
    guide.page.configure.assert_called_with(state="disabled", cursor="")
    guide.previous()
    assert guide.current is None
    guide.page.configure.assert_called_with(state="disabled", cursor="")
