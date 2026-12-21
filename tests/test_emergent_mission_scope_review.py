"""Institution-local mission terminal scope regressions."""
from __future__ import annotations

from copy import deepcopy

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


def _event_at(mission, event_type: str, region: str) -> int:
    with mission.e._write_db() as db:
        return mission.e._insert_event(
            db,
            "c",
            mission._revision(db),
            event_type,
            event_type,
            region=region,
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )


def _propose(mission, source_event_id: int, proposal_id: str, template_id: str) -> dict:
    with mission.e._write_db() as db:
        return mission.k.propose_mission_db(
            db,
            "c",
            proposal_id,
            template_id=template_id,
            source_event_id=source_event_id,
            patron_kind="npc",
            patron_id="patron",
            currency_key="gold",
            amount=25,
            bindings={"patron": "npc:patron"},
            revision=mission._revision(db),
            when="1492-01-01T08:00:00+00:00",
            max_attempts=2,
        )


def _enable_settlement(mission) -> None:
    def hook(db, campaign_id, receipt, revision, when, emit):
        return mission.k.settle_mission_terminal_db(
            db, campaign_id, receipt, revision=revision, when=when, emit=emit
        )

    mission.e._apply_quest_terminal_obligations_db = hook


def _proposal_status(mission, proposal_id: str) -> str:
    with mission.e._db() as db:
        return str(
            db.execute(
                "SELECT status FROM institution_mission_proposals "
                "WHERE campaign_id='c' AND id=?",
                (proposal_id,),
            ).fetchone()["status"]
        )


def test_implicit_terminal_region_defaults_to_local_quest_and_pays_once(mission) -> None:
    mission.e.upsert_location("c", "far", "Far")
    source = mission._event("need_observed")
    proposal = _propose(mission, source, "local", "public_need_mission")
    mission._accept("local", "hero")
    _enable_settlement(mission)

    with mission.e._db() as db:
        stored = mission.e._loads(
            db.execute(
                "SELECT template_json FROM institution_mission_templates "
                "WHERE campaign_id='c' AND id='public_need_mission'"
            ).fetchone()["template_json"]
        )
        bound = mission.e._loads(
            db.execute(
                "SELECT success_json FROM quest_nodes WHERE campaign_id='c' "
                "AND quest_id=? AND id='done'",
                (proposal["quest_id"],),
            ).fetchone()["success_json"]
        )
    assert "region" not in stored["nodes"][0]["success"]["event"]
    assert bound["event"]["region"] == "town"

    _event_at(mission, "mission_done", "far")
    QuestRuntimeKernel(mission.e).step("c")
    assert _proposal_status(mission, "local") == "accepted"
    assert mission._balance("character", "hero") == 0

    _event_at(mission, "mission_done", "town")
    QuestRuntimeKernel(mission.e).step("c")
    QuestRuntimeKernel(mission.e).step("c")
    assert _proposal_status(mission, "local") == "paid"
    assert mission._balance("character", "hero") == 25
    with mission.e._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM institution_mission_settlement_receipts "
            "WHERE campaign_id='c' AND proposal_id='local' AND kind='paid'"
        ).fetchone()[0] == 1


def test_explicit_remote_terminal_region_is_preserved_and_required(mission) -> None:
    mission.e.upsert_location("c", "far", "Far")
    template = deepcopy(mission._template())
    template["template_id"] = "remote_target"
    template["quest"]["id"] = "remote_target"
    template["nodes"][0]["success"]["event"]["region"] = "far"
    with mission.e._write_db() as db:
        mission.k.register_mission_template_db(
            db, "c", "remote_target", template, condition_event_type="need_observed"
        )
    proposal = _propose(mission, mission._event("need_observed"), "remote", "remote_target")
    assert proposal["status"] == "offered"
    mission._accept("remote", "hero")
    _enable_settlement(mission)

    _event_at(mission, "mission_done", "town")
    QuestRuntimeKernel(mission.e).step("c")
    assert _proposal_status(mission, "remote") == "accepted"

    _event_at(mission, "mission_done", "far")
    QuestRuntimeKernel(mission.e).step("c")
    assert _proposal_status(mission, "remote") == "paid"
    with mission.e._db() as db:
        stored = mission.e._loads(
            db.execute(
                "SELECT template_json FROM institution_mission_templates "
                "WHERE campaign_id='c' AND id='remote_target'"
            ).fetchone()["template_json"]
        )
    assert stored["nodes"][0]["success"]["event"]["region"] == "far"


def test_source_template_mismatch_or_unknown_source_location_leaves_escrow_untouched(mission) -> None:
    mission.e.upsert_location("c", "far", "Far")
    source_far = _event_at(mission, "need_observed", "far")
    with mission.e._write_db() as db:
        before = {
            "revision": db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0],
            "balance": db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' "
                "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
            ).fetchone()[0],
            "proposals": db.execute(
                "SELECT COUNT(*) FROM institution_mission_proposals WHERE campaign_id='c'"
            ).fetchone()[0],
            "commitments": db.execute(
                "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
            ).fetchone()[0],
        }
        with pytest.raises(ValueError, match="quest region must match"):
            mission.k.propose_mission_db(
                db,
                "c",
                "mismatch",
                template_id="public_need_mission",
                source_event_id=source_far,
                patron_kind="npc",
                patron_id="patron",
                currency_key="gold",
                amount=25,
                bindings={"patron": "npc:patron"},
                revision=int(before["revision"]),
                when="1492-01-01T08:00:00+00:00",
                max_attempts=2,
            )
        after = {
            "revision": db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0],
            "balance": db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' "
                "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
            ).fetchone()[0],
            "proposals": db.execute(
                "SELECT COUNT(*) FROM institution_mission_proposals WHERE campaign_id='c'"
            ).fetchone()[0],
            "commitments": db.execute(
                "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
            ).fetchone()[0],
        }
    assert after == before

    derived = deepcopy(mission._template())
    derived["template_id"] = "derived_local"
    derived["quest"]["id"] = "derived_local"
    derived["quest"].pop("region")
    with mission.e._write_db() as db:
        mission.k.register_mission_template_db(
            db, "c", "derived_local", derived, condition_event_type="need_observed"
        )
    proposal = _propose(mission, source_far, "derived", "derived_local")
    with mission.e._db() as db:
        quest = db.execute(
            "SELECT region FROM quests WHERE campaign_id='c' AND id=?", (proposal["quest_id"],)
        ).fetchone()
        success = mission.e._loads(
            db.execute(
                "SELECT success_json FROM quest_nodes WHERE campaign_id='c' "
                "AND quest_id=? AND id='done'",
                (proposal["quest_id"],),
            ).fetchone()["success_json"]
        )
    assert quest["region"] == "far"
    assert success["event"]["region"] == "far"

    source_unknown = _event_at(mission, "need_observed", "unknown")
    with mission.e._write_db() as db:
        balance_before = db.execute(
            "SELECT amount FROM owner_balances WHERE campaign_id='c' "
            "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
        ).fetchone()[0]
        commitments_before = db.execute(
            "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()[0]
        with pytest.raises(ValueError, match="existing location"):
            mission.k.propose_mission_db(
                db,
                "c",
                "unknown_location",
                template_id="derived_local",
                source_event_id=source_unknown,
                patron_kind="npc",
                patron_id="patron",
                currency_key="gold",
                amount=25,
                bindings={"patron": "npc:patron"},
                revision=db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0],
                when="1492-01-01T08:00:00+00:00",
                max_attempts=2,
            )
        assert db.execute(
            "SELECT amount FROM owner_balances WHERE campaign_id='c' "
            "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
        ).fetchone()[0] == balance_before
        assert db.execute(
            "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()[0] == commitments_before


@pytest.mark.parametrize("explicit_region", [None, "", [], "unknown", "$missing"])
def test_explicit_terminal_region_must_resolve_to_existing_location(mission, explicit_region) -> None:
    source = mission._event("need_observed")
    template = deepcopy(mission._template())
    template["template_id"] = "invalid_terminal_region"
    template["quest"]["id"] = "invalid_terminal_region"
    template["nodes"][0]["success"]["event"]["region"] = explicit_region
    with mission.e._write_db() as db:
        mission.k.register_mission_template_db(
            db,
            "c",
            "invalid_terminal_region",
            template,
            condition_event_type="need_observed",
        )
        before = {
            "revision": db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0],
            "balance": db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' "
                "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
            ).fetchone()[0],
            "commitments": db.execute(
                "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
            ).fetchone()[0],
        }
        with pytest.raises(ValueError, match="terminal event region"):
            mission.k.propose_mission_db(
                db,
                "c",
                "invalid_terminal_proposal",
                template_id="invalid_terminal_region",
                source_event_id=source,
                patron_kind="npc",
                patron_id="patron",
                currency_key="gold",
                amount=25,
                bindings={"patron": "npc:patron"},
                revision=int(before["revision"]),
                when="1492-01-01T08:00:00+00:00",
                max_attempts=2,
            )
        after = {
            "revision": db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0],
            "balance": db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' "
                "AND owner_kind='npc' AND owner_id='patron' AND currency_key='gold'"
            ).fetchone()[0],
            "commitments": db.execute(
                "SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'"
            ).fetchone()[0],
        }
    assert after == before
