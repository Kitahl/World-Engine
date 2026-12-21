"""Bounded public projections of concrete local infrastructure.

This module deliberately reads only authoritative market and town-service rows.
It never promotes aggregate service needs into discoveries and never exposes
market stock, prices, owner state, service schedules, or construction metadata.
"""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .business_services import lodging_owner_db, lodging_sales_open
from .public_visibility import is_publicly_visible

PUBLIC_LOCAL_INFRASTRUCTURE_CONTRACT_VERSION = "WE-PUBLIC-LOCAL-INFRASTRUCTURE-1.0"
MAX_PUBLIC_LOCAL_MARKETS = 12
MAX_PUBLIC_LOCAL_SERVICES = 24


def _public_local_provider_db(
    db: sqlite3.Connection,
    campaign_id: str,
    location_id: str,
    provider_npc_id: Any,
) -> dict[str, str] | None:
    if not isinstance(provider_npc_id, str) or not provider_npc_id:
        return None
    row = db.execute(
        """SELECT id,name FROM npcs
           WHERE campaign_id=? AND id=? AND location=?
             AND status='alive' AND hp>0""",
        (campaign_id, provider_npc_id, location_id),
    ).fetchone()
    if not row:
        return None
    return {"kind": "npc", "id": str(row["id"]), "name": str(row["name"])}


def _utc(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _public_lodging(
    state: dict[str, Any], payee: dict[str, str], now: datetime
) -> dict[str, Any] | None:
    lodging = state.get("lodging")
    if not isinstance(lodging, dict):
        return None
    price = lodging.get("price")
    capacity = lodging.get("capacity")
    reservations = lodging.get("reservations")
    duration = lodging.get("duration_minutes")
    currency = lodging.get("currency_key")
    credit_owner = lodging.get("credit_owner")
    numeric_price = (
        isinstance(price, (int, float))
        and not isinstance(price, bool)
        and math.isfinite(float(price))
        and float(price) > 0
    )
    if (
        not numeric_price
        or isinstance(capacity, bool)
        or not isinstance(capacity, int)
        or capacity <= 0
        or not isinstance(reservations, list)
        or len(reservations) > capacity
        or isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 1 <= duration <= 1440
        or not isinstance(currency, str)
        or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,40}", currency)
        or not isinstance(credit_owner, dict)
        or credit_owner != payee
    ):
        return None
    active_reservations = 0
    for reservation in reservations:
        # New interaction-owned reservations carry an authoritative expiry.
        # Older authored rows used opaque shapes, so preserve their historical
        # conservative occupancy instead of making the whole service vanish.
        ends_at = (
            _utc(reservation.get("ends_at"))
            if isinstance(reservation, dict) and "ends_at" in reservation
            else None
        )
        if ends_at is None or ends_at > now:
            active_reservations += 1
    return {
        "price": float(price),
        "currency_key": currency,
        "capacity": capacity,
        "available_capacity": capacity - active_reservations,
        "duration_minutes": duration,
    }


def _public_building(state: dict[str, Any]) -> dict[str, str] | None:
    building = state.get("building")
    if not isinstance(building, dict):
        return None
    if str(building.get("access") or "").strip().lower() not in {"public", "visible"}:
        return None
    kind = str(building.get("kind") or "service")[:40]
    description = str(building.get("description") or "")[:500]
    result = {"kind": kind, "access": "public", "description": description}
    interior_location_id = building.get("interior_location_id")
    if isinstance(interior_location_id, str) and interior_location_id:
        result["interior_location_id"] = interior_location_id
    return result


def public_local_infrastructure_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    location_id: str,
    *,
    market_limit: int = MAX_PUBLIC_LOCAL_MARKETS,
    service_limit: int = MAX_PUBLIC_LOCAL_SERVICES,
    viewer_actor_id: str | None = None,
) -> dict[str, Any]:
    """Return a positive-allowlist read model for one exact location."""

    market_limit = max(0, min(int(market_limit), MAX_PUBLIC_LOCAL_MARKETS))
    service_limit = max(0, min(int(service_limit), MAX_PUBLIC_LOCAL_SERVICES))

    services: list[dict[str, Any]] = []
    services_truncated = False
    represented_ids: set[str] = set()
    campaign = db.execute(
        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone()
    now = _utc(campaign["world_time"]) if campaign is not None else None
    for row in db.execute(
        """SELECT id,location_id,kind,name,operator_id,state_json FROM town_services
           WHERE campaign_id=? AND location_id=? ORDER BY id""",
        (campaign_id, location_id),
    ):
        try:
            decoded_state = engine._loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if (
            not is_publicly_visible(decoded_state)
            or not isinstance(decoded_state, dict)
        ):
            continue
        state = decoded_state
        if (
            state.get("active") is False
            or state.get("private") is True
        ):
            continue
        if str(state.get("access") or "").strip().lower() == "private_owner":
            if (
                viewer_actor_id is None
                or str(state.get("owner_kind") or "").strip().lower()
                != "character"
                or str(state.get("owner_id") or "") != viewer_actor_id
            ):
                continue
        if len(services) >= service_limit:
            services_truncated = True
            break
        service_id = str(row["id"])
        represented_ids.add(service_id)
        service = {
            "id": service_id,
            "kind": str(row["kind"]),
            "name": str(row["name"]),
            "location_id": location_id,
        }
        provider_id = state.get("provider_npc_id")
        provider = (
            _public_local_provider_db(
                db, campaign_id, location_id, provider_id
            )
            if provider_id == row["operator_id"]
            else None
        )
        if provider:
            service["provider"] = provider
        payee = None
        owner = lodging_owner_db(db, campaign_id, row, state)
        if owner and owner["id"] != viewer_actor_id and lodging_sales_open(state):
            payee = {"kind": "character", "id": owner["id"]}
        elif provider:
            payee = {"kind": "npc", "id": provider["id"]}
        if now is not None and payee is not None:
            lodging = _public_lodging(state, payee, now)
            if lodging is not None:
                service["lodging"] = lodging
        building = _public_building(state)
        if building is not None:
            service["building"] = building
        services.append(service)

    markets: list[dict[str, Any]] = []
    markets_truncated = False
    for row in db.execute(
        """SELECT id,name,state_json FROM economy_markets
           WHERE campaign_id=? AND location_id=? AND visibility='public' AND active=1
           ORDER BY id""",
        (campaign_id, location_id),
    ):
        market_id = str(row["id"])
        if market_id in represented_ids:
            continue
        if len(markets) >= market_limit:
            markets_truncated = True
            break
        market = {
            "id": market_id,
            "kind": "food_market",
            "name": str(row["name"]),
            "location_id": location_id,
        }
        state = engine._loads(row["state_json"] or "{}")
        state = state if isinstance(state, dict) else {}
        provider = _public_local_provider_db(
            db, campaign_id, location_id, state.get("provider_npc_id")
        )
        if provider:
            market["provider"] = provider
        markets.append(market)

    return {
        "contract_version": PUBLIC_LOCAL_INFRASTRUCTURE_CONTRACT_VERSION,
        "location_id": location_id,
        "markets": markets,
        "services": services,
        "truncated": {
            "markets": markets_truncated,
            "services": services_truncated,
        },
    }
