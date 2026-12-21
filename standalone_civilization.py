"""Present existing office, civic and sovereign actions in the standalone player."""

from world_engine.action_contracts import validate_action
from world_engine.organizations import OrganizationKernel
from world_engine.player_organizations import PlayerOrganizationKernel
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.public_visibility import public_location
from standalone_organization_offers import GROUP, organization_options, visible_goods

OFFICE = "player.organization_office.interact"
CIVIC = "player.organization_civic.interact"
WARFARE = "player.organization_warfare.interact"


def _display_name(name, key, fallback):
    """Names can be authored with the same separator as menu terms."""
    text = " ".join(str(name or "").replace("·", " ").split())
    return text if text and text != key else fallback


def _command_places(engine, db, cid, aid, location_id, scopes):
    from world_engine.spatial import _actor_known_location_ids_db, _actor_visible_scene_exit_ids_db
    exits = _actor_visible_scene_exit_ids_db(engine, db, cid, "character", aid, location_id)
    known = _actor_known_location_ids_db(db, cid, aid, location_id, visible_location_ids=exits)
    places = set()
    for scope in scopes:
        places.add(scope.get("location_id"))
        places.update(force["location_id"] for force in scope.get("forces", []))
        for candidate in scope["candidates"]:
            for key in ("destination_location_id", "target_location_id", "location_id"):
                places.add(candidate["details"].get(key))
    names = {}
    for key in known.intersection(places):
        row = db.execute("SELECT name,state_json FROM locations WHERE campaign_id=? AND id=?", (cid, key)).fetchone()
        if row:
            state = engine._loads(row["state_json"])
            if public_location(state) and not engine._constructed_interior_access(state):
                names[key] = _display_name(row["name"], key, "here" if key == location_id else "a known site")
    return names


def _polity_name(db, cid, key, fallback):
    row = db.execute(
        """SELECT f.name FROM factions f JOIN organization_profiles p
           ON p.campaign_id=f.campaign_id AND p.faction_id=f.id
           WHERE f.campaign_id=? AND f.id=? AND p.kind='polity' AND p.status='active' AND p.visibility='public'""",
        (cid, key)).fetchone()
    return _display_name(row["name"] if row else "", key, fallback)


def _order_label(candidate, command, number, forces, places, opponent, goods):
    details = candidate["details"]
    parts = [candidate["label"], command, f"Order {number}"]
    fid = details.get("force_id")
    if fid:
        parts.append(_display_name(details.get("name") or forces.get(fid), fid, "Your force"))
    if opponent:
        parts.append(opponent)
    destination = details.get("destination_location_id") or details.get("target_location_id")
    if destination:
        parts.append("Target " + places.get(destination, "site undisclosed"))
    elif details.get("location_id") in places:
        parts.append("At " + places[details["location_id"]])
    if details.get("siege_hours"):
        parts.append(f"{details['siege_hours']:g} hours after arrival")
    if details.get("control"):
        parts.append(f"control to {details['control']:.0%}")
    costs = []
    if details.get("manpower"):
        costs.append(f"{details['manpower']:g} personnel")
    for amount, unit in (("currency_cost", "currency_key"), ("supply_qty", "supply_item_id"),
                         ("amount", "resource_key")):
        if details.get(amount) and details.get(unit):
            key = details[unit]
            currency = unit == "currency_key" or candidate["kind"] == "polity.force.pay"
            costs.append(f"{details[amount]:g} {key if currency else goods.get(key, 'supplies')}")
    if details.get("supply_cost"):
        costs.append(f"{details['supply_cost']:g} carried supplies")
    if details.get("supply_qty") and not details.get("supply_item_id"):
        costs.append(f"{details['supply_qty']:g} carried supplies")
    if details.get("daily_pay"):
        costs.append(f"daily upkeep {details['daily_pay']:g} {details['pay_currency']} and "
                     f"{details['daily_rations']:g} {goods.get(details['supply_item_id'], 'supplies')}")
    if costs:
        parts.extend(["Resources", *costs])
    return " · ".join(parts)


def _force_status(force, places, goods):
    name = _display_name(force["name"], force["force_id"], "Your force")
    location = places.get(force["location_id"])
    where = f" at {location}" if location else ""
    line = (f"{name} · {force['status']}{where} · {force['manpower']:g} personnel"
            f" · readiness {force['readiness']:.0%} · morale {force['morale']:.0%}"
            f" · {force['supply_remaining']:g} {goods.get(force['supply_item_id'], 'supplies')}")
    if "daily_rations" in force:
        pay = force.get("paid_through")
        line += f" · {force['daily_rations']:g}/day · " + ("equipped" if force["equipped"] else "needs equipment")
        line += f" · paid through {pay[:10]}" if pay else " · pay due"
    return line


def _command_options(engine, db, cid, aid, location_id, scopes, status_lines, add):
    if not scopes:
        return
    places = _command_places(engine, db, cid, aid, location_id, scopes)
    seen_forces = set()
    for index, scope in enumerate(scopes, 1):
        scope_id, faction_id = scope["scope_id"], scope["faction_id"]
        polity = _polity_name(db, cid, faction_id, "Your polity")
        command = f"Command {index} · {polity}"
        if scope.get("location_id") in places:
            command += " at " + places[scope["location_id"]]
        forces = {force["force_id"]: force["name"] for force in scope.get("forces", [])}
        goods = {}
        for stock in visible_goods(db, cid, "faction", faction_id):
            item = stock["item_id"]
            # Preserve familiar units only when the underlying stock is public.
            goods[item] = item if item in ("rations", "kit") else _display_name(stock["name"], item, "supplies")
        if status_lines is not None:
            for force in scope.get("forces", []):
                if force["force_id"] not in seen_forces:
                    status_lines.append(_force_status(force, places, goods))
                    seen_forces.add(force["force_id"])
        for action in scope["available_actions"]:
            if action == "issue_order":
                for number, candidate in enumerate(scope["candidates"], 1):
                    defender = candidate["details"].get("defender_faction_id")
                    opponent = _polity_name(db, cid, defender, "Another polity") if defender else None
                    add(_order_label(candidate, command, number, forces, places, opponent, goods),
                        WARFARE, action, scope_id=scope_id, candidate_id=candidate["candidate_id"])
            else:
                add(f"{action.replace('_', ' ').capitalize()} · {command}", WARFARE, action, scope_id=scope_id)


def local_project_progress(engine, cid, aid, location_id):
    """Only report projects approved via the civic command at this controlled site."""
    from world_engine.civic_projects import CivicProjectKernel
    with engine._db() as db:
        authorized = CivicProjectKernel(engine)._scopes_db(db, cid, aid, location_id)
        owners = {s["faction_id"] for s in authorized}
        if not owners:
            return []
        rows = db.execute(
            """SELECT p.owner_faction_id, p.status, p.progress, p.work_required,
                      json_type(p.metadata_json,'$.civilization_expansion') AS founding,
                      json_type(p.metadata_json,'$.civic_reconstruction') AS rebuilding
               FROM politics_projects p
               WHERE p.campaign_id=? AND p.location_id=?
                 AND EXISTS (SELECT 1 FROM player_civic_project_commands c
                    WHERE c.campaign_id=p.campaign_id AND json_extract(c.result_json,'$.project_id')=p.id)
               ORDER BY p.revision DESC,p.id LIMIT 12""", (cid, location_id))
        lines = []
        for row in rows:
            if row["owner_faction_id"] not in owners:
                continue
            kind = "Settlement founding" if row["founding"] else "Public works"
            if row["rebuilding"]:
                kind = "Reconstruction"
            lines.append(f"{kind} · {row['status']} · {row['progress']:g}/{row['work_required']:g} work")
        if lines:
            residents = db.execute("SELECT population FROM population_state WHERE campaign_id=? AND location_id=?",
                                   (cid, location_id)).fetchone()
            if residents:
                lines.append(f"Local population · {residents['population']:g}")
        return lines


def civilization_options(engine, cid, aid, location_id, caps, *, status_lines=None):
    """Discover specific lawful choices without creating offers or granting authority."""
    if not location_id or not {GROUP, OFFICE, CIVIC, WARFARE}.intersection(caps):
        return []

    with engine._db() as db:
        try:
            actor = PlayerOrganizationKernel(engine)._require_actor_ready_db(db, cid, aid)
        except (KeyError, ValueError, PermissionError):
            return []
        if actor["location"] != location_id:
            return []

    options = []

    def read(capability):
        if capability not in caps:
            return {}
        try:
            provider = PUBLIC_ACTION_REGISTRY.require(capability)
            return provider.context_projector(engine, cid, "character", aid)
        except (KeyError, ValueError, PermissionError):
            return {}

    def add(label, capability, action, **parameters):
        try:
            canonical = validate_action(capability, {"action": action, **parameters})
            provider = PUBLIC_ACTION_REGISTRY.require(capability)
            provider.reference_resolver(engine, cid, "character", aid, canonical)
        except (KeyError, ValueError, PermissionError):
            return
        options.append({"label": label, "capability": capability, "parameters": canonical})

    for offer in read(OFFICE).get("offers", []):
        office = f"{offer['role']['title']} · {offer['faction']['name']}"
        for response in offer["responses"]:
            label = f"{response.capitalize()} office offer · {office} · {offer['terms_summary']}"
            add(label, OFFICE, "respond", offer_id=offer["offer_id"], response=response)

    organizations = OrganizationKernel(engine)
    civic = read(CIVIC)
    for policy in civic.get("policies", []):
        add(f"{policy['name']} · {policy['summary']}", CIVIC, policy["action"],
            faction_id=policy["faction_id"], candidate_id=policy["candidate_id"])
    for project in civic.get("projects", []):
        if project["location_id"] != location_id:
            continue
        costs = ", ".join(f"{entry['amount']:g} {entry['key']} ({entry['kind']})"
                          for entry in project["costs"])
        label = (f"Start {project['name']} · {project['service_kind']} +{project['capacity']:g}"
                 f" · {costs}")
        if project["service_kind"] == "founding":
            label = f"Found a settlement · {costs}"
        elif project["service_kind"] in {"road", "institution", "research_adoption", "research"}:
            label = f"Approve {project['name']} · {costs or 'no further cost'}"
        add(label, CIVIC, "approve_project", faction_id=project["faction_id"],
            candidate_id=project["candidate_id"])
    with engine._db() as db:
        if GROUP in caps:
            options.extend(organization_options(engine, db, cid, aid, location_id, read(GROUP)))
        for association in civic.get("associations", []):
            faction_id = association["faction_id"]
            name = association["name"]
            try:
                resources = organizations._resource_snapshot_db(db, cid, faction_id)
            except (KeyError, ValueError, PermissionError):
                continue
            for funds in resources["treasury"]:
                amount = min(1.0, funds["amount"])
                currency = funds["currency_key"]
                add(f"Donate {amount:g} {currency} from {name} to the settlement",
                    CIVIC, "donate_money", faction_id=faction_id, currency_key=currency, amount=amount)
            for stock in visible_goods(db, cid, "faction", faction_id):
                item_id = stock["item_id"]
                amount = min(1.0, stock["qty"])
                add(f"Donate {amount:g} {stock['name']} from {name} to the settlement",
                    CIVIC, "donate_item", faction_id=faction_id, item_id=item_id, qty=amount)

        _command_options(engine, db, cid, aid, location_id, read(WARFARE).get("scopes", []), status_lines, add)
    return options
