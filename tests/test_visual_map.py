"""Exercise the real map handoff and capture disposable Tk client views."""
import ctypes
import os
import sqlite3
import struct
import tkinter as tk
from pathlib import Path

import pytest

import app as api
from standalone_player import PlayerError, PlayerSession
from standalone_window import _PlayerWindow
from test_c3_remote_start import WORK, _pick, _play, _work
from test_spatial_setup_recovery import _setup, profile
from world_engine import WorldEngine


def _synchronous(self, job, finish, *, message=None, on_error=None, **kwargs):
    try:
        result = job()
    except PlayerError as exc:
        self.status.set(str(exc))
        if on_error:
            on_error()
    else:
        finish(result)


def _root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    return root


def _capture(root, name):
    """Print only the Tk top-level client area, never the desktop or other windows."""
    destination = os.environ.get("WE_CAPTURE_DIR")
    if not destination:
        return
    if os.name != "nt":
        pytest.fail("WE_CAPTURE_DIR requires Windows PrintWindow client capture")
    from ctypes import wintypes
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    user.GetParent.argtypes = [wintypes.HWND]
    user.GetParent.restype = wintypes.HWND
    user.GetDC.argtypes = [wintypes.HWND]
    user.GetDC.restype = wintypes.HDC
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    root.update_idletasks()
    root.update()
    hwnd = user.GetParent(root.winfo_id()) or root.winfo_id()
    rect = wintypes.RECT()
    assert user.GetClientRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    assert width > 0 and height > 0
    screen = user.GetDC(hwnd)
    memory = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
    old = gdi.SelectObject(memory, bitmap)
    try:
        assert user.PrintWindow(hwnd, memory, 1), "PrintWindow client capture failed"
        # A top-down 32-bit DIB has no row padding.
        header = struct.pack('<IiiHHIIiiII', 40, width, -height, 1, 32, 0,
                             width * height * 4, 0, 0, 0, 0)
        info = ctypes.create_string_buffer(header, len(header))
        pixels = ctypes.create_string_buffer(width * height * 4)
        gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                                  wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        gdi.SelectObject(memory, old)
        assert gdi.GetDIBits(memory, bitmap, 0, height, pixels, info, 0) == height
        path = Path(destination) / (name + '.bmp')
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(struct.pack('<2sIHHI', b'BM', 54 + len(pixels), 0, 0, 54))
            output.write(header)
            output.write(pixels.raw)
    finally:
        gdi.SelectObject(memory, old)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(hwnd, screen)


def _choose(window, option):
    index = window.options.index(option)
    window.map_view.list.selection_clear(0, 'end')
    window.map_view.list.selection_set(index)
    window.map_view.review()
    window.map_view.confirm()
    assert window.receipt['status'] == 'completed', window.receipt
    return window.receipt, window.view


def test_generated_journey_map_story_and_stale_click(profile, tmp_path, monkeypatch):
    monkeypatch.setattr(_PlayerWindow, '_submit', _synchronous)
    player = PlayerSession()
    initial = player.new_game('Map journey', '', 'Rin', setup=_setup('forest'),
                              origin={'circumstance': 'poor'})
    road = min((e for e in initial['exits'] if e['travel_hours'] > 0),
               key=lambda e: (e['travel_hours'], e['destination_id']))
    walk = _pick(initial, 'actor.move', destination=road['destination_id'], pace='walk')
    # Clone the same generated save before either controller takes an action.
    clone_path = tmp_path / 'matched.sqlite3'
    with profile._db() as source, sqlite3.connect(clone_path) as target:
        source.backup(target)
    story_receipt, story = _play(player, initial, 'actor.move', walk)
    story_work, story = _work(player, profile, story)
    assert story_work['status'] == 'completed'
    clone = WorldEngine(clone_path)
    monkeypatch.setattr(api, 'engine', clone)
    mapped = PlayerSession()
    state = mapped.resume(initial['save_slot_id'])
    root = _root()
    window = None
    try:
        window = _PlayerWindow(root, mapped)
        root.geometry('1653x952')
        window._show_state(state)
        window._toggle_map()
        root.update()
        target_index = next(i for i, target in enumerate(window.map_view.targets)
                            if any(state['options'][j]['capability'] == 'actor.move' and
                                   state['options'][j]['parameters'] == walk for j in target[5]))
        stale = window.map_view.pick(target_index)
        window.map_view.select(target_index)
        choice = next(option for option in window.options
                      if option['capability'] == 'actor.move' and option['parameters'] == walk)
        receipt, after = _choose(window, choice)
        assert receipt['minutes'] == story_receipt['minutes']
        assert after['location_id'] == road['destination_id']
        before_options = list(window.options)
        stale()
        assert window.options == before_options
        assert not window.option_list.curselection()
        _capture(root, 'real-1653x952')
        for action in ("work_offers", "work_shift"):
            window._scene_actions()
            option = next(o for o in window.options if o["capability"] == WORK
                          and o["parameters"].get("action") == action)
            work, after = _choose(window, option)
        assert work['status'] == 'completed'
        for key in ('location_id', 'world_time', 'balances'):
            assert after[key] == story[key]
        resumed = PlayerSession().resume(after['save_slot_id'])
        for key in ('location_id', 'world_time', 'balances', 'expected_revision'):
            assert resumed[key] == after[key]
    finally:
        if window is None:
            root.destroy()
        else:
            window._close()


def test_art_fixture_captures(profile, monkeypatch):
    import standalone_glyphs
    monkeypatch.setattr(_PlayerWindow, '_submit', _synchronous)
    root = _root()
    window = None
    try:
        window = _PlayerWindow(root, PlayerSession())
        window._show_state(standalone_glyphs.demo_state())
        window._toggle_map()
        for width, height in ((1653, 952), (1080, 730), (800, 580)):
            root.geometry(f'{width}x{height}')
            root.update()
            _capture(root, f'fixture-{width}x{height}')
        view = window.map_view
        assert view.timer and view.active
        view.toggle_motion()
        assert view.timer is None
        from time import perf_counter
        start = perf_counter()
        view.draw()
        root.update_idletasks()
        print("Map redraw ms", round((perf_counter()-start)*1000, 2))
        view.canvas.event_generate("<Motion>", x=0, y=0)
        view.navigate(type("Event", (), {"keysym":"Right"})())
        assert view.focused == 0
        idx = next(i for i,t in enumerate(view.targets) if 0 in t[5])
        x,y,*_ = view.targets[idx]
        view.canvas.event_generate("<Button-1>", x=view.ox+x*view.dx+1, y=view.oy+y*view.dy+1)
        assert view.review_token
        old = view.pick(idx)
        view.entry.insert(0,"different")
        old()
        assert view.review_token is None
        view.redraw()
        old()
        assert view.review_token is None
        window._toggle_map()
        assert not view.active and view.timer is None and view.resize is None
    finally:
        if window is None:
            root.destroy()
        else:
            window._close()


def test_map_visibility_and_identity():
    from standalone_glyphs import render, demo_state
    from standalone_presentation import choice_text
    state = dict(demo_state())
    state["people"] = [{"name":"Lee","id":k} for k in ("a","b")]
    state["options"] = [{"label":"Talk to Lee", "capability":"player.interact",
                         "parameters":{"npc_id":k,"action":"talk"}} for k in ("b","a")]
    state["options"] *= 80
    baseline = render(state, 130, 35)
    state["private"] = {"people":[{"name":"CANARY"}]}
    assert baseline == render(state,130,35)
    assert "CANARY" not in repr(baseline) + choice_text(state["options"][0])
    targets = dict((t[4],t[5]) for t in baseline[1])
    assert targets["Lee (1)"] == tuple(range(1,160,2))
    assert targets["Lee (2)"] == tuple(range(0,160,2))
    for field, value in (("creature",{"species":"fox"}),("watch_hold","Combat needs your attention.")):
        protected = render({**state,field:value},130,35)
        assert all("Lee" not in t[4] and "Market Road" not in t[4] for t in protected[1])

