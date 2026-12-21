"""Read-only market guidance for character-owned production.

This module deliberately does not price, reserve, buy, or create production
inputs.  It joins a producer's already-derived missing recipe inputs to the
public local-market projection, then emits only canonical market browse calls.
It also joins real character-owned output stock to local public market listings
and emits canonical quote/sell proposals.  Economy remains the sole writer for
money, inventory, finite merchant funding, transactions, and trade receipts.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .economy import EconomyKernel


MAX_SUPPLY_ACTIONS = 16
MAX_OUTPUT_SALE_ACTIONS = 16
MAX_OUTPUT_MARKET_CANDIDATES = 32


def _missing_inputs(recipe: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Copy only existing recipe facts that say an input is insufficient."""

    raw_inputs = recipe.get("inputs")
    if not isinstance(raw_inputs, list):
        return []
    missing: list[dict[str, Any]] = []
    for raw in raw_inputs:
        quantity = raw.get("quantity") if isinstance(raw, Mapping) else None
        owned_quantity = raw.get("owned_quantity") if isinstance(raw, Mapping) else None
        if (
            not isinstance(raw, Mapping)
            or raw.get("available") is not False
            or not isinstance(raw.get("item_id"), str)
            or not raw["item_id"]
            or isinstance(quantity, bool)
            or not isinstance(quantity, (int, float))
            or not math.isfinite(float(quantity))
            or float(quantity) <= 0
            or isinstance(owned_quantity, bool)
            or not isinstance(owned_quantity, (int, float))
            or not math.isfinite(float(owned_quantity))
            or float(owned_quantity) < 0
        ):
            continue
        item = {
            "item_id": raw["item_id"],
            "quantity": float(quantity),
            "owned_quantity": float(owned_quantity),
        }
        if isinstance(raw.get("name"), str) and raw["name"]:
            item["name"] = raw["name"]
        missing.append(item)
    return sorted(missing, key=lambda item: str(item["item_id"]))


def public_business_supply_actions_db(
    engine: Any,
    db: Any,
    campaign_id: str,
    *,
    actor_id: str,
    location_id: str,
    owner_kind: str,
    owner_id: str,
    recipe: Mapping[str, Any],
    limit: int = MAX_SUPPLY_ACTIONS,
) -> dict[str, Any]:
    """Return bounded canonical browse calls for a character-owned producer.

    A faction ledger cannot be purchased from through the controlling character's
    personal market authority, so it intentionally receives no projection here.
    The caller must already have obtained ``recipe`` through the business owner
    checks; this helper does not resolve production or ownership itself.
    """

    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if not 1 <= limit <= MAX_SUPPLY_ACTIONS:
        raise ValueError(f"limit must be in 1..{MAX_SUPPLY_ACTIONS}")
    if (
        not isinstance(recipe, Mapping)
        or str(owner_kind) != "character"
        or str(owner_id) != str(actor_id)
    ):
        return {"missing_inputs": [], "actions": [], "truncated": False}

    missing_inputs = _missing_inputs(recipe)
    if not missing_inputs:
        return {"missing_inputs": [], "actions": [], "truncated": False}

    # Request one extra public market only to derive a truthful truncation flag.
    # The snapshot is the sole market source; no private market/stock query is
    # performed here.  Quotes are not copied into this response.
    snapshot = EconomyKernel(engine).public_snapshot_db(
        db,
        campaign_id,
        location_id=str(location_id),
        limit=limit + 1,
        quote_limit=1,
    )
    rows = snapshot.get("markets") if isinstance(snapshot, Mapping) else []
    public_markets = [
        row
        for row in rows
        if isinstance(row, Mapping)
        and isinstance(row.get("id"), str)
        and row["id"]
    ]
    truncated = len(public_markets) > limit

    # Deferred imports prevent the business/economy provider graph from gaining
    # a module-import cycle.  Validate syntax only; the ordinary economy
    # reference resolver still rechecks locality and public visibility at use.
    from .action_contracts import validate_action
    from .action_errors import ActionContractError

    actions: list[dict[str, Any]] = []
    for market in public_markets[:limit]:
        try:
            parameters = validate_action(
                "economy.interact",
                {"action": "browse", "market_id": str(market["id"])},
            )
        except ActionContractError:
            continue
        label = str(market.get("name") or market["id"])
        actions.append(
            {
                "label": f"Browse {label}"[:200],
                "capability": "economy.interact",
                "parameters": parameters,
            }
        )
    return {
        "missing_inputs": missing_inputs,
        "actions": actions,
        "truncated": truncated,
    }


def public_output_sale_actions_db(
    engine: Any,
    db: Any,
    campaign_id: str,
    *,
    actor_id: str,
    location_id: str,
    owner_kind: str,
    owner_id: str,
    item_id: str,
    preferred_quantity: float | None = None,
    reason: str = "sell character-owned production output",
    limit: int = MAX_OUTPUT_SALE_ACTIONS,
) -> dict[str, Any]:
    """Return bounded quote/sell proposals for real character-owned output.

    This is deliberately read-only.  It does not promise merchant liquidity,
    reserve a quote, or move stock.  The normal ``economy.interact`` commit
    rechecks listing visibility, locality, fractional inventory, dynamic price,
    the finite merchant purse, and the transaction key before writing ledgers.
    """

    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if not 1 <= limit <= MAX_OUTPUT_SALE_ACTIONS:
        raise ValueError(f"limit must be in 1..{MAX_OUTPUT_SALE_ACTIONS}")
    if (
        str(owner_kind) != "character"
        or str(owner_id) != str(actor_id)
        or not isinstance(item_id, str)
        or not item_id
    ):
        return {"item": None, "actions": [], "truncated": False}

    economy = EconomyKernel(engine)
    owned_quantity = economy._inventory_qty_db(
        db, campaign_id, "character", str(actor_id), str(item_id)
    )
    if not math.isfinite(owned_quantity) or owned_quantity <= 0:
        return {
            "item": {
                "item_id": str(item_id),
                "owned_quantity": max(0.0, float(owned_quantity)),
                "suggested_quantity": 0.0,
            },
            "actions": [],
            "truncated": False,
        }

    suggested_quantity = owned_quantity
    if preferred_quantity is not None:
        if (
            isinstance(preferred_quantity, bool)
            or not isinstance(preferred_quantity, (int, float))
            or not math.isfinite(float(preferred_quantity))
            or float(preferred_quantity) <= 0
        ):
            raise ValueError("preferred_quantity must be finite and positive")
        suggested_quantity = min(owned_quantity, float(preferred_quantity))

    item = db.execute(
        "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
        (campaign_id, item_id),
    ).fetchone()
    if item is None:
        return {"item": None, "actions": [], "truncated": False}

    # Candidate market IDs/names come from the public projection.  The extra row
    # makes candidate truncation explicit; private, inactive, and remote markets
    # never enter this bounded scan.
    snapshot = economy.public_snapshot_db(
        db,
        campaign_id,
        location_id=str(location_id),
        limit=MAX_OUTPUT_MARKET_CANDIDATES + 1,
        quote_limit=1,
    )
    rows = snapshot.get("markets") if isinstance(snapshot, Mapping) else []
    public_markets = rows if isinstance(rows, list) else []
    candidate_truncated = len(public_markets) > MAX_OUTPUT_MARKET_CANDIDATES

    from .action_contracts import validate_action
    from .action_errors import ActionContractError

    actions: list[dict[str, Any]] = []
    safe_reason = str(reason or "sell character-owned production output")[:500]
    for market_projection in public_markets[:MAX_OUTPUT_MARKET_CANDIDATES]:
        if (
            not isinstance(market_projection, Mapping)
            or not isinstance(market_projection.get("id"), str)
            or not market_projection["id"]
        ):
            continue
        market_id = str(market_projection["id"])
        try:
            market, _listing = economy._market_item_db(
                db, campaign_id, market_id, str(item_id)
            )
        except KeyError:
            continue
        if (
            str(market["visibility"]) != "public"
            or str(market["location_id"]) != str(location_id)
            or (
                str(market["owner_kind"]) == "character"
                and str(market["owner_id"]) == str(actor_id)
            )
        ):
            continue
        try:
            quote_parameters = validate_action(
                "economy.interact",
                {
                    "action": "quote",
                    "market_id": market_id,
                    "item_id": str(item_id),
                    "qty": suggested_quantity,
                },
            )
            sell_parameters = validate_action(
                "economy.interact",
                {
                    "action": "sell",
                    "market_id": market_id,
                    "item_id": str(item_id),
                    "qty": suggested_quantity,
                    "reason": safe_reason,
                },
            )
        except ActionContractError:
            continue
        label = str(market_projection.get("name") or market_id)
        actions.extend(
            [
                {
                    "label": f"Quote {suggested_quantity:g} {item['name']} at {label}"[:200],
                    "capability": "economy.interact",
                    "parameters": quote_parameters,
                },
                {
                    "label": f"Sell {suggested_quantity:g} {item['name']} at {label}"[:200],
                    "capability": "economy.interact",
                    "parameters": sell_parameters,
                },
            ]
        )
        if len(actions) > limit:
            break

    return {
        "item": {
            "item_id": str(item_id),
            "name": str(item["name"]),
            "owned_quantity": owned_quantity,
            "suggested_quantity": suggested_quantity,
        },
        "actions": actions[:limit],
        "truncated": candidate_truncated or len(actions) > limit,
        "authority_note": (
            "These are proposals, not reservations. Economy rechecks the listing, "
            "price, finite merchant purse, inventory, locality, and receipt at commit."
        ),
    }


__all__ = [
    "MAX_OUTPUT_MARKET_CANDIDATES",
    "MAX_OUTPUT_SALE_ACTIONS",
    "MAX_SUPPLY_ACTIONS",
    "public_business_supply_actions_db",
    "public_output_sale_actions_db",
]
