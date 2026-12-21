"""Crash recovery for registry-managed router-owned elapsed time.

The provider receipt is committed before the router charges exact world time.
These tests inject a process exit in that gap: recovery must charge once, never
invoke crafting again, and reject an ambiguous clock instead of guessing.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from unittest.mock import patch

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.public_action_providers import CRAFTING_PROVIDER
from world_engine.public_action_registry import PublicActionRegistry
from world_engine.turn_router import TurnRouter


def _minutes_between(before: str, after: str) -> int:
    return int(
        (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
        // 60
    )


def _qty(engine: WorldEngine, item_id: str) -> float:
    return next(
        (
            float(row["qty"])
            for row in engine.get_inventory_items("c", "character", "hero")
            if row["item_id"] == item_id
        ),
        0.0,
    )


@pytest.fixture()
def engine(tmp_path) -> WorldEngine:
    value = WorldEngine(tmp_path / "registered-recovery.sqlite3")
    slot = value.create_save_slot("Recovery", campaign_id_hint="c", idempotency_key="slot")
    value.upsert_location("c", "camp", "Camp")
    value.upsert_character("c", "hero", "Hero", location="camp", hp=8, max_hp=8)
    value.bind_save_slot_character(slot["slot_id"], "hero")
    for item_id, name in (("grain", "Grain"), ("bread", "Bread")):
        value.save_item_def("c", item_id, name)
    with value._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,skill,dc,hours,
                   station_tag,metadata_json,updated_at)
               VALUES('c','bread','craft','{\"grain\":2}', 'bread',1,NULL,10,2,NULL,
                      '{\"player_craftable\":true}',?)""",
            (value._now(),),
        )
    value.set_inventory_item("c", "character", "hero", "grain", 2.0)
    value.resolve_turn("c", mode="capabilities")
    return value


def _request(engine: WorldEngine) -> dict:
    return {
        "actor_kind": "character",
        "actor_id": "hero",
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": "registered-time-crash",
        "enforce_pbem": True,
        "intents": [{
            "capability": "player.crafting.interact",
            "parameters": {"action": "craft", "recipe_id": "bread"},
        }],
    }


def _crash_before_registered_time(engine: WorldEngine, request: dict) -> None:
    """Leave the provider receipt/checkpoint committed but the time uncharged."""

    with patch.object(
        TurnRouter,
        "_apply_registered_time_charge",
        side_effect=SystemExit("injected before registered time"),
    ), pytest.raises(SystemExit):
        engine.resolve_turn("c", **request)


def _pending_packet(engine: WorldEngine) -> tuple[str, dict]:
    with engine._db() as db:
        row = db.execute(
            """SELECT turn_id,result_json FROM we4_turn_records
               WHERE campaign_id='c' AND status='pending'"""
        ).fetchone()
    assert row is not None
    return str(row["turn_id"]), engine._loads(row["result_json"])


def _write_pending_packet(engine: WorldEngine, turn_id: str, packet: dict) -> None:
    with engine._write_db() as db:
        db.execute(
            "UPDATE we4_turn_records SET result_json=? WHERE campaign_id='c' AND turn_id=?",
            (engine._dumps(packet), turn_id),
        )


def test_normal_registered_time_uses_atomic_receipt_not_plain_advance(engine: WorldEngine) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    # Registered router time must not touch the old split advance_world path.
    with patch.object(engine, "advance_world", side_effect=AssertionError("old path used")):
        result = engine.resolve_turn("c", **request)
    after = engine.get_campaign("c")["world_time"]
    assert result["status"] == "completed"
    assert _minutes_between(before, after) == 120
    with engine._db() as db:
        receipt = db.execute(
            "SELECT state,planned_minutes FROM we4_router_time_recovery_receipts WHERE campaign_id='c'"
        ).fetchone()
    assert dict(receipt) == {"state": "applied", "planned_minutes": 120}


def test_registered_checkpoint_recovers_time_once_without_reexecuting_provider(engine: WorldEngine) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]

    # The provider's crafting transaction has committed and the router has
    # checkpointed it, but process termination happens before the time charge.
    _crash_before_registered_time(engine, request)

    assert engine.get_campaign("c")["world_time"] == before
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c' AND kind='player_crafting'"
        ).fetchone()[0] == 1

    recovered = engine.resolve_turn("c", **request)
    after = engine.get_campaign("c")["world_time"]
    assert recovered["idempotent_replay"] is True
    assert recovered["status"] == "completed"
    assert recovered["recovery"]["time_charge"] == "applied_once"
    assert _minutes_between(before, after) == 120
    assert recovered["action_time"]["entries"][0]["applied_minutes"] == 120
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)

    # A second replay must use the terminal turn record and not charge or craft
    # a second time.
    replay = engine.resolve_turn("c", **request)
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c")["world_time"] == after
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)
    with engine._db() as db:
        assert db.execute(
            "SELECT state FROM we4_router_time_recovery_receipts WHERE campaign_id='c'"
        ).fetchone()[0] == "applied"
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c' AND kind='player_crafting'"
        ).fetchone()[0] == 1


@pytest.mark.parametrize("receipt_present", [True, False])
def test_unknown_registered_router_provider_uses_its_own_recovery_receipt(
    engine: WorldEngine,
    monkeypatch: pytest.MonkeyPatch,
    receipt_present: bool,
) -> None:
    """Recovery delegates proof to a registered provider, never a router switch."""

    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    _crash_before_registered_time(engine, request)
    turn_id, packet = _pending_packet(engine)
    intent_id = packet["steps"][0]["intent_id"]
    execution_key = f"wetp:{turn_id}:{intent_id}"
    capability_id = "test.router_receipt.interact"

    with engine._write_db() as db:
        db.execute(
            """CREATE TABLE test_router_provider_receipts(
                   campaign_id TEXT NOT NULL, execution_key TEXT NOT NULL,
                   PRIMARY KEY(campaign_id, execution_key))"""
        )
        if receipt_present:
            db.execute(
                "INSERT INTO test_router_provider_receipts(campaign_id,execution_key) VALUES(?,?)",
                ("c", execution_key),
            )

    seen: list[tuple[str, str, str, dict]] = []

    def verifier(db, campaign_id, actor_id, key, action_result):
        seen.append((campaign_id, actor_id, key, dict(action_result)))
        return db.execute(
            """SELECT 1 FROM test_router_provider_receipts
               WHERE campaign_id=? AND execution_key=?""",
            (campaign_id, key),
        ).fetchone() is not None

    provider = replace(
        CRAFTING_PROVIDER,
        capability_id=capability_id,
        time_recovery_receipt_exists=verifier,
    )
    monkeypatch.setattr(
        "world_engine.turn_router.PUBLIC_ACTION_REGISTRY",
        PublicActionRegistry((provider,)),
    )
    packet["steps"][0]["capability_id"] = capability_id
    _write_pending_packet(engine, turn_id, packet)

    if not receipt_present:
        with pytest.raises(ActionContractError) as exc:
            engine.resolve_turn("c", **request)
        assert exc.value.code == "ACTION_TIME_RECOVERY_INCONSISTENT"
        assert exc.value.stage == "recovery"
        assert engine.get_campaign("c")["world_time"] == before
    else:
        recovered = engine.resolve_turn("c", **request)
        assert recovered["idempotent_replay"] is True
        assert recovered["status"] == "completed"
        assert recovered["recovery"]["time_charge"] == "applied_once"
        assert _minutes_between(before, engine.get_campaign("c")["world_time"]) == 120
    assert len(seen) == 1
    assert seen[0][:3] == ("c", "hero", execution_key)
    assert seen[0][3]["action"] == "craft"


def test_registered_checkpoint_rejects_unrelated_exact_length_clock_without_receipt(engine: WorldEngine) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    _crash_before_registered_time(engine, request)

    # Even an *exactly matching* unrelated clock change is not proof. Only the
    # durable router receipt may establish that this charge happened.
    engine.advance_world("c", 120, reason="test external clock", simulate=False)
    ambiguous = engine.get_campaign("c")["world_time"]
    with pytest.raises(ActionContractError) as exc:
        engine.resolve_turn("c", **request)
    assert exc.value.code == "ACTION_TIME_RECOVERY_INCONSISTENT"
    assert exc.value.stage == "recovery"
    assert _minutes_between(before, engine.get_campaign("c")["world_time"]) == 120
    assert engine.get_campaign("c")["world_time"] == ambiguous
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c' AND kind='player_crafting'"
        ).fetchone()[0] == 1


@pytest.mark.parametrize("mutation", ["duplicate", "mismatch"])
def test_registered_checkpoint_rejects_duplicate_or_mismatched_top_level_ledger(engine: WorldEngine, mutation: str) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    _crash_before_registered_time(engine, request)
    turn_id, packet = _pending_packet(engine)
    entries = packet["action_time"]["entries"]
    assert len(entries) == 1
    if mutation == "duplicate":
        entries.append(dict(entries[0]))
    else:
        entries[0]["planned_minutes"] = 121
    _write_pending_packet(engine, turn_id, packet)

    with pytest.raises(ActionContractError) as exc:
        engine.resolve_turn("c", **request)
    assert exc.value.code == "ACTION_TIME_RECOVERY_INCONSISTENT"
    assert exc.value.stage == "recovery"
    assert engine.get_campaign("c")["world_time"] == before
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)


def test_registered_post_charge_crash_is_finalized_without_second_charge(engine: WorldEngine) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    original_charge = TurnRouter._apply_registered_time_charge

    def commit_then_exit(router, spec):
        original_charge(router, spec)
        raise SystemExit("injected after ordinary registered time commit")

    with patch.object(TurnRouter, "_apply_registered_time_charge", new=commit_then_exit), pytest.raises(SystemExit):
        engine.resolve_turn("c", **request)

    charged = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, charged) == 120
    recovered = engine.resolve_turn("c", **request)
    assert recovered["idempotent_replay"] is True
    assert recovered["status"] == "completed"
    assert engine.get_campaign("c")["world_time"] == charged
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)


def test_applied_recovery_receipt_survives_later_clock_change_before_turn_finalizer(engine: WorldEngine) -> None:
    request = _request(engine)
    before = engine.get_campaign("c")["world_time"]
    _crash_before_registered_time(engine, request)

    # Simulate termination after the recovery transaction (which atomically
    # commits time plus its receipt) but before the turn record becomes
    # terminal. A later legitimate clock advance must not turn that durable
    # proof into a second charge or a false corruption failure.
    with patch.object(
        TurnRouter,
        "_finalize_registered_time_recovery",
        side_effect=SystemExit("injected after atomic recovery"),
    ), pytest.raises(SystemExit):
        engine.resolve_turn("c", **request)
    charged = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, charged) == 120
    engine.advance_world("c", 1, reason="later clock", simulate=False)
    later = engine.get_campaign("c")["world_time"]

    recovered = engine.resolve_turn("c", **request)
    assert recovered["idempotent_replay"] is True
    assert recovered["status"] == "completed"
    assert engine.get_campaign("c")["world_time"] == later
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)


def test_multi_intent_recovery_is_explicitly_partial_and_allows_a_new_turn(engine: WorldEngine) -> None:
    request = _request(engine)
    request["idempotency_key"] = "registered-time-multi"
    request["intents"].append({
        "capability": "player.crafting.interact",
        "parameters": {"action": "options"},
    })
    _crash_before_registered_time(engine, request)

    recovered = engine.resolve_turn("c", **request)
    assert recovered["status"] == "partial_failed"
    assert recovered["context_phase"] == "recovery_checkpoint"
    assert recovered["context_refresh_required"] is True
    assert len(recovered["completed_intents"]) == 1
    assert (_qty(engine, "grain"), _qty(engine, "bread")) == (0.0, 1.0)

    follow_up = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="registered-time-follow-up",
        enforce_pbem=True,
        intents=[{
            "capability": "player.crafting.interact",
            "parameters": {"action": "options"},
        }],
    )
    assert follow_up["status"] == "completed"
