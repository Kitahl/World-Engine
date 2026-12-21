"""Exercise desktop callbacks with in-memory controls and a stub session."""

from unittest.mock import Mock

import pytest

import standalone_window as ui
from test_standalone_watch_window import FakeValue, complete_operation, window
from world_engine.creature_setup import PRESETS


@pytest.fixture
def dialog(window, monkeypatch):
    # Drive the actual create, origin and selection callbacks without a display.
    entries, boxes, buttons = [], [], {}

    def entry(*args, **kwargs):
        field = Mock()
        field.get.return_value = ("Habitat", "River valley", "Reed", "")[len(entries)]
        entries.append(field)
        return field

    def selector(*args, values, **kwargs):
        box = Mock()
        box.get.return_value = values[0]
        box.values = values
        boxes.append(box)
        return box

    def button(*args, text, command):
        buttons[text] = command
        return Mock()

    monkeypatch.setattr(ui.tk, "Toplevel", Mock())
    monkeypatch.setattr(ui.tk, "StringVar", FakeValue)
    for kind in ("Frame", "Label", "LabelFrame"):
        monkeypatch.setattr(ui.ttk, kind, Mock())
    monkeypatch.setattr(ui.ttk, "Button", button)
    monkeypatch.setattr(ui.ttk, "Combobox", selector)
    monkeypatch.setattr(ui.ttk, "Entry", entry)
    window.session.new_game = Mock(return_value={"scene": "River valley"})
    window._game_opened = Mock()
    window.tabs, window.watch_tab = Mock(), "Watch"
    return boxes, buttons


@pytest.mark.parametrize("key", tuple(PRESETS))
@pytest.mark.parametrize("observe", [False, True])
def test_new_game_preset_is_explicit_and_never_auto_starts_watch(window, dialog, key, observe):
    boxes, buttons = dialog
    window._new_dialog()
    start, origin, *_ = boxes
    origin.get.return_value = "poor"
    label = f"Human observing a {key}" if observe else f"Play as a {key}"
    assert label in start.values
    start.get.return_value = label
    start.bind.call_args.args[1]()
    origin.configure.assert_called_with(state="readonly" if observe else "disabled")
    buttons["Create game"]()
    complete_operation(window)
    args = window.session.new_game.call_args.kwargs
    field = "wild_creature_profile" if observe else "creature_profile"
    assert args["setup"] == {field: PRESETS[key]}
    assert args["setup"][field] is not PRESETS[key]
    assert ("origin" in args) == observe
    assert window.session.starts == [] and window.watch_remaining is None
    if observe:
        window.tabs.select.assert_called_once_with("Watch")
    else:
        window.tabs.select.assert_not_called()


def test_default_game_unchanged(window, dialog):
    boxes, buttons = dialog
    window._new_dialog()
    assert boxes[0].get() == "Human"
    buttons["Create game"]()
    complete_operation(window)
    assert window.session.new_game.call_args.kwargs == {}


def test_manual_custom_profile_is_preserved(window, dialog):
    boxes, buttons = dialog
    profile = dict(PRESETS["raven"], species="marsh bird")
    window._new_dialog(setup={"creature_profile": profile, "seed": "rain"})
    assert not boxes
    buttons["Create game"]()
    complete_operation(window)
    args = window.session.new_game.call_args.kwargs
    assert args["setup"]["creature_profile"] == profile
    assert args["setup"]["seed"] == "rain"


def _creature(window, *, delegated=False, alive=True):
    window._show_state(dict(window.view, creature={"delegated": delegated, "alive": alive}))

    def change(state, enabled):
        return dict(state, creature=dict(state["creature"], delegated=enabled))

    window.session.set_creature_delegation = Mock(side_effect=change)


@pytest.mark.parametrize("observer", [False, True])
def test_watching_never_enables_player_automation(window, observer):
    _creature(window)
    if observer:
        del window.view["creature"]
        window.view["wild_creatures"] = [{"species": "dog"}]
        window._toggle_delegation()
    window.watch_duration.set("1 hour")
    window._start_watch()
    complete_operation(window)
    window.session.set_creature_delegation.assert_not_called()
    assert window.session.starts == [0]


@pytest.mark.parametrize("access,alive", [(True, True), (None, True), (False, False)])
def test_bridge_or_incapacity_prevents_enabling_but_never_blocks_revocation(window, access, alive):
    _creature(window, alive=alive)
    window.chatgpt_access = access
    window._toggle_delegation()
    assert window.worker.job is None
    _creature(window, delegated=True, alive=alive)
    before = window.view
    window._toggle_delegation()
    complete_operation(window)
    window.session.set_creature_delegation.assert_called_once_with(before, False)
    assert window.view["creature"]["delegated"] is False


def test_explicit_delegation_is_independent_of_start_and_stop(window):
    _creature(window)
    before = window.view
    window._toggle_delegation()
    assert not window.view["creature"]["delegated"]
    complete_operation(window)
    window.session.set_creature_delegation.assert_called_once_with(before, True)
    assert window.view["creature"]["delegated"] and window.session.starts == []
    window._start_watch()
    window._stop_watch()
    complete_operation(window)
    assert window.view["creature"]["delegated"]
    assert window.session.set_creature_delegation.call_count == 1


@pytest.mark.parametrize("during_hour", [False, True])
def test_revoke_stops_watch_and_uses_last_returned_state(window, during_hour):
    _creature(window, delegated=True)
    window._start_watch()
    if not during_hour:
        complete_operation(window)
    window._toggle_delegation()
    if during_hour:
        window._close()
        assert not window.root.destroyed
        window.session.set_creature_delegation.assert_not_called()
        complete_operation(window)
    latest = window.view
    complete_operation(window)
    assert latest["world_time"] == 1
    window.session.set_creature_delegation.assert_called_once_with(latest, False)
    assert window.session.starts == [0] and window.watch_timer is None
    assert not window.view["creature"]["delegated"] and window._controls_idle()


def test_rejected_change_keeps_last_confirmed_state(window):
    _creature(window)
    window.session.set_creature_delegation.side_effect = ValueError("Scene changed. Refresh.")
    window._toggle_delegation()
    complete_operation(window)
    assert window.status.get() == "Scene changed. Refresh."
    assert window.view["creature"]["delegated"] is False


def test_watch_control_visibility_follows_confirmed_actor_and_bridge(window):
    for name in (
        "lookup_button", "chatgpt_button", "watch_duration", "delegation_panel", "delegation_button",
        "delegation_note", "new_button", "reload_button", "setup_button", "continue_button", "save_list",
        "suggest_button", "scene_actions_button", "refresh_scene_button", "stage_button", "option_list",
        "copy_button", "manual_stage_button", "approve_button", "reject_button", "watch_start_button",
        "watch_stop_button",
    ):
        setattr(window, name, Mock())
    window.suggestion_text = ""
    window._sync_buttons()
    window.delegation_panel.grid_remove.assert_called_once()
    _creature(window)
    window.chatgpt_access = True
    window._sync_buttons()
    window.delegation_panel.grid.assert_called()
    window.delegation_button.state.assert_called_with(["disabled"])
    assert "ChatGPT access off" in window.delegation_note.configure.call_args.kwargs["text"]
    window.chatgpt_access = False
    window._sync_buttons()
    window.delegation_button.state.assert_called_with(["!disabled"])
    window.delegation_button.configure.assert_called_with(text="Delegate decisions")
    window._toggle_delegation()
    complete_operation(window)
    window.delegation_button.configure.assert_called_with(text="Revoke delegation")
    assert "Stop Watch keeps delegation on" in window.delegation_note.configure.call_args.kwargs["text"]


def test_delegation_ending_during_the_last_wait_is_not_turned_back_on(window):
    _creature(window, delegated=True)
    old_step = window.session.watch_step

    def ends_automatically(state):
        result = old_step(state)
        result["state"]["creature"] = {"alive": False, "delegated": False}
        result["stop_reason"] = "The creature has died."
        return result

    window.session.watch_step = ends_automatically
    window._start_watch()
    window._toggle_delegation()
    complete_operation(window)
    assert window._controls_idle() and not window.revoke_pending
    window.session.set_creature_delegation.assert_not_called()
