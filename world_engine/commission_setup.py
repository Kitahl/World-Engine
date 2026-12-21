"""Add one staged two-tool offer to the current generated workshop package."""

from math import isfinite

from .action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES
from .business_operating_costs import BUSINESS_OPERATING_COST_KEY
from .public_visibility import animal_actor, is_publicly_visible, public_location, public_road


def _open_road(link):
    meta = link.get("metadata", {})
    return (public_road(meta) and not meta.get("travel_closed")
            and not meta.get("travel_modes_only") and "travel_permit_item" not in meta
            and not meta.get("travel_toll_gp") and isfinite(link["travel_hours"])
            and link["travel_hours"] > 0)


def _delivery(payload, source):
    """Follow the final map, which may have replaced the original economy links."""
    public = {
        place["id"] for place in payload["locations"] if public_location(place["state"])
    }
    candidates = []
    for link in payload["location_links"]:
        start, end = link["from_id"], link["to_id"]
        if end == source and link.get("bidirectional", True):
            start, end = end, start
        if (
            start != source
            or start == end
            or start not in public
            or end not in public
            or not _open_road(link)
            or link["travel_hours"] > MAX_PLAYER_TIME_ADVANCE_MINUTES / 60
        ):
            continue
        candidates.append((end, link["travel_hours"]))
    return min(candidates, default=None)


def add_commission(payload, namespace, *, restock=False):
    """Build only eligible offers. Return diagnostics for the generation manifest alone."""
    def blocked(reason):
        return {"status": "blocked", "reason": reason}

    workshop = next(
        (
            row
            for row in payload.get("economy_producers", [])
            if row["id"] == f"{namespace}__producer_starter_business"
            and BUSINESS_OPERATING_COST_KEY in row["state"]
        ),
        None,
    )
    if not workshop:
        return blocked("missing_workshop")
    source = workshop["location_id"]
    owner = ("location", source)
    market = next(
        (
            row
            for row in payload["economy_markets"]
            if row["location_id"] == source
            and row["currency_key"] == "gp"
            and row["visibility"] == "public"
            and row.get("active", True)
            and (row["owner_kind"], row["owner_id"]) == owner
            and is_publicly_visible(row["state"])
        ),
        None,
    )
    if not market:
        return blocked("no_public_local_market")
    if "commission" in market["state"]:
        return blocked("market_already_committed")
    if (workshop["owner_kind"], workshop["owner_id"]) != owner:
        return blocked("wrong_workshop_owner")
    delivery = _delivery(payload, source)
    if not delivery:
        return blocked("no_open_delivery_route")
    if len(payload["economy_routes"]) >= 96:
        return blocked("route_capacity")
    destination, hours = delivery
    wage, fee = 2, 8
    inputs = {f"{namespace}__item_ore": 2, f"{namespace}__item_timber": 2}
    stock = {
        row["item_id"]: row["qty"]
        for row in payload["economy_inventories"]
        if (row["owner_kind"], row["owner_id"]) == owner and is_publicly_visible(row.get("metadata", {}))
    }
    funds = {
        (row["owner_kind"], row["owner_id"]): row["amount"]
        for row in payload["economy_balances"]
        if row["currency_key"] == "gp"
    }
    if funds.get(owner, 0) < 2 * wage:
        return blocked("unfunded_labor")
    if funds.get(("character", payload["characters"][0]["id"]), 0) < fee:
        return blocked("customer_cannot_pay")
    public_items = {r["id"] for r in payload["items"] if is_publicly_visible(r.get("metadata", {}))}
    if not inputs.keys() <= public_items:
        return blocked("missing_public_material")
    if any(stock.get(item, 0) < qty for item, qty in inputs.items()):
        return blocked("insufficient_materials")

    # Prefer an existing supporting resident. Never change a refusal or assign
    # a job based on an authored person's free-text description.
    available = []
    for npc in payload["npcs"]:
        stats = npc.get("stats", {})
        if (
            npc["location"] == source
            and npc.get("status", "alive") == "alive"
            and npc["hp"] > 0
            and not npc.get("description")
            and is_publicly_visible(stats)
            and not animal_actor(stats)
            and stats.get("commission_worker", True) is True
        ):
            available.append(npc)
    if not available:
        return blocked("no_eligible_worker")
    worker = min(
        available, key=lambda npc: (npc.get("importance") != "supporting", npc["id"])
    )
    worker.setdefault("stats", {})["commission_worker"] = True

    heads, tools = f"{namespace}__item_tool_head", f"{namespace}__item_tool"
    payload["items"].extend(
        [
            {
                "id": heads,
                "name": "Forged tool head and handle",
                "base_price": 6,
                "tags": ["crafted", namespace],
                "metadata": {"unit_increment": 1, "mass_kg": 1, "bulk_l": 1},
            },
            {
                "id": tools,
                "name": "Iron hand tool",
                "base_price": 8,
                "tags": ["crafted", "tool", namespace],
                "metadata": {"unit_increment": 1, "mass_kg": 1, "bulk_l": 1},
            },
        ]
    )
    recipes = [f"{namespace}__recipe_tool_head", f"{namespace}__recipe_tool"]
    for stage, (materials, output) in enumerate(
        ((inputs, heads), ({heads: 2}, tools)), 1
    ):
        payload["recipes"].append(
            {
                "id": recipes[stage - 1],
                "kind": "craft",
                "inputs": materials,
                "output_item_id": output,
                "output_qty": 2,
                "hours": 0.5,
                "metadata": {"public_commission": True, "commission_stage": stage},
            }
        )

    # The fee includes transport. Leave existing trade routes and their prices alone.
    route_id = f"{namespace}__commission_route"
    payload["economy_routes"].append(
        {
            "id": route_id,
            "from_location_id": source,
            "to_location_id": destination,
            "travel_hours": hours,
            "capacity_qty_per_day": 2,
            "active": True,
            "risk": 0,
            "cost_per_qty": 0,
            "state": {"generated_namespace": namespace},
        }
    )
    market["state"]["commission"] = {
        "worker_id": worker["id"],
        "recipe_ids": recipes,
        "destination_id": destination,
        "route_id": route_id,
        "fee_gp": fee,
        "wage_gp": wage,
    }
    supply = (_add_supply_links(payload, namespace, market, destination, hours, inputs)
              if restock else "disabled")
    return {"status": "configured", "location_id": source, "destination_id": destination,
            "travel_hours": hours, "restock": supply}


def _add_supply_links(payload, namespace, market, supplier, hours, inputs):
    """Contract with the pickup town only when its return road exists."""
    source = market["location_id"]
    if not any(
        (
            (road["from_id"], road["to_id"]) == (supplier, source)
            or (
                road.get("bidirectional", True)
                and (road["from_id"], road["to_id"]) == (source, supplier)
            )
        )
        and road["travel_hours"] == hours and _open_road(road)
        for road in payload["location_links"]
    ):
        return "no_open_return_route"
    seller = next(
        (
            m
            for m in payload["economy_markets"]
            if m["location_id"] == supplier
            and m["owner_kind"] == "location"
            and m["owner_id"] == supplier
            and m["currency_key"] == "gp"
            and m["visibility"] == "public"
            and m.get("active", True)
            and is_publicly_visible(m["state"])
        ),
        None,
    )
    if not seller:
        return "no_supplier_market"
    listed = {
        (r["market_id"], r["item_id"])
        for r in payload["economy_market_items"]
        if r.get("enabled", True) and is_publicly_visible(r.get("state", {}))
    }
    route_id = f"{namespace}__workshop_inbound"
    links = []
    for i, (item, batch) in enumerate(sorted(inputs.items())):
        if not all((mid, item) in listed for mid in (market["id"], seller["id"])):
            continue
        links.append(
            dict(
                id=f"{namespace}__workshop_input_{i}",
                source_market_id=seller["id"],
                dest_market_id=market["id"],
                route_id=route_id,
                item_id=item,
                reorder_point=batch,
                reorder_qty=2 * batch,
                source_reserve=batch,
                settle=True,
                enabled=True,
                state={"workshop_restock_v1": True},
            )
        )
    if (
        not links
        or len(payload["economy_routes"]) >= 96
        or len(payload["economy_supply_links"]) + len(links) > 96
    ):
        return "missing_listings" if not links else "supply_capacity"
    payload["economy_routes"].append(
        dict(
            id=route_id,
            from_location_id=supplier,
            to_location_id=source,
            travel_hours=hours,
            capacity_qty_per_day=sum(link["reorder_qty"] for link in links),
            active=True,
            risk=0,
            cost_per_qty=0,
            state={"generated_namespace": namespace},
        )
    )
    payload["economy_supply_links"].extend(links)
    return "configured" if len(links) == len(inputs) else "partial_listings"
