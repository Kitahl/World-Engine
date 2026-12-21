"""Local World Engine player. Only the game process opens the world database.
Desktop reads a published player view and writes proposals in a separate inbox.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading


class PlayerError(ValueError):
    """A message appropriate for the player, without provider diagnostics."""


def data_dir():
    override = os.environ.get("WORLD_ENGINE_PLAYER_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return (Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
            / "WorldEnginePlayer57").resolve()


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _open_engine(root):
    # The legacy HTTP controller constructs its engine on import. Bind the
    # dedicated local profile first and refuse to borrow an existing server.
    db = root / "campaigns.sqlite3"
    if "app" in sys.modules and Path(sys.modules["app"].DB_PATH).resolve() != db:
        raise PlayerError("Start the standalone player in its own process.")
    os.environ["WORLD_ENGINE_DATA_DIR"] = str(root)
    os.environ["WORLD_ENGINE_DB"] = str(db)
    import app
    if Path(app.DB_PATH).resolve() != db:
        raise PlayerError("The player profile does not match this process.")
    return app


_BINDING = ("session", "campaign_id", "actor_id", "expected_revision", "expected_catalog_hash")
_FIELDS = {*_BINDING, "capability", "parameters", "player_text"}


def _binding(state):
    return {key: state[key] for key in _BINDING}


def _validate(proposal, state):
    from world_engine.action_contracts import validate_action, ActionContractError

    if not isinstance(proposal, dict) or set(proposal) - _FIELDS or not (_FIELDS - {"player_text"}) <= set(proposal):
        raise PlayerError("Use the current proposal template with one capability and its parameters.")
    if type(proposal["expected_revision"]) is not int or _binding(proposal) != _binding(state):
        raise PlayerError("This proposal is for another session or revision. Refresh the scene.")
    cap = proposal["capability"]
    if not isinstance(cap, str) or cap not in state["capabilities"]:
        raise PlayerError("Choose an available capability from this scene.")
    words = proposal.get("player_text", "")
    if not isinstance(words, str) or len(words) > 2000:
        raise PlayerError("Keep the player request under 2,001 characters.")
    try:
        if len(_encode(proposal).encode()) > 32000:
            raise PlayerError("The proposal is too large.")
        params = validate_action(cap, proposal["parameters"])
    except ActionContractError as exc:
        raise PlayerError(f"Invalid parameters for {cap}. Check the current action schema.") from exc
    if state.get("creature"):
        from world_engine.creature_access import permits
        if not permits(state["creature"], cap, params):
            raise PlayerError("Choose an available creature action.")
    return {**_binding(state), "capability": cap, "parameters": params, "player_text": words}


class PlayerSession:
    def __init__(self, *, bridge=False):
        self.root = data_dir()
        self.inbox = self.root / "player-inbox.sqlite3"
        self._bridge = bridge
        self._app = None
        self._lock = threading.RLock()

    @contextmanager
    def _connection(self, *, write=False, create=False):
        import sqlite3
        if not create and not self.inbox.is_file():
            raise PlayerError("Open World Engine Player and select a save first.")
        db = sqlite3.connect(self.inbox.as_uri() + "?mode=" + ("rwc" if create else "rw" if write else "ro"),
                             uri=True, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if self._bridge and not self._access_enabled(db):
                    raise PlayerError("ChatGPT access is off. Enable it in the World Engine window.")
                yield db
        finally:
            db.close()

    def start(self):
        """Local controller only. No default campaign is created."""
        if self._bridge:
            raise PlayerError("Open the local game window to play.")
        with self._lock:
            if self._app is None:
                self.root.mkdir(parents=True, exist_ok=True)
                self._app = _open_engine(self.root)
                with self._connection(write=True, create=True) as db:
                    db.execute("CREATE TABLE IF NOT EXISTS scene (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
                    db.execute("""CREATE TABLE IF NOT EXISTS desktop_preferences (
                        id INTEGER PRIMARY KEY CHECK(id=1),
                        chatgpt_enabled INTEGER NOT NULL CHECK(chatgpt_enabled IN (0,1)))""")
                    db.execute("INSERT OR IGNORE INTO desktop_preferences VALUES(1,1)")
                    db.execute("""CREATE TABLE IF NOT EXISTS local_observation (
                        slot TEXT, campaign TEXT, actor TEXT, place TEXT, revision INTEGER,
                        samples TEXT, changes TEXT, PRIMARY KEY(slot,campaign,actor,place))""")
                    db.execute("""CREATE TABLE IF NOT EXISTS proposals (
                        id TEXT PRIMARY KEY, slot TEXT NOT NULL, actor TEXT NOT NULL,
                        body TEXT NOT NULL, status TEXT NOT NULL, receipt TEXT, turn_id TEXT)""")
                    db.execute("CREATE INDEX IF NOT EXISTS proposal_owner ON proposals(slot, actor, status)")
                self._recover()
                self._invalidate()
        return self._app

    @staticmethod
    def _access_enabled(db):
        # The preference belongs to the desktop profile, never to a campaign.
        # Existing profiles without a preferences table retain their previous behavior.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desktop_preferences'").fetchone():
            return True
        row = db.execute("SELECT chatgpt_enabled FROM desktop_preferences WHERE id=1").fetchone()
        return bool(row and row[0] == 1)

    def chatgpt_enabled(self):
        if not self.inbox.is_file():
            return True
        with self._connection() as db:
            return self._access_enabled(db)

    def set_chatgpt_enabled(self, enabled):
        if self._bridge or type(enabled) is not bool:
            raise PlayerError("Change ChatGPT access in the local game window.")
        with self._lock:
            self.start()
            with self._connection(write=True) as db:
                if self._access_enabled(db) == enabled:
                    return enabled
                if not enabled and db.execute(
                    "SELECT 1 FROM proposals WHERE status IN ('pending','applying') LIMIT 1"
                ).fetchone():
                    raise PlayerError("Review or decline pending proposals before turning ChatGPT off.")
                db.execute("UPDATE desktop_preferences SET chatgpt_enabled=? WHERE id=1", (int(enabled),))
                return enabled

    @staticmethod
    def _state(db):
        row = db.execute("SELECT body FROM scene WHERE id=1").fetchone()
        if not row:
            raise PlayerError("Choose or create a campaign in the game window.")
        return json.loads(row["body"])

    def get_state(self, capability=None, *, query=None, offset=0, page_size=None):
        with self._connection() as db:
            state = self._state(db)
        if query is not None or page_size is not None or offset != 0 or (self._bridge and len(state["options"]) > 200):
            from standalone_presentation import choice_details
            from world_engine.choice_discovery import named_choice_capability, rank_choices, request_words
            if type(offset) is not int or offset < 0:
                raise PlayerError("Use a nonnegative whole number for the first choice.")
            size = 8 if page_size is None else page_size
            if type(size) is not int or not 1 <= size <= 16:
                raise PlayerError("Request between 1 and 16 choices.")
            if query is not None and (not isinstance(query, str) or len(query) > 500):
                raise PlayerError("Keep the search within 500 characters.")
            # This process has access only to the player's published view.
            # Rank before slicing so a later match or ambiguity stays visible.
            choices = state["options"]
            if capability is not None:
                choices = [c for c in choices if c["capability"] == capability]
            if query and query.strip():
                choices = rank_choices(query, choices, limit=max(1, len(choices)))
            page = choices[offset:offset + size]
            state["options"] = page
            state["option_details"] = [choice_details(choice) for choice in page]
            state["selection"] = {
                "total": len(choices), "offset": offset,
                "next_offset": offset + size if offset + size < len(choices) else None,
                "next_step": ("Refresh or use a named discovery search." if not page else
                              "Ask which choice the player wants." if len(choices) > 1 else
                              "Review this suggestion before staging it."),
            }
            if query and query.strip():
                target_cap = named_choice_capability(query)
                state["selection"]["scope"] = "published_choices"
                exact_label = (len(choices) == 1
                               and choices[0]["label"].strip().casefold() == query.strip().casefold())
                if not request_words(query):
                    state["selection"]["next_step"] = "Ask what action the player wants."
                elif (not exact_label and target_cap in state["capabilities"]
                        and capability in (None, target_cap)
                        and "player.discovery.interact" in state["capabilities"]
                        and state.get("watch_hold") != "Combat needs your attention."
                        and (not choices or any(c["capability"] == target_cap for c in choices))):
                    state["selection"]["discovery_capability"] = target_cap
                    if len(choices) == 0:
                        state["selection"]["next_step"] = "Use scoped discovery to check for a later target."
                    elif len(choices) == 1:
                        state["selection"]["next_step"] = "Check for other targets with scoped discovery."
        if capability is not None:
            if capability not in state["capabilities"]:
                raise PlayerError("This capability is unavailable.")
            from world_engine.action_contracts import action_input_schema
            state["schema"] = action_input_schema(capability)
            state["schema_for"] = capability
        return state

    def stage_turn(self, proposal):
        with self._connection(write=True) as db:
            state = self._state(db)
            clean = _validate(proposal, state)
            body = _encode(clean)
            row = db.execute("SELECT id FROM proposals WHERE status='pending' AND body=?", (body,)).fetchone()
            pid = row["id"] if row else "turn_desktop_" + secrets.token_hex(16)
            if not row:
                if db.execute("SELECT count(*) FROM proposals WHERE status='pending'").fetchone()[0] >= 16:
                    raise PlayerError("Review the pending proposals in World Engine first.")
                db.execute("INSERT INTO proposals(id,slot,actor,body,status) VALUES(?,?,?,?,'pending')",
                           (pid, state["save_slot_id"], state["actor_id"], body))
        return {**clean, "proposal_id": pid, "status": "pending"}

    def pending(self):
        if not self.inbox.exists():
            return []
        with self._connection() as db:
            if not db.execute("SELECT 1 FROM scene").fetchone():
                return []
            state = self._state(db)
            return [dict(json.loads(r["body"]), proposal_id=r["id"], status=r["status"])
                    for r in db.execute("SELECT * FROM proposals WHERE slot=? AND actor=? AND status='pending' ORDER BY rowid",
                                        (state["save_slot_id"], state["actor_id"]))]

    @staticmethod
    def _lookup(db, pid, state):
        row = db.execute("SELECT * FROM proposals WHERE id=? AND slot=? AND actor=?",
                         (pid, state["save_slot_id"], state["actor_id"])).fetchone()
        if not row:
            raise PlayerError("Proposal unavailable for this player.")
        return row

    def get_receipt(self, proposal_id):
        with self._connection() as db:
            row = self._lookup(db, proposal_id, self._state(db))
            return (json.loads(row["receipt"]) if row["receipt"] else
                    {"proposal_id": proposal_id, "status": row["status"], "summary": row["status"].replace("_", " ")})

    def reject(self, proposal_id):
        with self._connection(write=True) as db:
            row = self._lookup(db, proposal_id, self._state(db))
            if row["status"] != "pending":
                raise PlayerError("Only a pending proposal can be declined.")
            db.execute("UPDATE proposals SET status='declined' WHERE id=?", (proposal_id,))
        return self.get_receipt(proposal_id)

    def list_saves(self):
        app = self.start()
        return [dict(s, ready_to_play=bool(s["active_character"])) for s in app.engine.list_save_slots()["slots"]]

    def _invalidate(self):
        with self._connection(write=True) as db:
            db.execute("DELETE FROM scene")
            db.execute("UPDATE proposals SET status='stale' WHERE status='pending'")

    def new_game(self, name, setting, hero, concept="", *, setup=None, origin=None):
        with self._lock:
            app = self.start()
            if setup is not None and not isinstance(setup, dict):
                raise PlayerError("Use one campaign_setup JSON object.")
            spec = dict(setup or {})
            if origin is not None:
                spec["origin"] = origin
            spec.setdefault("title", name.strip() or "New adventure")
            spec.setdefault("seed", secrets.token_hex(12))
            spec.setdefault("namespace", "adventure")
            spec.setdefault("player_name", hero.strip() or "Mira")
            spec.setdefault("player_concept", (concept or "").strip() or "Level 1 traveler")
            if setting.strip():
                spec.setdefault("premise", setting.strip())
            if not setup or set(setup) == {"wild_creature_profile"}:
                spec.update(enable_starter_farm=True, enable_starter_business_offer=True,
                            enable_institution_favor=True, enable_wildlife_stock=True)
            try:
                brief = app.CampaignBootstrapRequest.model_validate(spec)
                request = app.ResolveTurnRequest(mode="new_game", save_name=brief.title or "New game")
            except ValueError as exc:
                if "creature_profile" in spec or "wild_creature_profile" in spec:
                    raise PlayerError(
                        "Choose one supported creature profile. Custom creatures need body_tags, "
                        "manipulators, terrain and diet. Check life stages. Creature players cannot "
                        "use a human origin, farm, business or favor."
                    ) from exc
                raise PlayerError("Invalid setup. Check the name, setting, counts and character fields.") from exc
            self._invalidate()
            slot = app.resolve_turn(request)
            try:
                ready = app.resolve_turn(app.ResolveTurnRequest(
                    mode="bootstrap", campaign_id=slot["campaign_id"],
                    save_slot_id=slot["save_slot_id"], campaign_setup=brief))
            except Exception as exc:
                detail = getattr(exc, "detail", None)
                if (getattr(exc, "status_code", None) == 422 and isinstance(detail, dict)
                        and detail.get("code") == "WORLD_BOOTSTRAP_START_UNAVAILABLE"):
                    reason = {
                        "routes": "A settlement or freight depot is out of reach.",
                        "staffing": "A market or inn has no local operator.",
                        "employment": "A starting job lacks a funded shift.",
                        "supplies": "The starting supplies or market demand are insufficient.",
                    }.get(detail.get("reason"), "This starting setup is unavailable.")
                    raise PlayerError(
                        f"{reason} Choose another seed or adjust your starting options. "
                        "Your existing adventures are unchanged."
                    ) from exc
                if (getattr(exc, "status_code", None) == 422 and isinstance(detail, dict)
                        and detail.get("code") == "WORLD_BOOTSTRAP_STARTING_TERRAIN_UNAVAILABLE"):
                    raise PlayerError(
                        "This map has no land matching your starting terrain. "
                        "Choose another seed or change the starting terrain and its matching climate. "
                        "Your existing adventures are unchanged."
                    ) from exc
                raise PlayerError("World generation failed. The new slot was left separate from existing adventures.") from exc
            return self._publish(ready["save_slot_id"], secrets.token_hex(16))

    def resume(self, slot_id):
        with self._lock:
            app = self.start()
            self._invalidate()
            ready = app.resolve_turn(app.ResolveTurnRequest(mode="resume", save_slot_id=slot_id))
            if ready.get("status") != "ready":
                raise PlayerError("This slot has no playable character. Choose a ready save or create a world.")
            return self._publish(slot_id, secrets.token_hex(16))

    def refresh(self):
        """Rebuild this local view. Never switch saves or silently approve old proposals."""
        with self._lock:
            app = self.start()
            current = self.get_state()
            slot = app.engine.get_active_save_slot()
            if (not slot or slot["slot_id"] != current["save_slot_id"]
                    or slot["campaign_id"] != current["campaign_id"]
                    or (slot["active_character"] or {}).get("id") != current["actor_id"]):
                self._invalidate()
                raise PlayerError("The active save changed. Choose Continue to review the character.")
            return self._publish(slot["slot_id"], current["session"], refreshing=current)

    def suggest(self, text):
        from world_engine.action_contracts import ActionContractError, validate_action
        from world_engine.action_proposals import propose_actions
        from world_engine.choice_discovery import named_choice_capability, rank_choices, request_words
        state = self.get_state()
        if not text.strip():
            return state["options"]
        words = request_words(text)
        if not words:
            return []
        match = re.fullmatch(r"wait (\d{1,5}) (minute|hour|day)s?", text.strip(), re.I)
        if match:
            minutes = int(match[1]) * {"minute": 1, "hour": 60, "day": 1440}[match[2].lower()]
            if not any(o["capability"] == "world.advance" and not o["parameters"].get("activity_id")
                       for o in state["options"]):
                return []
            try:
                validate_action("world.advance", {"minutes": minutes})
            except ActionContractError:
                return []
            return [{"label": text, "capability": "world.advance", "parameters": {"minutes": minutes}}]

        if state.get("creature"):
            return rank_choices(text, state["options"], limit=16)
        engine = self.start().engine
        cid, aid = state["campaign_id"], state["actor_id"]
        target_cap = named_choice_capability(text)
        result = propose_actions(engine, cid, aid, text, limit=16, capability_id=target_cap)
        if result["ambiguous_targets"]:
            # A first-page label may appear unique until later names are checked.
            labels = [c["label"] for group in result["ambiguous_targets"] for c in group["choices"]]
            raise PlayerError("Several targets match. Please clarify before choosing. "
                              + " · ".join(labels[:6]))
        extra = [o for o in result["candidates"] if o["capability"] != "actor.move"]
        # Keep the published quotes for exits already shown. Name searches can
        # find later exits, whose quotes must pass the same filter as the menu.
        shown_exits = {way["destination_id"] for way in state["exits"]}
        late_moves = [o for o in result["candidates"] if o["capability"] == "actor.move"
                      and o["parameters"]["destination"] not in shown_exits]
        unquoted_exits = [{"destination_id": o["parameters"]["destination"],
                           "destination_name": o["label"].removeprefix("Travel to ")}
                          for o in late_moves if not o["parameters"].get("pace")]
        if unquoted_exits:
            from standalone_options import travel_options
            late_moves = travel_options(engine, cid, aid, state["location_id"], unquoted_exits, late_moves)
        offered = state["options"] + late_moves
        choices = rank_choices(text, offered, limit=max(1, len(offered)))
        if target_cap or any(word[0].isdigit() for word in words):
            extra = rank_choices(text, extra, limit=max(1, len(extra)))
        unique = {}
        published = {(o["capability"], _encode(o["parameters"])): o for o in state["options"]}
        for choice in choices + extra:
            cap = choice["capability"]
            if cap not in state["capabilities"]:
                continue
            canonical = validate_action(cap, choice["parameters"])
            key = (cap, _encode(canonical))
            if key not in unique:
                from standalone_presentation import public_choice
                unique[key] = published.get(key) or public_choice(engine, cid, aid, choice, canonical)
        return list(unique.values())

    def _publish(self, slot_id, token, *, refreshing=None):
        from world_engine.action_proposals import propose_actions, rest_options
        from world_engine.agency import AgencyKernel
        from world_engine.player_interactions import PlayerInteractionKernel
        from world_engine.action_references import _active_actor_combat_ids_db
        from standalone_options import personal_status, local_options

        app = self.start()
        engine = app.engine
        slot = engine.get_active_save_slot()
        if not slot or slot["slot_id"] != slot_id or not slot["active_character"]:
            raise PlayerError("Choose the active character again.")
        cid, aid = slot["campaign_id"], slot["active_character"]["id"]
        catalog = engine.resolve_turn(cid, mode="capabilities", enforce_pbem=True,
                                      pbem_policy_enabled=app._pbem_policy_enabled())
        caps = sorted(c["capability_id"] for c in catalog["capabilities"])
        actor = engine.get_character(cid, aid)
        loc = actor["location"]
        place = engine.get_location(cid, loc)["name"]
        from world_engine.creature_access import current, nearby, offers, WILDERNESS, WAIT
        with engine._db() as db:
            view = current(db, engine, cid, aid)
            if view:
                status, _ = personal_status(engine, db, cid, aid)
            else:
                wild = nearby(db, engine, cid, loc)
        if view:
            visible = sorted(set(caps) & {WILDERNESS, WAIT})
            scene = (f"{place} · {view['stage']} {view['species']}. "
                     f"Hunger {view['hunger']}, thirst {view['thirst']}, fatigue {view['fatigue']}. "
                     f"Scent: {view['scent']}.")
            if view["threat"]:
                scene += " You sense danger."
            if view.get("reason"):
                scene += " " + view["reason"]
            state = {
                "session": token, "save_slot_id": slot_id, "campaign_id": cid, "actor_id": aid,
                "expected_revision": slot["revision"], "expected_catalog_hash": catalog["catalog_hash"],
                "contract": catalog["action_contract_version"], "player_name": actor["name"],
                "level": actor["level"], "hp": actor["hp"], "max_hp": actor["max_hp"],
                "location": place, "location_id": loc, "world_time": slot["world_time"],
                "scene": scene, "exits": [], "weather": {}, "creature": view, **status,
                "people": [], "production": [], "services": [], "capabilities": visible,
                "options": offers(view, visible),
            }
            return self._store_state(engine, slot, state, refreshing, None)
        with engine._db() as db:
            agency = AgencyKernel(engine).public_snapshot_db(db, cid, "character", aid)
            scene = engine._player_scene_projection_db(db, cid, loc, [agency])
            local = PlayerInteractionKernel(engine)._options_db(db, cid, actor, expanded=True)
            fights = _active_actor_combat_ids_db(engine, db, cid, aid)
            holdings = []
            status, supplies = personal_status(engine, db, cid, aid, holdings=holdings)
            pending_activity = db.execute(
                """SELECT a.id,a.remaining_minutes,a.status, s.id AS shift_id
                   FROM player_activities a LEFT JOIN player_job_shifts s
                     ON s.campaign_id=a.campaign_id AND s.character_id=a.actor_id AND s.activity_id=a.id
                   WHERE a.campaign_id=? AND a.actor_id=? AND a.actor_kind='character'
                     AND a.status IN ('active','interrupted') LIMIT 1""", (cid, aid)
            ).fetchone()
        people = [{"id": n["id"], "name": n["name"]} for n in local["npcs"]]
        alive = actor["status"] == "alive" and actor["hp"] > 0
        options = []
        if alive:
            ideas = propose_actions(engine, cid, aid, limit=16)
            options = list(ideas["candidates"])
            for entry in ideas["discovery_actions"]:
                system = entry["capability"].removeprefix("player.").removesuffix(".interact")
                action = entry["parameters"].get("action", "options")
                options.append({**entry,"label": f"{system.replace('_',' ').capitalize()} · {action.replace('_',' ')}"})
        if fights and actor["status"] == "alive":
            for combat in fights:
                if not any(o["capability"] == "combat.next" for o in options):
                    options.append({"label": "Continue combat", "capability": "combat.next",
                                    "parameters": {"combat_id": combat}})
        elif alive:
            if not pending_activity and "rules.generic" in caps:
                options.extend(rest_options())
            options.extend([
                {"label": "Wait an hour", "capability": "world.advance", "parameters": {"minutes": 60}},
                {"label": "Check local food, work and safety", "capability": "population.inspect", "parameters": {}},
                {"label": "Look around", "capability": "player.interact", "parameters": {"action": "options"}},
                {"label": "Make a perception check", "capability": "rules.check",
                 "parameters": {"skill": "perception", "dc": 12}},
            ])
        extra, weather, production, samples = [], None, [], {}
        if alive and not fights:
            extra, weather, production, samples = local_options(engine, slot, caps, people, holdings)
            options = options[:10] + supplies + extra + options[10:]
            from standalone_options import travel_options
            options = travel_options(engine, cid, aid, loc, scene["exits"], options)
            from standalone_trade_offers import trade_offers
            options = trade_offers(engine, cid, aid, options, caps) + options
        if actor["status"] == "dead" and not fights and "player.social.interact" in caps:
            from world_engine.player_social import PlayerSocialKernel
            social = PlayerSocialKernel(engine).options_for_actor(cid, aid)
            options.extend(o for o in social.get("social_actions", [])
                           if o["parameters"]["action"] == "continue_successor")
        if alive:
            from standalone_party import encounter_options
            options.extend(encounter_options(engine, cid, aid, loc, people, fights))
            if "visual.cue" in caps and engine.get_visual_preferences(cid)["auto_images"]:
                if fights:
                    for battle in fights:
                        options.append({"label": "Prepare battle illustration", "capability": "visual.cue",
                                        "parameters": {"trigger_type": "battle_start", "combat_id": battle}})
                else:
                    options.append({"label": f"Prepare scene illustration · {place}", "capability": "visual.cue",
                                    "parameters": {"trigger_type": "scene_start", "location_id": loc}})
        from standalone_adventure_offers import adventure_offers
        options.extend(adventure_offers(engine, cid, aid, options, caps))
        if pending_activity:
            options = [option for option in options if option["capability"] != "world.advance"]
            if not pending_activity["shift_id"] and pending_activity["status"] == "interrupted":
                remaining = pending_activity["remaining_minutes"]
                for minutes, label in ((0, "Cancel interrupted wait"),
                                       (remaining, f"Resume interrupted wait · {remaining} min")):
                    if minutes and (fights or not alive):
                        continue
                    options.append({"label": label, "capability": "world.advance",
                                    "parameters": {"minutes": minutes, "activity_id": pending_activity["id"]}})
        unique = {}
        from world_engine.action_contracts import validate_action, ActionContractError
        from standalone_presentation import public_choice
        for option in options:
            cap = option["capability"]
            if cap not in caps:
                continue
            try:
                params = validate_action(cap, option["parameters"])
            except ActionContractError:
                continue
            key = (cap, _encode(params))
            # Generic suggestions may precede the very same local offer. Keep
            # the position, but prefer the provider's terms for that exact key.
            if key not in unique or (option.get("review") and not unique[key].get("review")):
                if cap == "player.knowledge.interact" and "duration_minutes" in option:
                    # _observations already checked this exact pair through the
                    # provider on the shared read connection. Never use a caller quote.
                    unique[key] = dict(option, parameters=params)
                else:
                    unique[key] = public_choice(engine, cid, aid, option, params)
                    # Only this local publication path owns descriptive terms.
                    # Never accept review metadata from a staged proposal.
                    if option.get("review"):
                        unique[key]["review"] = {k: v[:500] for k, v in option["review"].items()
                                                 if k in ("prerequisites", "risk", "time", "cost", "next_step")
                                                 and isinstance(v, str) and v.strip()}
        if alive and not fights and "player.interact" in caps:
            from world_engine.interaction_offers import interaction_offers
            # Terms come from the same read snapshot. Do not reopen SQLite
            # once per person/item pair in a crowded scene.
            for offer in interaction_offers(local):
                try:
                    params = validate_action("player.interact", offer["parameters"])
                except ActionContractError:
                    continue
                unique[("player.interact", _encode(params))] = dict(offer, parameters=params)
                if params.get("action") == "gift" and "player.possessions.interact" in caps:
                    # The property kernel records title. The social gift has
                    # different consequences. Use the same visible free stock.
                    prop = "player.possessions.interact"
                    transfer = validate_action(prop, {k: params[k] for k in ("action", "item_id", "npc_id", "qty")})
                    unique[(prop, _encode(transfer))] = dict(
                        label=offer["label"].replace("Give ", "Transfer ownership of ", 1),
                        capability=prop, parameters=transfer,
                        review=dict(time="1 minute",
                                    risk="The recipient takes ownership.", next_step="Check your remaining property."))
        names = [p["name"] for p in local["npcs"][:6]]
        exits = scene["exits"]
        services = [s["name"] for s in scene["services"] if s.get("available")][:6]
        prose = [f"{actor['name']} is in {place}."]
        if weather:
            prose.append(f"The weather here is {weather['condition']}.")
        if names:
            prose.append("Nearby you see " + ", ".join(names) + ".")
        if services:
            prose.append("Open here: " + ", ".join(services) + ".")
        if fights:
            prose.append("Combat is in progress.")
        elif exits:
            from standalone_presentation import visible_exits_text
            prose.append("Ways out:\n" + visible_exits_text(exits))
        needs = status["needs"]
        if "age_years" in needs:
            prose.append(f"Age {needs['age_years']}.")
        if needs.get("ailments"):
            prose.append("Health · " + ", ".join(a.replace("_", " ") for a in needs["ailments"]) + ".")
        if not alive:
            prose.append("Your character is down." if actor["status"] == "alive" else "Your character has died.")
        state = {
            "session": token, "save_slot_id": slot_id, "campaign_id": cid, "actor_id": aid,
            "expected_revision": slot["revision"], "expected_catalog_hash": catalog["catalog_hash"],
            "contract": catalog["action_contract_version"], "player_name": actor["name"],
            "level": actor["level"], "hp": actor["hp"], "location": place, "location_id": loc,
            "world_time": slot["world_time"], "scene": " ".join(prose), "exits": exits,
            "weather": weather, "max_hp":actor["max_hp"], **status,
            "people": people[:20], "production": production,
            "services": services, "capabilities": caps,
            "map_services": [{k: s[k] for k in ("name", "kind", "id")}
                             for s in scene["services"] if s.get("available")][:6],
            "options": list(unique.values()),
        }
        if fights:
            state["watch_hold"] = "Combat needs your attention."
        elif pending_activity:
            state["watch_hold"] = "An activity needs your attention. Review it in Play."
        if wild:
            state["wild_creatures"] = wild
            state["scene"] += "\nNearby · " + ", ".join(
                f"{w['name']} ({w['species']}) · {w['activity']}" for w in wild)
        return self._store_state(engine, slot, state, refreshing, samples)

    def _store_state(self, engine, slot, state, refreshing, samples):
        slot_id, cid, aid = state["save_slot_id"], state["campaign_id"], state["actor_id"]
        latest = engine.get_active_save_slot()
        if (not latest or latest["slot_id"] != slot_id or latest["campaign_id"] != cid
                or latest["revision"] != slot["revision"]
                or (latest["active_character"] or {}).get("id") != aid):
            self._invalidate()
            raise PlayerError("The save changed while reading the scene. Continue it again.")
        with self._connection(write=True) as db:
            if refreshing is not None and self._state(db) != refreshing:
                raise PlayerError("The scene changed during refresh. Check the current save.")
            if samples:
                from standalone_living import record_local
                changes = record_local(db, state, samples)
                if changes:
                    state["scene"] += "\nSince you last looked here\n" + "\n".join(changes)
            # Unchanged refreshes preserve pending approvals. A visible change can
            # occur without a new campaign revision (e.g. a refreshed local offer).
            if refreshing is not None and _encode(refreshing) == _encode(state):
                return state
            if refreshing is not None:
                state["session"] = secrets.token_hex(16)
            db.execute("UPDATE proposals SET status='stale' WHERE status='pending'")
            db.execute("INSERT OR REPLACE INTO scene VALUES(1,?)", (_encode(state),))
        return state

    def _finish(self, pid, status, summary, **extra):
        receipt = dict(proposal_id=pid, status=status, summary=summary, **extra)
        with self._connection(write=True) as db:
            db.execute("UPDATE proposals SET status=?,receipt=? WHERE id=?", (status, _encode(receipt), pid))
        return receipt

    def _recover(self):
        with self._connection() as db:
            rows = db.execute("SELECT * FROM proposals WHERE status='applying'").fetchall()
        for row in rows:
            self._from_ledger(row["id"], json.loads(row["body"]), row["turn_id"])

    def _from_ledger(self, pid, proposal, tid):
        from world_engine.turn_router import TurnRouter
        record = TurnRouter(self._app.engine)._turn_record(proposal["campaign_id"], tid)
        if not record or record["status"] == "pending":
            return self._finish(pid, "pending_recovery", "Turn interrupted. Review the save before continuing. No automatic retry.", turn_id=tid)
        packet = record["result"]
        step = next(iter(packet.get("steps", [])), {})
        from standalone_receipts import present
        status = record["status"]
        cap = proposal["capability"]
        summary, elapsed, detail = present(proposal, step, record, _public_outcome)
        return self._finish(pid, status, summary, turn_id=tid, capability=cap,
                            revision_before=record["revision_before"], revision_after=record["revision_after"],
                            minutes=elapsed, result=detail)

    @staticmethod
    def _watch_stop(state):
        if state.get("watch_hold"):
            return state["watch_hold"]
        if any(o["capability"] == "combat.next" for o in state["options"]):
            return "Combat needs your attention."
        if not any(o["capability"] == "world.advance" and o["parameters"].get("minutes") == 60
                   and not o["parameters"].get("activity_id")
                   for o in state["options"]):
            return "The one-hour wait is unavailable. Review the current scene."
        return ""

    def set_creature_delegation(self, state, enabled):
        from world_engine.action_errors import ActionContractError
        from world_engine.creature_policy import delegate_db
        from world_engine.turn_router import TurnRouter
        if self._bridge or type(enabled) is not bool or not isinstance(state, dict):
            raise PlayerError("Change creature control in the local game window.")
        with self._lock:
            engine = self.start().engine
            with self._connection(write=True) as db:
                scene = self._state(db)
                if not scene.get("creature") or any(
                    state.get(k) != scene[k] for k in (*_BINDING, "save_slot_id")
                ):
                    raise PlayerError("The active save or scene changed. Refresh before changing control.")
                if enabled and (self._access_enabled(db) or db.execute(
                        "SELECT 1 FROM proposals WHERE status IN ('pending','applying') LIMIT 1"
                ).fetchone()):
                    raise PlayerError("Review pending proposals and turn ChatGPT off before delegating.")
                cid, aid = scene["campaign_id"], scene["actor_id"]
                try:
                    with engine._write_db() as game:
                        TurnRouter._check_provider_binding_db(game, cid, aid, scene["expected_revision"])
                        if scene["creature"]["delegated"] != enabled:
                            delegate_db(engine, game, cid, "character", aid, enabled)
                            engine._next_revision(game, cid)
                except (ActionContractError, ValueError) as exc:
                    raise PlayerError("Creature control is unavailable. Refresh the active save.") from exc
            return self._publish(scene["save_slot_id"], secrets.token_hex(16))

    def watch_step(self, state):
        """One locally requested hour. Never approve an existing proposal or resume work."""
        if self._bridge or self._app is None:
            raise PlayerError("Start Watch in the local game window.")
        with self._lock:
            if not isinstance(state, dict):
                raise PlayerError("Select the current save before starting Watch.")
            before = self.get_state()
            receipt = self._apply(None, watch=state)
            after = self.get_state()
            elapsed = receipt.get("minutes", 0)
            stop = ""
            if any(after.get(k) != state.get(k) for k in ("session", "save_slot_id", "campaign_id", "actor_id")):
                after = None
                stop = "The active save changed. Continue it again."
            elif receipt["status"] != "completed":
                stop = f"Wait did not complete. Review receipt {receipt['proposal_id']} before continuing."
            elif elapsed != 60 or (receipt.get("result") or {}).get("interrupted"):
                stop = "Wait interrupted. Review your options in Play."
            elif after["expected_revision"] != receipt["revision_after"]:
                stop = "The scene changed. Refresh before continuing."
            else:
                stop = self._watch_stop(after)
            summary = receipt["summary"]
            if after and elapsed:
                observed = after["scene"].partition("\nSince you last looked here\n")[2].splitlines()
                # Compare only previously published player views. A missing NPC
                # could be out of sight, so do not infer a death or departure.
                if before["hp"] != after["hp"]:
                    observed.append(f"HP · {before['hp']} → {after['hp']}")
                if before["people"] != after["people"]:
                    observed.append("The people in view changed.")
                if before.get("wild_creatures") != after.get("wild_creatures"):
                    observed.append("Nearby creatures · " + (", ".join(
                        f"{w['name']} · {w['activity']}" for w in after.get("wild_creatures", [])
                    ) or "none in view"))
                if (before.get("creature") or {}).get("delegated"):
                    observed.append(after["scene"])
                if before["services"] != after["services"]:
                    observed.append("Local service availability changed.")
                if before["production"] != after["production"]:
                    observed.append("Local production changed. See Character for details.")
                if before["balances"] != after["balances"]:
                    observed.append("Your balances changed. See Character for details.")
                if observed:
                    summary += "\n" + "\n".join(observed)
            return {"state": after, "summary": summary, "stop_reason": stop, "minutes": elapsed}

    def approve(self, proposal_id):
        return self._apply(proposal_id)

    def play_local(self, proposal):
        """An explicit Play click confirms this choice only. Never claim a queued turn."""
        if self._bridge or self._app is None or not isinstance(proposal, dict):
            raise PlayerError("Choose an action in the open game window.")
        return self._apply(None, local=proposal)

    def _apply(self, proposal_id, *, watch=None, local=None):
        from world_engine.action_errors import ActionContractError
        from world_engine.turn_router import TurnRouter
        with self._lock:
            app = self.start()
            router = TurnRouter(app.engine)
            with self._connection(write=True) as db:
                state = self._state(db)
                if local is not None:
                    clean = _validate(local, state)
                    # Mint an independent receipt. In particular, a pending ChatGPT
                    # request with identical text must never count as local consent.
                    proposal_id = "turn_desktop_" + secrets.token_hex(16)
                    db.execute("INSERT INTO proposals(id,slot,actor,body,status) VALUES(?,?,?,?,'pending')",
                               (proposal_id, state["save_slot_id"], state["actor_id"], _encode(clean)))
                if watch is not None:
                    if self._access_enabled(db):
                        raise PlayerError("Turn ChatGPT off before starting Watch.")
                    if not isinstance(watch, dict) or any(
                        watch.get(k) != state[k] for k in (*_BINDING, "save_slot_id")
                    ):
                        raise PlayerError("The active save or scene changed. Refresh before watching.")
                    if db.execute("SELECT 1 FROM proposals WHERE status IN ('pending','applying') LIMIT 1").fetchone():
                        raise PlayerError("Review pending proposals before watching.")
                    reason = self._watch_stop(state)
                    if reason:
                        raise PlayerError(reason)
                    # Claim only a fresh, fixed wait in the same transaction that
                    # verifies its binding. Ignore all options supplied by the UI.
                    clean = _validate(dict(_binding(state), capability="world.advance",
                                           parameters={"minutes": 60}), state)
                    proposal_id = "turn_desktop_" + secrets.token_hex(16)
                    db.execute("INSERT INTO proposals(id,slot,actor,body,status) VALUES(?,?,?,?,'pending')",
                               (proposal_id, state["save_slot_id"], state["actor_id"], _encode(clean)))
                row = self._lookup(db, proposal_id, state)
                if row["receipt"]:
                    return json.loads(row["receipt"])
                if row["status"] != "pending":
                    raise PlayerError("The proposal is no longer pending.")
                proposal = _validate(json.loads(row["body"]), state)
                cid, aid = state["campaign_id"], state["actor_id"]
                slot = app.engine.get_active_save_slot()
                if (not slot or slot["slot_id"] != row["slot"] or slot["campaign_id"] != cid
                        or (slot["active_character"] or {}).get("id") != aid
                        or slot["revision"] != state["expected_revision"]):
                    raise PlayerError("The active save changed. Continue it again and review a fresh proposal.")
                intent = {"capability": proposal["capability"], "parameters": proposal["parameters"]}
                # Local execution needs the exact actor and domain even in a busy
                # scene. Only the allowlisted receipt crosses the desktop bridge.
                req = app.ResolveTurnRequest(mode="execute", actor_kind="character", actor_id=aid,
                    max_context_chars=60000,
                    campaign_id=cid, expected_revision=slot["revision"], player_text=proposal["player_text"],
                    expected_catalog_hash=state["expected_catalog_hash"], idempotency_key=proposal_id,
                    intents=[intent])
                tid = router._turn_id(cid, "character", aid, slot["revision"], req.player_text,
                                      [intent], proposal_id, "execute", True)
                db.execute("UPDATE proposals SET status='applying',turn_id=? WHERE id=?", (tid, proposal_id))
            try:
                app.resolve_turn(req)
            except Exception as exc:
                if router._turn_record(cid, tid) is None:
                    message = "Action unavailable. Refresh and choose another action."
                    if isinstance(exc, ActionContractError):
                        message = f"{exc.stage.capitalize()} — {exc.code}. Refresh the available options."
                    elif "CONTEXT_BUDGET_UNSAT" in str(exc):
                        message = "This scene exceeds the local context limit. No action was recorded."
                    elif not isinstance(exc, (app.HTTPException, ValueError, KeyError, PermissionError)):
                        raise
                    return self._finish(proposal_id, "rejected", message)
            receipt = self._from_ledger(proposal_id, proposal, tid)
            try:
                self._publish(slot["slot_id"], state["session"])
            except Exception as exc:
                self._invalidate()
                raise PlayerError("Turn recorded. Continue the save again to refresh the scene and check its receipt.") from exc
            return receipt


# Exact field allowlist for portable action receipts. Never forward turn context,
# internal state, narrative validation inputs or raw provider failures.
_RESULT_KEYS = frozenset("""
    fare_gp total_due_gp navigation shortcuts_discovered
    party_shares logistics carried_supplies wage wage_paid share_bps carry_limit carry_items
    duty_scope loyalty retained_supplies recent_withdrawals recent_breaches reason_band
    contribution patron_faction_id rival_faction_id polity_id tribute_obligation_id treaty_id reconstruction
    ailments age_years treated hp_restored fatigue_per_day pace_penalty_pct household household_size
    debt_paid tax_paid credit_collected successor_id inherited_balances inherited_items held_portions equipment_condition durability_remaining
    insolvent obligations obligation_id available debt credit tax_due
    promise promise_status due crew_ship_id ship_operations crew_count ration_item rations_used equipment_item maintenance_item maintenance_used
    contract mode input_item_id output_item_id pieces piece_rate mentor_name rule_object_id required_shifts practice_shifts qualified produced
    journey paid_toll_gp pace_options pace extra_fatigue access_allowed toll_gp load_ratio route_kind terrain
    social_actions relationships bond bond_before introduced reputation reaction destination_name
    exchange_item_id exchange_qty selected_term_id term_id negotiation_terms extend_minutes
    mission active_missions objective_progress quest_status deadline_world_time node_type proposal_id adoption_id organization_id
    objectives offered_reward accepted_reward xp
    status action outcome success total roll rolls d20 d20_rolls natural modifier dc hit damage amount
    extractor_id extractors available_actions phase crop ready_to_harvest acquisition_offers
    shift_id shift_minutes payment available_slots missions mission_id offerings offering_id
    qty buy_price sell_price quotes active affordable stock fee currency_key companions
    quantity price item_id market_id currency_key gold balance minutes duration_minutes
    distance_miles travel_hours name label level skill ability result_type npc_id
    id title cost available unit_price location_id destination_id hp max_hp progress
    requested_minutes applied_minutes remaining_minutes completed started interrupted
    items goods options services offers transactions jobs buildings markets recipes
    equipment inventory products producers plots candidates activities choices
    object_id quest_id job_id offer_id producer_id enrollment_id plot_id recipe_id
    activity_id service_id unit_id product_id organization_id combat_id role_id
    companion_id contract_id building_id project_id resource_id location kind
    current_turn round actor_kind actor_id charges durability value count
    public_summary response dialogue_act speech_act topic attitude tone intent
    npc dialogue_plan disposition text_hint next_actions
    public_local_infrastructure speaker_name shift paid actor_balance actor_stock buyer_balance
    offer business seller consumed consumed_quantity remaining_quantity hunger thirst fatigue exposure needs
    visible_creatures aggregate_wildlife discoveries discovery_id methods remaining_qty inventory_qty method
    hazards lost_qty changed previous_buy_markup previous_sell_discount buy_markup sell_discount
    regeneration_before regeneration_after
    wildlife_behavior behavior nest_days vegetation stage seedlings saplings mature_plants attendance cost_gp
    critical damage_applied endorsements
    service service_id open capacity available_beds rental_count rental_revenue
    ends_at occupancy
    agreement agreement_id enabled source_name destination_name item_name reorder_point reorder_qty
    mate_id due_day
    latest_shipment shipment_id eta_world_time goods_value shipping_cost max_unit_price max_freight_per_qty
    staffing vacancies vacancy wage_amount shift_minutes active_workers paid_amount project_status
    order_id paid_gp quality cases case_id operations custody in_custody inputs output recipe requirements required key
    quote_id blueprint_id right_id rights property_id properties structure_id structures structure
    combat_role combat_role_ready duty_job_id enrollment rule_object_id required_minutes
""".split())


def _public_outcome(value, depth=0):
    if depth > 5:
        return None
    if isinstance(value, dict):
        return {k: _public_outcome(v, depth + 1) for k, v in value.items() if k in _RESULT_KEYS}
    if isinstance(value, list):
        return [_public_outcome(item, depth + 1) for item in value[:24]]
    if isinstance(value, str):
        return value[:500]
    return value


def main():
    from standalone_window import run_window
    session = PlayerSession()
    session.root.mkdir(parents=True, exist_ok=True)
    root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    (session.root / "player_install.json").write_text(_encode({"root": str(root)}), encoding="utf-8")
    from world_engine.engine import _database_init_lock
    try:
        with _database_init_lock(session.root / "player-window", timeout=0.3):
            try:
                run_window(session)
            finally:
                if session._app is not None and session.inbox.is_file():
                    session._invalidate()
    except TimeoutError:
        from tkinter import messagebox
        messagebox.showinfo("World Engine", "A game window is already open for this profile.")


if __name__ == "__main__":
    main()
