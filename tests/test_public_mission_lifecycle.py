"""Public accepted-mission status and cancellation lifecycle regressions."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references
from world_engine.institutions import InstitutionKernel


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Public mission lifecycle", "1492-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_npc("c", "patron", "Patron", location="town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_character("c", "other", "Other", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    kernel = InstitutionKernel(engine)
    template = {
        "template_id": "public_need",
        "visibility": "public",
        "bindings": {"patron": {"kind": "npc"}},
        "quest": {
            "id": "public_need",
            "title": "Help the town",
            "status": "inactive",
            "owner_id": "$patron.id",
            "region": "town",
            "objectives": ["Resolve the public need"],
        },
        "nodes": [{
            "id": "done",
            "status": "active",
            "success": {"event": {
                "event_type": "public_need_done",
                "sensitivity": "PUBLIC",
                "scope_type": "WORLD",
            }},
            "state": {"terminal": True},
        }],
        "edges": [],
    }
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO owner_balances(
                       campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c','npc','patron','gold',100,?)""",
            (engine._now(),),
        )
        kernel.register_mission_template_db(
            db, "c", "public_need", template, condition_event_type="public_need"
        )
        revision = engine._next_revision(db, "c")
        source_event_id = engine._insert_event(
            db, "c", revision, "public_need", "The town needs help",
            region="town", sensitivity="PUBLIC", scope_type="WORLD",
        )
        kernel.propose_mission_db(
            db, "c", "mission_one", template_id="public_need",
            source_event_id=source_event_id, patron_kind="npc", patron_id="patron",
            currency_key="gold", amount=25, bindings={"patron": "npc:patron"},
            revision=revision,
            when=datetime.fromisoformat(
                db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]
            ),
        )
    return engine


def _turn(engine: WorldEngine, action: str, key: str, **parameters):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        enforce_pbem=True, idempotency_key=key,
        intents=[{
            "capability": "institutions.interact",
            "parameters": {"action": action, **parameters},
        }],
    )


def _balance(engine: WorldEngine, kind: str, actor_id: str) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind=? AND owner_id=? AND currency_key='gold'""",
            (kind, actor_id),
        ).fetchone()
    return 0.0 if row is None else float(row["amount"])


def _old_command_schema(db) -> None:
    """Recreate the shipped pre-cancellation CHECK while preserving its rows."""
    db.execute(
        "ALTER TABLE institution_public_commands RENAME TO institution_public_commands_current"
    )
    db.execute(
        """CREATE TABLE institution_public_commands (
               campaign_id TEXT NOT NULL,
               command_id TEXT NOT NULL,
               request_digest TEXT NOT NULL,
               actor_id TEXT NOT NULL,
               action TEXT NOT NULL CHECK(action IN ('accept_mission','start_teaching','cancel_teaching')),
               result_json TEXT NOT NULL,
               revision INTEGER NOT NULL,
               world_time TEXT NOT NULL,
               PRIMARY KEY(campaign_id,command_id),
               FOREIGN KEY(campaign_id,actor_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
           )"""
    )
    db.execute(
        """INSERT INTO institution_public_commands
               SELECT * FROM institution_public_commands_current"""
    )
    db.execute("DROP TABLE institution_public_commands_current")


def test_public_turn_accept_status_cancel_refunds_and_replays_after_migration(tmp_path: Path) -> None:
    path = tmp_path / "mission.sqlite3"
    engine = _world(path)
    world_time = engine.get_campaign("c")["world_time"]

    accepted = _turn(engine, "accept_mission", "accept", mission_id="mission_one")
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["mission"]["status"] == "accepted"
    assert engine.get_campaign("c")["world_time"] == world_time
    with engine._db() as db:
        rows_before = [tuple(row) for row in db.execute(
            "SELECT * FROM institution_public_commands ORDER BY campaign_id,command_id"
        )]
    assert len(rows_before) == 1

    # Simulate reopening a save created before cancel_mission widened the CHECK.
    with engine._write_db() as db:
        _old_command_schema(db)
    reopened = WorldEngine(path)
    with reopened._db() as db:
        rows_after = [tuple(row) for row in db.execute(
            "SELECT * FROM institution_public_commands ORDER BY campaign_id,command_id"
        )]
        schema = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='institution_public_commands'"
        ).fetchone()[0]
    assert rows_after == rows_before
    assert "'cancel_mission'" in schema

    status = _turn(reopened, "mission_status", "status", mission_id="mission_one")
    assert status["steps"][0]["result"]["mission"]["status"] == "accepted"
    cancelled = _turn(reopened, "cancel_mission", "cancel", mission_id="mission_one")
    assert cancelled["steps"][0]["result"]["mission"]["status"] == "cancelled"
    assert reopened.get_campaign("c")["world_time"] == world_time
    assert _balance(reopened, "npc", "patron") == 100.0
    assert _balance(reopened, "character", "hero") == 0.0
    with reopened._db() as db:
        state = db.execute(
            """SELECT p.status,q.status AS quest_status,c.status AS commitment_status
               FROM institution_mission_proposals p
               JOIN quests q ON q.campaign_id=p.campaign_id AND q.id=p.quest_id
               JOIN politics_commitments c ON c.campaign_id=p.campaign_id AND c.id=p.commitment_id
               WHERE p.campaign_id='c' AND p.id='mission_one'"""
        ).fetchone()
        assert tuple(state) == ("cancelled", "abandoned", "released")
        assert db.execute(
            """SELECT COUNT(*) FROM institution_mission_settlement_receipts
               WHERE campaign_id='c' AND proposal_id='mission_one' AND kind='refunded'"""
        ).fetchone()[0] == 1

    campaign_after = reopened.get_campaign("c")
    replay_engine = WorldEngine(path)
    replay = _turn(replay_engine, "cancel_mission", "cancel", mission_id="mission_one")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == cancelled["steps"][0]["result"]
    assert replay_engine.get_campaign("c") == campaign_after
    assert _turn(replay_engine, "mission_status", "cancelled-status", mission_id="mission_one")[
        "steps"
    ][0]["result"]["mission"]["status"] == "cancelled"


@pytest.mark.parametrize("action", ["mission_status", "cancel_mission"])
def test_foreign_hidden_and_missing_mission_references_are_indistinguishable(
    tmp_path: Path, action: str,
) -> None:
    engine = _world(tmp_path / f"references-{action}.sqlite3")
    _turn(engine, "accept_mission", "accept", mission_id="mission_one")

    def rejected(actor_id: str, mission_id: str) -> dict:
        with pytest.raises(ActionContractError) as caught:
            resolve_action_references(
                engine, "c", actor_kind="character", actor_id=actor_id,
                capability_id="institutions.interact",
                parameters={"action": action, "mission_id": mission_id},
            )
        return caught.value.public_detail()

    foreign = rejected("other", "mission_one")
    missing = rejected("hero", "missing")
    with engine._write_db() as db:
        db.execute(
            """UPDATE quest_runtime_instances SET visibility='private'
               WHERE campaign_id='c' AND quest_id=(
                   SELECT quest_id FROM institution_mission_proposals
                   WHERE campaign_id='c' AND id='mission_one'
               )"""
        )
    hidden = rejected("hero", "mission_one")
    assert foreign == missing == hidden
    assert hidden["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"


def test_cancel_delegate_failure_rolls_back_and_terminal_missions_are_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _world(tmp_path / "rollback.sqlite3")
    _turn(engine, "accept_mission", "accept", mission_id="mission_one")
    before = engine.get_campaign("c")
    original = InstitutionKernel.cancel_mission_db

    def fail_after_cancel(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise RuntimeError("forced cancellation failure")

    monkeypatch.setattr(InstitutionKernel, "cancel_mission_db", fail_after_cancel)
    with pytest.raises(RuntimeError, match="forced cancellation failure"):
        engine.institution_interact(
            "c", "cancel_mission", "character", "hero",
            {"action": "cancel_mission", "mission_id": "mission_one",
             "_server_execution_key": "rollback"},
        )
    monkeypatch.setattr(InstitutionKernel, "cancel_mission_db", original)
    assert engine.get_campaign("c") == before
    assert _balance(engine, "npc", "patron") == 75.0
    with engine._db() as db:
        state = db.execute(
            """SELECT p.status,q.status AS quest_status,c.status AS commitment_status
               FROM institution_mission_proposals p
               JOIN quests q ON q.campaign_id=p.campaign_id AND q.id=p.quest_id
               JOIN politics_commitments c ON c.campaign_id=p.campaign_id AND c.id=p.commitment_id
               WHERE p.campaign_id='c' AND p.id='mission_one'"""
        ).fetchone()
        assert tuple(state) == ("accepted", "active", "reserved")
        assert db.execute(
            """SELECT COUNT(*) FROM institution_mission_settlement_receipts
               WHERE campaign_id='c' AND proposal_id='mission_one'"""
        ).fetchone()[0] == 0

    for proposal_status, quest_status in (("accepted", "completed"), ("paid", "completed")):
        with engine._write_db() as db:
            db.execute(
                "UPDATE institution_mission_proposals SET status=? WHERE campaign_id='c' AND id='mission_one'",
                (proposal_status,),
            )
            db.execute(
                """UPDATE quests SET status=? WHERE campaign_id='c' AND id=(
                       SELECT quest_id FROM institution_mission_proposals
                       WHERE campaign_id='c' AND id='mission_one')""",
                (quest_status,),
            )
        before_terminal = engine.get_campaign("c")
        blocked = _turn(
            engine, "cancel_mission", f"blocked-{proposal_status}",
            mission_id="mission_one",
        )
        assert blocked["status"] == "failed"
        assert blocked["steps"][0]["error"]["code"] == "ACTION_REJECTED"
        assert engine.get_campaign("c") == before_terminal
        assert _balance(engine, "npc", "patron") == 75.0
