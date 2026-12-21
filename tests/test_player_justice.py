"""Controlled-character admission tests over the authoritative justice kernel."""
from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.justice import JusticeKernel
from world_engine.player_justice import PlayerJusticeError, PlayerJusticeKernel
from tests.test_justice_kernel import _dispatch, _world


def _raises(callback) -> None:
    try:
        callback()
    except PlayerJusticeError:
        return
    raise AssertionError("expected PlayerJusticeError")


def _public(engine: WorldEngine, action: str, *, case_id: str | None = None, key: str | None = None, **extra):
    payload = {"action": action, **extra}
    if case_id is not None:
        payload["case_id"] = case_id
    if key is not None:
        payload["_server_execution_key"] = key
    return PlayerJusticeKernel(engine).dispatch("c", actor_kind="character", actor_id="hero", payload=payload)


def test_options_are_actor_bound_and_foreign_cases_collapse_to_unavailable(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    engine.upsert_character("c", "other", "Other", location="town")
    engine.world_systems_dispatch("record_crime", "c", {"crime_id": "other-crime", "offender_kind": "character", "offender_id": "other", "jurisdiction": "town", "offense": "other_theft", "severity": 1, "evidence": 1})
    _dispatch(engine, "open_case", "other-open", case_id="other-case", source_crime_id="other-crime")
    options = _public(engine, "options")
    assert [case["id"] for case in options["cases"]] == ["case"]
    unavailable = _public(engine, "surrender", case_id="other-case", key="foreign")
    assert unavailable["case"] == {"available": False, "reason_code": "justice_case_unavailable"}


def test_public_actions_replay_and_reject_forged_actor_or_outcome_fields(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    first = _public(engine, "surrender", case_id="case", key="surrender")
    assert first["result"]["case"]["status"] == "surrendered"
    replay = _public(engine, "surrender", case_id="case", key="surrender")
    assert replay["idempotent_replay"] is True
    _raises(lambda: _public(engine, "surrender", case_id="case", key="forged-actor", actor_id="other"))
    _raises(lambda: _public(engine, "negotiate", case_id="case", key="forged-disposition", restitution_amount=0))
    _raises(lambda: _public(engine, "adjudicate", case_id="case", key="forged-trial"))


def test_negotiate_uses_server_offer_and_does_not_reflect_roll_details(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    quote = PlayerJusticeKernel(engine).quote_duration("c", "hero", {"action": "negotiate", "case_id": "case"})
    assert quote == {"action": "negotiate", "available": True, "duration_minutes": 10}
    result = _public(engine, "negotiate", case_id="case", key="negotiate")
    assert result["result"]["completed"] is True
    assert set(result["result"]) == {"case", "completed"}
    with engine._db() as db:
        state = engine._loads(db.execute("SELECT state_json FROM justice_cases WHERE campaign_id='c' AND id='case'").fetchone()[0])
    assert state["negotiation"]["restitution_amount"] == 7.0


def test_public_comply_preserves_internal_sentence_and_custody_guard(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    _dispatch(engine, "adjudicate", "trial", case_id="case", disposition={"kind": "imprisonment", "days": 2})
    applied = _public(engine, "comply", case_id="case", key="comply")
    assert applied["result"]["case"]["status"] == "closed"
    with engine._db() as db:
        guard = JusticeKernel(engine).custody_authorization_db(db, "c", actor_kind="character", actor_id="hero", capability="player.interact")
        justice_guard = JusticeKernel(engine).custody_authorization_db(db, "c", actor_kind="character", actor_id="hero", capability="player.justice.attempt_escape")
        wait_guard = JusticeKernel(engine).custody_authorization_db(db, "c", actor_kind="character", actor_id="hero", capability="world.advance")
    assert guard["allowed"] is False
    assert justice_guard["allowed"] is True
    assert wait_guard["allowed"] is True
    reopened = WorldEngine(engine.db_path)
    assert PlayerJusticeKernel(reopened).status("c", actor_id="hero")["custody"]["in_custody"] is True
