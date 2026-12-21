"""Validate and run one batch per stage for a trusted workshop order.

The order owner controls approval, stage transitions, labour, time and payment.
These functions only describe current terms and transform that owner's stock.
"""

from math import ceil

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible
from .item_constraints import _item_metadata_db, _normalized_increment


def _identifier(engine, value):
    if not isinstance(value, str) or engine._clean_id(value) != value:
        raise ValueError("Invalid commission identifier")
    return value


def _item_db(engine, db, cid, item_id, quantity):
    _identifier(engine, item_id)
    if type(quantity) not in (int, float):
        raise ValueError("Invalid commission quantity")
    qty = EconomyKernel._number(
        "quantity",
        quantity,
        minimum=0,
        strict_minimum=True,
        maximum=EconomyKernel.MAX_QUANTITY,
    )
    row = db.execute(
        "SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
        (cid, item_id),
    ).fetchone()
    if not row or not is_publicly_visible(engine._loads(row[0])):
        raise ValueError("Unavailable commission material")
    increment, _ = _item_metadata_db(engine, db, cid, item_id)
    if increment is not None and _normalized_increment(qty, increment) is None:
        raise ValueError("Invalid commission unit increment")
    return qty


def _recipe_db(engine, db, cid, recipe_id, stage):
    row = db.execute(
        "SELECT * FROM recipes WHERE campaign_id=? AND id=?",
        (cid, _identifier(engine, recipe_id)),
    ).fetchone()
    if (
        not row
        or row["kind"] != "craft"
        or row["skill"] is not None
        or row["station_tag"] is not None
    ):
        raise ValueError("Commission recipe unavailable")
    meta = engine._loads(row["metadata_json"])
    # No player-craft, knowledge, tool or grading gates can be silently bypassed.
    if (
        not isinstance(meta, dict)
        or meta.get("public_commission") is not True
        or type(meta.get("commission_stage")) is not int
        or meta["commission_stage"] != stage
        or set(meta) - {"public_commission", "commission_stage", "generated_namespace"}
    ):
        raise ValueError("Commission recipe unavailable")
    raw = engine._loads(row["inputs_json"])
    if not isinstance(raw, dict) or not 1 <= len(raw) <= 32:
        raise ValueError("Invalid commission inputs")
    inputs = {key: _item_db(engine, db, cid, key, qty) for key, qty in raw.items()}
    output = row["output_item_id"]
    qty = _item_db(engine, db, cid, output, row["output_qty"])
    hours = EconomyKernel._number(
        "hours", row["hours"], minimum=0, strict_minimum=True, maximum=24
    )
    return inputs, output, qty, ceil(hours * 60)


def describe_db(engine, db, cid, order):
    """Check definitions without requiring acquisition to have happened yet."""
    if not isinstance(order, dict):
        raise ValueError("Invalid workshop order")
    ids = order.get("recipe_ids")
    if not isinstance(ids, list) or len(ids) != 2 or ids[0] == ids[1]:
        raise ValueError("Two distinct workshop recipes required")
    kind = order.get("owner_kind")
    owner = _identifier(engine, order.get("owner_id"))
    location = _identifier(engine, order.get("location_id"))
    if (
        kind not in ("location", "npc")
        or not db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (cid, location)
        ).fetchone()
        or EconomyKernel(engine)._owner_location_db(db, cid, kind, owner) != location
    ):
        raise ValueError("Workshop owner unavailable here")
    first, intermediate, batch, preparation = _recipe_db(engine, db, cid, ids[0], 1)
    second, finished, quantity, finishing = _recipe_db(engine, db, cid, ids[1], 2)
    if (
        second != {intermediate: batch}
        or intermediate == finished
        or intermediate in first
        or finished in first
    ):
        raise ValueError("Commission recipes do not form a complete chain")
    name = db.execute(
        "SELECT name FROM item_defs WHERE campaign_id=? AND id=?", (cid, finished)
    ).fetchone()[0]
    return {
        "output_item_id": finished,
        "quantity": quantity,
        "name": name,
        "first_inputs": first,
        "intermediate_item_id": intermediate,
        "intermediate_qty": batch,
        "minutes": [preparation, finishing],
    }


def stock_visible_db(engine, db, cid, owner, item):
    """Do not consume or merge goods into a concealed workshop stack."""
    row = db.execute(
        "SELECT metadata_json FROM inventories WHERE campaign_id=? AND owner_kind=? AND owner_id=? AND item_id=?",
        (cid, *owner, item),
    ).fetchone()
    return row is None or is_publicly_visible(engine._loads(row[0]))


def check_batch_visibility_db(engine, db, cid, order, terms, index):
    owner = order["owner_kind"], order["owner_id"]
    materials = (terms["intermediate_item_id"],)
    materials += tuple(terms["first_inputs"]) if index == 0 else (terms["output_item_id"],)
    if not all(stock_visible_db(engine, db, cid, owner, item) for item in materials):
        raise ValueError("Workshop supplies unavailable")


def run_stage_db(engine, db, cid, order, index):
    """Run inside the order's transaction, including rollback on output failure."""
    if type(index) is not int or index not in (0, 1) or not db.in_transaction:
        raise ValueError("Expected a workshop stage inside an order transaction")
    terms = describe_db(engine, db, cid, order)
    check_batch_visibility_db(engine, db, cid, order, terms, index)
    inputs = (
        terms["first_inputs"]
        if index == 0
        else {terms["intermediate_item_id"]: terms["intermediate_qty"]}
    )
    economy = EconomyKernel(engine)
    owner = order["owner_kind"], order["owner_id"]
    if any(
        economy._inventory_qty_db(db, cid, *owner, item) < qty
        for item, qty in inputs.items()
    ):
        raise ValueError("Insufficient workshop stock")
    db.execute("SAVEPOINT commission_batch")
    try:
        result = economy.recipe_once_for_owner_db(
            db, cid, *owner, order["recipe_ids"][index]
        )
        if result is None:
            raise ValueError("Insufficient workshop stock")
        return result
    except Exception:
        db.execute("ROLLBACK TO commission_batch")
        raise
    finally:
        db.execute("RELEASE commission_batch")
