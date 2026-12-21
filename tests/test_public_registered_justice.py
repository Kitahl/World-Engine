"""Authenticated public-turn regression for the registered justice provider."""

from __future__ import annotations

from datetime import datetime
import importlib

from fastapi.testclient import TestClient

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema
from world_engine.player_justice import PlayerJusticeKernel
from tests.test_justice_kernel import POLICY


def _turn(engine: WorldEngine, parameters: dict, key: str, *, actor_id: str = "hero") -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": actor_id,
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [
            {
                "capability": "player.justice.interact",
                "parameters": parameters,
            }
        ],
    }


def _wait_turn(engine: WorldEngine, minutes: int, key: str) -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": "hero",
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [{"capability": "world.advance", "parameters": {"minutes": minutes}}],
    }


def _minutes_between(before: str, after: str) -> int:
    return int((datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() // 60)


def _trusted_dispatch(engine: WorldEngine, operation: str, key: str, **payload) -> dict:
    return engine.justice_dispatch(
        operation,
        "c",
        {
            "principal_kind": "system",
            "principal_id": "justice-fixture",
            "request_key": key,
            **payload,
        },
    )


def _seed_case(engine: WorldEngine, *, offender_id: str, case_id: str, crime_id: str) -> None:
    engine.world_systems_dispatch(
        "record_crime",
        "c",
        {
            "crime_id": crime_id,
            "offender_kind": "character",
            "offender_id": offender_id,
            "jurisdiction": "town",
            "offense": "theft",
            "severity": 1,
            "evidence": 1,
        },
    )
    _trusted_dispatch(engine, "open_case", f"open-{case_id}", case_id=case_id, source_crime_id=crime_id)


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "registered-justice-test-key")
    monkeypatch.delenv("WORLD_ENGINE_PBEM_ENABLED", raising=False)
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    engine = WorldEngine(tmp_path / "registered-justice.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Justice", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town", hp=8, max_hp=8)
    engine.upsert_character("c", "other", "Other", location="town", hp=8, max_hp=8)
    engine.upsert_faction("c", "watch", "Watch")
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    engine.politics_dispatch(
        "set_jurisdiction",
        "c",
        {
            "principal_kind": "system",
            "principal_id": "justice-fixture",
            "request_key": "jurisdiction",
            "location_id": "town",
            "authority_faction_id": "watch",
            "law_profile": {},
            "enforcement_capacity": 10,
        },
    )
    _trusted_dispatch(engine, "configure_jurisdiction_policy", "policy", location_id="town", policy=POLICY)
    # These are deliberately trusted setup operations: the public player action
    # may respond to a case but must never create, decide, or reassign one.
    _seed_case(engine, offender_id="hero", case_id="hero-case", crime_id="hero-crime")
    _seed_case(engine, offender_id="other", case_id="other-case", crime_id="other-crime")
    return api, engine


def test_registered_justice_public_contract_time_custody_replay_and_reopen(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer registered-justice-test-key"}

    with TestClient(api.app) as client:
        catalog = client.post(
            "/api/turn",
            headers=headers,
            json={
                "campaign_id": "c",
                "mode": "capabilities",
                "actor_kind": "character",
                "actor_id": "hero",
                "intents": [],
                "capability_ids": ["player.justice.interact"],
                "idempotency_key": "justice-catalog",
            },
        )
        assert catalog.status_code == 200, catalog.text
        manifest = next(row for row in catalog.json()["capabilities"] if row["capability_id"] == "player.justice.interact")
        assert manifest["input_schema"] == action_input_schema("player.justice.interact")
        assert manifest["metadata"]["combat_availability"] == "unavailable"
        assert catalog.json()["pbem"]["enforced"] is False

        before_status = engine.get_campaign("c")
        status = client.post("/api/turn", headers=headers, json=_turn(engine, {"action": "status"}, "justice-status"))
        assert status.status_code == 200, status.text
        status_body = status.json()
        assert status_body["status"] == "completed"
        status_result = status_body["steps"][0]["result"]
        assert status_result["action"] == "status"
        assert status_result["actor_id"] == "hero"
        assert [case["id"] for case in status_result["cases"]] == ["hero-case"]
        assert status_result["cases"][0]["operations"] == ["surrender", "negotiate", "attempt_conceal"]
        assert status_body["action_time"]["entries"][0]["applied_minutes"] == 0
        assert engine.get_campaign("c") == before_status

        options = client.post("/api/turn", headers=headers, json=_turn(engine, {"action": "options"}, "justice-options"))
        assert options.status_code == 200, options.text
        assert options.json()["steps"][0]["result"]["cases"] == status_result["cases"]

        # Missing, foreign, and no-longer-actionable IDs must all collapse at the
        # action boundary rather than disclose why the reference is unavailable.
        for case_id in ("missing-case", "other-case"):
            unavailable = client.post(
                "/api/turn", headers=headers,
                json=_turn(engine, {"action": "surrender", "case_id": case_id}, f"unavailable-{case_id}"),
            )
            assert unavailable.status_code == 200, unavailable.text
            assert unavailable.json()["steps"][0]["error"] == {
                "code": "ACTION_REFERENCE_NOT_AVAILABLE",
                "stage": "availability",
                "retryable": True,
                "recovery": {"action": "refresh_authorized_state_and_replan"},
            }

        forged_parameters = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "surrender", "case_id": "hero-case", "actor_id": "other"}, "forged-parameters"),
        )
        assert forged_parameters.status_code == 422, forged_parameters.text
        assert forged_parameters.json()["detail"]["code"] == "ACTION_SCHEMA_INVALID"
        assert forged_parameters.json()["detail"]["stage"] == "schema"

        before_surrender = engine.get_campaign("c")
        surrender_request = _turn(engine, {"action": "surrender", "case_id": "hero-case"}, "justice-surrender")
        surrendered = client.post("/api/turn", headers=headers, json=surrender_request)
        assert surrendered.status_code == 200, surrendered.text
        surrender_body = surrendered.json()
        assert surrender_body["status"] == "completed"
        assert surrender_body["steps"][0]["result"]["result"]["case"]["status"] == "surrendered"
        assert surrender_body["action_time"]["entries"][0]["planned_minutes"] == 5
        assert surrender_body["action_time"]["entries"][0]["applied_minutes"] == 5
        assert _minutes_between(before_surrender["world_time"], engine.get_campaign("c")["world_time"]) == 5

        replay_state = engine.get_campaign("c")
        surrender_replay = client.post("/api/turn", headers=headers, json=surrender_request)
        assert surrender_replay.status_code == 200, surrender_replay.text
        assert surrender_replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == replay_state

        # Public flow cannot adjudicate.  The fixture acts as the trusted court,
        # then the player publicly complies with the one-hour detention sentence.
        _trusted_dispatch(engine, "adjudicate", "court-detention", case_id="hero-case", disposition={"kind": "detention", "hours": 1})
        before_comply = engine.get_campaign("c")
        comply_request = _turn(engine, {"action": "comply", "case_id": "hero-case"}, "justice-comply")
        complied = client.post("/api/turn", headers=headers, json=comply_request)
        assert complied.status_code == 200, complied.text
        comply_body = complied.json()
        assert comply_body["status"] == "completed"
        assert comply_body["steps"][0]["result"]["result"]["case"]["status"] == "closed"
        assert comply_body["action_time"]["entries"][0]["planned_minutes"] == 5
        assert comply_body["action_time"]["entries"][0]["applied_minutes"] == 5
        assert _minutes_between(before_comply["world_time"], engine.get_campaign("c")["world_time"]) == 5

        # Detention has no economic side effect: the actor and authority ledger
        # must remain conserved while custody blocks unrelated public actions.
        with engine._db() as db:
            balances = db.execute(
                "SELECT owner_kind, owner_id, amount FROM owner_balances WHERE campaign_id='c' ORDER BY owner_kind, owner_id"
            ).fetchall()
        assert [tuple(row) for row in balances] == []
        blocked = client.post(
            "/api/turn", headers=headers,
            json={
                **_turn(engine, {"action": "status"}, "custody-blocked"),
                "intents": [{"capability": "player.interact", "parameters": {"action": "options"}}],
            },
        )
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["steps"][0]["error"]["code"] == "ACTION_CAPABILITY_UNAVAILABLE"
        assert blocked.json()["steps"][0]["error"]["stage"] == "authorization"

        # The explicit public wait is custody-compatible and must let the
        # one-hour detention expire without leaking a second action-time charge.
        before_wait = engine.get_campaign("c")
        waited = client.post("/api/turn", headers=headers, json=_wait_turn(engine, 55, "justice-wait-out-detention"))
        assert waited.status_code == 200, waited.text
        wait_body = waited.json()
        assert wait_body["status"] == "completed"
        assert wait_body["action_time"]["entries"][0]["planned_minutes"] == 55
        assert wait_body["action_time"]["entries"][0]["applied_minutes"] == 55
        assert _minutes_between(before_wait["world_time"], engine.get_campaign("c")["world_time"]) == 55
        assert PlayerJusticeKernel(engine).status("c", actor_id="hero")["custody"]["in_custody"] is False

        closed = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "surrender", "case_id": "hero-case"}, "closed-case"),
        )
        assert closed.status_code == 200, closed.text
        assert closed.json()["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"

        forged_actor = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "status"}, "forged-actor", actor_id="other"),
        )
        assert forged_actor.status_code == 200, forged_actor.text
        assert forged_actor.json()["steps"][0]["error"]["code"] == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"
        assert forged_actor.json()["steps"][0]["error"]["stage"] == "authorization"

        comply_replay = client.post("/api/turn", headers=headers, json=comply_request)
        assert comply_replay.status_code == 200, comply_replay.text
        assert comply_replay.json()["idempotent_replay"] is True

    reopened = WorldEngine(tmp_path / "registered-justice.sqlite3")
    reopened_status = PlayerJusticeKernel(reopened).status("c", actor_id="hero")
    assert reopened_status["custody"]["in_custody"] is False
    assert reopened_status["cases"][0]["id"] == "hero-case"
    assert reopened_status["cases"][0]["status"] == "closed"
    assert reopened_status["cases"][0]["operations"] == []
