"""Independent adversarial review of the confined public-affordance boundary."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scripts import headless_player_v511 as player
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel, PublicAffordanceError
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel
from world_engine.turn_router import TurnRouter


@pytest.fixture(scope="module")
def base_session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("v560-affordance-review-base")
    created = player.controller_new(
        path,
        seed="v560-affordance-independent-review",
        config=player.DEFAULT_CONFIG,
    )
    assert created["ok"] is True
    return path


@pytest.fixture()
def session(base_session: Path, tmp_path: Path) -> Path:
    destination = tmp_path / "session"
    destination.mkdir()
    for name in (player.DATABASE_NAME, player.SESSION_NAME):
        shutil.copy2(base_session / name, destination / name)
    return destination


def _metadata(path: Path) -> dict[str, Any]:
    return json.loads((path / player.SESSION_NAME).read_text(encoding="utf-8"))


def _engine(path: Path) -> WorldEngine:
    return WorldEngine(path / player.DATABASE_NAME)


def _local_affordance(path: Path) -> dict[str, Any]:
    observation = player.player_observe(path)["observation"]
    current = observation["player"]["location_id"]
    matches = [
        item
        for item in observation["agency"]["available_affordances"]
        if item["location_id"] == current
    ]
    assert len(matches) == 1
    return matches[0]


def _turn_state(engine: WorldEngine, campaign_id: str) -> tuple[int, str, int]:
    campaign = engine.get_campaign(campaign_id)
    with engine._db() as db:
        receipts = int(
            db.execute(
                "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()[0]
        )
    return int(campaign["revision"]), str(campaign["world_time"]), receipts


def _act(path: Path, affordance_id: str, *, key: str) -> dict[str, Any]:
    campaign = _engine(path).get_campaign(str(_metadata(path)["campaign_id"]))
    return player.player_act(
        path,
        text="Investigate the local concerns.",
        intents=[
            {
                "type": "affordance",
                "parameters": {"affordance_id": affordance_id},
            }
        ],
        expected_revision=int(campaign["revision"]),
        idempotency_key=key,
    )


@pytest.mark.parametrize(
    ("column", "payload"),
    [
        (
            "preconditions_json",
            [
                {
                    "read": {"source": "constant", "value": True},
                    "op": "truthy",
                }
            ],
        ),
        (
            "considerations_json",
            [
                {
                    "read": {"source": "constant", "value": True},
                    "weight": 1,
                    "label": "private authoring signal",
                }
            ],
        ),
    ],
)
def test_generated_public_profile_rejects_raw_operator_conditions(
    session: Path,
    column: str,
    payload: list[dict[str, Any]],
) -> None:
    """The public profile is an exact allowlist, including empty raw conditions."""

    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    before = _turn_state(engine, campaign_id)
    assert column in {"preconditions_json", "considerations_json"}
    with engine._write_db() as db:
        db.execute(
            f"UPDATE mechanism_operators SET {column}=? WHERE campaign_id=? AND id=?",
            (engine._dumps(payload), campaign_id, affordance["operator_id"]),
        )

    advertised = player.player_observe(session)["observation"]["agency"][
        "available_affordances"
    ]
    assert affordance["id"] not in {item["id"] for item in advertised}

    response = player.player_act(
        session,
        text="Attempt an operator outside the reviewed profile.",
        intents=[
            {
                "type": "affordance",
                "parameters": {"affordance_id": affordance["id"]},
            }
        ],
        expected_revision=before[0],
        idempotency_key=f"v560-review-{column}",
    )
    step = response["turn"]["steps"][0]
    assert response["turn"]["pbem"]["enforced"] is False
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "pbem" not in step
    assert _turn_state(_engine(session), campaign_id) == before


def test_system_fact_precondition_cannot_toggle_player_catalogue(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    TurnRouter(engine).assert_fact(
        campaign_id,
        {"type": "character", "id": actor_id},
        "gm_only_switch",
        "PRIVATE_SYSTEM_FACT_CANARY",
        fact_id="review-system-secret",
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE mechanism_operators SET preconditions_json=?
               WHERE campaign_id=? AND id=?""",
            (
                engine._dumps(
                    [
                        {
                            "read": {
                                "source": "fact",
                                "fact_id": "review-system-secret",
                                "authority": "system",
                            },
                            "op": "eq",
                            "value": "PRIVATE_SYSTEM_FACT_CANARY",
                        }
                    ]
                ),
                campaign_id,
                affordance["operator_id"],
            ),
        )

    observation = player.player_observe(session)["observation"]
    assert affordance["id"] not in {
        item["id"] for item in observation["agency"]["available_affordances"]
    }
    assert "PRIVATE_SYSTEM_FACT_CANARY" not in json.dumps(observation, sort_keys=True)


def test_generated_public_profile_rejects_actor_specific_candidate_permission(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    with engine._write_db() as db:
        db.execute(
            """UPDATE agency_affordances
               SET permission_json=?
               WHERE campaign_id=? AND id=?""",
            (
                engine._dumps(
                    {
                        "max_travel_hours": 24.0,
                        "requires_owned_by_actor": False,
                        "actor_keys": [f"character:{actor_id}"],
                    }
                ),
                campaign_id,
                affordance["id"],
            ),
        )

    advertised = player.player_observe(session)["observation"]["agency"][
        "available_affordances"
    ]
    assert affordance["id"] not in {item["id"] for item in advertised}


def test_generated_public_profile_rejects_changed_candidate_scoring_shape(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    campaign_id = str(_metadata(session)["campaign_id"])
    with engine._write_db() as db:
        db.execute(
            """UPDATE agency_affordances
               SET actor_kinds_json=?,base_utility=?,value_modifiers_json=?
               WHERE campaign_id=? AND id=?""",
            (
                engine._dumps(["character"]),
                99.0,
                engine._dumps({"curiosity": 99.0, "private_drive": 99.0}),
                campaign_id,
                affordance["id"],
            ),
        )

    advertised = player.player_observe(session)["observation"]["agency"][
        "available_affordances"
    ]
    assert affordance["id"] not in {item["id"] for item in advertised}


def test_generated_public_profile_rejects_private_belief_dependent_candidate(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    router = TurnRouter(engine)
    router.assert_fact(
        campaign_id,
        {"type": "character", "id": actor_id},
        "knows_private_route",
        "PRIVATE_BELIEF_CANARY",
        fact_id="review-private-fact",
    )
    router.set_belief(
        campaign_id,
        {"type": "character", "id": actor_id},
        "review-private-fact",
        belief_value="PRIVATE_BELIEF_CANARY",
        confidence=1.0,
    )
    with engine._write_db() as db:
        db.execute(
            """UPDATE agency_affordances SET belief_requirements_json=?
               WHERE campaign_id=? AND id=?""",
            (
                engine._dumps(
                    [
                        {
                            "fact_id": "review-private-fact",
                            "statuses": ["believes"],
                            "min_confidence": 1.0,
                            "value": "PRIVATE_BELIEF_CANARY",
                            "utility_weight": 0.0,
                        }
                    ]
                ),
                campaign_id,
                affordance["id"],
            ),
        )

    advertised = player.player_observe(session)["observation"]["agency"][
        "available_affordances"
    ]
    assert affordance["id"] not in {item["id"] for item in advertised}


def test_zero_hp_alive_status_is_neither_advertised_nor_executable(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    with engine._write_db() as db:
        db.execute(
            "UPDATE characters SET hp=0,status='alive' WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        )
    before = _turn_state(engine, campaign_id)

    advertised = player.player_observe(session)["observation"]["agency"][
        "available_affordances"
    ]
    assert affordance["id"] not in {item["id"] for item in advertised}
    response = _act(session, affordance["id"], key="v560-review-zero-hp")
    step = response["turn"]["steps"][0]
    assert response["turn"]["pbem"]["enforced"] is False
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "pbem" not in step
    assert _turn_state(_engine(session), campaign_id) == before


def test_stale_offered_id_at_wrong_location_is_closed_and_mutation_free(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    with engine._write_db() as db:
        other = db.execute(
            "SELECT id FROM locations WHERE campaign_id=? AND id<>? ORDER BY id LIMIT 1",
            (campaign_id, affordance["location_id"]),
        ).fetchone()
        assert other is not None
        db.execute(
            "UPDATE characters SET location=? WHERE campaign_id=? AND id=?",
            (other["id"], campaign_id, actor_id),
        )
    before = _turn_state(engine, campaign_id)

    response = _act(session, affordance["id"], key="v560-review-stale-location")
    step = response["turn"]["steps"][0]
    assert response["turn"]["pbem"]["enforced"] is False
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "pbem" not in step
    assert _turn_state(_engine(session), campaign_id) == before


def test_same_identifier_from_another_campaign_cannot_cross_scope(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    actor_id = str(_metadata(session)["character_id"])
    engine.ensure_campaign("other-campaign", "Other campaign")
    engine.upsert_location("other-campaign", "elsewhere", "Elsewhere")
    engine.upsert_character(
        "other-campaign",
        actor_id,
        "Other Campaign Character",
        location="elsewhere",
        hp=10,
        max_hp=10,
    )
    before = _turn_state(engine, "other-campaign")

    with pytest.raises(
        PublicAffordanceError, match="PUBLIC_AFFORDANCE_NOT_AVAILABLE"
    ):
        AgencyKernel(engine).public_affordance_quote(
            "other-campaign", "character", actor_id, affordance["id"]
        )
    assert _turn_state(engine, "other-campaign") == before


@pytest.mark.parametrize(
    ("column", "payload"),
    [
        (
            "emits_json",
            [
                {
                    "event_type": "private_canary_event",
                    "summary": "PRIVATE_CANARY_MUST_NOT_ESCAPE",
                    "payload": {"secret": "PRIVATE_CANARY_MUST_NOT_ESCAPE"},
                }
            ],
        ),
        (
            "effects_json",
            [
                {
                    "op": "world_state.set",
                    "key": "headless_investigated",
                    "value": True,
                    "reason": "procedural agency investigation",
                },
                {
                    "op": "world_state.set",
                    "key": "private_canary_effect",
                    "value": True,
                    "reason": "unreviewed extra effect",
                },
            ],
        ),
    ],
)
def test_unreviewed_event_or_effect_is_not_publicly_executable(
    session: Path, column: str, payload: list[dict[str, Any]]
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    campaign_id = str(_metadata(session)["campaign_id"])
    assert column in {"emits_json", "effects_json"}
    with engine._write_db() as db:
        db.execute(
            f"UPDATE mechanism_operators SET {column}=? WHERE campaign_id=? AND id=?",
            (engine._dumps(payload), campaign_id, affordance["operator_id"]),
        )
    before = _turn_state(engine, campaign_id)

    assert affordance["id"] not in {
        item["id"]
        for item in player.player_observe(session)["observation"]["agency"][
            "available_affordances"
        ]
    }
    response = _act(session, affordance["id"], key=f"v560-review-{column}")
    step = response["turn"]["steps"][0]
    assert response["turn"]["pbem"]["enforced"] is False
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert "pbem" not in step
    assert _turn_state(_engine(session), campaign_id) == before


def test_combat_denial_keeps_authored_two_hours_at_zero_not_one_round(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    location_id = str(affordance["location_id"])
    with engine._db() as db:
        npc = db.execute(
            "SELECT id FROM npcs WHERE campaign_id=? AND location=? ORDER BY id LIMIT 1",
            (campaign_id, location_id),
        ).fetchone()
    if npc is None:
        engine.upsert_npc(campaign_id, "review-opponent", "Opponent", location=location_id)
        npc_id = "review-opponent"
    else:
        npc_id = str(npc["id"])
    engine.start_combat(
        campaign_id,
        "review-combat",
        location_id,
        [
            {"kind": "character", "id": actor_id},
            {"kind": "npc", "id": npc_id},
        ],
    )
    before = _turn_state(engine, campaign_id)

    response = _act(session, affordance["id"], key="v560-review-combat")
    step = response["turn"]["steps"][0]
    assert response["turn"]["pbem"]["enforced"] is False
    assert step["status"] == "rejected_by_action_boundary"
    assert step["error"] == {
        "code": "ACTION_CAPABILITY_UNAVAILABLE",
        "stage": "availability",
        "retryable": True,
        "recovery": {"action": "refresh_authorized_state_and_replan"},
    }
    assert "pbem" not in step
    assert step["action_time"]["mode"] == "policy_denied"
    assert step["action_time"]["skip_reason"] == "rejected_by_action_boundary"
    assert step["action_time"]["planned_minutes"] == 0
    assert step["action_time"]["applied_minutes"] == 0
    assert _turn_state(_engine(session), campaign_id) == before


def test_active_lesson_blocks_affordance_before_effect_or_elapsed_time(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    location_id = str(affordance["location_id"])
    with engine._db() as db:
        educator = db.execute(
            "SELECT id FROM npcs WHERE campaign_id=? AND location=? ORDER BY id LIMIT 1",
            (campaign_id, location_id),
        ).fetchone()
    assert educator is not None
    educator_id = str(educator["id"])
    rules = RulesKernel(engine)
    rules.define_object(campaign_id, "review-lesson", "Review Lesson", "other")
    rules.grant_object(
        campaign_id,
        "npc",
        educator_id,
        "review-lesson",
        source="authored",
    )
    training = TrainingKernel(engine)
    training.save_offering(
        campaign_id,
        "review-offering",
        educator_id=educator_id,
        location_id=location_id,
        rule_object_id="review-lesson",
        required_minutes=60,
        session_minutes=60,
        price=1,
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
               VALUES(?,'character',?,'gold',10,?)
               ON CONFLICT(campaign_id,owner_kind,owner_id,currency_key)
               DO UPDATE SET amount=10,updated_at=excluded.updated_at""",
            (campaign_id, actor_id, engine._now()),
        )
    started = engine.institution_interact(
        campaign_id,
        "start_teaching",
        "character",
        actor_id,
        {
            "offering_id": "review-offering",
            "payment_mode": "paid",
            "_server_execution_key": "review-start-training",
        },
    )
    enrollment_id = str(started["enrollment"]["id"])
    before = _turn_state(engine, campaign_id)

    response = _act(session, affordance["id"], key="v560-review-training-overlap")
    step = response["turn"]["steps"][0]
    assert step["error"]["code"] == "ACTION_TIME_ACTOR_TRAINING_BUSY"
    assert step["action_time"]["applied_minutes"] == 0
    assert _turn_state(_engine(session), campaign_id) == before
    reopened = _engine(session)
    with reopened._db() as db:
        enrollment = TrainingKernel(reopened).get_db(db, campaign_id, enrollment_id)
    assert enrollment["completed_minutes"] == 0
    assert enrollment["status"] == "active"


def test_affordance_partial_time_failure_replays_closed_without_double_effect(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    actor_id = str(metadata["character_id"])
    before = _turn_state(engine, campaign_id)
    intents = [
        {
            "type": "affordance",
            "parameters": {"affordance_id": affordance["id"]},
        }
    ]

    with patch.object(engine, "advance_world", side_effect=RuntimeError("injected")):
        failed = engine.resolve_turn(
            campaign_id,
            actor_kind="character",
            actor_id=actor_id,
            intents=intents,
            expected_revision=before[0],
            idempotency_key="v560-review-partial-affordance",
            enforce_pbem=True,
        )
    assert failed["status"] == "partial_failed"
    assert failed["steps"][0]["error"]["code"] == "ACTION_TIME_COMMIT_FAILED"
    assert failed["steps"][0]["action_time"]["planned_minutes"] == 120
    after_failure = _turn_state(engine, campaign_id)
    assert after_failure[1] == before[1]
    assert after_failure[2] == before[2] + 1

    # The authored operator may change after an interrupted turn. Recovery is
    # ledger-owned: it must neither re-quote the new duration nor re-execute.
    with engine._write_db() as db:
        db.execute(
            "UPDATE mechanism_operators SET cost_hours=0.25 WHERE campaign_id=? AND id=?",
            (campaign_id, affordance["operator_id"]),
        )

    replay = engine.resolve_turn(
        campaign_id,
        actor_kind="character",
        actor_id=actor_id,
        intents=intents,
        expected_revision=before[0],
        idempotency_key="v560-review-partial-affordance",
        enforce_pbem=True,
    )
    assert replay["idempotent_replay"] is True
    assert replay["retry_blocked"] is True
    assert replay["steps"][0]["action_time"]["planned_minutes"] == 120
    assert _turn_state(engine, campaign_id) == after_failure


def test_affordance_is_explicit_while_interact_remains_dialogue() -> None:
    assert player._normalize_intent(
        {"type": "affordance", "parameters": {"affordance_id": "a"}}, 1
    )["capability"] == "agency.affordance.execute"
    with pytest.raises(player.PlayerError) as affordance_as_interact:
        player._normalize_intent(
            {"type": "interact", "parameters": {"affordance_id": "a"}}, 1
        )
    assert affordance_as_interact.value.code == "ACTION_SCHEMA_INVALID"
    assert affordance_as_interact.value.detail["field"] == "npc_id"
    assert player._normalize_intent(
        {"type": "interact", "parameters": {"npc_id": "n"}}, 1
    )["capability"] == "npc.dialogue.context"
    with pytest.raises(player.PlayerError) as blended_interact:
        player._normalize_intent(
            {
                "type": "interact",
                "parameters": {"affordance_id": "a", "npc_id": "n"},
            },
            1,
        )
    assert blended_interact.value.code == "ACTION_SCHEMA_INVALID"
    assert blended_interact.value.detail["field"] == "affordance_id"


def test_npc_public_projection_retains_legacy_identity_only_shape(
    session: Path,
) -> None:
    affordance = _local_affordance(session)
    engine = _engine(session)
    metadata = _metadata(session)
    campaign_id = str(metadata["campaign_id"])
    with engine._db() as db:
        npc = db.execute(
            "SELECT id FROM npcs WHERE campaign_id=? AND location=? ORDER BY id LIMIT 1",
            (campaign_id, affordance["location_id"]),
        ).fetchone()
    assert npc is not None

    snapshot = AgencyKernel(engine).public_snapshot(
        campaign_id, "npc", str(npc["id"])
    )
    assert snapshot["available_affordances"]
    assert all(
        set(item) == {"id", "operator_id", "location_id"}
        for item in snapshot["available_affordances"]
    )
