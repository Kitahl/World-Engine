"""Closed new-game profile for one optional authored business sale.

The current profile can add commission recipes and definitions. It creates no cash or stock. Its
generated producer is a separate inactive asset offered by the real starting
location through the existing player-business acquisition path.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .business_operating_costs import normalize_business_operating_cost_template
from .economy import EconomyKernel
from .player_business import normalize_business_sale_offer

LEGACY_STARTER_BUSINESS_PROFILE_VERSION = "starter_business_sale_v1"
OVERHEAD_BUSINESS_PROFILE_VERSION = "starter_business_sale_v2"
COMMISSION_BUSINESS_PROFILE_VERSION = "starter_business_sale_v3"
STARTER_BUSINESS_PROFILE_VERSION = "starter_business_sale_v4"
STARTER_BUSINESS_PRICE_GP = 25.0


def new_game_starter_business() -> dict[str, str]:
    """Return the explicit new-game-only business-sale profile."""

    return {"contract": STARTER_BUSINESS_PROFILE_VERSION}


def normalize_starter_business_profile(value: Any) -> dict[str, str]:
    """Accept only the versioned starter-business profiles."""

    if not isinstance(value, Mapping) or dict(value) not in (
        {"contract": LEGACY_STARTER_BUSINESS_PROFILE_VERSION},
        {"contract": OVERHEAD_BUSINESS_PROFILE_VERSION},
        {"contract": COMMISSION_BUSINESS_PROFILE_VERSION},
        new_game_starter_business(),
    ):
        raise ValueError(
            "unsupported starter business profile; use an explicit versioned profile"
        )
    return dict(value)


def starter_business_sale_offer(
    *, offer_id: str, seller_location_id: str
) -> dict[str, Any]:
    """Return fixed terms bound to the generated producer's real local owner."""

    return normalize_business_sale_offer(
        {
            "offer_id": offer_id,
            "seller_kind": "location",
            "seller_id": seller_location_id,
            "price": STARTER_BUSINESS_PRICE_GP,
            "currency_key": "gp",
            "availability": "public",
        },
        expected_seller_kind="location",
        expected_seller_id=seller_location_id,
    )


def normalize_authored_business_operating_costs(value: Any) -> dict[str, Any]:
    """Validate inert producer-state operating terms for settings/authors.

    Store the returned value under ``business_operating_cost_v1`` in an
    ``economy_producers.state_json`` document.  Runtime charging still requires
    an authorized player's explicit ``enable_lifecycle`` action.
    """

    return normalize_business_operating_cost_template(
        value, maximum_amount=EconomyKernel.MAX_PRICE
    )


def starter_business_operating_costs(*, payee_location_id: str) -> dict[str, Any]:
    """Return opt-in workshop upkeep payable to its real starting location."""

    return normalize_authored_business_operating_costs({
        "cadence_hours": 24,
        "currency_key": "gp",
        "max_catch_up_periods": 3,
        "overhead": [{
            "line_id": "workshop_upkeep",
            "label": "Workshop upkeep",
            "payee_kind": "location",
            "payee_id": payee_location_id,
            "amount": 1.0,
        }],
    })


__all__ = [
    "STARTER_BUSINESS_PRICE_GP",
    "STARTER_BUSINESS_PROFILE_VERSION",
    "new_game_starter_business",
    "normalize_authored_business_operating_costs",
    "normalize_starter_business_profile",
    "starter_business_operating_costs",
    "starter_business_sale_offer",
]
