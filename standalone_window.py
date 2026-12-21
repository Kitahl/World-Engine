"""Local player window. The session owns all game operations."""

import json
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from standalone_presentation import choice_text, receipt_text, scene_text


_BINDING_FIELDS = (
    "session", "campaign_id", "actor_id", "expected_revision", "expected_catalog_hash",
)
_WATCH_HOURS = {"1 hour": 1, "6 hours": 6, "24 hours": 24}
_WATCH_INTERVAL_MS = 500


def _json(value):
    return json.dumps(value, indent=2, ensure_ascii=False)


def _creature_starts():
    from world_engine.creature_setup import PRESETS

    return {
        "Human": {},
        **{f"Play as a {key}": {"creature_profile": dict(profile)}
           for key, profile in PRESETS.items()},
        **{f"Human observing a {key}": {"wild_creature_profile": dict(profile)}
           for key, profile in PRESETS.items()},
    }


class _PlayerWindow:
    def __init__(self, root, session):
        self.root = root
        self.session = session
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="world-engine")
        self.future = None
        self.closing = False
        self.view = None
        self.saves = []
        self.options = []
        self.proposals = []
        self.suggestion_text = ""
        self.preview_id = None
        self.outcome = ""
        self.chatgpt_access = None
        self.watch_remaining = None
        self.watch_timer = None
        self.watch_stopping = False
        self.revoke_pending = False

        root.title("World Engine")
        root.geometry("1080x730")
        root.minsize(800, 580)
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        style = ttk.Style(root)
        style.configure("Heading.TLabel", font=("Georgia", 24))
        style.configure("Section.TLabel", font=("Georgia", 13, "bold"))
        style.configure("Status.TLabel", padding=(14, 7))

        heading = ttk.Frame(root, padding=(16, 12))
        heading.grid(row=0, column=0, sticky="ew")
        heading.columnconfigure(1, weight=1)
        ttk.Label(heading, text="World Engine", style="Heading.TLabel").grid(sticky="w")
        self.character = tk.StringVar(value="Choose a save or start a new game")
        ttk.Label(heading, textvariable=self.character).grid(row=0, column=1, sticky="e", padx=(16, 0))
        self.chatgpt_button = ttk.Button(heading, command=self._toggle_chatgpt)
        self.chatgpt_button.grid(row=0, column=2, sticky="e", padx=(16, 0))

        body = ttk.Frame(root, padding=(16, 0, 16, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        saves = ttk.Frame(body, padding=(0, 6, 12, 0))
        saves.grid(row=0, column=0, sticky="ns")
        saves.columnconfigure((0, 1), weight=1)
        saves.rowconfigure(1, weight=1)
        ttk.Label(saves, text="Saves", style="Section.TLabel").grid(sticky="w", pady=(0, 8))
        self.save_list = self._list(saves, 1, width=24, height=12, columns=2)
        self.save_list.bind("<<ListboxSelect>>", lambda event: self._sync_buttons())
        self.save_list.bind("<Double-1>", lambda event: self._resume())
        self.continue_button = ttk.Button(saves, text="Continue", command=self._resume)
        self.continue_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 4))
        self.new_button = ttk.Button(saves, text="New game…", command=self._new_dialog)
        self.new_button.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.reload_button = ttk.Button(saves, text="Refresh saves", command=self._refresh_saves)
        self.reload_button.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.map_view = None
        self.map_button = ttk.Button(saves, text="Map   F2", command=self._toggle_map)
        self.map_button.grid(row=6, column=0, columnspan=2, sticky="ew", pady=5)
        root.bind("<F2>", lambda _: self._toggle_map())

        self.tabs = ttk.Notebook(body)
        self.tabs.grid(row=0, column=1, sticky="nsew")
        self.play_tab = self._tab("Play", expanding_row=2)
        self.watch_tab = self._tab("Watch", expanding_row=3)
        self.watch_tab.rowconfigure(5, weight=1)
        self.character_tab = self._tab("Character", expanding_row=0)
        self.proposals_tab = self._tab("Proposals", expanding_row=2)
        self.manual_tab = self._tab("Manual JSON", expanding_row=1)
        self.receipts_tab = self._tab("Receipts", expanding_row=2)
        self._build_play()
        self._build_watch()
        from player_guide import Guide
        guide_tab = self._tab("Codex", expanding_row=1)
        self.guide = Guide(guide_tab)
        def open_guide(event=None):
            if self.map_view and self.map_view.active:
                self.map_view.stop()
            self.tabs.select(guide_tab)
            self.guide.focus()
            return "break"
        root.bind("<F1>", open_guide)
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: self.guide.focus()
                       if self.tabs.select() == str(guide_tab) else None, add="+")
        ttk.Button(saves, text="Codex   F1", command=open_guide).grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        self.character_view = self._text(self.character_tab, 0, height=12, prose=True)
        self._build_proposals()
        self._build_manual()
        self._build_receipts()

        self.status = tk.StringVar()
        ttk.Label(root, textvariable=self.status, style="Status.TLabel", anchor="w", wraplength=750).grid(
            row=2, column=0, sticky="ew"
        )
        self._show_state(None)
        self.pending_timer = self.root.after(2000, self._refresh_pending_periodically)
        self._read_chatgpt_access(after=self._refresh_saves)

    def _tab(self, title, expanding_row):
        tab = ttk.Frame(self.tabs, padding=12)
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(expanding_row, weight=1)
        self.tabs.add(tab, text=title)
        return tab

    def _list(self, parent, row, *, width, height, columns=1):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, columnspan=columns, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        box = tk.Listbox(frame, width=width, height=height, exportselection=False, activestyle="dotbox")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        return box

    def _text(self, parent, row, *, height, prose=False):
        font = ("Georgia", 13) if prose else "TkFixedFont"
        box = ScrolledText(parent, wrap="word", width=42, height=height, font=font, padx=10, pady=8)
        if prose:
            box.configure(background="#faf6ed", foreground="#252e29", spacing3=5)
        box.grid(row=row, column=0, sticky="nsew")
        return box

    @staticmethod
    def _display(box, content):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", content)
        box.configure(state="disabled")

    def _build_play(self):
        tab = self.play_tab
        self.location = tk.StringVar(value="Scene")
        ttk.Label(tab, textvariable=self.location, style="Section.TLabel").grid(sticky="w")
        self.clock = tk.StringVar()
        ttk.Label(tab, textvariable=self.clock).grid(row=1, sticky="w", pady=(3, 8))
        self.scene = self._text(tab, 2, height=4, prose=True)
        self.actions_title = tk.StringVar()
        ttk.Label(tab, textvariable=self.actions_title, style="Section.TLabel").grid(row=3, sticky="w", pady=(10, 5))
        actions = ttk.Frame(tab)
        actions.grid(row=4, sticky="nsew")
        actions.columnconfigure((0, 1), weight=1, uniform="choice")
        actions.rowconfigure(0, weight=1)
        tab.rowconfigure(4, weight=1)
        self.option_list = self._list(actions, 0, width=20, height=5)
        self.option_list.bind("<<ListboxSelect>>", lambda event: self._option_selected())
        self.option_preview = self._text(actions, 0, height=5)
        self.option_preview.grid_configure(column=1, padx=(8, 0))
        self.option_preview.configure(width=20, font=("Segoe UI", 10), background="#faf6ed", foreground="#252e29")
        choices = ttk.Frame(tab)
        choices.grid(row=5, sticky="ew", pady=(5, 12))
        self.stage_button = ttk.Button(choices, text="Take action", command=self._play_selected)
        self.stage_button.pack(side="left")
        self.scene_actions_button = ttk.Button(choices, text="Show scene actions", command=self._scene_actions)
        self.scene_actions_button.pack(side="left", padx=6)
        self.refresh_scene_button = ttk.Button(choices, text="Refresh scene", command=self._refresh_scene)
        self.refresh_scene_button.pack(side="left")
        ttk.Label(tab, text="Describe an action for local suggestions").grid(row=6, sticky="w")
        suggestion = ttk.Frame(tab)
        suggestion.grid(row=7, sticky="ew", pady=(4, 0))
        suggestion.columnconfigure(0, weight=1)
        self.request_text = tk.StringVar()
        self.free_text = ttk.Entry(suggestion, textvariable=self.request_text)
        self.request_text.trace_add("write", self._request_edited)
        self.free_text.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.free_text.bind("<Return>", lambda event: self._suggest())
        self.suggest_button = ttk.Button(suggestion, text="Find actions", command=self._suggest)
        self.suggest_button.grid(row=0, column=1)

    def _build_proposals(self):
        tab = self.proposals_tab
        ttk.Label(tab, text="Requests from ChatGPT or manual input", style="Section.TLabel").grid(sticky="w", pady=(0, 6))
        self.proposal_list = self._list(tab, 1, width=35, height=5)
        self.proposal_list.bind("<<ListboxSelect>>", lambda event: self._preview())
        self.proposal_preview = self._text(tab, 2, height=8, prose=True)
        self.proposal_preview.grid_configure(pady=(8, 6))
        self.show_parameters = tk.BooleanVar(value=False)
        self._preview()
        buttons = ttk.Frame(tab)
        buttons.grid(row=3, sticky="w")
        self.approve_button = ttk.Button(buttons, text="Approve action", command=lambda: self._decide(True))
        self.approve_button.pack(side="left")
        self.reject_button = ttk.Button(buttons, text="Decline", command=lambda: self._decide(False))
        self.reject_button.pack(side="left", padx=6)
        ttk.Checkbutton(buttons, text="Show technical details", variable=self.show_parameters,
                        command=self._preview).pack(side="left")

    def _build_watch(self):
        tab = self.watch_tab
        info = ttk.Frame(tab)
        info.grid(row=0, sticky="ew", pady=(0, 8))
        ttk.Label(info, text=(
            "Turn ChatGPT access off to watch. Each step waits one game hour in this save. "
            "Watch never turns on delegation. Stop Watch lets the current wait finish."
        ), wraplength=475, justify="left").grid(row=0, sticky="w")
        self.delegation_panel = ttk.Frame(info)
        self.delegation_panel.grid(row=1, sticky="ew", pady=(6, 0))
        self.delegation_button = ttk.Button(self.delegation_panel, command=self._toggle_delegation)
        self.delegation_button.pack(side="left", padx=(0, 8))
        self.delegation_note = ttk.Label(self.delegation_panel, wraplength=300, justify="left")
        self.delegation_note.pack(side="left")
        controls = ttk.Frame(tab)
        controls.grid(row=1, sticky="ew", pady=(0, 10))
        ttk.Label(controls, text="Game time").pack(side="left")
        self.watch_duration = ttk.Combobox(controls, values=tuple(_WATCH_HOURS), state="readonly", width=9)
        self.watch_duration.current(0)
        self.watch_duration.pack(side="left", padx=(6, 10))
        self.watch_start_button = ttk.Button(controls, text="Start Watch", command=self._start_watch)
        self.watch_start_button.pack(side="left")
        self.watch_stop_button = ttk.Button(controls, text="Stop Watch", command=self._stop_watch)
        self.watch_stop_button.pack(side="left", padx=6)
        current = ttk.Frame(tab)
        current.grid(row=2, sticky="ew", pady=(0, 6))
        ttk.Label(current, textvariable=self.location, style="Section.TLabel").pack(side="left")
        ttk.Label(current, textvariable=self.clock).pack(side="left", padx=10)
        self.watch_scene = self._text(tab, 3, height=5, prose=True)
        ttk.Label(tab, text="Watch log", style="Section.TLabel").grid(row=4, sticky="w", pady=(8, 4))
        self.watch_log = self._text(tab, 5, height=4)
        self.watch_log.configure(state="disabled")

    def _build_manual(self):
        tab = self.manual_tab
        ttk.Label(tab, wraplength=510, justify="left", text=(
            "Copy the current state to share with ChatGPT. Paste a turn proposal or a campaign setup object below."
        )).grid(sticky="w", pady=(0, 8))
        self.manual_input = self._text(tab, 1, height=12)
        buttons = ttk.Frame(tab)
        buttons.grid(row=2, sticky="w", pady=(8, 0))
        self.copy_button = ttk.Button(buttons, text="Copy state JSON", command=self._copy_state)
        self.copy_button.pack(side="left")
        self.manual_stage_button = ttk.Button(buttons, text="Review turn JSON", command=self._manual_stage)
        self.manual_stage_button.pack(side="left", padx=6)
        self.setup_button = ttk.Button(buttons, text="New game from setup JSON…", command=self._manual_setup)
        self.setup_button.pack(side="left")

    def _build_receipts(self):
        tab = self.receipts_tab
        ttk.Label(tab, text="Receipts", style="Section.TLabel").grid(sticky="w", pady=(0, 6))
        lookup = ttk.Frame(tab)
        lookup.grid(row=1, sticky="ew", pady=(0, 6))
        lookup.columnconfigure(1, weight=1)
        ttk.Label(lookup, text="Proposal ID").grid(row=0, column=0, sticky="w")
        self.receipt_id = tk.StringVar()
        field = ttk.Entry(lookup, textvariable=self.receipt_id)
        field.grid(row=0, column=1, sticky="ew", padx=6)
        field.bind("<Return>", lambda event: self._lookup_receipt())
        self.lookup_button = ttk.Button(lookup, text="Look up receipt", command=self._lookup_receipt)
        self.lookup_button.grid(row=0, column=2)
        self.receipt_view = self._text(tab, 2, height=12, prose=True)
        self.receipt = None
        self.receipt_details = tk.BooleanVar()
        self.receipt_toggle = ttk.Checkbutton(tab, text="Show receipt details", variable=self.receipt_details,
                                             command=self._render_receipt)
        self.receipt_toggle.grid(row=3, sticky="w", pady=(6, 0))
        self._render_receipt()

    def _sync_buttons(self):
        if not hasattr(self, "lookup_button"):
            return
        idle = self._controls_idle()
        in_game = idle and self.view is not None
        can_watch = in_game and self.chatgpt_access is False
        can_stop = self.watch_remaining is not None and not self.watch_stopping and not self.closing
        toggle_text = {
            True: "ChatGPT access on · Turn off",
            False: "ChatGPT access off · Turn on",
            None: "Check ChatGPT access",
        }
        self.chatgpt_button.configure(text=toggle_text[self.chatgpt_access])
        self.watch_duration.configure(state="readonly" if can_watch else "disabled")
        creature = (self.view or {}).get("creature")
        if creature:
            self.delegation_panel.grid()
            delegated = creature["delegated"]
            self.delegation_button.configure(text="Revoke delegation" if delegated else "Delegate decisions")
            if delegated:
                note = "Your creature chooses actions as time passes. Stop Watch keeps delegation on."
            elif not creature["alive"]:
                note = "This creature has died. Delegation is unavailable."
            elif self.chatgpt_access is not False:
                note = "You control your creature. Turn ChatGPT access off to delegate decisions."
            else:
                note = "You control your creature. Delegation lets it choose actions as time passes."
            self.delegation_note.configure(text=note)
            self.delegation_button.state(["!disabled"] if self._can_delegate() else ["disabled"])
        else:
            self.delegation_panel.grid_remove()
        controls = (
            (self.new_button, idle), (self.reload_button, idle), (self.setup_button, idle),
            (self.continue_button, idle and self.save_list.curselection()),
            (self.suggest_button, in_game), (self.scene_actions_button, in_game and self.suggestion_text),
            (self.refresh_scene_button, in_game),
            (self.stage_button, in_game and self.option_list.curselection()),
            (self.copy_button, in_game), (self.manual_stage_button, in_game), (self.lookup_button, in_game),
            (self.approve_button, in_game and self.preview_id), (self.reject_button, in_game and self.preview_id),
            (self.chatgpt_button, idle), (self.watch_start_button, can_watch),
            (self.watch_stop_button, can_stop),
        )
        for button, enabled in controls:
            button.state(["!disabled"] if enabled else ["disabled"])

    def _controls_idle(self):
        return self.future is None and self.watch_remaining is None and not self.closing

    def _submit(self, job, finish, *, message=None, on_error=None, watch=False):
        if self.future is not None or self.closing or (self.watch_remaining is not None and not watch):
            return
        if message:
            self.status.set(message)
        self.future = self.worker.submit(job)
        self._sync_buttons()
        self.root.after(50, self._poll, finish, on_error, message is not None)

    def _poll(self, finish, on_error, foreground):
        if not self.future.done():
            self.root.after(50, self._poll, finish, on_error, foreground)
            return
        future = self.future
        self.future = None
        if self.closing:
            self._close()
            return
        try:
            value = future.result()
        except ValueError as exc:
            self.status.set(str(exc))
            if on_error:
                on_error()
        except Exception:
            self.status.set("The local operation failed. Check the current game or look up the proposal receipt.")
            if on_error:
                on_error()
        else:
            if foreground:
                self.status.set("")
            finish(value)
        finally:
            self._sync_buttons()

    def _close(self):
        if getattr(self, "revoke_pending", False):
            self.status.set("Revocation requested. Wait for the current hour to finish before closing.")
            return
        self.closing = True
        if getattr(self, "map_view", None):
            self.map_view.stop()
        self._cancel_watch_timer()
        if self.future is not None:
            self.status.set("Finishing the local operation before closing…")
            self._sync_buttons()
            return
        self.root.after_cancel(self.pending_timer)
        self.worker.shutdown(wait=False)
        self.root.destroy()

    def _read_chatgpt_access(self, *, after=None):
        def loaded(enabled):
            self.chatgpt_access = enabled
            if after is not None:
                after()

        self._submit(self.session.chatgpt_enabled, loaded, message="Checking ChatGPT access…", on_error=after)

    def _toggle_chatgpt(self):
        if not self._controls_idle():
            return
        if self.chatgpt_access is None:
            self._read_chatgpt_access()
            return
        enabled = not self.chatgpt_access

        def changed(value):
            self.chatgpt_access = value
            self.status.set("ChatGPT access is on." if value else "ChatGPT access is off.")

        self._submit(lambda: self.session.set_chatgpt_enabled(enabled), changed,
                     message="Changing ChatGPT access…")

    def _start_watch(self):
        if not self._controls_idle() or self.view is None or self.chatgpt_access is not False:
            return
        hours = _WATCH_HOURS.get(self.watch_duration.get())
        if hours is None:
            return
        self.watch_remaining = hours
        self._display(self.watch_log, "")
        self._watch_step()

    def _can_delegate(self):
        creature = (self.view or {}).get("creature")
        if not creature or self.closing or getattr(self, "revoke_pending", False):
            return False
        if creature["delegated"]:
            return self._controls_idle() or self.watch_remaining is not None
        return self._controls_idle() and creature["alive"] and self.chatgpt_access is False

    def _toggle_delegation(self):
        if not self._can_delegate():
            return
        if self.watch_remaining is not None:
            # A wait already in flight owns the old revision. Revoke against
            # its returned view before the next hour can be requested.
            self.revoke_pending = True
            self._stop_watch()
            if self.revoke_pending:
                self.status.set("Revoking delegation after the current hour…")
            return
        state = self.view
        enabled = not state["creature"]["delegated"]

        def applied(refreshed):
            self._show_state(refreshed)
            message = ("Creature decisions delegated." if refreshed["creature"]["delegated"]
                       else "Delegation off. You control your creature.")
            self._log_watch(message)
            self.status.set(message)

        self._submit(lambda: self.session.set_creature_delegation(state, enabled), applied,
                     message="Delegating creature decisions…" if enabled else "Revoking delegation…")

    def _watch_step(self):
        self.watch_timer = None
        if self.closing or self.watch_remaining is None:
            return
        state = self.view
        remaining = f"{self.watch_remaining} game hour{'s' if self.watch_remaining != 1 else ''}"
        self._submit(lambda: self.session.watch_step(state), self._watch_step_finished,
                     message=f"Watching… Up to {remaining} left.",
                     on_error=lambda: self._finish_watch(self.status.get()), watch=True)

    def _watch_step_finished(self, result):
        if result["state"] is not None:
            self.outcome = ""
            self._show_state(result["state"])
        if result["summary"] or result["minutes"]:
            self._log_watch(result["summary"] or f"Waited {result['minutes']} game minutes.")
        self.watch_remaining -= 1
        if result["stop_reason"]:
            self._finish_watch(result["stop_reason"])
        elif self.watch_stopping:
            self._finish_watch("Stopped by the player.")
        elif result["minutes"] != 60:
            self._finish_watch("The wait ended before a full game hour passed.")
        elif self.watch_remaining == 0:
            self._finish_watch("Selected time limit reached.")
        else:
            self.watch_timer = self.root.after(_WATCH_INTERVAL_MS, self._watch_step)

    def _log_watch(self, text):
        clock = self.clock.get()
        line = f"{clock}  ·  {text}" if clock else text
        self.watch_log.configure(state="normal")
        self.watch_log.insert("end", f"{line}\n")
        self.watch_log.see("end")
        self.watch_log.configure(state="disabled")

    def _cancel_watch_timer(self):
        if self.watch_timer is not None:
            self.root.after_cancel(self.watch_timer)
            self.watch_timer = None

    def _stop_watch(self):
        if self.watch_remaining is None or self.watch_stopping or self.closing:
            return
        if self.future is None:
            self._finish_watch("Stopped by the player.")
        else:
            self.watch_stopping = True
            self.status.set("Stopping Watch after the current wait…")
            self._sync_buttons()

    def _finish_watch(self, reason):
        self._cancel_watch_timer()
        self.watch_remaining = None
        self.watch_stopping = False
        message = f"Watch ended. {reason}"
        self._log_watch(message)
        self.status.set(message)
        if getattr(self, "revoke_pending", False):
            self.revoke_pending = False
            if (self.view.get("creature") or {}).get("delegated"):
                self._toggle_delegation()
        self._sync_buttons()

    def _refresh_saves(self):
        self._submit(self.session.list_saves, self._show_saves, message="Loading saves…")

    def _show_saves(self, saves):
        selection = self.save_list.curselection()
        old_slot = self.saves[selection[0]]["slot_id"] if selection else None
        self.saves = saves
        self.save_list.delete(0, "end")
        for index, save in enumerate(saves):
            name = save.get("display_name") or save["slot_id"]
            if not save["ready_to_play"]:
                name = f"{name}  ·  Setup required"
            self.save_list.insert("end", name)
            if save["slot_id"] == old_slot:
                self.save_list.selection_set(index)
        if not saves:
            self.status.set("No saves yet. Choose New game to begin.")

    def _resume(self):
        if not self._controls_idle():
            return
        selection = self.save_list.curselection()
        if selection:
            slot = self.saves[selection[0]]["slot_id"]
            self._submit(lambda: self.session.resume(slot), self._game_opened,
                         message="Opening save…", on_error=self._clear_game)

    def _new_dialog(self, setup=None):
        if not self._controls_idle():
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("New game")
        dialog.transient(self.root)
        dialog.columnconfigure(0, weight=1)
        dialog.grab_set()
        form = ttk.Frame(dialog, padding=16)
        form.grid(sticky="nsew")
        form.columnconfigure(0, weight=1)
        fields = []
        for index, label in enumerate(("Save name", "Setting", "Hero name", "Character concept (optional)")):
            ttk.Label(form, text=label).grid(row=index * 2, column=0, sticky="w")
            field = ttk.Entry(form, width=44)
            if setup:
                field.insert(0, (setup.get(("title", "premise", "player_name", "player_concept")[index]) or ""))
            field.grid(row=index * 2 + 1, column=0, sticky="ew", pady=(3, 9))
            fields.append(field)
        selectors = {}
        if setup is None:
            from itertools import combinations
            starts = _creature_starts()
            player = ttk.Frame(form)
            player.grid(row=8, sticky="ew", pady=(0, 8))
            ttk.Label(player, text="Character").pack(side="left")
            start = ttk.Combobox(player, state="readonly", values=tuple(starts), width=28)
            start.current(0)
            start.pack(side="right")
            choices = (
                ("Circumstance", ("standard", "poor", "wealthy", "indebted", "employed", "imprisoned", "politically_connected")),
                ("Background", ("scout", "scholar", "artisan")),
                ("Strengths", tuple(" ".join(v) for v in combinations(("str", "dex", "con", "int", "wis", "cha"), 3))),
                ("Equipment", ("provisions", "supplies")),
            )
            origin = ttk.LabelFrame(form, text="Optional origin", padding=5)
            origin.grid(row=9, sticky="ew")
            for row, (label, values) in enumerate(choices):
                ttk.Label(origin, text=label).grid(row=row, column=0, sticky="w")
                box = ttk.Combobox(origin, state="readonly", values=values, width=25)
                box.current(0)
                box.grid(row=row, column=1, padx=6, pady=2)
                selectors[label] = box

            def select_origin(event=None):
                animal = "creature_profile" in starts[start.get()]
                selectors["Circumstance"].configure(state="disabled" if animal else "readonly")
                state = "disabled" if animal or selectors["Circumstance"].get() == "standard" else "readonly"
                for key in ("Background", "Strengths", "Equipment"):
                    selectors[key].configure(state=state)

            start.bind("<<ComboboxSelected>>", select_origin)
            selectors["Circumstance"].bind("<<ComboboxSelected>>", select_origin)
            select_origin()
        feedback = tk.StringVar()
        ttk.Label(form, textvariable=feedback, wraplength=315).grid(row=10, sticky="w")

        def create():
            name, setting, hero, concept = (field.get().strip() for field in fields)
            if not all((name, setting, hero)):
                feedback.set("Enter a save name, setting and hero name.")
                return
            if not self._controls_idle():
                feedback.set("Wait for the current local operation to finish.")
                return
            if setup is None:
                selected = starts[start.get()]
            else:
                selected = dict(setup, title=name, premise=setting,
                                player_name=hero, player_concept=concept or "Level 1 traveler")
            args = {"setup": selected} if selected else {}
            if selectors and "creature_profile" not in selected and selectors["Circumstance"].get() != "standard":
                args["origin"] = {"circumstance": selectors["Circumstance"].get(),
                                  "background": selectors["Background"].get(),
                                  "abilities": selectors["Strengths"].get().split(),
                                  "equipment": selectors["Equipment"].get()}
            def opened(state):
                self._game_opened(state)
                if selected.get("wild_creature_profile"):
                    self.tabs.select(self.watch_tab)

            dialog.destroy()
            self._submit(lambda: self.session.new_game(name, setting, hero, concept, **args),
                         opened, message="Creating game…", on_error=self._clear_game)

        buttons = ttk.Frame(form)
        buttons.grid(row=11, column=0, sticky="e", pady=(9, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Create game", command=create).pack(side="left")
        dialog.bind("<Return>", lambda event: create())
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        fields[0].focus_set()

    def _clear_game(self):
        self.outcome = ""
        self._show_state(None)
        self._show_proposals([])
        self._display(self.watch_log, "")
        self.free_text.delete(0, "end")
        self.receipt_id.set("")
        self.receipt = None
        self._render_receipt()

    def _game_opened(self, state):
        self._clear_game()
        self._show_state(state)
        self.tabs.select(self.play_tab)
        self._submit(self.session.list_saves, self._show_saves)

    def _toggle_map(self):
        if self.map_view and self.map_view.active:
            self.map_view.stop()
            self.tabs.select(self.play_tab)
            self._scene_actions()
            return
        if not self.view or not self._controls_idle():
            self.status.set("Open a save and finish the current action before viewing the map.")
            return
        if self.map_view is None:
            from standalone_map import MapView
            self.map_view = MapView(self)
        self.status.set("")
        self.map_view.show(self.view, self.outcome)

    def _show_state(self, state, *, outcome=None):
        previous = getattr(self, "view", None)
        if previous and state and any(previous.get(k) != state.get(k) for k in _BINDING_FIELDS):
            self.outcome = ""
            self._show_proposals([])
        if outcome is not None:
            self.outcome = outcome
        self.view = state
        if state is None:
            self.character.set("Choose a save or start a new game")
            self.location.set("Scene")
            self.clock.set("")
            watch_scene = "Open a game to see the current scene."
        else:
            self.character.set("  ·  ".join(self._character_summary(state)))
            self.location.set(str(state.get("location") or "Scene"))
            world_time = state.get("world_time")
            self.clock.set(str(world_time) if world_time is not None else "")
            watch_scene = scene_text(state, "") if "exits" in state else state.get("scene") or "No scene description yet."
        self._render_scene()
        self._display(self.watch_scene, watch_scene)
        self._render_character()
        restore_map = getattr(self, "map_view", None) and self.map_view.active
        if restore_map:
            self.map_view.stop()
        self._scene_actions()
        self._preview()
        if restore_map:
            self.map_view.show(state, self.outcome)

    @staticmethod
    def _character_summary(state):
        parts = [str(state.get("player_name") or "Player")]
        if state.get("level") is not None:
            parts.append(f"Level {state['level']}")
        if state.get("hp") is not None:
            maximum = state.get("max_hp")
            hp = f"{state['hp']}/{maximum}" if maximum is not None else str(state["hp"])
            parts.append(f"HP {hp}")
        return parts

    def _render_character(self):
        if self.view is None:
            self._display(self.character_view, "Open a game to see your character.")
            return
        state = self.view
        balances = state.get("balances") or {}
        inventory = state.get("inventory") or []
        needs = state.get("needs") or {}
        sections = ["  ·  ".join(self._character_summary(state))]
        sections.append(f"Campaign  {state.get('campaign_id', '')}    Revision  {state.get('expected_revision', '')}")
        if balances:
            sections.append("Balances\n" + "\n".join(f"{amount} {currency}" for currency, amount in balances.items()))
        if state.get("production"):
            sections.append("Local production\n" + "\n".join(state["production"]))
        if "inventory" in state:
            items = [f"{item.get('qty', 0)} × {item.get('name') or item.get('item_id', 'Item')}" for item in inventory]
            sections.append("Inventory\n" + ("\n".join(items) if items else "Empty"))
            if state.get("inventory_truncated"):
                sections.append("Showing the first 64 inventory entries.")
        if needs.get("enabled"):
            values = [f"{key.capitalize()}  {needs[key]}" for key in ("hunger", "thirst", "fatigue", "exposure")
                      if needs.get(key) is not None]
            if values:
                sections.append("Needs\n" + "  ·  ".join(values))
        self._display(self.character_view, "\n\n".join(sections))

    def _render_scene(self):
        self._display(self.scene, scene_text(self.view, self.outcome))

    def _scene_actions(self):
        self._show_options(self.view.get("options", []) if self.view else [], "")

    def _refresh_scene(self):
        if self._controls_idle() and self.view is not None:
            self._submit(self.session.refresh, self._show_state, message="Refreshing scene…",
                         on_error=self._clear_game)

    def _show_options(self, options, text):
        self.options = options
        self.suggestion_text = text
        self.actions_title.set("Suggestions · choose one to review" if text else "Scene actions")
        self.option_list.delete(0, "end")
        for option in options:
            self.option_list.insert("end", option["label"])
        self._option_selected()
        if getattr(self, "map_view", None) and self.map_view.active:
            self.map_view.options(options)

    def _option_selected(self):
        selection = self.option_list.curselection()
        if selection:
            content = choice_text(self.options[selection[0]])
        elif self.options:
            content = "Choose an action to see the cost, time and risks. Select Take action to try it."
        elif self.view is None:
            content = "Open a game to see your choices."
        else:
            content = "No choices shown. Try a different search or refresh the scene."
        self._display(self.option_preview, content)
        self._sync_buttons()

    def _request_edited(self, *_):
        # A suggestion belongs to one request. An edit, including a paste,
        # must not leave the old selection enabled for a different request.
        if self.suggestion_text and self.request_text.get().strip() != self.suggestion_text:
            self._scene_actions()

    def _suggest(self):
        if not self._controls_idle() or self.view is None:
            return
        text = self.free_text.get().strip()
        if not text:
            self.status.set("Describe the action you want to try.")
            return

        origin = self.view
        def show(options):
            if origin is not self.view:
                return
            if self.free_text.get().strip() != text:
                self.status.set("Request changed. Select Find actions to search again.")
                return
            self._show_options(options, text)
            if not options:
                self.status.set("No local match. Try different words or show the scene actions.")

        self._submit(lambda: self.session.suggest(text), show, message="Finding matching actions…",
                     on_error=lambda: self._show_options([], text))

    def _play_selected(self):
        if not self._controls_idle():
            return
        selection = self.option_list.curselection()
        if self.view is None or not selection:
            return
        option = self.options[selection[0]]
        proposal = {key: self.view[key] for key in _BINDING_FIELDS}
        proposal.update(capability=option["capability"], parameters=option["parameters"])
        if self.suggestion_text:
            proposal["player_text"] = self.suggestion_text
        previous = self.view
        def played(receipt):
            if self.free_text.get().strip() == proposal.get("player_text", ""):
                self.free_text.delete(0, "end")
            self._record_decision(previous, receipt["proposal_id"], receipt, True)
        self._submit(lambda: self.session.play_local(proposal), played, message="Approved attempt in progress…",
                     on_error=lambda: self._show_options([], ""))

    def _stage(self, proposal):
        def staged(item):
            pending = {old["proposal_id"]: old for old in self.proposals}
            pending[item["proposal_id"]] = item
            self._show_proposals(list(pending.values()), selected_id=item["proposal_id"])
            self.tabs.select(self.proposals_tab)
            self.status.set("Review the proposal before you decide.")

        self._submit(lambda: self.session.stage_turn(proposal), staged, message="Preparing proposal…",
                     on_error=lambda: self._show_options([], ""))

    def _refresh_pending_periodically(self):
        if self.view is not None:
            self._submit(self.session.pending, self._show_proposals,
                         on_error=lambda: self._show_proposals([]))
        self.pending_timer = self.root.after(2000, self._refresh_pending_periodically)

    def _show_proposals(self, proposals, *, selected_id=None):
        if proposals == self.proposals and selected_id is None:
            return
        if selected_id is None and self.preview_id is not None:
            previous = next(item for item in self.proposals if item["proposal_id"] == self.preview_id)
            if previous in proposals:
                selected_id = self.preview_id
        self.proposals = proposals
        self.proposal_list.delete(0, "end")
        for index, proposal in enumerate(proposals):
            proposal_id = proposal["proposal_id"]
            option = self._matching_option(proposal)
            label = option["label"] if option else "Custom action · check details"
            self.proposal_list.insert("end", f"{index + 1}. {label}")
            if proposal_id == selected_id:
                self.proposal_list.selection_set(index)
                self.proposal_list.see(index)
        title = f"Proposals ({len(proposals)})" if proposals else "Proposals"
        self.tabs.tab(self.proposals_tab, text=title)
        self._preview()

    def _preview(self):
        selection = self.proposal_list.curselection()
        self.preview_id = None
        content = ("Select a request to see its terms." if self.proposals else
                   "Nothing to review. Choose an action directly in Play.")
        if selection:
            proposal = self.proposals[selection[0]]
            self.preview_id = proposal["proposal_id"]
            option = self._matching_option(proposal)
            if option:
                lines = ["Awaiting approval", choice_text(option, pending=True)]
            else:
                lines = ["Awaiting approval", "No verified scene quote for this proposal. It may have costs.",
                         "Check the exact parameters below. Reject and refresh the scene if unsure."]
            if not option or self.show_parameters.get():
                lines.extend((f"Proposal ID  {self.preview_id}", f"Action  {proposal['capability']}"))
                if proposal.get("turn_id"):
                    lines.append(f"Turn ID  {proposal['turn_id']}")
                lines.extend(("", "Exact parameters", _json(proposal["parameters"])))
            content = "\n".join(lines)
        self._display(self.proposal_preview, content)
        self._sync_buttons()

    def _matching_option(self, proposal):
        if self.view is None or any(key not in proposal or proposal[key] != self.view.get(key)
                                    for key in _BINDING_FIELDS):
            return None
        capability = proposal["capability"]
        parameters = proposal["parameters"]
        from world_engine.action_contracts import validate_action

        for option in self.view.get("options", []) + (self.options if self.suggestion_text else []):
            if option["capability"] != capability:
                continue
            raw = option["parameters"]
            try:
                matches = validate_action(capability, raw) == validate_action(capability, parameters)
            except ValueError:
                matches = raw == parameters
            if matches:
                return option
        # A bridge wait need not equal a preset. Only describe a positive,
        # ordinary wait if this scene actually offers one. Resume/cancel
        # and custom reasons still require their own exact review.
        if (capability == "world.advance" and type(parameters.get("minutes")) is int
                and parameters["minutes"] > 0 and not parameters.get("activity_id")
                and parameters.get("reason", "elapsed time") == "elapsed time"
                and any(o["capability"] == capability and not o["parameters"].get("activity_id")
                        and o["parameters"].get("minutes", 0) > 0 for o in self.view.get("options", []))):
            return {"label": f"Wait {parameters['minutes']} min", "capability": capability,
                    "parameters": parameters}
        return None

    def _decide(self, approve):
        proposal_id = self.preview_id
        if proposal_id is None or self.view is None:
            return
        operation = self.session.approve if approve else self.session.reject

        previous = self.view

        def decided(receipt):
            self._record_decision(previous, proposal_id, receipt, approve)

        message = "Approved attempt in progress…" if approve else "Rejecting reviewed proposal…"
        def unavailable():
            # Do not offer an immediate retry of an uncertain approval.
            self._show_proposals([])
            self.receipt_id.set(proposal_id)
            self.tabs.select(self.receipts_tab)
            self.receipt = None
            self._render_receipt()
            self.status.set("Check this receipt before retrying. Refresh the scene in Play if the save changed.")
        self._submit(lambda: operation(proposal_id), decided, message=message, on_error=unavailable)

    def _record_decision(self, previous, proposal_id, receipt, approve):
        self._show_proposals([item for item in self.proposals if item["proposal_id"] != proposal_id])
        self._show_receipt(proposal_id, receipt, reveal=not approve)
        if not approve:
            return

        def current_scene(state):
            same_player = all(previous.get(k) == state.get(k) for k in ("campaign_id", "actor_id", "save_slot_id"))
            if not same_player:
                self._clear_game()
                self._show_state(state)
                return
            # Refresh can replace the scene without advancing the revision.
            if (previous["session"] != state["session"] or
                    receipt.get("revision_after", previous["expected_revision"]) != state["expected_revision"]):
                self._show_state(state, outcome="")
                self.tabs.select(self.receipts_tab)
                self.status.set("The scene has changed since this attempt. Its result is in Receipts.")
                return
            # An illustration brief is guidance for a renderer, not story text.
            cue = receipt.get("capability") == "visual.cue" and receipt.get("status") == "completed"
            self._show_state(state, outcome="" if cue else receipt_text(receipt))
            self.tabs.select(self.play_tab)
            if cue:
                brief = (receipt.get("result") or {}).get("illustration_brief")
                self.status.set("Illustration brief ready in Receipts." if brief else
                                "No new illustration requested for this scene.")

        # Pair a receipt with its own resulting scene only.
        self._submit(self.session.get_state, current_scene, on_error=self._clear_game)

    def _copy_state(self):
        if self.view is None:
            return

        def copy(state):
            self.root.clipboard_clear()
            self.root.clipboard_append(_json(state))
            self.status.set("Current state JSON copied.")

        self._submit(self.session.get_state, copy, message="Reading current state…")

    def _read_manual(self):
        if not self._controls_idle():
            return None
        try:
            value = json.loads(self.manual_input.get("1.0", "end"))
        except json.JSONDecodeError as exc:
            self.status.set(f"Invalid JSON at line {exc.lineno}, column {exc.colno}.")
            return None
        if not isinstance(value, dict):
            self.status.set("Paste a JSON object.")
            return None
        return value

    def _manual_stage(self):
        if self.view is not None:
            value = self._read_manual()
            if value is not None:
                self._stage(value)

    def _manual_setup(self):
        value = self._read_manual()
        if value is not None:
            self._new_dialog(setup=value)

    def _lookup_receipt(self):
        if not self._controls_idle() or self.view is None:
            return
        proposal_id = self.receipt_id.get().strip()
        if not proposal_id:
            self.status.set("Enter the full proposal ID.")
            return
        self._submit(lambda: self.session.get_receipt(proposal_id),
                     lambda receipt: self._show_receipt(proposal_id, receipt), message="Looking up receipt…")

    def _show_receipt(self, proposal_id, receipt, *, reveal=True):
        self.receipt_id.set(proposal_id)
        self.receipt = receipt
        self.receipt_details.set(False)
        self._render_receipt()
        if reveal:
            self.tabs.select(self.receipts_tab)

    def _render_receipt(self):
        if self.receipt is None:
            self.receipt_toggle.state(["disabled"])
            content = "Review a proposal or enter its full ID to see the receipt."
        else:
            self.receipt_toggle.state(["!disabled"])
            receipt = self.receipt
            content = receipt_text(receipt)
            if receipt.get("turn_id"):
                content += f"\nTurn ID  {receipt['turn_id']}"
            if self.receipt_details.get():
                details = {key: value for key, value in receipt.items() if key not in {"summary", "turn_id"}}
                content += "\n\n" + _json(details)
        self._display(self.receipt_view, content)


def run_window(session):
    """Open the desktop player with the supplied local session."""
    root = tk.Tk()
    _PlayerWindow(root, session)
    root.mainloop()
