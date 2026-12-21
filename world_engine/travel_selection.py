MAX_DUE_GP = 1_000_000
MAX_MINUTES = 43_200


def _valid_option(option):
    if not isinstance(option, dict):
        return False
    pace = option.get("pace")
    minutes = option.get("minutes")
    fatigue = option.get("extra_fatigue")
    return (
        type(pace) is str and bool(pace)
        and type(minutes) is int
        and (0 if pace == "walk" else 1) <= minutes <= MAX_MINUTES
        and type(fatigue) is int and fatigue >= 0
    )


def select_pace(
    quote: dict,
    pace: str | None,
    accepted_toll_gp: int,
    minutes: int,
) -> dict:
    from .action_contracts import ActionContractError

    def deny(code):
        raise ActionContractError(code, stage="feasibility")

    if not isinstance(quote, dict) or quote.get("access_allowed") is not True:
        deny("ACTION_TRAVEL_ACCESS_REQUIRED")

    requested = "walk" if pace is None else pace
    options = quote.get("pace_options")
    if (
        type(requested) is not str or not requested
        or type(minutes) is not int or minutes < 0
        or not isinstance(options, list)
    ):
        deny("ACTION_TRAVEL_ROUTE_CHANGED")

    matches = [
        o for o in options
        if isinstance(o, dict) and o.get("pace") == requested
    ]
    if len(matches) != 1 or not _valid_option(matches[0]):
        deny("ACTION_TRAVEL_ROUTE_CHANGED")

    selected = matches[0]
    if pace is not None and selected["minutes"] != minutes:
        deny("ACTION_TRAVEL_ROUTE_CHANGED")

    toll = quote.get("toll_gp")
    fare = selected.get("fare_gp", 0)
    if (
        type(toll) is not int or toll < 0
        or type(fare) is not int or fare < 0
        or type(accepted_toll_gp) is not int
        or not 0 <= accepted_toll_gp <= MAX_DUE_GP
        or accepted_toll_gp != toll + fare
    ):
        deny("ACTION_TRAVEL_TOLL_CHANGED")

    return {
        "pace": requested,
        "minutes": selected["minutes"],
        "extra_fatigue": selected["extra_fatigue"],
        "fare_gp": fare,
        "total_due_gp": toll + fare,
        **({"ship_operations": selected["ship_operations"]} if "ship_operations" in selected else {}),
    }


def _leg_metadata(engine, db, cid, path):
    pairs = list(zip(path, path[1:]))
    unique = list(dict.fromkeys(pairs))
    metadata = {}
    for start in range(0, len(unique), 200):
        batch = unique[start:start + 200]
        values = ",".join("(?,?)" for _ in batch)
        rows = db.execute(
            "SELECT from_id,to_id,metadata_json FROM location_links "
            f"WHERE campaign_id=? AND (from_id,to_id) IN (VALUES {values})",
            [cid] + [v for pair in batch for v in pair],
        )
        for row in rows:
            key = (row["from_id"], row["to_id"])
            if key in metadata:
                return None
            data = engine._loads(row["metadata_json"])
            metadata[key] = data if isinstance(data, dict) else {}
    if any(pair not in metadata for pair in pairs):
        return None
    return [dict(metadata[pair]) for pair in pairs]


def _inventory(engine, db, cid, aid):
    from .public_visibility import is_publicly_visible

    inventory = {}
    cargo = []
    rows = db.execute(
        "SELECT i.item_id,i.qty,d.metadata_json,i.metadata_json AS stack FROM inventories i "
        "LEFT JOIN item_defs d ON d.campaign_id=i.campaign_id "
        "AND d.id=i.item_id "
        "WHERE i.campaign_id=? AND i.owner_kind='character' "
        "AND i.owner_id=? AND i.qty>0",
        (cid, aid),
    )
    for row in rows:
        data = engine._loads(row["metadata_json"] or "{}")
        cargo.append((row["item_id"], row["qty"], data if isinstance(data, dict) else {}))
        if (row["metadata_json"] is not None and is_publicly_visible(data)
                and is_publicly_visible(engine._loads(row["stack"]))):
            key = row["item_id"]
            inventory[key] = inventory.get(key, 0) + row["qty"]
    return inventory, cargo


def extend_quote_db(engine, db, cid, aid, route, quote, *, legs=None, crew=None) -> dict:
    from .travel_modes import mode_offers
    from .navigation import choices_db

    result = {**quote, "pace_options": []}
    if quote.get("access_allowed") is not True:
        return result

    toll = quote.get("toll_gp")
    path = route.get("path")
    if (
        type(toll) is not int or not 0 <= toll <= MAX_DUE_GP
        or not isinstance(path, list) or not path
        or any(type(node) is not str or not node for node in path)
    ):
        return result

    if legs is None:
        legs = _leg_metadata(engine, db, cid, path)
    if not isinstance(legs, list) or len(legs) != len(path) - 1:
        return result
    legs = [dict(leg) if isinstance(leg, dict) else {} for leg in legs]

    can_walk = not any(leg.get("travel_modes_only") is True for leg in legs)
    survival = db.execute(
        "SELECT enabled FROM player_survival "
        "WHERE campaign_id=? AND character_id=?",
        (cid, aid),
    ).fetchone()
    enabled = survival is not None and survival["enabled"] == 1
    candidates = list(quote["pace_options"]) if can_walk else []

    if any(leg.get("travel_modes") for leg in legs):
        inventory, cargo = _inventory(engine, db, cid, aid)
        for offer in mode_offers(
            route["travel_hours"], legs, inventory, quote["load_ratio"], cargo=cargo
        ):
            voyage = {}
            if offer.get("mode") == "ship":
                ship = offer["item_id"]
                metadata = next((data for item, _, data in cargo if item == ship), {})
                if "ship_operations" in metadata:
                    from .ship_crew import plan_db
                    plan = plan_db(engine, db, cid, aid, path, ship, metadata["ship_operations"])
                    if plan is None:
                        continue
                    costs, roster = plan
                    voyage["ship_operations"] = costs
                    if crew is not None:
                        crew.extend(roster)
            candidates.append({
                **voyage,
                "pace": offer.get("mode"),
                "minutes": offer.get("minutes"),
                "extra_fatigue": offer.get("extra_fatigue"),
                "fare_gp": offer.get("fare_gp"),
            })

    candidates.extend(choices_db(engine, db, cid, aid, route, can_walk))
    for option in candidates:
        if not _valid_option(option):
            continue
        fare = option.get("fare_gp", 0)
        if type(fare) is not int or fare < 0 or toll + fare > MAX_DUE_GP:
            continue
        public = {
            "pace": option["pace"],
            "minutes": option["minutes"],
            "extra_fatigue": option["extra_fatigue"] if enabled else 0,
        }
        if "fare_gp" in option:
            public["fare_gp"] = fare
        if "ship_operations" in option:
            public["ship_operations"] = option["ship_operations"]
        result["pace_options"].append(public)
    return result
