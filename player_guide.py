"""Desktop Codex. All navigation stays inside this tab."""
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from world_engine.player_codex import ARTICLES, SECTIONS, SYSTEMS, find, note

SECTION = {i: name for name, ids in SECTIONS.items() for i in ids}


class Guide:
    def __init__(self, tab):
        tab.columnconfigure(1, weight=1)
        tab.columnconfigure(0, weight=0)
        self.query = tk.StringVar(master=tab)
        self.search = ttk.Entry(tab, textvariable=self.query, width=24)
        self.search.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tools = ttk.Frame(tab)
        tools.grid(row=0, column=1, sticky="ew", padx=8, pady=(0, 8))
        ttk.Button(tools, text="All topics", command=self.home).pack(side="left")
        self.back = ttk.Button(tools, text="Back", command=self.previous)
        self.back.pack(side="left", padx=4)
        ttk.Label(tools, text="Search by topic or number").pack(side="left")
        menu = ttk.Frame(tab)
        menu.grid(row=1, column=0, sticky="nsew")
        menu.configure(width=245, height=150)
        menu.pack_propagate(False)
        self.tree = tree = ttk.Treeview(menu, show="tree", selectmode="browse", height=8)
        tree.column("#0", width=225, minwidth=100, stretch=False)
        horizontal = ttk.Scrollbar(menu, orient="horizontal", command=tree.xview)
        horizontal.pack(side="bottom", fill="x")
        tree.configure(xscrollcommand=horizontal.set)
        bar = ttk.Scrollbar(menu, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        self.page = page = ScrolledText(tab, wrap="word", width=22, height=8, padx=18, pady=15,
            font=("Georgia", 12), background="#faf6ed", foreground="#242e2b", spacing3=7)
        page.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        page.tag_configure("heading", font=("Georgia", 19, "bold"))
        page.tag_configure("caption", font=("Segoe UI", 10, "bold"), foreground="#865223")
        self.history = []
        self.current = None
        self.query.trace_add("write", self.refresh)
        tree.bind("<<TreeviewSelect>>", self.select)
        self.search.bind("<Return>", lambda e: self.open_first())
        self.refresh()

    def focus(self):
        self.search.focus_set()
        self.search.selection_range(0, "end")

    def home(self):
        self.query.set("")
        self.focus()

    def refresh(self, *_):
        tree = self.tree
        tree.delete(*tree.get_children())
        q = self.query.get().strip()
        self.first = None
        if q:
            results = find(q)
            for key in results:
                tree.insert("", "end", iid=str(key), text=ARTICLES[key][0])
            self.first = results[0] if results else None
        else:
            for group, (body, starts) in SYSTEMS.items():
                tree.insert("", "end", iid=group, text=group)
                for start in starts:
                    name = SECTION[start]
                    parent = tree.insert(group, "end", text=name, values=(name,))
                    for key in SECTIONS[name]:
                        tree.insert(parent, "end", text=ARTICLES[key][0], values=(key,))
        tree.column("#0", width=320 if q else 390)
        self.show(self.first, record=False)
        self.history.clear()
        self.back.configure(state="disabled")

    def open_first(self):
        if self.first:
            self.tree.selection_set(str(self.first))
            self.tree.focus_set()
            self.tree.focus(str(self.first))

    def select(self, _):
        for node in self.tree.selection():
            values = self.tree.item(node, "values")
            key = str(values[0]) if values else node
            self.show(int(key) if key.isdecimal() else key)
            if self.tree.get_children(node):
                self.tree.item(node, open=True)

    def previous(self):
        if self.history:
            self.tree.selection_remove(*self.tree.selection())
            self.show(self.history.pop(), record=False)

    def show(self, key, record=True):
        if record and self.current != key:
            self.history = (self.history + [self.current])[-40:]
        self.current = key
        self.back.configure(state="normal" if self.history else "disabled")
        page = self.page
        page.configure(state="normal")
        page.delete("1.0", "end")
        def line(text, tag=""):
            page.insert("end", text + "\n", tag)
        def link(target, title):
            tag = f"link{int(page.index('end-1c').split('.')[0])}"
            page.tag_configure(tag, foreground="#135b54", underline=True)
            page.tag_bind(tag, "<Button-1>", lambda e: self.show(target))
            page.tag_bind(tag, "<Enter>", lambda e: page.configure(cursor="hand2"))
            page.tag_bind(tag, "<Leave>", lambda e: page.configure(cursor=""))
            line(title, tag)
        if key is None:
            if self.query.get().strip():
                line("No matching topic", "heading")
                line("Try a shorter word, such as farm, trade or travel.")
            else:
                line("WORLD ENGINE   /   FIELD GUIDE", "caption")
                line("How the world works", "heading")
                line("Choose a system or search above. You can read here without spending time or changing your save.")
                line("For your first turn, open Play, choose an action and review it. Available choices depend on your character and surroundings.")
                for group in SYSTEMS:
                    link(group, group)
        elif key in SYSTEMS:
            line(key, "heading")
            body, starts = SYSTEMS[key]
            line(body)
            for start in starts:
                link(SECTION[start], SECTION[start])
        elif key in SECTIONS:
            line(key, "heading")
            for i in SECTIONS[key]:
                link(i, ARTICLES[i][0])
        else:
            title, body, _ = ARTICLES[key]
            line(f"{SECTION[key]}   /   {key:03}", "caption")
            line(title, "heading")
            line(body)
            line(note(key), "caption")
            link(SECTION[key], "Browse " + SECTION[key].lower())
            ids = SECTIONS[SECTION[key]]
            pos = ids.index(key)
            for i in ids[max(0,pos-1):pos+2]:
                if i != key:
                    link(i, ARTICLES[i][0])
        page.configure(state="disabled", cursor="")
        page.yview_moveto(0)

