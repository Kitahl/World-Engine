"""Closed setup connector for one funded, acceptance-bound institution favor.

This module does not create organizations, roles, objectives, actors, items,
markets, or money.  It only connects already-authored authoritative records to
the existing institution mission and agency mechanisms in one transaction.
"""
from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from .agency import AgencyKernel
from .economy import EconomyKernel
from .institutions import InstitutionKernel
from .player_interactions import PlayerInteractionError, PlayerInteractionKernel
from .politics import PoliticsKernel

INSTITUTION_FAVOR_SETUP_VERSION = "WE-INSTITUTION-FAVOR-1.0"
INSTITUTION_FAVOR_PROFILE_VERSION = "WE-INSTITUTION-FAVOR-PROFILE-1.0"
# Promotion emits one idempotent, PUBLIC/WORLD request event for the authored
# local need. It is only the NPC decision condition; the accepted quest still
# requires a later canonical player gift. Private social attempts are
# deliberately ineligible as either condition or completion sources.
INSTITUTION_FAVOR_SOURCE_EVENT = "institution_favor_requested"
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_SETUP_KEYS = frozenset(
    {
        "contract",
        "template_id",
        "policy_id",
        "faction_id",
        "role_id",
        "objective_id",
        "operator_npc_id",
        "source_region",
        "beneficiary_npc_id",
        "market_id",
        "item_id",
        "currency_key",
        "reward_amount",
        "max_attempts",
        "base_utility",
    }
)


class InstitutionFavorSetupError(ValueError):
    """Fail-closed favor setup error."""


def new_game_institution_favor() -> dict[str, str]:
    """Return the explicit opt-in profile for one generated local favor."""

    return {"contract": INSTITUTION_FAVOR_PROFILE_VERSION}


def normalize_institution_favor_profile(raw: Any) -> dict[str, str]:
    """Validate the closed generated-world feature profile."""

    if not isinstance(raw, Mapping) or dict(raw) != new_game_institution_favor():
        raise InstitutionFavorSetupError(
            "unsupported institution favor generation profile"
        )
    return new_game_institution_favor()


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise InstitutionFavorSetupError(f"invalid {field}")
    return value


def _finite_number(
    value: Any, field: str, *, minimum: float, maximum: float
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InstitutionFavorSetupError(f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise InstitutionFavorSetupError(f"{field} is outside its supported range")
    return result


def normalize_institution_favor_setup(raw: Any) -> dict[str, Any]:
    """Purely validate one exact, bounded setup request."""

    if not isinstance(raw, Mapping) or set(raw) != _SETUP_KEYS:
        raise InstitutionFavorSetupError("institution favor setup has an invalid shape")
    if raw.get("contract") != INSTITUTION_FAVOR_SETUP_VERSION:
        raise InstitutionFavorSetupError("unsupported institution favor setup contract")
    if isinstance(raw.get("max_attempts"), bool) or not isinstance(
        raw.get("max_attempts"), int
    ):
        raise InstitutionFavorSetupError("max_attempts must be an integer")
    max_attempts = int(raw["max_attempts"])
    if not 1 <= max_attempts <= 32:
        raise InstitutionFavorSetupError("max_attempts must be 1..32")
    return {
        "contract": INSTITUTION_FAVOR_SETUP_VERSION,
        **{
            field: _identifier(raw[field], field)
            for field in (
                "template_id",
                "policy_id",
                "faction_id",
                "role_id",
                "objective_id",
                "operator_npc_id",
                "source_region",
                "beneficiary_npc_id",
                "market_id",
                "item_id",
                "currency_key",
            )
        },
        "reward_amount": _finite_number(
            raw["reward_amount"],
            "reward_amount",
            minimum=0.000000001,
            maximum=1_000_000_000.0,
        ),
        "max_attempts": max_attempts,
        "base_utility": _finite_number(
            raw["base_utility"],
            "base_utility",
            minimum=-1_000.0,
            maximum=1_000.0,
        ),
    }


def _mission_template(
    setup: Mapping[str, Any], *, beneficiary_name: str, item_name: str
) -> dict[str, Any]:
    performer_role = "accepted_character"
    return {
        "template_id": setup["template_id"],
        "visibility": "public",
        "bindings": {
            "patron": {"kind": "faction"},
            performer_role: {
                "kind": "character",
                "required": False,
                "institution_acceptance_actor": True,
            },
            "beneficiary": {
                "kind": "npc",
                "default": f"npc:{setup['beneficiary_npc_id']}",
            },
            "requested_item": {
                "kind": "item",
                "default": f"item:{setup['item_id']}",
            },
        },
        "quest": {
            "id": setup["template_id"],
            "title": "A local institution asks a bounded favor",
            "status": "inactive",
            "owner_id": "$patron.id",
            "region": setup["source_region"],
            "objectives": [f"Give 1 {item_name} to {beneficiary_name}."],
        },
        "nodes": [
            {
                "id": "gift_requested_item",
                "status": "active",
                "success": {
                    "event": {
                        "event_type": "gift",
                        "actor_id": f"${performer_role}.id",
                        "target_id": "$beneficiary.id",
                        "region": setup["source_region"],
                        "sensitivity": "PUBLIC",
                        "scope_type": "WORLD",
                        "payload": {
                            "item_id": "$requested_item.id",
                            "qty": 1.0,
                        },
                    }
                },
                "state": {"terminal": True},
            }
        ],
        "edges": [],
    }


def register_institution_favor_setup_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    raw: Any,
) -> dict[str, Any]:
    """Register a favor template and agency policy in the caller's transaction."""

    if not db.in_transaction:
        raise RuntimeError("institution favor setup requires an outer transaction")
    campaign_id = _identifier(campaign_id, "campaign_id")
    setup = normalize_institution_favor_setup(raw)
    profile = db.execute(
        """SELECT status,visibility,state_json FROM organization_profiles
           WHERE campaign_id=? AND faction_id=?""",
        (campaign_id, setup["faction_id"]),
    ).fetchone()
    if not profile or profile["status"] != "active" or profile["visibility"] != "public":
        raise InstitutionFavorSetupError("favor setup requires an active public organization")
    goal_key = AgencyKernel._institution_mission_goal_key(setup["policy_id"])
    state = engine._loads(profile["state_json"] or "{}")
    objectives = state.get("agency_objectives") if isinstance(state, Mapping) else None
    if not isinstance(objectives, list) or not any(
        isinstance(item, Mapping)
        and str(item.get("id")) == setup["objective_id"]
        and str(item.get("role_id")) == setup["role_id"]
        and dict(item.get("desired_state") or {}).get(goal_key) is True
        for item in objectives
    ):
        raise InstitutionFavorSetupError(
            "favor setup requires its pre-authored typed organization objective"
        )
    authorized = db.execute(
        """SELECT r.holder_kind,r.holder_id,m.status,m.visibility,m.eligible_role_ids_json,
                  n.faction_id
           FROM organization_roles r
           JOIN organization_memberships m ON m.campaign_id=r.campaign_id
             AND m.faction_id=r.faction_id AND m.actor_kind='npc'
             AND m.actor_id=r.holder_id
           JOIN npcs n ON n.campaign_id=r.campaign_id AND n.id=r.holder_id
           WHERE r.campaign_id=? AND r.faction_id=? AND r.id=?""",
        (campaign_id, setup["faction_id"], setup["role_id"]),
    ).fetchone()
    if not authorized or (
        str(authorized["holder_kind"]) != "npc"
        or str(authorized["holder_id"]) != setup["operator_npc_id"]
        or str(authorized["status"]) != "active"
        or authorized["visibility"] != "public"
        or str(authorized["faction_id"] or "") != setup["faction_id"]
        or setup["role_id"]
        not in engine._loads(authorized["eligible_role_ids_json"] or "[]")
    ):
        raise InstitutionFavorSetupError(
            "favor setup requires its assigned capable local NPC role holder"
        )
    interactions = PlayerInteractionKernel(engine)
    locality = {"location": setup["source_region"]}
    try:
        interactions._local_living_npc_db(db, campaign_id, locality, setup["operator_npc_id"])
        beneficiary = interactions._local_living_npc_db(db, campaign_id, locality, setup["beneficiary_npc_id"])
    except PlayerInteractionError as exc:
        raise InstitutionFavorSetupError(
            "favor participants must be available for public local interaction"
        ) from exc

    economy = EconomyKernel(engine)
    market_id, item_id = setup["market_id"], setup["item_id"]
    market_error = "favor item must have public local market stock in the configured currency"
    try:
        economy.require_public_market_listing_db(db, campaign_id, market_id, item_id)
        market = economy._market_db(db, campaign_id, market_id)
        quote = economy._quote_db(db, campaign_id, market_id, item_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise InstitutionFavorSetupError(market_error) from exc
    stock = economy._inventory_qty_db(db, campaign_id, market["owner_kind"], market["owner_id"], item_id)
    if (
        market["location_id"] != setup["source_region"]
        or market["currency_key"] != setup["currency_key"]
        or stock + 1e-9 < 1.0
    ):
        raise InstitutionFavorSetupError(market_error)
    available = PoliticsKernel(engine).available_resource_db(
        db,
        campaign_id,
        "currency",
        setup["currency_key"],
        "faction",
        setup["faction_id"],
    )
    if available + 1e-9 < setup["reward_amount"]:
        raise InstitutionFavorSetupError(
            "favor patron must have the authored reward funds"
        )

    beneficiary_name, item_name = beneficiary["name"], quote["name"]
    mission_template = _mission_template(setup, beneficiary_name=beneficiary_name, item_name=item_name)
    if len(beneficiary_name) > 100 or len(item_name) > 100:
        # Retrying an existing registration must keep its immutable legacy
        # template. New registrations carry the full published names.
        old = db.execute(
            "SELECT template_json FROM institution_mission_templates WHERE campaign_id=? AND id=?",
            (campaign_id, setup["template_id"]),
        ).fetchone()
        if old is not None:
            legacy = _mission_template(setup, beneficiary_name=beneficiary_name[:100], item_name=item_name[:100])
            if engine._loads(old["template_json"]) == legacy:
                mission_template = legacy
    template = InstitutionKernel(engine).register_mission_template_db(
        db,
        campaign_id,
        setup["template_id"],
        mission_template,
        condition_event_type=INSTITUTION_FAVOR_SOURCE_EVENT,
    )
    policy = AgencyKernel(engine).register_institution_mission_policy_db(
        db,
        campaign_id,
        setup["policy_id"],
        faction_id=setup["faction_id"],
        role_id=setup["role_id"],
        objective_id=setup["objective_id"],
        source_event_type=INSTITUTION_FAVOR_SOURCE_EVENT,
        source_region=setup["source_region"],
        template_id=setup["template_id"],
        currency_key=setup["currency_key"],
        amount=setup["reward_amount"],
        max_attempts=setup["max_attempts"],
        base_utility=setup["base_utility"],
    )
    condition_event_id = None
    for row in db.execute(
        """SELECT id,payload_json FROM events WHERE campaign_id=? AND event_type=?
           AND region=? AND actor_id=? AND target_id=?
           AND sensitivity='PUBLIC' AND scope_type='WORLD' ORDER BY id""",
        (
            campaign_id,
            INSTITUTION_FAVOR_SOURCE_EVENT,
            setup["source_region"],
            setup["operator_npc_id"],
            setup["beneficiary_npc_id"],
        ),
    ).fetchall():
        payload = engine._loads(row["payload_json"] or "{}")
        if isinstance(payload, Mapping) and payload.get("setup_id") == setup["policy_id"]:
            condition_event_id = int(row["id"])
            break
    if condition_event_id is None:
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        condition_event_id = int(
            engine._insert_event(
                db,
                campaign_id,
                int(campaign["revision"]) + 1,
                INSTITUTION_FAVOR_SOURCE_EVENT,
                f"{beneficiary['name']} needs 1 {quote['name']}.",
                region=setup["source_region"],
                actor_id=setup["operator_npc_id"],
                target_id=setup["beneficiary_npc_id"],
                payload={
                    "setup_id": setup["policy_id"],
                    "item_id": setup["item_id"],
                    "qty": 1.0,
                },
                world_time_override=str(campaign["world_time"]),
                sensitivity="PUBLIC",
                scope_type="WORLD",
            )
        )
    return {
        "setup": setup,
        "template": template,
        "policy": policy,
        "condition_event_id": condition_event_id,
    }
