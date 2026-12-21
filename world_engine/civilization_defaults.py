"""Explicit new-game civilization assumptions, never an old-save retrofit.

The profile scales generated bulk commodities into person-day food units. These
are gameplay units, not empirical nutrition. Low-level generation without this
profile preserves its prior payload. Policies remain data over existing owners.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime

LEGACY_CIVILIZATION_PROFILE = "WE-CIVILIZATION-HUMAN-1.0"
CIVILIZATION_PROFILE_V1_1 = "WE-CIVILIZATION-HUMAN-1.1"
# A new game may opt into the levy convention below.  Keep the older profile
# name separate: several V1.1 branches are deliberate compatibility behavior,
# not aliases for the current default.
CIVILIZATION_PROFILE = "WE-CIVILIZATION-HUMAN-1.2"
_POLITY_CIVILIZATION_PROFILES = frozenset(
    {CIVILIZATION_PROFILE_V1_1, CIVILIZATION_PROFILE}
)
_SUPPORTED_CIVILIZATION_PROFILES = frozenset(
    {LEGACY_CIVILIZATION_PROFILE, *_POLITY_CIVILIZATION_PROFILES}
)
_POLITY_TREASURY = 50.0
_LEVY_SUPPLY_ALLOCATION = 2.0
_LEVY_SOURCE_RESERVE = 2.0
_LEVY_MAX_MANPOWER = 5
_MAX_AUTHORED_COHORTS = 80
_MAX_V1_2_LEVY_COHORTS = 8


def new_game_civilization():
    return {"contract": CIVILIZATION_PROFILE}


def normalize_civilization_profile(value):
    if (not isinstance(value, Mapping) or set(value) != {"contract"}
            or value["contract"] not in _SUPPORTED_CIVILIZATION_PROFILES):
        raise ValueError("unsupported civilization profile; use an explicit versioned profile")
    return {"contract": value["contract"]}


def _prepare_polity_treasuries(payload, authored_controls):
    """Conservatively assign existing local funds to feasible generated polities."""
    factions = {str(row["id"]): row for row in payload.get("factions", [])}
    controls = {str(row.get("location_id")): row for row in (authored_controls or [])
                if isinstance(row, Mapping)}
    npcs = [row for row in payload.get("npcs", []) if isinstance(row, Mapping)]
    balances = payload.get("economy_balances")
    if not isinstance(balances, list):
        raise TypeError("civilization profile requires economy_balances")
    by_key = {
        (str(row.get("owner_kind")), str(row.get("owner_id")), str(row.get("currency_key"))): row
        for row in balances if isinstance(row, Mapping)
    }
    for faction_id, faction in sorted(factions.items()):
        leader_id = str(faction.get("leader_id") or "")
        leader = next((row for row in npcs if str(row.get("id")) == leader_id), None)
        if leader is None:
            continue
        location_id = str(leader.get("location") or "")
        constituents = [row for row in npcs
                        if str(row.get("faction_id") or "") == faction_id
                        and str(row.get("location") or "") == location_id]
        control = controls.get(location_id)
        if (len(constituents) < 2 or control is None
                or str(control.get("controller_faction_id") or "") != faction_id
                or str(control.get("occupation_state") or "") != "controlled"
                or float(control.get("control", 0.0)) <= 0):
            continue
        faction_key = ("faction", faction_id, "gp")
        faction_balance = by_key.get(faction_key)
        existing = float(faction_balance.get("amount", 0.0)) if faction_balance else 0.0
        needed = max(0.0, _POLITY_TREASURY - existing)
        if needed <= 0:
            continue
        source = by_key.get(("location", location_id, "gp"))
        if source is None or float(source.get("amount", 0.0)) + 1e-9 < needed:
            continue
        source["amount"] = float(source["amount"]) - needed
        if faction_balance is None:
            faction_balance = {"owner_kind": "faction", "owner_id": faction_id,
                               "currency_key": "gp", "amount": needed}
            balances.append(faction_balance)
            by_key[faction_key] = faction_balance
        else:
            faction_balance["amount"] = existing + needed


def _levy_id(faction_id, location_id, namespace):
    token = hashlib.sha256(f"{faction_id}:{location_id}:civic-levy-v1".encode()).hexdigest()
    return namespace + "__civic_levy_" + token[:24]


def _prepare_civic_levies(payload, authored_controls, contract):
    """Allocate one small, conserved civic levy per eligible controlled faction.

    This is a profile-authored allocation, not an inference that all residents
    belong to the controller.  The selected civilian cohort is split exactly;
    provisions are moved out of the same controlled municipal inventory and
    retain a fixed source reserve.  If any required source is absent, that
    faction simply has no generated levy policy.
    """
    cohorts = payload.get("population_cohorts")
    inventories = payload.get("economy_inventories")
    if not isinstance(cohorts, list) or not isinstance(inventories, list):
        raise TypeError("civilization military profile requires cohorts and inventories")
    factions = {str(row.get("id")): row for row in payload.get("factions", [])
                if isinstance(row, Mapping) and row.get("id")}
    cohort_limit = _MAX_AUTHORED_COHORTS + min(
        len(factions), _MAX_V1_2_LEVY_COHORTS
    )
    if len(cohorts) >= cohort_limit:
        return
    controls = {str(row.get("location_id")): row for row in (authored_controls or [])
                if isinstance(row, Mapping)}
    items = {str(row.get("id")): row for row in payload.get("items", [])
             if isinstance(row, Mapping) and row.get("id")}
    locations = {str(row.get("id")): row for row in payload.get("locations", [])
                 if isinstance(row, Mapping) and row.get("id")}
    npcs = [row for row in payload.get("npcs", []) if isinstance(row, Mapping)]
    inventory_by_key = {
        (str(row.get("owner_kind")), str(row.get("owner_id")), str(row.get("item_id"))): row
        for row in inventories if isinstance(row, Mapping)
    }
    for faction_id, faction in sorted(factions.items()):
        if len(cohorts) >= cohort_limit:
            break
        leader_id = str(faction.get("leader_id") or "")
        leader = next((row for row in npcs if str(row.get("id")) == leader_id), None)
        location_id = str(leader.get("location") or "") if leader else ""
        control = controls.get(location_id)
        if (not location_id or not control
                or str(control.get("controller_faction_id") or "") != faction_id
                or str(control.get("occupation_state") or "") != "controlled"
                or float(control.get("control", 0.0)) <= 0):
            continue
        source = next((row for row in sorted(cohorts, key=lambda value: str(value.get("id", "")))
                       if str(row.get("location_id")) == location_id
                       and row.get("faction_id") in (None, "")
                       and str(row.get("age_band", "mixed")) in {"adult", "mixed"}
                       and float(row.get("labor_participation", 0.0)) > 0
                       and float(row.get("count", 0.0)) > 1), None)
        if source is None:
            continue
        source_count = float(source["count"])
        levy_count = min(
            _LEVY_MAX_MANPOWER,
            int(source_count * 0.01),
            int(source_count) - 1,
        )
        if levy_count <= 0:
            continue
        provisions = [
            item_id for item_id, item in items.items()
            if isinstance(item.get("metadata"), Mapping)
            and item["metadata"].get("food_unit_profile") == contract
            and float(item["metadata"].get("population_food_units", 0.0)) > 0
        ]
        provision_id = next((item_id for item_id in sorted(provisions)
                             if (row := inventory_by_key.get(("location", location_id, item_id)))
                             and float(row.get("qty", 0.0)) + 1e-9
                             >= _LEVY_SUPPLY_ALLOCATION + _LEVY_SOURCE_RESERVE), None)
        if provision_id is None:
            continue
        supply = inventory_by_key[("location", location_id, provision_id)]
        location_state = locations.get(location_id, {}).get("state") or {}
        faction_state = faction.get("state") or {}
        if not isinstance(location_state, Mapping) or not isinstance(
            faction_state, Mapping
        ):
            raise ValueError("generated civic levy requires bounded source state")
        location_namespace = str(location_state.get("generated_namespace") or "")
        faction_namespace = str(faction_state.get("generated_namespace") or "")
        if (
            location_namespace
            and faction_namespace
            and location_namespace != faction_namespace
        ):
            raise ValueError("generated civic levy namespace mismatch")
        namespace = location_namespace or faction_namespace
        prefix = namespace + "__"
        if (
            not namespace
            or not location_id.startswith(prefix)
            or not faction_id.startswith(prefix)
        ):
            raise ValueError("generated civic levy requires the location namespace")
        levy_id = _levy_id(faction_id, location_id, namespace)
        if any(str(row.get("id")) == levy_id for row in cohorts):
            continue
        source["count"] = source_count - levy_count
        levy = {
            **{key: value for key, value in source.items() if key not in {"id", "count", "faction_id", "state"}},
            "id": levy_id,
            "count": float(levy_count),
            "faction_id": faction_id,
            "state": {
                **dict(source.get("state") or {}),
                "civilization_civic_levy": {
                    "contract": contract,
                    "source_cohort_id": str(source["id"]),
                    "controller_faction_id": faction_id,
                    "allocated_manpower": float(levy_count),
                },
            },
        }
        cohorts.append(levy)
        supply["qty"] = float(supply["qty"]) - _LEVY_SUPPLY_ALLOCATION
        faction_key = ("faction", faction_id, provision_id)
        destination = inventory_by_key.get(faction_key)
        if destination is None:
            destination = {
                "owner_kind": "faction", "owner_id": faction_id,
                "item_id": provision_id, "qty": _LEVY_SUPPLY_ALLOCATION,
                "metadata": {"civilization_civic_levy": levy_id},
            }
            inventories.append(destination)
            inventory_by_key[faction_key] = destination
        else:
            destination["qty"] = float(destination.get("qty", 0.0)) + _LEVY_SUPPLY_ALLOCATION


def prepare_generated_civilization(payload, profile, *, authored_controls=None):
    """Pure preparation before the generated authoring digest is calculated."""
    contract = normalize_civilization_profile(profile)["contract"]
    spatial = payload.get("spatial") or {}
    if spatial.get("mode") != "original":
        raise ValueError("the generated civilization profile requires an original WESPACE world; canonical settings require authored policies")
    factions = sorted(payload.get("factions", []), key=lambda row: row["id"])
    if not factions:
        raise ValueError("civilization profile requires at least one authored faction")
    for location in payload["locations"]:
        state = location.setdefault("state", {})
        state["civilization_profile"] = contract
    # Explicit fictional public traditions for original worlds only. These
    # are affiliations, not secret beliefs or reconstructed setting canon.
    for cohort in payload.get("population_cohorts", []):
        cohort.setdefault("state", {}).setdefault("public_affiliations", {})[
            "culture_affiliations"] = _public_tradition(cohort["location_id"])
    for item in payload.get("items", []):
        units = 500 if item["id"].endswith("__item_provisions") else 250 if item["id"].endswith("__item_grain") else None
        if units is not None:
            item.setdefault("metadata", {}).update({"population_food_units": units,
                                                   "food_unit_profile": contract})
    if contract in _POLITY_CIVILIZATION_PROFILES:
        _prepare_polity_treasuries(payload, authored_controls)
        for link in payload.get("economy_supply_links", []):
            link.setdefault("state", {})["route_policy"] = "fastest_feasible"
    if contract == CIVILIZATION_PROFILE:
        _prepare_civic_levies(payload, authored_controls, contract)


def _scope_id(location_id, domain):
    return "civscope:" + hashlib.sha256(f"{location_id}:{domain}".encode()).hexdigest()[:32]


def _public_tradition(location_id):
    local_share = (0.25, 0.75)[int(hashlib.sha256(location_id.encode()).hexdigest(), 16) % 2]
    return {"local_craft_tradition": local_share, "itinerant_trade_tradition": 1 - local_share}


def install_founded_civilization_db(engine, db, campaign_id, project, receipt, *, revision, when):
    """Carry the source's explicit food policy, not free resources, to a colony.

    No invented market, producer, diet, recursive expansion or player discovery.
    Unconfigured sources remain unconfigured rather than assuming human needs.
    """
    from .civilization import CivilizationKernel

    rows = db.execute(
        """SELECT policy_json FROM civilization_scopes WHERE campaign_id=?
           AND domain='economy' AND faction_id=? AND location_id=? AND enabled=1
           ORDER BY id LIMIT 2""",
        (campaign_id, project["owner_faction_id"], receipt["source_location_id"]),
    ).fetchall()
    if len(rows) != 1:
        return
    policy = engine._loads(rows[0]["policy_json"])
    if not policy.get("enabled", True):
        return
    policy["food"]["market_demand_takeover"] = []
    CivilizationKernel(engine).configure_scope_db(db, campaign_id, {
        "id": _scope_id(receipt["location_id"], "economy"),
        "domain": "economy", "faction_id": project["owner_faction_id"],
        "location_id": receipt["location_id"], "policy": policy,
    }, revision=revision, when=when)


def install_generated_civilization_db(engine, db, campaign_id, payload, *, revision, when: datetime):
    """Install the digest-bound profile after normal owner and map promotion.

    All work is within the author's transaction. Never overwrite control or
    balances. Generated settlements receive the controller authored in their
    payload, not authority inferred from whichever NPC happens to be nearby.
    """
    from .civilization import CivilizationKernel
    from .economy import EconomyKernel
    from .world_systems import WorldSystemsKernel

    profile = (payload.get("_generation") or {}).get("civilization_profile")
    if profile is None:
        return
    contract = normalize_civilization_profile(profile)["contract"]
    if (payload.get("spatial") or {}).get("mode") != "original":
        raise ValueError("generated civilization policies cannot rewrite canonical control")
    factions = {row["id"] for row in payload["factions"]}
    items = {row["id"] for row in payload["items"]}
    timber = sorted(item for item in items if item.endswith("__item_timber"))
    if len(timber) != 1:
        raise ValueError("civilization construction requires one exact authored timber item")
    civ = CivilizationKernel(engine)
    authored_controls = {row["location_id"]: row for row in
        (payload.get("_generation") or {}).get("runtime", {}).get("politics_controls", [])}
    controlled_by_faction = {}
    for location_id, authored in authored_controls.items():
        controlled_by_faction.setdefault(authored.get("controller_faction_id"), []).append(location_id)
    infrastructure_sources = {
        faction_id: min(location_ids)
        for faction_id, location_ids in controlled_by_faction.items()
        if faction_id in factions and len(location_ids) >= 2
    }
    faction_rows = {str(row["id"]): row for row in payload.get("factions", [])}
    expansion_biomes = []
    provisions = sorted(item for item in items if item.endswith("__item_provisions"))
    if contract in _POLITY_CIVILIZATION_PROFILES:
        from .spatial import _mapwright
        mapwright, _ = _mapwright()
        terrain = mapwright.TerrainResult.from_dict(payload["spatial"]["atlas"]["terrain"])
        # Human-profile suitability, not an invented soil-yield model. Other
        # settlement types can author different viable biomes explicitly.
        expansion_biomes = sorted({cell.biome.name.lower() for cell in terrain.cells
                                   if not cell.is_water and not cell.is_lake
                                   and cell.biome.name.lower() in {"plains", "forest", "hills"}})
    for location in sorted(payload["locations"], key=lambda row: row["id"]):
        location_id = location["id"]
        state = location.get("state") or {}
        authored = authored_controls.get(location_id) or {}
        controller = authored.get("controller_faction_id")
        if controller not in factions or state.get("civilization_profile") != contract:
            raise ValueError("generated civilization control is not bound to the authored profile")
        actual = db.execute("SELECT controller_faction_id,control,occupation_state FROM politics_territorial_control "
                            "WHERE campaign_id=? AND location_id=?", (campaign_id, location_id)).fetchone()
        if not actual or actual["controller_faction_id"] != controller or actual["occupation_state"] != "controlled" or float(actual["control"]) <= 0:
            raise ValueError("civilization policy requires the control already installed by the Politics authoring owner")
        WorldSystemsKernel(engine).prepare_surface_db(db, campaign_id, location_id)
        food_pairs = [{"market_id": row["market_id"], "item_id": row["item_id"]}
                      for row in payload.get("economy_market_items", [])
                      if any(m["id"] == row["market_id"] and m["location_id"] == location_id
                             for m in payload.get("economy_markets", []))
                      and (row["item_id"].endswith("__item_provisions") or row["item_id"].endswith("__item_grain"))]
        economy_policy = {
            "enabled": True, "allow_location_budget": True, "allow_local_public_markets": True,
            "currency_key": "gp", "food": {"daily_units_per_person": 1,
                "reserve_floor_days": 2, "max_purchase_units_per_day": 100_000,
                "market_demand_takeover": food_pairs},
        }
        economy_scope = _scope_id(location_id, "economy")
        civ.configure_scope_db(db, campaign_id, {"id": economy_scope,
            "domain": "economy", "faction_id": controller, "location_id": location_id,
            "policy": economy_policy}, revision=revision, when=when)
        # Suppress the replaced abstract sink before the FIRST economy hour,
        # not after a day's stock has already been consumed twice.
        EconomyKernel(engine).reconcile_civilization_market_demand_db(
            db, campaign_id, economy_scope, location_id,
            {(pair["market_id"], pair["item_id"]) for pair in food_pairs},
        )
        services = (("guard", "Watch Post"), ("healer", "Infirmary"),
                    ("lodging", "Lodging House"), ("food_market", "Market Hall"),
                    ("sanitation", "Sanitation Works"), ("housing", "Homes"),
                    ("water", "Water Works"))
        blueprints = [{"id": f"{kind}_v1", "service_kind": kind, "name": name,
            "capacity": 10, "work_required": 32,
            "currency": {"key": "gp", "amount": 10},
            "material": {"item_id": timber[0], "amount": 2, "structural_material": "wood"},
            "labor": {"occupation": "general", "amount": 4},
            "footprint": {"width": 6, "height": 6},
            "physical": {"terrain": f"wood {name.lower()}", "terrain_hp": 40},
            # These defaults are named civic buildings. Open works such as
            # wells, fields, roads, bridges, and freestanding walls author
            # ``enterable: false`` instead and never receive a fake room.
            "enterable": True}
            for kind, name in services]
        civ.configure_scope_db(db, campaign_id, {"id": _scope_id(location_id, "settlement"),
            "domain": "settlement", "faction_id": controller, "location_id": location_id,
            "policy": {"enabled": True, "municipal_budget": True,
                       "canonical_local_development": False, "blueprints": blueprints}},
            revision=revision, when=when)
        if (contract in _POLITY_CIVILIZATION_PROFILES
                and infrastructure_sources.get(controller) == location_id):
            civ.configure_scope_db(db, campaign_id, {
                "id": _scope_id(location_id, "infrastructure"),
                "domain": "settlement", "faction_id": controller,
                "location_id": location_id,
                "cadence_minutes": 720,
                "policy": {"infrastructure": {
                    "enabled": True, "municipal_budget": True,
                    "allow_canonical_routes": False, "max_distance_miles": 500.0,
                    "blueprints": [{
                        "id": "civic-road-v1", "name": "Civic Road", "kind": "road",
                        "work_per_mile": 0.08,
                        "currency": {"key": "gp", "amount_per_mile": 0.2},
                        "material": {"item_id": timber[0], "amount_per_mile": 0.01},
                        "labor": {"occupation": "general", "amount": 2.0},
                        "economy": {"capacity_qty_per_day": 50.0, "risk": 0.05,
                                    "cost_per_qty": 0.1},
                    }],
                }},
            }, revision=revision, when=when)
        if contract in _POLITY_CIVILIZATION_PROFILES and expansion_biomes and len(provisions) == 1:
            civ.configure_scope_db(db, campaign_id, {
                "id": _scope_id(location_id, "expansion"),
                "domain": "settlement", "faction_id": controller,
                "location_id": location_id, "cadence_minutes": 10080,
                "policy": {"expansion": {
                    "enabled": True, "municipal_budget": True,
                    "colonist_count": 20, "min_source_population": 200,
                    "min_settlement_distance_miles": 15.0,
                    "max_source_distance_miles": 150.0,
                    "name_prefix": f"{location['name'][:90]} Outpost",
                    "allowed_biomes": expansion_biomes, "biome_scores": {},
                    "viability": {
                        "cooldown_days": 180,
                        "minimum_elapsed_days": 60,
                        "catchment_radius_steps": 1,
                        "minimum_usable_cells": 3,
                        "require_freshwater": True,
                        "minimum_currency_reserve": 25.0,
                        "minimum_supply_reserve": 1.0,
                        "minimum_source_food_days": 7.0,
                        "daily_food_units_per_person": 1.0,
                        "construction_material": {
                            "item_id": timber[0], "amount": 20.0,
                            "minimum_source_reserve": 5.0,
                        },
                    },
                    "founding": {
                        "work_required": 20.0,
                        "currency": {"key": "gp", "amount": 5.0},
                        "supplies": {"item_id": provisions[0], "amount": 5.0},
                        "labor": {"occupation": "general", "amount": 2.0},
                        "economy": {"capacity_qty_per_day": 25.0,
                                    "risk": 0.05, "cost_per_qty": 0.0},
                    },
                }},
            }, revision=revision, when=when)
        # Guilds emerge only if actual local residents can contribute and a
        # measured service need remains. No memberships or money are invented.
        founders = sorted(row["id"] for row in payload.get("npcs", []))[:64]
        if len(founders) >= 2:
            guild_id = "guild:" + hashlib.sha256(location_id.encode()).hexdigest()[:24]
            civ.configure_scope_db(db, campaign_id, {"id": _scope_id(location_id, "society"),
                "domain": "society", "faction_id": controller, "location_id": location_id,
                "policy": {"allowed_kinds": ["society.form_organization", "society.dissolve_organization"],
                    "dissolutions": [{"id": "empty-guild-v1", "organization_faction_id": guild_id, "base_score": 10}],
                    "formations": [{
                    "id": "local-provisioners-v1", "faction_id": guild_id,
                    "name": f"{location['name']} Provisioners Guild", "kind": "guild",
                    "service_kind": "food_market", "minimum_gap": 0.5,
                    "eligible_npc_ids": founders, "minimum_members": 2, "maximum_members": 8,
                    "currency_key": "gp", "contribution_each": 1,
                    "roles": [{"id": "steward", "title": "Steward", "rank": 10,
                               "succession_enabled": True, "state": {}}],
                    "leader_role_id": "steward", "objectives": ["Improve local provisioning"],
                    "agency_objectives": [], "visibility": "public"}]}},
                revision=revision, when=when)
        civ.configure_scope_db(db, campaign_id, {"id": _scope_id(location_id, "strategy"),
            "domain": "strategy", "faction_id": controller, "location_id": location_id,
            "policy": {"allowed_kinds": ["strategy.diplomatic_proposal", "strategy.peace_offer", "strategy.respond_proposal"],
                "proposal_responses": [
                    {"id": f"accept-parley-{i}", "proposal_type": "parley",
                     "proposer_faction_ids": sorted(factions - {controller}), "proposal_visibility": "private",
                     "terms": {"topic": topic}, "response": "accept", "base_score": 20}
                    for i, topic in enumerate(("address existing grievance", "discuss existing claim"))
                    if factions - {controller}],
                "diplomatic_proposals": [
                    {"id": "grievance-parley-v1", "trigger_kind": "grievance", "proposal_type": "parley",
                     "terms": {"topic": "address existing grievance"}, "visibility": "private"},
                    {"id": "claim-parley-v1", "trigger_kind": "claim", "proposal_type": "parley",
                     "terms": {"topic": "discuss existing claim"}, "visibility": "private"},
                    {"id": "peace-talks-v1", "trigger_kind": "war", "proposal_type": "peace_talks",
                     "terms": {"topic": "negotiate an existing conflict"}, "visibility": "private"},
                ]}}, revision=revision, when=when)
        if contract in _POLITY_CIVILIZATION_PROFILES:
            faction = faction_rows[controller]
            leader_id = str(faction.get("leader_id") or "")
            residents = db.execute(
                """SELECT id FROM npcs WHERE campaign_id=? AND faction_id=?
                   AND location=? AND status='alive' AND hp>0 ORDER BY id LIMIT 33""",
                (campaign_id, controller, location_id),
            ).fetchall()
            constituent_ids = [str(row["id"]) for row in residents]
            treasury = db.execute(
                """SELECT amount FROM owner_balances WHERE campaign_id=?
                   AND owner_kind='faction' AND owner_id=? AND currency_key='gp'""",
                (campaign_id, controller),
            ).fetchone()
            if (leader_id in constituent_ids and 2 <= len(constituent_ids) <= 32
                    and treasury is not None
                    and float(treasury["amount"]) + 1e-9 >= _POLITY_TREASURY):
                polity_policy = {
                    "allowed_kinds": ["polity.found"],
                    "founding": {
                        "id": "generated-charter-v1", "base_score": 100,
                        "currency_key": "gp", "minimum_treasury": _POLITY_TREASURY,
                        "constituent_ids": constituent_ids, "leader_id": leader_id,
                        "government_role_id": "steward",
                        "government_role_title": "Steward",
                        "objectives": list(faction.get("goals") or ["Protect local interests"]),
                        "visibility": "public",
                    },
                }
                if contract == CIVILIZATION_PROFILE:
                    from .generated_military_policy import generated_military_policy_db

                    military_policy = generated_military_policy_db(
                        engine, db, campaign_id, faction_id=controller,
                        location_id=location_id, profile=contract,
                    )
                    if military_policy is not None:
                        polity_policy["allowed_kinds"].extend(
                            military_policy.pop("allowed_kinds")
                        )
                        polity_policy.update(military_policy)
                civ.configure_scope_db(db, campaign_id, {
                    "id": _scope_id(location_id, "polity"),
                    "domain": "strategy", "faction_id": controller,
                    "location_id": location_id,
                    "policy": {"polity": polity_policy},
                }, revision=revision, when=when)
        civ.configure_scope_db(db, campaign_id, {"id": _scope_id(location_id, "culture"),
            "domain": "culture", "faction_id": controller, "location_id": location_id,
            "policy": {"enabled": True, "lookback_days": 7, "blend_rate": 0.05,
                       "dimensions": {"culture_affiliations": {
                           "labels": sorted(_public_tradition(location_id)),
                           "initial_distribution": _public_tradition(location_id)}}}},
            revision=revision, when=when)
        local_producers = [row for row in payload.get("economy_producers", [])
                           if row["location_id"] == location_id]
        if local_producers:
            civ.configure_scope_db(db, campaign_id, {"id": _scope_id(location_id, "research"),
                "domain": "research", "faction_id": controller, "location_id": location_id,
                "policy": {"allowed_kinds": ["research.start", "research.adopt"],
                    "allow_location_producers": True, "municipal_budget": True,
                    "programs": [{"id": "local-work-methods-v1", "foundational": True,
                        "name": "Improve local production methods", "project_kind": "research_program",
                        "work_required": 24,
                        "requirements": [{"resource_kind": "currency", "resource_key": "gp", "amount": 15},
                                         {"resource_kind": "labor", "resource_key": "general", "amount": 2}],
                        "prerequisite_project_ids": [], "prerequisite_adoption_ids": [],
                        "producer_ids": sorted(row["id"] for row in local_producers),
                        "rate_multiplier": 1.1,
                        "maximum_batches_per_day": max(float(row["batches_per_day"]) for row in local_producers) * 1.1,
                        "visibility": "public", "base_score": 1}]}},
                revision=revision, when=when)
