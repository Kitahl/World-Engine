"""C2 player-facing evidence using a disposable workshop and a withdrawn Tk window."""

import tkinter as tk

import pytest

from standalone_player import PlayerError, PlayerSession, _binding
from standalone_presentation import choice_details, receipt_text, scene_text
from standalone_window import _PlayerWindow
from test_commission_controller_parity import REQUEST, _commission_count
from test_commission_delivery import _desktop
from test_starter_workshop_loop import generated_workshop as workshop_fixture

generated_workshop = workshop_fixture


def test_scene_keeps_confirmed_changes_before_visible_exits():
    state = dict(scene="At the ford. Ways out:\n• East — 2 h Health changed.",
                 exits=[dict(destination_name="East", travel_hours=2)])
    text = scene_text(state, "Turn completed")
    assert text.count("East") == 1
    assert text.index("Turn completed") < text.index("Health changed") < text.index("Visible exits") < text.index("East")
    assert "None shown" in scene_text(dict(scene="Cave.", exits=[]), "")


def test_only_displayed_terms_appear_in_choice_details():
    route = dict(label="Walk · East · 30 min · toll 3 gp · +2 fatigue", capability="actor.move",
                 parameters={"destination": "opaque-id"})
    details = choice_details(route)
    assert (details["target"], details["time"], details["cost"], details["risk"]) == (
        "East", "30 min", "toll 3 gp", "+2 fatigue")
    assert "opaque-id" not in str(details)
    unquoted = choice_details(dict(label="Browse North", capability="economy.interact",
                                   parameters={"action": "browse"}))
    assert unquoted["cost"] == unquoted["time"] == "Not quoted"
    assert unquoted["risk"] == "Not specified"
    assert choice_details(dict(route, price=0, currency_key="gp", label="Travel to East"))["cost"] == "0 gp"


@pytest.mark.parametrize(("status", "prefix"), [
    ("pending", "Proposal awaiting approval"), ("applying", "Approved attempt in progress"),
    ("failed", "Attempt failed"), ("partial_failed", "Attempt partly failed"),
    ("rejected", "Attempt rejected"), ("completed", "Turn completed"),
    ("pending_recovery", "Approved attempt interrupted"), ("declined", "Proposal declined"),
])
def test_receipts_distinguish_approval_from_outcome(status, prefix):
    assert receipt_text(dict(status=status, summary="Details")).startswith(prefix)


def test_committed_turn_can_fail_or_be_interrupted():
    receipt = dict(status="completed", summary="Five minutes elapsed.")
    failed = receipt_text(dict(receipt, result={"success": False}))
    assert failed.startswith("Attempt failed") and receipt["summary"] in failed
    assert receipt_text(dict(receipt, result={"interrupted": True})).startswith("Attempt interrupted")
    assert receipt_text(dict(receipt, result={"success": True})).startswith("Turn completed")


def test_workshop_review_and_read_only_help(generated_workshop, tmp_path, monkeypatch):
    engine, _, _ = generated_workshop
    player, state = _desktop(engine, tmp_path, monkeypatch)
    choice = player.suggest(REQUEST)[0]
    details = choice_details(choice)
    assert "delivery to" in details["target"] and "8 gp total" in details["cost"]
    assert details["time"] == "0 min to order · 60 min work, 2 h freight"
    assert "worker" in details["prerequisites"] and "non-refundable" in details["risk"]

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    window = None
    try:
        # Run callbacks synchronously so the test can inspect each visible handoff.
        def submit(self, job, finish, *, message=None, on_error=None):
            try:
                result = job()
            except PlayerError as exc:
                self.status.set(str(exc))
                on_error()
            else:
                finish(result)

        monkeypatch.setattr(_PlayerWindow, "_submit", submit)
        window = _PlayerWindow(root, player)
        window._show_state(state)

        def request_review():
            choice = window.options[window.option_list.curselection()[0]]
            window._stage(dict(_binding(window.view), capability=choice["capability"],
                               parameters=choice["parameters"], player_text=window.suggestion_text))
        window.guide.home()
        window.guide.open_first()
        assert window.guide.page.cget("state") == "disabled"
        assert player.get_state() == state and not player.pending()
        # The custom duration is outside the published menu. Keep its terms during review.
        window.free_text.insert(0, "wait 17 minutes")
        window._suggest()
        assert window.options[0] not in state["options"]
        window.option_list.selection_set(0)
        window._option_selected()
        window.free_text.insert("end", " and leave")
        assert not window.option_list.curselection()
        assert window.stage_button.instate(["disabled"])
        assert not player.pending() and player.get_state() == state
        window.request_text.set("wait 17 minutes")
        window._suggest()
        window.option_list.selection_set(0)
        request_review()
        assert "17 min requested" in window.proposal_preview.get("1.0", "end")
        assert window._matching_option(dict(player.pending()[0], session="other")) is None
        window._decide(False)
        assert not player.pending() and player.get_state() == state
        window.free_text.delete(0, "end")
        window.free_text.insert(0, REQUEST)
        window._suggest()
        assert "Suggestions" in window.actions_title.get()
        assert not window.option_list.curselection()
        window.option_list.selection_set(0)
        window._option_selected()
        preview = window.option_preview.get("1.0", "end")
        assert all(value in preview for value in details.values())
        assert not player.pending()
        request_review()
        assert len(player.pending()) == 1 and _commission_count(engine, state) == 0
        review = window.proposal_preview.get("1.0", "end")
        assert "Awaiting approval" in review and details["cost"] in review and details["time"] in review
        assert window.proposal_list.get(0) == "1. " + choice["label"]
        assert "turn_desktop_" not in review
        window.show_parameters.set(True)
        window._preview()
        assert player.pending()[0]["proposal_id"] in window.proposal_preview.get("1.0", "end")
        assert window._matching_option(dict(player.pending()[0], expected_revision=-1)) is None
        window._decide(True)
        assert _commission_count(engine, state) == 1
        assert window.scene.get("1.0", "end").startswith("Turn completed")
        assert window.receipt_view.get("1.0", "end").startswith("Turn completed")

        def ambiguous(text):
            raise PlayerError("Several targets match. Please clarify.")

        with monkeypatch.context() as local_patch:
            local_patch.setattr(player, "suggest", ambiguous)
            window._suggest()
        assert not window.options and "clarify" in window.status.get()
        window._refresh_scene()
        assert window.options and not window.suggestion_text
        # A changed world must replace the published copy, clear incompatible
        # approvals, and keep the old result only in Receipts.
        window.option_list.selection_set(0)
        request_review()
        proposal = player.pending()[0]
        window._refresh_scene()
        assert player.pending() == [proposal]
        engine.advance_world(state["campaign_id"], 1, "a changed world")
        window._refresh_scene()
        assert window.view["expected_revision"] == engine.get_campaign(state["campaign_id"])["revision"]
        assert not player.pending() and not window.proposals and not window.outcome
        assert player.get_receipt(proposal["proposal_id"])["status"] == "stale"
        assert "Turn completed" not in window.scene.get("1.0", "end")
        assert window.receipt_view.get("1.0", "end").startswith("Turn completed")
        # Direct play confirms only this local click, even with an identical
        # pending request from another controller.
        window.free_text.delete(0, "end")
        window.free_text.insert(0, "wait 17 minutes")
        window._suggest()
        window.option_list.selection_set(0)
        window._option_selected()
        assert not player.pending()
        bridge = PlayerSession(bridge=True)
        intent = dict(_binding(window.view), capability="world.advance",
                      parameters={"minutes": 17}, player_text="wait 17 minutes")
        with pytest.raises(PlayerError):
            bridge.play_local(intent)
        staged = bridge.stage_turn(intent)
        # A new window sees no local query, only the bridge's request.
        window._scene_actions()
        window._show_proposals(player.pending(), selected_id=staged["proposal_id"])
        assert "17 min requested" in window.proposal_preview.get("1.0", "end")
        assert window._matching_option(dict(staged, parameters={"minutes": 17, "activity_id": "other"})) is None
        window._suggest()
        window.option_list.selection_set(0)
        window._option_selected()
        window.stage_button.invoke()
        assert window.tabs.select() == str(window.play_tab)
        assert window.receipt["minutes"] == 17
        assert window.receipt["proposal_id"] != staged["proposal_id"]
        assert bridge.get_receipt(staged["proposal_id"])["status"] == "stale"
        with pytest.raises(PlayerError):
            player.play_local(intent)
        assert not player.pending()
        pending = bridge.stage_turn(dict(intent, **_binding(window.view)))
        window._show_proposals(player.pending(), selected_id=pending["proposal_id"])
        engine.advance_world(state["campaign_id"], 1, "change after review")
        window._decide(True)
        assert window.receipt_id.get() == pending["proposal_id"]
        assert window.tabs.select() == str(window.receipts_tab)
        assert not window.preview_id and window.approve_button.instate(["disabled"])
        window._refresh_scene()
        assert bridge.get_receipt(pending["proposal_id"])["status"] == "stale"
        assert not player.pending()
    finally:
        if window is None:
            root.destroy()
        else:
            window._close()
