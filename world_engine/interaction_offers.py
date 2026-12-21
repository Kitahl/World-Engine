"""Project the interaction kernel's actor-scoped inventory into selectable actions."""

from collections import Counter

from .player_interactions import PlayerInteractionKernel


def _named(rows, key):
    """Disambiguate equal public names without exposing private IDs or rows."""
    counts = Counter(str(row[key]).casefold() for row in rows)
    seen = Counter()
    for row in rows:
        name = str(row[key])
        index = name.casefold()
        seen[index] += 1
        if counts[index] > 1:
            name += f" ({seen[index]})"
        yield row, name


def interaction_offers(local):
    """Use only a fresh kernel projection. Execution still resolves each reference."""
    def offer(label, action, **targets):
        return {"label": label, "capability": "player.interact",
                "parameters": {"action": action, **targets},
                "duration_minutes": PlayerInteractionKernel._DURATIONS[action]}

    for inn, name in _named(local["services"], "name"):
        if inn["kind"] == "lodging" and inn["available_beds"] > 0:
            yield {"label": f"Rent a bed · {name} · {inn['price']:g} "
                            f"{inn['currency_key']} for {inn['duration_minutes']} min",
                   "capability": "player.interact",
                   "parameters": {"action": "rent_lodging", "service_id": inn["id"]},
                   "duration_minutes": inn["duration_minutes"], "price": inn["price"],
                   "currency_key": inn["currency_key"]}

    goods = list(_named(local["transferable_items"], "name"))
    opposite = {"east": "west", "west": "east", "north": "south", "south": "north"}
    for obj, name in _named(local["objects"], "kind"):
        oid = obj["id"]
        for action in obj["operations"]:
            if ((action == "open" and obj["is_open"]) or (action == "close" and not obj["is_open"])
                    or (action == "activate" and obj["activated"])):
                continue
            if action in ("push", "pull"):
                # The kernel takes the direction of applied push and reverses
                # it for pull. The player names the resulting displacement.
                for direction, reverse in opposite.items():
                    yield offer(f"{action.title()} {name} {direction}", action, object_id=oid,
                                direction=reverse if action == "pull" else direction)
            elif action == "place":
                for item, label in goods:
                    if item["available"] >= 1:
                        yield offer(f"Place {label} on {name}", action, object_id=oid, item_id=item["item_id"])
            else:
                yield offer(f"{action.title()} {name}", action, object_id=oid)

    for case, name in _named(local["reportable_crimes"], "offense"):
        if case["status"] == "open":
            yield offer(f"Report {name}", "report_crime", crime_id=case["id"])
    for action, verb in (("investigate_crime", "Investigate"), ("claim_bounty", "Claim bounty for"),
                         ("surrender_crime", "Surrender for")):
        cases = [c for c in local["justice_actions"] if c["action"] == action]
        for case, name in _named(cases, "offense"):
            choice = offer(f"{verb} {name}", action, crime_id=case["crime_id"])
            if action == "claim_bounty" and "bounty_gp" in case:
                choice["bounty_gp"] = case["bounty_gp"]
            yield choice

    for person, name in _named(local["npcs"], "name"):
        yield offer(f"Sneak past {name}", "sneak", npc_id=person["id"])
        yield offer(f"Pickpocket {name}", "pickpocket", npc_id=person["id"])
        for item, label in goods:
            qty = min(1.0, item["available"])
            gift = offer(f"Give {qty:g} {label} to {name}", "gift", npc_id=person["id"],
                         item_id=item["item_id"], qty=qty)
            yield {**gift, "item_quantity": qty}
