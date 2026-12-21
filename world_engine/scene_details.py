"""Read-only local layout and actionable scene candidates over existing owners.

Map geometry is a map, not an eyewitness report or a newly created location.
Authored visible features are descriptive until a real affordance grants an
operation. Neither this projector nor its target suggestions grant authority.
"""
from __future__ import annotations

import math
from typing import Any

from .public_infrastructure import public_local_infrastructure_db
from .public_visibility import is_publicly_visible
from .world_systems import WorldSystemsKernel

MAX_FEATURES = 8
MAX_POINTS = 12
MAX_ROUTE_MAPS = 24


def _visible(value: Any) -> bool:
    return isinstance(value, dict) and (
        is_publicly_visible(value) and value.get("private") is not True
    )


def _points(value: Any, scale: float) -> list[list[float]]:
    if not isinstance(value, list):
        return []
    result = []
    for point in value[:MAX_POINTS]:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            continue
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(v) for v in point):
            continue
        result.append([round(float(v) * scale, 4) for v in point])
    return result


def _route_maps_for_actor_db(engine, db, campaign_id, actor: dict[str, Any]) -> list[dict[str, Any]]:
    """Project only the exact spatial-map set accepted by public ``space.route``.

    Local-layout map IDs and combat coordinates are separate namespaces.  This
    projection deliberately delegates visibility to the same helper used by
    the route provider rather than re-deriving an almost-equivalent policy.
    """
    actor_kind = str(actor.get("kind") or "")
    actor_id = actor.get("id")
    if actor_kind != "character" or not isinstance(actor_id, str) or not actor_id:
        return []
    maps = {
        str(row["id"]): row
        for row in db.execute(
            "SELECT * FROM spatial_maps WHERE campaign_id=?", (campaign_id,)
        )
    }
    visible = WorldSystemsKernel(engine)._viewer_route_maps_db(
        db, campaign_id, maps, actor_kind, actor_id
    )
    result = []
    for map_id, row in sorted(visible.items()):
        result.append(
            {
                "map_id": map_id,
                "bounds": {
                    "min_x": int(row["min_x"]),
                    "max_x": int(row["max_x"]),
                    "min_y": int(row["min_y"]),
                    "max_y": int(row["max_y"]),
                    "min_z": int(row["min_z"]),
                    "max_z": int(row["max_z"]),
                },
            }
        )
    return result[:MAX_ROUTE_MAPS]


def extend_scene_db(engine, db, campaign_id, location_id, projection):
    """Extend an already actor-scoped scene. No read-path authoring or writes."""
    if not location_id or not projection.get("actor_scenes"):
        return projection
    projection["detail_contract"] = "WE-LOCAL-SCENE-1.0"
    projection["epistemic_basis"] = {
        "exits": "local_route_options_not_remote_knowledge",
        "services": "public_service_registry_not_eyewitness_occupancy",
        "buildings": "persisted_construction_receipts",
        "layout": "persisted_local_map_not_interior_observation",
        "features": "explicitly_authored_visible_local_features",
    }
    layout = db.execute(
        "SELECT map_id,settlement_json,metadata_json FROM spatial_local_maps "
        "WHERE campaign_id=? AND location_id=? ORDER BY map_id LIMIT 1",
        (campaign_id, location_id),
    ).fetchone()
    projection["layout"] = {
        "available": False,
        "streets": [],
        "gates": [],
        "routable": False,
        "route_map_id": None,
        "coordinates_interchangeable_with_combat": False,
    }
    if layout:
        geometry = engine._loads(layout["settlement_json"] or "{}")
        metadata = engine._loads(layout["metadata_json"] or "{}")
        scale = metadata.get("meters_per_unit") if isinstance(metadata, dict) else None
        if isinstance(geometry, dict) and isinstance(scale, (int, float)) and not isinstance(scale, bool) and math.isfinite(scale) and scale > 0:
            streets = [row for row in geometry.get("streets", []) if isinstance(row, dict)]
            public_streets = []
            for index, row in enumerate(streets[:MAX_FEATURES]):
                path = _points(row.get("path"), scale)
                if not path:
                    continue
                public_streets.append({
                    "map_feature_id": f"{layout['map_id']}:street:{index}",
                    "name": str(row.get("name") or "Unnamed street")[:160],
                    "kind": str(row.get("kind") or "minor")[:40],
                    "path_metres": path,
                    "path_truncated": len(row.get("path", [])) > MAX_POINTS,
                    "movement_target": False,
                })
            projection["layout"] = {
                "available": True, "map_id": layout["map_id"], "unit": "metres",
                "streets": public_streets,
                "gates": _points(geometry.get("gates"), scale)[:MAX_FEATURES],
                "streets_truncated": len(streets) > MAX_FEATURES,
                "interiors": "Only explicitly authored visible features are described; unmodeled interiors are not invented.",
                "routable": False,
                "route_map_id": None,
                "coordinates_interchangeable_with_combat": False,
            }
    row = db.execute("SELECT state_json FROM locations WHERE campaign_id=? AND id=?",
                     (campaign_id, location_id)).fetchone()
    state = engine._loads(row["state_json"] or "{}") if row else {}
    authored = state.get("scene", {}) if isinstance(state, dict) else {}
    projection["features"] = []
    if isinstance(authored, dict):
        raw_features = authored.get("features", [])
        if isinstance(raw_features, list):
            for feature in raw_features:
                if not _visible(feature):
                    continue
                projection["features"].append({
                    "kind": str(feature.get("kind") or "landmark")[:40],
                    "name": str(feature.get("name") or "Local feature")[:160],
                    "description": str(feature.get("description") or "")[:500],
                    "basis": "authored_visible_feature",
                })
                if len(projection["features"]) >= MAX_FEATURES:
                    break
    infrastructure = public_local_infrastructure_db(
        engine,
        db,
        campaign_id,
        location_id,
        viewer_actor_id=str(projection["actor_scenes"][0]["actor"]["id"]),
    )
    infrastructure_by_id = {
        str(item["id"]): item
        for item in [*infrastructure["services"], *infrastructure["markets"]]
    }
    services = projection.get("services", [])
    for service in services:
        detail = infrastructure_by_id.get(str(service.get("id")))
        if not detail:
            continue
        for key in ("provider", "lodging", "building"):
            if key in detail:
                service[key] = detail[key]
    represented_buildings = {
        str(building.get("id")) for building in projection.get("buildings", [])
    }
    for service in services:
        building = service.get("building")
        service_id = str(service.get("id") or "")
        if not isinstance(building, dict) or not service_id or service_id in represented_buildings:
            continue
        projected_building = {
                "id": service_id,
                "kind": str(service.get("kind") or "service")[:40],
                "building_kind": str(building.get("kind") or "service")[:40],
                "name": str(service.get("name") or "Local service")[:160],
                "available": bool(service.get("available", True)),
                "authority": "registered_service_access_point",
                "access": "public",
                "description": str(building.get("description") or "")[:500],
                "status": "active" if service.get("available", True) else "closed",
            }
        if isinstance(building.get("interior_location_id"), str):
            projected_building["interior_location_id"] = building[
                "interior_location_id"
            ]
        projection["buildings"].append(projected_building)
        represented_buildings.add(service_id)
    projection["service_discovery"] = {
        "available_kinds": sorted({str(s["kind"]) for s in services if s.get("available")}),
        "absence_semantics": "A missing service is not known in this bounded registry; it does not prove that no such service exists.",
    }
    for scene in projection["actor_scenes"]:
        route_maps = _route_maps_for_actor_db(
            engine, db, campaign_id, scene["actor"]
        )
        if route_maps:
            scene["route_maps"] = route_maps
        scene["action_candidates"] = [{
            "label": "Look around", "mode": "context_only", "intents": [],
            "time": "read_only", "basis": "current_scene",
        }]
        for affordance in scene.get("available_affordances", [])[:MAX_FEATURES]:
            affordance_id = affordance.get("affordance_id") or affordance.get("id")
            if not isinstance(affordance_id, str):
                continue
            if affordance.get("discovery_policy") == "public_directory_only":
                label = str(
                    affordance.get("description") or "Survey known local services"
                )[:240]
            else:
                label = str(
                    affordance.get("description") or "Use available interaction"
                )[:240]
            scene["action_candidates"].append({
                "label": label,
                "capability": "agency.affordance.execute",
                "parameters": {"affordance_id": affordance_id},
                "basis": "actor_scoped_affordance",
                "execution_revalidates": True,
            })
        interaction_count = 0
        for service in services:
            if interaction_count >= MAX_FEATURES:
                break
            provider = service.get("provider")
            if isinstance(provider, dict) and isinstance(provider.get("id"), str):
                service_name = str(service.get("name") or "this service")[:160]
                scene["action_candidates"].append(
                    {
                        "label": f"Talk to {str(provider.get('name') or 'the provider')[:120]} about {service_name}"[:240],
                        "capability": "npc.dialogue.context",
                        "parameters": {
                            "npc_id": provider["id"],
                            "topic": f"Ask about {service_name}"[:500],
                        },
                        "basis": "registered_local_provider",
                        "execution_revalidates": True,
                    }
                )
                interaction_count += 1
            lodging = service.get("lodging")
            if (
                interaction_count < MAX_FEATURES
                and isinstance(lodging, dict)
                and int(lodging.get("available_capacity", 0)) > 0
            ):
                scene["action_candidates"].append(
                    {
                        "label": f"Rent lodging at {str(service.get('name') or 'this lodging')[:160]}"[:240],
                        "capability": "player.interact",
                        "parameters": {
                            "action": "rent_lodging",
                            "service_id": str(service["id"]),
                        },
                        "quote": {
                            "price": lodging["price"],
                            "currency_key": lodging["currency_key"],
                            "duration_minutes": lodging["duration_minutes"],
                        },
                        "basis": "registered_lodging_service",
                        "execution_revalidates": True,
                    }
                )
                interaction_count += 1
    return projection
