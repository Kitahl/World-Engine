"""Versioned, explicit item defaults for the current generated human world.

This is a new-game-only profile.  It prepares source payload rows before the
authoring digest and installs policy records only during that same promotion; it
does not retrofit saves or infer physiology from a name/species string.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime
from math import isfinite
from typing import Any

from .public_visibility import animal_actor, is_publicly_visible

LEGACY_ITEM_PROFILE = "WE-ITEM-HUMAN-1.0"
ITEM_PROFILE = "WE-ITEM-HUMAN-1.1"
_SUPPORTED_ITEM_PROFILES = frozenset({LEGACY_ITEM_PROFILE, ITEM_PROFILE})
_MAX_GENERATED_PRODUCERS = 20
_AUTONOMOUS_CRAFTING_CONTRACT = "WE-AUTONOMOUS-CRAFTING-1.0"
MAX_GENERATED_POLICY_INVENTORIES = 320
_HUMANOID_PROFILE = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"feet": 2, "hands": 2, "head": 1, "torso": 1},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["consumable"]},
}
# This profile deliberately changes the *generated* citizen hunger trajectory
# before its authoring digest.  Simulation need drift is mean reversion, so the
# legacy 35/35 profile never becomes hungry.  Starting at 35 and reverting
# halfway to 100 each daily boundary produces 67.5 then 83.75; a 60-point meal
# returns the need to 23.75, below the policy reset threshold.
_HUMAN_HUNGER_PROFILE = {
    "value": 35.0,
    "baseline": 100.0,
    "drift_per_day": 0.5,
    "curve": "threshold",
}
_HUNGER_TRIGGER = 70.0
_HUNGER_RESET_BELOW = 40.0
_HUNGER_RELIEF = 60.0


def new_game_items() -> dict[str, str]:
    return {"contract": ITEM_PROFILE}


def normalize_item_profile(value: Any) -> dict[str, str]:
    if (not isinstance(value, Mapping) or set(value) != {"contract"}
            or value["contract"] not in _SUPPORTED_ITEM_PROFILES):
        raise ValueError("unsupported item profile; use an explicit versioned profile")
    return {"contract": str(value["contract"])}


def _provisions_id(payload: Mapping[str, Any]) -> str:
    matches = [str(row["id"]) for row in payload.get("items", [])
               if isinstance(row, Mapping) and str(row.get("id", "")).endswith("__item_provisions")]
    if len(matches) != 1:
        raise ValueError("generated item profile requires one exact provisions item")
    return matches[0]


def _human_profile_npcs(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Use the same eligible actors for starter stock, stations and installed policies."""
    return sorted(
        (row for row in payload.get("npcs", [])
         if isinstance(row, Mapping) and not animal_actor(row.get("stats"))),
        key=lambda row: str(row["id"]),
    )


def _prepare_generated_production(payload: dict[str, Any]) -> dict[str, str]:
    """Author bounded local NPC stations from existing recipes and stock."""
    producers = payload.get("economy_producers")
    recipes = payload.get("recipes")
    inventories = payload.get("economy_inventories")
    if not all(isinstance(rows, list) for rows in (producers, recipes, inventories)):
        return {}
    remaining = _MAX_GENERATED_PRODUCERS - len(producers)
    sites = {str(row["id"]) for row in payload.get("locations", [])}
    provisions_id = _provisions_id(payload)
    matching_recipes = [row for row in recipes if isinstance(row, dict)
                        and row.get("output_item_id") == provisions_id]
    # Both a town mill and a hunter's cookfire can make provisions. Only
    # the economy recipe supplies the town's autonomous production clock.
    economic = [row for row in matching_recipes
                if isinstance(row.get("metadata"), Mapping)
                and row["metadata"].get("economy_recipe") is True]
    if len(economic) > 1:
        raise ValueError("mark only one provisions recipe as economy_recipe for NPC stations")
    if economic:
        recipe = economic[0]
    elif len(matching_recipes) == 1 and not (
        isinstance(matching_recipes[0].get("metadata"), Mapping)
        and matching_recipes[0]["metadata"].get("player_craftable") is True
    ):
        # Older authored profiles had one unmarked recipe.
        recipe = matching_recipes[0]
    else:
        return {site: "no_economy_recipe" for site in sites}
    inputs = recipe.get("inputs")
    if not isinstance(inputs, Mapping) or not inputs:
        raise ValueError("provide at least one input for the NPC provisions recipe")
    required = {str(item_id): float(amount) for item_id, amount in inputs.items()}
    if any(not isfinite(amount) or amount <= 0 for amount in required.values()):
        raise ValueError("provide finite positive quantities for the NPC provisions recipe")
    stock = {(str(row.get("owner_kind")), str(row.get("owner_id")),
              str(row.get("item_id"))): row
             for row in inventories if isinstance(row, dict)}
    keepers_by_location: dict[str, Mapping[str, Any]] = {}
    for npc in _human_profile_npcs(payload):
        location_id = str(npc.get("location") or "")
        if (location_id and location_id not in keepers_by_location
                and npc.get("status", "alive") == "alive" and npc.get("hp", 1) > 0
                and is_publicly_visible(npc.get("stats", {}))):
            keepers_by_location[location_id] = npc
    # Keep the decision beside its source. The manifest receives only the
    # outcome, never private stock quantities or the identity of an operator.
    outcomes = {}
    selected = []
    for location_id in sorted(sites if "locations" in payload else keepers_by_location):
        if location_id not in keepers_by_location:
            outcomes[location_id] = "no_local_operator"
        elif not all(
            (source := stock.get(("location", location_id, item_id))) is not None
            and is_publicly_visible(source.get("metadata", {}))
            and isfinite(qty := float(source.get("qty", 0.0))) and qty >= amount
            for item_id, amount in required.items()
        ):
            outcomes[location_id] = "insufficient_inputs"
        elif len(selected) >= remaining:
            outcomes[location_id] = "producer_limit"
        else:
            selected.append((location_id, keepers_by_location[location_id]))
            outcomes[location_id] = "configured"
    if not selected:
        return outcomes
    metadata = recipe.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        raise TypeError("generated recipe metadata must be an object")
    autonomous = {
        "contract": _AUTONOMOUS_CRAFTING_CONTRACT,
        "work_mode": "producer_clock",
        "required_body_tags": ["humanoid"],
        "required_manipulators": {"hand": 1},
    }
    if "autonomous_crafting" in metadata and metadata["autonomous_crafting"] != autonomous:
        raise ValueError("generated recipe has a conflicting autonomous crafting contract")
    metadata["autonomous_crafting"] = autonomous
    existing_producer_ids = {str(row.get("id")) for row in producers
                             if isinstance(row, Mapping)}
    for location_id, selected_npc in selected:
        npc_id = str(selected_npc["id"])
        producer_id = f"{npc_id}__producer_autonomous_provisions"
        if producer_id in existing_producer_ids:
            raise ValueError("generated autonomous producer id collides")
        for item_id, amount in sorted(required.items()):
            source = stock[("location", location_id, item_id)]
            source["qty"] = float(source["qty"]) - amount
            target = stock.get(("npc", npc_id, item_id))
            if target is None:
                target = {"owner_kind": "npc", "owner_id": npc_id,
                          "item_id": item_id, "qty": amount, "metadata": {
                              "item_strategy_profile": ITEM_PROFILE,
                              "source_location_id": location_id,
                          }}
                inventories.append(target)
                stock[("npc", npc_id, item_id)] = target
            else:
                target["qty"] = float(target.get("qty", 0.0)) + amount
        producers.append({
            "id": producer_id,
            "location_id": location_id,
            "owner_kind": "npc",
            "owner_id": npc_id,
            "recipe_id": str(recipe["id"]),
            "batches_per_day": 0.0,
            "max_batches_per_step": 24,
            "active": True,
            "state": {
                "item_strategy_profile": ITEM_PROFILE,
                "activity": "local_npc_provisions_station",
                "starter_input_batches": 1,
                "input_restock": "local_market_target",
            },
        })
        existing_producer_ids.add(producer_id)
    return outcomes


def _prepare_generated_hunger(payload: dict[str, Any]) -> None:
    """Apply the explicit current-profile hunger cadence to its citizen archetype.

    A payload without the generated citizen archetype is left alone: this keeps
    small authoring fixtures usable while the new-game profile remains scoped
    to the only generated archetype it names.
    """
    for archetype in payload.get("archetypes", []):
        if not isinstance(archetype, dict) or not str(archetype.get("id", "")).endswith("__archetype_citizen"):
            continue
        needs = archetype.get("needs")
        if not isinstance(needs, dict) or not isinstance(needs.get("hunger"), dict):
            raise ValueError("generated citizen must define hunger for item profile")
        needs["hunger"] = dict(_HUMAN_HUNGER_PROFILE)
        return


def prepare_generated_items(payload: dict[str, Any], profile: Mapping[str, Any]) -> dict[str, str]:
    """Move bounded authored provisions to named NPCs before payload hashing.

    No inventory is minted: each one-unit NPC provision is debited from the
    matching generated location inventory.  A location without enough authored
    stock simply leaves that NPC without a starter row; later policy evaluation
    remains blocked rather than fabricating food.
    """
    contract = normalize_item_profile(profile)["contract"]
    _prepare_generated_hunger(payload)
    provisions_id = _provisions_id(payload)
    item = next(row for row in payload["items"] if row["id"] == provisions_id)
    tags = item.setdefault("tags", [])
    if not isinstance(tags, list) or "consumable" not in tags:
        raise ValueError("generated provisions must carry the authored consumable tag")
    npcs = _human_profile_npcs(payload)
    if len(npcs) > MAX_GENERATED_POLICY_INVENTORIES:
        raise ValueError("generated NPC policy inventory budget exceeded")
    inventories = payload.get("economy_inventories")
    if not isinstance(inventories, list):
        raise ValueError("generated item profile requires economy_inventories")
    location_stock: dict[str, dict[str, Any]] = {}
    for row in inventories:
        if (isinstance(row, dict) and row.get("owner_kind") == "location"
                and row.get("item_id") == provisions_id):
            location_stock[str(row.get("owner_id"))] = row
    existing = {(str(row.get("owner_kind")), str(row.get("owner_id")), str(row.get("item_id")))
                for row in inventories if isinstance(row, Mapping)}
    for npc in npcs:
        npc_id, location_id = str(npc["id"]), str(npc.get("location") or "")
        source = location_stock.get(location_id)
        key = ("npc", npc_id, provisions_id)
        if (source is None or key in existing or not is_publicly_visible(source.get("metadata", {}))
                or not isfinite(qty := float(source.get("qty", 0))) or qty < 1):
            continue
        source["qty"] = qty - 1.0
        inventories.append({"owner_kind": "npc", "owner_id": npc_id, "item_id": provisions_id,
                            "qty": 1.0, "metadata": {"starter_item_profile": contract,
                            "source_location_id": location_id}})
        existing.add(key)
    if contract == ITEM_PROFILE:
        return _prepare_generated_production(payload)
    return {}


def install_generated_items_db(engine: Any, db: Any, campaign_id: str, payload: Mapping[str, Any], *, revision: int, when: datetime) -> None:
    """Install digest-bound profiles and NPC hunger policies in the promotion DB txn."""
    from .item_logistics import ItemLogisticsKernel
    from .item_policies import ItemPolicyKernel

    generation = payload.get("_generation") or {}
    profile = generation.get("item_management_profile")
    if profile is None:
        return
    contract = normalize_item_profile(profile)["contract"]
    provisions_id = _provisions_id(payload)
    kernel = ItemPolicyKernel(engine)
    logistics = ItemLogisticsKernel(engine)
    from .creature_setup import player_start
    characters = [] if player_start(payload) else sorted(
        str(row["id"]) for row in payload.get("characters", []) if isinstance(row, Mapping))
    npcs = [str(row["id"]) for row in _human_profile_npcs(payload)]
    if len(npcs) > MAX_GENERATED_POLICY_INVENTORIES:
        raise ValueError("generated NPC policy inventory budget exceeded")
    for actor_kind, actor_ids in (("character", characters), ("npc", npcs)):
        for actor_id in actor_ids:
            kernel.configure_actor_profile_db(db, campaign_id, actor_kind, actor_id, **_HUMANOID_PROFILE)
    strategy = None
    if contract == ITEM_PROFILE:
        from .item_strategy import ItemStrategyKernel
        strategy = ItemStrategyKernel(engine)
    for npc_id in npcs:
        if db.execute("SELECT 1 FROM npc_needs WHERE campaign_id=? AND npc_id=? AND need='hunger'", (campaign_id, npc_id)).fetchone() is None:
            continue
        kernel.configure_db(
            db, campaign_id, f"item_policy_{npc_id}", npc_id,
            need="hunger",
            options=[{"item_id": provisions_id, "need": "hunger", "min_need": _HUNGER_TRIGGER,
                      "quantity": 1.0, "relief": _HUNGER_RELIEF, "utility": 5.0}],
            cadence_days=1, trigger_at=_HUNGER_TRIGGER, reset_below=_HUNGER_RESET_BELOW, cooldown_minutes=0,
        )
        # A restock target is only configuration.  It can spend neither
        # invented stock nor invented funds, and is absent when authoring did
        # not provide a compatible, public local market.
        market = db.execute(
            """SELECT m.id FROM economy_markets AS m
               JOIN economy_market_items AS mi
                 ON mi.campaign_id=m.campaign_id AND mi.market_id=m.id
               JOIN npcs AS n ON n.campaign_id=m.campaign_id
               WHERE m.campaign_id=? AND n.id=? AND m.location_id=n.location
                 AND m.active=1 AND m.visibility='public' AND mi.item_id=? AND mi.enabled=1
               ORDER BY m.id LIMIT 1""",
            (campaign_id, npc_id, provisions_id),
        ).fetchone()
        if market is not None:
            location = db.execute("SELECT location FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone()
            assert location is not None
            logistics.configure_npc_restock_db(
                db, campaign_id, npc_id,
                target_id=f"item_restock_{npc_id}", location_id=str(location["location"]),
                item_id=provisions_id, target_qty=1.0, reorder_point=0.0, order_qty=1.0,
                source_market_id=str(market["id"]), reserve_balance=0.0,
                cadence_hours=24, state={"source": "living_defaults", "need": "hunger"},
            )
    if strategy is not None:
        for producer in sorted(payload.get("economy_producers", []),
                               key=lambda row: str(row.get("id") or "")):
            state = producer.get("state") if isinstance(producer, Mapping) else None
            if (not isinstance(state, Mapping)
                    or state.get("item_strategy_profile") != ITEM_PROFILE
                    or producer.get("owner_kind") != "npc"):
                continue
            npc_id = str(producer["owner_id"])
            policy_id = "itemstrategy:" + hashlib.sha256(
                f"{npc_id}:{producer['id']}".encode()
            ).hexdigest()[:32]
            strategy.configure_production_db(
                db, campaign_id, policy_id, npc_id, str(producer["id"]),
                target_qty=3.0, reorder_point=1.0,
                active_batches_per_day=1.0, cadence_hours=1,
            )
            recipe = next(
                (row for row in payload.get("recipes", [])
                 if isinstance(row, Mapping)
                 and str(row.get("id") or "") == str(producer["recipe_id"])),
                None,
            )
            inputs = recipe.get("inputs") if isinstance(recipe, Mapping) else None
            if not isinstance(inputs, Mapping):
                continue
            for item_id, amount in sorted(inputs.items()):
                amount = float(amount)
                market = db.execute(
                    """SELECT m.id FROM economy_markets AS m
                       JOIN economy_market_items AS mi
                         ON mi.campaign_id=m.campaign_id AND mi.market_id=m.id
                       WHERE m.campaign_id=? AND m.location_id=?
                         AND m.active=1 AND m.visibility='public'
                         AND mi.item_id=? AND mi.enabled=1
                       ORDER BY m.id LIMIT 1""",
                    (campaign_id, str(producer["location_id"]), str(item_id)),
                ).fetchone()
                if market is None:
                    continue
                target_id = "itemrestock:" + hashlib.sha256(
                    f"{npc_id}:{producer['id']}:{item_id}".encode()
                ).hexdigest()[:32]
                logistics.configure_npc_restock_db(
                    db, campaign_id, npc_id,
                    target_id=target_id,
                    location_id=str(producer["location_id"]),
                    item_id=str(item_id),
                    target_qty=amount * 2.0,
                    reorder_point=amount,
                    order_qty=amount,
                    source_market_id=str(market["id"]),
                    reserve_balance=0.0,
                    cadence_hours=24,
                    state={
                        "source": "living_defaults",
                        "purpose": "autonomous_production_input",
                        "producer_id": str(producer["id"]),
                    },
                )


__all__ = ["ITEM_PROFILE", "LEGACY_ITEM_PROFILE", "install_generated_items_db", "new_game_items", "normalize_item_profile", "prepare_generated_items"]
