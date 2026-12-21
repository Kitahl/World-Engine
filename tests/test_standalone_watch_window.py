from concurrent.futures import Future

import pytest

from standalone_window import _PlayerWindow


class FakeValue:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeText:
    def __init__(self):
        self.contents = ""

    def configure(self, **options):
        pass

    def delete(self, first, last):
        self.contents = ""

    def insert(self, index, value):
        self.contents += value

    def see(self, index):
        pass


class FakeRoot:
    def __init__(self):
        self.callbacks = {}
        self.next_id = 0
        self.destroyed = False

    def after(self, delay, callback, *args):
        self.next_id += 1
        self.callbacks[self.next_id] = (delay, callback, args)
        return self.next_id

    def after_cancel(self, timer_id):
        del self.callbacks[timer_id]

    def dispatch(self):
        timer_id = min(self.callbacks, key=lambda timer_id: self.callbacks[timer_id][0])
        _, callback, args = self.callbacks.pop(timer_id)
        callback(*args)

    def destroy(self):
        self.destroyed = True


class FakeWorker:
    def __init__(self):
        self.job = None
        self.closed = False

    def submit(self, callback):
        assert self.job is None and not self.closed
        future = Future()
        self.job = (future, callback)
        return future

    def complete(self):
        future, callback = self.job
        self.job = None
        try:
            future.set_result(callback())
        except Exception as exc:
            future.set_exception(exc)

    def shutdown(self, *, wait):
        assert self.job is None
        self.closed = True


class FakeSession:
    def __init__(self):
        self.enabled = False
        self.pending = False
        self.starts = []
        self.stop_reason = ""
        self.error = None

    def chatgpt_enabled(self):
        return self.enabled

    def set_chatgpt_enabled(self, enabled):
        if self.pending and not enabled:
            raise ValueError("Review pending proposals first.")
        self.enabled = enabled
        return self.enabled

    def approve(self, proposal_id):
        pytest.fail("Watch approved a proposal")

    def get_state(self):
        pytest.fail("Refresh ran during Watch")

    def watch_step(self, state):
        self.starts.append(state["world_time"])
        if self.error is not None:
            raise self.error
        return {
            "state": dict(state, world_time=len(self.starts), scene="More wild mint is visible."),
            "summary": "The local mint grew.",
            "stop_reason": self.stop_reason,
            "minutes": 60,
        }


@pytest.fixture
def window():
    window = object.__new__(_PlayerWindow)
    window.root = FakeRoot()
    window.worker = FakeWorker()
    window.session = FakeSession()
    window.future = None
    window.closing = False
    window.watch_timer = None
    window.watch_remaining = None
    window.watch_stopping = False
    window.chatgpt_access = False
    window.outcome = ""
    window.preview_id = "pending"
    window.status = FakeValue()
    window.watch_duration = FakeValue("6 hours")
    window.character = FakeValue()
    window.location = FakeValue()
    window.clock = FakeValue()
    window.watch_log = FakeText()
    window.watch_scene = FakeText()
    window._render_scene = lambda: None
    window._render_character = lambda: None
    window._scene_actions = lambda: None
    window._preview = lambda: None
    window.pending_timer = window.root.after(2000, window._refresh_pending_periodically)
    window._show_state({"world_time": 0, "location": "Farm", "scene": "You see wild mint."})
    return window


def complete_operation(window):
    window.worker.complete()
    window.root.dispatch()


def test_turning_access_off_requires_no_pending_proposal_and_never_starts_watch(window):
    window.session.enabled = True
    window.chatgpt_access = None
    window._read_chatgpt_access()
    complete_operation(window)
    assert window.chatgpt_access is True
    window._start_watch()
    assert window.worker.job is None

    window.session.pending = True
    window._toggle_chatgpt()
    complete_operation(window)
    assert window.chatgpt_access is True
    assert "Review pending proposals" in window.status.get()
    assert window.worker.job is None

    window.session.pending = False
    window._toggle_chatgpt()
    complete_operation(window)
    assert window.chatgpt_access is False
    assert window.session.starts == []
    assert window.worker.job is None
    assert window.watch_timer is None


@pytest.mark.parametrize(("duration", "hours"), [("1 hour", 1), ("6 hours", 6), ("24 hours", 24)])
def test_watch_limit_updates_clock_scene_and_log(window, duration, hours):
    window.watch_duration.set(duration)
    window._start_watch()
    for hour in range(hours):
        complete_operation(window)
        assert window.clock.get() == str(hour + 1)
        if hour + 1 < hours:
            assert window.worker.job is None
            window.root.dispatch()

    assert window.session.starts == list(range(hours))
    assert window.watch_scene.contents == "More wild mint is visible."
    assert window.watch_log.contents.count("The local mint grew.") == hours
    assert "Selected time limit reached" in window.watch_log.contents
    assert window._controls_idle()


@pytest.mark.parametrize("during_wait", [True, False])
def test_stop_prevents_next_wait_and_blocks_conflicting_callbacks(window, during_wait):
    window._start_watch()
    if not during_wait:
        complete_operation(window)
        assert window.watch_timer is not None
    previous_job = window.worker.job
    window._resume()
    window._new_dialog()
    window._suggest()
    window._play_selected()
    window._manual_setup()
    window._lookup_receipt()
    window._decide(True)
    window._refresh_scene()
    window._toggle_chatgpt()
    window._start_watch()
    assert window.worker.job is previous_job
    window._stop_watch()
    if during_wait:
        assert window.watch_stopping
        complete_operation(window)

    assert window.session.starts == [0]
    assert window.watch_timer is None
    assert window.root.callbacks.keys() == {window.pending_timer}
    assert "Stopped by the player" in window.watch_log.contents
    assert window._controls_idle()


@pytest.mark.parametrize("error", [True, False])
def test_watch_stops_on_session_result_or_error_without_retry(window, error):
    reason = "Combat started."
    if error:
        window.session.error = ValueError(reason)
    else:
        window.session.stop_reason = reason
    window._start_watch()
    complete_operation(window)

    assert window.session.starts == [0]
    assert window.watch_timer is None
    assert reason in window.watch_log.contents
    assert window.clock.get() == ("0" if error else "1")
    assert window._controls_idle()


@pytest.mark.parametrize("during_wait", [True, False])
def test_close_finishes_current_wait_without_starting_another(window, during_wait):
    window._start_watch()
    if not during_wait:
        complete_operation(window)
    window._close()
    if during_wait:
        assert not window.root.destroyed
        complete_operation(window)

    assert window.session.starts == [0]
    assert window.worker.closed
    assert window.root.destroyed
    assert window.root.callbacks == {}
