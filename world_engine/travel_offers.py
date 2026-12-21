"""Read-only movement choices shared by public proposals and the desktop."""

from .action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES
from .travel_terms import journey_db


def travel_options(engine, cid, aid, origin, exits, options):
    """Bid only on visible exits. Price the actual shortest route, including detours."""
    local_ids = {x["destination_id"] for x in exits}
    result = [o for o in options if o["capability"] != "actor.move"
              or o["parameters"].get("destination") not in local_ids]
    with engine._db() as db:
        for exit in exits:
            dest = exit["destination_id"]
            route = engine._route_locations_db(db, cid, origin, dest, actor_kind="character", actor_id=aid)
            if not route["reachable"]:
                continue
            quote = journey_db(engine, db, cid, aid, route)
            if not quote["access_allowed"]:
                continue
            for choice in quote["pace_options"]:
                pace, minutes = choice["pace"], choice["minutes"]
                if minutes > MAX_PLAYER_TIME_ADVANCE_MINUTES or (not minutes and pace != "walk"):
                    continue
                params = dict(destination=dest, pace=pace)
                label = f"{pace.capitalize()} · {exit['destination_name']} · {minutes} min"
                fare = choice.get("fare_gp", 0)
                if quote["toll_gp"] or fare:
                    params["accepted_toll_gp"] = quote["toll_gp"] + fare
                if quote["toll_gp"]:
                    label += f" · toll {quote['toll_gp']} gp"
                if fare:
                    label += f" · fare {fare} gp"
                voyage = choice.get("ship_operations")
                if voyage:
                    label += (f" · {voyage['crew_count']} crew · uses {voyage['rations_used']} "
                              f"{voyage['ration_item']} and {voyage['maintenance_used']} {voyage['maintenance_item']}")
                if choice["extra_fatigue"]:
                    label += f" · +{choice['extra_fatigue']} fatigue"
                result.append(dict(label=label, capability="actor.move", parameters=params))
    return result
