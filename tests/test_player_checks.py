from __future__ import annotations

# ruff: noqa: I001 - world_engine must import before pytest/sqlite in this repository.

from pathlib import Path

from world_engine import WorldEngine

import pytest

from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.pbem import PBEMPolicy
from world_engine.player_checks import prepare_player_check


@pytest.fixture
def engine(tmp_path: Path) -> WorldEngine:
    value = WorldEngine(tmp_path / "player-checks.sqlite3")
    value.ensure_campaign("c", "Checks")
    value.set_simulation_seed("c", 700)
    value.upsert_character(
        "c",
        "hero",
        "Hero",
        location="a",
        hp=10,
        max_hp=10,
        ac=10,
        abilities={"str": 3},
        proficiency_bonus=2,
    )
    value.rules_dispatch(
        "set_actor_profile",
        "c",
        {
            "actor_kind": "character",
            "actor_id": "hero",
            "skill_proficiencies": ["athletics"],
            "metadata": {"expertise": ["athletics"]},
        },
    )
    return value


def _state(engine: WorldEngine) -> tuple[object, ...]:
    with engine._db() as db:
        campaign = db.execute(
            "SELECT revision FROM campaigns WHERE id='c'"
        ).fetchone()
        simulation = db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'"
        ).fetchone()
        events = db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c'"
        ).fetchone()
    return campaign[0], simulation[0], events[0]


def test_preparation_derives_skill_modifier_from_rules_profile_without_writes(
    engine: WorldEngine,
) -> None:
    parameters = validate_action("rules.check", {"skill": "athletics", "dc": 17})
    before = _state(engine)

    prepared = prepare_player_check(engine, "c", "hero", parameters)

    assert prepared.allowed
    assert prepared.code == "PBEM_ACTOR_CHECK_AUTHORIZED"
    assert prepared.effective_parameters == {"modifier": 7, "dc": 17, "mode": "normal"}
    assert prepared.audit == {
        "basis": "authoritative_actor_state",
        "ability": "str",
        "skill": "athletics",
        "ability_modifier": 3,
        "proficiency_bonus": 2,
        "proficient": True,
        "expertise": True,
        "computed_modifier": 7,
        "dc": 17,
    }
    assert _state(engine) == before


def test_fpc_preparation_uses_fixed_server_dc_and_pbem_delegates(
    engine: WorldEngine,
) -> None:
    parameters = validate_action(
        "rules.check", {"pbem_fpc": {"severity": "severe", "skill": "athletics"}}
    )

    prepared = prepare_player_check(engine, "c", "hero", parameters)
    decision = PBEMPolicy(engine).evaluate(
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id="rules.check",
        parameters=parameters,
    )

    assert prepared.effective_parameters == {"modifier": 7, "dc": 22, "mode": "normal"}
    assert prepared.audit["outcome_scope"] == "constrained_only"
    assert decision.allowed
    assert decision.code == prepared.code == "PBEM_FPC_CHECK_AUTHORIZED"
    assert decision.effective_parameters == prepared.effective_parameters
    assert decision.audit == prepared.audit


def test_schema_rejects_caller_modifier_before_pbem_or_adapter(engine: WorldEngine) -> None:
    parameters = {"modifier": 999, "dc": 1}
    with pytest.raises(ActionContractError) as rejected:
        validate_action("rules.check", parameters)
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.stage == "schema"

    decision = PBEMPolicy(engine).evaluate(
        "c",
        actor_kind="character",
        actor_id="hero",
        capability_id="rules.check",
        parameters=parameters,
    )
    assert not decision.allowed
    assert decision.code == "ACTION_SCHEMA_INVALID"
    assert decision.effective_parameters == parameters
