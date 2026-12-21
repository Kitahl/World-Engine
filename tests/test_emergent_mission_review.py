"""Independent adversarial settlement tests over canonical quest receipts."""
from datetime import datetime, timezone

import pytest

from tests import test_emergent_institution_missions as fixtures
from world_engine.quests import QuestRuntimeKernel


@pytest.fixture
def mission():
    value = fixtures.InstitutionMissionTests()
    value.setUp()
    try:
        yield value
    finally:
        value.tearDown()


def _unsettled_terminal(mission, monkeypatch):
    proposal = mission._propose(mission._event("need_observed"))
    mission._accept()
    # Record a genuine completed Quest receipt, while simulating the narrow
    # integration hook being unavailable. No invented receipt can authorize pay.
    monkeypatch.setattr(mission.e, "_apply_quest_terminal_obligations_db", lambda *args, **kwargs: None)
    mission._event("mission_done")
    QuestRuntimeKernel(mission.e).step("c")
    with mission.e._db() as db:
        receipt = dict(db.execute("SELECT * FROM quest_transition_receipts WHERE campaign_id='c' AND quest_id=? AND transition_kind='quest_completed'",
                                  (proposal["quest_id"],)).fetchone())
    return proposal, receipt


def _settle(mission, receipt):
    with mission.e._write_db() as db:
        return mission.k.settle_mission_terminal_db(db, "c", receipt, revision=mission._revision(db),
                                                    when=datetime(1492, 1, 1, 8, tzinfo=timezone.utc))


def test_forged_other_quest_receipt_cannot_unlock_funded_reward(mission, monkeypatch):
    _proposal, receipt = _unsettled_terminal(mission, monkeypatch)
    with pytest.raises(ValueError, match="canonically"):
        _settle(mission, {**receipt, "quest_id": "another_quest"})
    with pytest.raises(KeyError, match="canonical"):
        _settle(mission, {**receipt, "receipt_id": "invented_receipt"})
    with pytest.raises(ValueError, match="this campaign"):
        _settle(mission, {**receipt, "campaign_id": "another_campaign"})
    assert mission._balance("npc", "patron") == 75
    assert mission._balance("character", "hero") == 0
    assert _settle(mission, receipt)["paid"] is True
    assert _settle(mission, receipt)["replayed"] is True
    assert mission._balance("character", "hero") == 25


@pytest.mark.parametrize("column,value", [
    ("purpose_kind", "project"), ("purpose_id", "other_mission"),
    ("actor_id", "other_patron"), ("resource_key", "silver"),
    ("amount", 24),
])
def test_mismatched_escrow_neither_pays_nor_refunds_wrong_owner(mission, monkeypatch, column, value):
    proposal, receipt = _unsettled_terminal(mission, monkeypatch)
    with mission.e._write_db() as db:
        # The column comes exclusively from the fixed test parameter table.
        db.execute(f"UPDATE politics_commitments SET {column}=? WHERE campaign_id='c' AND id=?", (value, proposal["commitment_id"]))
    with pytest.raises(ValueError, match="commitment"):
        _settle(mission, receipt)
    with pytest.raises(ValueError, match="commitment"):
        with mission.e._write_db() as db:
            mission.k.cancel_mission_db(db, "c", "mission1", revision=mission._revision(db),
                                        when="1492-01-01T08:00:00+00:00")
    assert mission._balance("npc", "patron") == 75
    assert mission._balance("character", "hero") == 0
    with mission.e._db() as db:
        assert db.execute("SELECT COUNT(*) FROM institution_mission_settlement_receipts WHERE campaign_id='c'").fetchone()[0] == 0


def test_future_public_observation_cannot_fund_present_mission(mission):
    source = mission._event("need_observed")
    with mission.e._write_db() as db:
        db.execute("UPDATE events SET world_time='1492-01-02T08:00:00+00:00' WHERE id=?", (source,))
    with pytest.raises(ValueError):
        mission._propose(source)
    assert mission._balance("npc", "patron") == 100
    with mission.e._db() as db:
        assert db.execute("SELECT COUNT(*) FROM institution_mission_proposals").fetchone()[0] == 0


def test_unconscious_reward_recipient_does_not_block_world_or_take_an_action(mission):
    mission._propose(mission._event("need_observed"))
    mission._accept()
    with mission.e._write_db() as db:
        db.execute("UPDATE characters SET hp=0 WHERE campaign_id='c' AND id='hero'")
    mission._event("mission_done")
    mission.e.advance_world("c", 24 * 60)
    assert mission._balance("character", "hero") == 25
    assert mission._balance("npc", "patron") == 75
    assert mission.e.get_character("c", "hero")["hp"] == 0
    with mission.e._db() as db:
        assert db.execute("SELECT COUNT(*) FROM agency_plans WHERE campaign_id='c' AND actor_kind='character'").fetchone()[0] == 0
