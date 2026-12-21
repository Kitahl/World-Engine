"""Actor-safe institution results on the confined headless player surface."""

from __future__ import annotations

# ruff: noqa: I001 - world_engine must import before pytest in this repository.

import json
from datetime import datetime
from pathlib import Path

from world_engine import WorldEngine
from world_engine.institutions import InstitutionKernel
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel

import pytest

from scripts import headless_player_v511 as player


def _author_public_offer(session: Path, created: dict[str, object]) -> str:
    campaign_id = str(created["session"]["campaign_id"])
    location_id = str(created["observation"]["location"]["id"])
    engine = WorldEngine(session / player.DATABASE_NAME)
    kernel = InstitutionKernel(engine)
    template = {
        "template_id": "headless_public_need",
        "visibility": "public",
        "bindings": {"patron": {"kind": "npc"}},
        "quest": {
            "id": "headless_public_need",
            "title": "Help the settlement",
            "status": "inactive",
            "owner_id": "$patron.id",
            "region": location_id,
            "objectives": ["Resolve the public need"],
        },
        "nodes": [
            {
                "id": "done",
                "status": "active",
                "success": {
                    "event": {
                        "event_type": "headless_public_need_done",
                        "sensitivity": "PUBLIC",
                        "scope_type": "WORLD",
                    }
                },
                "state": {"terminal": True},
            }
        ],
        "edges": [],
    }
    with engine._write_db() as db:
        patron = db.execute(
            "SELECT id FROM npcs WHERE campaign_id=? AND location=? ORDER BY id LIMIT 1",
            (campaign_id, location_id),
        ).fetchone()
        assert patron is not None
        patron_id = str(patron["id"])
        db.execute(
            """INSERT INTO owner_balances(
                   campaign_id,owner_kind,owner_id,currency_key,amount,updated_at
               ) VALUES(?,'npc',?,'gp',100,?)
               ON CONFLICT(campaign_id,owner_kind,owner_id,currency_key)
               DO UPDATE SET amount=100,updated_at=excluded.updated_at""",
            (campaign_id, patron_id, engine._now()),
        )
        kernel.register_mission_template_db(
            db,
            campaign_id,
            "headless_public_need",
            template,
            condition_event_type="headless_public_need",
        )
        revision = engine._next_revision(db, campaign_id)
        source_event_id = engine._insert_event(
            db,
            campaign_id,
            revision,
            "headless_public_need",
            "The settlement needs help",
            region=location_id,
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )
        kernel.propose_mission_db(
            db,
            campaign_id,
            "headless_offer_one",
            template_id="headless_public_need",
            source_event_id=source_event_id,
            patron_kind="npc",
            patron_id=patron_id,
            currency_key="gp",
            amount=25,
            bindings={"patron": f"npc:{patron_id}"},
            revision=revision,
            when=datetime.fromisoformat(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()[0]
            ),
        )
    return "headless_offer_one"


def _author_public_training(session: Path, created: dict[str, object]) -> str:
    campaign_id = str(created["session"]["campaign_id"])
    location_id = str(created["observation"]["location"]["id"])
    engine = WorldEngine(session / player.DATABASE_NAME)
    with engine._db() as db:
        educator = db.execute(
            "SELECT id FROM npcs WHERE campaign_id=? AND location=? ORDER BY id LIMIT 1",
            (campaign_id, location_id),
        ).fetchone()
    assert educator is not None
    educator_id = str(educator["id"])
    rules = RulesKernel(engine)
    rules.define_object(
        campaign_id,
        "headless_public_craft",
        "Headless public craft",
        "other",
    )
    rules.grant_object(
        campaign_id,
        "npc",
        educator_id,
        "headless_public_craft",
    )
    TrainingKernel(engine).save_offering(
        campaign_id,
        "headless_public_course",
        educator_id=educator_id,
        location_id=location_id,
        rule_object_id="headless_public_craft",
        required_minutes=120,
        session_minutes=60,
        currency_key="gp",
        price=10,
        waiver_policy_id="headless_waiver",
        waiver_source_id="PRIVATE_WAIVER_SOURCE_CANARY",
        waiver_reason="PRIVATE_WAIVER_REASON_CANARY",
        metadata={"private": "PRIVATE_TRAINING_METADATA_CANARY"},
    )
    return "headless_public_course"


def _act(
    session: Path,
    observed: dict[str, object],
    *,
    catalog_hash: str,
    text: str,
    key: str,
    parameters: dict[str, object],
) -> dict[str, object]:
    return player.player_act(
        session,
        text=text,
        intents=[
            {
                "intent_id": "institution_action",
                "type": "institutions",
                "parameters": parameters,
            }
        ],
        expected_revision=int(observed["observation"]["campaign"]["revision"]),
        expected_catalog_hash=catalog_hash,
        idempotency_key=key,
    )


def test_mission_offer_projection_is_explicit_bounded_and_allowlisted() -> None:
    assert player._safe_mission_offers_result(
        {"action": "mission_offers", "missions": []}
    ) == {"action": "mission_offers", "missions": []}

    projected = player._safe_mission_offers_result(
        {
            "action": "mission_offers",
            "missions": [
                {
                    "proposal_id": "offer_one",
                    "quest_id": "quest_one",
                    "title": "Help the town",
                    "region": "town",
                    "objectives": ["Resolve the public need"],
                    "currency_key": "gp",
                    "amount": 25.0,
                    "status": "offered",
                    "commitment_id": "PRIVATE_COMMITMENT_CANARY",
                    "source_identity": "PRIVATE_SOURCE_CANARY",
                    "metadata": {"private": "PRIVATE_METADATA_CANARY"},
                },
                {"proposal_id": "not/a/player/id", "quest_id": "quest_two"},
            ],
            "foreign_result": "PRIVATE_FOREIGN_CANARY",
        }
    )
    assert projected == {
        "action": "mission_offers",
        "missions": [
            {
                "proposal_id": "offer_one",
                "quest_id": "quest_one",
                "title": "Help the town",
                "region": "town",
                "objectives": ["Resolve the public need"],
                "currency_key": "gp",
                "amount": 25.0,
                "status": "offered",
            }
        ],
        "truncated": True,
    }
    assert "PRIVATE_" not in json.dumps(projected, sort_keys=True)
    assert player._safe_mission_offers_result(
        {"action": "accept_mission", "missions": []}
    ) is None


def test_oversized_mission_projection_stays_inside_cli_emission_envelope(
    capsys: pytest.CaptureFixture[str],
) -> None:
    raw_missions = [
        {
            "proposal_id": f"offer_{index:02d}",
            "quest_id": f"quest_{index:02d}",
            "title": "T" * 2_000,
            "region": "R" * 500,
            "objectives": ["O" * 1_000 for _ in range(30)],
            "currency_key": "gp",
            "amount": 10**10_000,
            "status": "offered",
        }
        for index in range(50)
    ]
    projected_turn = player._project_turn(
        {
            "steps": [
                {
                    "intent_id": f"mission_{index:02d}",
                    "capability_id": "institutions.interact",
                    "status": "completed",
                    "result": {"action": "mission_offers", "missions": raw_missions},
                }
                for index in range(player.MAX_INTENTS)
            ]
        }
    )
    institution_results = [
        step["institution_result"] for step in projected_turn["steps"]
    ]
    assert len(institution_results) == player.MAX_INTENTS
    assert sum(len(player._canonical(item)) for item in institution_results) <= 8_000
    assert all(item["truncated"] is True for item in institution_results)
    assert institution_results[0]["missions"][0]["proposal_id"] == "offer_00"
    assert institution_results[0]["missions"][0]["quest_id"] == "quest_00"
    assert "amount" not in institution_results[0]["missions"][0]
    assert all(item["action"] == "mission_offers" for item in institution_results)

    envelope = {
        "ok": True,
        "command": "act",
        "observation": {"public_context": "x" * 50_000},
        "turn": projected_turn,
    }
    assert player._emit(envelope) is True
    emitted = capsys.readouterr().out.strip()
    assert len(emitted) <= player.OUTPUT_CHAR_LIMIT
    assert json.loads(emitted) == envelope


def test_headless_offer_accept_replay_and_actor_binding(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = tmp_path / "institution-session"
    created = player.controller_new(
        session,
        seed="headless-institution-results",
        config=dict(player.DEFAULT_CONFIG),
    )
    proposal_id = _author_public_offer(session, created)
    observed = player.player_observe(session)
    catalog_hash = str(observed["allowed_intents"]["catalog_hash"])

    offered = _act(
        session,
        observed,
        catalog_hash=catalog_hash,
        text="What public work is available here?",
        key="headless-mission-offers",
        parameters={"action": "mission_offers"},
    )
    assert offered["turn"]["public_boundary_enforced"] is True
    assert offered["turn"]["action_boundary"] == {
        "version": player.ACTION_CONTRACT_VERSION,
        "enforced": True,
    }
    assert offered["turn"]["pbem"]["enforced"] is False
    assert offered["turn"]["pbem_policy_current"]["enabled"] is False
    institution_result = offered["turn"]["steps"][0]["institution_result"]
    assert institution_result["action"] == "mission_offers"
    assert institution_result["missions"] == [
        {
            "proposal_id": proposal_id,
            "quest_id": institution_result["missions"][0]["quest_id"],
            "title": "Help the settlement",
            "region": str(created["observation"]["location"]["id"]),
            "objectives": ["Resolve the public need"],
            "currency_key": "gp",
            "amount": 25.0,
            "status": "offered",
        }
    ]
    encoded_offer = json.dumps(institution_result, sort_keys=True)
    assert "commitment" not in encoded_offer
    assert "source_identity" not in encoded_offer
    assert "metadata" not in encoded_offer
    assert player._emit(offered) is True
    assert json.loads(capsys.readouterr().out) == offered

    with pytest.raises(player.PlayerError) as exc_info:
        _act(
            session,
            offered,
            catalog_hash=catalog_hash,
            text="Let another actor take this mission.",
            key="headless-mission-forged-actor",
            parameters={
                "action": "accept_mission",
                "mission_id": proposal_id,
                "actor_id": "some_other_actor",
            },
        )
    assert exc_info.value.code == "ACTION_SCHEMA_INVALID"
    unchanged = player.player_observe(session)
    assert unchanged["observation"]["campaign"]["revision"] == offered["observation"]["campaign"]["revision"]

    accept_revision = int(offered["observation"]["campaign"]["revision"])
    accept_text = "I accept this public mission."
    accept_intent = [
        {
            "intent_id": "institution_action",
            "type": "institutions",
            "parameters": {"action": "accept_mission", "mission_id": proposal_id},
        }
    ]
    accepted = player.player_act(
        session,
        text=accept_text,
        intents=accept_intent,
        expected_revision=accept_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-mission-accept",
    )
    assert accepted["turn"]["steps"][0]["status"] == "completed"
    accepted_revision = int(accepted["observation"]["campaign"]["revision"])

    replay = player.player_act(
        session,
        text=accept_text,
        intents=accept_intent,
        expected_revision=accept_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-mission-accept",
    )
    assert replay["turn"]["idempotent_replay"] is True
    assert replay["turn"]["turn_record_status"] == "completed"
    replay_core = {
        key: value
        for key, value in replay["turn"].items()
        if key not in {"idempotent_replay", "turn_record_status"}
    }
    accepted_core = {
        key: value
        for key, value in accepted["turn"].items()
        if key not in {"idempotent_replay", "turn_record_status"}
    }
    assert replay_core == accepted_core
    assert replay["observation"]["campaign"]["revision"] == accepted_revision

    after_accept = player.player_observe(session)
    final_offers = _act(
        session,
        after_accept,
        catalog_hash=catalog_hash,
        text="Show the remaining public missions.",
        key="headless-mission-offers-after-accept",
        parameters={"action": "mission_offers"},
    )
    assert final_offers["turn"]["steps"][0]["institution_result"] == {
        "action": "mission_offers",
        "missions": [],
    }


def test_headless_training_discovery_start_get_cancel_and_replay(
    tmp_path: Path,
) -> None:
    session = tmp_path / "training-session"
    created = player.controller_new(
        session,
        seed="headless-training-results",
        config=dict(player.DEFAULT_CONFIG),
    )
    offering_id = _author_public_training(session, created)
    observed = player.player_observe(session)
    catalog_hash = str(observed["allowed_intents"]["catalog_hash"])

    offerings_turn = _act(
        session,
        observed,
        catalog_hash=catalog_hash,
        text="What instruction is available here?",
        key="headless-training-offerings",
        parameters={"action": "training_offerings"},
    )
    offerings = offerings_turn["turn"]["steps"][0]["institution_result"]
    assert offerings == {
        "action": "training_offerings",
        "offerings": [
            {
                "id": offering_id,
                "educator": offerings["offerings"][0]["educator"],
                "provider_faction_id": None,
                "location_id": str(created["observation"]["location"]["id"]),
                "rule_object_id": "headless_public_craft",
                "required_minutes": 120,
                "session_minutes": 60,
                "currency_key": "gp",
                "price": 10.0,
                "waiver_available": True,
                "active": True,
            }
        ],
    }
    assert "PRIVATE_" not in json.dumps(offerings, sort_keys=True)

    start_revision = int(offerings_turn["observation"]["campaign"]["revision"])
    start_text = "I will pay for this course."
    start_intents = [
        {
            "intent_id": "institution_action",
            "type": "institutions",
            "parameters": {
                "action": "start_teaching",
                "offering_id": offering_id,
                "payment_mode": "paid",
            },
        }
    ]
    started = player.player_act(
        session,
        text=start_text,
        intents=start_intents,
        expected_revision=start_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-training-start",
    )
    started_result = started["turn"]["steps"][0]["institution_result"]
    enrollment = started_result["enrollment"]
    enrollment_id = str(enrollment["id"])
    assert started_result["action"] == "start_teaching"
    assert enrollment["offering_id"] == offering_id
    assert enrollment["student"] == {
        "kind": "character",
        "id": str(created["session"]["character_id"]),
    }
    assert enrollment["status"] == "active"
    assert "commitment" not in json.dumps(started_result, sort_keys=True)
    assert "PRIVATE_" not in json.dumps(started_result, sort_keys=True)

    started_replay = player.player_act(
        session,
        text=start_text,
        intents=start_intents,
        expected_revision=start_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-training-start",
    )
    assert started_replay["turn"]["idempotent_replay"] is True
    assert started_replay["turn"]["steps"] == started["turn"]["steps"]
    assert started_replay["observation"]["campaign"]["revision"] == started["observation"]["campaign"]["revision"]

    after_start = player.player_observe(session)
    teaching_turn = _act(
        session,
        after_start,
        catalog_hash=catalog_hash,
        text="Show my course progress.",
        key="headless-training-get",
        parameters={"action": "get_teaching", "enrollment_id": enrollment_id},
    )
    teaching = teaching_turn["turn"]["steps"][0]["institution_result"]
    assert teaching["action"] == "get_teaching"
    assert teaching["enrollment"]["id"] == enrollment_id
    assert teaching["enrollment"]["status"] == "active"
    assert teaching["enrollment"]["completed_minutes"] == 0

    cancel_revision = int(teaching_turn["observation"]["campaign"]["revision"])
    cancel_text = "Cancel my course."
    cancel_intents = [
        {
            "intent_id": "institution_action",
            "type": "institutions",
            "parameters": {
                "action": "cancel_teaching",
                "enrollment_id": enrollment_id,
            },
        }
    ]
    cancelled = player.player_act(
        session,
        text=cancel_text,
        intents=cancel_intents,
        expected_revision=cancel_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-training-cancel",
    )
    cancelled_result = cancelled["turn"]["steps"][0]["institution_result"]
    assert cancelled_result["action"] == "cancel_teaching"
    assert cancelled_result["enrollment"]["id"] == enrollment_id
    assert cancelled_result["enrollment"]["status"] == "cancelled"

    cancelled_replay = player.player_act(
        session,
        text=cancel_text,
        intents=cancel_intents,
        expected_revision=cancel_revision,
        expected_catalog_hash=catalog_hash,
        idempotency_key="headless-training-cancel",
    )
    assert cancelled_replay["turn"]["idempotent_replay"] is True
    assert cancelled_replay["turn"]["steps"] == cancelled["turn"]["steps"]
    assert cancelled_replay["observation"]["campaign"]["revision"] == cancelled["observation"]["campaign"]["revision"]


def test_headless_disabled_pbem_requires_public_boundary_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = tmp_path / "disabled-pbem-boundary-session"
    player.controller_new(session, seed="headless-disabled-pbem", config=dict(player.DEFAULT_CONFIG))
    observed = player.player_observe(session)
    catalog_hash = str(observed["allowed_intents"]["catalog_hash"])
    valid = player.player_act(
        session,
        text="I wait a moment.",
        intents=[{"type": "advance_time", "parameters": {"minutes": 1}}],
        expected_revision=int(observed["observation"]["campaign"]["revision"]),
        expected_catalog_hash=catalog_hash,
        idempotency_key="disabled-pbem-valid-boundary",
    )
    assert valid["turn"]["pbem"]["enforced"] is False
    assert valid["turn"]["public_boundary_enforced"] is True

    current = player.player_observe(session)
    original_resolve_turn = player.WorldEngine.resolve_turn

    def missing_boundary(self, *args, **kwargs):
        result = original_resolve_turn(self, *args, **kwargs)
        if kwargs.get("mode") == "execute":
            result = dict(result)
            result.pop("public_boundary_enforced", None)
        return result

    monkeypatch.setattr(player.WorldEngine, "resolve_turn", missing_boundary)
    with pytest.raises(player.PlayerError) as exc_info:
        player.player_act(
            session,
            text="I wait again.",
            intents=[{"type": "advance_time", "parameters": {"minutes": 1}}],
            expected_revision=int(current["observation"]["campaign"]["revision"]),
            expected_catalog_hash=str(current["allowed_intents"]["catalog_hash"]),
            idempotency_key="disabled-pbem-missing-boundary",
        )
    assert exc_info.value.code == "PUBLIC_ACTION_BOUNDARY_NOT_ENFORCED"


def test_headless_public_boundary_validator_rejects_missing_false_and_malformed() -> None:
    metadata = {"campaign_id": "c", "character_id": "hero"}
    valid = {
        "protocol_version": "WETP-1.0",
        "campaign_id": "c",
        "mode": "execute",
        "actor_key": "character:hero",
        "authoritative": True,
        "public_boundary_enforced": True,
        "action_boundary": {
            "version": player.ACTION_CONTRACT_VERSION,
            "enforced": True,
        },
        "pbem": {"version": "2.2", "enforced": False},
        "pbem_policy_current": {"version": "2.2", "enabled": False},
    }
    missing = dict(valid)
    missing.pop("public_boundary_enforced")
    invalid_results = [
        missing,
        {**valid, "public_boundary_enforced": False},
        {
            **valid,
            "action_boundary": {
                "version": player.ACTION_CONTRACT_VERSION,
                "enforced": "true",
            },
        },
        {**valid, "pbem_policy_current": {"version": "", "enabled": False}},
    ]
    for result in invalid_results:
        with pytest.raises(player.PlayerError) as exc_info:
            player._require_validated_public_turn(result, metadata)
        assert exc_info.value.code == "PUBLIC_ACTION_BOUNDARY_NOT_ENFORCED"
