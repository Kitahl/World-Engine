from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.agency import MAX_AFFORDANCES, AgencyKernel
from world_engine.mechanisms import MechanismKernel


@pytest.fixture
def agency() -> tuple[WorldEngine, AgencyKernel]:
    temporary = tempfile.TemporaryDirectory()
    engine = WorldEngine(Path(temporary.name) / "world.db")
    engine.ensure_campaign("c", "Provider isolation")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_npc("c", "npc", "NPC", location="square")
    mechanism = MechanismKernel(engine)
    for operator_id in ("stored.op", "dynamic.op"):
        mechanism.save_operator(
            "c",
            {
                "id": operator_id,
                "bindings": {"actor": {"kinds": ["npc"]}},
            },
        )
    kernel = AgencyKernel(engine)
    kernel.save_affordance(
        "c",
        "stored-good",
        "stored.op",
        source_kind="location",
        source_id="square",
    )
    try:
        yield engine, kernel
    finally:
        temporary.cleanup()


def _candidate(candidate_id: str) -> dict[str, object]:
    return {
        "id": candidate_id,
        "operator_id": "dynamic.op",
        "source_kind": "location",
        "source_id": "square",
        "visibility": "public",
        "actor_kinds": ["npc"],
    }


def test_optional_provider_failure_keeps_other_providers_and_redacts_diagnostic(
    agency: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = agency

    def raises(*_args):
        raise RuntimeError("PRIVATE_PROVIDER_SECRET")

    kernel.register_affordance_provider("bad", raises)
    kernel.register_affordance_provider("good", lambda *_args: [_candidate("dynamic-good")])
    failures: list[dict[str, str]] = []
    with engine._db() as db:
        candidates = kernel._discover_affordances_db(
            db, "c", "npc", "npc", provider_failures=failures
        )

    assert [item["id"] for item in candidates] == ["dynamic-good", "stored-good"]
    assert failures == [
        {"provider": "bad", "code": "provider_failed", "error_type": "RuntimeError"}
    ]
    assert "PRIVATE_PROVIDER_SECRET" not in repr(failures)


def test_scheduler_emits_one_private_redacted_diagnostic_and_continues(
    agency: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = agency
    MechanismKernel(engine).save_operator(
        "c",
        {
            "id": "stored.op",
            "bindings": {"actor": {"kinds": ["npc"]}},
            "planning_effects": {"done": True},
        },
    )
    kernel.save_goal("c", "goal", "npc", "npc", {"done": True})

    def raises(*_args):
        raise RuntimeError("PRIVATE_PROVIDER_SECRET")

    kernel.register_affordance_provider("bad", raises)
    emitted: list[tuple[tuple, dict]] = []
    boundary = datetime.fromisoformat(engine.get_campaign("c")["world_time"]) + timedelta(days=1)
    with engine._write_db() as db:
        tally = kernel.step_db(
            db,
            "c",
            engine.get_campaign("c")["revision"],
            boundary,
            lambda *args, **kwargs: emitted.append((args, kwargs)),
        )

    diagnostics = [item for item in emitted if item[0][0] == "agency_provider_failed"]
    assert tally["provider_failures"] == 1
    assert tally["plans_created"] == 1
    assert tally["plan_steps"] == 1
    assert len(diagnostics) == 1
    args, kwargs = diagnostics[0]
    assert args[2]["error_type"] == "RuntimeError"
    assert kwargs["sensitivity"] == "PRIVATE"
    assert kwargs["scope_type"] == "ENTITY"
    assert "PRIVATE_PROVIDER_SECRET" not in repr(diagnostics)


@pytest.mark.parametrize(
    "provider",
    [
        lambda *_args: ["not-an-object"],
        lambda *_args: [_candidate("duplicate"), _candidate("duplicate")],
        lambda *_args: [_candidate("stored-good")],
        lambda *_args: (_candidate(f"candidate-{index}") for index in range(MAX_AFFORDANCES + 1)),
    ],
    ids=["non-object", "duplicate", "stored-collision", "over-cap"],
)
def test_malformed_optional_provider_contributes_no_partial_candidates(
    agency: tuple[WorldEngine, AgencyKernel], provider
) -> None:
    engine, kernel = agency
    kernel.register_affordance_provider("bad", provider)
    failures: list[dict[str, str]] = []
    with engine._db() as db:
        candidates = kernel._discover_affordances_db(
            db, "c", "npc", "npc", provider_failures=failures
        )

    assert [item["id"] for item in candidates] == ["stored-good"]
    assert len(failures) == 1


def test_corrupt_stored_provider_remains_a_hard_error(
    agency: tuple[WorldEngine, AgencyKernel],
) -> None:
    engine, kernel = agency
    with engine._write_db() as db:
        db.execute(
            "UPDATE agency_affordances SET actor_kinds_json='not-json' "
            "WHERE campaign_id='c' AND id='stored-good'"
        )

    with pytest.raises(ValueError, match="stored agency JSON is invalid"):
        kernel.discover_affordances("c", "npc", "npc")
