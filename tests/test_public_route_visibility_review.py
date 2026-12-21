"""Independent adversarial regressions for actor-scoped public route lookup."""

# ruff: noqa: I001  # world_engine must initialize before pytest/sqlite imports.
from __future__ import annotations

from pathlib import Path

from world_engine.action_errors import ActionContractError
from world_engine.engine import WorldEngine
from world_engine.world_systems import WorldSystemsKernel

import pytest


_ONE_CELL = {
    "min_x": 0,
    "max_x": 0,
    "min_y": 0,
    "max_y": 0,
    "min_z": 0,
    "max_z": 0,
}


def _point(map_id: str) -> dict[str, int | str]:
    return {"map_id": map_id, "x": 0, "y": 0, "z": 0}


def _world(path: Path) -> tuple[WorldEngine, WorldSystemsKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Route visibility review", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.upsert_character("c", "outsider", "Outsider", location="remote")
    kernel = WorldSystemsKernel(engine)

    def map_at(
        map_id: str,
        *,
        scope_type: str = "location",
        scope_id: str | None = "home",
        metadata: dict | None = None,
    ) -> None:
        kernel.save_map(
            "c",
            map_id,
            map_id,
            scope_type=scope_type,
            scope_id=scope_id,
            bounds=_ONE_CELL,
            metadata=metadata,
        )

    map_at("home-map")
    map_at("goal-map")
    map_at("fallback-map", scope_type="regional", scope_id=None, metadata={"location_id": "home"})
    map_at("conflict-map", metadata={"location_id": "remote"})
    map_at("unbound-map", scope_type="regional", scope_id=None)
    map_at("hidden-mid", metadata={"visibility": "hidden"})
    map_at("sealed-goal")
    map_at("portal-goal")
    map_at("budget-start")
    map_at("budget-mid")
    map_at("budget-goal")

    kernel.save_portal("c", "visible-route", "home-map", (0, 0, 0), "goal-map", (0, 0, 0))
    kernel.save_portal("c", "fallback-route", "home-map", (0, 0, 0), "fallback-map", (0, 0, 0))
    # Neither public endpoint is hidden, but every possible intermediate is.
    kernel.save_portal("c", "hidden-intermediate-a", "home-map", (0, 0, 0), "hidden-mid", (0, 0, 0))
    kernel.save_portal("c", "hidden-intermediate-b", "hidden-mid", (0, 0, 0), "sealed-goal", (0, 0, 0))
    kernel.save_portal(
        "c",
        "hidden-shortcut",
        "home-map",
        (0, 0, 0),
        "portal-goal",
        (0, 0, 0),
        metadata={"visibility": "secret"},
    )
    kernel.save_portal("c", "expensive-direct", "budget-start", (0, 0, 0), "budget-goal", (0, 0, 0), cost=10)
    kernel.save_portal("c", "cheap-first", "budget-start", (0, 0, 0), "budget-mid", (0, 0, 0), cost=1)
    kernel.save_portal("c", "cheap-second", "budget-mid", (0, 0, 0), "budget-goal", (0, 0, 0), cost=1)
    return engine, kernel


def _public_route(engine: WorldEngine, params: dict, key: str, *, mode: str = "execute") -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"capability": "space.route", "parameters": params}],
        mode=mode,
        idempotency_key=key,
        enforce_pbem=True,
    )


def _database_dump(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return list(db.iterdump())


def test_public_route_rejects_forged_viewer_and_admits_only_bound_known_maps(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "route-viewer.sqlite3")
    base = {"start": _point("home-map"), "goal": _point("goal-map")}

    before = _database_dump(engine)
    with pytest.raises(ActionContractError) as raised:
        _public_route(
            engine,
            {**base, "viewer_kind": "character", "viewer_id": "outsider"},
            "forged-viewer",
        )
    assert (raised.value.code, raised.value.stage) == ("ACTION_SCHEMA_INVALID", "schema")
    assert _database_dump(engine) == before

    # The actor's actual location admits the location-scoped map and the
    # accepted metadata fallback, but never an unbound or conflicting map.
    assert kernel.find_path("c", _point("home-map"), _point("fallback-map"), viewer_kind="character", viewer_id="hero")["found"] is True
    for forbidden in ("conflict-map", "unbound-map"):
        with pytest.raises(KeyError, match="route is not available"):
            kernel.find_path("c", _point("home-map"), _point(forbidden), viewer_kind="character", viewer_id="hero")

    # Moving the actor invalidates the old location's binding; user-supplied
    # route metadata cannot keep it reachable.
    engine.move_actor("c", "character", "hero", "remote")
    with pytest.raises(KeyError, match="route is not available"):
        kernel.find_path("c", _point("home-map"), _point("goal-map"), viewer_kind="character", viewer_id="hero")


def test_public_route_rechecks_visibility_while_trusted_actorless_path_retains_hidden_content(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "route-visibility.sqlite3")

    # A public route cannot traverse a hidden map or a hidden portal, even
    # when the declared endpoints themselves are visible.
    for goal in ("sealed-goal", "portal-goal"):
        public = kernel.find_path("c", _point("home-map"), _point(goal), viewer_kind="character", viewer_id="hero")
        assert public["found"] is False
        assert public["path"] == []
        assert public["cost"] is None

    # Trusted internal callers retain the complete map graph, including hidden
    # portals, rather than inheriting player disclosure filtering.
    trusted_intermediate = kernel.find_path("c", _point("home-map"), _point("sealed-goal"))
    trusted_portal = kernel.find_path("c", _point("home-map"), _point("portal-goal"))
    assert trusted_intermediate["found"] is True
    assert {step["map_id"] for step in trusted_intermediate["path"]} >= {"hidden-mid", "sealed-goal"}
    assert trusted_portal["path"][-1]["via_portal"] == "hidden-shortcut"

    params = {"start": _point("home-map"), "goal": _point("goal-map")}
    planned = _public_route(engine, params, "visible-at-plan", mode="plan")
    assert planned["status"] == "planned"
    assert planned["capability_plan"][0]["capability_id"] == "space.route"
    kernel.save_map("c", "goal-map", "goal-map", scope_type="location", scope_id="home", bounds=_ONE_CELL, metadata={"visibility": "hidden"})
    executed = _public_route(engine, params, "hidden-at-execute")
    step = executed["steps"][0]
    # PBEM policy is disabled, but the public action boundary remains the
    # authority for a target that became unavailable after planning.
    assert executed["pbem"]["enforced"] is False
    assert executed["action_boundary"]["rejections"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "pbem" not in step
    assert step["revision_delta"] == 0
    assert executed["revision_after"] == executed["revision_before"]


def test_find_path_requires_a_settled_in_bounds_goal_and_rejects_unsafe_portal_costs(tmp_path: Path) -> None:
    _, kernel = _world(tmp_path / "route-search.sqlite3")
    start, goal = _point("budget-start"), _point("budget-goal")

    # A budget of one only discovers the expensive direct edge; it must not
    # claim a route before the cheaper detour has been settled.
    short = kernel.find_path("c", start, goal, max_expanded=1)
    assert short["found"] is False
    assert short["path"] == []
    assert short["cost"] is None
    assert short["expanded"] == 1
    assert short["budget_exhausted"] is True
    settled = kernel.find_path("c", start, goal, max_expanded=3)
    assert settled["found"] is True
    assert settled["cost"] == 2

    with pytest.raises(ValueError, match="outside map bounds"):
        kernel.find_path("c", {**_point("home-map"), "x": 99}, {**_point("home-map"), "x": 99})
    with pytest.raises(ValueError, match="max_expanded"):
        kernel.find_path("c", start, goal, max_expanded=50_001)

    # Existing corrupted rows must fail closed at route time.  The public save
    # API currently permits these values, so exercise the consumer boundary.
    for cost in (-1, float("inf")):
        kernel.save_portal("c", f"unsafe-{cost}", "budget-start", (0, 0, 0), "budget-goal", (0, 0, 0), cost=cost)
        with pytest.raises(ValueError, match="portal cost"):
            kernel.find_path("c", start, goal)


def test_hidden_corrupt_portal_is_filtered_before_public_validation(tmp_path: Path) -> None:
    _, kernel = _world(tmp_path / "hidden-corrupt-route.sqlite3")
    start, goal = _point("home-map"), _point("goal-map")
    kernel.save_portal(
        "c",
        "hidden-corrupt-shortcut",
        "home-map",
        (99, 0, 0),
        "goal-map",
        (0, 0, 0),
        cost=-1,
        metadata={"visibility": "secret"},
    )

    # Public filtering occurs before coordinate/cost validation, so a private
    # corrupt edge neither denies nor perturbs a route over the visible graph.
    public = kernel.find_path("c", start, goal, viewer_kind="character", viewer_id="hero")
    assert public["found"] is True
    assert all(step["via_portal"] != "hidden-corrupt-shortcut" for step in public["path"])

    # Trusted callers retain corruption visibility and fail closed instead of
    # silently accepting an invalid internal graph edge.
    with pytest.raises(ValueError):
        kernel.find_path("c", start, goal)
