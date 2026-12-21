"""Actor-owned housing over canonical construction, ownership, and escrow ledgers.

The public provider never accepts prices, sponsors, geometry, capacity, or work
amounts.  A trusted authoring path first issues an exact ``housing_right``
ownership record.  Public actions can then quote and consume only that record.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from .activities import ActivityKernel
from .construction import CONSTRUCTION_VERSION, ConstructionKernel

HOUSING_PROVIDER_VERSION = "WE-PLAYER-HOUSING-1.0"
HOUSING_RIGHT_VERSION = "player-housing-right.v1"
HOUSING_BLUEPRINT_VERSION = "player-housing-blueprint.v1"
HOUSING_PROPERTY_VERSION = "player-housing-property.v1"

HOUSING_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_housing_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('start','work','occupy','vacate')),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,character_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""

_READ_ACTIONS = frozenset({"options", "quote", "status"})
_MUTATION_ACTIONS = frozenset({"start", "work", "occupy", "vacate"})
_ACTION_FIELDS = {
    "options": frozenset(),
    "quote": frozenset({"right_id", "blueprint_id"}),
    "start": frozenset({"right_id", "blueprint_id", "quote_id"}),
    "status": frozenset({"property_id"}),
    "work": frozenset({"property_id"}),
    "occupy": frozenset({"property_id"}),
    "vacate": frozenset({"property_id"}),
}
_MAX_RIGHTS_OR_PROPERTIES = 100
_MAX_REQUIREMENTS = 16
_EPSILON = 1e-9

# Explicit WEGEN authoring terms.  These grant only a build right: generated
# characters still need to earn/buy the conserved inputs and perform the work.
GENERATED_MODEST_HOME_BLUEPRINT = {
    "version": HOUSING_BLUEPRINT_VERSION,
    "id": "generated-modest-home",
    "name": "Modest Home",
    "requirements": [
        {"kind": "currency", "key": "gp", "amount": 10.0},
        # The concrete generated timber ID is substituted by the installer.
        {"kind": "inventory", "key": "__generated_timber__", "amount": 4.0},
    ],
    "work_required": 4.0,
    "work_session_minutes": 240,
    "work_per_session": 1.0,
    "physical": {
        "terrain": "modest timber home",
        "terrain_hp": 30.0,
        "material_id": "__generated_timber__",
    },
    "service": {"kind": "housing", "name": "Modest Home", "capacity": 1.0},
}


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class PlayerHousingKernel:
    """Playable right -> construction -> occupancy adapter for one character."""

    def __init__(self, engine: Any):
        self.e = engine
        self.construction = ConstructionKernel(engine)
        self.activities = ActivityKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for line in HOUSING_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise sqlite3.OperationalError("incomplete player housing schema")

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(str(value or ""))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    @staticmethod
    def _positive(value: Any, field: str) -> float:
        if isinstance(value, bool):
            raise TypeError(f"{field} must be numeric")
        try:
            result = float(value)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"{field} must be numeric") from exc
        if not math.isfinite(result) or result <= 0:
            raise ValueError(f"{field} must be positive and finite")
        return result

    @staticmethod
    def _integer(value: Any, field: str, *, minimum: int, maximum: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{field} must be an integer")
        if not minimum <= value <= maximum:
            raise ValueError(f"{field} must be {minimum}..{maximum}")
        return value

    def _world_time_db(self, db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign")
        return _utc(str(row["world_time"]))

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign character")
        return row

    @staticmethod
    def _require_capable(actor: Mapping[str, Any]) -> None:
        if str(actor["status"]) != "alive" or int(actor["hp"]) <= 0:
            raise ValueError("only a living capable character may manage housing")

    @staticmethod
    def _require_active_save_db(
        db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> None:
        slot = db.execute(
            """SELECT active_character_id FROM save_slots
               WHERE campaign_id=? AND status='active'""",
            (campaign_id,),
        ).fetchone()
        if slot is not None and str(slot["active_character_id"] or "") != character_id:
            raise PermissionError("PLAYER_HOUSING_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")

    def _require_not_in_combat_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> None:
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, character_id):
            raise ValueError("character cannot manage housing during active combat")

    def _normalize_blueprint(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise TypeError("housing blueprint must be an object")
        allowed = {
            "version",
            "id",
            "name",
            "requirements",
            "work_required",
            "work_session_minutes",
            "work_per_session",
            "physical",
            "service",
        }
        if set(raw) != allowed:
            raise ValueError("housing blueprint fields are not exact")
        if str(raw.get("version") or "") != HOUSING_BLUEPRINT_VERSION:
            raise ValueError(f"housing blueprint must be {HOUSING_BLUEPRINT_VERSION}")
        requirements_raw = raw.get("requirements")
        if (
            not isinstance(requirements_raw, Sequence)
            or isinstance(requirements_raw, (str, bytes))
            or not 1 <= len(requirements_raw) <= _MAX_REQUIREMENTS
        ):
            raise ValueError("housing requirements must be a bounded list")
        requirements: list[dict[str, Any]] = []
        kinds: set[str] = set()
        inventory_keys: set[str] = set()
        for index, requirement in enumerate(requirements_raw):
            if not isinstance(requirement, Mapping) or set(requirement) != {
                "kind",
                "key",
                "amount",
            }:
                raise ValueError(f"housing requirement {index} fields are not exact")
            kind = str(requirement.get("kind") or "").lower()
            if kind not in {"currency", "inventory"}:
                raise ValueError("housing requirements must be currency or inventory")
            key = self._id(requirement.get("key"), f"requirements[{index}].key")
            amount = self._positive(
                requirement.get("amount"), f"requirements[{index}].amount"
            )
            kinds.add(kind)
            if kind == "inventory":
                inventory_keys.add(key)
            requirements.append({"kind": kind, "key": key, "amount": amount})
        if kinds != {"currency", "inventory"}:
            raise ValueError("housing requires authored currency and inventory costs")

        physical_raw = raw.get("physical")
        if not isinstance(physical_raw, Mapping) or set(physical_raw) != {
            "terrain",
            "terrain_hp",
            "material_id",
        }:
            raise ValueError("housing physical blueprint fields are not exact")
        material_id = self._id(
            physical_raw.get("material_id"), "housing physical.material_id"
        )
        if material_id not in inventory_keys:
            raise ValueError("housing structural material must be a required inventory")
        terrain = str(physical_raw.get("terrain") or "").strip()[:160]
        if not terrain:
            raise ValueError("housing physical terrain is required")

        service_raw = raw.get("service")
        if not isinstance(service_raw, Mapping) or set(service_raw) != {
            "kind",
            "name",
            "capacity",
        }:
            raise ValueError("housing service blueprint fields are not exact")
        if str(service_raw.get("kind") or "").lower() != "housing":
            raise ValueError("player home service kind must be housing")
        service_name = str(service_raw.get("name") or "").strip()[:200]
        if not service_name:
            raise ValueError("housing service name is required")
        capacity = self._positive(service_raw.get("capacity"), "housing capacity")
        if capacity > 100:
            raise ValueError("housing capacity exceeds player-home bound")

        work_required = self._positive(raw.get("work_required"), "work_required")
        work_per_session = self._positive(
            raw.get("work_per_session"), "work_per_session"
        )
        if work_per_session > work_required:
            raise ValueError("work_per_session cannot exceed work_required")
        return {
            "version": HOUSING_BLUEPRINT_VERSION,
            "id": self._id(raw.get("id"), "blueprint.id"),
            "name": str(raw.get("name") or "").strip()[:200],
            "requirements": requirements,
            "work_required": work_required,
            "work_session_minutes": self._integer(
                raw.get("work_session_minutes"),
                "work_session_minutes",
                minimum=1,
                maximum=1440,
            ),
            "work_per_session": work_per_session,
            "physical": {
                "terrain": terrain,
                "terrain_hp": self._positive(
                    physical_raw.get("terrain_hp"), "housing physical.terrain_hp"
                ),
                "material_id": material_id,
            },
            "service": {
                "kind": "housing",
                "name": service_name,
                "capacity": capacity,
            },
        }

    def _normalize_site(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, Mapping) or set(raw) != {
            "map_id",
            "ward_id",
            "footprint",
            "physical",
        }:
            raise ValueError("housing site fields are not exact")
        physical = raw.get("physical")
        if not isinstance(physical, Mapping) or set(physical) != {
            "map_id",
            "x",
            "y",
            "z",
        }:
            raise ValueError("housing physical site fields are not exact")
        return {
            "map_id": self._id(raw.get("map_id"), "site.map_id"),
            "ward_id": self._integer(
                raw.get("ward_id"), "site.ward_id", minimum=0, maximum=1_000_000
            ),
            "footprint": [list(point) for point in raw.get("footprint") or []],
            "physical": {
                "map_id": self._id(physical.get("map_id"), "site.physical.map_id"),
                "x": self._integer(
                    physical.get("x"), "site.physical.x", minimum=-1_000_000, maximum=1_000_000
                ),
                "y": self._integer(
                    physical.get("y"), "site.physical.y", minimum=-1_000_000, maximum=1_000_000
                ),
                "z": self._integer(
                    physical.get("z"), "site.physical.z", minimum=-1_000_000, maximum=1_000_000
                ),
            },
        }

    @staticmethod
    def _ids_for_right(right_id: str) -> dict[str, str]:
        suffix = _digest({"housing_right_id": right_id})[:32]
        return {
            "project_id": f"housing-project:{suffix}",
            "property_id": f"housing-property:{suffix}",
            "service_id": f"housing-service:{suffix}",
            "interior_location_id": f"housing-interior:{suffix}",
        }

    def _contract(
        self, right: Mapping[str, Any], *, service_id: str, interior_location_id: str
    ) -> dict[str, Any]:
        blueprint = right["blueprint"]
        site = right["site"]
        return {
            "version": CONSTRUCTION_VERSION,
            "enterable": True,
            "map_id": site["map_id"],
            "ward_id": site["ward_id"],
            "footprint": site["footprint"],
            "physical": {
                **site["physical"],
                **blueprint["physical"],
            },
            "service": {
                "id": service_id,
                **blueprint["service"],
            },
            # A housing right is server-issued.  Its interior and home storage
            # therefore derive from that immutable identity rather than from a
            # player action or free-form authoring field.
            "interior": {
                "location_id": interior_location_id,
                "name": f"{blueprint['name']} interior"[:200],
                "description": f"The private interior of {blueprint['name']}."[:5000],
                "storage": {
                    "kind": "home",
                    "label": f"{blueprint['name']} storage"[:120],
                },
            },
        }

    def issue_right_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        *,
        right_id: str,
        sponsor_faction_id: str,
        location_id: str,
        blueprint: Mapping[str, Any],
        site: Mapping[str, Any],
        revision: int,
        expires_world_time: datetime | str,
    ) -> dict[str, Any]:
        """Trusted authoring hook: issue one exact, controller-backed land right."""
        if not db.in_transaction:
            raise RuntimeError("housing-right issuance requires an outer transaction")
        campaign_id = self._id(campaign_id, "campaign_id")
        character_id = self._id(character_id, "character_id")
        right_id = self._id(right_id, "right_id")
        sponsor_faction_id = self._id(sponsor_faction_id, "sponsor_faction_id")
        location_id = self._id(location_id, "location_id")
        actor = self._actor_db(db, campaign_id, character_id)
        if str(actor["location"]) != location_id:
            raise ValueError("housing right must be issued at the character's location")
        self.construction._authority_db(
            db, campaign_id, sponsor_faction_id, location_id
        )
        normalized_blueprint = self._normalize_blueprint(blueprint)
        if not normalized_blueprint["name"]:
            raise ValueError("housing blueprint name is required")
        normalized_site = self._normalize_site(site)
        ids = self._ids_for_right(right_id)
        expires = _utc(expires_world_time)
        now_world = self._world_time_db(db, campaign_id)
        if expires <= now_world:
            raise ValueError("housing right expiry must be in the future")
        right = {
            "version": HOUSING_RIGHT_VERSION,
            "status": "active",
            "character_id": character_id,
            "sponsor_faction_id": sponsor_faction_id,
            "location_id": location_id,
            "blueprint": normalized_blueprint,
            "site": normalized_site,
            "issued_revision": int(revision),
            "expires_world_time": expires.isoformat(),
            "consumed_project_id": None,
        }
        self.construction._normalise_contract_db(
            db,
            campaign_id,
            location_id,
            self._contract(
                right,
                service_id=ids["service_id"],
                interior_location_id=ids["interior_location_id"],
            ),
            project_id=ids["project_id"],
            check_pending=True,
        )
        if db.execute(
            "SELECT 1 FROM ownership WHERE campaign_id=? AND asset_kind='housing_right' AND asset_id=?",
            (campaign_id, right_id),
        ).fetchone():
            raise ValueError("housing right already exists")
        db.execute(
            """INSERT INTO ownership(
                   campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,
                   metadata_json,updated_at)
               VALUES(?,'housing_right',?,'character',?,?,?,?)""",
            (
                campaign_id,
                right_id,
                character_id,
                now_world.isoformat(),
                self.e._dumps(right),
                self.e._now(),
            ),
        )
        return self._public_right(right_id, right)

    def issue_first_vacant_development_right_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        *,
        right_id: str,
        sponsor_faction_id: str,
        location_id: str,
        blueprint: Mapping[str, Any],
        revision: int,
        expires_world_time: datetime | str,
    ) -> dict[str, Any]:
        """Generated/old-save authoring hook using existing reserve geometry.

        Terms remain explicit in ``blueprint``.  This helper chooses only the
        first deterministic vacant reserve site and physical tile.
        """
        from .spatial import _mapwright, _validate_development_reserve

        local = db.execute(
            """SELECT * FROM spatial_local_maps
               WHERE campaign_id=? AND location_id=? ORDER BY map_id LIMIT 1""",
            (campaign_id, location_id),
        ).fetchone()
        if local is None:
            raise ValueError("housing location has no local map")
        metadata = self.e._loads(local["metadata_json"] or "{}")
        reserve = metadata.get("development_reserve")
        if reserve is None:
            raise ValueError("housing location has no authored development reserve")
        settlement = _mapwright()[0].Settlement.from_dict(
            json.loads(local["settlement_json"])
        )
        validated = _validate_development_reserve(
            settlement, reserve, require_vacant=False
        )
        claimed = set()
        for row in db.execute(
            """SELECT metadata_json FROM ownership
               WHERE campaign_id=? AND asset_kind='housing_right'""",
            (campaign_id,),
        ).fetchall()[: _MAX_RIGHTS_OR_PROPERTIES + 1]:
            raw = self.e._loads(row["metadata_json"] or "{}")
            if raw.get("location_id") == location_id:
                raw_site = raw.get("site")
                if isinstance(raw_site, Mapping):
                    claimed.add(
                        _canonical(
                            {
                                "map_id": raw_site.get("map_id"),
                                "ward_id": raw_site.get("ward_id"),
                                "footprint": raw_site.get("footprint"),
                            }
                        )
                    )
        sites = [
            site
            for site in validated["sites"]
            if _canonical(
                {
                    "map_id": str(local["map_id"]),
                    "ward_id": int(site["ward_id"]),
                    "footprint": [[x, y] for x, y in site["footprint"]],
                }
            )
            not in claimed
        ]
        if not sites:
            raise ValueError("housing location has no vacant development right")
        physical_maps = db.execute(
            """SELECT * FROM spatial_maps WHERE campaign_id=? AND scope_type='location'
               AND scope_id=? ORDER BY id""",
            (campaign_id, location_id),
        ).fetchall()
        chosen_tile = None
        chosen_map = None
        checked = 0
        for physical_map in physical_maps:
            for z in range(int(physical_map["min_z"]), int(physical_map["max_z"]) + 1):
                for y in range(int(physical_map["min_y"]), int(physical_map["max_y"]) + 1):
                    for x in range(int(physical_map["min_x"]), int(physical_map["max_x"]) + 1):
                        checked += 1
                        if checked > 4096:
                            break
                        occupied = db.execute(
                            """SELECT 1 FROM spatial_tiles WHERE campaign_id=? AND map_id=?
                               AND x=? AND y=? AND z=?""",
                            (campaign_id, physical_map["id"], x, y, z),
                        ).fetchone()
                        if occupied is None:
                            chosen_map = str(physical_map["id"])
                            chosen_tile = {"x": x, "y": y, "z": z}
                            break
                    if chosen_tile is not None or checked > 4096:
                        break
                if chosen_tile is not None or checked > 4096:
                    break
            if chosen_tile is not None or checked > 4096:
                break
        if chosen_tile is None or chosen_map is None:
            raise ValueError("housing location has no vacant physical construction tile")
        selected = sites[0]
        return self.issue_right_db(
            db,
            campaign_id,
            character_id,
            right_id=right_id,
            sponsor_faction_id=sponsor_faction_id,
            location_id=location_id,
            blueprint=blueprint,
            site={
                "map_id": str(local["map_id"]),
                "ward_id": int(selected["ward_id"]),
                "footprint": [[x, y] for x, y in selected["footprint"]],
                "physical": {"map_id": chosen_map, **chosen_tile},
            },
            revision=revision,
            expires_world_time=expires_world_time,
        )

    def _right_db(
        self, db: sqlite3.Connection, campaign_id: str, right_id: str, character_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = db.execute(
            """SELECT * FROM ownership WHERE campaign_id=? AND asset_kind='housing_right'
               AND asset_id=? AND owner_kind='character' AND owner_id=?""",
            (campaign_id, right_id, character_id),
        ).fetchone()
        if row is None:
            raise KeyError("housing right is unavailable")
        right = self.e._loads(row["metadata_json"] or "{}")
        if not isinstance(right, Mapping) or right.get("version") != HOUSING_RIGHT_VERSION:
            raise ValueError("housing right is malformed")
        return row, dict(right)

    @staticmethod
    def _public_right(right_id: str, right: Mapping[str, Any]) -> dict[str, Any]:
        blueprint = right["blueprint"]
        return {
            "right_id": right_id,
            "blueprint_id": blueprint["id"],
            "name": blueprint["name"],
            "location_id": right["location_id"],
            "status": right["status"],
            "expires_world_time": right["expires_world_time"],
        }

    def _validate_active_right_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        right_id: str,
        character_id: str,
        blueprint_id: str,
    ) -> dict[str, Any]:
        _, right = self._right_db(db, campaign_id, right_id, character_id)
        if right.get("status") != "active":
            raise ValueError("housing right is not active")
        if right["blueprint"]["id"] != blueprint_id:
            raise KeyError("housing blueprint is unavailable for this right")
        if _utc(right["expires_world_time"]) <= self._world_time_db(db, campaign_id):
            raise ValueError("housing right has expired")
        actor = self._actor_db(db, campaign_id, character_id)
        if str(actor["location"]) != str(right["location_id"]):
            raise ValueError("housing right is not local to the character")
        self.construction._authority_db(
            db,
            campaign_id,
            str(right["sponsor_faction_id"]),
            str(right["location_id"]),
        )
        return right

    def _quote_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        right_id: str,
        blueprint_id: str,
    ) -> dict[str, Any]:
        right = self._validate_active_right_db(
            db, campaign_id, right_id, character_id, blueprint_id
        )
        ids = self._ids_for_right(right_id)
        contract = self._contract(
            right,
            service_id=ids["service_id"],
            interior_location_id=ids["interior_location_id"],
        )
        normalized, _, local, _ = self.construction._normalise_contract_db(
            db,
            campaign_id,
            str(right["location_id"]),
            contract,
            project_id=ids["project_id"],
            check_pending=True,
        )
        resources = []
        for requirement in right["blueprint"]["requirements"]:
            if requirement["kind"] == "currency":
                row = db.execute(
                    """SELECT amount FROM owner_balances WHERE campaign_id=?
                       AND owner_kind='character' AND owner_id=? AND currency_key=?""",
                    (campaign_id, character_id, requirement["key"]),
                ).fetchone()
                available = float(row["amount"] if row else 0.0)
            else:
                from .equipment import EquipmentKernel

                available = float(
                    EquipmentKernel(self.e).physical_item_balance_db(
                        db,
                        campaign_id,
                        "character",
                        character_id,
                        requirement["key"],
                    )["available"]
                )
            resources.append({
                "kind": requirement["kind"],
                "key": requirement["key"],
                "required": requirement["amount"],
                "available": available,
            })
        control = db.execute(
            """SELECT controller_faction_id,occupation_state FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, right["location_id"]),
        ).fetchone()
        basis = {
            "right": right,
            "contract": normalized,
            "resources": resources,
            "control": dict(control) if control else None,
            "local_map_updated_at": str(local["updated_at"]),
        }
        return {
            "version": HOUSING_PROVIDER_VERSION,
            "quote_id": "housing-quote:" + _digest(basis),
            "right_id": right_id,
            "blueprint_id": blueprint_id,
            "property_id": ids["property_id"],
            "project_id": ids["project_id"],
            "location_id": right["location_id"],
            "requirements": resources,
            "work": {
                "required": right["blueprint"]["work_required"],
                "session_minutes": right["blueprint"]["work_session_minutes"],
                "per_session": right["blueprint"]["work_per_session"],
            },
            "site": {
                "map_id": normalized["map_id"],
                "ward_id": normalized["ward_id"],
                "footprint": normalized["footprint"],
            },
            "expires_world_time": right["expires_world_time"],
        }

    def _funding_from_project(self, project: Mapping[str, Any]) -> dict[str, Any]:
        data = dict(project)
        raw_meta = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw_meta or "{}")
            if isinstance(raw_meta, str)
            else dict(raw_meta or {})
        )
        construction = metadata.get("construction")
        funding = construction.get("funding") if isinstance(construction, Mapping) else None
        if not isinstance(funding, Mapping) or funding.get("version") != "player-housing-funding.v1":
            raise KeyError("housing property is unavailable")
        return dict(funding)

    def _project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        property_id: str,
        character_id: str,
    ) -> sqlite3.Row:
        prefix = "housing-property:"
        if not property_id.startswith(prefix):
            raise KeyError("housing property is unavailable")
        project_id = "housing-project:" + property_id[len(prefix) :]
        row = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if row is None:
            raise KeyError("housing property is unavailable")
        funding = self._funding_from_project(row)
        if funding.get("property_id") != property_id or funding.get("character_id") != character_id:
            raise KeyError("housing property is unavailable")
        return row

    def _ownership_db(
        self, db: sqlite3.Connection, campaign_id: str, property_id: str, character_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = db.execute(
            """SELECT * FROM ownership WHERE campaign_id=?
               AND asset_kind='housing_property' AND asset_id=?
               AND owner_kind='character' AND owner_id=?""",
            (campaign_id, property_id, character_id),
        ).fetchone()
        if row is None:
            raise KeyError("completed housing property is unavailable")
        metadata = self.e._loads(row["metadata_json"] or "{}")
        if metadata.get("version") != HOUSING_PROPERTY_VERSION:
            raise ValueError("housing property metadata is malformed")
        return row, dict(metadata)

    def _status_db(
        self, db: sqlite3.Connection, campaign_id: str, property_id: str, character_id: str
    ) -> dict[str, Any]:
        project = self._project_db(db, campaign_id, property_id, character_id)
        funding = self._funding_from_project(project)
        ownership = db.execute(
            """SELECT metadata_json FROM ownership WHERE campaign_id=?
               AND asset_kind='housing_property' AND asset_id=?
               AND owner_kind='character' AND owner_id=?""",
            (campaign_id, property_id, character_id),
        ).fetchone()
        property_meta = (
            self.e._loads(ownership["metadata_json"] or "{}") if ownership else None
        )
        commitments = db.execute(
            """SELECT resource_kind,resource_key,amount,consumed,released,status
               FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='project' AND purpose_id=? ORDER BY id""",
            (campaign_id, project["id"]),
        ).fetchall()
        progress = float(project["progress"])
        required = float(project["work_required"])
        return {
            "property_id": property_id,
            "project_id": str(project["id"]),
            "right_id": funding["right_id"],
            "location_id": str(project["location_id"]),
            "status": (
                str(property_meta.get("status"))
                if isinstance(property_meta, Mapping)
                else "building"
            ),
            "project_status": str(project["status"]),
            "progress": progress,
            "work_required": required,
            "progress_fraction": min(1.0, progress / required),
            "occupied": bool(
                isinstance(property_meta, Mapping)
                and property_meta.get("occupied_character_id") == character_id
            ),
            "receipt_id": property_meta.get("receipt_id") if isinstance(property_meta, Mapping) else None,
            "service_id": property_meta.get("service_id") if isinstance(property_meta, Mapping) else None,
            "interior_location_id": property_meta.get("interior_location_id") if isinstance(property_meta, Mapping) else None,
            "storage_id": property_meta.get("storage_id") if isinstance(property_meta, Mapping) else None,
            "commitments": [dict(row) for row in commitments],
        }

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, character_id)
        capable = str(actor["status"]) == "alive" and int(actor["hp"]) > 0
        rights = []
        if capable:
            rows = db.execute(
                """SELECT asset_id,metadata_json FROM ownership WHERE campaign_id=?
                   AND asset_kind='housing_right' AND owner_kind='character'
                   AND owner_id=? ORDER BY asset_id LIMIT ?""",
                (campaign_id, character_id, _MAX_RIGHTS_OR_PROPERTIES + 1),
            ).fetchall()
            if len(rows) > _MAX_RIGHTS_OR_PROPERTIES:
                raise ValueError("character housing-right bound exceeded")
            for row in rows:
                right = self.e._loads(row["metadata_json"] or "{}")
                if (
                    right.get("version") == HOUSING_RIGHT_VERSION
                    and right.get("status") == "active"
                    and right.get("location_id") == actor["location"]
                    and _utc(right["expires_world_time"])
                    > self._world_time_db(db, campaign_id)
                ):
                    try:
                        self.construction._authority_db(
                            db, campaign_id, str(right["sponsor_faction_id"]), str(right["location_id"])
                        )
                    except (KeyError, ValueError):
                        continue
                    rights.append(self._public_right(str(row["asset_id"]), right))
        properties = []
        rows = db.execute(
            """SELECT * FROM politics_projects WHERE campaign_id=?
               AND project_kind='construction.v1' AND json_valid(metadata_json)
               AND json_extract(metadata_json,'$.construction.funding.character_id')=?
               AND json_extract(metadata_json,'$.construction.funding.version')='player-housing-funding.v1'
               ORDER BY id LIMIT ?""",
            (campaign_id, character_id, _MAX_RIGHTS_OR_PROPERTIES + 1),
        ).fetchall()
        if len(rows) > _MAX_RIGHTS_OR_PROPERTIES:
            raise ValueError("character housing projection bound exceeded")
        for row in rows:
            try:
                funding = self._funding_from_project(row)
            except KeyError:
                continue
            if funding.get("character_id") == character_id:
                properties.append(
                    self._status_db(
                        db, campaign_id, str(funding["property_id"]), character_id
                    )
                )
        return {
            "version": HOUSING_PROVIDER_VERSION,
            "action": "options",
            "rights": rights,
            "properties": properties,
        }

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        action: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        if action in {"quote", "start"}:
            right_id = self._id(parameters.get("right_id"), "right_id")
            blueprint_id = self._id(parameters.get("blueprint_id"), "blueprint_id")
            quote = self._quote_db(db, campaign_id, character_id, right_id, blueprint_id)
            if action == "start" and parameters.get("quote_id") != quote["quote_id"]:
                raise ValueError("PLAYER_HOUSING_QUOTE_STALE")
            return {"right_id": right_id, "blueprint_id": blueprint_id}
        if action in {"status", "work", "occupy", "vacate"}:
            property_id = self._id(parameters.get("property_id"), "property_id")
            if action == "work":
                self._work_project_db(db, campaign_id, property_id, character_id)
            elif action in {"occupy", "vacate"}:
                self._occupancy_target_db(db, campaign_id, character_id, property_id, occupy=action == "occupy")
            else:
                self._project_db(db, campaign_id, property_id, character_id)
            return {"property_id": property_id}
        if action == "options":
            return {}
        raise ValueError("unknown player housing action")

    def quote_duration(
        self,
        campaign_id: str,
        character_id: str,
        parameters: Mapping[str, Any],
    ) -> int:
        action = str(parameters.get("action") or "")
        if action != "work":
            return 0
        with self.e._db() as db:
            property_id = self._id(parameters.get("property_id"), "property_id")
            project = self._project_db(db, campaign_id, property_id, character_id)
            if str(project["status"]) != "active":
                return 0
            metadata, contract = self.construction._contract_from_project(project)
            funding = contract["funding"]
            activity_id = metadata.get("housing_work_activity_id")
            if activity_id:
                activity = self.activities.get_db(
                    db,
                    campaign_id,
                    str(activity_id),
                    actor_kind="character",
                    actor_id=character_id,
                )
                return int(activity["remaining_minutes"])
            session_minutes = int(funding["work_session_minutes"])
            rate = float(funding["work_per_session"]) / session_minutes
            remaining_work = max(
                0.0, float(project["work_required"]) - float(project["progress"])
            )
            return min(session_minutes, max(1, math.ceil(remaining_work / rate)))

    def _start_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        values: Mapping[str, Any],
        revision: int,
    ) -> dict[str, Any]:
        _, right = self._right_db(
            db, campaign_id, str(values["right_id"]), character_id
        )
        ids = self._ids_for_right(str(values["right_id"]))
        requirements = [
            {
                **requirement,
                "actor_kind": "character",
                "actor_id": character_id,
            }
            for requirement in right["blueprint"]["requirements"]
        ]
        project = self.construction.create_player_housing_project_db(
            db,
            campaign_id,
            ids["project_id"],
            owner_faction_id=str(right["sponsor_faction_id"]),
            character_id=character_id,
            right_id=str(values["right_id"]),
            property_id=ids["property_id"],
            location_id=str(right["location_id"]),
            name=f"Build {right['blueprint']['name']}",
            work_required=float(right["blueprint"]["work_required"]),
            work_session_minutes=int(right["blueprint"]["work_session_minutes"]),
            work_per_session=float(right["blueprint"]["work_per_session"]),
            requirements=requirements,
            construction=self._contract(
                right,
                service_id=ids["service_id"],
                interior_location_id=ids["interior_location_id"],
            ),
            revision=revision,
            when=self._world_time_db(db, campaign_id),
        )
        right["status"] = "consumed"
        right["consumed_project_id"] = ids["project_id"]
        db.execute(
            """UPDATE ownership SET metadata_json=?,updated_at=? WHERE campaign_id=?
               AND asset_kind='housing_right' AND asset_id=?""",
            (self.e._dumps(right), self.e._now(), campaign_id, values["right_id"]),
        )
        self.e._insert_event(
            db,
            campaign_id,
            revision,
            "player_housing_started",
            f"Housing construction started: {right['blueprint']['name']}",
            region=right["location_id"],
            actor_id=character_id,
            payload={
                "right_id": values["right_id"],
                "property_id": ids["property_id"],
                "project_id": ids["project_id"],
            },
            sensitivity="PRIVATE",
            scope_type="ENTITY",
            principal_kind="character",
            principal_id=character_id,
        )
        return {
            "action": "start",
            "property": self._status_db(
                db, campaign_id, ids["property_id"], character_id
            ),
            "project": project,
        }

    def _complete_property_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        property_id: str,
        project: Mapping[str, Any],
        receipt: Mapping[str, Any],
    ) -> None:
        funding = self._funding_from_project(project)
        metadata = {
            "version": HOUSING_PROPERTY_VERSION,
            "status": "habitable",
            "project_id": str(project["id"]),
            "right_id": funding["right_id"],
            "location_id": str(project["location_id"]),
            "service_id": receipt["service_id"],
            "receipt_id": receipt["id"],
            "occupied_character_id": None,
        }
        interior = receipt.get("interior")
        if isinstance(interior, Mapping):
            metadata["interior_location_id"] = interior.get("location_id")
            storage = interior.get("storage")
            metadata["storage_id"] = storage.get("id") if isinstance(storage, Mapping) else None
        existing = db.execute(
            """SELECT owner_kind,owner_id,metadata_json FROM ownership
               WHERE campaign_id=? AND asset_kind='housing_property' AND asset_id=?""",
            (campaign_id, property_id),
        ).fetchone()
        if existing:
            if (
                existing["owner_kind"] != "character"
                or existing["owner_id"] != character_id
                or self.e._loads(existing["metadata_json"] or "{}") != metadata
            ):
                raise ValueError("housing property ownership binding conflicts")
            return
        db.execute(
            """INSERT INTO ownership(
                   campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,
                   metadata_json,updated_at)
               VALUES(?,'housing_property',?,'character',?,?,?,?)""",
            (
                campaign_id,
                property_id,
                character_id,
                self._world_time_db(db, campaign_id).isoformat(),
                self.e._dumps(metadata),
                self.e._now(),
            ),
        )

    def _work_project_db(
        self, db: sqlite3.Connection, campaign_id: str, property_id: str, character_id: str
    ) -> sqlite3.Row:
        project = self._project_db(db, campaign_id, property_id, character_id)
        if str(project["status"]) != "active":
            raise ValueError("housing project is not active")
        if str(project["location_id"]) != str(
            self._actor_db(db, campaign_id, character_id)["location"]
        ):
            raise ValueError("housing project is not local to the character")
        return project

    def _work_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        property_id: str,
        command_id: str,
    ) -> dict[str, Any]:
        project = self._work_project_db(db, campaign_id, property_id, character_id)
        metadata, contract = self.construction._contract_from_project(project)
        funding = contract["funding"]
        activity_id = metadata.get("housing_work_activity_id")
        before_applied = 0
        if activity_id:
            pending = self.activities.get_db(
                db,
                campaign_id,
                str(activity_id),
                actor_kind="character",
                actor_id=character_id,
            )
            before_applied = int(pending["applied_minutes"])
            minutes = int(pending["remaining_minutes"])
        else:
            session_minutes = int(funding["work_session_minutes"])
            rate = float(funding["work_per_session"]) / session_minutes
            remaining_work = max(
                0.0, float(project["work_required"]) - float(project["progress"])
            )
            minutes = min(
                session_minutes, max(1, math.ceil(remaining_work / rate))
            )
        activity_result = self.activities.advance_wait_db(
            db,
            campaign_id,
            "character",
            character_id,
            minutes,
            execution_key="housing-work:" + _digest(command_id)[:40],
            activity_id=str(activity_id) if activity_id else None,
            reason=f"Building home: {project['name']}",
        )
        activity = activity_result["activity"]
        applied_minutes = int(activity["applied_minutes"]) - before_applied
        work_amount = applied_minutes * (
            float(funding["work_per_session"])
            / int(funding["work_session_minutes"])
        )
        revision = self.e._next_revision(db, campaign_id)
        progress = self.construction.record_player_housing_work_db(
            db,
            campaign_id,
            str(project["id"]),
            character_id=character_id,
            work_amount=work_amount,
            revision=revision,
            when=self._world_time_db(db, campaign_id),
        )
        current = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project["id"]),
        ).fetchone()
        current_metadata = self.e._loads(current["metadata_json"] or "{}")
        if activity["status"] == "interrupted":
            current_metadata["housing_work_activity_id"] = activity["id"]
        else:
            current_metadata.pop("housing_work_activity_id", None)
        db.execute(
            "UPDATE politics_projects SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(current_metadata), self.e._now(), campaign_id, project["id"]),
        )
        current = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project["id"]),
        ).fetchone()
        receipt = progress.get("receipt")
        if receipt is not None:
            self._complete_property_db(
                db, campaign_id, character_id, property_id, current, receipt
            )
        self.e._insert_event(
            db,
            campaign_id,
            revision,
            "player_housing_worked",
            f"Housing work applied to {project['name']}",
            region=project["location_id"],
            actor_id=character_id,
            payload={
                "property_id": property_id,
                "applied_minutes": applied_minutes,
                "progress_applied": work_amount,
                "completed": receipt is not None,
            },
            sensitivity="PRIVATE",
            scope_type="ENTITY",
            principal_kind="character",
            principal_id=character_id,
            world_time_override=self._world_time_db(db, campaign_id).isoformat(),
        )
        return {
            "action": "work",
            "property": self._status_db(db, campaign_id, property_id, character_id),
            "activity": activity,
            "interruption": activity_result.get("interruption"),
            "applied_minutes": applied_minutes,
            "progress_applied": work_amount,
        }

    def _occupancy_target_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        property_id: str,
        *,
        occupy: bool,
    ) -> tuple[sqlite3.Row, dict[str, Any], sqlite3.Row]:
        row, metadata = self._ownership_db(
            db, campaign_id, property_id, character_id
        )
        if metadata.get("status") != "habitable":
            raise ValueError("housing property is not habitable")
        project = self._project_db(db, campaign_id, property_id, character_id)
        if occupy and str(project["location_id"]) != str(
            self._actor_db(db, campaign_id, character_id)["location"]
        ):
            raise ValueError("character must be at the property to occupy it")
        if occupy:
            owned = db.execute(
                """SELECT asset_id,metadata_json FROM ownership WHERE campaign_id=?
                   AND asset_kind='housing_property' AND owner_kind='character'
                   AND owner_id=? ORDER BY asset_id LIMIT ?""",
                (campaign_id, character_id, _MAX_RIGHTS_OR_PROPERTIES + 1),
            ).fetchall()
            if len(owned) > _MAX_RIGHTS_OR_PROPERTIES:
                raise ValueError("character housing-property bound exceeded")
            if any(
                other["asset_id"] != property_id
                and self.e._loads(other["metadata_json"] or "{}").get(
                    "occupied_character_id"
                )
                == character_id
                for other in owned
            ):
                raise ValueError("character already occupies another property")
        elif metadata.get("occupied_character_id") not in {None, character_id}:
            raise ValueError("housing occupancy belongs to another character")
        return row, metadata, project

    def _set_occupancy_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        property_id: str,
        *,
        occupy: bool,
        revision: int,
    ) -> dict[str, Any]:
        row, metadata, project = self._occupancy_target_db(
            db, campaign_id, character_id, property_id, occupy=occupy
        )
        metadata["occupied_character_id"] = character_id if occupy else None
        db.execute(
            """UPDATE ownership SET metadata_json=?,updated_at=? WHERE campaign_id=?
               AND asset_kind='housing_property' AND asset_id=?""",
            (self.e._dumps(metadata), self.e._now(), campaign_id, row["asset_id"]),
        )
        action = "occupy" if occupy else "vacate"
        self.e._insert_event(
            db,
            campaign_id,
            revision,
            f"player_housing_{action}",
            f"Player housing {action}",
            region=project["location_id"],
            actor_id=character_id,
            payload={"property_id": property_id},
            sensitivity="PRIVATE",
            scope_type="ENTITY",
            principal_kind="character",
            principal_id=character_id,
        )
        return {
            "action": action,
            "property": self._status_db(db, campaign_id, property_id, character_id),
        }

    def interact(
        self,
        campaign_id: str,
        action: str,
        actor_kind: str,
        actor_id: str,
        params: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character":
            raise ValueError("player housing requires actor_kind=character")
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action = str(action or "").strip().lower()
        if action not in _ACTION_FIELDS:
            raise ValueError("unknown player housing action")
        if not isinstance(params, Mapping):
            raise TypeError("player housing parameters must be an object")
        values = dict(params)
        if values.pop("action", action) != action:
            raise ValueError("player housing action mismatch")
        execution_key = values.pop("_server_execution_key", None)
        if set(values) != _ACTION_FIELDS[action]:
            raise ValueError("player housing parameters are not exact")
        for key in _ACTION_FIELDS[action]:
            values[key] = self._id(values.get(key), key)

        if action in _READ_ACTIONS:
            with self.e._db() as db:
                self._actor_db(db, campaign_id, actor_id)
                if action == "options":
                    return self._options_db(db, campaign_id, actor_id)
                if action == "quote":
                    return self._quote_db(
                        db,
                        campaign_id,
                        actor_id,
                        values["right_id"],
                        values["blueprint_id"],
                    )
                return {
                    "version": HOUSING_PROVIDER_VERSION,
                    "action": "status",
                    "property": self._status_db(
                        db, campaign_id, values["property_id"], actor_id
                    ),
                }

        if (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise ValueError("housing mutations require a bounded server execution key")
        command_id = "player-housing:" + _digest(execution_key)
        request_digest = _digest(
            {"character_id": actor_id, "action": action, "parameters": values}
        )
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json FROM player_housing_commands
                   WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise ValueError("PLAYER_HOUSING_IDEMPOTENCY_CONFLICT")
                return self.e._loads(prior["result_json"])
            actor = self._actor_db(db, campaign_id, actor_id)
            self._require_capable(actor)
            self._require_active_save_db(db, campaign_id, actor_id)
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            if action == "start":
                self.validate_references_db(db, campaign_id, actor_id, action, values)
                revision = self.e._next_revision(db, campaign_id)
                result = self._start_db(
                    db, campaign_id, actor_id, values, revision
                )
            elif action == "work":
                result = self._work_db(
                    db,
                    campaign_id,
                    actor_id,
                    values["property_id"],
                    command_id,
                )
            else:
                revision = self.e._next_revision(db, campaign_id)
                result = self._set_occupancy_db(
                    db,
                    campaign_id,
                    actor_id,
                    values["property_id"],
                    occupy=action == "occupy",
                    revision=revision,
                )
            campaign = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            result = {
                "version": HOUSING_PROVIDER_VERSION,
                **result,
                "revision": int(campaign["revision"]),
            }
            db.execute(
                """INSERT INTO player_housing_commands(
                       campaign_id,command_id,request_digest,character_id,action,
                       result_json,revision,world_time,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    command_id,
                    request_digest,
                    actor_id,
                    action,
                    self.e._dumps(result),
                    int(campaign["revision"]),
                    str(campaign["world_time"]),
                    self.e._now(),
                ),
            )
            return result


def install_generated_housing_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    payload: Mapping[str, Any],
    revision: int,
    when: datetime,
) -> dict[str, Any]:
    """Install one optional development right for a newly generated world.

    Contract for ``AuthoringKernel._promote_payload_db``: call after spatial
    maps and generated territorial control exist.  The function never advances
    revision, grants resources, builds a structure, or overwrites an existing
    right.  Ineligible generated worlds return a stable diagnostic instead of
    aborting promotion.
    """
    PlayerHousingKernel.install_schema_db(db)
    generation = payload.get("_generation")
    if not isinstance(generation, Mapping):
        return {"installed": False, "reason": "not_generated_payload"}
    namespace = str(generation.get("namespace") or "").strip()
    characters = [
        row for row in payload.get("characters", []) if isinstance(row, Mapping)
    ]
    if not characters:
        return {"installed": False, "reason": "generated_character_missing"}
    character = characters[0]
    character_id = str(character.get("id") or "")
    location_id = str(character.get("location") or "")
    if not character_id or not location_id:
        return {"installed": False, "reason": "generated_character_location_missing"}
    timber_candidates = sorted(
        str(item.get("id") or "")
        for item in payload.get("items", [])
        if isinstance(item, Mapping)
        and (
            str(item.get("id") or "").endswith("__item_timber")
            or str(item.get("name") or "").strip().lower() == "seasoned timber"
        )
    )
    timber_id = timber_candidates[0] if timber_candidates else ""
    if not timber_id or not db.execute(
        "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
        (campaign_id, timber_id),
    ).fetchone():
        return {"installed": False, "reason": "generated_timber_missing"}
    control = db.execute(
        """SELECT controller_faction_id,occupation_state
           FROM politics_territorial_control WHERE campaign_id=? AND location_id=?""",
        (campaign_id, location_id),
    ).fetchone()
    if control is None or str(control["occupation_state"]) == "contested":
        return {"installed": False, "reason": "generated_controller_missing"}
    right_id = f"{namespace or 'generated'}__housing_right_01"
    if db.execute(
        """SELECT 1 FROM ownership WHERE campaign_id=?
           AND asset_kind='housing_right' AND asset_id=?""",
        (campaign_id, right_id),
    ).fetchone():
        return {
            "installed": False,
            "reason": "generated_housing_right_exists",
            "right_id": right_id,
        }
    blueprint = json.loads(_canonical(GENERATED_MODEST_HOME_BLUEPRINT))
    blueprint["requirements"][1]["key"] = timber_id
    blueprint["physical"]["material_id"] = timber_id
    try:
        right = PlayerHousingKernel(engine).issue_first_vacant_development_right_db(
            db,
            campaign_id,
            character_id,
            right_id=right_id,
            sponsor_faction_id=str(control["controller_faction_id"]),
            location_id=location_id,
            blueprint=blueprint,
            revision=int(revision),
            expires_world_time=_utc(when) + timedelta(days=90),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return {
            "installed": False,
            "reason": "generated_housing_site_unavailable",
            "detail": str(exc)[:200],
        }
    return {
        "installed": True,
        "reason": None,
        "right_id": right["right_id"],
        "blueprint_id": right["blueprint_id"],
    }
