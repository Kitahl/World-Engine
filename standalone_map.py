"""Lamplight. A local view of published choices, with no simulation clock."""
import tkinter as tk
from tkinter import font
from copy import deepcopy
from standalone_glyphs import render, is_demo_state
from standalone_presentation import choice_text, scene_text

INK, PANEL, GOLD, PAPER, CYAN = "#030408", "#100f19", "#ecc278", "#fff1cd", "#50ffff"


class MapView(tk.Frame):
    def __init__(self, owner):
        super().__init__(owner.root, bg=INK)
        self.owner = owner
        self.active = False
        self.timer = self.resize = None
        self.motion = True
        self.state = None
        self.targets = []
        self.generation = self.frame = 0
        self.focused = -1
        self.pool = []
        self.mono = font.Font(self, family="Consolas", size=-16)
        self.hud = font.Font(self, family="Georgia", size=-18)
        self.canvas = c = tk.Canvas(self, bg=INK, highlightthickness=0, takefocus=True)
        strip = tk.Frame(self, bg=INK, highlightbackground=GOLD, highlightthickness=1)
        strip.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        c.pack(fill="both", expand=True)
        self.story = tk.Label(strip, anchor="w", fg=PAPER, bg=INK, font=self.hud)
        self.story.pack(fill="x", padx=12, pady=6)
        line = tk.Frame(strip, bg=INK)
        line.pack(fill="x", padx=10, pady=(0, 8))

        def button(parent, label, callback):
            return tk.Button(parent, text=label, command=callback, fg=GOLD, bg=PANEL,
                             activebackground="#343044", activeforeground=PAPER, relief="flat",
                             padx=9, pady=4, font=("Segoe UI", 10))
        self.story_button = button(line, "Story  Esc", owner._toggle_map)
        self.story_button.pack(side="right")
        self.effects = button(line, "Motion on", self.toggle_motion)
        self.effects.pack(side="right", padx=3)
        button(line, "Actions", owner._scene_actions).pack(side="right")
        button(line, "Find  ↵", owner._suggest).pack(side="right", padx=4)
        self.entry = tk.Entry(line, textvariable=owner.request_text, fg=PAPER, bg=PANEL,
                              insertbackground=CYAN, font=self.hud, relief="flat", highlightthickness=1,
                              highlightbackground="#806138", highlightcolor=GOLD)
        self.entry.pack(fill="x", expand=True, ipady=4)
        self.hint = tk.Label(self.entry, text="What do you do?", font=("Georgia", 11, "italic"),
                             bg=PANEL, fg="#bda787")
        self.hint.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.entry.bind("<Return>", lambda e: owner._suggest())
        self.entry.bind("<FocusIn>", lambda e: self.hint.place_forget())
        self.entry.bind("<FocusOut>", self._hint)
        self.entry.bind("<Escape>", self.back)
        self.panel = p = tk.Frame(c, bg=PANEL, highlightbackground=GOLD, highlightthickness=1)
        self.title = tk.Label(p, fg=GOLD, bg=PANEL, font=("Georgia", 13), anchor="w")
        self.title.pack(fill="x", padx=10, pady=6)
        buttons = tk.Frame(p, bg=PANEL)
        buttons.pack(side="bottom", fill="x", padx=8, pady=6)
        button(buttons, "Back", self.dismiss).pack(side="left")
        self.commit = button(buttons, "Take action", self.confirm)
        self.commit.pack(side="right")
        self.details = tk.Text(p, wrap="word", bg=PANEL, fg=PAPER, height=8,
                               relief="flat", font=("Segoe UI", 10), state="disabled")
        self.details.pack(side="bottom", fill="x", padx=10)
        scroll = tk.Scrollbar(p)
        scroll.pack(side="right", fill="y")
        self.list = tk.Listbox(p, bg=INK, fg=PAPER, selectbackground="#18404b",
                               selectforeground=CYAN, exportselection=False, font=("Segoe UI", 11),
                               relief="flat", yscrollcommand=scroll.set)
        scroll.configure(command=self.list.yview)
        self.list.pack(fill="both", expand=True, padx=(8, 0))
        self.list.bind("<<ListboxSelect>>", self.review)
        self.list.bind("<Return>", lambda e: self.commit.focus_set())
        for widget in (self.list, self.details, self.commit, c):
            widget.bind("<Escape>", self.back)
        c.bind("<Configure>", self.schedule)
        c.bind("<Button-1>", self.click)
        c.bind("<Motion>", self.hover)
        c.bind("<Leave>", lambda e: self.highlight(-1))
        c.bind("<Return>", lambda e: self.select(self.focused) if self.focused >= 0 else owner._scene_actions())
        for key in ("Up", "Down", "Right", "Left", "w", "a", "s", "d"):
            c.bind("<"+key+">", self.navigate)
        owner.status.trace_add("write", lambda *_: self.message())
        owner.request_text.trace_add("write", self.edited)

    def edited(self, *_):
        self._hint()
        if self.active:
            self.generation += 1
            self.dismiss(focus=False)

    def _hint(self, *_):
        if not self.entry.get() and self.focus_get() != self.entry:
            self.hint.place(x=6, rely=.5, anchor="w")
        else:
            self.hint.place_forget()

    def back(self, *_):
        if self.panel.winfo_manager():
            self.dismiss()
        else:
            self.owner._toggle_map()
        return "break"

    def dismiss(self, focus=True):
        self.panel.place_forget()
        self.review_token = None
        if focus and self.active:
            self.canvas.focus_set()

    def stop(self):
        self.active = False
        self.generation += 1
        for token in (self.resize, self.timer):
            if token:
                self.after_cancel(token)
        self.timer = self.resize = None
        self.dismiss(False)
        self.place_forget()
        self.state = None
        self.targets = []
        self.focused = -1

    def show(self, state, outcome=""):
        self.stop()
        if state is None:
            return
        self.state = deepcopy(state)
        self.active = True
        self.frame = 0
        self.focused = -1
        self.canvas.delete("all")
        self.pool.clear()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.lift()
        self.canvas.focus_set()
        self._hint()
        self.prose = " ".join(scene_text(state, outcome).split())
        self.message()
        self.draw()
        self.animate()

    def message(self):
        if self.active:
            text = self.owner.status.get() or self.prose
            if self.focused >= 0 and self.focused < len(self.targets):
                text = self.targets[self.focused][4] + "   ·   " + text
            limit = max(38, (self.winfo_width()-50)//max(1, self.hud.measure("n")))
            self.story.configure(text=text if len(text)<=limit else text[:limit-1]+"…")

    def schedule(self, *_):
        if self.active:
            if self.resize:
                self.after_cancel(self.resize)
            self.resize = self.after_idle(self.redraw)

    def redraw(self):
        self.resize = None
        self.canvas.delete("focus")
        self.generation += 1
        self.dismiss(False)
        self.focused = -1
        self.draw()

    def toggle_motion(self):
        self.motion = not self.motion
        self.effects.configure(text="Motion on" if self.motion else "Motion off")
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        self.animate()

    def animate(self):
        self.timer = None
        if self.active and self.motion:
            self.timer = self.after(155, self.tick)

    def tick(self):
        self.timer = None
        if self.active and self.motion and self.winfo_viewable() and not self.panel.winfo_manager():
            self.frame = (self.frame+1) % 360
            self.draw()
        self.animate()

    def draw(self):
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        if not self.active or w < 100 or h < 100:
            return
        if not self.frame or getattr(self, "size", None) != (w,h):
            self.size = w,h
            self.hud.configure(size=-max(15,min(24,h//32)))
            self.mono.configure(size=-max(11,min(w//54,h//41,29)))
            self.dx = self.mono.measure("M")
            self.dy = self.mono.metrics("linespace")
            self.cols, self.rows = w//self.dx, h//self.dy
            self.ox = (w-self.dx*self.cols)//2
            self.oy = (h-self.dy*self.rows)//2
            self.message()
        try:
            runs, self.targets = render(self.state, self.cols, self.rows, self.frame)
        except Exception:
            self.stop()
            self.owner.status.set("Map unavailable. Continue in Story.")
            return
        for i, run in enumerate(runs):
            x,y,text,color = run
            if i >= len(self.pool):
                item = c.create_text(0,0, anchor="nw", font=self.mono)
                self.pool.append((item,None))
            item, old = self.pool[i]
            if run != old or self.frame == 0 or getattr(self, "drawn_size", None) != (w,h):
                c.coords(item,self.ox+x*self.dx,self.oy+y*self.dy)
                c.itemconfigure(item,text=text,fill=color,state="normal")
                self.pool[i] = item,run
        self.drawn_size = w,h
        for i in range(len(runs),len(self.pool)):
            item,old = self.pool[i]
            if old:
                c.itemconfigure(item,state="hidden")
                self.pool[i] = item,None
        clock = str(self.state.get("world_time") or "").split("T")[-1][:5]
        weather = (self.state.get("weather") or {}).get("condition","")
        c.delete("hud")
        for at,label,anchor in [(18,self.state.get("location","")[:28],"nw"),
                                (w-18,"  ·  ".join(filter(None,[clock,weather,"" if is_demo_state(self.state) else "Schematic"])),"ne")]:
            t = c.create_text(at,9,text=label,anchor=anchor,font=self.hud,fill=PAPER,tags="hud")
            l,u,r,b = c.bbox(t)
            box = c.create_rectangle(l-8,u-4,r+8,b+4,outline=GOLD,fill=INK,tags="hud")
            c.tag_lower(box,t)
        c.tag_raise("focus")

    def highlight(self, i):
        if i == self.focused:
            return
        self.focused = i
        self.canvas.delete("focus")
        if i >= 0:
            x,y,w,h,*_ = self.targets[i]
            a,b = self.ox+x*self.dx,self.oy+y*self.dy
            self.canvas.create_rectangle(a,b,a+w*self.dx,b+h*self.dy,outline=GOLD,tags="focus")
        self.message()

    def hit(self,e):
        for i,(x,y,w,h,*_) in enumerate(self.targets):
            if x <= (e.x-self.ox)/self.dx < x+w and y <= (e.y-self.oy)/self.dy < y+h:
                return i
        return -1

    def hover(self,e):
        self.highlight(self.hit(e))

    def click(self,e):
        self.dismiss()
        self.select(self.hit(e))

    def navigate(self,e):
        if self.targets:
            sign = -1 if e.keysym in ("Up","Left","w","a") else 1
            self.highlight((self.focused+sign)%len(self.targets))
        return "break"

    def pick(self,i):
        token = self.generation
        def apply():
            if (self.active and token == self.generation and self.owner.view == self.state
                    and self.owner._controls_idle() and 0 <= i < len(self.targets)):
                *_,label,indices = self.targets[i]
                self.owner._show_options([self.state["options"][j] for j in indices],"")
                self.title.configure(text=label)
        return apply

    def select(self,i):
        self.pick(i)()

    def options(self, options):
        self.generation += 1
        self.review_token = (self.generation,deepcopy(options),self.entry.get())
        self.panel.place(relx=.985,rely=.085,anchor="ne",relwidth=.52,relheight=.86)
        self.title.configure(text="Choose an action" if options else "No matching action")
        self.list.delete(0,"end")
        for opt in options:
            self.list.insert("end",opt["label"])
        if options:
            self.list.selection_set(0)
        self.review()
        self.list.focus_set()

    def review(self,*_):
        selected = self.list.curselection()
        self.owner.option_list.selection_clear(0,"end")
        if selected:
            self.owner.option_list.selection_set(selected[0])
        self.owner._option_selected()
        text = choice_text(self.owner.options[selected[0]]) if selected else "Try another target or open Actions."
        self.details.configure(state="normal")
        self.details.delete("1.0","end")
        self.details.insert("1.0",text)
        self.details.configure(state="disabled")
        self.commit.configure(state="normal" if selected else "disabled")

    def confirm(self):
        o = self.owner
        if (self.active and o._controls_idle() and self.review_token == (self.generation,o.options,self.entry.get())
                and o.view == self.state and self.list.curselection()):
            self.review()
            self.dismiss()
            o._play_selected()
