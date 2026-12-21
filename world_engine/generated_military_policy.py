"""Conservative V1.2 generated polity policy over already-promoted resources.

The helper is intentionally a selector, not a military writer.  Civilization's
existing polity adapter still validates candidates and Politics remains the
only writer for commitments, forces, wars, raids, losses, and control.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any


MILITARY_PROFILE = "WE-CIVILIZATION-HUMAN-1.2"
_FORCE_CURRENCY_COST = 1.0
_FORCE_SUPPLY = 1.0
_RAID_SUPPLY = 1.0
_DEPLOY_SUPPLY_COST = 1.0
_WAR_TREASURY_FLOOR = 25.0


def _id(*parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
    return "gmp:" + digest[:32]


def _amount(value: Any) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if math.isfinite(result) else 0.0


def _levy_row(db, engine, campaign_id: str, faction_id: str, location_id: str):
    rows = db.execute(
        """SELECT id,count,state_json FROM population_cohorts
           WHERE campaign_id=? AND faction_id=? AND location_id=?
           ORDER BY id""",
        (campaign_id, faction_id, location_id),
    ).fetchall()
    for row in rows:
        state = engine._loads(row["state_json"] or "{}")
        levy = state.get("civilization_civic_levy") if isinstance(state, Mapping) else None
        if (isinstance(levy, Mapping)
                and levy.get("contract") == MILITARY_PROFILE
                and levy.get("controller_faction_id") == faction_id
                and _amount(row["count"]) > 0):
            return row
    return None


def _faction_supply(db, campaign_id: str, faction_id: str):
    return db.execute(
        """SELECT i.item_id,i.qty,i.metadata_json FROM inventories AS i
           WHERE i.campaign_id=? AND i.owner_kind='faction' AND i.owner_id=?
           ORDER BY i.item_id""",
        (campaign_id, faction_id),
    ).fetchall()


def _usable_supply(db, engine, campaign_id: str, faction_id: str, *, needed: float):
    for row in _faction_supply(db, campaign_id, faction_id):
        metadata = engine._loads(row["metadata_json"] or "{}")
        if (isinstance(metadata, Mapping)
                and metadata.get("civilization_civic_levy")
                and _amount(row["qty"]) + 1e-9 >= needed):
            return str(row["item_id"])
    return None


def _balance(db, campaign_id: str, faction_id: str) -> float:
    row = db.execute(
        """SELECT amount FROM owner_balances WHERE campaign_id=?
           AND owner_kind='faction' AND owner_id=? AND currency_key='gp'""",
        (campaign_id, faction_id),
    ).fetchone()
    return _amount(row["amount"]) if row else 0.0


def _controlled(db, campaign_id: str, faction_id: str, location_id: str) -> bool:
    row = db.execute(
        """SELECT 1 FROM politics_territorial_control WHERE campaign_id=?
           AND location_id=? AND controller_faction_id=?
           AND occupation_state='controlled' AND control>0""",
        (campaign_id, location_id, faction_id),
    ).fetchone()
    return row is not None


def _founding_ready(db, campaign_id: str, faction_id: str, location_id: str) -> bool:
    """Mirror the generated charter's eligibility before binding future forces."""
    faction = db.execute(
        """SELECT leader_id FROM factions WHERE campaign_id=? AND id=?""",
        (campaign_id, faction_id),
    ).fetchone()
    if not faction or not faction["leader_id"]:
        return False
    residents = db.execute(
        """SELECT id FROM npcs WHERE campaign_id=? AND faction_id=?
           AND location=? AND status='alive' AND hp>0 ORDER BY id LIMIT 33""",
        (campaign_id, faction_id, location_id),
    ).fetchall()
    resident_ids = {str(row["id"]) for row in residents}
    return (
        str(faction["leader_id"]) in resident_ids
        and 2 <= len(resident_ids) <= 32
        and _balance(db, campaign_id, faction_id) + 1e-9 >= 50.0
    )


def _defender_ready(db, engine, campaign_id: str, faction_id: str, location_id: str) -> bool:
    return bool(
        _controlled(db, campaign_id, faction_id, location_id)
        and _founding_ready(db, campaign_id, faction_id, location_id)
        and _levy_row(db, engine, campaign_id, faction_id, location_id)
        and _usable_supply(
            db, engine, campaign_id, faction_id,
            needed=_FORCE_SUPPLY + _RAID_SUPPLY,
        )
        and _balance(db, campaign_id, faction_id) + 1e-9 >= _FORCE_CURRENCY_COST
    )


def _casus_routes(db, campaign_id: str, faction_id: str, home_id: str):
    """Yield only actual bilateral grievances or claims with a controlled target."""
    grievances = db.execute(
        """SELECT g.id,g.against_faction_id,c.location_id,r.id AS route_id
           FROM politics_grievances AS g
           JOIN politics_territorial_control AS c
             ON c.campaign_id=g.campaign_id
            AND c.controller_faction_id=g.against_faction_id
            AND c.occupation_state='controlled' AND c.control>0
           JOIN economy_routes AS r ON r.campaign_id=g.campaign_id AND r.active=1
            AND ((r.from_location_id=? AND r.to_location_id=c.location_id)
              OR (r.to_location_id=? AND r.from_location_id=c.location_id))
           WHERE g.campaign_id=? AND g.aggrieved_faction_id=? AND g.status='active'
             AND g.against_faction_id<>?
           ORDER BY g.id,c.location_id,r.id""",
        (home_id, home_id, campaign_id, faction_id, faction_id),
    ).fetchall()
    for row in grievances:
        yield ("grievance", str(row["id"]), str(row["against_faction_id"]),
               str(row["location_id"]), str(row["route_id"]))
    claims = db.execute(
        """SELECT g.id,c.controller_faction_id,c.location_id,r.id AS route_id
           FROM politics_claims AS g
           JOIN resource_nodes AS n ON n.campaign_id=g.campaign_id
             AND g.target_kind='resource' AND n.id=g.target_id
           JOIN politics_territorial_control AS c
             ON c.campaign_id=g.campaign_id AND c.location_id=n.location_id
            AND c.occupation_state='controlled' AND c.control>0
           JOIN economy_routes AS r ON r.campaign_id=g.campaign_id AND r.active=1
            AND ((r.from_location_id=? AND r.to_location_id=c.location_id)
              OR (r.to_location_id=? AND r.from_location_id=c.location_id))
           WHERE g.campaign_id=? AND g.claimant_faction_id=? AND g.status='active'
             AND c.controller_faction_id<>?
           ORDER BY g.id,c.location_id,r.id""",
        (home_id, home_id, campaign_id, faction_id, faction_id),
    ).fetchall()
    for row in claims:
        yield ("claim", str(row["id"]), str(row["controller_faction_id"]),
               str(row["location_id"]), str(row["route_id"]))


def _active_war_routes(db, campaign_id: str, faction_id: str, home_id: str):
    """Yield existing wars only; this helper never seeds one at installation."""
    rows = db.execute(
        """SELECT w.id,
                  CASE WHEN w.attacker_faction_id=? THEN w.defender_faction_id
                       ELSE w.attacker_faction_id END AS defender_faction_id,
                  c.location_id,r.id AS route_id
           FROM politics_wars AS w
           JOIN politics_territorial_control AS c
             ON c.campaign_id=w.campaign_id
            AND c.controller_faction_id=(CASE WHEN w.attacker_faction_id=?
                                               THEN w.defender_faction_id
                                               ELSE w.attacker_faction_id END)
            AND c.occupation_state='controlled' AND c.control>0
           JOIN economy_routes AS r ON r.campaign_id=w.campaign_id AND r.active=1
            AND ((r.from_location_id=? AND r.to_location_id=c.location_id)
              OR (r.to_location_id=? AND r.from_location_id=c.location_id))
           WHERE w.campaign_id=? AND w.status='active'
             AND (w.attacker_faction_id=? OR w.defender_faction_id=?)
           ORDER BY w.id,c.location_id,r.id""",
        (faction_id, faction_id, home_id, home_id, campaign_id, faction_id, faction_id),
    ).fetchall()
    for row in rows:
        yield ("active_war", str(row["id"]), str(row["defender_faction_id"]),
               str(row["location_id"]), str(row["route_id"]))


def generated_military_policy_db(
    engine,
    db,
    campaign_id: str,
    *,
    faction_id: str,
    location_id: str,
    profile: str,
) -> dict[str, Any] | None:
    """Return one finite V1.2 polity policy, or ``None`` when ineligible.

    Every queried input is a promoted canonical row.  The returned document has
    no mutation semantics by itself; it is consumed by CivilizationPolityKernel.
    """
    if profile != MILITARY_PROFILE or not _controlled(db, campaign_id, faction_id, location_id):
        return None
    levy = _levy_row(db, engine, campaign_id, faction_id, location_id)
    supply_item_id = _usable_supply(
        db, engine, campaign_id, faction_id, needed=_FORCE_SUPPLY + _RAID_SUPPLY
    )
    treasury = _balance(db, campaign_id, faction_id)
    if not levy or not supply_item_id or treasury + 1e-9 < _FORCE_CURRENCY_COST:
        return None
    manpower = _amount(levy["count"])
    if manpower <= 0:
        return None
    force_id = _id(MILITARY_PROFILE, faction_id, location_id, "force")
    policy: dict[str, Any] = {
        "allowed_kinds": ["polity.force.mobilize"],
        "mobilizations": [{
            "id": _id(MILITARY_PROFILE, faction_id, location_id, "mobilize"),
            "base_score": 100,
            "force_id": force_id,
            "name": "Civic Levy",
            "source_cohort_id": str(levy["id"]),
            "manpower": manpower,
            "force_type": "levy",
            "readiness": 0.4,
            "morale": 0.5,
            "currency_key": "gp",
            "currency_cost": _FORCE_CURRENCY_COST,
            "supply_item_id": supply_item_id,
            "supply_qty": _FORCE_SUPPLY,
        }],
    }
    # A chain is intentionally absent unless the other side can independently
    # field a local levy.  That avoids a planned raid which can never resolve.
    if treasury + 1e-9 < _WAR_TREASURY_FLOOR:
        return policy
    selected = next((candidate for candidate in _casus_routes(
        db, campaign_id, faction_id, location_id
    ) if _defender_ready(db, engine, campaign_id, candidate[2], candidate[3])), None)
    if selected is None:
        selected = next((candidate for candidate in _active_war_routes(
            db, campaign_id, faction_id, location_id
        ) if _defender_ready(db, engine, campaign_id, candidate[2], candidate[3])), None)
    if selected is None:
        return policy
    casus_kind, casus_id, defender_id, target_id, route_id = selected
    defender_force_id = _id(MILITARY_PROFILE, defender_id, target_id, "force")
    chain_key = _id(MILITARY_PROFILE, faction_id, defender_id, target_id, casus_kind, casus_id)
    war_id = casus_id if casus_kind == "active_war" else _id(chain_key, "war")
    raid_id = _id(chain_key, "raid")
    policy["allowed_kinds"].extend([
        "polity.raid.plan", "polity.force.deploy",
        "polity.raid.resolve", "polity.territory.occupy",
    ])
    if casus_kind != "active_war":
        policy["allowed_kinds"].append("polity.war.declare")
        policy["war_declarations"] = [{
            "id": _id(chain_key, "declare"), "base_score": 90,
            "war_id": war_id, "defender_faction_id": defender_id,
            "casus_belli_kind": casus_kind, "casus_belli_id": casus_id,
            "goals": [{"kind": "control", "location_id": target_id}],
            "force_id": force_id, "minimum_force_manpower": manpower,
            "currency_key": "gp", "minimum_treasury": _WAR_TREASURY_FLOOR,
        }]
    policy["raids"] = [{
        "id": _id(chain_key, "plan"), "base_score": 80,
        "raid_id": raid_id, "target_faction_id": defender_id,
        "force_id": force_id, "target_location_id": target_id,
        "route_id": route_id, "supply_item_id": supply_item_id,
        "supply_qty": _RAID_SUPPLY,
    }]
    policy["deployments"] = [{
        "id": _id(chain_key, "deploy"), "base_score": 70,
        "force_id": force_id, "destination_location_id": target_id,
        "route_id": route_id, "supply_cost": _DEPLOY_SUPPLY_COST,
    }]
    policy["raid_resolutions"] = [{
        "id": _id(chain_key, "resolve"), "base_score": 60,
        "raid_id": raid_id, "defender_force_id": defender_force_id,
        "resolution_model": "WE-AGGREGATE-BATTLE-1.0",
    }]
    policy["occupations"] = [{
        "id": _id(chain_key, "occupy"), "base_score": 50,
        "raid_id": raid_id, "war_id": war_id, "force_id": force_id,
        "location_id": target_id, "control": 0.55,
    }]
    return policy
