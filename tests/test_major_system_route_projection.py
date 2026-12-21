from world_engine.narrative import NarrativeKernel


def test_large_route_preserves_time_distance_and_uncertainty():
    route = {
        "mode": "travel", "from": "town", "to": "port", "reachable": True,
        "travel_supported": True, "travel_hours": 12, "default_minutes": 720,
        "hops": 40, "path": ["town", "port"], "path_complete": False,
        "legs": [{"from": f"known_{i}", "to": f"known_{i+1}",
                  "travel_hours": 0.3, "road_quality": "road"} for i in range(40)],
        "route_detail": "partially_undiscovered", "distance_miles": None,
        "distance_complete": False,
        "distance_unavailable_reason": "selected_route_has_unmeasured_leg",
        "projected_arrival_world_time": "1492-03-01T18:00:00+00:00",
        "revision": 9, "atomic": True, "interruptible": False,
    }
    kernel = NarrativeKernel(None)
    result = kernel._authoritative_result_projection({
        "public_boundary_enforced": True,
        "steps": [{"capability_id": "space.route", "status": "completed", "result": route}],
    })["steps"][0]["result"]
    for key in ("travel_hours", "default_minutes", "distance_miles", "distance_complete",
                "distance_unavailable_reason", "route_detail", "projected_arrival_world_time"):
        assert result[key] == route[key]
    assert result["_truncated"] is True
    assert result["path_complete"] is False
    assert result["legs_truncated"] is True
    assert len(kernel._canonical(result)) <= 2600
    assert len(result["legs"]) < len(route["legs"])


def test_small_route_is_unchanged_and_not_mutated():
    route = {"mode": "travel", "path": ["town", "gate"], "travel_hours": 0.1,
             "path_complete": True, "distance_complete": True, "distance_miles": 0.2}
    assert NarrativeKernel._bounded_route_result(route, 2600) == route
    assert "_truncated" not in route


def test_omitted_long_path_is_not_fabricated_as_direct_edge():
    route = {"mode": "travel", "path": [f"long_known_location_{i:04d}" for i in range(64)],
             "legs": [], "path_complete": True, "travel_hours": 8, "distance_miles": 16}
    result = NarrativeKernel._bounded_route_result(route, 400)
    assert result["path_complete"] is False
    assert "path" not in result
    assert result["route_detail"] == "details_omitted"
    assert result["distance_miles"] == 16
    assert result["legs_truncated"] is False
    assert len(NarrativeKernel._canonical(result)) <= 400
