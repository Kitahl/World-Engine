"""Public consent, payment, persistence, and following boundaries for companions."""
from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.player_companions import PlayerCompanionKernel


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Companions", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_location("c", "road", "Road")
    engine.upsert_location("c", "remote", "Remote")
    engine.save_location_link("c", "square", "road", travel_hours=0)
    engine.save_location_link("c", "road", "square", travel_hours=0)
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="square")
    engine.upsert_character("c", "other", "Other", hp=10, max_hp=10, location="square")
    engine.upsert_npc(
        "c", "guide", "Guide", hp=10, max_hp=10, location="square",
        stats={"companion_offer": {"version": 1, "willing": True, "fee": 3, "currency_key": "gold"}},
    )
    engine.upsert_npc(
        "c", "declines", "Declines", hp=10, max_hp=10, location="square",
        stats={"companion_offer": {"version": 1, "willing": False, "fee": 0, "currency_key": "gold"}},
    )
    engine.upsert_npc(
        "c", "remote_guide", "Remote guide", hp=10, max_hp=10, location="remote",
        stats={"companion_offer": {"version": 1, "willing": True, "fee": 1, "currency_key": "gold"}},
    )
    engine.upsert_npc(
        "c", "hidden_guide", "Hidden guide", hp=10, max_hp=10, location="square",
        stats={"hidden": True, "companion_offer": {"version": 1, "willing": True, "fee": 1, "currency_key": "gold"}},
    )
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    with engine._write_db() as db:
        PlayerCompanionKernel(engine).install_schema_db(db)
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gold", 10)
    return engine


def _turn(engine: WorldEngine, actor_id: str, action: str, key: str, **parameters) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "player.companions.interact",
            "parameters": {"action": action, **parameters},
        }],
    )


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", kind, owner_id, "gold")


def test_declined_or_remote_companion_recruitment_has_no_cost_or_contract(tmp_path: Path) -> None:
    engine = _world(tmp_path / "declined.sqlite3")
    before = engine.get_campaign("c")

    for npc_id, key in (
        ("declines", "declined"), ("remote_guide", "remote"),
        ("hidden_guide", "hidden"), ("missing", "missing"),
    ):
        result = _turn(engine, "hero", "recruit", key, npc_id=npc_id)
        step = result["steps"][0]
        assert step["status"] in {"failed", "rejected_by_action_boundary"}
        assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"

    assert engine.get_campaign("c") == before
    assert _balance(engine, "character", "hero") == 10
    assert _balance(engine, "npc", "declines") == 0
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_companion_contracts WHERE campaign_id='c'").fetchone()[0] == 0


def test_hidden_offer_prefix_cannot_starve_visible_companion_options(tmp_path: Path) -> None:
    engine = _world(tmp_path / "hidden-prefix.sqlite3")
    for number in range(55):
        engine.upsert_npc(
            "c", f"hidden_{number:03}", f"A hidden {number:03}", hp=10, max_hp=10, location="square",
            stats={"hidden": True, "companion_offer": {"version": 1, "willing": True, "fee": 0, "currency_key": "gold"}},
        )

    options = PlayerCompanionKernel(engine).options_for_actor("c", "hero")

    assert "guide" in {offer["npc_id"] for offer in options["offers"]}
    assert "hidden_guide" not in {offer["npc_id"] for offer in options["offers"]}


def test_public_recruit_charges_once_follows_and_reopens(tmp_path: Path) -> None:
    engine = _world(tmp_path / "accepted.sqlite3")
    before_time = engine.get_campaign("c")["world_time"]
    first = _turn(engine, "hero", "recruit", "recruit-guide", npc_id="guide")

    assert first["status"] == "completed"
    result = first["steps"][0]["result"]
    assert result["success"] is True
    assert result["fee_paid"] == 3
    assert _balance(engine, "character", "hero") == 7
    assert _balance(engine, "npc", "guide") == 3
    assert engine.get_campaign("c")["world_time"] != before_time
    assert PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"] == [{
        "npc_id": "guide", "status": "active", "pause_reason": None,
        "fee": 3.0, "currency_key": "gold", "accepted_world_time": engine.get_campaign("c")["world_time"],
    }]

    replay = _turn(engine, "hero", "recruit", "recruit-guide", npc_id="guide")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == first["steps"]
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (7, 3)

    moved = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"], idempotency_key="move-guide",
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": "actor.move", "parameters": {"destination": "road"}}],
    )
    assert moved["status"] == "completed"
    assert engine.get_actor("c", "character", "hero")["location"] == "road"
    assert engine.get_actor("c", "npc", "guide")["location"] == "road"

    reopened = WorldEngine(engine.db_path)
    assert PlayerCompanionKernel(reopened).status_for_actor("c", "hero")["companions"][0]["npc_id"] == "guide"


def test_insufficient_recruitment_fee_rolls_back_provider_time_and_contract(tmp_path: Path) -> None:
    engine = _world(tmp_path / "insufficient.sqlite3")
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gold", 2)
    before = engine.get_campaign("c")

    rejected = _turn(engine, "hero", "recruit", "cannot-pay", npc_id="guide")

    assert rejected["steps"][0]["status"] == "failed"
    assert engine.get_campaign("c") == before
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (2, 0)
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_companion_contracts WHERE campaign_id='c'").fetchone()[0] == 0


def test_private_npc_route_pauses_following_and_same_owner_resume_is_fee_free(tmp_path: Path) -> None:
    engine = _world(tmp_path / "paused.sqlite3")
    assert _turn(engine, "hero", "recruit", "recruit-guide", npc_id="guide")["status"] == "completed"
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (7, 3)
    engine.upsert_location(
        "c", "road", "Road",
        state={"constructed_interior": {
            "status": "active", "parent_location_id": "square",
            "owner_kind": "character", "owner_id": "hero",
        }},
    )

    into_private = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"], idempotency_key="private-road",
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": "actor.move", "parameters": {"destination": "road"}}],
    )
    assert into_private["status"] == "completed"
    assert engine.get_actor("c", "npc", "guide")["location"] == "square"
    paused = PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"][0]
    assert paused["status"] == "paused"
    assert paused["pause_reason"] == "direct_route_unavailable"

    assert engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"], idempotency_key="leave-private-road",
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": "actor.move", "parameters": {"destination": "square"}}],
    )["status"] == "completed"
    resumed = _turn(engine, "hero", "recruit", "resume-guide", npc_id="guide")
    assert resumed["status"] == "completed"
    assert resumed["steps"][0]["result"]["resumed"] is True
    assert resumed["steps"][0]["result"]["fee_paid"] == 0
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (7, 3)


def test_npc_custody_pauses_following_without_moving_the_companion(tmp_path: Path) -> None:
    engine = _world(tmp_path / "custody.sqlite3")
    assert _turn(engine, "hero", "recruit", "recruit-guide", npc_id="guide")["status"] == "completed"
    engine.upsert_faction("c", "watch", "Watch")
    engine.politics_dispatch("set_jurisdiction", "c", {
        "principal_kind": "system", "principal_id": "justice", "request_key": "jurisdiction",
        "location_id": "square", "authority_faction_id": "watch", "law_profile": {}, "enforcement_capacity": 10,
    })
    engine.justice_dispatch("configure_jurisdiction_policy", "c", {
        "principal_kind": "system", "principal_id": "justice", "request_key": "policy",
        "location_id": "square", "policy": {
            "evidence_threshold": 0.5, "arrest_dc": 1, "negotiate_dc": 1, "escape_dc": 100,
            "conceal_dc": 1, "max_restitution": 100.0, "currency_key": "gold",
            "max_detention_hours": 48.0, "max_imprisonment_days": 30.0, "allow_exile": True,
        },
    })
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": "guide-crime", "offender_kind": "npc", "offender_id": "guide",
        "jurisdiction": "square", "offense": "theft", "severity": 1, "evidence": 1,
    })
    engine.justice_dispatch("open_case", "c", {
        "principal_kind": "system", "principal_id": "justice", "request_key": "open-guide-case",
        "case_id": "guide-case", "source_crime_id": "guide-crime",
    })
    engine.justice_dispatch("surrender", "c", {
        "principal_kind": "npc", "principal_id": "guide", "request_key": "guide-surrender", "case_id": "guide-case",
    })

    moved = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"], idempotency_key="leave-custody",
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": "actor.move", "parameters": {"destination": "road"}}],
    )

    assert moved["status"] == "completed"
    assert engine.get_actor("c", "npc", "guide")["location"] == "square"
    assert PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"][0]["pause_reason"] == "npc_in_custody"


def test_active_or_paused_companion_limit_is_four(tmp_path: Path) -> None:
    engine = _world(tmp_path / "limit.sqlite3")
    for number in range(5):
        engine.upsert_npc(
            "c", f"offer_{number}", f"Offer {number}", hp=10, max_hp=10, location="square",
            stats={"companion_offer": {"version": 1, "willing": True, "fee": 0, "currency_key": "gold"}},
        )
    for number in range(4):
        assert _turn(engine, "hero", "recruit", f"recruit-{number}", npc_id=f"offer_{number}")["status"] == "completed"

    blocked = _turn(engine, "hero", "recruit", "recruit-over-limit", npc_id="offer_4")
    assert blocked["steps"][0]["status"] in {"failed", "rejected_by_action_boundary"}
    assert blocked["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert len(PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"]) == 4


def test_foreign_actor_cannot_read_or_dismiss_player_companion(tmp_path: Path) -> None:
    engine = _world(tmp_path / "foreign.sqlite3")
    assert _turn(engine, "hero", "recruit", "recruit-guide", npc_id="guide")["status"] == "completed"

    for action, key in (("status", "foreign-status"), ("dismiss", "foreign-dismiss")):
        result = _turn(engine, "other", action, key, **({"npc_id": "guide"} if action == "dismiss" else {}))
        step = result["steps"][0]
        assert step["status"] in {"failed", "rejected_by_action_boundary"}
        assert step["error"]["code"] in {
            "ACTION_REFERENCE_NOT_AVAILABLE", "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH",
        }

    assert PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"][0]["status"] == "active"
