"""A player can finish an accepted settlement without administrative calls."""

from tests.test_justice_kernel import POLICY, _dispatch, _world
from world_engine import WorldEngine
from world_engine.justice import JusticeKernel


def _turn(engine, action, key, *, case_id="case"):
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
        intents=[
            {
                "capability": "player.justice.interact",
                "parameters": {
                    "action": action,
                    "case_id": case_id,
                },
            }
        ],
    )
    assert result["status"] == "completed", result
    return result


def _seed_second_case(engine: WorldEngine) -> None:
    engine.world_systems_dispatch(
        "record_crime",
        "c",
        {
            "crime_id": "second-crime",
            "offender_kind": "character",
            "offender_id": "hero",
            "jurisdiction": "town",
            "offense": "second_theft",
            "severity": 0.5,
            "evidence": 0.8,
        },
    )
    _dispatch(
        engine,
        "open_case",
        "open-second",
        case_id="second-case",
        source_crime_id="second-crime",
    )


def test_public_surrender_negotiate_pay_release_and_reopen(tmp_path):
    engine = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    _turn(engine, "surrender", "give-up")
    assert JusticeKernel(engine).actor_restrictions(
        "c", actor_kind="character", actor_id="hero"
    )["in_custody"]
    result = _turn(engine, "negotiate", "settle")
    case = result["steps"][0]["result"]["result"]["case"]
    assert case["status"] == "adjudicated"
    assert case["disposition"]["amount"] == 7.0
    _turn(engine, "comply", "pay")
    assert not JusticeKernel(engine).actor_restrictions(
        "c", actor_kind="character", actor_id="hero"
    )["in_custody"]
    before = engine.get_campaign("c")["world_time"]
    reopened = WorldEngine(engine.db_path)
    assert _turn(reopened, "comply", "pay")["idempotent_replay"]
    assert reopened.get_campaign("c")["world_time"] == before
    with reopened._db() as db:
        rows = db.execute(
            "SELECT owner_kind,owner_id,amount FROM owner_balances WHERE campaign_id='c' AND currency_key='gp'"
        ).fetchall()
    balances = {(row["owner_kind"], row["owner_id"]): row["amount"] for row in rows}
    assert balances[("character", "hero")] == 43
    assert balances[("faction", "watch")] == 7


def test_failed_public_negotiation_records_no_conviction_or_disposition(tmp_path):
    engine = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    _dispatch(
        engine,
        "configure_jurisdiction_policy",
        "policy-impossible-negotiation",
        location_id="town",
        policy={**POLICY, "negotiate_dc": 100},
    )
    result = _turn(engine, "negotiate", "failed-settlement")
    assert result["steps"][0]["result"]["result"]["case"]["status"] == "open"
    with engine._db() as db:
        row = db.execute(
            """SELECT status,disposition_json,state_json FROM justice_cases
                WHERE campaign_id='c' AND id='case'"""
        ).fetchone()
        hero = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
                AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'"""
        ).fetchone()[0]
        watch = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
                AND owner_kind='faction' AND owner_id='watch' AND currency_key='gp'"""
        ).fetchone()
    state = engine._loads(row["state_json"])
    assert row["status"] == "open"
    assert engine._loads(row["disposition_json"]) == {}
    assert state["negotiation"]["accepted"] is False
    assert state["negotiation"]["restitution_amount"] is None
    assert hero == 50
    assert watch is None


def test_insufficient_public_restitution_keeps_money_case_and_custody_atomic(tmp_path):
    engine = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    _turn(engine, "surrender", "insufficient-surrender")
    _turn(engine, "negotiate", "insufficient-negotiate")
    with engine._write_db() as db:
        db.execute(
            """UPDATE owner_balances SET amount=1 WHERE campaign_id='c'
                AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'"""
        )
    with engine._db() as db:
        before_case = tuple(
            db.execute(
                """SELECT status,disposition_json,closed_world_time FROM justice_cases
                    WHERE campaign_id='c' AND id='case'"""
            ).fetchone()
        )
        before_custody = tuple(
            db.execute(
                """SELECT released_world_time,revision FROM justice_custody
                    WHERE campaign_id='c' AND case_id='case'"""
            ).fetchone()
        )
    failed = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key="insufficient-comply",
        intents=[
            {
                "capability": "player.justice.interact",
                "parameters": {"action": "comply", "case_id": "case"},
            }
        ],
    )
    assert failed["status"] == "failed"
    with engine._db() as db:
        after_case = tuple(
            db.execute(
                """SELECT status,disposition_json,closed_world_time FROM justice_cases
                    WHERE campaign_id='c' AND id='case'"""
            ).fetchone()
        )
        after_custody = tuple(
            db.execute(
                """SELECT released_world_time,revision FROM justice_custody
                    WHERE campaign_id='c' AND case_id='case'"""
            ).fetchone()
        )
        hero = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
                AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'"""
        ).fetchone()[0]
        watch = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
                AND owner_kind='faction' AND owner_id='watch' AND currency_key='gp'"""
        ).fetchone()
    assert after_case == before_case
    assert after_custody == before_custody
    assert hero == 1
    assert watch is None
    assert JusticeKernel(engine).actor_restrictions(
        "c", actor_kind="character", actor_id="hero"
    )["in_custody"]


def test_restitution_releases_only_its_case_when_another_custody_is_active(tmp_path):
    engine = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    _seed_second_case(engine)
    _turn(engine, "surrender", "first-surrender")
    _turn(engine, "surrender", "second-surrender", case_id="second-case")
    _turn(engine, "negotiate", "first-negotiate")
    _turn(engine, "comply", "first-payment")
    with engine._db() as db:
        custody = {
            str(row["case_id"]): row["released_world_time"]
            for row in db.execute(
                """SELECT case_id,released_world_time FROM justice_custody
                    WHERE campaign_id='c' ORDER BY case_id"""
            )
        }
    assert custody["case"] is not None
    assert custody["second-case"] is None
    restriction = JusticeKernel(engine).actor_restrictions(
        "c", actor_kind="character", actor_id="hero"
    )
    assert restriction["in_custody"] is True
    assert restriction["case_id"] == "second-case"
