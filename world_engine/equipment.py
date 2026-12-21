"""Canonical physical-item equipment and authored item-use execution.

The ``inventories`` table remains the quantity authority.  Rows in
``equipment_units`` identify discrete units within that quantity so slots,
charges, and durability can persist; they never carry a second quantity.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .action_errors import ActionContractError
from .economy import EconomyKernel
from .public_visibility import public_visibility_sql
from .rules import RulesKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


EQUIPMENT_SCHEMA_VERSION = "WE-EQUIPMENT-1.0"
MAX_PROFILE_KEYS = 32
MAX_USE_ACTIONS = 32
MAX_LOADOUT_CANDIDATES = 32
MAX_LOADOUT_POLICIES_PER_BOUNDARY = 64

# Both the definition and this owner's stack must be public. Use the same
# predicate for named discovery, snapshot pages and reference admission.
PUBLIC_EQUIPMENT_SQL = (
    f"{public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}"
)


def _choice_page(rows: sqlite3.Cursor, limit: int, key: str,
                 matches: Callable[[str, str], bool] | None):
    """Stream the owner's visible rows, retaining one page and a truncation witness."""
    first, found = [], []
    for row in rows:
        if len(first) <= limit:
            first.append(row)
        if matches is None:
            if len(first) > limit:
                break
        elif matches(row[key], row["name"] or row["item_id"]):
            found.append(row)
            if len(found) > limit:
                break
    return (found or first)[:limit], len(first) > limit

EQUIPMENT_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS equipment_item_profiles (
    campaign_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    rule_object_id TEXT,
    required_body_tags_json TEXT NOT NULL DEFAULT '[]',
    forbidden_body_tags_json TEXT NOT NULL DEFAULT '[]',
    slot_requirements_json TEXT NOT NULL DEFAULT '{}',
    manipulator_requirements_json TEXT NOT NULL DEFAULT '{}',
    use_actions_json TEXT NOT NULL DEFAULT '{}',
    maintenance_actions_json TEXT NOT NULL DEFAULT '{}',
    charge_capacity INTEGER CHECK(charge_capacity IS NULL OR charge_capacity > 0),
    durability_max INTEGER CHECK(durability_max IS NULL OR durability_max > 0),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,item_id),
    FOREIGN KEY(campaign_id,item_id) REFERENCES item_defs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,rule_object_id) REFERENCES rule_objects(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_units (
    campaign_id TEXT NOT NULL,
    unit_id TEXT NOT NULL,
    owner_kind TEXT NOT NULL CHECK(owner_kind IN ('character','npc','faction','location')),
    owner_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    equipped INTEGER NOT NULL DEFAULT 0 CHECK(equipped IN (0,1)),
    slots_json TEXT NOT NULL DEFAULT '{}',
    charges_remaining INTEGER CHECK(charges_remaining IS NULL OR charges_remaining >= 0),
    durability_remaining INTEGER CHECK(durability_remaining IS NULL OR durability_remaining >= 0),
    state_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,unit_id),
    FOREIGN KEY(campaign_id,item_id) REFERENCES equipment_item_profiles(campaign_id,item_id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_equipment_units_owner
    ON equipment_units(campaign_id,owner_kind,owner_id,equipped,item_id,unit_id);

CREATE TABLE IF NOT EXISTS equipment_receipts (
    campaign_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('equip','unequip','use')),
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,request_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_loadout_policies (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    cadence_days INTEGER NOT NULL DEFAULT 1 CHECK(cadence_days BETWEEN 1 AND 31),
    next_due_world_time TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    policy_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,npc_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_equipment_loadout_due
    ON equipment_loadout_policies(campaign_id,enabled,next_due_world_time,id);
'''


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _bounded_id(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    if not value or value.strip() != value or len(value) > 200:
        raise ValueError(f"{label} must be 1-200 characters without surrounding whitespace")
    return value


def _string_set(value: Any, label: str) -> list[str]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"{label} must be a list")
    if len(value) > MAX_PROFILE_KEYS:
        raise ValueError(f"{label} exceeds {MAX_PROFILE_KEYS} entries")
    result = sorted({_bounded_id(item, label) for item in value})
    if len(result) != len(value):
        raise ValueError(f"{label} must not contain duplicates")
    return result


def _counts(value: Any, label: str) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{label} must be an object")
    if len(value) > MAX_PROFILE_KEYS:
        raise ValueError(f"{label} exceeds {MAX_PROFILE_KEYS} entries")
    result: dict[str, int] = {}
    for raw_key, raw_count in value.items():
        key = _bounded_id(raw_key, f"{label} key")
        if isinstance(raw_count, bool) or not isinstance(raw_count, int):
            raise TypeError(f"{label}.{key} must be an integer")
        if not 1 <= raw_count <= 32:
            raise ValueError(f"{label}.{key} must be 1..32")
        result[key] = raw_count
    return dict(sorted(result.items()))


def _optional_positive_int(value: Any, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer or null")
    if not 1 <= value <= 1_000_000:
        raise ValueError(f"{label} must be 1..1000000")
    return value


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("equipment timestamps must be timezone-aware")
    return result.astimezone(timezone.utc)


class EquipmentKernel:
    """Persist equipment state and execute only authored Rules activities."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for char in EQUIPMENT_SCHEMA:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                if statement.strip():
                    db.execute(statement)
                statement = ""
        if statement.strip():
            raise sqlite3.OperationalError("incomplete equipment schema statement")
        columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(equipment_item_profiles)")
        }
        if "maintenance_actions_json" not in columns:
            db.execute(
                """ALTER TABLE equipment_item_profiles
                   ADD COLUMN maintenance_actions_json TEXT NOT NULL DEFAULT '{}'"""
            )
        from .equipment_maintenance import install_maintenance_schema_db

        install_maintenance_schema_db(db)

    @staticmethod
    def _actor_kind(value: Any) -> str:
        kind = str(value).lower()
        if kind not in {"character", "npc"}:
            raise ValueError("equipment actor_kind must be character or npc")
        return kind

    @staticmethod
    def _runtime_unavailable(*, field: str | None = None) -> ActionContractError:
        return ActionContractError(
            "EQUIPMENT_NOT_AVAILABLE", stage="feasibility", field=field
        )

    def _normalize_use_actions(
        self,
        value: Any,
        *,
        charge_capacity: int | None,
        durability_max: int | None,
    ) -> dict[str, dict[str, Any]]:
        if not isinstance(value, Mapping):
            raise TypeError("use_actions must be an object")
        if len(value) > MAX_USE_ACTIONS:
            raise ValueError(f"use_actions exceeds {MAX_USE_ACTIONS} entries")
        result: dict[str, dict[str, Any]] = {}
        allowed = {
            "activity_id",
            "requires_equipped",
            "consume_unit",
            "charge_cost",
            "durability_cost",
        }
        for raw_name, raw in value.items():
            name = _bounded_id(raw_name, "use action")
            if not isinstance(raw, Mapping):
                raise TypeError(f"use_actions.{name} must be an object")
            extra = set(raw) - allowed
            if extra or "activity_id" not in raw:
                raise ValueError(
                    f"use_actions.{name} has unsupported or missing fields"
                )
            charge_cost = raw.get("charge_cost", 0)
            durability_cost = raw.get("durability_cost", 0)
            for label, number in (
                ("charge_cost", charge_cost),
                ("durability_cost", durability_cost),
            ):
                if isinstance(number, bool) or not isinstance(number, int):
                    raise TypeError(f"use_actions.{name}.{label} must be an integer")
                if not 0 <= number <= 1_000_000:
                    raise ValueError(f"use_actions.{name}.{label} must be 0..1000000")
            consume_unit = raw.get("consume_unit", False)
            requires_equipped = raw.get("requires_equipped", False)
            if not isinstance(consume_unit, bool) or not isinstance(requires_equipped, bool):
                raise TypeError(
                    f"use_actions.{name} boolean fields must be boolean"
                )
            if charge_cost and charge_capacity is None:
                raise ValueError(f"use_actions.{name} requires charge_capacity")
            if durability_cost and durability_max is None:
                raise ValueError(f"use_actions.{name} requires durability_max")
            if consume_unit and (charge_cost or durability_cost):
                raise ValueError(
                    f"use_actions.{name} cannot consume a unit and persistent state"
                )
            result[name] = {
                "activity_id": _bounded_id(
                    raw["activity_id"], f"use_actions.{name}.activity_id"
                ),
                "requires_equipped": requires_equipped,
                "consume_unit": consume_unit,
                "charge_cost": charge_cost,
                "durability_cost": durability_cost,
            }
        return dict(sorted(result.items()))

    def _normalize_maintenance_actions(
        self,
        value: Any,
        *,
        charge_capacity: int | None,
        durability_max: int | None,
    ) -> dict[str, dict[str, Any]]:
        if not isinstance(value, Mapping):
            raise TypeError("maintenance_actions must be an object")
        if set(value) - {"repair", "recharge"}:
            raise ValueError("maintenance_actions supports only repair and recharge")
        allowed = {
            "duration_minutes",
            "restore_amount",
            "material_costs",
            "rule_resource_costs",
            "service_kind",
        }
        result: dict[str, dict[str, Any]] = {}
        for action_name, raw in value.items():
            if not isinstance(raw, Mapping) or set(raw) != allowed:
                raise ValueError(
                    f"maintenance_actions.{action_name} must contain exactly "
                    "duration_minutes, restore_amount, material_costs, "
                    "rule_resource_costs, and service_kind"
                )
            duration = raw["duration_minutes"]
            restore = raw["restore_amount"]
            for field, number, maximum in (
                ("duration_minutes", duration, 43_200),
                ("restore_amount", restore, 1_000_000),
            ):
                if isinstance(number, bool) or not isinstance(number, int):
                    raise TypeError(
                        f"maintenance_actions.{action_name}.{field} must be an integer"
                    )
                if not 1 <= number <= maximum:
                    raise ValueError(
                        f"maintenance_actions.{action_name}.{field} must be 1..{maximum}"
                    )
            capacity = durability_max if action_name == "repair" else charge_capacity
            if capacity is None or restore > capacity:
                raise ValueError(
                    f"maintenance_actions.{action_name} requires matching state capacity"
                )
            materials: dict[str, float] = {}
            if not isinstance(raw["material_costs"], Mapping):
                raise TypeError("maintenance material_costs must be an object")
            if len(raw["material_costs"]) > MAX_PROFILE_KEYS:
                raise ValueError(
                    f"maintenance material_costs exceeds {MAX_PROFILE_KEYS} entries"
                )
            for raw_item_id, raw_quantity in raw["material_costs"].items():
                item_id = self.e._clean_id(str(raw_item_id))
                if item_id in materials:
                    raise ValueError("maintenance material item ids must be unique")
                if isinstance(raw_quantity, bool) or not isinstance(
                    raw_quantity, (int, float)
                ):
                    raise TypeError("maintenance material quantities must be numeric")
                quantity = float(raw_quantity)
                if not math.isfinite(quantity) or not 0 < quantity <= 1_000_000_000_000:
                    raise ValueError("maintenance material quantities must be positive and finite")
                materials[item_id] = quantity
            resources: dict[str, int] = {}
            if not isinstance(raw["rule_resource_costs"], Mapping):
                raise TypeError("maintenance rule_resource_costs must be an object")
            if len(raw["rule_resource_costs"]) > MAX_PROFILE_KEYS:
                raise ValueError(
                    f"maintenance rule_resource_costs exceeds {MAX_PROFILE_KEYS} entries"
                )
            for raw_key, raw_amount in raw["rule_resource_costs"].items():
                key = _bounded_id(raw_key, "maintenance rule resource")
                if isinstance(raw_amount, bool) or not isinstance(raw_amount, int):
                    raise TypeError("maintenance rule resource costs must be integers")
                if not 1 <= raw_amount <= 1_000_000:
                    raise ValueError("maintenance rule resource costs must be 1..1000000")
                resources[key] = raw_amount
            if not materials and not resources:
                raise ValueError("maintenance must have an explicit material or resource cost")
            result[action_name] = {
                "duration_minutes": duration,
                "restore_amount": restore,
                "material_costs": dict(sorted(materials.items())),
                "rule_resource_costs": dict(sorted(resources.items())),
                "service_kind": _bounded_id(
                    raw["service_kind"], "maintenance service_kind"
                ),
            }
        return dict(sorted(result.items()))

    def define_item_profile(
        self,
        campaign_id: str,
        item_id: str,
        *,
        rule_object_id: str | None = None,
        required_body_tags: Sequence[str] = (),
        forbidden_body_tags: Sequence[str] = (),
        slot_requirements: Mapping[str, int] | None = None,
        manipulator_requirements: Mapping[str, int] | None = None,
        use_actions: Mapping[str, Mapping[str, Any]] | None = None,
        maintenance_actions: Mapping[str, Mapping[str, Any]] | None = None,
        charge_capacity: int | None = None,
        durability_max: int | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Trusted authoring for physical compatibility and Rules-backed uses."""

        campaign_id = self.e._clean_id(campaign_id)
        item_id = self.e._clean_id(item_id)
        rule_object_id = (
            self.e._clean_id(rule_object_id) if rule_object_id is not None else None
        )
        required = _string_set(required_body_tags, "required_body_tags")
        forbidden = _string_set(forbidden_body_tags, "forbidden_body_tags")
        if set(required) & set(forbidden):
            raise ValueError("required and forbidden body tags must not overlap")
        slots = _counts(slot_requirements or {}, "slot_requirements")
        manipulators = _counts(
            manipulator_requirements or {}, "manipulator_requirements"
        )
        charge_capacity = _optional_positive_int(charge_capacity, "charge_capacity")
        durability_max = _optional_positive_int(durability_max, "durability_max")
        actions = self._normalize_use_actions(
            use_actions or {},
            charge_capacity=charge_capacity,
            durability_max=durability_max,
        )
        maintenance = self._normalize_maintenance_actions(
            maintenance_actions or {},
            charge_capacity=charge_capacity,
            durability_max=durability_max,
        )
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        if actions and rule_object_id is None:
            raise ValueError("use_actions require rule_object_id")
        with self.e._write_db() as db:
            if not db.execute(
                "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                (campaign_id, item_id),
            ).fetchone():
                raise KeyError(f"unknown item: {item_id}")
            obj = (
                db.execute(
                    "SELECT object_kind FROM rule_objects WHERE campaign_id=? AND id=?",
                    (campaign_id, rule_object_id),
                ).fetchone()
                if rule_object_id is not None
                else None
            )
            if rule_object_id is not None and (
                not obj or str(obj["object_kind"]) not in {"magic_item", "other"}
            ):
                raise ValueError(
                    "rule_object_id must identify an authored magic_item or other object"
                )
            for action in actions.values():
                row = db.execute(
                    """SELECT object_id FROM rule_activities
                       WHERE campaign_id=? AND id=? AND enabled=1""",
                    (campaign_id, action["activity_id"]),
                ).fetchone()
                if not row or str(row["object_id"] or "") != rule_object_id:
                    raise ValueError(
                        "each use activity must be enabled and owned by rule_object_id"
                    )
            for action in maintenance.values():
                for material_id in action["material_costs"]:
                    if not db.execute(
                        "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                        (campaign_id, material_id),
                    ).fetchone():
                        raise KeyError(f"unknown maintenance material: {material_id}")
            db.execute(
                """INSERT INTO equipment_item_profiles(
                       campaign_id,item_id,rule_object_id,required_body_tags_json,
                       forbidden_body_tags_json,slot_requirements_json,
                       manipulator_requirements_json,use_actions_json,maintenance_actions_json,
                       charge_capacity,durability_max,enabled,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,item_id) DO UPDATE SET
                       rule_object_id=excluded.rule_object_id,
                       required_body_tags_json=excluded.required_body_tags_json,
                       forbidden_body_tags_json=excluded.forbidden_body_tags_json,
                       slot_requirements_json=excluded.slot_requirements_json,
                       manipulator_requirements_json=excluded.manipulator_requirements_json,
                       use_actions_json=excluded.use_actions_json,
                       maintenance_actions_json=excluded.maintenance_actions_json,
                       charge_capacity=excluded.charge_capacity,
                       durability_max=excluded.durability_max,
                       enabled=excluded.enabled,updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    item_id,
                    rule_object_id,
                    self.e._dumps(required),
                    self.e._dumps(forbidden),
                    self.e._dumps(slots),
                    self.e._dumps(manipulators),
                    self.e._dumps(actions),
                    self.e._dumps(maintenance),
                    charge_capacity,
                    durability_max,
                    int(enabled),
                    self.e._now(),
                ),
            )
        return self.get_item_profile(campaign_id, item_id)

    def _decode_profile(self, row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        result = dict(row)
        for key in (
            "required_body_tags",
            "forbidden_body_tags",
            "slot_requirements",
            "manipulator_requirements",
            "use_actions",
            "maintenance_actions",
        ):
            result[key] = self.e._loads(result.pop(f"{key}_json"))
        result["enabled"] = bool(result["enabled"])
        return result

    def get_item_profile(self, campaign_id: str, item_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            row = db.execute(
                "SELECT * FROM equipment_item_profiles WHERE campaign_id=? AND item_id=?",
                (campaign_id, item_id),
            ).fetchone()
        if not row:
            raise KeyError(f"unknown equipment profile: {item_id}")
        return self._decode_profile(row)

    def _profile_db(
        self, db: sqlite3.Connection, campaign_id: str, item_id: str
    ) -> dict[str, Any]:
        row = db.execute(
            """SELECT * FROM equipment_item_profiles
               WHERE campaign_id=? AND item_id=? AND enabled=1""",
            (campaign_id, item_id),
        ).fetchone()
        if not row:
            raise self._runtime_unavailable(field="item_id")
        return self._decode_profile(row)

    def _actor_profile_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> dict[str, Any]:
        # Import lazily so schema installation order remains engine-owned.
        from .item_policies import ItemPolicyKernel

        profile = ItemPolicyKernel(self.e).get_item_actor_profile_db(
            db, campaign_id, actor_kind, actor_id
        )
        if not profile or not bool(profile.get("enabled")):
            raise self._runtime_unavailable()
        return profile

    def _validate_control(
        self,
        *,
        actor_kind: str,
        actor_id: str,
        autonomous: bool,
        public_actor_kind: str | None,
        public_actor_id: str | None,
    ) -> None:
        if not isinstance(autonomous, bool):
            raise TypeError("autonomous must be boolean")
        if actor_kind == "character" and autonomous:
            raise ActionContractError("ACTION_ACTOR_MISMATCH", stage="authorization")
        if public_actor_kind is not None or public_actor_id is not None:
            if (
                public_actor_kind != "character"
                or actor_kind != "character"
                or not public_actor_id
                or actor_id != public_actor_id
                or autonomous
            ):
                raise ActionContractError("ACTION_ACTOR_MISMATCH", stage="authorization")

    @staticmethod
    def _capacity_mapping(value: Any, label: str) -> dict[str, int]:
        if not isinstance(value, Mapping):
            raise ValueError(f"stored {label} must be an object")
        result: dict[str, int] = {}
        for raw_key, raw_count in value.items():
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                raise ValueError(f"stored {label} values must be integers")
            if raw_count < 0:
                raise ValueError(f"stored {label} values must be non-negative")
            result[str(raw_key)] = raw_count
        return result

    def _validate_compatibility(
        self,
        profile: Mapping[str, Any],
        actor_profile: Mapping[str, Any],
    ) -> None:
        body_tags = set(str(tag) for tag in actor_profile.get("body_tags", []))
        required = set(str(tag) for tag in profile["required_body_tags"])
        forbidden = set(str(tag) for tag in profile["forbidden_body_tags"])
        if not required <= body_tags or forbidden & body_tags:
            raise self._runtime_unavailable()
        manipulators = self._capacity_mapping(
            actor_profile.get("manipulators", {}), "manipulators"
        )
        for key, count in profile["manipulator_requirements"].items():
            if manipulators.get(str(key), 0) < int(count):
                raise self._runtime_unavailable()

    def physical_item_balance_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        owner_kind: str,
        owner_id: str,
        item_id: str,
        *,
        exclude_reservation_id: str | None = None,
    ) -> dict[str, float | int]:
        """Return canonical total less bound units and maintenance reservations."""

        quantity = EconomyKernel(self.e)._inventory_qty_db(
            db, campaign_id, owner_kind, owner_id, item_id
        )
        row = db.execute(
            """SELECT COUNT(*) AS n FROM equipment_units
               WHERE campaign_id=? AND owner_kind=? AND owner_id=? AND item_id=?""",
            (campaign_id, owner_kind, owner_id, item_id),
        ).fetchone()
        bound = int(row["n"])
        reserved = self.maintenance_reserved_quantity_db(
            db,
            campaign_id,
            owner_kind,
            owner_id,
            item_id,
            exclude_reservation_id=exclude_reservation_id,
        )
        if quantity + 1e-9 < bound + reserved:
            raise ValueError("canonical inventory is below its committed equipment quantity")
        return {
            "quantity": quantity,
            "bound_units": bound,
            "reserved_quantity": reserved,
            "available": max(0.0, quantity - bound - reserved),
        }

    def maintenance_reserved_quantity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        owner_kind: str,
        owner_id: str,
        item_id: str,
        *,
        exclude_reservation_id: str | None = None,
    ) -> float:
        from .equipment_maintenance import maintenance_reserved_quantity_db

        return maintenance_reserved_quantity_db(
            db,
            campaign_id,
            owner_kind,
            owner_id,
            item_id,
            exclude_reservation_id=exclude_reservation_id,
        )

    def assert_transferable_quantity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        owner_kind: str,
        owner_id: str,
        item_id: str,
        quantity: float,
    ) -> dict[str, float | int]:
        if isinstance(quantity, bool):
            raise TypeError("transfer quantity must be finite numeric data")
        amount = float(quantity)
        if not math.isfinite(amount) or amount < 0:
            raise ValueError("transfer quantity must be finite and non-negative")
        balance = self.physical_item_balance_db(
            db, campaign_id, owner_kind, owner_id, item_id
        )
        if amount > float(balance["available"]) + 1e-9:
            raise ValueError("inventory quantity is bound to equipment units")
        return balance

    def transfer_bound_unit_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        unit_id: str,
        *,
        from_owner_kind: str,
        from_owner_id: str,
        to_owner_kind: str,
        to_owner_id: str,
    ) -> dict[str, Any]:
        """Move one unequipped unit with its persistent state inside a caller write.

        Logistics owns authorization and its receipt.  This adapter owns the
        atomic quantity/state move so charges and durability cannot be reset by
        deleting and lazily rebinding the unit.
        """

        unit_id = self.e._clean_id(unit_id)
        economy = EconomyKernel(self.e)
        economy._validate_owner_db(db, campaign_id, from_owner_kind, from_owner_id)
        economy._validate_owner_db(db, campaign_id, to_owner_kind, to_owner_id)
        unit = self._unit_db(db, campaign_id, unit_id)
        if (
            not unit
            or unit["owner_kind"] != from_owner_kind
            or unit["owner_id"] != from_owner_id
            or unit["equipped"]
        ):
            raise ValueError("bound equipment unit is unavailable for transfer")
        from .equipment_maintenance import EquipmentMaintenanceKernel

        if EquipmentMaintenanceKernel(self.e).unit_locked_db(db, campaign_id, unit_id):
            raise ValueError("bound equipment unit is committed to maintenance")
        self.physical_item_balance_db(
            db, campaign_id, from_owner_kind, from_owner_id, unit["item_id"]
        )
        # Credit first while the unit remains source-bound, then move the
        # binding, then debit.  This ordering also composes with quantity guards.
        economy._adjust_inventory_db(
            db, campaign_id, to_owner_kind, to_owner_id, unit["item_id"], 1.0
        )
        db.execute(
            """UPDATE equipment_units SET owner_kind=?,owner_id=?,updated_at=?
               WHERE campaign_id=? AND unit_id=?""",
            (to_owner_kind, to_owner_id, self.e._now(), campaign_id, unit_id),
        )
        economy._adjust_inventory_db(
            db, campaign_id, from_owner_kind, from_owner_id, unit["item_id"], -1.0
        )
        return {
            "unit_id": unit_id,
            "item_id": unit["item_id"],
            "from_owner_kind": from_owner_kind,
            "from_owner_id": from_owner_id,
            "to_owner_kind": to_owner_kind,
            "to_owner_id": to_owner_id,
            "charges_remaining": unit["charges_remaining"],
            "durability_remaining": unit["durability_remaining"],
        }

    def _unit_db(
        self, db: sqlite3.Connection, campaign_id: str, unit_id: str
    ) -> dict[str, Any] | None:
        row = db.execute(
            "SELECT * FROM equipment_units WHERE campaign_id=? AND unit_id=?",
            (campaign_id, unit_id),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["equipped"] = bool(result["equipped"])
        result["slots"] = self.e._loads(result.pop("slots_json"))
        result["state"] = self.e._loads(result.pop("state_json"))
        return result

    def _new_unit_id(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        item_id: str,
        request_id: str,
    ) -> str:
        token = hashlib.sha256(
            f"{campaign_id}:{actor_kind}:{actor_id}:{item_id}:{request_id}".encode()
        ).hexdigest()[:24]
        return f"equipment.unit.{token}"

    def _bind_unit_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        item_id: str,
        request_id: str,
        profile: Mapping[str, Any],
        unit_id: str | None,
    ) -> tuple[dict[str, Any], bool]:
        chosen = self.e._clean_id(unit_id) if unit_id else self._new_unit_id(
            campaign_id, actor_kind, actor_id, item_id, request_id
        )
        existing = self._unit_db(db, campaign_id, chosen)
        if existing:
            if (
                existing["owner_kind"] != actor_kind
                or existing["owner_id"] != actor_id
                or existing["item_id"] != item_id
            ):
                raise self._runtime_unavailable(field="unit_id")
            return existing, False
        balance = self.physical_item_balance_db(
            db, campaign_id, actor_kind, actor_id, item_id
        )
        if float(balance["available"]) < 1.0 - 1e-9:
            raise self._runtime_unavailable(field="item_id")
        now = self.e._now()
        db.execute(
            """INSERT INTO equipment_units(
                   campaign_id,unit_id,owner_kind,owner_id,item_id,equipped,slots_json,
                   charges_remaining,durability_remaining,state_json,created_at,updated_at)
               VALUES(?,?,?,?,?,0,'{}',?,?, '{}',?,?)""",
            (
                campaign_id,
                chosen,
                actor_kind,
                actor_id,
                item_id,
                profile["charge_capacity"],
                profile["durability_max"],
                now,
                now,
            ),
        )
        created = self._unit_db(db, campaign_id, chosen)
        assert created is not None
        return created, True

    def _receipt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        request_id: str,
        request_digest: str,
    ) -> dict[str, Any] | None:
        row = db.execute(
            """SELECT request_digest,result_json FROM equipment_receipts
               WHERE campaign_id=? AND request_id=?""",
            (campaign_id, request_id),
        ).fetchone()
        if not row:
            return None
        if row["request_digest"] != request_digest:
            raise ActionContractError(
                "ACTION_IDEMPOTENCY_CONFLICT", stage="revision"
            )
        result = self.e._loads(row["result_json"])
        return {**result, "idempotent_replay": True}

    def _save_receipt_db(
        self,
        db: sqlite3.Connection,
        *,
        campaign_id: str,
        request_id: str,
        request_digest: str,
        operation: str,
        actor_kind: str,
        actor_id: str,
        revision: int,
        result: Mapping[str, Any],
    ) -> None:
        db.execute(
            """INSERT INTO equipment_receipts(
                   campaign_id,request_id,request_digest,operation,actor_kind,actor_id,
                   revision,result_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                request_id,
                request_digest,
                operation,
                actor_kind,
                actor_id,
                revision,
                self.e._dumps(dict(result)),
                self.e._now(),
            ),
        )

    def _occupied_slots_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        exclude_unit_id: str | None = None,
    ) -> dict[str, int]:
        sql = """SELECT unit_id,slots_json FROM equipment_units
                 WHERE campaign_id=? AND owner_kind=? AND owner_id=? AND equipped=1"""
        used: dict[str, int] = {}
        for row in db.execute(sql, (campaign_id, actor_kind, actor_id)).fetchall():
            if exclude_unit_id and row["unit_id"] == exclude_unit_id:
                continue
            slots = self._capacity_mapping(self.e._loads(row["slots_json"]), "slots")
            for key, count in slots.items():
                used[key] = used.get(key, 0) + count
        return used

    def _assert_slots_available_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        requirements: Mapping[str, int],
        actor_profile: Mapping[str, Any],
        *,
        exclude_unit_id: str | None = None,
    ) -> None:
        capacities = self._capacity_mapping(
            actor_profile.get("slot_capacities", {}), "slot_capacities"
        )
        used = self._occupied_slots_db(
            db,
            campaign_id,
            actor_kind,
            actor_id,
            exclude_unit_id=exclude_unit_id,
        )
        for key, amount in requirements.items():
            if used.get(key, 0) + int(amount) > capacities.get(key, 0):
                raise self._runtime_unavailable()

    def _policy_replacements_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        requirements: Mapping[str, int],
        actor_profile: Mapping[str, Any],
        *,
        new_priority: int,
    ) -> list[str] | None:
        """Find the smallest deterministic lower-priority policy set to remove."""

        capacities = self._capacity_mapping(
            actor_profile.get("slot_capacities", {}), "slot_capacities"
        )
        used = self._occupied_slots_db(db, campaign_id, "npc", npc_id)

        def fits() -> bool:
            return all(
                used.get(key, 0) + int(amount) <= capacities.get(key, 0)
                for key, amount in requirements.items()
            )

        if fits():
            return []
        removable: list[tuple[int, str, dict[str, int]]] = []
        rows = db.execute(
            """SELECT unit_id,slots_json,state_json FROM equipment_units
               WHERE campaign_id=? AND owner_kind='npc' AND owner_id=?
                 AND equipped=1 ORDER BY unit_id""",
            (campaign_id, npc_id),
        ).fetchall()
        for row in rows:
            state = self.e._loads(row["state_json"] or "{}")
            if not isinstance(state, dict) or not state.get("loadout_policy_id"):
                continue
            priority = state.get("loadout_priority")
            if isinstance(priority, bool) or not isinstance(priority, int):
                continue
            if priority >= new_priority:
                continue
            removable.append(
                (
                    priority,
                    str(row["unit_id"]),
                    self._capacity_mapping(self.e._loads(row["slots_json"]), "slots"),
                )
            )
        removed: list[str] = []
        for _, unit_id, slots in sorted(removable, key=lambda item: (item[0], item[1])):
            for key, amount in slots.items():
                used[key] = max(0, used.get(key, 0) - amount)
            removed.append(unit_id)
            if fits():
                return removed
        return None

    def _assert_out_of_combat_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> None:
        actor_ref = (actor_kind, actor_id)
        for row in db.execute(
            """SELECT participants_json FROM combats
               WHERE campaign_id=? AND status='active'""",
            (campaign_id,),
        ).fetchall():
            participants = {
                (str(item.get("kind") or ""), str(item.get("id") or ""))
                for item in self.e._loads(row["participants_json"] or "[]")
                if isinstance(item, dict)
            }
            if actor_ref in participants:
                raise ActionContractError(
                    "EQUIPMENT_COMBAT_ACTION_UNSUPPORTED", stage="feasibility"
                )

    def _request_material(
        self, operation: str, campaign_id: str, actor_kind: str, actor_id: str, **data: Any
    ) -> dict[str, Any]:
        return {
            "contract": EQUIPMENT_SCHEMA_VERSION,
            "operation": operation,
            "campaign_id": campaign_id,
            "actor_kind": actor_kind,
            "actor_id": actor_id,
            **data,
        }

    def equip(
        self,
        campaign_id: str,
        request_id: str,
        actor_kind: str,
        actor_id: str,
        item_id: str,
        *,
        unit_id: str | None = None,
        autonomous: bool = False,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = self._actor_kind(actor_kind)
        actor_id = self.e._clean_id(actor_id)
        item_id = self.e._clean_id(item_id)
        unit_id = self.e._clean_id(unit_id) if unit_id is not None else None
        self._validate_control(
            actor_kind=actor_kind,
            actor_id=actor_id,
            autonomous=autonomous,
            public_actor_kind=public_actor_kind,
            public_actor_id=public_actor_id,
        )
        material = self._request_material(
            "equip", campaign_id, actor_kind, actor_id, item_id=item_id, unit_id=unit_id
        )
        request_digest = _digest(material)
        with self.e._write_db() as db:
            prior = self._receipt_db(db, campaign_id, request_id, request_digest)
            if prior:
                return prior
            actor = self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
            if str(actor.get("status", "alive")) != "alive" or int(actor.get("hp", 0)) <= 0:
                raise self._runtime_unavailable()
            self._assert_out_of_combat_db(db, campaign_id, actor_kind, actor_id)
            profile = self._profile_db(db, campaign_id, item_id)
            if not profile["slot_requirements"]:
                raise self._runtime_unavailable(field="item_id")
            actor_profile = self._actor_profile_db(db, campaign_id, actor_kind, actor_id)
            self._validate_compatibility(profile, actor_profile)
            unit, created = self._bind_unit_db(
                db,
                campaign_id,
                actor_kind,
                actor_id,
                item_id,
                request_id,
                profile,
                unit_id,
            )
            from .equipment_maintenance import EquipmentMaintenanceKernel

            if EquipmentMaintenanceKernel(self.e).unit_locked_db(
                db, campaign_id, unit["unit_id"]
            ):
                raise self._runtime_unavailable(field="unit_id")
            if unit["equipped"]:
                raise self._runtime_unavailable(field="unit_id")
            self._assert_slots_available_db(
                db,
                campaign_id,
                actor_kind,
                actor_id,
                profile["slot_requirements"],
                actor_profile,
                exclude_unit_id=unit["unit_id"],
            )
            db.execute(
                """UPDATE equipment_units SET equipped=1,slots_json=?,updated_at=?
                   WHERE campaign_id=? AND unit_id=?""",
                (
                    self.e._dumps(profile["slot_requirements"]),
                    self.e._now(),
                    campaign_id,
                    unit["unit_id"],
                ),
            )
            revision = self.e._next_revision(db, campaign_id)
            payload = {
                "operation": "equip",
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "item_id": item_id,
                "unit_id": unit["unit_id"],
                "slots": profile["slot_requirements"],
            }
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "equipment_equipped",
                f"{actor['name']} equipped an item",
                region=actor.get("location"),
                actor_id=actor_id,
                payload=payload,
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind=actor_kind,
                principal_id=actor_id,
            )
            result = {
                "campaign_id": campaign_id,
                "revision": revision,
                **payload,
                "unit_created": created,
                "idempotent_replay": False,
            }
            self._save_receipt_db(
                db,
                campaign_id=campaign_id,
                request_id=request_id,
                request_digest=request_digest,
                operation="equip",
                actor_kind=actor_kind,
                actor_id=actor_id,
                revision=revision,
                result=result,
            )
            return result

    def unequip(
        self,
        campaign_id: str,
        request_id: str,
        actor_kind: str,
        actor_id: str,
        unit_id: str,
        *,
        autonomous: bool = False,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = self._actor_kind(actor_kind)
        actor_id = self.e._clean_id(actor_id)
        unit_id = self.e._clean_id(unit_id)
        self._validate_control(
            actor_kind=actor_kind,
            actor_id=actor_id,
            autonomous=autonomous,
            public_actor_kind=public_actor_kind,
            public_actor_id=public_actor_id,
        )
        material = self._request_material(
            "unequip", campaign_id, actor_kind, actor_id, unit_id=unit_id
        )
        request_digest = _digest(material)
        with self.e._write_db() as db:
            prior = self._receipt_db(db, campaign_id, request_id, request_digest)
            if prior:
                return prior
            actor = self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
            self._assert_out_of_combat_db(db, campaign_id, actor_kind, actor_id)
            unit = self._unit_db(db, campaign_id, unit_id)
            if (
                not unit
                or unit["owner_kind"] != actor_kind
                or unit["owner_id"] != actor_id
                or not unit["equipped"]
            ):
                raise self._runtime_unavailable(field="unit_id")
            self.physical_item_balance_db(
                db, campaign_id, actor_kind, actor_id, unit["item_id"]
            )
            db.execute(
                """UPDATE equipment_units SET equipped=0,slots_json='{}',updated_at=?
                   WHERE campaign_id=? AND unit_id=?""",
                (self.e._now(), campaign_id, unit_id),
            )
            revision = self.e._next_revision(db, campaign_id)
            payload = {
                "operation": "unequip",
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "item_id": unit["item_id"],
                "unit_id": unit_id,
            }
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "equipment_unequipped",
                f"{actor['name']} unequipped an item",
                region=actor.get("location"),
                actor_id=actor_id,
                payload=payload,
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind=actor_kind,
                principal_id=actor_id,
            )
            result = {
                "campaign_id": campaign_id,
                "revision": revision,
                **payload,
                "idempotent_replay": False,
            }
            self._save_receipt_db(
                db,
                campaign_id=campaign_id,
                request_id=request_id,
                request_digest=request_digest,
                operation="unequip",
                actor_kind=actor_kind,
                actor_id=actor_id,
                revision=revision,
                result=result,
            )
            return result

    def use_item(
        self,
        campaign_id: str,
        request_id: str,
        actor_kind: str,
        actor_id: str,
        item_id: str,
        use_action: str,
        *,
        unit_id: str | None = None,
        targets: Sequence[dict[str, str]] = (),
        combat_id: str | None = None,
        center: dict[str, Any] | None = None,
        autonomous: bool = False,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        request_id = _bounded_id(request_id, "request_id")
        actor_kind = self._actor_kind(actor_kind)
        actor_id = self.e._clean_id(actor_id)
        item_id = self.e._clean_id(item_id)
        use_action = _bounded_id(use_action, "use_action")
        unit_id = self.e._clean_id(unit_id) if unit_id is not None else None
        self._validate_control(
            actor_kind=actor_kind,
            actor_id=actor_id,
            autonomous=autonomous,
            public_actor_kind=public_actor_kind,
            public_actor_id=public_actor_id,
        )
        clean_targets = [
            {"kind": self._actor_kind(target["kind"]), "id": self.e._clean_id(target["id"])}
            for target in targets
        ]
        material = self._request_material(
            "use",
            campaign_id,
            actor_kind,
            actor_id,
            item_id=item_id,
            unit_id=unit_id,
            use_action=use_action,
            targets=clean_targets,
            combat_id=combat_id,
            center=center,
        )
        request_digest = _digest(material)
        with self.e._write_db() as db:
            prior = self._receipt_db(db, campaign_id, request_id, request_digest)
            if prior:
                return prior
            actor = self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
            if str(actor.get("status", "alive")) != "alive" or int(actor.get("hp", 0)) <= 0:
                raise self._runtime_unavailable()
            profile = self._profile_db(db, campaign_id, item_id)
            actor_profile = self._actor_profile_db(db, campaign_id, actor_kind, actor_id)
            self._validate_compatibility(profile, actor_profile)
            action = profile["use_actions"].get(use_action)
            if not action:
                raise self._runtime_unavailable(field="use_action")
            unit, created = self._bind_unit_db(
                db,
                campaign_id,
                actor_kind,
                actor_id,
                item_id,
                request_id,
                profile,
                unit_id,
            )
            from .equipment_maintenance import EquipmentMaintenanceKernel

            if EquipmentMaintenanceKernel(self.e).unit_locked_db(
                db, campaign_id, unit["unit_id"]
            ):
                raise self._runtime_unavailable(field="unit_id")
            if action["requires_equipped"] and not unit["equipped"]:
                raise self._runtime_unavailable(field="unit_id")
            if unit["equipped"]:
                self._assert_slots_available_db(
                    db,
                    campaign_id,
                    actor_kind,
                    actor_id,
                    profile["slot_requirements"],
                    actor_profile,
                    exclude_unit_id=unit["unit_id"],
                )
            charge_cost = int(action["charge_cost"])
            durability_cost = int(action["durability_cost"])
            charges = unit["charges_remaining"]
            durability = unit["durability_remaining"]
            if charge_cost and (charges is None or int(charges) < charge_cost):
                raise self._runtime_unavailable(field="unit_id")
            if durability_cost and (
                durability is None or int(durability) < durability_cost
            ):
                raise self._runtime_unavailable(field="unit_id")

            rules_result = RulesKernel(self.e).resolve_item_activity_db(
                db,
                campaign_id,
                action["activity_id"],
                actor_kind,
                actor_id,
                item_object_id=profile["rule_object_id"],
                targets=clean_targets,
                combat_id=combat_id,
                center=center,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
            revision = int(rules_result["revision"])
            consumed = bool(action["consume_unit"])
            if consumed:
                db.execute(
                    "DELETE FROM equipment_units WHERE campaign_id=? AND unit_id=?",
                    (campaign_id, unit["unit_id"]),
                )
                EconomyKernel(self.e)._adjust_inventory_db(
                    db, campaign_id, actor_kind, actor_id, item_id, -1.0
                )
                remaining_charges = None
                remaining_durability = None
            else:
                remaining_charges = (
                    int(charges) - charge_cost if charges is not None else None
                )
                remaining_durability = (
                    int(durability) - durability_cost
                    if durability is not None
                    else None
                )
                db.execute(
                    """UPDATE equipment_units
                       SET charges_remaining=?,durability_remaining=?,updated_at=?
                       WHERE campaign_id=? AND unit_id=?""",
                    (
                        remaining_charges,
                        remaining_durability,
                        self.e._now(),
                        campaign_id,
                        unit["unit_id"],
                    ),
                )
            payload = {
                "operation": "use",
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "item_id": item_id,
                "unit_id": unit["unit_id"],
                "use_action": use_action,
                "consumed": consumed,
                "charges_remaining": remaining_charges,
                "durability_remaining": remaining_durability,
            }
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "equipment_item_used",
                f"{actor['name']} used an item",
                region=actor.get("location"),
                actor_id=actor_id,
                payload=payload,
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind=actor_kind,
                principal_id=actor_id,
            )
            result = {
                "campaign_id": campaign_id,
                "revision": revision,
                **payload,
                "unit_created": created,
                "rules": rules_result,
                "idempotent_replay": False,
            }
            self._save_receipt_db(
                db,
                campaign_id=campaign_id,
                request_id=request_id,
                request_digest=request_digest,
                operation="use",
                actor_kind=actor_kind,
                actor_id=actor_id,
                revision=revision,
                result=result,
            )
            return result

    def configure_loadout_policy(
        self,
        campaign_id: str,
        policy_id: str,
        npc_id: str,
        *,
        candidates: Sequence[Mapping[str, Any]],
        cadence_days: int = 1,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Persist an explicit, deterministic NPC-only loadout preference."""

        campaign_id = self.e._clean_id(campaign_id)
        policy_id = self.e._clean_id(policy_id)
        npc_id = self.e._clean_id(npc_id)
        if isinstance(candidates, (str, bytes)) or not isinstance(candidates, Sequence):
            raise TypeError("candidates must be a list")
        if not 1 <= len(candidates) <= MAX_LOADOUT_CANDIDATES:
            raise ValueError(
                f"candidates must contain 1-{MAX_LOADOUT_CANDIDATES} entries"
            )
        if isinstance(cadence_days, bool) or not isinstance(cadence_days, int):
            raise TypeError("cadence_days must be an integer")
        if not 1 <= cadence_days <= 31:
            raise ValueError("cadence_days must be 1..31")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(candidates):
            if not isinstance(raw, Mapping) or set(raw) != {"item_id", "priority"}:
                raise ValueError(
                    f"candidates[{index}] must contain exactly item_id and priority"
                )
            priority = raw["priority"]
            if isinstance(priority, bool) or not isinstance(priority, int):
                raise TypeError(f"candidates[{index}].priority must be an integer")
            if not -1_000_000 <= priority <= 1_000_000:
                raise ValueError(f"candidates[{index}].priority is out of range")
            normalized.append(
                {
                    "item_id": self.e._clean_id(str(raw["item_id"])),
                    "priority": priority,
                }
            )
        if len({row["item_id"] for row in normalized}) != len(normalized):
            raise ValueError("loadout candidate item_id values must be unique")
        normalized.sort(key=lambda row: (-row["priority"], row["item_id"]))
        material = {
            "contract": EQUIPMENT_SCHEMA_VERSION,
            "id": policy_id,
            "npc_id": npc_id,
            "candidates": normalized,
            "cadence_days": cadence_days,
        }
        policy_digest = _digest(material)
        with self.e._write_db() as db:
            npc = db.execute(
                "SELECT 1 FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone()
            if not npc:
                raise KeyError(f"unknown npc: {npc_id}")
            if not self._actor_profile_db(db, campaign_id, "npc", npc_id):
                raise ValueError("NPC loadout policy requires an item actor profile")
            for candidate in normalized:
                self._profile_db(db, campaign_id, candidate["item_id"])
            existing = db.execute(
                """SELECT * FROM equipment_loadout_policies
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, policy_id),
            ).fetchone()
            if (
                existing
                and existing["policy_digest"] == policy_digest
                and bool(existing["enabled"]) == enabled
            ):
                return self._decode_loadout_policy(existing)
            campaign = db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if not campaign:
                raise KeyError(f"unknown campaign: {campaign_id}")
            now = self.e._now()
            due = (_utc(str(campaign["world_time"])) + timedelta(days=cadence_days)).isoformat()
            db.execute(
                """INSERT INTO equipment_loadout_policies(
                       campaign_id,id,npc_id,candidates_json,cadence_days,
                       next_due_world_time,enabled,policy_digest,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET
                       npc_id=excluded.npc_id,candidates_json=excluded.candidates_json,
                       cadence_days=excluded.cadence_days,
                       next_due_world_time=excluded.next_due_world_time,
                       enabled=excluded.enabled,policy_digest=excluded.policy_digest,
                       updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    policy_id,
                    npc_id,
                    self.e._dumps(normalized),
                    cadence_days,
                    due,
                    int(enabled),
                    policy_digest,
                    now,
                    now,
                ),
            )
            return self._decode_loadout_policy(
                db.execute(
                    """SELECT * FROM equipment_loadout_policies
                       WHERE campaign_id=? AND id=?""",
                    (campaign_id, policy_id),
                ).fetchone()
            )

    def _decode_loadout_policy(
        self, row: sqlite3.Row | Mapping[str, Any]
    ) -> dict[str, Any]:
        result = dict(row)
        result["candidates"] = self.e._loads(result.pop("candidates_json"))
        result["enabled"] = bool(result["enabled"])
        expected = _digest(
            {
                "contract": EQUIPMENT_SCHEMA_VERSION,
                "id": result["id"],
                "npc_id": result["npc_id"],
                "candidates": result["candidates"],
                "cadence_days": int(result["cadence_days"]),
            }
        )
        if expected != str(result["policy_digest"]):
            raise ValueError("stored equipment loadout policy integrity mismatch")
        return result

    def has_autonomous_activity_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> bool:
        return bool(
            db.execute(
                """SELECT 1 FROM equipment_loadout_policies
                   WHERE campaign_id=? AND enabled=1 LIMIT 1""",
                (campaign_id,),
            ).fetchone()
        )

    def next_autonomous_boundary_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: datetime,
        end: datetime,
    ) -> datetime | None:
        row = db.execute(
            """SELECT MIN(next_due_world_time) AS due
               FROM equipment_loadout_policies
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?""",
            (campaign_id, _utc(end).isoformat()),
        ).fetchone()
        if not row or not row["due"]:
            return None
        due = _utc(str(row["due"]))
        if due <= _utc(start):
            raise ValueError("EQUIPMENT_POLICY_OVERDUE_REQUIRES_RECONCILIATION")
        return due

    def step_autonomous_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        start: datetime,
        end: datetime,
    ) -> dict[str, Any]:
        """Fill compatible empty NPC loadout slots at due world-time boundaries.

        Existing equipment is never displaced and players are never inspected.
        The caller owns the world transaction, revision, and clock advancement.
        """

        start_utc, end_utc = _utc(start), _utc(end)
        rows = db.execute(
            """SELECT * FROM equipment_loadout_policies
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?
               ORDER BY next_due_world_time,id LIMIT ?""",
            (
                campaign_id,
                end_utc.isoformat(),
                MAX_LOADOUT_POLICIES_PER_BOUNDARY + 1,
            ),
        ).fetchall()
        truncated = len(rows) > MAX_LOADOUT_POLICIES_PER_BOUNDARY
        equipped: list[dict[str, Any]] = []
        blocked: list[dict[str, str]] = []
        for row in rows[:MAX_LOADOUT_POLICIES_PER_BOUNDARY]:
            policy = self._decode_loadout_policy(row)
            npc_id = str(policy["npc_id"])
            actor = db.execute(
                "SELECT * FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone()
            due = _utc(str(policy["next_due_world_time"]))
            cadence = int(policy["cadence_days"])
            elapsed = max(0, (end_utc.date() - due.date()).days)
            jumps = elapsed // cadence + 1
            next_due = due + timedelta(days=jumps * cadence)
            db.execute(
                """UPDATE equipment_loadout_policies
                   SET next_due_world_time=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (next_due.isoformat(), self.e._now(), campaign_id, policy["id"]),
            )
            if (
                not actor
                or str(actor["status"]) != "alive"
                or int(actor["hp"]) <= 0
            ):
                blocked.append({"policy_id": policy["id"], "code": "actor_unavailable"})
                continue
            try:
                self._assert_out_of_combat_db(db, campaign_id, "npc", npc_id)
                actor_profile = self._actor_profile_db(db, campaign_id, "npc", npc_id)
            except (ActionContractError, KeyError, TypeError, ValueError):
                blocked.append({"policy_id": policy["id"], "code": "profile_unavailable"})
                continue
            for candidate in policy["candidates"]:
                item_id = str(candidate["item_id"])
                already = db.execute(
                    """SELECT 1 FROM equipment_units
                       WHERE campaign_id=? AND owner_kind='npc' AND owner_id=?
                         AND item_id=? AND equipped=1""",
                    (campaign_id, npc_id, item_id),
                ).fetchone()
                if already:
                    continue
                material = self._request_material(
                    "equip",
                    campaign_id,
                    "npc",
                    npc_id,
                    item_id=item_id,
                    unit_id=None,
                    loadout_policy_id=policy["id"],
                    due=due.isoformat(),
                )
                request_id = f"loadout:{_digest(material)[:40]}"
                request_digest = _digest(material)
                try:
                    prior = self._receipt_db(
                        db, campaign_id, request_id, request_digest
                    )
                    if prior:
                        continue
                    profile = self._profile_db(db, campaign_id, item_id)
                    if not profile["slot_requirements"]:
                        continue
                    self._validate_compatibility(profile, actor_profile)
                    balance = self.physical_item_balance_db(
                        db, campaign_id, "npc", npc_id, item_id
                    )
                    if float(balance["available"]) < 1.0 - 1e-9:
                        continue
                    replacements = self._policy_replacements_db(
                        db,
                        campaign_id,
                        npc_id,
                        profile["slot_requirements"],
                        actor_profile,
                        new_priority=int(candidate["priority"]),
                    )
                    if replacements is None:
                        continue
                    unit, created = self._bind_unit_db(
                        db,
                        campaign_id,
                        "npc",
                        npc_id,
                        item_id,
                        request_id,
                        profile,
                        None,
                    )
                    if replacements:
                        placeholders = ",".join("?" for _ in replacements)
                        db.execute(
                            f"""UPDATE equipment_units
                                SET equipped=0,slots_json='{{}}',updated_at=?
                                WHERE campaign_id=? AND unit_id IN ({placeholders})""",
                            (self.e._now(), campaign_id, *replacements),
                        )
                    db.execute(
                        """UPDATE equipment_units
                           SET equipped=1,slots_json=?,state_json=?,updated_at=?
                           WHERE campaign_id=? AND unit_id=?""",
                        (
                            self.e._dumps(profile["slot_requirements"]),
                            self.e._dumps(
                                {
                                    "loadout_policy_id": policy["id"],
                                    "loadout_priority": int(candidate["priority"]),
                                }
                            ),
                            self.e._now(),
                            campaign_id,
                            unit["unit_id"],
                        ),
                    )
                except (ActionContractError, KeyError, TypeError, ValueError):
                    continue
                payload = {
                    "operation": "equip",
                    "actor_kind": "npc",
                    "actor_id": npc_id,
                    "item_id": item_id,
                    "unit_id": unit["unit_id"],
                    "slots": profile["slot_requirements"],
                    "loadout_policy_id": policy["id"],
                    "replaced_unit_ids": replacements,
                }
                self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    "equipment_equipped",
                    f"{actor['name']} equipped an item",
                    region=actor["location"],
                    actor_id=npc_id,
                    payload=payload,
                    world_time_override=max(start_utc, due).isoformat(),
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="npc",
                    principal_id=npc_id,
                )
                result = {
                    "campaign_id": campaign_id,
                    "revision": revision,
                    **payload,
                    "unit_created": created,
                    "idempotent_replay": False,
                }
                self._save_receipt_db(
                    db,
                    campaign_id=campaign_id,
                    request_id=request_id,
                    request_digest=request_digest,
                    operation="equip",
                    actor_kind="npc",
                    actor_id=npc_id,
                    revision=revision,
                    result=result,
                )
                equipped.append(result)
        return {
            "processed": min(len(rows), MAX_LOADOUT_POLICIES_PER_BOUNDARY),
            "equipped": equipped,
            "blocked": blocked,
            "truncated": truncated,
            "cap": MAX_LOADOUT_POLICIES_PER_BOUNDARY,
        }

    def snapshot_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        limit: int = 64,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
        item_matches: Callable[[str, str], bool] | None = None,
        unit_matches: Callable[[str, str], bool] | None = None,
    ) -> dict[str, Any]:
        """Compile one actor's bounded units and truthful usable-item options."""

        actor_kind = self._actor_kind(actor_kind)
        actor_id = self.e._clean_id(actor_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 128:
            raise ValueError("equipment snapshot limit must be 1..128")
        self._validate_control(
            actor_kind=actor_kind, actor_id=actor_id, autonomous=False,
            public_actor_kind=public_actor_kind, public_actor_id=public_actor_id,
        )
        self.e._get_actor_db(db, campaign_id, actor_kind, actor_id)
        visible = PUBLIC_EQUIPMENT_SQL if public_actor_kind else "1"
        unit_rows, units_truncated = _choice_page(db.execute(
            f"""SELECT u.*,p.use_actions_json,p.maintenance_actions_json,d.name
               FROM equipment_units u
               JOIN equipment_item_profiles p
                 ON p.campaign_id=u.campaign_id AND p.item_id=u.item_id
               LEFT JOIN item_defs d
                 ON d.campaign_id=u.campaign_id AND d.id=u.item_id
               LEFT JOIN inventories i ON i.campaign_id=u.campaign_id AND i.item_id=u.item_id
                 AND i.owner_kind=u.owner_kind AND i.owner_id=u.owner_id
               WHERE u.campaign_id=? AND u.owner_kind=? AND u.owner_id=?
                 AND {visible}
                 {"AND p.enabled=1 AND i.qty>0" if public_actor_kind else ""}
                 {"AND u.equipped=1" if unit_matches else ""}
               ORDER BY u.equipped DESC,u.item_id,u.unit_id LIMIT ?""",
            (campaign_id, actor_kind, actor_id, -1 if unit_matches else limit + 1),
        ), limit, "unit_id", unit_matches)
        units = [
            {
                "unit_id": row["unit_id"],
                "item_id": row["item_id"],
                "name": row["name"] or row["item_id"],
                "equipped": bool(row["equipped"]),
                "slots": self.e._loads(row["slots_json"]),
                "charges_remaining": row["charges_remaining"],
                "durability_remaining": row["durability_remaining"],
                "use_actions": sorted(self.e._loads(row["use_actions_json"])),
                "maintenance_actions": sorted(
                    self.e._loads(row["maintenance_actions_json"])
                ),
            }
            for row in unit_rows
        ]
        try:
            actor_profile = self._actor_profile_db(
                db, campaign_id, actor_kind, actor_id
            )
        except ActionContractError:
            actor_profile = None
        option_rows, options_truncated = _choice_page(db.execute(
            f"""SELECT i.item_id,i.qty,d.name,p.*
               FROM inventories i
               JOIN equipment_item_profiles p
                 ON p.campaign_id=i.campaign_id AND p.item_id=i.item_id
               LEFT JOIN item_defs d
                 ON d.campaign_id=i.campaign_id AND d.id=i.item_id
               WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=?
                 AND i.qty>0 AND p.enabled=1 AND {visible}
               ORDER BY i.item_id LIMIT ?""",
            (campaign_id, actor_kind, actor_id, -1 if item_matches else limit + 1),
        ), limit, "item_id", item_matches)
        options: list[dict[str, Any]] = []
        for row in option_rows:
            if actor_profile is None:
                break
            profile = self._decode_profile(row)
            try:
                self._validate_compatibility(profile, actor_profile)
            except (ActionContractError, TypeError, ValueError):
                continue
            balance = self.physical_item_balance_db(
                db, campaign_id, actor_kind, actor_id, row["item_id"]
            )
            can_equip = bool(profile["slot_requirements"])
            if can_equip:
                try:
                    self._assert_slots_available_db(
                        db,
                        campaign_id,
                        actor_kind,
                        actor_id,
                        profile["slot_requirements"],
                        actor_profile,
                    )
                except ActionContractError:
                    can_equip = False
            reusable_rows = db.execute(
                """SELECT u.unit_id FROM equipment_units u
                   WHERE u.campaign_id=? AND u.owner_kind=? AND u.owner_id=?
                     AND u.item_id=? AND u.equipped=0
                     AND NOT EXISTS (SELECT 1 FROM equipment_maintenance_jobs j
                         WHERE j.campaign_id=u.campaign_id AND j.unit_id=u.unit_id
                           AND j.status IN ('active','interrupted'))
                   ORDER BY u.unit_id LIMIT 5""",
                (campaign_id, actor_kind, actor_id, row["item_id"]),
            ).fetchall()
            reusable_unit_ids = [str(unit["unit_id"]) for unit in reusable_rows[:4]]
            can_equip = can_equip and (bool(reusable_unit_ids) or float(balance["available"]) >= 1.0 - 1e-9)
            options.append(
                {
                    "item_id": row["item_id"],
                    "name": row["name"] or row["item_id"],
                    "inventory_quantity": balance["quantity"],
                    "bound_units": balance["bound_units"],
                    "reserved_quantity": balance["reserved_quantity"],
                    "available_unbound": balance["available"],
                    "can_equip": can_equip,
                    "equip_unit_ids": reusable_unit_ids,
                    "equip_unit_ids_truncated": len(reusable_rows) > 4,
                    "use_actions": sorted(profile["use_actions"]),
                    "maintenance_actions": sorted(profile["maintenance_actions"]),
                    "unit_semantics": {
                        "discrete": True,
                        "state_persists_across_unequip_and_transfer": True,
                        "charge_capacity": profile["charge_capacity"],
                        "durability_max": profile["durability_max"],
                    },
                }
            )
        from .equipment_maintenance import EquipmentMaintenanceKernel

        maintenance = EquipmentMaintenanceKernel(self.e).snapshot_db(
            db,
            campaign_id,
            actor_kind,
            actor_id,
            limit=limit,
            public_actor_kind=public_actor_kind,
            public_actor_id=public_actor_id,
        )
        displayed_unit_ids = [str(unit["unit_id"]) for unit in units]
        locked_units: set[str] = set()
        if displayed_unit_ids:
            placeholders = ",".join("?" for _ in displayed_unit_ids)
            locked_units = {
                str(row["unit_id"])
                for row in db.execute(
                    f"""SELECT unit_id FROM equipment_maintenance_jobs
                        WHERE campaign_id=? AND status IN ('active','interrupted')
                          AND unit_id IN ({placeholders})""",
                    (campaign_id, *displayed_unit_ids),
                ).fetchall()
            }
        for unit in units:
            unit["maintenance_locked"] = unit["unit_id"] in locked_units
        return {
            "contract_version": EQUIPMENT_SCHEMA_VERSION,
            "campaign_id": campaign_id,
            "actor_kind": actor_kind,
            "actor_id": actor_id,
            "profile_available": actor_profile is not None,
            "operations": {
                "equip": {
                    "time_policy": "ACTIVITY_TIME",
                    "minutes": 1,
                    "combat": "unsupported_without_authored_action_economy",
                },
                "unequip": {
                    "time_policy": "ACTIVITY_TIME",
                    "minutes": 1,
                    "combat": "unsupported_without_authored_action_economy",
                },
                "use": {
                    "time_policy": "ACTIVITY_TIME",
                    "combat": "authored_rules_activity",
                },
                "repair": {"time_policy": "NO_TIME", "completion": "scheduled"},
                "recharge": {"time_policy": "NO_TIME", "completion": "scheduled"},
                "cancel_maintenance": {"time_policy": "NO_TIME"},
                "resume_maintenance": {"time_policy": "NO_TIME"},
                "snapshot": {"time_policy": "NO_TIME"},
            },
            "units": units,
            "options": options,
            "maintenance": maintenance,
            "truncated": units_truncated or options_truncated,
            "limit": limit,
        }

    def snapshot(
        self,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
        limit: int = 64,
    ) -> dict[str, Any]:
        """Return only one actor's bounded equipment state and options."""

        actor_kind = self._actor_kind(actor_kind)
        actor_id = self.e._clean_id(actor_id)
        self._validate_control(
            actor_kind=actor_kind,
            actor_id=actor_id,
            autonomous=False,
            public_actor_kind=public_actor_kind,
            public_actor_id=public_actor_id,
        )
        with self.e._db() as db:
            return self.snapshot_db(
                db,
                campaign_id,
                actor_kind,
                actor_id,
                limit=limit,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )

    def dispatch(
        self,
        operation: str,
        campaign_id: str,
        payload: Mapping[str, Any] | None = None,
        *,
        public_actor_kind: str | None = None,
        public_actor_id: str | None = None,
        autonomous: bool = False,
    ) -> Any:
        data = dict(payload or {})
        allowed_fields = {
            "define_item_profile": {
                "item_id",
                "rule_object_id",
                "required_body_tags",
                "forbidden_body_tags",
                "slot_requirements",
                "manipulator_requirements",
                "use_actions",
                "maintenance_actions",
                "charge_capacity",
                "durability_max",
                "enabled",
            },
            "configure_loadout_policy": {
                "policy_id",
                "npc_id",
                "candidates",
                "cadence_days",
                "enabled",
            },
            "equip": {"request_id", "actor_kind", "actor_id", "item_id", "unit_id"},
            "unequip": {"request_id", "actor_kind", "actor_id", "unit_id"},
            "use": {
                "request_id",
                "actor_kind",
                "actor_id",
                "item_id",
                "unit_id",
                "use_action",
                "targets",
                "combat_id",
                "center",
            },
            "repair": {
                "request_id",
                "actor_kind",
                "actor_id",
                "unit_id",
                "service_id",
            },
            "recharge": {
                "request_id",
                "actor_kind",
                "actor_id",
                "unit_id",
                "service_id",
            },
            "cancel_maintenance": {
                "request_id",
                "actor_kind",
                "actor_id",
                "job_id",
            },
            "resume_maintenance": {
                "request_id",
                "actor_kind",
                "actor_id",
                "job_id",
            },
            "snapshot": {"actor_kind", "actor_id"},
        }
        if operation in allowed_fields:
            extra = set(data) - allowed_fields[operation]
            if extra:
                raise TypeError(
                    f"unsupported equipment fields: {', '.join(sorted(extra))}"
                )
        if operation in {"define_item_profile", "configure_loadout_policy"}:
            if public_actor_kind is not None or public_actor_id is not None:
                raise ActionContractError(
                    "ACTION_CAPABILITY_UNAVAILABLE", stage="authorization"
                )
        if operation == "define_item_profile":
            item_id = data.pop("item_id")
            return self.define_item_profile(campaign_id, item_id, **data)
        if operation == "configure_loadout_policy":
            policy_id = data.pop("policy_id")
            npc_id = data.pop("npc_id")
            return self.configure_loadout_policy(
                campaign_id, policy_id, npc_id, **data
            )
        if operation in {"repair", "recharge"}:
            from .equipment_maintenance import EquipmentMaintenanceKernel

            return EquipmentMaintenanceKernel(self.e).start(
                campaign_id,
                data["request_id"],
                data["actor_kind"],
                data["actor_id"],
                data["unit_id"],
                operation,
                data["service_id"],
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
                autonomous=autonomous,
            )
        if operation in {"cancel_maintenance", "resume_maintenance"}:
            from .equipment_maintenance import EquipmentMaintenanceKernel

            method = (
                EquipmentMaintenanceKernel(self.e).cancel
                if operation == "cancel_maintenance"
                else EquipmentMaintenanceKernel(self.e).resume
            )
            return method(
                campaign_id,
                data["request_id"],
                data["actor_kind"],
                data["actor_id"],
                data["job_id"],
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
        if operation == "equip":
            return self.equip(
                campaign_id,
                data["request_id"],
                data["actor_kind"],
                data["actor_id"],
                data["item_id"],
                unit_id=data.get("unit_id"),
                autonomous=autonomous,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
        if operation == "unequip":
            return self.unequip(
                campaign_id,
                data["request_id"],
                data["actor_kind"],
                data["actor_id"],
                data["unit_id"],
                autonomous=autonomous,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
        if operation == "use":
            return self.use_item(
                campaign_id,
                data["request_id"],
                data["actor_kind"],
                data["actor_id"],
                data["item_id"],
                data["use_action"],
                unit_id=data.get("unit_id"),
                targets=data.get("targets", ()),
                combat_id=data.get("combat_id"),
                center=data.get("center"),
                autonomous=autonomous,
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
        if operation == "snapshot":
            return self.snapshot(
                campaign_id,
                data["actor_kind"],
                data["actor_id"],
                public_actor_kind=public_actor_kind,
                public_actor_id=public_actor_id,
            )
        raise ValueError(f"unknown equipment operation: {operation}")
