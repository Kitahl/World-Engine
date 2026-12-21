"""Bounded player observation and foraging over existing finite resource nodes.

This provider deliberately does not create wildlife, plants, stock, routes, or
weather outcomes.  It exposes only eligible materialized resource nodes at the
controlled character's current location; observation persists actor-scoped
knowledge and foraging transfers real finite stock into the canonical inventory.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from typing import Any

from .animal_husbandry import AnimalHusbandryKernel, HUSBANDRY_ACTIONS
from .economy import EconomyKernel
from .public_visibility import is_publicly_visible, public_location, public_visibility_sql
from .simulation import SimulationKernel

FORAGE_DURATION_MINUTES = 60
MAX_FORAGE_QUANTITY = 1_000_000.0
# These are methods over *materialized resource nodes*, not generic verbs that
# conjure animals, fish, or loot.  An authored node must opt into one of the
# non-baseline methods below before it becomes an action a player can take.
# This keeps a world with visible creature NPCs but no prey/resource state from
# pretending that it supports hunting.
HARVEST_METHODS = frozenset({
    "forage", "log", "mine", "quarry", "excavate", "hunt", "fish", "trap",
})
_TIME_BEARING_ACTIONS = frozenset({"forage", "harvest", "hunt", "fish", "trap"})
_ZERO_TIME_ACTIONS = frozenset({"options", "observe", "observe_wildlife"})
_HABITAT_ACTIONS = frozenset({"protect_habitat", "damage_habitat"})
_WILDLIFE_ACTIONS = _HABITAT_ACTIONS | {"approach_wildlife"}
_WILDLIFE_ACTION_MINUTES = 10
_SUPPORTED_ACTIONS = _TIME_BEARING_ACTIONS | _ZERO_TIME_ACTIONS | _WILDLIFE_ACTIONS | HUSBANDRY_ACTIONS | {"creature"}

WILDERNESS_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_wilderness_discoveries (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    target_kind TEXT NOT NULL CHECK(target_kind IN ('resource_node')),
    target_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    discovered_world_time TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,actor_id,target_kind,target_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS player_wilderness_executions (
    campaign_id TEXT NOT NULL,
    execution_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,execution_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
"""


def outdoor_site(location_tags):
    return bool(location_tags & {"outdoors", "wilderness", "forest", "plains", "coast", "highlands", "wetlands", "desert", "tundra"})


def gathering_methods(metadata, item_id, item_tags, outdoor):
    """One eligibility rule for generated-site diagnostics and live observations."""
    # Managed crop nodes are harvested only through the shared crop
    # lifecycle/extractor gate; wilderness harvesting must not bypass it.
    if "crop_profile_v1" in metadata:
        return []
    # Explicit concealment overrides both generated and authored
    # gathering eligibility. Discovery must never declassify a node.
    if not is_publicly_visible(metadata):
        return []
    # Generated worlds contain finite raw-resource nodes, but not all
    # of those are free wilderness gathering (grain/ore/timber may
    # represent managed fields, mines, or stock).  The current
    # generator's herb node is the deliberately natural baseline;
    # authored worlds must opt in with explicit metadata.
    generated_herbs = (
        isinstance(metadata.get("generated_namespace"), str)
        and str(item_id).endswith("__item_herbs")
    )
    eligible = metadata.get("wilderness_observable") is True or (
        generated_herbs and outdoor and "resource" in item_tags
    )
    if not eligible:
        return []
    methods = metadata.get("wilderness_methods", ["forage"])
    if not isinstance(methods, list) or not methods or any(
        not isinstance(method, str) or method not in HARVEST_METHODS
        for method in methods
    ):
        # Invalid authoring never turns into a public affordance.
        return []
    return sorted(set(methods))


class WildernessError(ValueError):
    """Typed provider error for unavailable or infeasible wilderness actions."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PlayerWildernessKernel:
    """Actor-bound wilderness surface; all writes occur in one transaction."""

    def __init__(self, engine: Any):
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        for statement in WILDERNESS_SCHEMA.split(";\n"):
            if statement.strip():
                db.execute(statement)

    @staticmethod
    def _digest(value: Mapping[str, Any]) -> str:
        return hashlib.sha256(
            json.dumps(dict(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        ).hexdigest()

    def _actor_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> sqlite3.Row:
        actor = db.execute(
            "SELECT id,location,status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if actor is None or str(actor["status"]) != "alive" or int(actor["hp"]) <= 0:
            raise WildernessError("WILDERNESS_ACTOR_UNAVAILABLE", "The controlled character cannot forage.")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is not None and str(slot["active_character_id"] or "") not in {"", actor_id}:
            raise WildernessError("WILDERNESS_ACTIVE_SAVE_MISMATCH", "The character is not bound to the active save.")
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise WildernessError("WILDERNESS_NOT_ALLOWED_IN_COMBAT", "Foraging is not available during active combat.")
        return actor

    def _eligible_nodes_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str, *, target_id: str | None = None
    ) -> list[dict[str, Any]]:
        location = db.execute(
            "SELECT tags_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        if location is None:
            return []
        location_tags = {
            str(value).strip().lower()
            for value in self.e._loads(location["tags_json"] or "[]")
            if isinstance(value, str)
        }
        outdoor = outdoor_site(location_tags)
        # Discovery lists only stocked nodes. For an already observed target
        # verify location, visibility and method even if the last unit was taken.
        # The harvest transaction owns the stock check and its recovery code.
        target_filter = "AND r.id=?" if target_id is not None else "AND r.qty>0"
        parameters = (campaign_id, location_id, target_id) if target_id is not None else (campaign_id, location_id)
        rows = db.execute(
            f"""SELECT r.id,r.location_id,r.item_id,r.qty,r.qty_max,r.metadata_json,
                      d.name,d.tags_json
                 FROM resource_nodes r JOIN item_defs d
                   ON d.campaign_id=r.campaign_id AND d.id=r.item_id
                 WHERE r.campaign_id=? AND r.location_id=?
                   AND {public_visibility_sql('d.metadata_json')}
                   AND {public_visibility_sql('r.metadata_json')}
                   {target_filter}
                 ORDER BY r.id""",
            parameters,
        ).fetchall()
        result = []
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            metadata = metadata if isinstance(metadata, dict) else {}
            item_tags = {
                str(value).strip().lower()
                for value in self.e._loads(row["tags_json"] or "[]")
                if isinstance(value, str)
            }
            methods = gathering_methods(metadata, row["item_id"], item_tags, outdoor)
            if not methods:
                continue
            result.append(
                {
                    "target_kind": "resource_node",
                    "target_id": str(row["id"]),
                    "item_id": str(row["item_id"]),
                    "name": str(row["name"]),
                    "available_qty": float(row["qty"]),
                    "capacity": float(row["qty_max"]),
                    "methods": methods,
                }
            )
        return result

    def options(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        """Read current eligible materialized targets without creating a discovery."""
        campaign_id, actor_id = self.e._clean_id(campaign_id), self.e._clean_id(actor_id)
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            targets = self._eligible_nodes_db(db, campaign_id, str(actor["location"]))
            creatures = self._eligible_creatures_db(
                db, campaign_id, str(actor["location"])
            )
            wildlife_actions = self._wildlife_actions_db(
                db, campaign_id, str(actor["location"]), actor_id,
            )
            husbandry_actions, domestic_animals = AnimalHusbandryKernel(self.e).local_db(
                db, campaign_id, actor_id, str(actor["location"]),
            )
        return {
            "action": "options",
            "location_id": str(actor["location"]),
            "targets": targets,
            "visible_creatures": creatures,
            "wildlife_actions": [offer for offer, _target in wildlife_actions + husbandry_actions],
            "domestic_animals": domestic_animals,
            "forage_duration_minutes": FORAGE_DURATION_MINUTES,
            "authority_note": "Options are read-only. Observe a returned materialized target before harvesting it by one of its advertised methods.",
        }

    def _eligible_creatures_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str
    ) -> list[dict[str, str]]:
        """Return only living, explicitly authored, currently visible wildlife."""
        creatures: list[dict[str, str]] = []
        # Explicit authoring classifies wildlife; a name or body shape is not
        # enough (a person, pet or mount must not become a wild creature).
        for npc in db.execute(
            """SELECT n.id,n.name,n.stats_json FROM npcs n
               WHERE n.campaign_id=? AND n.location=? AND n.status='alive' AND n.hp>0
                 AND NOT EXISTS(SELECT 1 FROM ownership o WHERE o.campaign_id=n.campaign_id
                                AND o.asset_kind='animal' AND o.asset_id=n.id)
               ORDER BY n.id""",
            (campaign_id, location_id),
        ):
            stats = self.e._loads(npc["stats_json"] or "{}")
            if (
                isinstance(stats, dict)
                and stats.get("wilderness_creature") is True
                and is_publicly_visible(stats)
            ):
                creatures.append(
                    {"npc_id": str(npc["id"]), "name": str(npc["name"])}
                )
                if len(creatures) == 50:
                    break
        return creatures

    def _aggregate_wildlife_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str
    ) -> list[dict[str, Any]]:
        """Read quantity from explicitly authored aggregate wildlife stocks."""
        return [
            {"resource_id": row["id"], "name": row["name"], "qty": float(row["qty"])}
            for row in self._aggregate_stock_rows(db, campaign_id, location_id)
            if math.isfinite(row["qty"]) and row["qty"] >= 0
        ]

    @staticmethod
    def _aggregate_stock_rows(db: sqlite3.Connection, campaign_id: str, location_id: str) -> list[sqlite3.Row]:
        return db.execute(
            f"""SELECT r.id, d.name, r.qty, r.item_id, r.regen_per_day, r.metadata_json
                  FROM resource_nodes r JOIN item_defs d
                    ON d.campaign_id=r.campaign_id AND d.id=r.item_id
                 WHERE r.campaign_id=? AND r.location_id=?
                   AND CASE WHEN json_valid(r.metadata_json) THEN
                       json_type(r.metadata_json, '$.wilderness_aggregate_wildlife')='true'
                       AND json_type(r.metadata_json, '$.crop_profile_v1') IS NULL
                       ELSE 0 END
                   AND {public_visibility_sql('r.metadata_json')}
                   AND {public_visibility_sql('d.metadata_json')}
                 ORDER BY r.id LIMIT 50""",
            (campaign_id, location_id),
        ).fetchall()

    def _wildlife_actions_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str, actor_id: str,
    ) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        from .npc_combat import NpcCombatKernel

        actions = []
        for creature in self._eligible_creatures_db(db, campaign_id, location_id):
            npc_id = creature["npc_id"]
            row = db.execute("SELECT stats_json FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone()
            stats = self.e._loads(row["stats_json"])
            hostile_attack = stats.get("wilderness_hostile_attack_id")
            refuge = stats.get("wilderness_retreat_location")
            if not isinstance(hostile_attack, str) and not isinstance(refuge, str):
                continue
            in_combat = db.execute(
                """SELECT 1 FROM combats c, json_each(c.participants_json) p
                   WHERE c.campaign_id=? AND c.status='active'
                     AND json_extract(p.value,'$.kind')='npc' AND json_extract(p.value,'$.id')=?""",
                (campaign_id, npc_id),
            ).fetchone()
            if in_combat:
                continue
            if isinstance(hostile_attack, str):
                if not any(activity["id"] == hostile_attack for activity in
                           NpcCombatKernel(self.e)._candidates_db(db, campaign_id, npc_id)):
                    continue
                label = f"Approach hostile {creature['name']}"
                target = {**creature, "attack_id": hostile_attack}
            else:
                link = db.execute(
                    """SELECT ll.metadata_json,l.state_json FROM location_links ll JOIN locations l
                         ON l.campaign_id=ll.campaign_id AND l.id=ll.to_id
                       WHERE ll.campaign_id=? AND ll.from_id=? AND ll.to_id=? AND ll.travel_hours<=?""",
                    (campaign_id, location_id, refuge, _WILDLIFE_ACTION_MINUTES / 60),
                ).fetchone()
                if (link is None or not is_publicly_visible(self.e._loads(link["metadata_json"]))
                        or not public_location(self.e._loads(link["state_json"]))
                        or not self.e._actor_can_enter_location_db(db, campaign_id, "npc", npc_id, refuge)):
                    continue
                label = f"Approach {creature['name']}"
                target = {**creature, "refuge": refuge}
            actions.append((
                {
                    "label": label, "capability": "player.wilderness.interact",
                    "parameters": {"action": "approach_wildlife", "npc_id": npc_id},
                },
                target,
            ))
        stocks = self._aggregate_stock_rows(db, campaign_id, location_id)
        if not stocks:
            return actions
        stock_rules = [
            self.e._loads(row["params_json"]) for row in db.execute(
                "SELECT params_json FROM sim_rules WHERE campaign_id=? AND enabled=1 AND archetype='stock'",
                (campaign_id,),
            )
        ]
        for node in stocks:
            metadata = self.e._loads(node["metadata_json"])
            healthy = metadata.get("wilderness_habitat_regen_per_day")
            permitted = metadata.get("wilderness_permitted_actor_ids")
            if (type(healthy) not in (float, int) or not 0 < healthy < math.inf
                    or (permitted is not None and (not isinstance(permitted, list) or actor_id not in permitted))
                    or not any(
                        (not rule.get("item_id") or rule["item_id"] == node["item_id"])
                        and (not rule.get("location_id") or rule["location_id"] == location_id)
                        for rule in stock_rules if isinstance(rule, dict)
                    )):
                continue
            current = float(node["regen_per_day"])
            if current == 0:
                action, label, rate = "protect_habitat", "Protect", healthy
            elif current == healthy:
                action, label, rate = "damage_habitat", "Damage", 0.0
            else:
                continue
            actions.append((
                {
                    "label": f"{label} habitat · {node['name']}", "capability": "player.wilderness.interact",
                    "parameters": {"action": action, "resource_id": node["id"]},
                },
                {"resource_id": node["id"], "name": node["name"], "rate": float(rate), "prior_rate": current},
            ))
        return actions

    def _wildlife_target_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        actor = self._actor_db(db, campaign_id, actor_id)
        location_id = str(actor["location"])
        if parameters.get("action") in HUSBANDRY_ACTIONS:
            offers, _animals = AnimalHusbandryKernel(self.e).local_db(db, campaign_id, actor_id, location_id)
        else:
            offers = self._wildlife_actions_db(db, campaign_id, location_id, actor_id)
        for offer, target in offers:
            if offer["parameters"] == parameters:
                return location_id, target
        raise WildernessError("WILDERNESS_TARGET_UNAVAILABLE", "That wildlife action is unavailable here.")

    def _apply_wildlife_action(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any], execution_key: str,
    ) -> dict[str, Any]:
        campaign_id, actor_id = self.e._clean_id(campaign_id), self.e._clean_id(actor_id)
        execution_key = self.e._clean_id(execution_key)
        request_digest = self._digest({"actor_id": actor_id, **parameters})
        action = parameters["action"]
        with self.e._write_db() as db:
            prior = db.execute(
                "SELECT request_digest,result_json FROM player_wilderness_executions WHERE campaign_id=? AND execution_key=?",
                (campaign_id, execution_key),
            ).fetchone()
            if prior is not None:
                if prior["request_digest"] != request_digest:
                    raise WildernessError("WILDERNESS_IDEMPOTENCY_CONFLICT", "The execution key was already used for another request.")
                return {**self.e._loads(prior["result_json"]), "idempotent_replay": True}
            if action == "creature":
                from .creature_policy import act_db, view_db
                self.validate_references_db(db, campaign_id, actor_id, parameters)
                act_db(self.e, db, campaign_id, "character", actor_id, parameters["behavior"])
                SimulationKernel(self.e).advance_db(db, campaign_id, 60, reason=action)
                result = {
                    "action": action, "behavior": parameters["behavior"], "duration_minutes": 60,
                    "world_time": db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()[0],
                    "revision": self.e._next_revision(db, campaign_id), "idempotent_replay": False,
                    "creature": view_db(self.e, db, campaign_id, "character", actor_id),
                }
                db.execute("INSERT INTO player_wilderness_executions(campaign_id,execution_key,request_digest,result_json,created_at) VALUES(?,?,?,?,?)",
                           (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()))
                return result
            start_location, _ = self._wildlife_target_db(db, campaign_id, actor_id, parameters)
            SimulationKernel(self.e).advance_db(db, campaign_id, _WILDLIFE_ACTION_MINUTES, reason=action)
            location_id, target = self._wildlife_target_db(db, campaign_id, actor_id, parameters)
            if location_id != start_location:
                raise WildernessError("WILDERNESS_TARGET_UNAVAILABLE", "That wildlife action is unavailable here.")
            world_time = str(db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"])
            if action == "approach_wildlife" and "attack_id" in target:
                from .npc_combat import NpcCombatKernel
                from .rules import RulesKernel

                try:
                    attack = RulesKernel(self.e).resolve_activity(
                        campaign_id, target["attack_id"], "npc", target["npc_id"], _db=db,
                        targets=[{"kind": "character", "id": actor_id}],
                    )
                except (KeyError, ValueError) as exc:
                    raise WildernessError("WILDERNESS_TARGET_UNAVAILABLE", "That wildlife action is unavailable here.") from exc
                response = NpcCombatKernel._project_result(attack, "character", actor_id)
                revision = int(attack["revision"])
                detail = {
                    "npc_id": target["npc_id"], "name": target["name"], "outcome": "attacked",
                    "hit": response["hit"], "critical": response["critical"], "damage_applied": response["damage_applied"],
                }
            elif action == "approach_wildlife":
                revision = self.e._next_revision(db, campaign_id)
                self.e._move_actor_db(
                    db, campaign_id, "npc", target["npc_id"], target["refuge"],
                    reason="Wildlife retreated after an approach", revision=revision, world_time=world_time,
                )
                detail = {"npc_id": target["npc_id"], "name": target["name"], "outcome": "retreated"}
            elif action in HUSBANDRY_ACTIONS:
                revision = self.e._next_revision(db, campaign_id)
                detail = AnimalHusbandryKernel(self.e).apply_db(db, campaign_id, actor_id, parameters, target, world_time)
            else:
                revision = self.e._next_revision(db, campaign_id)
                db.execute(
                    "UPDATE resource_nodes SET regen_per_day=?,updated_at=? WHERE campaign_id=? AND id=?",
                    (target["rate"], self.e._now(), campaign_id, target["resource_id"]),
                )
                detail = {
                    "resource_id": target["resource_id"], "name": target["name"],
                    "outcome": "habitat_protected" if action == "protect_habitat" else "habitat_damaged",
                    "regeneration_before": target["prior_rate"], "regeneration_after": target["rate"],
                }
            self.e._insert_event(
                db, campaign_id, revision, "player_wildlife_action", "A character acted in the local habitat.",
                region=location_id, actor_id=actor_id, payload={"action": action, **detail},
                world_time_override=world_time, sensitivity="PRIVATE", scope_type="ENTITY",
                principal_kind="character", principal_id=actor_id,
            )
            result = {
                "action": action, **detail, "duration_minutes": _WILDLIFE_ACTION_MINUTES,
                "world_time": world_time, "revision": revision, "idempotent_replay": False,
            }
            db.execute(
                "INSERT INTO player_wilderness_executions(campaign_id,execution_key,request_digest,result_json,created_at) VALUES(?,?,?,?,?)",
                (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()),
            )
        return result

    def observe_wildlife(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        """Remember visible individual wildlife and report current aggregate stocks."""
        from .observations import record_wildlife_observations_db
        from .wildlife_ecology import public_wildlife_behavior_db, public_vegetation_db

        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        with self.e._write_db() as db:
            # Recheck authority, location, life and visibility together in the
            # same transaction that owns the memory write.
            actor = self._actor_db(db, campaign_id, actor_id)
            location_id = str(actor["location"])
            creatures = self._eligible_creatures_db(db, campaign_id, location_id)
            stocks = self._aggregate_wildlife_db(db, campaign_id, location_id)
            row = db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if row is None:
                raise WildernessError(
                    "WILDERNESS_CAMPAIGN_NOT_FOUND", "The campaign does not exist."
                )
            behavior = public_wildlife_behavior_db(
                self.e, db, campaign_id, location_id, creatures, world_time=str(row["world_time"]),
            )
            vegetation = public_vegetation_db(self.e, db, campaign_id, location_id)
            memory = record_wildlife_observations_db(
                self.e,
                db,
                campaign_id,
                actor_id,
                location_id,
                creatures,
                world_time=str(row["world_time"]),
            )
        return {
            "action": "observe_wildlife",
            "location_id": location_id,
            "visible_creatures": creatures,
            "aggregate_wildlife": stocks,
            "wildlife_behavior": behavior,
            "vegetation": vegetation,
            **memory,
            "authority_note": (
                "Individual sightings enter the controlled character's historical memory. "
                "Aggregate quantities report resource stock in stock units."
            ),
        }

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        """Return the server-owned duration for the wilderness operation."""
        action = str(parameters.get("action") or "").strip().lower()
        if action not in _SUPPORTED_ACTIONS:
            raise WildernessError("WILDERNESS_ACTION_UNSUPPORTED", "Unsupported wilderness action.")
        minutes = FORAGE_DURATION_MINUTES if action in _TIME_BEARING_ACTIONS else 0
        if action == "creature":
            minutes = 60
        if action in _WILDLIFE_ACTIONS | HUSBANDRY_ACTIONS:
            minutes = _WILDLIFE_ACTION_MINUTES
        return {
            "action": action,
            "duration_minutes": minutes,
            "provider_advances_time": minutes > 0,
        }

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> None:
        """Validate only actor-scoped discoveries; mutable stock is rechecked on forage."""
        action = str(parameters.get("action") or "").strip().lower()
        if action not in _SUPPORTED_ACTIONS:
            raise WildernessError("WILDERNESS_ACTION_UNSUPPORTED", "Unsupported wilderness action.")
        if action == "creature":
            from .creature_access import current, permits, WILDERNESS
            view = current(db, self.e, campaign_id, actor_id)
            if not view or not permits(view, WILDERNESS, parameters):
                raise WildernessError("WILDERNESS_TARGET_UNAVAILABLE", "That creature action is unavailable.")
            return
        if action in _WILDLIFE_ACTIONS | HUSBANDRY_ACTIONS:
            self._wildlife_target_db(db, campaign_id, actor_id, dict(parameters))
            return
        if action not in _TIME_BEARING_ACTIONS:
            return
        discovery_id = parameters.get("discovery_id")
        if not isinstance(discovery_id, str) or not discovery_id:
            raise WildernessError("WILDERNESS_DISCOVERY_NOT_AVAILABLE", "A discovered resource is required.")
        discovery = db.execute(
            """SELECT d.target_id,d.location_id FROM player_wilderness_discoveries d
               JOIN characters a ON a.campaign_id=d.campaign_id AND a.id=d.actor_id
               WHERE d.campaign_id=? AND d.id=? AND d.actor_id=?
                 AND d.target_kind='resource_node' AND d.location_id=a.location""",
            (campaign_id, discovery_id, actor_id),
        ).fetchone()
        if discovery is None:
            raise WildernessError("WILDERNESS_DISCOVERY_NOT_AVAILABLE", "The discovered resource is not available.")
        method = parameters.get("method") if action == "harvest" else action
        targets = self._eligible_nodes_db(
            db, campaign_id, str(discovery["location_id"]), target_id=str(discovery["target_id"])
        )
        if not any(method in target["methods"] for target in targets):
            raise WildernessError("WILDERNESS_DISCOVERY_NOT_AVAILABLE", "The discovered resource is not available.")

    def observe(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        """Persist actor-scoped discoveries for current eligible resource nodes."""
        campaign_id, actor_id = self.e._clean_id(campaign_id), self.e._clean_id(actor_id)
        with self.e._write_db() as db:
            self.install_schema_db(db)
            actor = self._actor_db(db, campaign_id, actor_id)
            location_id = str(actor["location"])
            targets = self._eligible_nodes_db(db, campaign_id, location_id)
            now_row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if now_row is None:
                raise WildernessError("WILDERNESS_CAMPAIGN_NOT_FOUND", "The campaign does not exist.")
            discoveries = []
            created = 0
            refreshed = 0
            for target in targets:
                discovery_id = "wild_" + self._digest(
                    {"campaign": campaign_id, "actor": actor_id, "kind": target["target_kind"], "target": target["target_id"]}
                )[:24]
                existing = db.execute(
                    """SELECT location_id FROM player_wilderness_discoveries
                       WHERE campaign_id=? AND actor_id=? AND target_kind=? AND target_id=?""",
                    (campaign_id, actor_id, target["target_kind"], target["target_id"]),
                ).fetchone()
                if existing is None:
                    db.execute(
                        """INSERT INTO player_wilderness_discoveries(
                               campaign_id,id,actor_id,target_kind,target_id,location_id,
                               discovered_world_time,metadata_json,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (campaign_id, discovery_id, actor_id, target["target_kind"], target["target_id"], location_id,
                         str(now_row["world_time"]), self.e._dumps({"basis": "local_materialized_resource"}), self.e._now()),
                    )
                    created += 1
                elif str(existing["location_id"]) != location_id:
                    db.execute(
                        """UPDATE player_wilderness_discoveries
                           SET location_id=?,discovered_world_time=?,metadata_json=?,updated_at=?
                           WHERE campaign_id=? AND actor_id=? AND target_kind=? AND target_id=?""",
                        (location_id, str(now_row["world_time"]), self.e._dumps({"basis": "local_materialized_resource"}),
                         self.e._now(), campaign_id, actor_id, target["target_kind"], target["target_id"]),
                    )
                    refreshed += 1
                discoveries.append({"discovery_id": discovery_id, **target})
            from .navigation import scout_db
            scouting, changed = scout_db(self.e, db, campaign_id, actor_id, location_id)
            revision = None
            if created or refreshed or changed:
                revision = self.e._next_revision(db, campaign_id)
                self.e._insert_event(
                    db, campaign_id, revision, "wilderness_observation",
                    "Character scouted local routes and resources",
                    region=location_id, actor_id=actor_id,
                    payload={"discoveries_created": created, "discoveries_refreshed": refreshed, **scouting},
                    world_time_override=str(now_row["world_time"]),
                )
        return {
            "action": "observe",
            "location_id": location_id,
            "discoveries": discoveries,
            "discoveries_created": created,
            "discoveries_refreshed": refreshed,
            "revision": revision,
            "forage_duration_minutes": FORAGE_DURATION_MINUTES,
            **scouting,
            "authority_note": "Observation records personal knowledge of existing resources and visible routes."
        }

    def harvest(
        self, campaign_id: str, *, actor_id: str, discovery_id: str, qty: float,
        execution_key: str, method: str = "forage", action: str = "harvest",
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        discovery_id = self.e._clean_id(discovery_id)
        execution_key = self.e._clean_id(execution_key)
        method = str(method).strip().lower()
        if method not in HARVEST_METHODS:
            raise WildernessError("WILDERNESS_METHOD_UNSUPPORTED", "Unsupported harvesting method.")
        if isinstance(qty, bool) or not isinstance(qty, (int, float)) or not math.isfinite(float(qty)):
            raise WildernessError("WILDERNESS_QUANTITY_INVALID", "Forage quantity must be finite.")
        qty = float(qty)
        if not 0 < qty <= MAX_FORAGE_QUANTITY:
            raise WildernessError("WILDERNESS_QUANTITY_INVALID", "Forage quantity must be positive and bounded.")
        request = {"actor_id": actor_id, "discovery_id": discovery_id, "qty": qty, "method": method, "action": action}
        request_digest = self._digest(request)
        with self.e._write_db() as db:
            self.install_schema_db(db)
            prior = db.execute(
                "SELECT request_digest,result_json FROM player_wilderness_executions WHERE campaign_id=? AND execution_key=?",
                (campaign_id, execution_key),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise WildernessError("WILDERNESS_IDEMPOTENCY_CONFLICT", "The execution key was already used for another request.")
                result = self.e._loads(prior["result_json"])
                result["idempotent_replay"] = True
                return result
            actor = self._actor_db(db, campaign_id, actor_id)
            discovery = db.execute(
                """SELECT * FROM player_wilderness_discoveries
                   WHERE campaign_id=? AND id=? AND actor_id=? AND target_kind='resource_node'""",
                (campaign_id, discovery_id, actor_id),
            ).fetchone()
            if discovery is None or str(discovery["location_id"]) != str(actor["location"]):
                raise WildernessError("WILDERNESS_DISCOVERY_NOT_AVAILABLE", "The observed resource is not available here.")
            node_id = str(discovery["target_id"])
            node = db.execute(
                "SELECT qty,item_id,metadata_json FROM resource_nodes WHERE campaign_id=? AND id=? AND location_id=?",
                (campaign_id, node_id, str(actor["location"])),
            ).fetchone()
            if node is None or float(node["qty"]) < qty:
                raise WildernessError("WILDERNESS_STOCK_UNAVAILABLE", "The observed resource no longer has that quantity.")
            eligible = {target["target_id"]: target for target in self._eligible_nodes_db(db, campaign_id, str(actor["location"]))}
            target = eligible.get(node_id)
            if target is None or method not in target["methods"]:
                raise WildernessError("WILDERNESS_METHOD_UNAVAILABLE", "That harvesting method is not available for the observed resource.")
            metadata = self.e._loads(node["metadata_json"] or "{}")
            metadata = metadata if isinstance(metadata, dict) else {}
            permitted = metadata.get("wilderness_permitted_actor_ids")
            if permitted is not None:
                if not isinstance(permitted, list) or actor_id not in permitted:
                    raise WildernessError("WILDERNESS_PERMISSION_REQUIRED", "The character lacks permission to harvest this resource.")
            tools = metadata.get("wilderness_required_tools", [])
            if not isinstance(tools, list) or any(not isinstance(tool, str) or not tool for tool in tools):
                raise WildernessError("WILDERNESS_REQUIREMENTS_INVALID", "The resource has invalid tool requirements.")
            economy = EconomyKernel(self.e)
            missing_tools = [tool for tool in tools if economy._inventory_qty_db(db, campaign_id, "character", actor_id, tool) < 1]
            if missing_tools:
                raise WildernessError("WILDERNESS_TOOL_REQUIRED", "The character lacks a required harvesting tool.")
            labor_minutes = metadata.get("wilderness_labor_minutes", FORAGE_DURATION_MINUTES)
            if isinstance(labor_minutes, bool) or not isinstance(labor_minutes, int) or not 1 <= labor_minutes <= FORAGE_DURATION_MINUTES:
                raise WildernessError("WILDERNESS_LABOR_INVALID", "The resource has an unsupported labor requirement.")
            SimulationKernel(self.e).advance_db(
                db, campaign_id, FORAGE_DURATION_MINUTES, reason="foraging",
            )
            # The simulation can run cascades at its clock boundaries.  Do
            # not award stock to a character who was moved, incapacitated, or
            # entered combat during that same provider transaction.
            actor = self._actor_db(db, campaign_id, actor_id)
            if str(actor["location"]) != str(discovery["location_id"]):
                raise WildernessError("WILDERNESS_DISCOVERY_NOT_AVAILABLE", "The observed resource is not available here.")
            refreshed_node = db.execute(
                "SELECT qty,item_id,metadata_json FROM resource_nodes WHERE campaign_id=? AND id=? AND location_id=?",
                (campaign_id, node_id, str(actor["location"])),
            ).fetchone()
            if (
                refreshed_node is None
                or refreshed_node["item_id"] != node["item_id"]
                or float(refreshed_node["qty"]) < qty
            ):
                raise WildernessError("WILDERNESS_STOCK_UNAVAILABLE", "The resource changed before foraging completed.")
            refreshed_eligible = {
                target["target_id"]: target
                for target in self._eligible_nodes_db(db, campaign_id, str(actor["location"]))
            }
            refreshed_target = refreshed_eligible.get(node_id)
            if refreshed_target is None or method not in refreshed_target["methods"]:
                raise WildernessError("WILDERNESS_METHOD_UNAVAILABLE", "That harvesting method is no longer available.")
            refreshed_metadata = self.e._loads(refreshed_node["metadata_json"] or "{}")
            refreshed_metadata = refreshed_metadata if isinstance(refreshed_metadata, dict) else {}
            refreshed_permitted = refreshed_metadata.get("wilderness_permitted_actor_ids")
            if refreshed_permitted is not None:
                if not isinstance(refreshed_permitted, list) or actor_id not in refreshed_permitted:
                    raise WildernessError("WILDERNESS_PERMISSION_REQUIRED", "The character no longer has permission to harvest this resource.")
            refreshed_tools = refreshed_metadata.get("wilderness_required_tools", [])
            if not isinstance(refreshed_tools, list) or any(
                not isinstance(tool, str) or not tool for tool in refreshed_tools
            ):
                raise WildernessError("WILDERNESS_REQUIREMENTS_INVALID", "The resource has invalid tool requirements.")
            if any(
                economy._inventory_qty_db(db, campaign_id, "character", actor_id, tool) < 1
                for tool in refreshed_tools
            ):
                raise WildernessError("WILDERNESS_TOOL_REQUIRED", "The character no longer has a required harvesting tool.")
            refreshed_labor = refreshed_metadata.get("wilderness_labor_minutes", FORAGE_DURATION_MINUTES)
            if isinstance(refreshed_labor, bool) or not isinstance(refreshed_labor, int) or not 1 <= refreshed_labor <= FORAGE_DURATION_MINUTES:
                raise WildernessError("WILDERNESS_LABOR_INVALID", "The resource has an unsupported labor requirement.")
            before = float(refreshed_node["qty"])
            db.execute(
                "UPDATE resource_nodes SET qty=?,updated_at=? WHERE campaign_id=? AND id=?",
                (before - qty, self.e._now(), campaign_id, node_id),
            )
            inventory_after = economy._adjust_inventory_db(
                db, campaign_id, "character", actor_id, str(refreshed_node["item_id"]), qty
            )
            revision = self.e._next_revision(db, campaign_id)
            world_time = str(db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"])
            self.e._insert_event(
                db, campaign_id, revision, "player_harvest", "Character harvested a discovered resource",
                region=str(actor["location"]), actor_id=actor_id,
                payload={"discovery_id": discovery_id, "resource_node_id": node_id, "item_id": refreshed_node["item_id"], "method": method, "qty": qty, "remaining": before - qty},
                world_time_override=world_time,
            )
            result = {
                "action": action, "method": method, "discovery_id": discovery_id, "resource_node_id": node_id,
                "item_id": str(refreshed_node["item_id"]), "qty": qty, "remaining_qty": before - qty,
                "inventory_qty": inventory_after, "duration_minutes": FORAGE_DURATION_MINUTES,
                "world_time": world_time, "revision": revision, "idempotent_replay": False,
            }
            db.execute(
                """INSERT INTO player_wilderness_executions(
                       campaign_id,execution_key,request_digest,result_json,created_at)
                   VALUES(?,?,?,?,?)""",
                (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()),
            )
            return result

    def forage(
        self, campaign_id: str, *, actor_id: str, discovery_id: str, qty: float, execution_key: str
    ) -> dict[str, Any]:
        """Compatibility spelling for the default method."""
        return self.harvest(
            campaign_id, actor_id=actor_id, discovery_id=discovery_id, qty=qty,
            execution_key=execution_key, method="forage", action="forage",
        )

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Shared-router entry point. ``_server_execution_key`` is router-owned."""
        if actor_kind != "character":
            raise WildernessError("WILDERNESS_CHARACTER_REQUIRED", "Wilderness actions require a controlled character.")
        action = str(payload.get("action") or "").strip().lower()
        if action == "options":
            from .creature_access import current
            with self.e._db() as db:
                view = current(db, self.e, campaign_id, actor_id)
            if view:
                return {"action": action, "creature": view}
            return self.options(campaign_id, actor_id=actor_id)
        if action == "observe":
            return self.observe(campaign_id, actor_id=actor_id)
        if action == "observe_wildlife":
            return self.observe_wildlife(campaign_id, actor_id=actor_id)
        if action in _WILDLIFE_ACTIONS | HUSBANDRY_ACTIONS | {"creature"}:
            return self._apply_wildlife_action(
                campaign_id, actor_id, {key: value for key, value in payload.items() if key != "_server_execution_key"},
                str(payload.get("_server_execution_key") or ""),
            )
        if action == "forage":
            return self.forage(
                campaign_id, actor_id=actor_id, discovery_id=str(payload.get("discovery_id") or ""),
                qty=payload.get("qty"), execution_key=str(payload.get("_server_execution_key") or ""),
            )
        if action == "harvest":
            return self.harvest(
                campaign_id, actor_id=actor_id, discovery_id=str(payload.get("discovery_id") or ""),
                qty=payload.get("qty"), execution_key=str(payload.get("_server_execution_key") or ""),
                method=str(payload.get("method") or ""), action="harvest",
            )
        if action in {"hunt", "fish", "trap"}:
            return self.harvest(
                campaign_id, actor_id=actor_id, discovery_id=str(payload.get("discovery_id") or ""),
                qty=payload.get("qty"), execution_key=str(payload.get("_server_execution_key") or ""),
                method=action, action=action,
            )
        raise WildernessError("WILDERNESS_ACTION_UNSUPPORTED", "Unsupported wilderness action.")

    def interact(self, campaign_id: str, *, actor_kind: str, actor_id: str, action: str, **params: Any) -> dict[str, Any]:
        """Compatibility convenience for focused provider tests; router should use dispatch."""
        return self.dispatch(
            campaign_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            payload={"action": action, **params, "_server_execution_key": params.get("execution_key")},
        )
