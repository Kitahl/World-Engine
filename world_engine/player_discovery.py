"""Bounded actor-scoped discovery of authored and safely observable targets.

Authoring remains the only path for clues, documents, and fact-bearing
discoveries.  Canonical world state supplies a separate, read-only set of
things an actor can already see locally; observing those does not create a
fact, a belief, or a discovery record.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from .public_visibility import animal_actor, is_publicly_visible, public_visibility_sql
from .simulation import SimulationKernel

DISCOVERY_DURATION_MINUTES = {"actions": 0, "options": 0, "journal": 0, "inspect": 0, "read": 0, "search": 10, "listen": 5}
DISCOVERY_ACTIONS = frozenset(DISCOVERY_DURATION_MINUTES)
EXPLICIT_ACTIONS = frozenset({"inspect", "read"})
SEARCH_ACTIONS = frozenset({"search", "listen"})
MAX_DISCOVERY_FINDINGS = 8
MAX_CANONICAL_OBSERVATIONS = 50
MAX_RECIPE_LEARNINGS_PER_SOURCE = 8
_PUBLIC_IDENTIFIER_MAX_LENGTH = 100
_CANONICAL_COLLISION_SUFFIX_LENGTH = 12

DISCOVERY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_discovery_targets (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    anchor_kind TEXT,
    anchor_id TEXT,
    target_kind TEXT NOT NULL CHECK(target_kind IN ('person','object','building','terrain','clue','document')),
    availability TEXT NOT NULL CHECK(availability IN ('public','search_only','private')),
    actions_json TEXT NOT NULL,
    public_title TEXT NOT NULL,
    public_summary TEXT NOT NULL,
    readable_text TEXT,
    check_policy_json TEXT NOT NULL DEFAULT '{}',
    linked_fact_id TEXT,
    belief_status TEXT NOT NULL DEFAULT 'believes' CHECK(belief_status IN ('believes','doubts','rejects','unknown')),
    belief_confidence REAL NOT NULL DEFAULT 0.5 CHECK(belief_confidence BETWEEN 0 AND 1),
    claim_kind TEXT NOT NULL DEFAULT 'discovery',
    authoring_batch_id TEXT,
    authoring_digest TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_player_discovery_targets_location
    ON player_discovery_targets(campaign_id,location_id,availability,id);

CREATE TABLE IF NOT EXISTS player_discovery_records (
    campaign_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    discovered_world_time TEXT NOT NULL,
    discovered_by TEXT NOT NULL CHECK(discovered_by IN ('inspect','read','search','listen')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_id,target_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,target_id) REFERENCES player_discovery_targets(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_player_discovery_records_actor
    ON player_discovery_records(campaign_id,actor_id,discovered_world_time DESC);

CREATE TABLE IF NOT EXISTS player_discovery_executions (
    campaign_id TEXT NOT NULL,
    execution_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,execution_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
"""


class PlayerDiscoveryError(ValueError):
    """Typed internal error; public routing maps this to its safe boundary."""


class PlayerDiscoveryKernel:
    def __init__(self, engine: Any):
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        for statement in DISCOVERY_SCHEMA.split(";\n"):
            if statement.strip():
                db.execute(statement)

    @staticmethod
    def _digest(value: Mapping[str, Any]) -> str:
        return hashlib.sha256(json.dumps(dict(value), sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    @staticmethod
    def _unavailable() -> PlayerDiscoveryError:
        return PlayerDiscoveryError("discovery target is unavailable")

    def _actor_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        *,
        allow_combat: bool = False,
    ) -> sqlite3.Row:
        actor = db.execute(
            "SELECT id,name,location,status,hp,abilities_json,proficiency_bonus FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if actor is None or str(actor["status"]) != "alive" or int(actor["hp"]) <= 0 or not str(actor["location"] or ""):
            raise self._unavailable()
        slot = db.execute("SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'", (campaign_id,)).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise self._unavailable()
        from .action_references import _active_actor_combat_ids_db
        if (
            not allow_combat
            and _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id)
        ):
            raise self._unavailable()
        return actor

    @staticmethod
    def _actions(row: sqlite3.Row, engine: Any) -> set[str]:
        raw = engine._loads(row["actions_json"] or "[]")
        return {str(action) for action in raw if isinstance(action, str) and action in DISCOVERY_ACTIONS}

    @staticmethod
    def _canonical_id(
        target_type: str, source_id: str, authored_ids: set[str]
    ) -> str:
        """Make a public-contract-safe, type-qualified virtual target id.

        Authored ids are user supplied and predate canonical observations.  A
        stable digest suffix keeps an unfortunate authored collision from
        shadowing either target without exposing a database row id.
        """
        base = f"canonical:{target_type}:{source_id}"
        # Preserve ordinary canonical spellings, but reserve room for a
        # collision suffix. Source ids can legally be 100 characters whereas
        # public Action identifiers cannot exceed 100. The compact form keeps
        # its type qualification and a source prefix while hashing the full
        # original spelling.
        suffix_reserve = _CANONICAL_COLLISION_SUFFIX_LENGTH + 1
        if len(base) > _PUBLIC_IDENTIFIER_MAX_LENGTH - suffix_reserve:
            prefix = f"canonical:{target_type}:"
            digest = hashlib.sha256(base.encode()).hexdigest()[:16]
            source_prefix_length = (
                _PUBLIC_IDENTIFIER_MAX_LENGTH
                - suffix_reserve
                - len(prefix)
                - len(digest)
                - 1
            )
            if source_prefix_length < 1:
                raise PlayerDiscoveryError("discovery target is unavailable")
            base = f"{prefix}{source_id[:source_prefix_length]}:{digest}"
        candidate = base
        # Authoring predates this virtual namespace and can therefore contain
        # its spelling.  Probe a bounded sequence so an authored base *and*
        # digest-suffixed id can never create duplicate public targets.  This
        # remains an adapter boundary: it does not reserve or mutate authoring.
        for attempt in range(201):
            if candidate not in authored_ids:
                return candidate
            suffix = hashlib.sha256(
                f"{base}:{attempt}".encode()
            ).hexdigest()[:_CANONICAL_COLLISION_SUFFIX_LENGTH]
            candidate = f"{base}:{suffix}"
        raise PlayerDiscoveryError("discovery target is unavailable")

    @staticmethod
    def _canonical_target(
        target_id: str, kind: str, title: str, summary: str
    ) -> dict[str, str]:
        return {
            "id": target_id,
            "target_kind": kind,
            "public_title": title[:300],
            "public_summary": summary[:500],
        }

    def _canonical_targets_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: sqlite3.Row
    ) -> tuple[list[dict[str, str]], bool]:
        """Project only already-public, actor-local canonical observations.

        This deliberately composes the access-aware scene projection and the
        public interaction object projection.  It does not interpret arbitrary
        state blobs as clues, nor does it enumerate inventories or locations
        owned by other actors.
        """
        actor_id = str(actor["id"])
        location_id = str(actor["location"])
        authored_ids = {
            str(row["id"])
            for row in db.execute(
                "SELECT id FROM player_discovery_targets WHERE campaign_id=?",
                (campaign_id,),
            )
        }
        targets: list[dict[str, str]] = []
        seen: set[str] = set()
        counts: dict[str, int] = {}
        truncated = False

        def add(target_type: str, source_id: str, kind: str, title: Any, summary: str) -> None:
            nonlocal truncated
            if not isinstance(source_id, str) or not source_id:
                return
            target_id = self._canonical_id(target_type, source_id, authored_ids)
            if target_id in seen:
                return
            if counts.get(target_type, 0) >= MAX_CANONICAL_OBSERVATIONS:
                truncated = True
                return
            seen.add(target_id)
            counts[target_type] = counts.get(target_type, 0) + 1
            targets.append(self._canonical_target(target_id, kind, str(title), summary))

        # The actor's current location is necessarily known.  Do not expose
        # its arbitrary state/description; spatial biome is the small public
        # terrain projection when materialized.
        location = db.execute(
            "SELECT id,name FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        if location is not None:
            terrain = db.execute(
                "SELECT biome FROM spatial_places WHERE campaign_id=? AND location_id=? "
                "ORDER BY atlas_id LIMIT 1",
                (campaign_id, location_id),
            ).fetchone()
            summary = "Current location."
            if terrain is not None and isinstance(terrain["biome"], str) and terrain["biome"]:
                summary = f"Current terrain: {terrain['biome'][:100]}."
            add("terrain", location_id, "terrain", location["name"], summary)

        # Normal local NPCs use the same living/local rule as public
        # interactions, with the established explicit hidden/visibility flags
        # respected before anything reaches this projection.
        npc_rows = db.execute(
            f"""SELECT id,name,stats_json FROM npcs WHERE campaign_id=? AND location=?
               AND status='alive' AND hp>0
               AND {public_visibility_sql("stats_json")}
               ORDER BY id LIMIT ?""",
            (campaign_id, location_id, MAX_CANONICAL_OBSERVATIONS + 1),
        ).fetchall()
        if len(npc_rows) > MAX_CANONICAL_OBSERVATIONS:
            truncated = True
        for npc in npc_rows[:MAX_CANONICAL_OBSERVATIONS]:
            stats = self.e._loads(npc["stats_json"] or "{}")
            if not is_publicly_visible(stats):
                continue
            if animal_actor(stats):
                continue  # Individual animals use observe_wildlife and its private memory.
            add("npc", str(npc["id"]), "person", npc["name"], "Visible local person.")

        # Reuse the actor-aware scene projection for service/private-owner
        # gating, then enrich only those safe service ids with its allowlisted
        # infrastructure building projection.
        from .agency import AgencyKernel
        from .player_interactions import PlayerInteractionKernel
        from .public_infrastructure import public_local_infrastructure_db

        agency = AgencyKernel(self.e).public_snapshot_db(
            db, campaign_id, "character", actor_id
        )
        scene = self.e._player_scene_projection_db(
            db, campaign_id, location_id, [agency]
        )
        services = {
            str(item["id"]): item
            for item in scene.get("services", [])
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        }
        buildings = {
            str(item["id"]): item
            for item in scene.get("buildings", [])
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        }
        infrastructure = public_local_infrastructure_db(
            self.e, db, campaign_id, location_id
        )
        infrastructure_by_id = {
            str(item["id"]): item
            for item in infrastructure.get("services", [])
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        }
        for service_id in sorted(services):
            service = services[service_id]
            name = str(service.get("name") or service_id)
            kind = str(service.get("kind") or "service")
            summary = f"Registered local {kind} service."
            if service_id in buildings:
                summary = f"Registered constructed {kind} building."
            projected = infrastructure_by_id.get(service_id)
            building = projected.get("building") if isinstance(projected, Mapping) else None
            if isinstance(building, Mapping) and isinstance(building.get("description"), str) and building["description"]:
                summary = str(building["description"])
            add("service", service_id, "building", name, summary)

        # The scene projector has already excluded foreign/inactive interiors
        # from exits.  Check the same engine access helper again before making
        # an inspect target, including the actor's present interior.
        interior_ids = {location_id}
        interior_ids.update(
            str(item["destination_id"])
            for item in scene.get("exits", [])
            if isinstance(item, Mapping) and isinstance(item.get("destination_id"), str)
        )
        for interior_id in sorted(interior_ids):
            row = db.execute(
                "SELECT id,name,state_json FROM locations WHERE campaign_id=? AND id=?",
                (campaign_id, interior_id),
            ).fetchone()
            if row is None or not self.e._actor_can_enter_location_db(
                db, campaign_id, "character", actor_id, interior_id
            ):
                continue
            if self.e._constructed_interior_access(self.e._loads(row["state_json"] or "{}")) is not None:
                add("interior", interior_id, "building", row["name"], "Accessible constructed interior.")

        # Reuse PlayerInteraction's reachability and visibility projection for
        # scene features instead of querying feature state directly.
        interaction_options = PlayerInteractionKernel(self.e)._options_db(
            db, campaign_id, dict(actor)
        )
        objects = interaction_options.get("objects", [])
        if isinstance(objects, list) and len(objects) > MAX_CANONICAL_OBSERVATIONS:
            truncated = True
        for obj in objects[:MAX_CANONICAL_OBSERVATIONS] if isinstance(objects, list) else []:
            if not isinstance(obj, Mapping) or not isinstance(obj.get("id"), str):
                continue
            operations = obj.get("operations")
            label = str(obj.get("kind") or "object")
            if isinstance(operations, list) and "inspect" in operations:
                add("scene_object", str(obj["id"]), "object", label, "Visible reachable local object.")

        # Filter before the observation limit so private rows cannot crowd out
        # visible items or affect the public truncation flag.
        item_rows = db.execute(
            f"""SELECT i.item_id,d.name FROM inventories i
               JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
               WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0
                 AND {public_visibility_sql('d.metadata_json')}
                 AND {public_visibility_sql('i.metadata_json')}
               ORDER BY i.item_id LIMIT ?""",
            (campaign_id, actor_id, MAX_CANONICAL_OBSERVATIONS + 1),
        ).fetchall()
        if len(item_rows) > MAX_CANONICAL_OBSERVATIONS:
            truncated = True
        for item in item_rows[:MAX_CANONICAL_OBSERVATIONS]:
            add("owned_item", str(item["item_id"]), "object", item["name"], "Item you currently possess.")

        return targets, truncated

    def _canonical_target_by_id_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: sqlite3.Row,
        target_id: str,
    ) -> dict[str, str] | None:
        targets, _truncated = self._canonical_targets_db(db, campaign_id, actor)
        return next(
            (target for target in targets if target["id"] == target_id),
            None,
        )

    def _eligible_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, location_id: str, *, action: str, target_id: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM player_discovery_targets WHERE campaign_id=? AND location_id=? AND availability<>'private'"
        args: list[Any] = [campaign_id, location_id]
        if target_id is not None:
            sql += " AND id=?"
            args.append(target_id)
        rows = db.execute(sql + " ORDER BY id", args).fetchall()
        result: list[sqlite3.Row] = []
        for row in rows:
            actions = self._actions(row, self.e)
            if action not in actions:
                continue
            if action in EXPLICIT_ACTIONS and str(row["availability"]) != "public":
                continue
            result.append(row)
        return result

    def validate_references_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> None:
        action = str(parameters.get("action") or "")
        if action not in DISCOVERY_ACTIONS:
            raise self._unavailable()
        actor = self._actor_db(
            db,
            campaign_id,
            actor_id,
            allow_combat=action == "actions",
        )
        if action not in EXPLICIT_ACTIONS:
            return
        target_id = parameters.get("target_id")
        if not isinstance(target_id, str) or not target_id:
            raise self._unavailable()
        if self._eligible_db(db, campaign_id, actor_id, str(actor["location"]), action=action, target_id=target_id):
            return
        if action == "inspect" and self._canonical_target_by_id_db(
            db, campaign_id, actor, target_id
        ) is not None:
            return
        if action in EXPLICIT_ACTIONS:
            raise self._unavailable()

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        if action not in DISCOVERY_ACTIONS:
            raise self._unavailable()
        return {"action": action, "duration_minutes": DISCOVERY_DURATION_MINUTES[action], "provider_advances_time": DISCOVERY_DURATION_MINUTES[action] > 0}

    @staticmethod
    def _safe_target(row: Mapping[str, Any], engine: Any, *, include_text: bool = False, discovered: bool = False) -> dict[str, Any]:
        result = {"target_id": str(row["id"]), "kind": str(row["target_kind"]), "title": str(row["public_title"]), "summary": str(row["public_summary"]), "discovered": discovered}
        if include_text and row["readable_text"]:
            result["readable_text"] = str(row["readable_text"])
        return result

    def _journal_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> list[dict[str, Any]]:
        rows = db.execute(
            """SELECT t.*,r.discovered_world_time,r.discovered_by FROM player_discovery_records r
               JOIN player_discovery_targets t ON t.campaign_id=r.campaign_id AND t.id=r.target_id
               WHERE r.campaign_id=? AND r.actor_id=? AND t.availability<>'private'
               ORDER BY r.discovered_world_time DESC,t.id LIMIT 50""",
            (campaign_id, actor_id),
        ).fetchall()
        return [
            {
                **self._safe_target(
                    row,
                    self.e,
                    include_text=str(row["discovered_by"]) == "read",
                    discovered=True,
                ),
                "discovered_world_time": str(row["discovered_world_time"]),
            }
            for row in rows
        ]

    def _options_db(self, db: sqlite3.Connection, campaign_id: str, actor: sqlite3.Row) -> dict[str, Any]:
        location_id = str(actor["location"])
        rows = db.execute(
            """SELECT * FROM player_discovery_targets
               WHERE campaign_id=? AND location_id=? AND availability='public' ORDER BY id""",
            (campaign_id, location_id),
        ).fetchall()
        targets = []
        for row in rows:
            actions = self._actions(row, self.e) & EXPLICIT_ACTIONS
            if actions:
                targets.append({**self._safe_target(row, self.e), "actions": sorted(actions)})
        canonical_targets, canonical_targets_truncated = self._canonical_targets_db(
            db, campaign_id, actor
        )
        targets.extend(
            {**self._safe_target(target, self.e), "actions": ["inspect"]}
            for target in canonical_targets
        )
        targets.sort(key=lambda item: str(item["target_id"]))
        return {"action": "options", "location_id": location_id, "targets": targets, "canonical_targets_truncated": canonical_targets_truncated, "available_methods": ["inspect", "read", "search", "listen"], "journal_summary": {"count": len(self._journal_db(db, campaign_id, str(actor["id"])))}}

    def options(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            return self._completion("options", self._options_db(db, campaign_id, actor))

    def journal(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            self._actor_db(db, campaign_id, actor_id)
            return self._completion("journal", {"records": self._journal_db(db, campaign_id, actor_id)})

    @staticmethod
    def _completion(action: str, payload: Mapping[str, Any], new_findings: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {"action": action, "completed": True, "new_findings": list(new_findings or []), **dict(payload)}

    def _check_passes(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: sqlite3.Row,
        row: sqlite3.Row,
    ) -> bool:
        policy = self.e._loads(row["check_policy_json"] or "{}")
        if not isinstance(policy, dict) or not policy:
            return True
        skill, dc = policy.get("skill"), policy.get("dc")
        if not isinstance(skill, str) or isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
            return False
        from .player_checks import SKILL_TO_ABILITY
        from .rules import RulesKernel

        ability = SKILL_TO_ABILITY.get(skill)
        if ability is None:
            return False
        try:
            abilities = self.e._loads(actor["abilities_json"] or "{}")
            ability_modifier = int(abilities.get(ability, 0) or 0) if isinstance(abilities, dict) else 0
            proficiency_bonus = int(actor["proficiency_bonus"] or 0)
            profile = RulesKernel(self.e)._profile_db(
                db, campaign_id, "character", str(actor["id"])
            )
            proficiencies = {
                str(value).strip().lower().replace(" ", "_").replace("-", "_")
                for value in profile.get("skill_proficiencies", [])
            }
            metadata = profile.get("metadata") if isinstance(profile.get("metadata"), dict) else {}
            expertise = {
                str(value).strip().lower().replace(" ", "_").replace("-", "_")
                for key in ("expertise", "skill_expertise", "expertise_skills")
                for value in (metadata.get(key) or [])
                if isinstance(metadata.get(key) or [], (list, tuple, set))
            }
            modifier = ability_modifier + proficiency_bonus * (
                2 if skill in expertise else (1 if skill in proficiencies else 0)
            )
            check = self.e._resolve_check_db(
                db,
                campaign_id,
                modifier,
                dc,
                "normal",
                namespace=f"player_discovery:{row['id']}:{skill}",
            )
        except (KeyError, TypeError, ValueError, sqlite3.Error):
            return False
        return bool(check["success"])

    def _record_discovery_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: sqlite3.Row,
        row: sqlite3.Row,
        action: str,
        world_time: str,
        revision: int,
    ) -> tuple[bool, dict[str, Any], list[str]]:
        existing = db.execute(
            """SELECT discovered_by FROM player_discovery_records
               WHERE campaign_id=? AND actor_id=? AND target_id=?""",
            (campaign_id, str(actor["id"]), str(row["id"])),
        ).fetchone()
        inserted = db.execute(
            """INSERT INTO player_discovery_records(campaign_id,actor_id,target_id,discovered_world_time,discovered_by,updated_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(campaign_id,actor_id,target_id) DO NOTHING""",
            (campaign_id, str(actor["id"]), str(row["id"]), world_time, action, self.e._now()),
        ).rowcount == 1
        if existing is not None and action == "read" and str(existing["discovered_by"]) != "read":
            db.execute(
                """UPDATE player_discovery_records
                   SET discovered_by='read',updated_at=?
                   WHERE campaign_id=? AND actor_id=? AND target_id=?""",
                (self.e._now(), campaign_id, str(actor["id"]), str(row["id"])),
            )
        fact_id = row["linked_fact_id"]
        if fact_id:
            from .turn_router import TurnRouter
            fact = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=? AND status<>'retracted'", (campaign_id, str(fact_id))).fetchone()
            if fact is not None:
                router = TurnRouter(self.e)
                router._upsert_entity_db(db, campaign_id, "character", str(actor["id"]), str(actor["name"]), source_table="characters")
                db.execute(
                    """INSERT INTO we4_beliefs(campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
                       VALUES(?,?,?,?,?,NULL,?,NULL,?,?,?)
                       ON CONFLICT(campaign_id,believer_key,fact_id) DO UPDATE SET belief_value_json=excluded.belief_value_json,confidence=excluded.confidence,status=excluded.status,updated_at=excluded.updated_at""",
                    (campaign_id, f"character:{actor['id']}", str(fact_id), fact["object_value_json"], float(row["belief_confidence"]), world_time, str(row["belief_status"]), self.e._dumps({"source": "player_discovery", "target_id": str(row["id"]), "claim_kind": str(row["claim_kind"])}), self.e._now()),
                )
                belief = router._decode_belief_row(db.execute("SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?", (campaign_id, f"character:{actor['id']}", str(fact_id))).fetchone())
                router._upsert_belief_claim_db(db, campaign_id, belief, fact, revision)
        learned_recipe_ids = self._learn_recipe_knowledge_db(
            db,
            campaign_id,
            actor,
            row,
            action=action,
            world_time=world_time,
            revision=revision,
        )
        return inserted, self._safe_target(
            row, self.e, include_text=action == "read", discovered=True
        ), learned_recipe_ids

    def _learn_recipe_knowledge_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: sqlite3.Row,
        row: sqlite3.Row,
        *,
        action: str,
        world_time: str,
        revision: int,
    ) -> list[str]:
        """Learn authored recipe objects from one actor-known readable source.

        The discovery target supplies no effect.  Its already-validated public
        fact is only a join key: Rules objects independently opt into recipe
        knowledge and bind themselves to that fact through ``source_ref``.
        Both books and institution teaching therefore settle into the existing
        ``rule_actor_objects`` ledger.
        """

        if (
            action != "read"
            or str(row["target_kind"]) != "document"
            or not str(row["readable_text"] or "")
            or not row["linked_fact_id"]
        ):
            return []
        fact_id = str(row["linked_fact_id"])
        if db.execute(
            """SELECT 1 FROM we4_facts AS f
               JOIN we4_beliefs AS b
                 ON b.campaign_id=f.campaign_id AND b.fact_id=f.fact_id
               WHERE f.campaign_id=? AND f.fact_id=? AND f.status='active'
                 AND b.believer_key=? AND b.status='believes'""",
            (campaign_id, fact_id, f"character:{actor['id']}"),
        ).fetchone() is None:
            return []

        from .player_crafting import (
            _RECIPE_KNOWLEDGE_TAG,
            _RECIPE_TAG_PREFIX,
            PlayerCraftingError,
            PlayerCraftingKernel,
        )

        rows = db.execute(
            """SELECT id,tags_json FROM rule_objects AS o
               WHERE campaign_id=? AND object_kind='other' AND source_ref=?
                 AND json_valid(tags_json)
                 AND EXISTS (
                     SELECT 1 FROM json_each(o.tags_json)
                     WHERE type='text' AND value=?
                 )
                 AND EXISTS (
                     SELECT 1 FROM json_each(o.tags_json)
                     WHERE type='text' AND value LIKE 'recipe:%'
                 )
               ORDER BY id LIMIT ?""",
            (
                campaign_id,
                fact_id,
                _RECIPE_KNOWLEDGE_TAG,
                MAX_RECIPE_LEARNINGS_PER_SOURCE + 1,
            ),
        ).fetchall()
        if len(rows) > MAX_RECIPE_LEARNINGS_PER_SOURCE:
            return []

        crafting = PlayerCraftingKernel(self.e)
        authorized: list[tuple[str, str]] = []
        for candidate in rows:
            try:
                tags = self.e._loads(candidate["tags_json"] or "[]")
            except (TypeError, ValueError):
                continue
            recipe_tags = (
                [
                    tag[len(_RECIPE_TAG_PREFIX) :]
                    for tag in tags
                    if isinstance(tag, str) and tag.startswith(_RECIPE_TAG_PREFIX)
                ]
                if isinstance(tags, list)
                else []
            )
            if len(recipe_tags) != 1:
                continue
            recipe_id = recipe_tags[0]
            try:
                public_recipe = crafting._public_recipe_db(
                    db, campaign_id, recipe_id
                )
                knowledge = crafting._recipe_knowledge_object_db(
                    db, campaign_id, recipe_id
                )
            except (KeyError, PlayerCraftingError, TypeError, ValueError):
                continue
            if (
                public_recipe["recipe_id"] != recipe_id
                or knowledge is None
                or str(knowledge["id"]) != str(candidate["id"])
            ):
                continue
            authorized.append((str(candidate["id"]), recipe_id))

        from .rules import RulesKernel

        learned: list[str] = []
        rules = RulesKernel(self.e)
        for object_id, recipe_id in authorized:
            grant = rules.grant_object_db(
                db,
                campaign_id,
                "character",
                str(actor["id"]),
                object_id,
                source="player_discovery_read",
                metadata={"target_id": str(row["id"]), "fact_id": fact_id},
                revision=revision,
                when=world_time,
                preserve_existing=True,
            )
            if grant.get("created"):
                learned.append(recipe_id)
        return learned

    def _execute_mutation(self, campaign_id: str, actor_id: str, action: str, target_id: str | None, execution_key: str) -> dict[str, Any]:
        request = {"actor_id": actor_id, "action": action, "target_id": target_id}
        digest = self._digest(request)
        with self.e._write_db() as db:
            prior = db.execute("SELECT request_digest,result_json FROM player_discovery_executions WHERE campaign_id=? AND execution_key=?", (campaign_id, execution_key)).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != digest:
                    raise PlayerDiscoveryError("discovery idempotency conflict")
                result = self.e._loads(prior["result_json"])
                result["idempotent_replay"] = True
                return result
            actor = self._actor_db(db, campaign_id, actor_id)
            if action in SEARCH_ACTIONS:
                SimulationKernel(self.e).advance_db(db, campaign_id, DISCOVERY_DURATION_MINUTES[action], reason=f"player discovery {action}")
                actor = self._actor_db(db, campaign_id, actor_id)
            location_id = str(actor["location"])
            if action in EXPLICIT_ACTIONS:
                candidates = self._eligible_db(db, campaign_id, actor_id, location_id, action=action, target_id=target_id)
                if not candidates:
                    raise self._unavailable()
                truncated = False
            else:
                candidates = self._eligible_db(db, campaign_id, actor_id, location_id, action=action)
                candidates = [row for row in candidates if str(row["availability"]) == "search_only"]
                known_ids = {
                    str(record["target_id"])
                    for record in db.execute(
                        """SELECT target_id FROM player_discovery_records
                           WHERE campaign_id=? AND actor_id=?""",
                        (campaign_id, actor_id),
                    ).fetchall()
                }
                candidates = [row for row in candidates if str(row["id"]) not in known_ids]
                truncated = len(candidates) > MAX_DISCOVERY_FINDINGS
                candidates = candidates[:MAX_DISCOVERY_FINDINGS]
            current = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            world_time = str(current["world_time"])
            revision = self.e._next_revision(db, campaign_id)
            findings: list[dict[str, Any]] = []
            learned_recipe_ids: list[str] = []
            selected_target: dict[str, Any] | None = None
            existing_ids = {
                str(record["target_id"])
                for record in db.execute(
                    """SELECT target_id FROM player_discovery_records
                       WHERE campaign_id=? AND actor_id=?""",
                    (campaign_id, actor_id),
                ).fetchall()
            }
            for row in candidates:
                if str(row["id"]) in existing_ids or self._check_passes(
                    db, campaign_id, actor, row
                ):
                    is_new, finding, learned = self._record_discovery_db(
                        db, campaign_id, actor, row, action, world_time, revision
                    )
                    if is_new:
                        findings.append(finding)
                    learned_recipe_ids.extend(learned)
                    if action in EXPLICIT_ACTIONS:
                        selected_target = finding
            if findings or learned_recipe_ids:
                self.e._insert_event(db, campaign_id, revision, "player_discovery", "Character made a discovery", region=location_id, actor_id=actor_id, payload={"count": len(findings), "learned_recipe_count": len(set(learned_recipe_ids))}, world_time_override=world_time, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id)
            result = self._completion(action, {"location_id": location_id, "duration_minutes": DISCOVERY_DURATION_MINUTES[action], "world_time": world_time, "revision": revision}, findings)
            if learned_recipe_ids:
                result["learned_recipe_ids"] = sorted(set(learned_recipe_ids))
            if action in EXPLICIT_ACTIONS:
                result["selected_target"] = selected_target
            else:
                result["search_truncated"] = truncated
            result["idempotent_replay"] = False
            db.execute("INSERT INTO player_discovery_executions(campaign_id,execution_key,request_digest,result_json,created_at) VALUES(?,?,?,?,?)", (campaign_id, execution_key, digest, self.e._dumps(result), self.e._now()))
            return result

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise self._unavailable()
        action = str(payload.get("action") or "")
        if action == "actions":
            from .action_proposals import propose_actions

            with self.e._db() as db:
                self._actor_db(
                    db, campaign_id, actor_id, allow_combat=True
                )
            proposals = propose_actions(
                self.e,
                campaign_id,
                actor_id,
                payload.get("query", ""),
                capability_id=payload.get("capability_id"),
                limit=payload.get("limit", 8),
            )
            return self._completion(
                "actions",
                {
                    "action_proposals": proposals,
                    "advisory": {
                        "authorization": "unknown",
                        "feasibility": "unknown",
                        "discovery_is_authorization": False,
                    },
                },
            )
        if action == "options": return self.options(campaign_id, actor_id=actor_id)
        if action == "journal": return self.journal(campaign_id, actor_id=actor_id)
        if action not in {"inspect", "read", "search", "listen"}: raise self._unavailable()
        key = payload.get("_server_execution_key")
        if not isinstance(key, str) or not key: raise PlayerDiscoveryError("discovery requires a server execution key")
        target_id = str(payload.get("target_id") or "") if action in EXPLICIT_ACTIONS else None
        # Canonical observations are already visible state.  Inspecting them
        # must not manufacture a journal record, belief, event, revision, or
        # idempotency row; authored inspect/read retains its existing policy.
        if action == "inspect" and target_id:
            with self.e._db() as db:
                actor = self._actor_db(db, campaign_id, actor_id)
                target = self._canonical_target_by_id_db(
                    db, campaign_id, actor, target_id
                )
                if target is not None:
                    campaign = db.execute(
                        "SELECT world_time,revision FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()
                    return self._completion(
                        action,
                        {
                            "location_id": str(actor["location"]),
                            "duration_minutes": DISCOVERY_DURATION_MINUTES[action],
                            "world_time": str(campaign["world_time"]),
                            "revision": int(campaign["revision"]),
                            "selected_target": self._safe_target(target, self.e),
                            "idempotent_replay": False,
                        },
                    )
        return self._execute_mutation(campaign_id, actor_id, action, target_id, key)
