"""Independent recipient-lifecycle probes for institution mission settlement."""
from __future__ import annotations

import pytest

from tests import test_emergent_institution_missions as fixtures
from tests.test_emergent_mission_review import _settle, _unsettled_terminal
from world_engine import WorldEngine


@pytest.fixture
def mission():
    value = fixtures.InstitutionMissionTests()
    value.setUp()
    try:
        yield value
    finally:
        value.tearDown()


def test_deceased_accepted_recipient_is_paid_once_without_resurrection(mission):
    mission._propose(mission._event("need_observed"))
    mission._accept()
    with mission.e._write_db() as db:
        db.execute(
            "UPDATE characters SET status='dead',hp=0 "
            "WHERE campaign_id='c' AND id='hero'"
        )

    mission._event("mission_done")
    mission.e.advance_world("c", 24 * 60)

    character = mission.e.get_character("c", "hero")
    assert character["status"] == "dead"
    assert character["hp"] == 0
    assert mission._balance("character", "hero") == 25
    assert mission._balance("npc", "patron") == 75
    with mission.e._db() as db:
        assert db.execute(
            "SELECT status FROM institution_mission_proposals "
            "WHERE campaign_id='c' AND id='mission1'"
        ).fetchone()["status"] == "paid"
        assert db.execute(
            "SELECT COUNT(*) FROM institution_mission_settlement_receipts "
            "WHERE campaign_id='c' AND proposal_id='mission1' AND kind='paid'"
        ).fetchone()[0] == 1

    # Reopening the durable world and advancing again must not replay the credit
    # or turn passive settlement into a character lifecycle mutation.
    reopened = WorldEngine(mission.e.db_path)
    reopened.advance_world("c", 24 * 60)
    assert reopened.get_character("c", "hero")["status"] == "dead"
    with reopened._db() as db:
        assert db.execute(
            "SELECT amount FROM owner_balances WHERE campaign_id='c' "
            "AND owner_kind='character' AND owner_id='hero' AND currency_key='gold'"
        ).fetchone()["amount"] == 25
        assert db.execute(
            "SELECT COUNT(*) FROM institution_mission_settlement_receipts "
            "WHERE campaign_id='c' AND proposal_id='mission1' AND kind='paid'"
        ).fetchone()[0] == 1


def test_dangling_recipient_fails_without_minting_or_consuming_escrow(
    mission, monkeypatch
):
    proposal, receipt = _unsettled_terminal(mission, monkeypatch)
    with mission.e._write_db() as db:
        # Simulate a corrupted/imported row. Settlement must not let the ledger's
        # generic owner key create a balance for a nonexistent character.
        db.execute(
            "UPDATE institution_mission_proposals SET recipient_id='ghost' "
            "WHERE campaign_id='c' AND id='mission1'"
        )

    with pytest.raises(ValueError, match="recipient no longer exists"):
        _settle(mission, receipt)

    assert mission._balance("npc", "patron") == 75
    assert mission._balance("character", "hero") == 0
    assert mission._balance("character", "ghost") == 0
    with mission.e._db() as db:
        commitment = db.execute(
            "SELECT status,consumed,released FROM politics_commitments "
            "WHERE campaign_id='c' AND id=?",
            (proposal["commitment_id"],),
        ).fetchone()
        assert dict(commitment) == {
            "status": "reserved",
            "consumed": 0.0,
            "released": 0.0,
        }
        assert db.execute(
            "SELECT COUNT(*) FROM institution_mission_settlement_receipts "
            "WHERE campaign_id='c' AND proposal_id='mission1'"
        ).fetchone()[0] == 0
