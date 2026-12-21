"""Compute advanced travel offers from canonical route metadata."""

import re
from math import ceil, inf
from typing import NamedTuple

from .item_bulk import _nonnegative

MAX_MINUTES = 43_200
MAX_FARE = 1_000_000
# Time multiplier and extra fatigue points per canonical travel hour.
RULES = {
    "sneak": (1.5, 3),
    "crawl": (2.5, 8),
    "climb": (2.0, 12),
    "jump": (1.25, 6),
    "swim": (1.75, 10),
    "dive": (2.25, 12),
    "mount": (0.65, 2),
    "vehicle": (0.5, 0),
    "ship": (0.75, 0),
    "transit": (0.6, 0),
}
MAX_HOURS = MAX_MINUTES / (60 * min(factor for factor, _ in RULES.values()))
ITEM_REQUIRED = {"mount", "vehicle", "ship"}
ITEM_ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
CARGO_LIMITS = ("max_cargo_kg", "max_cargo_l")
OFFER_FIELDS = {"mode", "item_id", "fare_gp", "max_load", *CARGO_LIMITS}


class Offer(NamedTuple):
    item: str | None
    fare: int
    load: float
    kg: float
    liters: float


def _leg_offers(leg: object) -> dict[str, Offer]:
    if type(leg) is not dict or type(leg.get("travel_modes")) is not list:
        return {}

    offers: dict[str, Offer] = {}
    conflicts: set[str] = set()
    if len(leg["travel_modes"]) > 32:
        return {}
    for row in leg["travel_modes"]:
        if type(row) is not dict or not row.keys() <= OFFER_FIELDS:
            continue
        mode = row.get("mode")
        if type(mode) is not str or mode not in RULES or mode in conflicts:
            continue

        item = row.get("item_id")
        if "item_id" in row and (
            type(item) is not str or len(item) > 100 or not ITEM_ID.fullmatch(item)
        ):
            continue
        fare = row.get("fare_gp", 0)
        max_load = row.get("max_load", 1)
        if type(fare) is not int or not 0 <= fare <= MAX_FARE:
            continue
        if type(max_load) not in (int, float) or not 0 <= max_load <= 1:
            continue
        if (mode in ITEM_REQUIRED and item is None) or (mode == "transit" and fare == 0):
            continue

        if any(key in row for key in CARGO_LIMITS) and mode not in ITEM_REQUIRED | {"transit"}:
            continue
        limits = [_nonnegative(row[key]) if key in row else inf for key in CARGO_LIMITS]
        if None in limits:
            continue
        offer = Offer(item, fare, max_load, *limits)
        if mode in offers and offers[mode] != offer:
            del offers[mode]
            conflicts.add(mode)
        else:
            offers[mode] = offer
    return offers


def mode_offers(
    hours: float, legs: list[dict], inventory: dict[str, float], load: float,
    *, cargo=None,
) -> list[dict]:
    """Return advanced modes. The ordinary walk remains the caller's fallback."""
    if type(hours) not in (int, float) or not 0 < hours <= MAX_HOURS:
        return []
    if type(legs) is not list or not legs or type(inventory) is not dict:
        return []
    if type(load) not in (int, float) or not -inf < load < inf:
        return []
    load = min(1, max(0, load))

    common = _leg_offers(legs[0])
    for leg in legs[1:]:
        if not common:
            return []
        next_leg = _leg_offers(leg)
        combined: dict[str, Offer] = {}
        for mode, first in common.items():
            other = next_leg.get(mode)
            if other is None or first.item != other.item:
                continue
            total_fare = first.fare + other.fare
            if total_fare <= MAX_FARE:
                combined[mode] = Offer(
                    first.item, total_fare, min(first.load, other.load),
                    min(first.kg, other.kg), min(first.liters, other.liters),
                )
        common = combined

    result = []
    for mode, (factor, effort) in RULES.items():
        if mode not in common:
            continue
        item, fare, max_load, kg, liters = common[mode]
        if load > max_load:
            continue
        if item is not None:
            quantity = inventory.get(item)
            if type(quantity) not in (int, float) or not 1 <= quantity < inf:
                continue
        if kg != inf or liters != inf:
            # Tickets for transit are cargo. Only a physical conveyance is excluded.
            conveyance = item if mode in ITEM_REQUIRED else None
            if cargo is None or not _fits(cargo, conveyance, kg, liters):
                continue
        minutes = ceil(hours * 60 * factor)
        if minutes <= MAX_MINUTES:
            result.append({
                "mode": mode,
                "minutes": minutes,
                "extra_fatigue": min(100, ceil(hours * effort)),
                "fare_gp": fare,
                "item_id": item,
            })
    return result


def _fits(cargo, conveyance, kg, liters):
    """Measure all inventory, including private stock, without disclosing details."""
    from math import fsum
    for key, capacity in (("mass_kg", kg), ("bulk_l", liters)):
        if capacity == inf:
            continue
        occupied = []
        for item_id, quantity, metadata in cargo:
            qty = _nonnegative(quantity)
            if qty is None:
                return False
            if item_id == conveyance:
                qty -= 1
            if qty <= 0:
                continue
            value = _nonnegative(metadata.get(key))
            if value is None:
                return False
            occupied.append(qty * value)
        try:
            if fsum(occupied) > capacity + 1e-9:
                return False
        except OverflowError:
            return False
    return True
