"""Player epistemic projection regressions and remaining route observation."""

from __future__ import annotations

from pathlib import Path

from world_engine.engine import WorldEngine
from world_engine.turn_router import TurnRouter


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Epistemic review", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home", region="known", x=1, y=2)
    engine.upsert_location(
        "c",
        "black-vault",
        "Black Vault",
        region="unknown",
        description="REMOTE-GEOGRAPHY-CANARY",
        x=77,
        y=88,
        tags=["hidden", "not_on_public_map"],
    )
    engine.upsert_faction("c", "shadow-bureau", "Shadow Bureau", region="known")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=12, max_hp=12, ac=14)
    engine.upsert_character(
        "c", "outsider", "Outsider", location="home", hp=9, max_hp=9, ac=11
    )
    engine.upsert_npc(
        "c",
        "watcher",
        "Watcher",
        location="home",
        hp=17,
        max_hp=19,
        ac=18,
        faction_id="shadow-bureau",
        beliefs=["NPC-COGNITION-MUST-NOT-LEAK"],
    )
    for location_id in ("waypoint", "destination", "shadow"):
        engine.upsert_location("c", location_id, location_id.title(), region="known")
    systems = engine.world_systems_dispatch
    bounds = {"min_x": 0, "max_x": 0, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0}
    for map_id, location_id in (
        ("home-map", "home"),
        ("waypoint-map", "waypoint"),
        ("destination-map", "destination"),
        ("hidden-mid-map", "shadow"),
    ):
        systems(
            "save_map",
            "c",
            {
                "map_id": map_id,
                "name": map_id,
                "scope_id": location_id,
                "bounds": bounds,
            },
        )
    systems(
        "save_map",
        "c",
        {
            "map_id": "vault-map",
            "name": "Vault map",
            "bounds": bounds,
            "metadata": {"visibility": "undiscovered", "location_id": "black-vault"},
        },
    )
    systems("save_map", "c", {"map_id": "unbound-map", "name": "Unbound", "bounds": bounds})
    systems(
        "save_map",
        "c",
        {
            "map_id": "inconsistent-map",
            "name": "Inconsistent",
            "scope_id": "home",
            "bounds": bounds,
            "metadata": {"location_id": "destination"},
        },
    )
    systems(
        "save_map",
        "c",
        {
            "map_id": "non-location-scope-map",
            "name": "Wrong scope",
            "scope_type": "region",
            "scope_id": "home",
            "bounds": bounds,
            "metadata": {"location_id": "home"},
        },
    )
    for portal_id, from_map, to_map, cost, metadata in (
        ("visible-home-waypoint", "home-map", "waypoint-map", 3, {}),
        ("visible-waypoint-destination", "waypoint-map", "destination-map", 3, {}),
        ("hidden-shortcut-entry", "home-map", "hidden-mid-map", 1, {}),
        ("hidden-shortcut-exit", "hidden-mid-map", "destination-map", 1, {}),
        ("secret-direct", "home-map", "destination-map", 0.25, {"visibility": "SECRET"}),
        ("hidden-passage", "home-map", "vault-map", 1, {}),
    ):
        systems(
            "save_portal",
            "c",
            {
                "portal_id": portal_id,
                "from_map_id": from_map,
                "from_pos": [0, 0, 0],
                "to_map_id": to_map,
                "to_pos": [0, 0, 0],
                "cost": cost,
                "metadata": metadata,
            },
        )
    with engine._write_db() as db:
        db.executemany(
            """INSERT INTO spatial_discoveries(
                   campaign_id,viewer_id,location_id,discovered_at,metadata_json)
               VALUES('c','hero',?,?, '{}')""",
            [(location_id, engine._now()) for location_id in ("home", "waypoint", "destination")],
        )
    return engine


def _context_npc(packet: dict) -> dict:
    rows = next(
        item["payload"]
        for tier in packet["context"].values()
        for item in tier
        if item["item_id"] == "actors:npcs"
    )
    return next(row for row in rows if row["id"] == "watcher")


def _context_item(packet: dict, item_id: str) -> dict:
    return next(
        item
        for tier in packet["context"].values()
        for item in tier
        if item["item_id"] == item_id
    )


def _route_turn(
    engine: WorldEngine,
    actor_id: str,
    key: str,
    *,
    start_map: str = "home-map",
    goal_map: str = "vault-map",
) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        intents=[
            {
                "capability": "space.route",
                "parameters": {
                    "start": {"map_id": start_map, "x": 0, "y": 0, "z": 0},
                    "goal": {"map_id": goal_map, "x": 0, "y": 0, "z": 0},
                },
            }
        ],
        mode="execute",
        idempotency_key=key,
        enforce_pbem=True,
    )


def test_player_context_omits_exact_npc_combat_and_internal_affiliation(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "npc-disclosure.sqlite3")
    router = TurnRouter(engine)
    hero = router.compile_context("c", actor_kind="character", actor_id="hero", location_id="home")
    outsider = router.compile_context(
        "c", actor_kind="character", actor_id="outsider", location_id="home"
    )

    # The trusted NPC sheet remains exact for rules/internal consumers, but
    # neither player context receives those values or the internal affiliation.
    raw = engine.get_npc_sheet("c", "watcher")
    expected = {"hp": 17, "max_hp": 19, "ac": 18, "faction_id": "shadow-bureau"}
    assert {key: raw[key] for key in expected} == expected
    for packet in (hero, outsider):
        assert not expected.keys() & _context_npc(packet).keys()
    assert "NPC-COGNITION-MUST-NOT-LEAK" not in str(outsider)

    # A player-controlled character remains entitled to their own mechanics.
    actor_payload = _context_item(hero, "actor:character:hero")["payload"]
    assert {key: actor_payload[key] for key in ("hp", "max_hp", "ac")} == {
        "hp": 12,
        "max_hp": 12,
        "ac": 14,
    }

    dialogue = router._execute_capability(
        "c", "character", "hero", "npc.dialogue.context", {"npc_id": "watcher"}
    )
    assert not expected.keys() & dialogue["npc"].keys()


def test_public_route_is_actor_known_and_filters_hidden_graph_edges(tmp_path: Path) -> None:
    engine = _world(tmp_path / "route-disclosure.sqlite3")
    with engine._db() as db:
        known = {
            row["location_id"]
            for row in db.execute(
                "SELECT location_id FROM spatial_discoveries WHERE campaign_id='c' AND viewer_id='hero'"
            )
        }
    assert known == {"home", "waypoint", "destination"}

    trusted = engine.world_systems_dispatch(
        "find_path",
        "c",
        {
            "start": {"map_id": "home-map", "x": 0, "y": 0, "z": 0},
            "goal": {"map_id": "vault-map", "x": 0, "y": 0, "z": 0},
        },
    )
    assert trusted["found"] is True
    assert trusted["path"][-1]["via_portal"] == "hidden-passage"

    hidden = _route_turn(engine, "hero", "hero-hidden-route")
    unbound = _route_turn(
        engine,
        "hero",
        "hero-unbound-route",
        goal_map="unbound-map",
    )
    missing = _route_turn(
        engine,
        "hero",
        "hero-missing-route",
        goal_map="missing-map",
    )
    inconsistent = _route_turn(
        engine,
        "hero",
        "hero-inconsistent-binding",
        goal_map="inconsistent-map",
    )
    wrong_scope = _route_turn(
        engine,
        "hero",
        "hero-non-location-scope",
        goal_map="non-location-scope-map",
    )
    wrong_actor = _route_turn(
        engine,
        "outsider",
        "outsider-known-only-to-hero",
        goal_map="destination-map",
    )
    for result in (hidden, unbound, missing, inconsistent, wrong_scope, wrong_actor):
        assert result["status"] == "failed"
        step = result["steps"][0]
        assert step["status"] == "rejected_by_action_boundary"
        assert step["error"] == {
            "code": "ACTION_REFERENCE_NOT_AVAILABLE",
            "stage": "availability",
            "retryable": True,
            "recovery": {"action": "refresh_authorized_state_and_replan"},
        }
        assert result["public_boundary_enforced"] is True
        assert result["pbem"]["enforced"] is False
        assert "result" not in step

    zero_hop = _route_turn(
        engine,
        "hero",
        "hero-known-self-route",
        goal_map="home-map",
    )
    assert zero_hop["status"] == "completed"
    zero_step = zero_hop["steps"][0]
    assert zero_hop["public_boundary_enforced"] is True
    assert zero_hop["pbem"]["enforced"] is False
    assert zero_step["result"]["path"] == [
        {"map_id": "home-map", "x": 0, "y": 0, "z": 0, "via_portal": None}
    ]

    detour = _route_turn(
        engine,
        "hero",
        "hero-visible-detour",
        goal_map="destination-map",
    )
    assert detour["status"] == "completed"
    route = detour["steps"][0]["result"]
    assert route["cost"] == 6
    assert [node["map_id"] for node in route["path"]] == [
        "home-map",
        "waypoint-map",
        "destination-map",
    ]
    assert {node["via_portal"] for node in route["path"]}.isdisjoint(
        {"hidden-shortcut-entry", "hidden-shortcut-exit", "secret-direct"}
    )
