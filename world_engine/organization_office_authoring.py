"""Trusted setup connector for one consent-bound polity office invitation.

The connector installs explicit content authority around an already formed
polity.  It does not found a polity, assign the player, create an accepted
offer, synthesize an Agency goal directly, or grant assets or command mode.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from .organization_offices import OrganizationOfficeKernel
from .organizations import OrganizationKernel


ORGANIZATION_OFFICE_SETUP_VERSION = "WE-ORGANIZATION-OFFICE-SETUP-1.0"
ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION = "WE-ORGANIZATION-OFFICE-SETUP-1.1"
_SOURCE_PREFIX = "polity_authority_condition"
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_SETUP_KEYS = frozenset(
    {
        "contract",
        "policy_id",
        "faction_id",
        "role_id",
        "objective_id",
        "incumbent_npc_id",
        "recipient_id",
        "source_region",
        "terms_summary",
        "offer_lifetime_hours",
        "objective_priority",
        "base_utility",
    }
)
_VACANCY_SETUP_KEYS = _SETUP_KEYS | {"vacancy_succession_enabled"}


class OrganizationOfficeSetupError(ValueError):
    """Fail-closed trusted office setup error."""


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise OrganizationOfficeSetupError(f"invalid {field}")
    return value


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OrganizationOfficeSetupError(f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result) or not -1_000 <= result <= 1_000:
        raise OrganizationOfficeSetupError(
            f"{field} must be finite and between -1000 and 1000"
        )
    return result


def _world_time(value: str | datetime) -> str:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise OrganizationOfficeSetupError(
            "world_time must be an ISO datetime"
        ) from exc
    if parsed.tzinfo is None:
        raise OrganizationOfficeSetupError("world_time must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _source_event_type(campaign_id: str, policy_id: str) -> str:
    material = json.dumps(
        {"campaign_id": campaign_id, "policy_id": policy_id},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    suffix = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return f"{_SOURCE_PREFIX}.{suffix}"


def normalize_organization_office_setup(raw: Any) -> dict[str, Any]:
    """Purely validate one exact optional trusted-authoring setup row."""
    if not isinstance(raw, Mapping):
        raise OrganizationOfficeSetupError(
            "organization office setup has an invalid shape"
        )
    contract = raw.get("contract")
    expected_keys = (
        _SETUP_KEYS if contract == ORGANIZATION_OFFICE_SETUP_VERSION
        else _VACANCY_SETUP_KEYS
        if contract == ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION else None
    )
    if expected_keys is None:
        raise OrganizationOfficeSetupError(
            "unsupported organization office setup contract"
        )
    if set(raw) != expected_keys:
        raise OrganizationOfficeSetupError(
            "organization office setup has an invalid shape"
        )
    vacancy_enabled = (
        raw["vacancy_succession_enabled"]
        if contract == ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION else False
    )
    if not isinstance(vacancy_enabled, bool):
        raise OrganizationOfficeSetupError(
            "vacancy_succession_enabled must be boolean"
        )
    lifetime = raw.get("offer_lifetime_hours")
    if (
        isinstance(lifetime, bool)
        or not isinstance(lifetime, int)
        or not 1 <= lifetime <= 8_760
    ):
        raise OrganizationOfficeSetupError(
            "offer_lifetime_hours must be an integer from 1 to 8760"
        )
    summary = raw.get("terms_summary")
    if (
        not isinstance(summary, str)
        or not summary.strip()
        or len(summary.strip()) > 500
    ):
        raise OrganizationOfficeSetupError(
            "terms_summary must be bounded non-empty text"
        )
    result = {
        "contract": contract,
        **{
            field: _identifier(raw[field], field)
            for field in (
                "policy_id",
                "faction_id",
                "role_id",
                "objective_id",
                "incumbent_npc_id",
                "recipient_id",
                "source_region",
            )
        },
        "terms_summary": summary.strip(),
        "offer_lifetime_hours": lifetime,
        "objective_priority": _finite(
            raw["objective_priority"], "objective_priority"
        ),
        "base_utility": _finite(raw["base_utility"], "base_utility"),
    }
    if contract == ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION:
        result["vacancy_succession_enabled"] = vacancy_enabled
    return result


def _loads_object(engine: Any, raw: Any, field: str) -> dict[str, Any]:
    try:
        value = engine._loads(raw or "{}")
    except (TypeError, ValueError) as exc:
        raise OrganizationOfficeSetupError(f"stored {field} is invalid") from exc
    if not isinstance(value, Mapping):
        raise OrganizationOfficeSetupError(f"stored {field} must be an object")
    return dict(value)


def register_organization_office_setup_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    raw: Any,
    *,
    revision: int,
    world_time: str | datetime,
) -> dict[str, Any]:
    """Install one objective, policy, and source condition transactionally.

    Normal ``OrganizationKernel.synthesize_agency_goals_db`` reconciliation
    turns the typed objective into an NPC goal later.  This function never
    inserts an ``agency_goals`` row and never creates or accepts an offer.
    """
    if not db.in_transaction:
        raise RuntimeError("organization office setup requires an outer transaction")
    campaign_id = _identifier(campaign_id, "campaign_id")
    setup = normalize_organization_office_setup(raw)
    when = _world_time(world_time)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise OrganizationOfficeSetupError("revision must be a non-negative integer")
    if db.execute(
        "SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone() is None:
        raise OrganizationOfficeSetupError("unknown campaign")

    profile = db.execute(
        """SELECT * FROM organization_profiles
           WHERE campaign_id=? AND faction_id=?""",
        (campaign_id, setup["faction_id"]),
    ).fetchone()
    if (
        profile is None
        or str(profile["status"]) != "active"
        or str(profile["kind"]) != "polity"
    ):
        raise OrganizationOfficeSetupError(
            "office setup requires an already formed active polity"
        )
    state = _loads_object(engine, profile["state_json"], "polity state")
    polity = state.get("civilization_polity")
    if (
        not isinstance(polity, Mapping)
        or polity.get("contract") != "WE-CIV-POLITY-1.0"
        or str(polity.get("government_role_id") or "") != setup["role_id"]
        or str(polity.get("founding_location_id") or "")
        != setup["source_region"]
    ):
        raise OrganizationOfficeSetupError(
            "office setup must target the polity's exact government role and location"
        )

    authority = db.execute(
        """SELECT r.holder_kind,r.holder_id,r.succession_enabled,r.state_json,
                  m.status AS membership_status,m.eligible_role_ids_json,
                  n.status AS npc_status,n.hp,n.location,n.faction_id,
                  f.leader_id
           FROM organization_roles AS r
           JOIN organization_memberships AS m
             ON m.campaign_id=r.campaign_id AND m.faction_id=r.faction_id
            AND m.actor_kind='npc' AND m.actor_id=r.holder_id
           JOIN npcs AS n
             ON n.campaign_id=r.campaign_id AND n.id=r.holder_id
           JOIN factions AS f
             ON f.campaign_id=r.campaign_id AND f.id=r.faction_id
           WHERE r.campaign_id=? AND r.faction_id=? AND r.id=?""",
        (campaign_id, setup["faction_id"], setup["role_id"]),
    ).fetchone()
    role_state = (
        _loads_object(engine, authority["state_json"], "government role state")
        if authority is not None
        else {}
    )
    eligible = (
        engine._loads(authority["eligible_role_ids_json"] or "[]")
        if authority is not None
        else []
    )
    if (
        authority is None
        or str(authority["holder_kind"] or "") != "npc"
        or str(authority["holder_id"] or "") != setup["incumbent_npc_id"]
        or not bool(authority["succession_enabled"])
        or role_state.get("government") is not True
        or str(authority["membership_status"]) != "active"
        or not isinstance(eligible, list)
        or setup["role_id"] not in eligible
        or str(authority["npc_status"]) != "alive"
        or int(authority["hp"]) <= 0
        or str(authority["location"]) != setup["source_region"]
        or str(authority["faction_id"] or "") != setup["faction_id"]
        or str(authority["leader_id"] or "") != setup["incumbent_npc_id"]
    ):
        raise OrganizationOfficeSetupError(
            "office setup requires its exact capable local NPC sovereign"
        )
    recipient = db.execute(
        """SELECT status,hp,location FROM characters
           WHERE campaign_id=? AND id=?""",
        (campaign_id, setup["recipient_id"]),
    ).fetchone()
    if (
        recipient is None
        or str(recipient["status"]) != "alive"
        or int(recipient["hp"]) <= 0
        or str(recipient["location"]) != setup["source_region"]
    ):
        raise OrganizationOfficeSetupError(
            "office setup recipient must be a living capable local character"
        )
    if db.execute(
        """SELECT 1 FROM politics_territorial_control
           WHERE campaign_id=? AND location_id=? AND controller_faction_id=?
             AND occupation_state='controlled' AND control>0""",
        (campaign_id, setup["source_region"], setup["faction_id"]),
    ).fetchone() is None:
        raise OrganizationOfficeSetupError(
            "office setup polity must have uncontested local control"
        )

    office = OrganizationOfficeKernel(engine)
    goal_key = office._goal_key(setup["policy_id"])
    objective = {
        "id": setup["objective_id"],
        "role_id": setup["role_id"],
        "priority": setup["objective_priority"],
        "desired_state": {goal_key: True},
    }
    raw_objectives = state.get("agency_objectives", [])
    if not isinstance(raw_objectives, list):
        raise OrganizationOfficeSetupError(
            "stored polity agency_objectives must be an array"
        )
    objectives = [dict(item) if isinstance(item, Mapping) else item for item in raw_objectives]
    matching = [item for item in objectives if isinstance(item, Mapping)
                and str(item.get("id") or "") == setup["objective_id"]]
    if matching and matching != [objective]:
        raise OrganizationOfficeSetupError(
            "office objective id already has different authored content"
        )
    if not matching:
        objectives.append(objective)
    next_state = dict(state)
    next_state["agency_objectives"] = objectives
    organization = OrganizationKernel(engine)
    profile_value, objective_changed = organization._save_profile_db(
        db,
        campaign_id,
        setup["faction_id"],
        kind="polity",
        objectives=engine._loads(profile["objectives_json"] or "[]"),
        visibility=str(profile["visibility"]),
        state=next_state,
        revision=revision,
        world_time=when,
    )

    source_event_type = _source_event_type(campaign_id, setup["policy_id"])
    policy = office.register_policy_db(
        db,
        campaign_id,
        setup["policy_id"],
        faction_id=setup["faction_id"],
        role_id=setup["role_id"],
        objective_id=setup["objective_id"],
        recipient_id=setup["recipient_id"],
        source_event_type=source_event_type,
        source_region=setup["source_region"],
        terms_summary=setup["terms_summary"],
        offer_lifetime_hours=setup["offer_lifetime_hours"],
        base_utility=setup["base_utility"],
        vacancy_succession_enabled=bool(
            setup.get("vacancy_succession_enabled", False)
        ),
    )
    source = db.execute(
        """SELECT id FROM events WHERE campaign_id=? AND event_type=?
             AND region=? AND actor_id=? AND sensitivity='PUBLIC'
             AND scope_type='WORLD' ORDER BY id LIMIT 1""",
        (
            campaign_id,
            source_event_type,
            setup["source_region"],
            setup["incumbent_npc_id"],
        ),
    ).fetchone()
    source_created = source is None
    if source is None:
        source_event_id = engine._insert_event(
            db,
            campaign_id,
            revision,
            source_event_type,
            "A lawful polity authority condition was recorded.",
            region=setup["source_region"],
            actor_id=setup["incumbent_npc_id"],
            payload={"authority": "trusted_authoring", "perceivable": True},
            world_time_override=when,
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )
    else:
        source_event_id = int(source["id"])
    return {
        "setup": setup,
        "profile": profile_value,
        "objective": objective,
        "objective_changed": bool(objective_changed),
        "policy": policy,
        "source_event_type": source_event_type,
        "source_event_id": int(source_event_id),
        "source_created": source_created,
        "goal_creation": "normal_organization_agency_reconciliation",
    }


__all__ = [
    "ORGANIZATION_OFFICE_SETUP_VERSION",
    "ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION",
    "OrganizationOfficeSetupError",
    "normalize_organization_office_setup",
    "register_organization_office_setup_db",
]
