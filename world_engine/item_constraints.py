"""Explicit quantity and carrying constraints over the canonical inventories ledger.

This module owns no stock and writes no rows.  Callers validate the proposed
post-write quantity inside their existing transaction, then retain the current
ledger write as the sole quantity mutation.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any


class ItemConstraintError(ValueError):
    """A stable, non-oracular domain feasibility rejection."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _number(value: Any, field: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ItemConstraintError("ITEM_CONSTRAINT_INVALID_QUANTITY", f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result) or result < minimum:
        raise ItemConstraintError("ITEM_CONSTRAINT_INVALID_QUANTITY", f"{field} must be finite and at least {minimum:g}")
    return result


def _metadata_number(metadata: Mapping[str, Any], key: str, item_id: str, *, positive: bool) -> float | None:
    if key not in metadata:
        return None
    value = metadata[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ItemConstraintError("ITEM_CONSTRAINT_ITEM_METADATA_INVALID", f"item {item_id} metadata.{key} must be numeric")
    result = float(value)
    if not math.isfinite(result) or (result <= 0 if positive else result < 0):
        comparison = "positive" if positive else "non-negative"
        raise ItemConstraintError("ITEM_CONSTRAINT_ITEM_METADATA_INVALID", f"item {item_id} metadata.{key} must be finite and {comparison}")
    return result


def _normalized_increment(quantity: float, increment: float) -> float | None:
    """Return an exact authored step, accepting only ULP-scale float residue."""
    try:
        ratio = Decimal(str(quantity)) / Decimal(str(increment))
    except (InvalidOperation, ZeroDivisionError):
        return None
    if ratio == ratio.to_integral_value():
        return float(Decimal(str(increment)) * ratio)
    nearest = int(round(quantity / increment))
    if nearest < 0:
        return None
    exact = float(Decimal(str(increment)) * Decimal(nearest))
    # `0.1 + 0.2` differs from the authored `0.3` by one ULP.  This accepts
    # that representational residue only; it is intentionally not a broad
    # decimal rounding tolerance.
    tolerance = 2.0 * max(math.ulp(quantity), math.ulp(exact))
    return exact if abs(quantity - exact) <= tolerance else None


def _item_metadata_db(engine: Any, db: sqlite3.Connection, campaign_id: str, item_id: str) -> tuple[float | None, float | None]:
    row = db.execute(
        "SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
        (campaign_id, item_id),
    ).fetchone()
    if row is None:
        raise ItemConstraintError("ITEM_CONSTRAINT_ITEM_NOT_AVAILABLE", "item is not available")
    metadata = engine._loads(row["metadata_json"])
    if not isinstance(metadata, Mapping):
        raise ItemConstraintError("ITEM_CONSTRAINT_ITEM_METADATA_INVALID", f"item {item_id} metadata must be an object")
    return (
        _metadata_number(metadata, "unit_increment", item_id, positive=True),
        _metadata_number(metadata, "mass_kg", item_id, positive=False),
    )


def validate_inventory_quantity_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    owner_kind: str,
    owner_id: str,
    item_id: str,
    new_quantity: float,
    *,
    exclude_reservation_id: str | None = None,
) -> dict[str, float | None]:
    """Validate a prospective canonical-ledger quantity without writing it.

    ``unit_increment`` and ``mass_kg`` are optional authored item metadata.
    Unit steps apply wherever they are explicitly authored.  Carrying capacity
    applies only to explicitly profiled character/NPC owners; if enabled, every
    positive inventory row must have an explicit usable mass, so legacy unknown
    weight is never silently counted as zero.
    """
    quantity = _number(new_quantity, "new_quantity")
    if exclude_reservation_id is not None and (not isinstance(exclude_reservation_id, str) or not exclude_reservation_id):
        raise ItemConstraintError("ITEM_CONSTRAINT_INVALID_RESERVATION", "exclude_reservation_id must be a non-empty internal identifier")
    unit_increment, target_mass = _item_metadata_db(engine, db, campaign_id, item_id)
    if unit_increment is not None:
        normalized = _normalized_increment(quantity, unit_increment)
        if normalized is None:
            raise ItemConstraintError(
                "ITEM_CONSTRAINT_UNIT_INCREMENT",
                f"quantity for {item_id} must be a multiple of its authored unit_increment",
            )
        quantity = normalized

    # Equipment remains the canonical interpreter of bound physical units and
    # pending maintenance reservations.  This module only asks for its summary;
    # it never duplicates either reservation table or quantity ledger.
    from .equipment import EquipmentKernel

    physical = EquipmentKernel(engine).physical_item_balance_db(
        db, campaign_id, owner_kind, owner_id, item_id
    )
    bound_units = float(physical.get("bound_units", 0.0))
    reserved_quantity = float(physical.get("reserved_quantity", 0.0))
    if exclude_reservation_id is not None:
        reservation_reader = getattr(EquipmentKernel(engine), "maintenance_reserved_quantity_db", None)
        if reservation_reader is None:
            raise ItemConstraintError("ITEM_CONSTRAINT_RESERVATION_UNAVAILABLE", "maintenance reservation accounting is unavailable")
        reserved_quantity = float(
            reservation_reader(
                db, campaign_id, owner_kind, owner_id, item_id,
                exclude_reservation_id=exclude_reservation_id,
            )
        )
    committed_quantity = bound_units + reserved_quantity
    if owner_kind in {"character", "npc"} and quantity < physical.get("quantity", 0):
        from .property_lifecycle import held_quantity_db
        committed_quantity += held_quantity_db(db, campaign_id, owner_kind, owner_id, item_id)
    if quantity + 1e-9 < committed_quantity:
        raise ItemConstraintError(
            "ITEM_CONSTRAINT_RESERVED_QUANTITY",
            f"inventory quantity cannot fall below {committed_quantity:g} committed units",
        )
    current_quantity = _number(physical.get("quantity", 0.0), "stored inventory quantity")
    burden_increases = quantity > current_quantity + 2.0 * max(math.ulp(quantity), math.ulp(current_quantity))

    capacity: float | None = None
    if owner_kind in {"character", "npc"}:
        from .item_policies import ItemPolicyKernel

        profile = ItemPolicyKernel(engine).get_item_actor_profile_db(
            db, campaign_id, owner_kind, owner_id
        )
        if profile is not None:
            from .item_bulk import validate_bulk_db
            validate_bulk_db(
                engine, db, campaign_id, owner_kind, owner_id, item_id,
                quantity, profile.get("carrying_capacity_l"), burden_increases,
            )
            capacity_value = profile.get("carrying_capacity_kg")
            if capacity_value is not None:
                capacity = _number(capacity_value, "carrying_capacity_kg")
    if capacity is None:
        return {
            "quantity": quantity,
            "unit_increment": unit_increment,
            "mass_kg": target_mass,
            "carrying_capacity_kg": None,
            "carried_mass_kg": None,
            "bound_units": bound_units,
            "reserved_quantity": reserved_quantity,
            "unreserved_quantity": max(0.0, quantity - committed_quantity),
        }

    rows = db.execute(
        """SELECT i.item_id,i.qty,d.metadata_json
             FROM inventories AS i
             LEFT JOIN item_defs AS d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
            WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.qty>0
            ORDER BY i.item_id""",
        (campaign_id, owner_kind, owner_id),
    ).fetchall()
    total = 0.0
    seen_target = False
    for row in rows:
        row_item_id = str(row["item_id"])
        row_quantity = quantity if row_item_id == item_id else _number(row["qty"], "stored inventory quantity")
        seen_target = seen_target or row_item_id == item_id
        if row_quantity <= 0:
            continue
        if row_item_id == item_id:
            mass = target_mass
        elif row["metadata_json"] is None:
            mass = None
        else:
            metadata = engine._loads(row["metadata_json"])
            if not isinstance(metadata, Mapping):
                raise ItemConstraintError("ITEM_CONSTRAINT_WEIGHT_UNKNOWN", f"carrying capacity cannot assess item {row_item_id}")
            mass = _metadata_number(metadata, "mass_kg", row_item_id, positive=False)
        if mass is None:
            if burden_increases:
                raise ItemConstraintError("ITEM_CONSTRAINT_WEIGHT_UNKNOWN", f"carrying capacity cannot assess item {row_item_id}")
            return {
                "quantity": quantity,
                "unit_increment": unit_increment,
                "mass_kg": target_mass,
                "carrying_capacity_kg": capacity,
                "carried_mass_kg": None,
                "bound_units": bound_units,
                "reserved_quantity": reserved_quantity,
                "unreserved_quantity": max(0.0, quantity - committed_quantity),
            }
        total += row_quantity * mass
    if not seen_target and quantity > 0:
        if target_mass is None:
            if burden_increases:
                raise ItemConstraintError("ITEM_CONSTRAINT_WEIGHT_UNKNOWN", f"carrying capacity cannot assess item {item_id}")
            return {
                "quantity": quantity,
                "unit_increment": unit_increment,
                "mass_kg": target_mass,
                "carrying_capacity_kg": capacity,
                "carried_mass_kg": None,
                "bound_units": bound_units,
                "reserved_quantity": reserved_quantity,
                "unreserved_quantity": max(0.0, quantity - committed_quantity),
            }
        total += quantity * target_mass
    if burden_increases and total > capacity + 1e-9:
        raise ItemConstraintError(
            "ITEM_CONSTRAINT_CARRYING_CAPACITY",
            f"carrying capacity exceeded: {total:g}kg is above {capacity:g}kg",
        )
    return {
        "quantity": quantity,
        "unit_increment": unit_increment,
        "mass_kg": target_mass,
        "carrying_capacity_kg": capacity,
        "carried_mass_kg": total,
        "bound_units": bound_units,
        "reserved_quantity": reserved_quantity,
        "unreserved_quantity": max(0.0, quantity - committed_quantity),
    }


__all__ = ["ItemConstraintError", "validate_inventory_quantity_db"]
