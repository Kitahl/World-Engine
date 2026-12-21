"""Narrow public construction adapter over the canonical construction kernel.

Rights are created only by trusted authoring/setup code.  The public action is
therefore selection and labour, never free-form geometry, materials, prices,
service capabilities, or faction authority.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .activities import ActivityKernel
from .construction import CONSTRUCTION_VERSION, ConstructionKernel
from .construction_management import MAINTENANCE_ACTIONS, ConstructionManagement

PLAYER_CONSTRUCTION_VERSION = "WE-PLAYER-CONSTRUCTION-1.0"
CONSTRUCTION_RIGHT_VERSION = "player-construction-right.v1"
PLAYER_STRUCTURE_VERSION = "player-structure.v1"
MAX_PUBLIC_CONSTRUCTION = 100
_EPSILON = 1e-9

CONSTRUCTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_construction_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('start','work')),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,character_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_construction_management_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('pause','resume','repair','renovate','expand')),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""


class PlayerConstructionError(ValueError):
    """Stable public failure without leaking authoring/control details."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


class PlayerConstructionKernel:
    """Actor-owned physical construction with immutable, server-issued rights."""

    def __init__(self, engine: Any) -> None:
        self.e = engine
        self.construction = ConstructionKernel(engine)
        self.activities = ActivityKernel(engine)
        self.management = ConstructionManagement(self)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        db.executescript(CONSTRUCTION_SCHEMA)

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(str(value or ""))
        except (ValueError, TypeError) as exc:
            raise PlayerConstructionError(f"{field} is unavailable") from exc

    @staticmethod
    def _positive(value: Any, field: str) -> float:
        if isinstance(value, bool):
            raise PlayerConstructionError(f"{field} is unavailable")
        try:
            number = float(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise PlayerConstructionError(f"{field} is unavailable") from exc
        if not math.isfinite(number) or number <= 0:
            raise PlayerConstructionError(f"{field} is unavailable")
        return number

    def _world_time_db(self, db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if row is None:
            raise PlayerConstructionError("construction is unavailable")
        return _utc(str(row["world_time"]))

    def _actor_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> sqlite3.Row:
        actor_id = self._id(actor_id, "actor")
        row = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None or str(row["status"] or "") != "alive" or int(row["hp"] or 0) <= 0:
            raise PlayerConstructionError("construction is unavailable")
        if not str(row["location"] or ""):
            raise PlayerConstructionError("construction is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_CONSTRUCTION_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return row

    def _require_not_in_combat_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> None:
        from .action_references import _active_actor_combat_ids_db
        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise PlayerConstructionError("construction is unavailable")

    def _normalize_blueprint(self, blueprint: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(blueprint, Mapping):
            raise TypeError("construction blueprint must be an object")
        allowed = {"id", "name", "requirements", "work_required", "work_session_minutes", "work_per_session"}
        if set(blueprint) != allowed:
            raise ValueError("construction blueprint fields are not exact")
        blueprint_id = self._id(blueprint.get("id"), "blueprint")
        name = str(blueprint.get("name") or "").strip()[:160]
        if not name:
            raise ValueError("construction blueprint name is required")
        requirements_raw = blueprint.get("requirements")
        if not isinstance(requirements_raw, Sequence) or isinstance(requirements_raw, (str, bytes)) or not 2 <= len(requirements_raw) <= 16:
            raise ValueError("construction requirements are invalid")
        requirements: list[dict[str, Any]] = []
        kinds: set[str] = set()
        material_keys: set[str] = set()
        for raw in requirements_raw:
            if not isinstance(raw, Mapping) or set(raw) != {"kind", "key", "amount"}:
                raise ValueError("construction requirements are invalid")
            kind = str(raw["kind"] or "").lower()
            if kind not in {"currency", "inventory"}:
                raise ValueError("construction requirements are invalid")
            key = self._id(raw["key"], "requirement")
            amount = self._positive(raw["amount"], "requirement")
            requirements.append({"kind": kind, "key": key, "amount": amount})
            kinds.add(kind)
            if kind == "inventory":
                material_keys.add(key)
        if kinds != {"currency", "inventory"}:
            raise ValueError("construction requires currency and materials")
        work_required = self._positive(blueprint["work_required"], "work")
        minutes = blueprint["work_session_minutes"]
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 1440:
            raise ValueError("construction work session is invalid")
        per_session = self._positive(blueprint["work_per_session"], "work")
        if per_session > work_required:
            raise ValueError("construction work session exceeds total work")
        return {"id": blueprint_id, "name": name, "requirements": requirements,
                "work_required": work_required, "work_session_minutes": minutes,
                "work_per_session": per_session, "material_keys": material_keys}

    def _ids_for_right(self, right_id: str) -> dict[str, str]:
        suffix = _digest({"construction_right_id": right_id})[:32]
        return {"project_id": f"player-construction-project:{suffix}",
                "structure_id": f"player-structure:{suffix}",
                "service_id": f"player-construction-service:{suffix}",
                "interior_location_id": f"player-construction-interior:{suffix}"}

    def issue_right_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str, *, right_id: str,
        sponsor_faction_id: str, location_id: str, blueprint: Mapping[str, Any],
        construction: Mapping[str, Any], revision: int, expires_world_time: str | datetime,
    ) -> dict[str, Any]:
        """Trusted setup/authoring hook. Never called by the public provider."""
        if not db.in_transaction:
            raise RuntimeError("construction right requires an outer transaction")
        character_id, right_id = self._id(character_id, "character"), self._id(right_id, "right")
        location_id, sponsor_faction_id = self._id(location_id, "location"), self._id(sponsor_faction_id, "sponsor")
        actor = db.execute(
            "SELECT location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if actor is None or str(actor["location"] or "") != location_id:
            raise ValueError("construction right must be issued locally")
        self.construction._authority_db(db, campaign_id, sponsor_faction_id, location_id)
        normalized_blueprint = self._normalize_blueprint(blueprint)
        ids = self._ids_for_right(right_id)
        contract = dict(construction)
        if "funding" in contract or "receipt" in contract:
            raise ValueError("construction right contract has forbidden mutable fields")
        # The structural material must be one of the escrowed authored items.
        physical = contract.get("physical") if isinstance(contract, Mapping) else None
        if not isinstance(physical, Mapping) or str(physical.get("material_id") or "") not in normalized_blueprint["material_keys"]:
            raise ValueError("construction material must be one of the right's escrowed materials")
        contract["version"] = CONSTRUCTION_VERSION
        # Legacy public rights describe buildings. New trusted plans may also
        # describe explicitly open-air infrastructure; never overwrite that.
        contract.setdefault("enterable", True)
        if not isinstance(contract["enterable"], bool):
            raise ValueError("construction enterable must be boolean")
        contract["service"] = {**dict(contract.get("service") or {}), "id": ids["service_id"]}
        # Every enclosed structure gets a canonical child interior. Trusted
        # authoring may add display text or storage, but identity remains
        # server-derived from the immutable right.
        if contract.get("interior") is not None and not isinstance(contract["interior"], Mapping):
            raise ValueError("construction interior must be an object")
        if contract["enterable"]:
            contract["interior"] = {
                **dict(contract.get("interior") or {}),
                "location_id": ids["interior_location_id"],
            }
        normalized_contract, _, _, _ = self.construction._normalise_contract_db(
            db, campaign_id, location_id, contract, project_id=ids["project_id"], check_pending=True,
        )
        expires = _utc(expires_world_time)
        now = self._world_time_db(db, campaign_id)
        if expires <= now:
            raise ValueError("construction right expiry must be in the future")
        right_count = int(db.execute(
            """SELECT COUNT(*) FROM ownership WHERE campaign_id=?
               AND asset_kind='construction_right' AND owner_kind='character'
               AND owner_id=?""",
            (campaign_id, character_id),
        ).fetchone()[0])
        if right_count >= MAX_PUBLIC_CONSTRUCTION:
            raise ValueError("character construction-right limit exceeded")
        if db.execute("SELECT 1 FROM ownership WHERE campaign_id=? AND asset_kind='construction_right' AND asset_id=?", (campaign_id, right_id)).fetchone():
            raise ValueError("construction right already exists")
        right = {"version": CONSTRUCTION_RIGHT_VERSION, "status": "active", "character_id": character_id,
                 "sponsor_faction_id": sponsor_faction_id, "location_id": location_id,
                 "blueprint": {key: value for key, value in normalized_blueprint.items() if key != "material_keys"},
                 "construction": normalized_contract, "issued_revision": int(revision),
                 "expires_world_time": expires.isoformat(), "consumed_project_id": None}
        db.execute(
            """INSERT INTO ownership(campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,metadata_json,updated_at)
               VALUES(?,'construction_right',?,'character',?,?,?,?)""",
            (campaign_id, right_id, character_id, now.isoformat(), self.e._dumps(right), self.e._now()),
        )
        return self._public_right(right_id, right)

    @staticmethod
    def _public_right(right_id: str, right: Mapping[str, Any]) -> dict[str, Any]:
        return {"right_id": right_id, "blueprint_id": right["blueprint"]["id"],
                "name": right["blueprint"]["name"], "location_id": right["location_id"],
                "status": right["status"], "expires_world_time": right["expires_world_time"]}

    def _right_db(self, db: sqlite3.Connection, campaign_id: str, right_id: str, character_id: str) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = db.execute(
            """SELECT * FROM ownership WHERE campaign_id=? AND asset_kind='construction_right'
               AND asset_id=? AND owner_kind='character' AND owner_id=?""",
            (campaign_id, right_id, character_id),
        ).fetchone()
        if row is None:
            raise PlayerConstructionError("construction right is unavailable")
        right = self.e._loads(row["metadata_json"] or "{}")
        if not isinstance(right, Mapping) or right.get("version") != CONSTRUCTION_RIGHT_VERSION:
            raise PlayerConstructionError("construction right is unavailable")
        return row, dict(right)

    def _active_right_db(self, db: sqlite3.Connection, campaign_id: str, right_id: str, character_id: str, blueprint_id: str) -> dict[str, Any]:
        _, right = self._right_db(db, campaign_id, right_id, character_id)
        if right.get("status") != "active" or str(right["blueprint"].get("id")) != blueprint_id:
            raise PlayerConstructionError("construction right is unavailable")
        if _utc(str(right["expires_world_time"])) <= self._world_time_db(db, campaign_id):
            raise PlayerConstructionError("construction right is unavailable")
        actor = self._actor_db(db, campaign_id, character_id)
        if str(actor["location"]) != str(right["location_id"]):
            raise PlayerConstructionError("construction right is unavailable")
        self.construction._authority_db(db, campaign_id, str(right["sponsor_faction_id"]), str(right["location_id"]))
        return right

    def _requirements_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str, right: Mapping[str, Any]) -> list[dict[str, Any]]:
        from .equipment import EquipmentKernel
        result: list[dict[str, Any]] = []
        for requirement in right["blueprint"]["requirements"]:
            if requirement["kind"] == "currency":
                row = db.execute("SELECT amount FROM owner_balances WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND currency_key=?", (campaign_id, character_id, requirement["key"])).fetchone()
                available = float(row["amount"] if row else 0.0)
            else:
                available = float(EquipmentKernel(self.e).physical_item_balance_db(db, campaign_id, "character", character_id, requirement["key"])["available"])
            result.append({"kind": requirement["kind"], "key": requirement["key"], "required": requirement["amount"], "available": available})
        return result

    def _quote_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str, right_id: str, blueprint_id: str) -> dict[str, Any]:
        right = self._active_right_db(db, campaign_id, right_id, character_id, blueprint_id)
        ids = self._ids_for_right(right_id)
        normalized, _, local, _ = self.construction._normalise_contract_db(db, campaign_id, str(right["location_id"]), right["construction"], project_id=ids["project_id"], check_pending=True)
        resources = self._requirements_db(db, campaign_id, character_id, right)
        control = db.execute("SELECT controller_faction_id,occupation_state FROM politics_territorial_control WHERE campaign_id=? AND location_id=?", (campaign_id, right["location_id"])).fetchone()
        basis = {"right": right, "contract": normalized, "resources": resources,
                 "control": dict(control) if control else None, "local_updated_at": str(local["updated_at"])}
        return {"version": PLAYER_CONSTRUCTION_VERSION, "action": "quote",
                "quote_id": "construction-quote:" + _digest(basis), "right_id": right_id,
                "blueprint_id": blueprint_id, "structure_id": ids["structure_id"], "project_id": ids["project_id"],
                "location_id": right["location_id"], "requirements": resources,
                "work": {"required": right["blueprint"]["work_required"], "session_minutes": right["blueprint"]["work_session_minutes"], "per_session": right["blueprint"]["work_per_session"]},
                "expires_world_time": right["expires_world_time"]}

    def _project_db(self, db: sqlite3.Connection, campaign_id: str, structure_id: str, character_id: str) -> sqlite3.Row:
        row = db.execute(
            """SELECT * FROM politics_projects WHERE campaign_id=? AND project_kind='construction.v1'
               AND json_valid(metadata_json)
               AND json_extract(metadata_json,'$.construction.funding.version')='player-construction-funding.v1'
               AND json_extract(metadata_json,'$.construction.funding.structure_id')=?
               AND json_extract(metadata_json,'$.construction.funding.character_id')=?""",
            (campaign_id, structure_id, character_id),
        ).fetchone()
        if row is None:
            raise PlayerConstructionError("player structure is unavailable")
        actor = self._actor_db(db, campaign_id, character_id)
        actor_location = str(actor["location"] or "")
        parent_location = str(row["location_id"] or "")
        metadata, contract = self.construction._contract_from_project(row)
        receipt = contract.get("receipt") if isinstance(contract, Mapping) else None
        interior = receipt.get("interior") if isinstance(receipt, Mapping) else None
        interior_location = (
            str(interior.get("location_id") or "")
            if isinstance(interior, Mapping)
            else ""
        )
        if actor_location not in {parent_location, interior_location}:
            raise PlayerConstructionError("player structure is unavailable")
        return row

    def _status_db(self, db: sqlite3.Connection, campaign_id: str, structure_id: str, character_id: str) -> dict[str, Any]:
        project = self._project_db(db, campaign_id, structure_id, character_id)
        metadata, contract = self.construction._contract_from_project(project)
        funding = self.construction._player_construction_funding_db(project, contract)
        if funding is None:
            raise PlayerConstructionError("player structure is unavailable")
        owned = db.execute("SELECT metadata_json FROM ownership WHERE campaign_id=? AND asset_kind='player_structure' AND asset_id=? AND owner_kind='character' AND owner_id=?", (campaign_id, structure_id, character_id)).fetchone()
        owner_meta = self.e._loads(owned["metadata_json"] or "{}") if owned else {}
        required = float(project["work_required"])
        paused = project["status"] == "active" and metadata.get("player_construction_paused") is True
        controls = self._controls_db(db, campaign_id, character_id, project, paused)
        return {"structure_id": structure_id, "project_id": str(project["id"]), "right_id": funding["right_id"],
                "location_id": str(project["location_id"]), "status": str(owner_meta.get("status") or "building"),
                "project_status": "paused" if paused else str(project["status"]), "progress": float(project["progress"]),
                "work_required": required, "progress_fraction": min(1.0, float(project["progress"]) / required),
                "service_id": owner_meta.get("service_id"), "receipt_id": owner_meta.get("receipt_id"),
                "interior_location_id": owner_meta.get("interior_location_id"),
                "storage_id": owner_meta.get("storage_id"),
                "activity_id": metadata.get("player_construction_work_activity_id"),
                **({"controls": controls} if controls else {})}

    def _maintenance_quote_db(self, db, campaign_id, actor_id, project, action):
        plan = self.management.plan_db(db, campaign_id, actor_id, project, action)
        basis = [campaign_id, actor_id, project["id"], project["revision"], action, plan["receipt_id"], plan["health"], plan["target_hp"],
                 plan["footprint"], plan["duration_minutes"],
                 [(item["kind"], item["key"], item["required"]) for item in plan["requirements"]]]
        quote_id = f"maintenance:{_digest(basis)}"
        return {"action": action, "label": plan["label"], "requirements": plan["requirements"],
                "duration_minutes": plan["duration_minutes"], "quote_id": quote_id}, plan

    def _controls_db(self, db, campaign_id, actor_id, project, paused):
        try:
            self._require_not_in_combat_db(db, campaign_id, actor_id)
        except PlayerConstructionError:
            return []
        if project["status"] == "active":
            action = "resume" if paused else "pause"
            try:
                self.construction._authority_db(db, campaign_id, project["owner_faction_id"], project["location_id"])
            except (KeyError, TypeError, ValueError, PermissionError):
                return []
            return [{"action": action, "label": action.capitalize() + " construction"}]
        if project["status"] != "completed":
            return []
        controls = []
        for action in sorted(MAINTENANCE_ACTIONS):
            try:
                quote, _plan = self._maintenance_quote_db(db, campaign_id, actor_id, project, action)
            except (KeyError, TypeError, ValueError, PermissionError):
                continue
            controls.append(quote)
        return controls

    def _manage_db(self, db, campaign_id, actor_id, structure_id, action, values, command_id):
        project = self._project_db(db, campaign_id, structure_id, actor_id)
        if action in {"pause", "resume"}:
            self.construction._authority_db(db, campaign_id, project["owner_faction_id"], project["location_id"])
            metadata = self.e._loads(project["metadata_json"])
            paused = metadata.get("player_construction_paused") is True
            if project["status"] != "active" or paused != (action == "resume"):
                raise PlayerConstructionError("construction is unavailable")
            allowed, _reason = self.construction._commitment_preflight_db(db, campaign_id, project, self._world_time_db(db, campaign_id))
            if not allowed:
                raise PlayerConstructionError("construction commitments are unavailable")
            if action == "pause":
                activity_id = metadata.pop("player_construction_work_activity_id", None)
                if activity_id:
                    activity = self.activities.get_db(db, campaign_id, str(activity_id), actor_kind="character", actor_id=actor_id)
                    if activity["status"] in {"active", "interrupted"}:
                        self.activities.cancel_db(db, campaign_id, "character", actor_id, activity_id=str(activity_id))
                metadata["player_construction_paused"] = True
            else:
                metadata.pop("player_construction_paused")
            revision = self.e._next_revision(db, campaign_id)
            db.execute("UPDATE politics_projects SET metadata_json=?,revision=?,updated_at=? WHERE campaign_id=? AND id=?",
                       (self.e._dumps(metadata), revision, self.e._now(), campaign_id, project["id"]))
            return {"action": action, "structure": self._status_db(db, campaign_id, structure_id, actor_id)}

        from .simulation import SimulationKernel

        actor_location = self._actor_db(db, campaign_id, actor_id)["location"]
        quote, _plan = self._maintenance_quote_db(db, campaign_id, actor_id, project, action)
        if quote["quote_id"] != values["quote_id"] or any(item["available"] + _EPSILON < item["required"] for item in quote["requirements"]):
            raise PlayerConstructionError("construction maintenance quote or resources are unavailable")
        SimulationKernel(self.e).advance_db(db, campaign_id, quote["duration_minutes"], reason="Construction maintenance")
        if self._actor_db(db, campaign_id, actor_id)["location"] != actor_location:
            raise PlayerConstructionError("the construction actor moved during maintenance")
        self._require_not_in_combat_db(db, campaign_id, actor_id)
        project = self._project_db(db, campaign_id, structure_id, actor_id)
        refreshed, plan = self._maintenance_quote_db(db, campaign_id, actor_id, project, action)
        if refreshed["quote_id"] != quote["quote_id"] or any(item["available"] + _EPSILON < item["required"] for item in refreshed["requirements"]):
            raise PlayerConstructionError("construction maintenance conditions changed")
        revision = self.e._next_revision(db, campaign_id)
        when = self._world_time_db(db, campaign_id)
        self.management.apply_db(db, campaign_id, actor_id, project, action, plan, command_id, revision, when)
        self.e._insert_event(db, campaign_id, revision, "player_structure_maintained", "A character maintained their structure.",
                             region=project["location_id"], actor_id=actor_id, payload={"structure_id": structure_id, "action": action},
                             sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id)
        return {"action": action, "structure": self._status_db(db, campaign_id, structure_id, actor_id),
                "duration_minutes": quote["duration_minutes"], "costs": [{"kind": item["kind"], "key": item["key"],
                    "amount": item["required"]} for item in refreshed["requirements"]]}

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id, actor_id = self._id(campaign_id, "campaign"), self._id(actor_id, "actor")
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            now = self._world_time_db(db, campaign_id)
            rights: list[dict[str, Any]] = []
            rows = db.execute("""SELECT asset_id,metadata_json FROM ownership
                               WHERE campaign_id=? AND asset_kind='construction_right'
                                 AND owner_kind='character' AND owner_id=?
                                 AND json_valid(metadata_json)
                                 AND json_extract(metadata_json,'$.version')=?
                                 AND json_extract(metadata_json,'$.status')='active'
                                 AND json_extract(metadata_json,'$.location_id')=?
                                 AND json_extract(metadata_json,'$.expires_world_time')>?
                               ORDER BY asset_id LIMIT ?""", (campaign_id, actor_id,
                               CONSTRUCTION_RIGHT_VERSION, str(actor["location"]), now.isoformat(),
                               MAX_PUBLIC_CONSTRUCTION + 1)).fetchall()
            for row in rows[:MAX_PUBLIC_CONSTRUCTION]:
                raw = self.e._loads(row["metadata_json"] or "{}")
                if isinstance(raw, Mapping) and raw.get("version") == CONSTRUCTION_RIGHT_VERSION and raw.get("status") == "active" and str(raw.get("location_id")) == str(actor["location"]) and _utc(str(raw.get("expires_world_time"))) > now:
                    rights.append(self._public_right(str(row["asset_id"]), raw))
            structures: list[dict[str, Any]] = []
            projects = db.execute("""SELECT metadata_json FROM politics_projects WHERE campaign_id=? AND project_kind='construction.v1'
                                    AND json_valid(metadata_json)
                                    AND (location_id=? OR json_extract(metadata_json,'$.construction.receipt.interior.location_id')=?)
                                    AND json_extract(metadata_json,'$.construction.funding.version')='player-construction-funding.v1'
                                    AND json_extract(metadata_json,'$.construction.funding.character_id')=?
                                    AND json_type(metadata_json,'$.construction.funding.structure_id')='text'
                                    AND json_type(metadata_json,'$.construction.funding.right_id')='text'
                                    AND json_type(metadata_json,'$.construction.funding.location_id')='text'
                                    AND json_type(metadata_json,'$.construction.funding.controller_faction_id')='text'
                                    AND json_type(metadata_json,'$.construction.funding.work_session_minutes')='integer'
                                    AND json_type(metadata_json,'$.construction.funding.work_per_session') IN ('integer','real')
                                    ORDER BY id LIMIT ?""", (campaign_id, str(actor["location"]), str(actor["location"]), actor_id, MAX_PUBLIC_CONSTRUCTION + 1)).fetchall()
            for row in projects[:MAX_PUBLIC_CONSTRUCTION]:
                try:
                    meta = self.e._loads(row["metadata_json"] or "{}")
                    construction = meta.get("construction") if isinstance(meta, Mapping) else None
                    raw_funding = construction.get("funding") if isinstance(construction, Mapping) else None
                    structure_id = str(raw_funding.get("structure_id") or "") if isinstance(raw_funding, Mapping) else ""
                    if structure_id:
                        structures.append(self._status_db(db, campaign_id, structure_id, actor_id))
                except (ValueError, KeyError, TypeError, PlayerConstructionError):
                    continue
            return {"version": PLAYER_CONSTRUCTION_VERSION, "action": "options", "location_id": str(actor["location"]),
                    "rights": rights, "structures": structures, "rights_truncated": len(rows) > MAX_PUBLIC_CONSTRUCTION,
                    "structures_truncated": len(projects) > MAX_PUBLIC_CONSTRUCTION}

    def validate_references_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        self._actor_db(db, campaign_id, actor_id)
        if action == "options":
            return {"action": action}
        self._require_not_in_combat_db(db, campaign_id, actor_id)
        if action in {"quote", "start"}:
            right_id, blueprint_id = self._id(parameters.get("right_id"), "right"), self._id(parameters.get("blueprint_id"), "blueprint")
            quote = self._quote_db(db, campaign_id, actor_id, right_id, blueprint_id)
            if action == "start" and parameters.get("quote_id") != quote["quote_id"]:
                raise PlayerConstructionError("PLAYER_CONSTRUCTION_QUOTE_STALE")
            return {"action": action, "right_id": right_id, "blueprint_id": blueprint_id}
        if action in {"status", "work", "pause", "resume"} | MAINTENANCE_ACTIONS:
            structure_id = self._id(parameters.get("structure_id"), "structure")
            project = self._project_db(db, campaign_id, structure_id, actor_id)
            if action == "work" and self.e._loads(project["metadata_json"]).get("player_construction_paused") is True:
                raise PlayerConstructionError("construction is paused")
            if action in MAINTENANCE_ACTIONS:
                quote, _plan = self._maintenance_quote_db(db, campaign_id, actor_id, project, action)
                if self._id(parameters.get("quote_id"), "quote") != quote["quote_id"]:
                    raise PlayerConstructionError("construction maintenance quote is stale")
            return {"action": action, "structure_id": structure_id}
        raise PlayerConstructionError("construction action is unavailable")

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
        action = str(parameters.get("action") or "")
        if action != "work" and action not in MAINTENANCE_ACTIONS:
            return 0
        with self.e._db() as db:
            self._actor_db(db, campaign_id, actor_id)
            project = self._project_db(db, campaign_id, self._id(parameters.get("structure_id"), "structure"), actor_id)
            if action in MAINTENANCE_ACTIONS:
                quote, _plan = self._maintenance_quote_db(db, campaign_id, actor_id, project, action)
                return int(quote["duration_minutes"])
            metadata, contract = self.construction._contract_from_project(project)
            funding = self.construction._player_construction_funding_db(project, contract)
            if funding is None or str(project["status"]) != "active" or metadata.get("player_construction_paused") is True:
                return 0
            activity_id = metadata.get("player_construction_work_activity_id")
            if activity_id:
                activity = self.activities.get_db(
                    db, campaign_id, str(activity_id),
                    actor_kind="character", actor_id=actor_id,
                )
                # A public zero-minute world.advance may cancel an interrupted
                # construction wait.  That terminal activity is not resumable;
                # quote the next bounded session from durable project progress.
                # ``completed`` is defensive: normal completion clears this
                # metadata in _work_db's transaction.
                if activity["status"] not in {"cancelled", "completed"}:
                    return int(activity["remaining_minutes"])
            rate = float(funding["work_per_session"]) / int(funding["work_session_minutes"])
            remaining = max(0.0, float(project["work_required"]) - float(project["progress"]))
            return min(int(funding["work_session_minutes"]), max(1, math.ceil(remaining / rate)))

    def _start_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, values: Mapping[str, Any], revision: int) -> dict[str, Any]:
        _, right = self._right_db(db, campaign_id, str(values["right_id"]), actor_id)
        ids = self._ids_for_right(str(values["right_id"]))
        requirements = [{**item, "actor_kind": "character", "actor_id": actor_id} for item in right["blueprint"]["requirements"]]
        project = self.construction.create_player_construction_project_db(
            db, campaign_id, ids["project_id"], owner_faction_id=str(right["sponsor_faction_id"]),
            character_id=actor_id, right_id=str(values["right_id"]), structure_id=ids["structure_id"],
            location_id=str(right["location_id"]), name=f"Build {right['blueprint']['name']}",
            work_required=float(right["blueprint"]["work_required"]), work_session_minutes=int(right["blueprint"]["work_session_minutes"]),
            work_per_session=float(right["blueprint"]["work_per_session"]), requirements=requirements,
            construction=right["construction"], revision=revision, when=self._world_time_db(db, campaign_id),
        )
        right["status"], right["consumed_project_id"] = "consumed", ids["project_id"]
        db.execute("UPDATE ownership SET metadata_json=?,updated_at=? WHERE campaign_id=? AND asset_kind='construction_right' AND asset_id=?", (self.e._dumps(right), self.e._now(), campaign_id, values["right_id"]))
        self.e._insert_event(db, campaign_id, revision, "player_construction_started", "A character started construction.", region=right["location_id"], actor_id=actor_id, payload={"structure_id": ids["structure_id"], "project_id": ids["project_id"]}, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id)
        return {"action": "start", "structure": self._status_db(db, campaign_id, ids["structure_id"], actor_id)}

    def _complete_structure_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, structure_id: str, project: Mapping[str, Any], receipt: Mapping[str, Any]) -> None:
        _, contract = self.construction._contract_from_project(project)
        funding = self.construction._player_construction_funding_db(project, contract)
        if funding is None:
            raise PlayerConstructionError("player structure is unavailable")
        metadata = {"version": PLAYER_STRUCTURE_VERSION, "status": "completed", "project_id": str(project["id"]),
                    "right_id": funding["right_id"], "location_id": str(project["location_id"]),
                    "service_id": receipt["service_id"], "receipt_id": receipt["id"]}
        interior = receipt.get("interior") if isinstance(receipt, Mapping) else None
        if isinstance(interior, Mapping):
            metadata["interior_location_id"] = interior.get("location_id")
            storage = interior.get("storage")
            metadata["storage_id"] = storage.get("id") if isinstance(storage, Mapping) else None
        existing = db.execute("SELECT owner_kind,owner_id,metadata_json FROM ownership WHERE campaign_id=? AND asset_kind='player_structure' AND asset_id=?", (campaign_id, structure_id)).fetchone()
        if existing:
            if str(existing["owner_kind"]) != "character" or str(existing["owner_id"]) != actor_id or self.e._loads(existing["metadata_json"] or "{}") != metadata:
                raise ValueError("player structure ownership binding conflicts")
            return
        db.execute("""INSERT INTO ownership(campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,metadata_json,updated_at)
                   VALUES(?,'player_structure',?,'character',?,?,?,?)""", (campaign_id, structure_id, actor_id, self._world_time_db(db, campaign_id).isoformat(), self.e._dumps(metadata), self.e._now()))

    def _work_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, structure_id: str, command_id: str) -> dict[str, Any]:
        project = self._project_db(db, campaign_id, structure_id, actor_id)
        if str(project["status"]) != "active" or str(project["location_id"]) != str(self._actor_db(db, campaign_id, actor_id)["location"]):
            raise PlayerConstructionError("player structure is unavailable")
        metadata, contract = self.construction._contract_from_project(project)
        if metadata.get("player_construction_paused") is True:
            raise PlayerConstructionError("construction is paused")
        funding = self.construction._player_construction_funding_db(project, contract)
        if funding is None:
            raise PlayerConstructionError("player structure is unavailable")
        activity_id = metadata.get("player_construction_work_activity_id")
        before = 0
        if activity_id:
            pending = self.activities.get_db(
                db, campaign_id, str(activity_id),
                actor_kind="character", actor_id=actor_id,
            )
            if pending["status"] not in {"cancelled", "completed"}:
                before, minutes = (
                    int(pending["applied_minutes"]),
                    int(pending["remaining_minutes"]),
                )
            else:
                # Keep prior applied labor in the canonical construction
                # project, but retire a terminal wait so the player can begin
                # a new bounded session after cancellation/reopen.
                activity_id = None
                metadata = dict(metadata)
                metadata.pop("player_construction_work_activity_id", None)
                db.execute(
                    """UPDATE politics_projects SET metadata_json=?,updated_at=?
                       WHERE campaign_id=? AND id=?""",
                    (
                        self.e._dumps(metadata), self.e._now(), campaign_id,
                        project["id"],
                    ),
                )
        if not activity_id:
            rate = float(funding["work_per_session"]) / int(funding["work_session_minutes"])
            remaining = max(0.0, float(project["work_required"]) - float(project["progress"]))
            minutes = min(int(funding["work_session_minutes"]), max(1, math.ceil(remaining / rate)))
        activity_result = self.activities.advance_wait_db(db, campaign_id, "character", actor_id, minutes, execution_key="construction-work:" + _digest(command_id)[:40], activity_id=str(activity_id) if activity_id else None, reason=f"Building {project['name']}")
        activity = activity_result["activity"]
        applied = int(activity["applied_minutes"]) - before
        amount = applied * (float(funding["work_per_session"]) / int(funding["work_session_minutes"]))
        revision = self.e._next_revision(db, campaign_id)
        progress = self.construction.record_player_construction_work_db(db, campaign_id, str(project["id"]), character_id=actor_id, work_amount=amount, revision=revision, when=self._world_time_db(db, campaign_id))
        current = db.execute("SELECT * FROM politics_projects WHERE campaign_id=? AND id=?", (campaign_id, project["id"])).fetchone()
        current_meta = self.e._loads(current["metadata_json"] or "{}")
        if activity["status"] == "interrupted": current_meta["player_construction_work_activity_id"] = activity["id"]
        else: current_meta.pop("player_construction_work_activity_id", None)
        db.execute("UPDATE politics_projects SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?", (self.e._dumps(current_meta), self.e._now(), campaign_id, project["id"]))
        current = db.execute("SELECT * FROM politics_projects WHERE campaign_id=? AND id=?", (campaign_id, project["id"])).fetchone()
        if progress.get("receipt") is not None:
            self._complete_structure_db(db, campaign_id, actor_id, structure_id, current, progress["receipt"])
        self.e._insert_event(db, campaign_id, revision, "player_construction_worked", "A character performed construction work.", region=project["location_id"], actor_id=actor_id, payload={"structure_id": structure_id, "applied_minutes": applied, "completed": progress.get("receipt") is not None}, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=actor_id, world_time_override=self._world_time_db(db, campaign_id).isoformat())
        return {"action": "work", "structure": self._status_db(db, campaign_id, structure_id, actor_id), "activity": activity, "interruption": activity_result.get("interruption"), "applied_minutes": applied, "progress_applied": amount}

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise PlayerConstructionError("construction requires a controlled character")
        values = dict(payload)
        action = str(values.pop("action", ""))
        execution_key = values.pop("_server_execution_key", None)
        expected = {"options": set(), "quote": {"right_id", "blueprint_id"}, "start": {"right_id", "blueprint_id", "quote_id"},
                    **dict.fromkeys(("status", "work", "pause", "resume"), frozenset({"structure_id"})),
                    **dict.fromkeys(MAINTENANCE_ACTIONS, frozenset({"structure_id", "quote_id"}))}
        if action not in expected or set(values) != expected.get(action):
            raise PlayerConstructionError("construction parameters are not exact")
        campaign_id, actor_id = self._id(campaign_id, "campaign"), self._id(actor_id, "actor")
        if action in {"options", "quote", "status"}:
            with self.e._db() as db:
                self._actor_db(db, campaign_id, actor_id)
                if action == "options": return self.options_for_actor(campaign_id, actor_id)
                if action == "quote": return self._quote_db(db, campaign_id, actor_id, self._id(values["right_id"], "right"), self._id(values["blueprint_id"], "blueprint"))
                return {"version": PLAYER_CONSTRUCTION_VERSION, "action": "status", "structure": self._status_db(db, campaign_id, self._id(values["structure_id"], "structure"), actor_id)}
        if not isinstance(execution_key, str) or not execution_key or len(execution_key) > 512:
            raise PlayerConstructionError("construction mutation requires a server execution key")
        command_id = "player-construction:" + _digest(execution_key)
        request_digest = _digest({"actor_id": actor_id, "action": action, "parameters": values})
        with self.e._write_db() as db:
            prior = db.execute("""SELECT request_digest,result_json FROM player_construction_commands WHERE campaign_id=? AND command_id=?
                UNION ALL SELECT request_digest,result_json FROM player_construction_management_commands WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id, campaign_id, command_id)).fetchone()
            if prior:
                if str(prior["request_digest"]) != request_digest: raise PlayerConstructionError("PLAYER_CONSTRUCTION_IDEMPOTENCY_CONFLICT")
                return self.e._loads(prior["result_json"])
            self._actor_db(db, campaign_id, actor_id)
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            self.validate_references_db(db, campaign_id, actor_id, {"action": action, **values})
            if action == "start":
                result = self._start_db(db, campaign_id, actor_id, values, self.e._next_revision(db, campaign_id))
            elif action == "work":
                result = self._work_db(db, campaign_id, actor_id, self._id(values["structure_id"], "structure"), command_id)
            else:
                result = self._manage_db(db, campaign_id, actor_id, self._id(values["structure_id"], "structure"), action, values, command_id)
            campaign = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            result = {"version": PLAYER_CONSTRUCTION_VERSION, **result, "revision": int(campaign["revision"])}
            table = "player_construction_commands" if action in {"start", "work"} else "player_construction_management_commands"
            db.execute(f"""INSERT INTO {table}(campaign_id,command_id,request_digest,character_id,action,result_json,revision,world_time,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?)""", (campaign_id, command_id, request_digest, actor_id, action, self.e._dumps(result), int(campaign["revision"]), str(campaign["world_time"]), self.e._now()))
            return result


__all__ = ["CONSTRUCTION_RIGHT_VERSION", "PLAYER_CONSTRUCTION_VERSION", "PLAYER_STRUCTURE_VERSION", "PlayerConstructionError", "PlayerConstructionKernel"]
