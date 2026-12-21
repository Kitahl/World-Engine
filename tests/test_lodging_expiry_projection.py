"""Public lodging occupancy follows campaign time, not stale list length."""

from __future__ import annotations

from datetime import datetime

from world_engine.engine import WorldEngine
from world_engine.world_systems import WorldSystemsKernel


def test_world_context_ignores_expired_stay_but_counts_future_guest(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "lodging-expiry.sqlite3")
    engine.ensure_campaign("c", "Lodging expiry", "2020-01-01T14:51:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_character("c", "guest", "Guest", location="town")
    engine.upsert_npc("c", "galen", "Galen", location="town")
    WorldSystemsKernel(engine).save_service(
        "c",
        "inn",
        "town",
        "lodging",
        "Galen's Inn",
        operator_id="galen",
        state={
            "visibility": "public",
            "active": True,
            "provider_npc_id": "galen",
            "lodging": {
                "price": 2,
                "currency_key": "gp",
                "capacity": 8,
                "duration_minutes": 480,
                "credit_owner": {"kind": "npc", "id": "galen"},
                "reservations": [
                    {"actor_id": "hero", "ends_at": "2020-01-01T22:51:00+00:00"},
                    {"actor_id": "guest", "ends_at": "2020-01-01T23:30:00+00:00"},
                ],
            },
        },
    )

    engine.advance_world("c", 485, reason="eight-hour stay plus dialogue", simulate=True)
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) == datetime.fromisoformat(
        "2020-01-01T22:56:00+00:00"
    )

    scene = engine.get_world_context("c", "town")["player_scene"]
    lodging = next(service for service in scene["services"] if service["id"] == "inn")[
        "lodging"
    ]
    assert lodging["capacity"] == 8
    assert lodging["available_capacity"] == 7
