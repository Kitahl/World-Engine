import math


def _nonnegative(value):
    if type(value) not in (int, float):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def validate_bulk_db(
    engine, db, campaign_id, owner_kind, owner_id, item_id,
    quantity, capacity_l, burden_increases,
) -> float | None:
    """Check prospective occupied volume without changing inventory.

    Disabled capacity and indeterminate unloading totals return None.
    The caller supplies the authoritative burden direction.
    """
    from .item_constraints import ItemConstraintError

    if capacity_l is None:
        return None

    capacity = _nonnegative(capacity_l)
    prospective = _nonnegative(quantity)
    if (
        capacity is None or prospective is None
        or type(burden_increases) is not bool
    ):
        raise ItemConstraintError(
            "ITEM_BULK_INVALID", "Invalid bulk constraint."
        )

    def unknown():
        if burden_increases:
            raise ItemConstraintError(
                "ITEM_BULK_UNKNOWN", "Occupied volume cannot be verified."
            )
        return None

    rows = db.execute(
        """
        WITH prospective(item_id, qty) AS (
            SELECT item_id, qty FROM inventories
            WHERE campaign_id=? AND owner_kind=? AND owner_id=?
              AND item_id<>? AND qty>0
            UNION ALL
            SELECT ?, ? WHERE ?>0
        )
        SELECT p.qty, d.metadata_json
        FROM prospective AS p
        LEFT JOIN item_defs AS d
          ON d.campaign_id=? AND d.id=p.item_id
        """,
        (campaign_id, owner_kind, owner_id, item_id,
         item_id, prospective, prospective, campaign_id),
    )

    volumes = []
    for row in rows:
        qty = _nonnegative(row["qty"])
        raw = row["metadata_json"]
        if qty is None or not isinstance(raw, str):
            return unknown()
        try:
            metadata = engine._loads(raw)
        except (ValueError, TypeError, OverflowError, RecursionError):
            return unknown()
        if not isinstance(metadata, dict):
            return unknown()
        bulk = _nonnegative(metadata.get("bulk_l"))
        if bulk is None:
            return unknown()
        volume = qty * bulk
        if not math.isfinite(volume):
            return unknown()
        volumes.append(volume)

    try:
        total = math.fsum(volumes)
    except (OverflowError, ValueError):
        return unknown()
    if not math.isfinite(total):
        return unknown()
    if burden_increases and total > capacity + 1e-9:
        raise ItemConstraintError(
            "ITEM_BULK_EXCEEDED", "Carrying volume would exceed capacity."
        )
    return total
