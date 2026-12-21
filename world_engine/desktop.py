"""Closed, player-safe read model for the standalone desktop companion.

The webview never receives a database handle, API key, raw event ledger, world
context packet, hidden facts, NPC beliefs/goals/memory, rejected narration, or
endpoint credentials. Every returned field is explicitly declassified here.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .agency import AgencyKernel
from .economy import EconomyKernel
from .environment import EnvironmentKernel
from .incidents import IncidentKernel
from .population import PopulationKernel
from .quests import QuestRuntimeKernel
from .spatial import project_spatial_map_db

try:
    from .politics import PoliticsKernel
except ImportError:  # Optional module in older/local companion installations.
    PoliticsKernel = None  # type: ignore[assignment,misc]

if TYPE_CHECKING:
    from .engine import WorldEngine


DESKTOP_PROJECTION_VERSION = "WE-DESKTOP-5.1.0"
# Schemas a client may render. The renderer refuses anything absent here, so a
# downgraded or foreign projection cannot be drawn as if it were authoritative.
SUPPORTED_PROJECTION_VERSIONS = ("WE-DESKTOP-5.1.0",)

# Selected-player HP fraction at or below which the tier becomes "warning".
LOW_HP_WARNING_FRACTION = 0.35
CHRONICLE_LIMIT = 20
CHRONICLE_NARRATION_LIMIT = 2_000
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


def _text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def _json(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _relationship_label(value: int) -> str:
    if value <= -60:
        return "hostile"
    if value <= -20:
        return "strained"
    if value < 20:
        return "neutral"
    if value < 60:
        return "warm"
    return "trusted"


def _safe_inventory(value: Any) -> list[Any]:
    result: list[Any] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str):
            result.append(_text(item, 200))
        elif isinstance(item, Mapping):
            safe = {
                key: item[key]
                for key in ("id", "item_id", "name", "qty")
                if key in item and isinstance(item[key], (str, int, float))
            }
            if safe:
                result.append(safe)
        if len(result) >= 200:
            break
    return result


def _safe_conditions(value: Any) -> list[str]:
    """Return only bounded condition names, never arbitrary nested payloads."""
    conditions: list[str] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, str):
            continue
        condition = _text(item.strip(), 80)
        if condition and condition not in conditions:
            conditions.append(condition)
        if len(conditions) >= 100:
            break
    return conditions


def _safe_resources(value: Any) -> dict[str, Any]:
    """Project player resources through a closed scalar/nested-field allowlist."""
    if not isinstance(value, Mapping):
        return {}
    resources: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key)
        if not _ID_RE.fullmatch(key):
            continue
        if isinstance(raw_value, bool):
            continue
        if isinstance(raw_value, (int, float)):
            resources[key] = raw_value
        elif isinstance(raw_value, Mapping):
            safe: dict[str, Any] = {}
            for field in ("current", "max", "value", "remaining", "total"):
                field_value = raw_value.get(field)
                if isinstance(field_value, bool) or not isinstance(
                    field_value, (int, float)
                ):
                    continue
                safe[field] = field_value
            for field in ("name", "label"):
                field_value = raw_value.get(field)
                if isinstance(field_value, str):
                    safe[field] = _text(field_value, 100)
            if safe:
                resources[key] = safe
        if len(resources) >= 100:
            break
    return resources

def _table_exists(db: Any, name: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _allowlisted_rows(
    value: Any, fields: tuple[str, ...], *, limit: int = 100
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, Mapping):
            continue
        rows.append({key: item[key] for key in fields if key in item})
        if len(rows) >= limit:
            break
    return rows


def desktop_projection(latest: Mapping[str, Any] | None) -> dict[str, Any]:
    """Compatibility projection for an already-public presentation response."""
    source = latest if isinstance(latest, Mapping) else {}
    envelope = source.get("presentation")
    envelope = envelope if isinstance(envelope, Mapping) else {}
    choices = envelope.get("choices")
    public_presentation: dict[str, Any] = {
        "narration": _text(envelope.get("narration"), 12_000),
        "choices": [_text(choice, 500) for choice in choices[:9]]
        if isinstance(choices, list)
        else [],
        "revision": envelope.get("revision")
        if isinstance(envelope.get("revision"), int)
        else None,
        "turn_id": _text(envelope.get("turn_id"), 128) or None,
        "presentation_id": _text(envelope.get("presentation_id"), 128) or None,
    }
    accepted = envelope.get("presentation")
    if isinstance(accepted, Mapping):
        public_presentation["accepted"] = {
            key: accepted[key]
            for key in (
                "presentation_version",
                "kind",
                "presentation_id",
                "narrative_evidence",
            )
            if key in accepted
        }
    image = source.get("image_generation")
    if isinstance(image, Mapping):
        public_presentation["image_generation"] = {
            "image_generation_id": image.get("image_generation_id"),
            "actor_key": _text(image.get("actor_key"), 160) or None,
            "trigger_type": _text(image.get("trigger_type"), 80) or None,
            "scene_key": _text(image.get("scene_key"), 240) or None,
            "title": _text(image.get("title"), 200) or None,
            "aspect_ratio": _text(image.get("aspect_ratio"), 20) or None,
            "status": _text(image.get("status"), 40) or None,
            # Opaque provenance only: no URL/pixel/renderability inference.
            "image_ref": _text(image.get("image_ref"), 2000) or None,
            "attached_at": _text(image.get("attached_at"), 80) or None,
        }
    return {
        "schema": DESKTOP_PROJECTION_VERSION,
        "campaign_id": _text(source.get("campaign_id"), 100) or "default",
        "presentation": public_presentation,
    }


def _stable_campaign_seed(campaign_id: str) -> int:
    """Deterministic non-negative fallback render seed derived from the id.

    FNV-1a 32-bit over the UTF-8 bytes, masked to 31 bits. Documented and stable
    so a campaign always draws the same world when no simulation seed exists.
    PRESENTATION ONLY - never read back into game state.
    """
    digest = 2166136261
    for byte in campaign_id.encode("utf-8"):
        digest ^= byte
        digest = (digest * 16777619) & 0xFFFFFFFF
    return digest & 0x7FFFFFFF


def _notification_summary(
    player: dict[str, Any] | None,
    combat: dict[str, Any] | None,
    environment: Any,
    incidents: list[dict[str, Any]],
) -> dict[str, Any]:
    """Severity computed in Python from already-public values.

    The client styles the tier it is handed and must never infer severity for
    itself: doing so would require state it is not allowed to see. Every value
    read here is already inside the public allowlist.
    """
    critical = 0
    warning = 0
    informational = 0

    if isinstance(player, dict):
        try:
            max_hp = float(player.get("max_hp") or 0)
            hp = float(player.get("hp") or 0)
        except (TypeError, ValueError):
            max_hp, hp = 0.0, 0.0
        if max_hp > 0:
            if hp <= 0:
                critical += 1
            elif (hp / max_hp) <= LOW_HP_WARNING_FRACTION:
                warning += 1
        status = str(player.get("status") or "alive").strip().lower()
        if status and status != "alive":
            critical += 1

    if combat:
        warning += 1

    if isinstance(environment, dict):
        for key in ("alerts", "hazards", "warnings"):
            value = environment.get(key)
            if isinstance(value, list) and value:
                warning += len(value[:10])

    informational += len(list(incidents or [])[:10])

    tier = "critical" if critical else ("warning" if warning else "normal")
    return {
        "critical": int(critical),
        "warning": int(warning),
        "informational": int(informational),
        "tier": tier,
    }


class DesktopProjectionKernel:
    """Build the complete desktop snapshot through a strict field allowlist."""

    def __init__(
        self,
        engine: WorldEngine,
        campaign_id: str = "default",
        character_id: str | None = None,
    ) -> None:
        if not _ID_RE.fullmatch(campaign_id):
            raise ValueError("invalid campaign id")
        if character_id is not None and not _ID_RE.fullmatch(character_id):
            raise ValueError("invalid character id")
        self.engine = engine
        self.campaign_id = campaign_id
        self.character_id = character_id

    def select_character(self, character_id: str) -> dict[str, str]:
        if not _ID_RE.fullmatch(str(character_id)):
            raise ValueError("invalid character id")
        self.engine.get_character(self.campaign_id, str(character_id))
        self.character_id = str(character_id)
        return {"status": "SELECTED", "character_id": self.character_id}

    def _player_row(self, db: Any) -> Any:
        if self.character_id:
            row = db.execute(
                "SELECT * FROM characters WHERE campaign_id=? AND id=?",
                (self.campaign_id, self.character_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown character: {self.character_id}")
            return row
        row = db.execute(
            "SELECT * FROM characters WHERE campaign_id=? AND status='alive' "
            "ORDER BY level DESC,name,id LIMIT 1",
            (self.campaign_id,),
        ).fetchone()
        if row is not None:
            self.character_id = str(row["id"])
        return row

    @staticmethod
    def _safe_player(row: Any | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": _text(row["id"], 100),
            "name": _text(row["name"], 200),
            "level": int(row["level"]),
            "hp": int(row["hp"]),
            "max_hp": int(row["max_hp"]),
            "ac": int(row["ac"]),
            "location_id": _text(row["location"], 100),
            "status": _text(row["status"], 20),
            "abilities": _safe_resources(_json(row["abilities_json"], {})),
            "proficiency_bonus": int(row["proficiency_bonus"]),
            "conditions": _safe_conditions(_json(row["conditions_json"], [])),
            "resources": _safe_resources(_json(row["resources_json"], {})),
            "inventory": _safe_inventory(_json(row["inventory_json"], [])),
        }

    @staticmethod
    def _safe_location(row: Any | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": _text(row["id"], 100),
            "name": _text(row["name"], 200),
            "region": _text(row["region"], 200),
            "description": _text(row["description"], 2_000),
            "x": float(row["x"]) if row["x"] is not None else None,
            "y": float(row["y"]) if row["y"] is not None else None,
        }

    def _safe_map(self, db: Any, current_id: str | None) -> dict[str, Any]:
        rows = db.execute(
            "SELECT id,name,region,description,x,y,tags_json,state_json "
            "FROM locations WHERE campaign_id=? ORDER BY id LIMIT 512",
            (self.campaign_id,),
        ).fetchall()
        known: list[dict[str, Any]] = []
        known_ids: set[str] = set()
        for row in rows:
            tags = _json(row["tags_json"], [])
            state = _json(row["state_json"], {})
            is_public = (
                str(row["id"]) == current_id
                or "public_map" in tags
                or (
                    isinstance(state, Mapping)
                    and state.get("visibility") == "public_map"
                )
            )
            if not is_public:
                continue
            safe = self._safe_location(row)
            if safe:
                known.append(safe)
                known_ids.add(safe["id"])
        links = []
        for row in db.execute(
            "SELECT from_id,to_id,travel_hours,road_quality FROM location_links "
            "WHERE campaign_id=? ORDER BY from_id,to_id LIMIT 2048",
            (self.campaign_id,),
        ).fetchall():
            if str(row["from_id"]) in known_ids and str(row["to_id"]) in known_ids:
                links.append(
                    {
                        "from_id": _text(row["from_id"], 100),
                        "to_id": _text(row["to_id"], 100),
                        "travel_hours": float(row["travel_hours"]),
                        "road_quality": _text(row["road_quality"], 80),
                    }
                )
        return {
            "locations": known,
            "links": links,
            "current_location_id": current_id,
        }

    def _safe_local_npcs(
        self, db: Any, location_id: str | None
    ) -> list[dict[str, Any]]:
        if not location_id:
            return []
        return [
            {
                "id": _text(row["id"], 100),
                "name": _text(row["name"], 200),
                "faction_id": _text(row["faction_id"], 100) or None,
                "attitude": int(row["attitude"]),
                "status": _text(row["status"], 20),
            }
            for row in db.execute(
                "SELECT id,name,faction_id,attitude,status FROM npcs "
                "WHERE campaign_id=? AND location=? AND status='alive' "
                "ORDER BY name,id LIMIT 80",
                (self.campaign_id, location_id),
            ).fetchall()
        ]

    def _safe_factions(
        self, db: Any, local_npcs: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        visible_ids = {
            str(npc["faction_id"]) for npc in local_npcs if npc.get("faction_id")
        }
        result = []
        for row in db.execute(
            "SELECT id,name,region,reputation,state_json FROM factions "
            "WHERE campaign_id=? ORDER BY name,id LIMIT 100",
            (self.campaign_id,),
        ).fetchall():
            state = _json(row["state_json"], {})
            if str(row["id"]) not in visible_ids and not (
                isinstance(state, Mapping) and state.get("visibility") == "public"
            ):
                continue
            result.append(
                {
                    "id": _text(row["id"], 100),
                    "name": _text(row["name"], 200),
                    "region": _text(row["region"], 200),
                    "reputation": int(row["reputation"]),
                }
            )
        return result

    @staticmethod
    def _safe_quest_projection(value: Any) -> dict[str, Any] | None:
        if not isinstance(value, Mapping):
            return None
        if value.get("redacted") or value.get("visibility", "public") != "public":
            return None
        objectives = []
        for item in (
            value.get("objectives", [])
            if isinstance(value.get("objectives"), list)
            else []
        ):
            text = item.get("text") if isinstance(item, Mapping) else item
            objectives.append({"text": _text(text, 500)})
            if len(objectives) >= 30:
                break
        nodes = _allowlisted_rows(
            value.get("nodes"),
            ("id", "node_type", "status", "deadline_world_time"),
            limit=100,
        )
        edges = _allowlisted_rows(
            value.get("edges"), ("from_node", "to_node", "priority"), limit=200
        )
        return {
            "id": _text(value.get("id"), 100),
            "title": _text(value.get("title"), 300),
            "status": _text(value.get("status"), 30),
            "owner_id": _text(value.get("owner_id"), 100) or None,
            "region": _text(value.get("region"), 200) or None,
            "objectives": objectives,
            "visibility": "public",
            "nodes": nodes,
            "edges": edges,
            "redacted": False,
        }

    def _safe_quests(self, db: Any, player_id: str | None) -> list[dict[str, Any]]:
        if not player_id:
            return []
        result = []
        for row in db.execute(
            "SELECT id,title,status,region,objectives_json FROM quests "
            "WHERE campaign_id=? AND owner_id=? ORDER BY updated_at DESC,id LIMIT 100",
            (self.campaign_id, player_id),
        ).fetchall():
            if _table_exists(db, "quest_runtime_instances"):
                projected = QuestRuntimeKernel(self.engine).public_projection_db(
                    db, self.campaign_id, str(row["id"])
                )
            else:
                projected = {
                    "id": row["id"],
                    "title": row["title"],
                    "status": row["status"],
                    "owner_id": player_id,
                    "region": row["region"],
                    "objectives": _json(row["objectives_json"], []),
                    "visibility": "public",
                    "nodes": [],
                    "edges": [],
                    "redacted": False,
                }
            safe = self._safe_quest_projection(projected)
            if safe is not None:
                result.append(safe)
        return result

    def _safe_incident_journal(
        self, db: Any, location_id: str | None
    ) -> dict[str, Any]:
        projected = IncidentKernel(self.engine).public_snapshot_db(
            db, self.campaign_id, location_id=location_id, limit=50
        )
        return {
            "incidents": _allowlisted_rows(
                projected.get("incidents") if isinstance(projected, Mapping) else None,
                (
                    "id",
                    "definition_id",
                    "category",
                    "scope_type",
                    "scope_id",
                    "status",
                    "source_event_id",
                    "selected_world_time",
                    "resolved_world_time",
                ),
                limit=50,
            )
        }

    def _safe_agency(self, db: Any, player_id: str | None) -> dict[str, Any] | None:
        if not player_id:
            return None
        projected = AgencyKernel(self.engine).public_snapshot_db(
            db, self.campaign_id, "character", player_id
        )
        actor = projected.get("actor") if isinstance(projected, Mapping) else None
        return {
            "contract_version": _text(projected.get("contract_version"), 40),
            "actor": {
                "kind": "character",
                "id": _text(actor.get("id"), 100)
                if isinstance(actor, Mapping)
                else player_id,
                "location": _text(actor.get("location"), 100)
                if isinstance(actor, Mapping)
                else None,
            },
            "available_affordances": _allowlisted_rows(
                projected.get("available_affordances"),
                ("id", "operator_id", "location_id"),
                limit=100,
            ),
        }

    def _safe_politics(self, db: Any, location_id: str | None) -> dict[str, Any] | None:
        if PoliticsKernel is None or not _table_exists(db, "politics_config"):
            return None
        projected = PoliticsKernel(self.engine).public_snapshot_db(
            db, self.campaign_id, location_id=location_id, limit=50
        )
        treaties = []
        for item in (
            projected.get("treaties", []) if isinstance(projected, Mapping) else []
        ):
            if not isinstance(item, Mapping):
                continue
            treaty = {
                key: item[key]
                for key in (
                    "id",
                    "treaty_type",
                    "name",
                    "status",
                    "effective_world_time",
                    "end_world_time",
                    "revision",
                )
                if key in item
            }
            treaty["parties"] = _allowlisted_rows(
                item.get("parties"),
                ("faction_id", "role", "signed_world_time"),
                limit=32,
            )
            treaties.append(treaty)
            if len(treaties) >= 50:
                break
        fields = {
            "territorial_control": (
                "location_id",
                "controller_faction_id",
                "control",
                "occupation_state",
                "war_id",
                "since_world_time",
                "revision",
            ),
            "wars": (
                "id",
                "attacker_faction_id",
                "defender_faction_id",
                "status",
                "started_world_time",
                "ended_world_time",
                "peace_treaty_id",
                "revision",
            ),
            "proposals": (
                "id",
                "proposer_faction_id",
                "recipient_faction_id",
                "proposal_type",
                "status",
                "created_world_time",
                "expires_world_time",
                "revision",
            ),
            "claims": (
                "id",
                "claimant_faction_id",
                "target_kind",
                "target_id",
                "claim_type",
                "strength",
                "status",
                "created_world_time",
                "revision",
            ),
            "grievances": (
                "id",
                "aggrieved_faction_id",
                "against_faction_id",
                "grievance_type",
                "severity",
                "status",
                "created_world_time",
                "revision",
            ),
            "projects": (
                "id",
                "owner_faction_id",
                "location_id",
                "project_kind",
                "name",
                "status",
                "progress",
                "work_required",
                "started_world_time",
                "completed_world_time",
                "revision",
            ),
        }
        result = {
            key: _allowlisted_rows(projected.get(key), value, limit=50)
            for key, value in fields.items()
        }
        result["treaties"] = treaties
        return result

    def _safe_relationships(
        self,
        db: Any,
        player_id: str | None,
        local_npcs: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not player_id:
            return []
        visible_ids = {player_id}
        visible_ids.update(
            str(npc["id"]) for npc in local_npcs if npc.get("id")
        )
        rows = db.execute(
            "SELECT source_id,target_id,trust,fear,respect,affection FROM relationships "
            "WHERE campaign_id=? AND (source_id=? OR target_id=?) "
            "ORDER BY source_id,target_id LIMIT 100",
            (self.campaign_id, player_id, player_id),
        ).fetchall()
        return [
            {
                "source_id": _text(row["source_id"], 100),
                "target_id": _text(row["target_id"], 100),
                "trust": _relationship_label(int(row["trust"])),
                "fear": _relationship_label(-int(row["fear"])),
                "respect": _relationship_label(int(row["respect"])),
                "affection": _relationship_label(int(row["affection"])),
            }
            for row in rows
            if str(row["source_id"]) in visible_ids and str(row["target_id"]) in visible_ids
        ]

    def _safe_combat(self, db: Any, player_id: str | None) -> dict[str, Any] | None:
        if not player_id:
            return None
        for row in db.execute(
            "SELECT * FROM combats WHERE campaign_id=? AND status='active' "
            "ORDER BY updated_at DESC LIMIT 10",
            (self.campaign_id,),
        ).fetchall():
            participants = _json(row["participants_json"], [])
            if not any(
                isinstance(item, Mapping)
                and item.get("kind") == "character"
                and item.get("id") == player_id
                for item in participants
            ):
                continue
            initiative = _json(row["initiative_json"], [])
            actors = []
            for item in participants[:40] if isinstance(participants, list) else []:
                if not isinstance(item, Mapping):
                    continue
                kind, actor_id = str(item.get("kind") or ""), str(item.get("id") or "")
                if kind not in {"character", "npc"} or not _ID_RE.fullmatch(actor_id):
                    continue
                table = "characters" if kind == "character" else "npcs"
                actor = db.execute(
                    f"SELECT name,status FROM {table} WHERE campaign_id=? AND id=?",
                    (self.campaign_id, actor_id),
                ).fetchone()
                actors.append(
                    {
                        "kind": kind,
                        "id": actor_id,
                        "name": _text(actor["name"], 200) if actor else actor_id,
                        "status": _text(actor["status"], 20) if actor else "unknown",
                        "is_player": kind == "character" and actor_id == player_id,
                    }
                )
            return {
                "id": _text(row["id"], 100),
                "location_id": _text(row["location"], 100),
                "round": int(row["round"]),
                "turn_index": int(row["turn_index"]),
                "turn_actor": initiative[int(row["turn_index"])]
                if isinstance(initiative, list)
                and 0 <= int(row["turn_index"]) < len(initiative)
                else None,
                "participants": actors,
            }
        return None

    def _campaign_db(self, db: Any) -> dict[str, Any]:
        row = db.execute(
            "SELECT name,world_time,weather,revision FROM campaigns WHERE id=?",
            (self.campaign_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown campaign: {self.campaign_id}")
        return {
            "name": _text(row["name"], 200),
            "world_time": _text(row["world_time"], 80),
            "weather": _text(row["weather"], 80),
            "revision": int(row["revision"]),
        }

    def _accepted_presentations_db(
        self, db: Any
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Validate and project bounded accepted history on the snapshot connection.

        Acceptance rows are not sufficient by themselves: every item is passed
        through the engine's database-level acceptance-chain verifier before any
        prose reaches the desktop. The Chronicle then applies a second, smaller
        allowlist and byte-growth bounds suitable for repeated history entries.
        """
        empty = desktop_projection(
            {"campaign_id": self.campaign_id, "presentation": None}
        )["presentation"]
        if not _table_exists(db, "we43_narrative_packet_acceptances"):
            return empty, []
        rows = db.execute(
            """SELECT packet_id,candidate_digest,accepted_at
               FROM we43_narrative_packet_acceptances
               WHERE campaign_id=?
               ORDER BY accepted_at DESC,packet_id DESC
               LIMIT ?""",
            (self.campaign_id, CHRONICLE_LIMIT),
        ).fetchall()
        latest = empty
        presentations: list[dict[str, Any]] = []
        for index, row in enumerate(rows):
            accepted = self.engine._accepted_publication_result_db(
                db,
                self.campaign_id,
                str(row["packet_id"]),
                str(row["candidate_digest"]),
                replayed=True,
            )
            projected = desktop_projection(
                {
                    "campaign_id": self.campaign_id,
                    "presentation": accepted.get("presentation"),
                    "image_generation": accepted.get("image_generation"),
                }
            )["presentation"]
            if index == 0:
                latest = projected
            presentation_id = _text(projected.get("presentation_id"), 128)
            turn_id = _text(projected.get("turn_id"), 128)
            # A deliberately neutral, bounded label. Do not synthesize a title
            # from prose because that would create another content-inference
            # surface in the projection layer.
            title = _text(
                f"Turn {turn_id}"
                if turn_id
                else f"Presentation {presentation_id}",
                200,
            )
            presentations.append(
                {
                    "id": presentation_id,
                    "title": title,
                    "presentation_id": presentation_id,
                    "turn_id": turn_id or None,
                    "revision": projected.get("revision"),
                    "world_time": None,
                    "accepted_at": _text(row["accepted_at"], 80),
                    "narration": _text(
                        projected.get("narration"), CHRONICLE_NARRATION_LIMIT
                    ),
                    "choices": list(projected.get("choices") or [])[:9],
                    "image_generation": projected.get("image_generation"),
                }
            )
        return latest, presentations

    def _simulation_seed_db(self, db: Any) -> int:
        row = (
            db.execute(
                "SELECT seed FROM sim_config WHERE campaign_id=?",
                (self.campaign_id,),
            ).fetchone()
            if _table_exists(db, "sim_config")
            else None
        )
        raw_seed = row["seed"] if row is not None else None
        if raw_seed is None:
            # Same deterministic default as SimulationKernel._default_seed,
            # without opening the write connection used by get_config().
            raw = hashlib.sha256(
                ("world-engine-sim:" + self.campaign_id).encode("utf-8")
            ).digest()[:8]
            raw_seed = int.from_bytes(raw, "big") & ((1 << 63) - 1)
        try:
            return abs(int(raw_seed)) & 0x7FFFFFFF
        except (TypeError, ValueError):
            return _stable_campaign_seed(self.campaign_id)

    def snapshot(self) -> dict[str, Any]:
        with self.engine._db() as db:
            # One consistent read transaction. A reader must observe the world
            # entirely before, or entirely after, a concurrent commit - never
            # half of each. engine._db() commits on exit, closing this.
            db.execute("BEGIN DEFERRED")
            campaign = self._campaign_db(db)
            latest, presentations = self._accepted_presentations_db(db)
            player_row = self._player_row(db)
            player = self._safe_player(player_row)
            player_id = player["id"] if player else None
            location_id = player["location_id"] if player else None
            legacy_inventory = list((player or {}).get("inventory") or [])
            inventory_ledger: list[dict[str, Any]] = []
            balances: list[dict[str, Any]] = []
            if player_id:
                ledger = self.engine._actor_ledger_db(
                    db, self.campaign_id, "character", player_id, public_only=True
                )
                for item in list(ledger.get("inventory_ledger") or [])[:200]:
                    item_id = _text(item.get("item_id"), 100)
                    definition = db.execute(
                        "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
                        (self.campaign_id, item_id),
                    ).fetchone()
                    inventory_ledger.append(
                        {
                            "item_id": item_id,
                            "name": _text(definition["name"], 200)
                            if definition
                            else item_id,
                            "qty": float(item.get("qty", 0)),
                        }
                    )
                balances = [
                    {"currency_key": _text(currency_key, 40), "amount": float(amount)}
                    for currency_key, amount in list(
                        dict(ledger.get("balances") or {}).items()
                    )[:40]
                ]
                player["inventory_ledger"] = inventory_ledger
                player["legacy_inventory"] = legacy_inventory
                player["balances"] = balances
                from .equipment import EquipmentKernel
                player["equipment"] = EquipmentKernel(self.engine).snapshot_db(
                    db, self.campaign_id, "character", player_id, limit=32,
                    public_actor_kind="character", public_actor_id=player_id,
                )
            location_row = (
                db.execute(
                    "SELECT * FROM locations WHERE campaign_id=? AND id=?",
                    (self.campaign_id, location_id),
                ).fetchone()
                if location_id
                else None
            )
            location = self._safe_location(location_row)
            world_map = self._safe_map(db, location_id)
            spatial_map = project_spatial_map_db(
                db,
                self.campaign_id,
                known_location_ids={
                    str(row["id"])
                    for row in world_map["locations"]
                    if isinstance(row, Mapping) and row.get("id")
                },
                current_location_id=location_id,
            )
            if spatial_map.get("available"):
                # Adapt the backend's flat, already-declassified render result
                # to the Companion's WESPACE image-only contract. SVG remains
                # text until the UI assigns it to an isolated <img> data URL.
                regional = {
                    "svg_text": spatial_map["regional_svg"],
                    "locations": list(spatial_map.get("locations") or []),
                    "routes": list(spatial_map.get("routes") or []),
                    **dict(spatial_map.get("regional_metadata") or {}),
                }
                spatial_ui: dict[str, Any] = {
                    "contract": spatial_map["contract"],
                    "available": True,
                    "atlas_id": spatial_map.get("atlas_id"),
                    "regional": regional,
                    "locations": regional["locations"],
                    "current_location_id": spatial_map.get("current_location_id"),
                }
                if spatial_map.get("local_svg") and spatial_map.get("current_location_id"):
                    current_name = next(
                        (
                            item.get("name")
                            for item in regional["locations"]
                            if item.get("id") == spatial_map["current_location_id"]
                        ),
                        None,
                    )
                    spatial_ui["selected_local"] = {
                        "svg_text": spatial_map["local_svg"],
                        "location_id": spatial_map["current_location_id"],
                        "name": current_name,
                        **dict(spatial_map.get("local_metadata") or {}),
                    }
                world_map["spatial"] = spatial_ui
            local_npcs = self._safe_local_npcs(db, location_id)
            factions = self._safe_factions(db, local_npcs)
            quests = self._safe_quests(db, player_id)
            incident_journal = self._safe_incident_journal(db, location_id)
            agency = self._safe_agency(db, player_id)
            politics = self._safe_politics(db, location_id)
            relationships = self._safe_relationships(db, player_id, local_npcs)
            combat = self._safe_combat(db, player_id)
            environment = EnvironmentKernel(self.engine).public_summary_db(
                db, self.campaign_id, location_id=location_id
            )
            economy = (
                EconomyKernel(self.engine).public_snapshot_db(
                    db, self.campaign_id, location_id=location_id
                )
                if location_id
                else None
            )
            population = (
                PopulationKernel(self.engine).public_snapshot_db(
                    db, self.campaign_id, location_id=location_id
                )
                if location_id
                else None
            )
            terrain_seed = self._simulation_seed_db(db)

        result = {
            "schema": DESKTOP_PROJECTION_VERSION,
            "campaign_id": self.campaign_id,
            "campaign": {
                "name": _text(campaign.get("name"), 200),
                "world_time": _text(campaign.get("world_time"), 80),
                "weather": _text(campaign.get("weather"), 80),
                "revision": int(campaign.get("revision", 0)),
            },
            "mode": "COMBAT"
            if combat
            else ("STORY" if latest["narration"] else "EXPLORE"),
            "presentation": latest,
            "player": player,
            "location": location,
            "environment": environment,
            "economy": economy,
            "population": population,
            "world_map": world_map,
            "combat": combat,
            "quests": quests,
            "executable_quests": quests,
            "inventory": inventory_ledger or legacy_inventory,
            "balances": balances,
            "known_npcs": local_npcs,
            "known_factions": factions,
            "known_relationships": relationships,
            "agency": agency,
            "politics": politics,
            "journal": {
                "quests": quests,
                "incidents": incident_journal["incidents"],
                "accepted_presentation_id": latest.get("presentation_id"),
                "presentations": presentations,
            },
            "investigation": {
                "leads": [],
                "note": "Only explicitly player-visible leads are shown.",
            },
            # Additive for WE-DESKTOP-5.1.0. Equals the authoritative campaign
            # revision so the client can discard a stale refresh that resolves
            # after a newer one.
            "projection_sequence": int(campaign.get("revision", 0)),
            "terrain_seed": terrain_seed,
            "notification_summary": _notification_summary(
                player, combat, environment, incident_journal["incidents"]
            ),
        }
        canonical = json.dumps(
            result, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        result["projection_sha256"] = hashlib.sha256(canonical).hexdigest()
        return result


__all__ = [
    "DESKTOP_PROJECTION_VERSION",
    "LOW_HP_WARNING_FRACTION",
    "SUPPORTED_PROJECTION_VERSIONS",
    "DesktopProjectionKernel",
    "desktop_projection",
]
