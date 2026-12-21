"""Discover actor-scoped building actions for the standalone player."""

from world_engine.player_construction import PlayerConstructionKernel
from world_engine.player_housing import PlayerHousingKernel


def _amount(value):
    return str(int(value)) if value == int(value) else str(value)


def building_options(engine, cid, aid, location_id):
    """Project canonical quotes and projects without writing to the save."""
    if not location_id:
        return []

    housing = PlayerHousingKernel(engine)
    construction = PlayerConstructionKernel(engine)
    options = []

    def add(label, capability, action, **parameters):
        options.append({
            "label": label,
            "capability": capability,
            "parameters": {"action": action, **parameters},
        })

    with engine._db() as db:
        try:
            actor = housing._actor_db(db, cid, aid)
            housing._require_capable(actor)
            housing._require_active_save_db(db, cid, aid)
            housing._require_not_in_combat_db(db, cid, aid)
        except (KeyError, ValueError, PermissionError):
            return []
        if actor["location"] != location_id:
            return []

        domains = (
            ("housing", housing, lambda: housing._options_db(db, cid, aid), "properties", "property_id"),
            ("construction", construction, lambda: construction.options_for_actor(cid, aid), "structures", "structure_id"),
        )
        for domain, kernel, discover, collection, identifier in domains:
            capability = f"player.{domain}.interact"
            try:
                offers = discover()
            except (KeyError, ValueError, PermissionError):
                continue

            for right in offers["rights"]:
                if right["location_id"] != location_id:
                    continue
                target = {"right_id": right["right_id"], "blueprint_id": right["blueprint_id"]}
                try:
                    quote = kernel._quote_db(db, cid, aid, **target)
                except (KeyError, ValueError, PermissionError):
                    continue

                requirements = quote["requirements"]
                amounts = ", ".join(
                    f"{_amount(term['required'])} {term['key']}" for term in requirements
                )
                summary = f"{right['name']} · {amounts or 'No upfront cost'}"
                add(f"Quote {summary}", capability, "quote", **target)
                if all(term["available"] >= term["required"] for term in requirements):
                    add(f"Start {summary}", capability, "start", quote_id=quote["quote_id"], **target)

            projects = offers[collection]
            occupies_home = any(project.get("occupied") for project in projects)
            for project in projects:
                local = project["location_id"] == location_id
                inside = project.get("interior_location_id") == location_id
                if not (local or inside or project.get("occupied")):
                    continue

                project_row = db.execute(
                    "SELECT name FROM politics_projects WHERE campaign_id=? AND id=?",
                    (cid, project["project_id"]),
                ).fetchone()
                name = project_row["name"].removeprefix("Build ") if project_row else project[identifier]
                target = {identifier: project[identifier]}
                if local:
                    for control in project.get("controls", []):
                        terms = control.get("requirements", [])
                        cost = ", ".join(f"{_amount(t['required'])} {t['key']}" for t in terms)
                        label = f"{control['label']} · {name}"
                        if cost:
                            label += f" · {cost}"
                        if control.get("duration_minutes"):
                            label += f" · {control['duration_minutes']} min"
                        if all(t["available"] >= t["required"] for t in terms):
                            params = {"quote_id": control["quote_id"]} if "quote_id" in control else {}
                            add(label, capability, control["action"], **target, **params)
                if local or inside:
                    progress = f"{_amount(project['progress'])}/{_amount(project['work_required'])} work"
                    add(f"Check {name} · {project['project_status']} · {progress}", capability, "status", **target)
                if local and project["project_status"] == "active":
                    try:
                        minutes = kernel.quote_duration(cid, aid, {"action": "work", **target})
                    except (KeyError, ValueError, PermissionError):
                        continue
                    if minutes > 0:
                        add(f"Work on {name} · {minutes} min", capability, "work", **target)

                if domain == "housing" and project["status"] == "habitable":
                    if project["occupied"]:
                        add(f"Vacate {name}", capability, "vacate", **target)
                    elif local and not occupies_home:
                        add(f"Occupy {name}", capability, "occupy", **target)
    return options
