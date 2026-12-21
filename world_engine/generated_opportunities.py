"""Generation-time prerequisites. Never used to authorize actions or populate saves."""

from collections import defaultdict, deque
from heapq import heappop, heappush
from math import ceil, isfinite

from .action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES
from .commission_setup import _open_road
from .player_wilderness import gathering_methods, outdoor_site
from .public_visibility import animal_actor, is_publicly_visible, public_location


class StartUnavailable(ValueError):
    """Only the fixed recovery category crosses the public boundary."""

    def __init__(self, reason, diagnostic):
        super().__init__(diagnostic)
        self.reason = reason


def validate_shift_funds(payload, jobs):
    sites = {r["id"] for r in payload["locations"]}
    seen = set()
    balances = {(r["owner_kind"], r["owner_id"], r["currency_key"]): r["amount"]
                for r in payload["economy_balances"]}
    due = defaultdict(float)
    for job in jobs:
        terms = job["terms"]
        key = terms["employer_kind"], terms["employer_id"], terms["currency_key"]
        if (job["id"] in seen or job["location_id"] not in sites
                or key[:2] != ("location", job["location_id"])):
            raise StartUnavailable("employment", "Generated employment requires unique jobs with a local employer. "
                             "Check the settlement and employer links before starting.")
        seen.add(job["id"])
        if not isfinite(terms["wage_amount"]) or terms["wage_amount"] <= 0 or job["capacity"] < 1:
            raise StartUnavailable("employment", "Missing paid shift or capacity")
        due[key] += terms["wage_amount"] * job["capacity"]
        amount = balances.get(key)
        if amount is None or not isfinite(amount) or amount + 1e-9 < due[key]:
            raise StartUnavailable("employment", f"generated employment at {job['location_id']} lacks one funded shift "
                             "after starting transfers. Reduce wage or job capacity.")


def _walking_links(payload, locations):
    for link in payload["location_links"]:
        start, end = link["from_id"], link["to_id"]
        if (start == end or start not in locations or end not in locations or not _open_road(link)
                or not isfinite(link["travel_hours"])
                or link["travel_hours"] > MAX_PLAYER_TIME_ADVANCE_MINUTES / 60):
            continue
        yield start, end, link
        if link.get("bidirectional", True):
            yield end, start, link


def freight_destination(payload, source, providers):
    """Choose a staffed direct shipment with a walk back after renting storage."""
    places = {p["id"] for p in payload["locations"] if public_location(p["state"])}
    staffed = {npc["location"] for npc in payload["npcs"]
               if providers.get(npc["location"]) == npc["id"]
               and npc.get("status", "alive") == "alive" and npc["hp"] > 0
               and is_publicly_visible(npc.get("stats", {})) and not animal_actor(npc.get("stats", {}))}
    if source not in staffed:
        raise StartUnavailable("staffing", "The starting freight office needs a living, visible local market operator.")
    incoming = defaultdict(list)
    candidates = []
    for start, end, link in _walking_links(payload, places):
        incoming[end].append((start, ceil(link["travel_hours"] * 60)))
        if start == source and end in staffed:
            candidates.append((end, float(link["travel_hours"])))
    # Traverse backwards once. A one-way delivery link can have a different
    # return path. Each walk rounds independently in the public time policy.
    returns = {source: 0}
    queue = [(0, source)]
    while queue:
        elapsed, here = heappop(queue)
        if elapsed != returns[here]:
            continue
        for previous, minutes in incoming[here]:
            total = elapsed + minutes
            if total < returns.get(previous, float("inf")):
                returns[previous] = total
                heappush(queue, (total, previous))
    for end, hours in sorted(candidates):
        if end not in returns:
            continue
        # One minute to dispatch, at most an hour to settle, and expiry
        # must be strictly later. Authoring caps a lease at one year.
        required = returns[end] + 1 + ceil(hours * 60) + 60 + 1
        if required <= 525_600:
            return end, hours, required
    raise StartUnavailable("routes", "Starting freight needs a staffed public depot with an open outbound road "
                     "and a walk back within the storage lease. Check travel times and route permissions.")


def _reachable(payload, locations):
    roads = defaultdict(set)
    for start, end, _ in _walking_links(payload, locations):
        roads[start].add(end)
    queue = deque([payload["characters"][0]["location"]] if payload["characters"] else [])
    visited = set()
    while queue:
        here = queue.popleft()
        if here in locations and here not in visited:
            visited.add(here)
            queue.extend(roads[here] - visited)
    return visited


def site_opportunities(payload, funded_jobs, *, check_start=False):
    """Report default free routes and visible supply before player-specific checks."""
    places = {p["id"]: p for p in payload["locations"] if public_location(p["state"])}
    reachable = _reachable(payload, places)
    vacancies = defaultdict(int)
    for job in funded_jobs:
        if is_publicly_visible(job["metadata"]["advertisement"]):
            vacancies[job["location_id"]] += job["capacity"]
    items = {i["id"]: i for i in payload["items"] if is_publicly_visible(i.get("metadata", {}))}
    stock = {(i["owner_kind"], i["owner_id"], i["item_id"]): i["qty"]
             for i in payload["economy_inventories"]
             if isfinite(i["qty"]) and i["qty"] > 0 and is_publicly_visible(i.get("metadata", {}))}
    markets = {m["id"]: m for m in payload["economy_markets"]
               if m["visibility"] == "public" and m.get("active", True)
               and is_publicly_visible(m["state"])}
    listings = defaultdict(int)
    demanded = defaultdict(int)
    available = {}
    for entry in payload["economy_market_items"]:
        market = markets.get(entry["market_id"])
        item_id = entry["item_id"]
        if (market and item_id in items and entry.get("enabled", True)
                and is_publicly_visible(entry.get("state", {}))
                and (market["owner_kind"], market["owner_id"], item_id) in stock):
            listings[market["location_id"]] += 1
            available[market["id"], item_id] = stock[market["owner_kind"], market["owner_id"], item_id]
            demand = entry.get("demand_per_day", 0)
            if isfinite(demand) and demand > 0:
                demanded[market["location_id"]] += 1
    gathering = defaultdict(int)
    for node in payload["resource_nodes"]:
        site, item = places.get(node["location_id"]), items.get(node["item_id"])
        if not site or not item or node["qty"] <= 0:
            continue
        if gathering_methods(node.get("metadata", {}), item["id"], set(item.get("tags", [])),
                             outdoor_site(set(site.get("tags", [])))):
            gathering[site["id"]] += 1
    sites = []
    residents = defaultdict(set)
    for npc in payload["npcs"]:
        stats = npc.get("stats", {})
        if (npc.get("status", "alive") == "alive" and npc["hp"] > 0
                and is_publicly_visible(stats) and not animal_actor(stats)):
            residents[npc["location"]].add(npc["id"])
    staffed = defaultdict(int)
    lodging = defaultdict(int)
    for market in markets.values():
        here = market["location_id"]
        if (market["state"].get("provider_npc_id") in residents[here]
                and (market["owner_kind"], market["owner_id"]) == ("location", here)):
            staffed[here] += 1
    for service in payload.get("town_services", []):
        here = service["location_id"]
        if (service["kind"] == "lodging" and service["operator_id"] in residents[here]
                and service["state"].get("active", True) and is_publicly_visible(service["state"])):
            lodging[here] += 1
    for place in sorted(places):
        conditions = {"no_free_route": place in reachable, "no_posted_shift": vacancies[place],
                      "no_stocked_listing": listings[place], "no_gatherable_node": gathering[place]}
        sites.append({"location_id": place, "free_route": place in reachable,
                      "visible_residents": len(residents[place]),
                      "staffed_markets": staffed[place], "staffed_lodging": lodging[place],
                      "demanded_listings": demanded[place],
                      "posted_slots": vacancies[place], "stocked_listings": listings[place],
                      "gatherable_nodes": gathering[place],
                      "blockers": [reason for reason, met in conditions.items() if not met]})
    if check_start:
        _check_start(payload, sites, markets, available, residents)
    return sites


def _check_start(payload, sites, markets, available, residents):
    """Check promises of the current starter package after all transfers."""
    generation = payload["_generation"]
    actor, = payload["characters"]
    home = actor["location"]
    if len(sites) != len(payload["locations"]) or any(not s["free_route"] for s in sites):
        raise StartUnavailable("routes", "Unreachable settlement or duplicate settlement ID")
    if (len(markets) != len(sites) or any(s["staffed_markets"] != 1 for s in sites)
            or sum(s["staffed_lodging"] for s in sites) != len(payload.get("town_services", []))):
        raise StartUnavailable("staffing", "Missing local operator")
    if generation.get("employment_profile") and any(not s["posted_slots"] for s in sites):
        raise StartUnavailable("employment", "Missing public work")
    balances = {(r["owner_kind"], r["owner_id"], r["currency_key"]): r["amount"]
                for r in payload["economy_balances"]}
    def funded(kind, owner, currency, minimum):
        value = balances.get((kind, owner, currency))
        return value is not None and isfinite(value) and value >= minimum

    from .creature_setup import player_start
    if ((not player_start(payload) and not funded("character", actor["id"], "gp", 0))
            or any(not funded("location", m["location_id"], m["currency_key"], 0)
                   for m in markets.values())):
        raise StartUnavailable("supplies", "Missing starting purse")
    provisions = generation["namespace"] + "__item_provisions"
    if (any(available.get((m, provisions), 0) < 1 for m in markets)
            or any(not s["demanded_listings"] or s["demanded_listings"] != s["stocked_listings"]
                   for s in sites)):
        raise StartUnavailable("supplies", "Missing food or daily demand")
    for favor in payload.get("institution_favor_setups", []):
        market = markets.get(favor["market_id"])
        if (not market or market["location_id"] != home
                or favor["operator_npc_id"] != market["state"]["provider_npc_id"]
                or favor["beneficiary_npc_id"] not in residents[home]
                or available.get((market["id"], favor["item_id"]), 0) < 1
                or not funded("faction", favor["faction_id"], favor["currency_key"], favor["reward_amount"])):
            raise StartUnavailable("supplies", "Unfunded or unavailable local favor")
    nodes = {n["id"]: n for n in payload["resource_nodes"] if n["location_id"] == home}
    if generation.get("starter_farm_profile"):
        market_id = next(m for m, row in markets.items() if row["location_id"] == home)
        plots = [nodes[e["resource_node_id"]]["metadata"].get("crop_profile_v1")
                 for e in payload["economy_extractors"] if e.get("active", True)
                 and e["resource_node_id"] in nodes and e["location_id"] == home
                 and (e["owner_kind"], e["owner_id"]) == ("character", actor["id"])]
        if not any(crop and all(available.get((market_id, crop[key + "_item_id"]), 0)
                                >= crop[key + "_qty"] for key in ("seed", "water")) for crop in plots):
            raise StartUnavailable("supplies", "Missing starting plot or inputs")
    if generation.get("wildlife_stock_profile") and not any(
            n["metadata"].get("wilderness_aggregate_wildlife") and n["qty"] >= 1 for n in nodes.values()):
        raise StartUnavailable("supplies", "Missing wildlife stock")
