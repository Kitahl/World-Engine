"""Actor-local social attempts over directed relationships and authored offers."""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping
from typing import Any

from .player_checks import _check_modifier
from .public_visibility import PERSON_STATS_SQL, public_visibility_sql
from .npc_life import NpcLifeKernel
from .simulation import SimulationKernel
from . import households
from .social_lifecycle import (
    APPROACH_LABELS, OFFER_APPROACHES, SOCIAL_REPUTATION_SCHEMA, bond_for,
    deliver_social_offer_db, introduction_db, reputation_db, social_offers_db, witness_reputation_db,
)

PLAYER_SOCIAL_VERSION = "WE-PLAYER-SOCIAL-1.2"
MAX_PUBLIC_SOCIAL_NPCS = 100
_APPROACHES = frozenset(APPROACH_LABELS) | OFFER_APPROACHES
_SKILLS = {
    "introduce": "persuasion",
    "persuade": "persuasion",
    "deceive": "deception",
    "intimidate": "intimidation",
    "reassure": "persuasion",
    "apologize": "persuasion",
    "ask_directions": "persuasion",
    "request_help": "persuasion",
    "negotiate": "persuasion",
    "joke": "performance",
    "reconcile": "persuasion",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_social_operations (
    campaign_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, character_id, operation_id),
    FOREIGN KEY (campaign_id, character_id)
      REFERENCES characters(campaign_id, id) ON DELETE CASCADE
);
"""


class PlayerSocialError(ValueError):
    """Stable public social-operation failure without NPC-private detail."""


class PlayerSocialKernel:
    """Safe public disposition attempts for the active player character."""

    def __init__(self, engine: Any) -> None:
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        db.execute(_SCHEMA)
        db.execute(SOCIAL_REPUTATION_SCHEMA)
        households.install_db(db)
        from .social_debts import SCHEMA
        db.execute(SCHEMA)

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise PlayerSocialError(f"{field} is unavailable")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerSocialError(f"{field} is unavailable") from exc

    def _actor_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> sqlite3.Row:
        actor_id = self._id(actor_id, "actor")
        row = db.execute(
            "SELECT id,location,status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None or str(row["status"] or "") != "alive" or int(row["hp"] or 0) <= 0 or not str(row["location"] or ""):
            raise PlayerSocialError("social action is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_SOCIAL_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return row

    def _in_combat_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> bool:
        from .action_references import _active_actor_combat_ids_db
        return bool(_active_actor_combat_ids_db(self.e, db, campaign_id, actor_id))

    def _npc_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, *, location_id: str
    ) -> sqlite3.Row:
        npc_id = self._id(npc_id, "npc")
        row = db.execute(
            f"""SELECT id,name,location,status,hp,attitude,stats_json
               FROM npcs WHERE campaign_id=? AND id=?
                 AND {public_visibility_sql("stats_json")}
                 AND {PERSON_STATS_SQL}""",
            (campaign_id, npc_id),
        ).fetchone()
        # Explicit visibility metadata is shared with local discovery and
        # companion offers. Hidden, absent, remote and dead targets have one
        # public outcome; knowing an ID does not reveal or authorize the NPC.
        if (
            row is None
            or str(row["location"] or "") != location_id
            or str(row["status"] or "") != "alive"
            or int(row["hp"] or 0) <= 0
        ):
            raise PlayerSocialError("social target is unavailable")
        return row

    def _relationship_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, actor_id: str
    ) -> dict[str, int]:
        row = db.execute(
            """SELECT trust,fear,respect,affection FROM relationships
               WHERE campaign_id=? AND source_id=? AND target_id=?""",
            (campaign_id, npc_id, actor_id),
        ).fetchone()
        return {
            key: int(row[key]) if row is not None else 0
            for key in ("trust", "fear", "respect", "affection")
        }

    def _challenge(
        self, npc: Mapping[str, Any], relation: Mapping[str, int], approach: str
    ) -> tuple[int, str]:
        """Derive a conservative check from authored NPC state and disposition."""
        try:
            stats = self.e._loads(str(npc.get("stats_json") or "{}"))
        except (TypeError, ValueError):
            stats = {}
        if not isinstance(stats, Mapping):
            stats = {}
        raw_dc = stats.get("social_dc", 12)
        try:
            authored_dc = int(raw_dc)
        except (TypeError, ValueError):
            authored_dc = 12
        dc = max(5, min(25, authored_dc))
        # NPC attitude and the NPC's actual disposition make a social attempt
        # easier or harder, but never create a caller-selected difficulty.
        attitude = max(-10, min(10, int(npc.get("attitude") or 0)))
        if attitude >= 8:
            dc -= 2
        elif attitude >= 4:
            dc -= 1
        elif attitude <= -8:
            dc += 2
        elif attitude <= -4:
            dc += 1
        trust = int(relation["trust"])
        respect = int(relation["respect"])
        fear = int(relation["fear"])
        if approach in {"persuade", "introduce", "reassure", "apologize", "request_help", "negotiate", "reconcile"}:
            dc += 2 if trust <= -20 else (-1 if trust >= 25 else 0)
        elif approach == "deceive":
            dc += 1 if respect <= -20 else 0
        elif approach == "intimidate":
            dc += -1 if fear >= 25 else (1 if fear <= -25 else 0)
        mode = str(stats.get("social_mode") or "normal").strip().lower()
        if mode not in {"normal", "advantage", "disadvantage"}:
            mode = "normal"
        # Existing personal history can modify mode, but an NPC authored mode
        # is retained as an explicit authored constraint.
        if mode == "normal":
            if approach in {"persuade", "reassure", "apologize", "request_help", "negotiate", "reconcile"} and trust >= 40:
                mode = "advantage"
            elif approach in {"persuade", "reassure", "apologize", "request_help", "negotiate", "reconcile"} and trust <= -40:
                mode = "disadvantage"
        return max(5, min(30, dc)), mode

    @staticmethod
    def _deltas(approach: str, success: bool) -> tuple[dict[str, int], str]:
        """Small fixed disposition shifts; no social result implies an outcome."""
        table: dict[str, tuple[dict[str, int], str, dict[str, int], str]] = {
            "introduce": ({"trust": 1, "respect": 1}, "warmer", {"trust": -1}, "guarded"),
            "persuade": ({"trust": 2}, "more_receptive", {"trust": -1}, "unmoved"),
            "deceive": ({"trust": 1}, "uncertain", {"respect": -1}, "wary"),
            "intimidate": ({"fear": 3, "trust": -1}, "intimidated", {"respect": -1}, "angered"),
            "reassure": ({"fear": -2, "trust": 1}, "calmer", {}, "unmoved"),
            "apologize": ({"trust": 2, "affection": 1}, "more_forgiving", {}, "guarded"),
            "ask_directions": ({}, "directions_shared", {}, "directions_declined"),
            "request_help": ({"trust": 1, "affection": 1}, "help_given", {}, "help_declined"),
            "negotiate": ({"trust": 2, "respect": 1}, "agreement_fulfilled", {}, "agreement_declined"),
            "joke": ({"trust": 1, "affection": 3, "respect": 1}, "amused", {"affection": -1}, "unamused"),
            "reconcile": ({"trust": 4, "affection": 3, "fear": -2, "respect": 1}, "reconciliation_advanced", {}, "reconciliation_declined"),
        }
        if approach == "insult":
            return {"trust": -2, "respect": -1, "affection": -1}, "angered"
        yes, yes_band, no, no_band = table[approach]
        return dict(yes if success else no), yes_band if success else no_band

    def _options_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> dict[str, Any]:
        selected = households._selected(db, campaign_id, actor_id)
        if selected and selected["status"] == "dead":
            actions, _ = households.offers_db(self, db, campaign_id, actor_id, [])
            return {"version": PLAYER_SOCIAL_VERSION, "action": "options", "social_actions": actions,
                    "npcs": [], "relationships": [], "duration_minutes": 0}
        actor = self._actor_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, actor_id):
            raise PlayerSocialError("social action is unavailable")
        location_id = str(actor["location"])
        rows = db.execute(
            f"""SELECT id,name,location,stats_json FROM npcs
               WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
                 AND {public_visibility_sql("stats_json")}
                 AND {PERSON_STATS_SQL}
               ORDER BY name,id LIMIT ?""",
            (campaign_id, location_id, MAX_PUBLIC_SOCIAL_NPCS + 1),
        ).fetchall()
        from .social_debts import outstanding
        from .social_lifecycle import _public_item_db
        choices, relationships = [], []

        def offer(npc_id, approach, label, offer_id=None):
            parameters = {"action": "attempt", "npc_id": npc_id, "approach": approach}
            if offer_id is not None:
                parameters["offer_id"] = offer_id
            choices.append({"label": label, "capability": "player.social.interact", "parameters": parameters})

        for npc in rows[:MAX_PUBLIC_SOCIAL_NPCS]:
            npc_id = npc["id"]
            relation = self._relationship_db(db, campaign_id, npc_id, actor_id)
            introduced = introduction_db(self.e, db, campaign_id, actor_id, npc_id)
            bond = bond_for(relation, introduced)
            relationships.append({"npc_id": npc_id, "name": npc["name"], "bond": bond, "introduced": introduced})
            debt = outstanding(db, campaign_id, actor_id, npc_id)
            if debt and _public_item_db(self.e, db, campaign_id, debt["item_id"]):
                relationships[-1]["promise"] = dict(debt)
            for approach, prefix in APPROACH_LABELS.items():
                if (approach == "introduce" and introduced) or (approach == "reconcile" and bond not in {"enmity", "rivalry", "strained"}):
                    continue
                offer(npc_id, approach, f"{prefix} {npc['name']}")
            for approach, offer_id, label, terms in social_offers_db(self.e, db, campaign_id, actor_id, npc, relation):
                offer(npc_id, approach, label, offer_id)
                if "item_id" in terms:
                    # Names can include "for", quantities and separators. Use
                    # the same visible items and amounts as the transfer.
                    goods = f"{terms['qty']:g} {_public_item_db(self.e, db, campaign_id, terms['item_id'])}"
                    if "exchange_item_id" in terms:
                        price = _public_item_db(self.e, db, campaign_id, terms["exchange_item_id"])
                        cost = f"On agreement, give {terms['exchange_qty']:g} {price} and receive {goods}"
                    elif "due_hours" in terms:
                        cost = f"On agreement, receive {goods} and promise to return it within {terms['due_hours']} hours"
                    elif "due" in terms:
                        cost = f"Return {goods} from your inventory"
                    else:
                        cost = f"Receive {goods} if the person agrees to help"
                    choices[-1]["review"] = {"cost": cost}
        priority = {"request_help": 0, "negotiate": 0, "reconcile": 1, "introduce": 1, "ask_directions": 2, "joke": 2}
        choices.sort(key=lambda choice: priority.get(choice["parameters"]["approach"], 3))
        family, members = households.offers_db(self, db, campaign_id, actor_id, rows[:MAX_PUBLIC_SOCIAL_NPCS])
        return {
            "version": PLAYER_SOCIAL_VERSION,
            "action": "options",
            "location_id": location_id,
            "npcs": [{"npc_id": str(row["id"]), "name": str(row["name"])} for row in rows[:MAX_PUBLIC_SOCIAL_NPCS]],
            "npcs_truncated": len(rows) > MAX_PUBLIC_SOCIAL_NPCS,
            "approaches": sorted(_APPROACHES),
            "social_actions": family + choices,
            **({"household": members} if members else {}),
            "relationships": relationships,
            "reputation": reputation_db(db, campaign_id, actor_id, location_id),
            "duration_minutes": 0,
            "limits": {
                "topic": "optional semantic label, up to 200 characters; it cannot require or cause an NPC action",
                "outcome": "An attempt cannot compel cooperation. Listed offers may deliver exact authored directions, help, or a barter on a successful check.",
            },
        }

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        with self.e._db() as db:
            self.install_schema_db(db)
            return self._options_db(db, campaign_id, actor_id)

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        self.install_schema_db(db)
        action = str(parameters.get("action") or "")
        if action in households.ACTIONS:
            options = self._options_db(db, campaign_id, actor_id)
            if not any(option["parameters"] == parameters for option in options["social_actions"]):
                raise PlayerSocialError("family action is unavailable")
            return {"actor_id": actor_id, **parameters}
        if action == "options" and not self._in_combat_db(db, campaign_id, actor_id):
            selected = households._selected(db, campaign_id, actor_id)
            if selected and selected["status"] == "dead":
                return {"action": action, "actor_id": actor_id}
        actor = self._actor_db(db, campaign_id, actor_id)
        if action == "options":
            if self._in_combat_db(db, campaign_id, actor_id):
                raise PlayerSocialError("social action is unavailable")
            return {"action": action, "actor_id": actor_id}
        if action != "attempt" or self._in_combat_db(db, campaign_id, actor_id):
            raise PlayerSocialError("social action is unavailable")
        npc = self._npc_db(db, campaign_id, str(parameters.get("npc_id") or ""), location_id=str(actor["location"]))
        approach = str(parameters.get("approach") or "")
        if approach in OFFER_APPROACHES or approach == "reconcile" or parameters.get("offer_id") is not None:
            relation = self._relationship_db(db, campaign_id, str(npc["id"]), actor_id)
            self._terms_db(db, campaign_id, actor_id, npc, relation, approach, parameters.get("offer_id"))
        return {"action": action, "actor_id": actor_id, "npc_id": str(npc["id"])}

    def _terms_db(self, db, campaign_id, actor_id, npc, relation, approach, offer_id):
        if approach in OFFER_APPROACHES:
            for kind, identifier, _label, terms in social_offers_db(self.e, db, campaign_id, actor_id, npc, relation):
                if kind == approach and identifier == offer_id:
                    return terms
            raise PlayerSocialError("social offer is unavailable")
        if offer_id is not None or (approach == "reconcile" and bond_for(relation) not in {"enmity", "rivalry", "strained"}):
            raise PlayerSocialError("social action is unavailable")
        return None

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
        if str(parameters.get("action") or "") == "options":
            return 0
        with self.e._db() as db:
            self.validate_references_db(db, campaign_id, actor_id, parameters)
        return 0 if parameters["action"] in households.HANDOFF else 5

    def _digest(self, request: Mapping[str, Any]) -> str:
        return hashlib.sha256(self.e._dumps(dict(request)).encode("utf-8")).hexdigest()

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character":
            raise PlayerSocialError("social action is unavailable")
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        values = dict(payload)
        action = str(values.pop("action", ""))
        execution_key = values.pop("_server_execution_key", None)
        if action == "options":
            if values:
                raise PlayerSocialError("social parameters are not exact")
            return self.options_for_actor(campaign_id, actor_id)
        if action in households.ACTIONS:
            operation_id = self._id(execution_key, "server execution key")
            request = {"action": action, **values}
            digest = self._digest(request)
            with self.e._write_db() as db:
                prior = db.execute(
                    """SELECT request_digest,result_json FROM player_social_operations
                       WHERE campaign_id=? AND character_id=? AND operation_id=?""",
                    (campaign_id, actor_id, operation_id),
                ).fetchone()
                if prior:
                    if prior["request_digest"] != digest:
                        raise PlayerSocialError("PLAYER_SOCIAL_IDEMPOTENCY_CONFLICT")
                    return self.e._loads(prior["result_json"])
                self.validate_references_db(db, campaign_id, actor_id, request)
                result = households.apply_db(self, db, campaign_id, actor_id, request)
                db.execute(
                    """INSERT INTO player_social_operations(campaign_id,character_id,operation_id,request_digest,result_json,created_at)
                       VALUES(?,?,?,?,?,?)""",
                    (campaign_id, actor_id, operation_id, digest, self.e._dumps(result), self.e._now()),
                )
                return result
        if action != "attempt" or set(values) - {"npc_id", "approach", "topic", "offer_id"} or "npc_id" not in values or "approach" not in values:
            raise PlayerSocialError("social parameters are not exact")
        if not isinstance(execution_key, str) or not execution_key:
            raise PlayerSocialError("social mutation requires a server execution key")
        operation_id = self._id(execution_key, "server execution key")
        npc_id = self._id(values["npc_id"], "npc")
        approach = str(values["approach"])
        if approach not in _APPROACHES:
            raise PlayerSocialError("social approach is unavailable")
        topic = values.get("topic")
        if topic is not None and (
            not isinstance(topic, str) or not topic.strip() or len(topic) > 200
        ):
            raise PlayerSocialError("social topic is unavailable")
        request = {"action": "attempt", "npc_id": npc_id, "approach": approach, "topic": topic}
        offer_id = values.get("offer_id")
        if offer_id is not None:
            request["offer_id"] = self._id(offer_id, "offer")
        digest = self._digest(request)

        with self.e._write_db() as db:
            self.install_schema_db(db)
            prior = db.execute(
                """SELECT request_digest,result_json FROM player_social_operations
                   WHERE campaign_id=? AND character_id=? AND operation_id=?""",
                (campaign_id, actor_id, operation_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != digest:
                    raise PlayerSocialError("PLAYER_SOCIAL_IDEMPOTENCY_CONFLICT")
                result = self.e._loads(str(prior["result_json"] or "{}"))
                if not isinstance(result, dict):
                    raise PlayerSocialError("social receipt is invalid")
                return result

            # Re-check actor, active save, combat, and target locality inside
            # the write transaction. The read resolver is intentionally only a
            # non-reserving early availability check.
            actor = self._actor_db(db, campaign_id, actor_id)
            if self._in_combat_db(db, campaign_id, actor_id):
                raise PlayerSocialError("social action is unavailable")
            npc = self._npc_db(db, campaign_id, npc_id, location_id=str(actor["location"]))
            relation = self._relationship_db(db, campaign_id, npc_id, actor_id)
            previously_introduced = introduction_db(self.e, db, campaign_id, actor_id, npc_id)
            prior_bond = bond_for(relation, previously_introduced)
            terms = self._terms_db(db, campaign_id, actor_id, npc, relation, approach, offer_id)
            if terms and "due" in terms:
                roll, success = None, True
            elif approach == "insult":
                roll = None
                success = False
            else:
                skill = _SKILLS[approach]
                modifier, _audit = _check_modifier(self.e, campaign_id, actor_id, ability="cha", skill=skill)
                dc, mode = self._challenge(dict(npc), relation, approach)
                check = self.e._resolve_check_db(
                    db, campaign_id, modifier, dc, mode,
                    namespace=f"player_social:{actor_id}:{npc_id}:{approach}:{operation_id}",
                )
                success = bool(check["success"])
                roll = {"natural": int(check["natural"]), "total": int(check["total"])}
            deltas, reaction = self._deltas(approach, success)
            # Player-facing interaction canonizes the NPC before the directed
            # social fact becomes durable, just like other gameplay mutations.
            self.e._canonize_materialized_npc_db(db, campaign_id, npc_id, "gameplay player social attempt")
            revision = self.e._next_revision(db, campaign_id)
            world_time = str(db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"])
            outcome = None
            if success and terms and ("due_hours" in terms or "due" in terms):
                from .social_debts import settle
                outcome = settle(self.e, db, campaign_id, actor_id, npc_id, terms, world_time)
                reaction = outcome["promise_status"]
                deltas = {"trust": {"promised": 0, "kept": 1, "returned_late": -1}[reaction]}
            if deltas:
                SimulationKernel(self.e)._relationship_delta_in_txn(
                    db, campaign_id, npc_id, actor_id, deltas,
                    f"NPC disposition after a player {approach} attempt.", revision,
                    world_time, "player_social_attempt",
                )
            if outcome is None and success and terms:
                outcome = deliver_social_offer_db(self.e, db, campaign_id, actor_id, npc_id, terms)
            introduced = introduction_db(self.e, db, campaign_id, actor_id, npc_id, world_time) if approach == "introduce" else previously_introduced
            bond = bond_for(self._relationship_db(db, campaign_id, npc_id, actor_id), introduced)
            if approach == "reconcile" and success and bond not in {"enmity", "rivalry", "strained"}:
                reaction = "reconciled"
            event_id = self.e._insert_event(
                db, campaign_id, revision, "player_social_attempt",
                "A character made a local social attempt.",
                region=str(actor["location"]), actor_id=actor_id, target_id=npc_id,
                payload={"approach": approach, "topic": topic, "offer_id": offer_id, "bond": bond, "perceivable": False},
                sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
            )
            valence = 1 if reaction in {
                "warmer", "more_receptive", "calmer", "more_forgiving", "amused", "help_given", "agreement_fulfilled",
                "reconciliation_advanced", "reconciled", "kept",
            } else (-1 if reaction in {
                "guarded", "wary", "angered", "intimidated", "unamused", "returned_late",
            } else 0)
            reputation = witness_reputation_db(
                self.e, db, campaign_id, actor_id, str(actor["location"]), npc_id,
                valence if approach != "introduce" or not previously_introduced else 0,
            )
            # Use the canonical NPC memory list, not a parallel social-memory
            # store. The closed marker is private mechanics input; topic text is
            # deliberately excluded from later willingness decisions.
            NpcLifeKernel(self.e).append_memory_db(
                db, campaign_id, npc_id,
                {
                    "kind": "player_social_attempt",
                    "version": 1,
                    "character_id": actor_id,
                    "approach": approach,
                    "reaction": reaction,
                    "valence": valence,
                    "world_time": world_time,
                    "event_id": event_id,
                },
            )
            result = {
                "version": PLAYER_SOCIAL_VERSION,
                "action": "attempt",
                "npc_id": npc_id,
                "approach": approach,
                "reaction": reaction,
                "roll": roll,
                "duration_minutes": 5,
                "revision": revision,
                "event_id": event_id,
                "bond": bond,
                "bond_before": prior_bond,
                "introduced": introduced,
                "reputation": reputation,
                "limits": "A social check cannot compel NPC cooperation.",
            }
            if outcome:
                result["outcome"] = outcome
                result["limits"] = "The result applies only the selected authored offer."
            db.execute(
                """INSERT INTO player_social_operations(campaign_id,character_id,operation_id,request_digest,result_json,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (campaign_id, actor_id, operation_id, digest, self.e._dumps(result), self.e._now()),
            )
            return result


__all__ = ["MAX_PUBLIC_SOCIAL_NPCS", "PLAYER_SOCIAL_VERSION", "PlayerSocialError", "PlayerSocialKernel"]
