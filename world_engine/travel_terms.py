"""Compute travel time and fatigue for a terrain-adjusted route."""
from math import ceil

MAX_MINUTES = 2**53 - 1  # Largest integer that JSON clients can safely round-trip.
PACE = {"normal": (1.0, 5), "cautious": (1.25, 4), "run": (0.75, 10)}
TERRAINS = {
    "unknown", "plains", "grassland", "forest", "hills", "mountain",
    "desert", "swamp", "tundra", "coast", "water", "urban", "interior",
}
ROUTE_KINDS = {
    "unknown", "road", "trail", "off_road", "bridge", "river", "sea",
    "ferry", "interior", "portal",
}


def _bounded_number(name: str, value: float, upper: float) -> None:
    if type(value) not in (int, float):
        raise TypeError(f"{name} must be an int or float")
    if not 0 <= value <= upper:
        raise ValueError(f"{name} must be finite and between 0 and {upper}")


def _label(metadata: dict, key: str, allowed: set[str]) -> str:
    value = metadata.get(key, "unknown")
    if type(value) is not str:
        raise TypeError(f"{key} must be a string")
    if len(value) > 32 or (value and not value.isprintable()):
        raise ValueError(f"invalid {key} label")
    label = value.strip().lower()
    return label if label in allowed else "unknown"


def travel_terms(hours: float, metadata: dict, pace: str, load_ratio: float) -> dict:
    _bounded_number("hours", hours, MAX_MINUTES / 60)
    _bounded_number("load_ratio", load_ratio, 1)
    if type(metadata) is not dict or type(pace) is not str:
        raise TypeError("metadata must be a dict and pace must be a string")
    if pace not in PACE:
        raise ValueError("pace must be normal, cautious, or run")

    time_factor, effort_per_hour = PACE[pace]
    if pace != "normal" and load_ratio > 0.5:
        time_factor *= 1 + (load_ratio - 0.5) / 2
    minutes = ceil(hours * 60 * time_factor)
    if minutes > MAX_MINUTES:
        raise ValueError("adjusted travel time exceeds the safe minute range")
    return {
        "minutes": minutes,
        "fatigue": min(100, ceil(hours * effort_per_hour * (1 + load_ratio))),
        "terrain": _label(metadata, "terrain", TERRAINS),
        "route_kind": _label(metadata, "route_kind", ROUTE_KINDS),
        "pace": pace,
    }


def _load_db(engine, db, cid, actor_id):
    """Use inventory mass and capacity, with legacy travel defaults."""
    from .item_policies import ItemPolicyKernel
    profile = ItemPolicyKernel(engine).get_item_actor_profile_db(db, cid, "character", actor_id)
    capacity = (profile or {}).get("carrying_capacity_kg")
    if type(capacity) not in (int, float) or not 0 <= capacity < float("inf"):
        capacity = 30
    mass = 0.0
    for row in db.execute(
        """SELECT i.qty,d.metadata_json FROM inventories i JOIN item_defs d
           ON d.campaign_id=i.campaign_id AND i.item_id=d.id
           WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0""",
        (cid, actor_id),
    ):
        meta = engine._loads(row["metadata_json"])
        kg = meta.get("mass_kg", meta.get("travel_weight_kg", 0)) if isinstance(meta, dict) else 0
        if type(kg) in (int, float) and 0 < kg < float("inf"):
            mass += row["qty"] * kg
    return min(1.0, mass / capacity) if capacity else float(mass > 0)


def journey_db(engine, db, cid, actor_id, route, *, crew=None):
    """Aggregate the actor-scoped path. Never disclose intermediate IDs or permit details."""
    from .action_contracts import ActionContractError
    from .travel_selection import extend_quote_db
    from .public_visibility import public_road, public_visibility_sql
    legs = []
    total, accessible = 0, True
    path = route["path"]
    for start, end in zip(path, path[1:]):
        edge = db.execute(
            "SELECT metadata_json FROM location_links WHERE campaign_id=? AND from_id=? AND to_id=?",
            (cid, start, end),
        ).fetchone()
        if not edge:
            raise ActionContractError("ACTION_TRAVEL_ROUTE_CHANGED", stage="feasibility")
        meta = engine._loads(edge["metadata_json"])
        legs.append(meta)
        if not public_road(meta):
            accessible = False
            continue
        toll = meta.get("travel_toll_gp", 0)
        if type(toll) != int or not 0 <= toll <= 1_000_000 - total:
            accessible = False
        else:
            total += toll
        if meta.get("travel_closed"):
            accessible = False
        if "travel_permit_item" in meta:
            permit = meta["travel_permit_item"]
            if not isinstance(permit, str) or not db.execute(
                f"""SELECT 1 FROM inventories i JOIN item_defs d
                   ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                   WHERE i.campaign_id=? AND i.owner_kind='character'
                   AND i.owner_id=? AND i.item_id=? AND i.qty>=1
                   AND {public_visibility_sql('i.metadata_json')}
                   AND {public_visibility_sql('d.metadata_json')}""", (cid, actor_id, permit),
            ).fetchone():
                accessible = False
    load = _load_db(engine, db, cid, actor_id)
    options = []
    for pace in ("walk", "cautious", "run"):
        terms = travel_terms(route["travel_hours"], {}, "normal" if pace == "walk" else pace, load)
        # The survival clock already charges ordinary fatigue for every elapsed minute.
        extra = terms["fatigue"] if pace == "run" else 0
        options.append(dict(pace=pace, minutes=terms["minutes"], extra_fatigue=extra))
    quote = dict(toll_gp=total, access_allowed=accessible, load_ratio=load, pace_options=options)
    result = extend_quote_db(engine, db, cid, actor_id, route, quote, legs=legs, crew=crew)
    from .player_health import health_db
    penalty = health_db(engine, db, cid, actor_id).get("pace_penalty_pct", 0)
    if penalty:
        for offer in result["pace_options"]:
            if offer["pace"] not in {"ship", "transit", "vehicle", "mount"}:
                offer["minutes"] = ceil(offer["minutes"] * (100 + penalty) / 100)
        result["pace_options"] = [o for o in result["pace_options"] if o["minutes"] <= 43200]
    from .navigation import lost_db
    if legs and lost_db(db, cid, actor_id, path[0]):
        result["navigation"] = "lost"
        result["pace_options"] = [o for o in result["pace_options"] if o["pace"] == "retreat"]
    return result


def settle_db(engine, db, cid, actor_id, destination, selected):
    from .economy import EconomyKernel
    from .player_survival import PlayerSurvivalKernel
    from .action_contracts import ActionContractError
    due = selected["total_due_gp"]
    if due:
        economy = EconomyKernel(engine)
        if economy._balance_db(db, cid, "character", actor_id, "gp") < due:
            raise ActionContractError("ACTION_TRAVEL_FUNDS_REQUIRED", stage="feasibility")
        economy._transfer_balance_db(db, cid, "character", actor_id, "location", destination,
                                     "gp", due)
    if selected["extra_fatigue"]:
        kernel = PlayerSurvivalKernel(engine)
        state = kernel._state_db(db, cid, actor_id)
        needs = {k: state[k] for k in ("hunger", "thirst", "fatigue", "exposure")}
        needs["fatigue"] = min(100, needs["fatigue"] + selected["extra_fatigue"])
        config = kernel._config(engine._loads(state["config_json"]))
        kernel._store_state_db(db, cid, actor_id, needs)
        kernel._apply_conditions_db(db, cid, actor_id, needs, config["condition_threshold"])
