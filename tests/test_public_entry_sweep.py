"""Execute every registry-discovered public read entry through the real router."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.public_turn_contract import public_action_discovery_db

_FOREIGN_CANARY = "FOREIGN-CAMPAIGN-CANARY-DO-NOT-DISCLOSE"
_HIDDEN_CANARY = "LOCAL-HIDDEN-NPC-CANARY-DO-NOT-DISCLOSE"
_GAMEPLAY_TABLES = (
    "characters",
    "npcs",
    "relationships",
    "factions",
    "quests",
    "quest_runtime_instances",
    "inventories",
    "ownership",
    "owner_balances",
    "politics_commitments",
    "politics_projects",
    "economy_extractors",
    "economy_producers",
    "economy_transactions",
    "item_logistics_targets",
    "item_logistics_orders",
    "resource_nodes",
    "player_companion_contracts",
    "organization_profiles",
    "organization_memberships",
    "institution_mission_proposals",
    "institution_teaching_enrollments",
    "player_job_shifts",
    "player_activities",
    "player_survival",
    "player_discovery_records",
    "player_wilderness_discoveries",
    "we4_facts",
    "we4_beliefs",
)


def _playable_world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Public entry sweep", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_character("c", "hero", "Hero", location="square")
    engine.upsert_npc(
        "c",
        "hidden-canary",
        _HIDDEN_CANARY,
        location="square",
        stats={"hidden": True},
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )

    # A separate campaign proves that broad, unscoped reads cannot leak through
    # an otherwise-empty player result.
    engine.ensure_campaign(
        "foreign", _FOREIGN_CANARY, "2030-01-01T00:00:00+00:00"
    )
    engine.upsert_location("foreign", "elsewhere", _FOREIGN_CANARY)
    engine.upsert_character(
        "foreign", "foreign-canary", _FOREIGN_CANARY, location="elsewhere"
    )
    return engine


def _canonical_gameplay_state(engine: WorldEngine) -> dict[str, object]:
    """Exclude router/context receipts and save-slot play timestamps."""
    with engine._db() as db:
        present = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert not set(_GAMEPLAY_TABLES) - present
        return {
            "campaign_clock": tuple(
                tuple(row)
                for row in db.execute(
                    "SELECT id,world_time,revision FROM campaigns ORDER BY id"
                )
            ),
            **{
                table: (
                    tuple(
                        tuple(row)
                        for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')
                    )
                    if table in present
                    else ()
                )
                for table in _GAMEPLAY_TABLES
            },
        }


@pytest.mark.parametrize(
    "provider",
    tuple(PUBLIC_ACTION_REGISTRY),
    ids=lambda provider: provider.capability_id,
)
@pytest.mark.parametrize("transport", ["router", "http_enforce"])
def test_every_discovered_public_entry_executes_read_only(
    tmp_path: Path, provider, transport, monkeypatch
) -> None:
    seed = _playable_world(tmp_path / "discovery.sqlite3")
    with seed._db() as db:
        discovered = [
            entry
            for entry in public_action_discovery_db(db, "c")["entries"]
            if entry["capability"] == provider.capability_id
        ]
    assert discovered, f"{provider.capability_id} has no discovered entry"

    for index, discovered_entry in enumerate(discovered):
        action = discovered_entry["parameters"]["action"]
        engine = _playable_world(tmp_path / f"entry-{index}.sqlite3")
        if transport == "http_enforce":
            engine.configure_narrative("c", mode="enforce")
        with engine._db() as db:
            live_entries = public_action_discovery_db(db, "c")["entries"]
        assert discovered_entry in live_entries
        before = _canonical_gameplay_state(engine)

        result = engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="hero",
            mode="execute",
            intents=[discovered_entry],
            enforce_pbem=True,
            idempotency_key=f"entry-sweep:{provider.capability_id}:{action}",
        )

        assert result["status"] == "completed", (provider.capability_id, action, result)
        assert result["steps"][0]["status"] == "completed", (
            provider.capability_id,
            action,
            result["steps"][0],
        )
        assert isinstance(result["steps"][0]["result"], dict)
        if transport == "http_enforce":
            import app as api
            from fastapi.testclient import TestClient

            monkeypatch.setattr(api, "engine", engine)
            monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
            monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-http-entry-sweep-key-123456789")
            with TestClient(api.app) as client:
                response = client.post("/api/turn", headers={"Authorization": "Bearer isolated-http-entry-sweep-key-123456789"}, json={
                    "campaign_id": "c", "actor_kind": "character", "actor_id": "hero",
                    "mode": "execute", "intents": [discovered_entry],
                    "idempotency_key": f"http:{provider.capability_id}:{action}",
                })
                assert response.status_code == 200, response.text
                rendered = response.json()["_narrative_render_packet"]["authority"]["authoritative_state"]["turn_result"]
                assert rendered["steps"][0]["result"] == result["steps"][0]["result"]
                assert "context_packet" not in response.json()
                assert _FOREIGN_CANARY not in response.text
                assert _HIDDEN_CANARY not in response.text
                assert len(response.text) < 100_000
        assert _canonical_gameplay_state(engine) == before, (
            provider.capability_id,
            action,
        )
        assert _FOREIGN_CANARY not in json.dumps(result, sort_keys=True)
        assert _HIDDEN_CANARY not in json.dumps(result, sort_keys=True)
