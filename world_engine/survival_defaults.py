"""Versioned player-survival defaults for new generated campaigns only.

The profile is deliberately separate from NPC item autonomy.  It prepares the
one generated starting provision with an authored, bounded survival effect
before the generation digest is calculated, then installs one durable profile
for the generated starting character inside authoring promotion's transaction.
Existing saves and generation calls which omit the profile are left untouched.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any


SURVIVAL_PROFILE = "WE-PLAYER-SURVIVAL-1.1"
_SUPPORTED_SURVIVAL_PROFILES = frozenset({SURVIVAL_PROFILE, "WE-PLAYER-SURVIVAL-1.0"})
_FRESH_WATER = {"hydration": 15.0}
_STARTING_PROVISIONS_SURVIVAL = {"nutrition": 25.0, "hydration": 15.0}


def new_game_survival() -> dict[str, str]:
    """Return the current explicit survival profile for a new game."""

    return {"contract": SURVIVAL_PROFILE}


def normalize_survival_profile(value: Any) -> dict[str, str]:
    """Accept only a named profile version, never inferred physiology."""

    if (
        not isinstance(value, Mapping)
        or set(value) != {"contract"}
        or value["contract"] not in _SUPPORTED_SURVIVAL_PROFILES
    ):
        raise ValueError("unsupported survival profile; use an explicit versioned profile")
    return {"contract": str(value["contract"])}


def _provisions_row(payload: Mapping[str, Any]) -> dict[str, Any]:
    matches = [
        row
        for row in payload.get("items", [])
        if isinstance(row, dict)
        and str(row.get("id", "")).endswith("__item_provisions")
    ]
    if len(matches) != 1:
        raise ValueError("generated survival profile requires one exact provisions item")
    return matches[0]


def _starting_character_id(payload: Mapping[str, Any]) -> str:
    matches = [
        str(row["id"])
        for row in payload.get("characters", [])
        if isinstance(row, Mapping)
        and str(row.get("id", "")).endswith("__character_start")
    ]
    if len(matches) != 1:
        raise ValueError("generated survival profile requires one exact starting character")
    return matches[0]


def prepare_generated_survival(payload: dict[str, Any], profile: Mapping[str, Any]) -> None:
    """Attach the closed survival values to the generated starter provisions.

    This only prepares the staged payload.  It neither configures a save nor
    mutates an inventory, keeping generation and dry-run side-effect free.
    """

    normalize_survival_profile(profile)
    item = _provisions_row(payload)
    metadata = item.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("generated provisions metadata must be an object")
    existing = metadata.get("survival")
    if existing is not None and existing != _STARTING_PROVISIONS_SURVIVAL:
        raise ValueError("generated provisions has a conflicting survival contract")
    metadata["survival"] = dict(_STARTING_PROVISIONS_SURVIVAL)
    if profile["contract"] == SURVIVAL_PROFILE:
        for row in payload.get("items", []):
            if str(row.get("id", "")).endswith("__item_water"):
                meta = row.setdefault("metadata", {})
                if meta.get("survival", _FRESH_WATER) != _FRESH_WATER:
                    raise ValueError("conflicting fresh water effects")
                meta["survival"] = dict(_FRESH_WATER)


def validate_generated_survival_payload(
    payload: Mapping[str, Any], profile: Mapping[str, Any]
) -> dict[str, str]:
    """Validate the complete digest-bound survival payload without mutation."""

    normalized = normalize_survival_profile(profile)
    if normalized["contract"] == SURVIVAL_PROFILE:
        for row in payload.get("items", []):
            if str(row.get("id", "")).endswith("__item_water"):
                if (row.get("metadata") or {}).get("survival") != _FRESH_WATER:
                    raise ValueError("generated water requires authored hydration")
    _starting_character_id(payload)
    provision = _provisions_row(payload)
    survival = (provision.get("metadata") or {}).get("survival")
    if survival != _STARTING_PROVISIONS_SURVIVAL:
        raise ValueError("generated survival profile requires authored provisions effects")
    return normalized


def install_generated_survival_db(
    engine: Any,
    db: Any,
    campaign_id: str,
    payload: Mapping[str, Any],
    *,
    revision: int,
    when: datetime,
) -> None:
    """Install the digest-bound starter profile in a caller-owned promotion txn."""

    del revision, when  # Configuration is not a gameplay event or a clock step.
    generation = payload.get("_generation") or {}
    profile = generation.get("survival_profile")
    if profile is None:
        return
    validate_generated_survival_payload(payload, profile)
    # Validate that the exact generated provision remains consumable by this
    # profile before writing the character row.  Promotion then rolls both
    # writes back together if any later owner rejects the payload.
    from .player_survival import PlayerSurvivalKernel

    PlayerSurvivalKernel(engine).configure_db(
        db,
        campaign_id,
        _starting_character_id(payload),
        enabled=True,
    )


__all__ = [
    "SURVIVAL_PROFILE",
    "install_generated_survival_db",
    "new_game_survival",
    "normalize_survival_profile",
    "prepare_generated_survival",
    "validate_generated_survival_payload",
]
