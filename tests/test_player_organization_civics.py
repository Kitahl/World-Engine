from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel
from world_engine.player_organization_civics import (
    CIVIC_DONATION_MINUTES,
    ORGANIZATION_CIVIC_PROVIDER,
    PlayerOrganizationCivicError,
    PlayerOrganizationCivicKernel,
)
from world_engine.player_organizations import PlayerOrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.save_slots import SaveSlotKernel
from world_engine.simulation import SimulationKernel


START = datetime(1492, 1, 1, 8, tzinfo=timezone.utc)


def _world(path: Path) -> tuple[WorldEngine, PlayerOrganizationCivicKernel, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Civic associations", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_location("c", "far", "Far", region="border")
    engine.upsert_faction("c", "council", "Town Council", region="heartland")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character("c", "member", "Member", hp=10, max_hp=10, location="town")
    SaveSlotKernel(engine).ensure_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "timber", "Timber")

    organizations = PlayerOrganizationKernel(engine)
    civic = PlayerOrganizationCivicKernel(engine)
    with engine._write_db() as db:
        civic.install_schema_db(db)
        PoliticsKernel(engine).set_control_db(
            db, "c", "town", "council", control=1.0, occupation_state="controlled",
            reason="fixture", revision=engine._next_revision(db, "c"), when=START,
        )
    formed = organizations.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={
            "action": "form", "name": "Lantern Circle", "purpose": "Repair the town.",
            "_server_execution_key": "form",
        },
    )
    faction_id = formed["organization"]["faction_id"]
    with engine._write_db() as db:
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", faction_id, "gp", 30.0)
        economy._set_inventory_qty_db(db, "c", "faction", faction_id, "timber", 8.0)
    return engine, civic, faction_id


def _balance(engine: WorldEngine, owner_kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", owner_kind, owner_id, "gp")


def _qty(engine: WorldEngine, owner_kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(db, "c", owner_kind, owner_id, "timber")


def test_leader_donation_moves_real_shared_resources_to_the_settlement_ledger(
    tmp_path: Path,
) -> None:
    engine, civic, faction_id = _world(tmp_path / "world.sqlite3")
    assert civic.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "options"}) == {
        "version": "WE-PLAYER-ORGANIZATION-CIVICS-1.0",
        "action": "options",
        "available": True,
        "associations": [{"faction_id": faction_id, "name": "Lantern Circle"}],
        "duration_minutes": 0,
    }
    assert civic.quote_duration("c", "hero", {
        "action": "donate_money", "faction_id": faction_id, "currency_key": "gp", "amount": 7,
    }) == CIVIC_DONATION_MINUTES

    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    money_payload = {
        "action": "donate_money", "faction_id": faction_id, "currency_key": "gp", "amount": 7,
        "_server_execution_key": "money-one",
    }
    money = civic.dispatch("c", actor_kind="character", actor_id="hero", payload=money_payload)
    assert money["contribution"] == {"kind": "currency", "key": "gp", "amount": 7.0}
    assert (_balance(engine, "faction", faction_id), _balance(engine, "location", "town")) == (23.0, 7.0)
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - before == timedelta(minutes=5)
    assert civic.dispatch("c", actor_kind="character", actor_id="hero", payload=money_payload) == money
    assert (_balance(engine, "faction", faction_id), _balance(engine, "location", "town")) == (23.0, 7.0)

    item = civic.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "donate_item", "faction_id": faction_id, "item_id": "timber", "qty": 3,
                 "_server_execution_key": "item-one"},
    )
    assert item["contribution"] == {"kind": "item", "item_id": "timber", "qty": 3.0}
    assert (_qty(engine, "faction", faction_id), _qty(engine, "location", "town")) == (5.0, 3.0)
    with engine._db() as db:
        event = db.execute(
            "SELECT payload_json FROM events WHERE campaign_id='c' AND event_type='civic_donation' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert engine._loads(event["payload_json"])["location_id"] == "town"


def test_civic_provider_is_registered_and_executes_through_public_turns(tmp_path: Path) -> None:
    engine, _civic, faction_id = _world(tmp_path / "public.sqlite3")
    assert PUBLIC_ACTION_REGISTRY.require(
        "player.organization_civic.interact"
    ) is ORGANIZATION_CIVIC_PROVIDER
    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{
            "capability": "player.organization_civic.interact",
            "parameters": {
                "action": "donate_money",
                "faction_id": faction_id,
                "currency_key": "gp",
                "amount": 4.0,
            },
        }],
        enforce_pbem=True,
        idempotency_key="public-civic-donation",
    )
    assert result["status"] == "completed", result
    step = result["steps"][0]
    assert step["result"]["contribution"] == {
        "kind": "currency", "key": "gp", "amount": 4.0,
    }
    assert step["action_time"]["planned_minutes"] == CIVIC_DONATION_MINUTES
    assert step["action_time"]["applied_minutes"] == CIVIC_DONATION_MINUTES
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - before == timedelta(minutes=5)
    replay = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="execute",
        intents=[{
            "capability": "player.organization_civic.interact",
            "parameters": {
                "action": "donate_money",
                "faction_id": faction_id,
                "currency_key": "gp",
                "amount": 4.0,
            },
        }],
        enforce_pbem=True,
        idempotency_key="public-civic-donation",
    )
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == result["steps"]
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - before == timedelta(minutes=5)
    assert _balance(engine, "faction", faction_id) == 26.0


def test_civic_donation_is_usable_by_the_existing_project_commitment_ledger(tmp_path: Path) -> None:
    engine, civic, faction_id = _world(tmp_path / "world.sqlite3")
    civic.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "donate_money", "faction_id": faction_id, "currency_key": "gp", "amount": 10,
                 "_server_execution_key": "fund-project"},
    )
    civic.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "donate_item", "faction_id": faction_id, "item_id": "timber", "qty": 2,
                 "_server_execution_key": "stock-project"},
    )
    with engine._write_db() as db:
        now = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
        project = PoliticsKernel(engine).create_project_db(
            db, "c", "civic-project", owner_faction_id="council", location_id="town",
            project_kind="fixture", name="Repair", work_required=1,
            requirements=[
                {"kind": "currency", "key": "gp", "amount": 10, "actor_kind": "location", "actor_id": "town"},
                {"kind": "inventory", "key": "timber", "amount": 2, "actor_kind": "location", "actor_id": "town"},
            ],
            revision=engine._next_revision(db, "c"), when=now,
        )
    assert project["status"] == "planned"
    with engine._db() as db:
        commitments = db.execute(
            "SELECT resource_kind,status FROM politics_commitments WHERE campaign_id='c' AND purpose_id='civic-project' ORDER BY resource_kind"
        ).fetchall()
    assert [(row["resource_kind"], row["status"]) for row in commitments] == [
        ("currency", "reserved"), ("inventory", "reserved"),
    ]


def test_civic_donation_never_grants_remote_member_or_uncontrolled_settlement_authority(tmp_path: Path) -> None:
    engine, civic, faction_id = _world(tmp_path / "world.sqlite3")
    before_time = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        db.execute("UPDATE characters SET location='far' WHERE campaign_id='c' AND id='hero'")
    with pytest.raises(PlayerOrganizationCivicError, match="home settlement"):
        civic.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "donate_money", "faction_id": faction_id, "currency_key": "gp", "amount": 1,
                     "_server_execution_key": "remote"},
        )
    assert engine.get_campaign("c")["world_time"] == before_time
    assert _balance(engine, "faction", faction_id) == 30.0

    with engine._write_db() as db:
        db.execute("UPDATE characters SET location='town' WHERE campaign_id='c' AND id='hero'")
        PoliticsKernel(engine).set_control_db(
            db, "c", "town", "council", control=1.0, occupation_state="contested",
            reason="fixture contest", revision=engine._next_revision(db, "c"), when=START,
        )
    with pytest.raises(PlayerOrganizationCivicError, match="civic ledger"):
        civic.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "donate_money", "faction_id": faction_id, "currency_key": "gp", "amount": 1,
                     "_server_execution_key": "contested"},
        )
    assert _balance(engine, "faction", faction_id) == 30.0

    with pytest.raises(ActionContractError) as unavailable:
        ORGANIZATION_CIVIC_PROVIDER.reference_resolver(
            engine, "c", "character", "hero",
            {"action": "donate_money", "faction_id": "not-a-player-group", "currency_key": "gp", "amount": 1.0},
        )
    assert unavailable.value.stage == "availability"


def test_civic_donation_revalidates_the_exact_controller_after_time(
    tmp_path: Path, monkeypatch,
) -> None:
    engine, civic, faction_id = _world(tmp_path / "controller-change.sqlite3")
    engine.upsert_faction("c", "rival", "Rival Council", region="heartland")
    before_time = engine.get_campaign("c")["world_time"]
    before_source = _balance(engine, "faction", faction_id)
    original_advance = SimulationKernel.advance_db

    def advance_then_transfer_control(self, db, campaign_id, minutes, **kwargs):
        result = original_advance(self, db, campaign_id, minutes, **kwargs)
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "town",
            "rival",
            control=1.0,
            occupation_state="controlled",
            reason="test transfer",
            revision=engine._next_revision(db, "c"),
            when=datetime.fromisoformat(str(result["world_time"])),
        )
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", advance_then_transfer_control)
    with pytest.raises(PlayerOrganizationCivicError, match="recipient changed"):
        civic.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "donate_money",
                "faction_id": faction_id,
                "currency_key": "gp",
                "amount": 3,
                "_server_execution_key": "controller-change",
            },
        )
    assert engine.get_campaign("c")["world_time"] == before_time
    assert _balance(engine, "faction", faction_id) == before_source
    assert _balance(engine, "location", "town") == 0.0
    with engine._db() as db:
        control = db.execute(
            "SELECT controller_faction_id FROM politics_territorial_control WHERE campaign_id='c' AND location_id='town'"
        ).fetchone()
        assert control["controller_faction_id"] == "council"
        assert db.execute(
            "SELECT COUNT(*) FROM player_organization_civic_commands WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def test_civic_item_reference_and_insufficient_stock_fail_without_elapsed_state(tmp_path: Path) -> None:
    engine, civic, faction_id = _world(tmp_path / "item-failure.sqlite3")
    before_time = engine.get_campaign("c")["world_time"]
    with pytest.raises(ActionContractError) as unknown:
        ORGANIZATION_CIVIC_PROVIDER.reference_resolver(
            engine,
            "c",
            "character",
            "hero",
            {
                "action": "donate_item",
                "faction_id": faction_id,
                "item_id": "missing-item",
                "qty": 1.0,
            },
        )
    assert unknown.value.stage == "availability"

    with pytest.raises(ValueError):
        civic.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "donate_item",
                "faction_id": faction_id,
                "item_id": "timber",
                "qty": 9.0,
                "_server_execution_key": "too-much-timber",
            },
        )
    assert engine.get_campaign("c")["world_time"] == before_time
    assert (_qty(engine, "faction", faction_id), _qty(engine, "location", "town")) == (8.0, 0.0)
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='civic_donation'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM player_organization_civic_commands WHERE campaign_id='c'"
        ).fetchone()[0] == 0
