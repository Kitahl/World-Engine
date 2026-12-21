"""Acceptance-owned institution favor setup over existing mission machinery."""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

import app as api
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.institution_mission_setup import (
    INSTITUTION_FAVOR_SETUP_VERSION,
    InstitutionFavorSetupError,
    new_game_institution_favor,
    normalize_institution_favor_setup,
    register_institution_favor_setup_db,
)
from world_engine.institutions import InstitutionKernel
from world_engine.living_defaults import new_game_demographics
from world_engine.organizations import OrganizationKernel
from world_engine.procedural import ProceduralWorldGenerator


def _setup() -> dict:
    return {
        "contract": INSTITUTION_FAVOR_SETUP_VERSION,
        "template_id": "local_favor_v1",
        "policy_id": "local_favor_policy_v1",
        "faction_id": "council",
        "role_id": "steward",
        "objective_id": "offer_local_favor",
        "operator_npc_id": "clerk",
        "source_region": "town",
        "beneficiary_npc_id": "beneficiary",
        "market_id": "town_market",
        "item_id": "apple",
        "currency_key": "gp",
        "reward_amount": 10.0,
        "max_attempts": 2,
        "base_utility": 100.0,
    }


def _world(tmp_path) -> tuple[WorldEngine, str]:
    engine = WorldEngine(tmp_path / "institution-favor.sqlite3")
    engine.ensure_campaign("c", "Institution favor", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "home", "Home", region="district")
    engine.upsert_location("c", "town", "Town", region="district")
    engine.save_location_link("c", "home", "town", 1.0, bidirectional=True)
    engine.upsert_faction("c", "council", "Council", region="district")
    engine.upsert_character("c", "hero", "Hero", location="home")
    engine.upsert_character("c", "other", "Other", location="town")
    engine.upsert_npc(
        "c", "clerk", "Public Clerk", location="town", faction_id="council"
    )
    engine.upsert_npc(
        "c", "beneficiary", "Mara", location="town", faction_id="council"
    )
    slot = engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    engine.save_item_def("c", "apple", "Red Apple", base_price=1.0)
    economy = EconomyKernel(engine)
    economy.save_market(
        "c", "town_market", "town", "Town Market", visibility="public"
    )
    economy.set_market_item("c", "town_market", "apple", target_stock=10)
    engine.set_inventory_item("c", "location", "town", "apple", 10.0)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "location", "town", "gp", 100.0)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 100.0)

    organizations = OrganizationKernel(engine)
    organizations.save_profile(
        "c", "council", kind="council", visibility="public", state={}
    )
    organizations.save_role("c", "council", "steward", title="Steward")
    organizations.set_membership(
        "c",
        "council",
        "npc",
        "clerk",
        eligible_role_ids=["steward"],
        visibility="public",
    )
    organizations.assign_role("c", "council", "steward", "npc", "clerk")
    organizations.save_profile(
        "c",
        "council",
        kind="council",
        visibility="public",
        state={
            "agency_objectives": [
                {
                    "id": "offer_local_favor",
                    "role_id": "steward",
                    "priority": 100,
                    "desired_state": {
                        AgencyKernel._institution_mission_goal_key(
                            "local_favor_policy_v1"
                        ): True
                    },
                }
            ]
        },
    )
    with engine._write_db() as db:
        register_institution_favor_setup_db(engine, db, "c", _setup())
    return engine, str(slot["slot_id"])


def _offer(engine: WorldEngine) -> dict:
    engine.move_actor("c", "character", "hero", "town", reason="arrived in town")
    # Organization goals and the role-owned agency decision are scheduler
    # consequences.  The bounded week mirrors the existing agency integration
    # witness without directly invoking or forcing an NPC choice.
    engine.advance_world("c", 7 * 24 * 60, "institution had time to respond")
    with engine._db() as db:
        row = db.execute(
            """SELECT * FROM institution_mission_proposals
               WHERE campaign_id='c' ORDER BY id"""
        ).fetchone()
    assert row is not None
    return dict(row)


def _accept(engine: WorldEngine, proposal_id: str, actor_id: str) -> dict:
    with engine._write_db() as db:
        when = str(
            db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]
        )
        return InstitutionKernel(engine).accept_public_mission_db(
            db,
            "c",
            proposal_id,
            character_id=actor_id,
            revision=engine._next_revision(db, "c"),
            when=when,
        )


def _gift(
    engine: WorldEngine, slot_id: str, actor_id: str, idempotency_key: str
) -> dict:
    engine.bind_save_slot_character(slot_id, actor_id)
    engine.set_inventory_item("c", "character", actor_id, "apple", 1.0)
    turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        mode="execute",
        intents=[
            {
                "capability": "player.interact",
                "parameters": {
                    "action": "gift",
                    "npc_id": "beneficiary",
                    "item_id": "apple",
                    "qty": 1.0,
                },
            }
        ],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=idempotency_key,
    )
    assert turn["status"] == "completed"
    return turn["steps"][0]["result"]


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind=? AND owner_id=? AND currency_key='gp'""",
            (kind, owner_id),
        ).fetchone()
    return float(row["amount"]) if row else 0.0


def test_acceptance_binds_only_selected_character_and_foreign_gift_cannot_pay(
    tmp_path,
) -> None:
    engine, slot_id = _world(tmp_path)
    proposal = _offer(engine)
    accepted = _accept(engine, str(proposal["id"]), "other")
    assert accepted["recipient_id"] == "other"
    with pytest.raises(ValueError, match="another character"):
        _accept(engine, str(proposal["id"]), "hero")
    with engine._db() as db:
        runtime = db.execute(
            """SELECT bindings_json,start_event_id FROM quest_runtime_instances
               WHERE campaign_id='c' AND quest_id=?""",
            (proposal["quest_id"],),
        ).fetchone()
    bindings = engine._loads(runtime["bindings_json"])
    acceptance_event_floor = int(runtime["start_event_id"])
    assert bindings["accepted_character"] == {
        "kind": "character",
        "id": "other",
        "key": "character:other",
    }

    _gift(engine, slot_id, "hero", "hero-foreign-gift")
    assert _accept(engine, str(proposal["id"]), "other")["accepted"] is False
    with engine._db() as db:
        assert int(
            db.execute(
                """SELECT start_event_id FROM quest_runtime_instances
                   WHERE campaign_id='c' AND quest_id=?""",
                (proposal["quest_id"],),
            ).fetchone()["start_event_id"]
        ) == acceptance_event_floor
        assert db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id=?",
            (proposal["quest_id"],),
        ).fetchone()["status"] == "active"
        assert db.execute(
            """SELECT status FROM institution_mission_proposals
               WHERE campaign_id='c' AND id=?""",
            (proposal["id"],),
        ).fetchone()["status"] == "accepted"
    assert _balance(engine, "character", "hero") == 0.0
    assert _balance(engine, "character", "other") == 0.0

    _gift(engine, slot_id, "other", "other-accepted-gift")
    assert _balance(engine, "character", "hero") == 0.0
    assert _balance(engine, "character", "other") == 10.0
    assert _balance(engine, "faction", "council") == 90.0
    with engine._db() as db:
        assert db.execute(
            """SELECT status FROM institution_mission_proposals
               WHERE campaign_id='c' AND id=?""",
            (proposal["id"],),
        ).fetchone()["status"] == "paid"


def test_acceptance_binding_is_immutable_server_owned_and_rolls_back(
    tmp_path, monkeypatch
) -> None:
    engine, _slot_id = _world(tmp_path)
    proposal = _offer(engine)
    institution = InstitutionKernel(engine)
    with engine._db() as db:
        template = engine._loads(
            db.execute(
                """SELECT template_json FROM institution_mission_templates
                   WHERE campaign_id='c' AND id='local_favor_v1'"""
            ).fetchone()["template_json"]
        )
    changed = copy.deepcopy(template)
    changed["bindings"]["accepted_character"].pop(
        "institution_acceptance_actor"
    )
    with engine._write_db() as db, pytest.raises(ValueError, match="immutable"):
        institution.register_mission_template_db(
            db,
            "c",
            "local_favor_v1",
            changed,
            condition_event_type="movement",
        )
    defaulted = copy.deepcopy(template)
    defaulted["template_id"] = "unsafe_defaulted_favor"
    defaulted["quest"]["id"] = "unsafe_defaulted_favor"
    defaulted["bindings"]["accepted_character"]["default"] = "character:hero"
    with engine._write_db() as db, pytest.raises(ValueError, match="no default"):
        institution.register_mission_template_db(
            db,
            "c",
            "unsafe_defaulted_favor",
            defaulted,
            condition_event_type="movement",
        )

    monkeypatch.setattr(
        institution.quests,
        "_resolve_template_bindings_db",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("bind failed")),
    )
    with pytest.raises(RuntimeError, match="bind failed"):
        _accept_with_kernel(engine, institution, str(proposal["id"]), "other")
    with engine._db() as db:
        stored = db.execute(
            """SELECT recipient_id,status FROM institution_mission_proposals
               WHERE campaign_id='c' AND id=?""",
            (proposal["id"],),
        ).fetchone()
        quest = db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id=?",
            (proposal["quest_id"],),
        ).fetchone()
        runtime = engine._loads(
            db.execute(
                """SELECT bindings_json FROM quest_runtime_instances
                   WHERE campaign_id='c' AND quest_id=?""",
                (proposal["quest_id"],),
            ).fetchone()["bindings_json"]
        )
    assert (stored["recipient_id"], stored["status"], quest["status"]) == (
        None,
        "offered",
        "inactive",
    )
    assert "accepted_character" not in runtime


def test_proposal_caller_cannot_supply_the_acceptance_actor(tmp_path) -> None:
    engine, _slot_id = _world(tmp_path)
    with engine._write_db() as db:
        source = db.execute(
            """SELECT id FROM events WHERE campaign_id='c'
               AND event_type='institution_favor_requested'
               AND region='town' ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        when = str(
            db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]
        )
        with pytest.raises(ValueError, match="server-owned"):
            InstitutionKernel(engine).propose_mission_db(
                db,
                "c",
                "caller_bound_favor",
                template_id="local_favor_v1",
                source_event_id=int(source["id"]),
                patron_kind="faction",
                patron_id="council",
                currency_key="gp",
                amount=10.0,
                bindings={
                    "patron": "faction:council",
                    "accepted_character": "character:hero",
                },
                revision=engine._next_revision(db, "c"),
                when=when,
            )
    assert _balance(engine, "faction", "council") == 100.0
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM institution_mission_proposals
               WHERE campaign_id='c'"""
        ).fetchone()[0] == 0
        assert db.execute(
            """SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'
               AND purpose_kind='institution_mission'"""
        ).fetchone()[0] == 0


def test_favor_cancellation_refunds_reserved_faction_money_once(tmp_path) -> None:
    engine, _slot_id = _world(tmp_path)
    proposal = _offer(engine)
    assert _balance(engine, "faction", "council") == 90.0
    with engine._write_db() as db:
        when = str(
            db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]
        )
        kernel = InstitutionKernel(engine)
        cancelled = kernel.cancel_mission_db(
            db,
            "c",
            str(proposal["id"]),
            revision=engine._next_revision(db, "c"),
            when=when,
        )
        replay = kernel.cancel_mission_db(
            db,
            "c",
            str(proposal["id"]),
            revision=engine._next_revision(db, "c"),
            when=when,
        )
    assert cancelled["cancelled"] is True
    assert replay["replayed"] is True
    assert _balance(engine, "faction", "council") == 100.0
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM institution_mission_settlement_receipts
               WHERE campaign_id='c' AND proposal_id=? AND kind='refunded'""",
            (proposal["id"],),
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id=?",
            (proposal["quest_id"],),
        ).fetchone()["status"] == "abandoned"


def _accept_with_kernel(
    engine: WorldEngine, kernel: InstitutionKernel, proposal_id: str, actor_id: str
) -> dict:
    with engine._write_db() as db:
        when = str(
            db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()[0]
        )
        return kernel.accept_public_mission_db(
            db,
            "c",
            proposal_id,
            character_id=actor_id,
            revision=engine._next_revision(db, "c"),
            when=when,
        )


def test_setup_is_closed_uses_labels_and_requires_real_funding(tmp_path) -> None:
    setup = _setup()
    assert normalize_institution_favor_setup(setup) == setup
    with pytest.raises(InstitutionFavorSetupError, match="shape"):
        normalize_institution_favor_setup({**setup, "performer_id": "hero"})
    with pytest.raises(InstitutionFavorSetupError, match="reward_amount"):
        normalize_institution_favor_setup({**setup, "reward_amount": float("nan")})

    engine, _slot_id = _world(tmp_path)
    with engine._write_db() as db:
        replay = register_institution_favor_setup_db(engine, db, "c", setup)
    with engine._db() as db:
        condition_rows = db.execute(
            """SELECT id FROM events WHERE campaign_id='c'
               AND event_type='institution_favor_requested'"""
        ).fetchall()
    assert [int(row["id"]) for row in condition_rows] == [
        replay["condition_event_id"]
    ]
    with engine._db() as db:
        template = engine._loads(
            db.execute(
                """SELECT template_json FROM institution_mission_templates
                   WHERE campaign_id='c' AND id='local_favor_v1'"""
            ).fetchone()["template_json"]
        )
    assert template["quest"]["objectives"] == ["Give 1 Red Apple to Mara."]
    assert "hero" not in str(template["bindings"]["accepted_character"])

    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "faction", "council", "gp", 0.0
        )
    engine.move_actor("c", "character", "hero", "town", reason="arrived in town")
    engine.advance_world("c", 7 * 24 * 60, "institution considered an unfunded favor")
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM institution_mission_proposals WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        assert db.execute(
            """SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'
               AND purpose_kind='institution_mission'"""
        ).fetchone()[0] == 0


def test_generated_favor_is_opt_in_and_reuses_conserved_genesis_funds() -> None:
    generator = ProceduralWorldGenerator()
    kwargs = {
        "config": {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 2,
            "resource_count": 1,
            "quest_count": 1,
        },
        "namespace": "favorprofile",
        "demographic_profile": new_game_demographics(),
    }
    baseline = generator.generate("favor-profile-seed", **kwargs)
    enabled = generator.generate(
        "favor-profile-seed",
        **kwargs,
        institution_favor_profile=new_game_institution_favor(),
    )
    assert "institution_favor_setups" not in baseline["payload"]
    assert sum(row["amount"] for row in baseline["payload"]["economy_balances"]) == sum(
        row["amount"] for row in enabled["payload"]["economy_balances"]
    )
    setup = enabled["payload"]["institution_favor_setups"][0]
    matching_purses = [
        row
        for row in enabled["payload"]["economy_balances"]
        if row["owner_kind"] == "faction"
        and row["owner_id"] == setup["faction_id"]
        and row["currency_key"] == setup["currency_key"]
    ]
    assert len(matching_purses) == 1
    assert matching_purses[0]["amount"] >= setup["reward_amount"]


def _http_turn(
    client: TestClient,
    campaign_id: str,
    actor_id: str,
    capability: str,
    parameters: dict,
    key: str,
) -> tuple[dict, dict]:
    response = client.post(
        "/api/turn",
        json={
            "mode": "execute",
            "campaign_id": campaign_id,
            "actor_kind": "character",
            "actor_id": actor_id,
            "idempotency_key": key,
            "intents": [{"capability": capability, "parameters": parameters}],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "_narrative_render_packet" in body, body
    result = _authoritative_turn_result(body)
    assert result["status"] == "completed", result
    return result["steps"][0]["result"], body


def _authoritative_turn_result(body: dict) -> dict:
    packet = body.get("_narrative_render_packet")
    if isinstance(packet, dict):
        return packet["authority"]["authoritative_state"]["turn_result"]
    return body


def test_http_bootstrap_discovery_offer_accept_gift_settlement_and_replay(
    tmp_path, monkeypatch
) -> None:
    engine = WorldEngine(tmp_path / "institution-favor-http.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    key = "isolated-institution-favor-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)

    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post(
            "/api/turn",
            json={
                "mode": "new_game",
                "save_name": "Institution Favor QA",
                "idempotency_key": "favor-slot",
            },
        )
        assert created.status_code == 200, created.text
        slot = created.json()
        bootstrap_payload = {
            "mode": "bootstrap",
            "campaign_id": slot["campaign_id"],
            "save_slot_id": slot["save_slot_id"],
            "campaign_setup": {
                "seed": "institution-favor-witness",
                "namespace": "favorqa",
                "title": "Institution Favor Witness",
                "player_name": "Courier",
                "enable_institution_favor": True,
                "config": {
                    "location_count": 3,
                    "faction_count": 2,
                    "npcs_per_faction": 2,
                    "resource_count": 1,
                    "quest_count": 1,
                },
            },
        }
        boot = client.post("/api/turn", json=bootstrap_payload)
        assert boot.status_code == 200, boot.text
        ready = boot.json()
        assert ready["status"] == "ready"
        campaign_id = str(ready["campaign_id"])
        actor_id = str(ready["actor_id"])
        replayed_bootstrap = client.post("/api/turn", json=bootstrap_payload)
        assert replayed_bootstrap.status_code == 200, replayed_bootstrap.text
        assert replayed_bootstrap.json()["idempotent_replay"] is True
        engine.configure_narrative(campaign_id, mode="enforce")
        with engine._db() as db:
            assert db.execute(
                """SELECT COUNT(*) FROM events WHERE campaign_id=?
                   AND event_type='institution_favor_requested'""",
                (campaign_id,),
            ).fetchone()[0] == 1
            assert db.execute(
                """SELECT COUNT(*) FROM agency_institution_mission_policies
                   WHERE campaign_id=?""",
                (campaign_id,),
            ).fetchone()[0] == 1

        interaction_options, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "player.interact",
            {"action": "options"},
            "discover-local-recipient-1",
        )
        assert interaction_options["npcs"]
        _dialogue, dialogue_body = _http_turn(
            client,
            campaign_id,
            actor_id,
            "npc.dialogue.context",
            {
                "npc_id": interaction_options["npcs"][0]["id"],
                "topic": "local public markets",
            },
            "discover-favor-market-through-local-dialogue",
        )
        infrastructure = dialogue_body["_narrative_render_packet"]["dialogue_plan"][
            "public_local_infrastructure"
        ]
        assert infrastructure["location_id"] == ready["location_id"]
        assert infrastructure["markets"]
        discovered_market = infrastructure["markets"][0]
        assert discovered_market["provider"]["id"] in {
            npc["id"] for npc in interaction_options["npcs"]
        }
        market_id = str(discovered_market["id"])
        browsed, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "economy.interact",
            {"action": "browse", "market_id": market_id},
            "discover-requested-item",
        )
        stocked_quotes = [row for row in browsed["quotes"] if row["stock"] >= 1]
        assert stocked_quotes

        offer = None
        for day in range(1, 8):
            _http_turn(
                client,
                campaign_id,
                actor_id,
                "world.advance",
                {"minutes": 24 * 60},
                f"favor-agency-day-{day}",
            )
            offers, _ = _http_turn(
                client,
                campaign_id,
                actor_id,
                "institutions.interact",
                {"action": "mission_offers"},
                f"favor-offers-day-{day}",
            )
            if offers["missions"]:
                offer = offers["missions"][0]
                break
        assert offer is not None
        assert offer["proposal_id"] and offer["quest_id"]
        item_quote, beneficiary = next(
            (quote, npc)
            for quote in stocked_quotes
            for npc in interaction_options["npcs"]
            if offer["objectives"] == [f"Give 1 {quote['name']} to {npc['name']}."]
        )
        beneficiary_id = str(beneficiary["id"])
        item_id = str(item_quote["item_id"])
        currency_key = str(item_quote["currency_key"])
        assert offer["objectives"] == [
            f"Give 1 {item_quote['name']} to {beneficiary['name']}."
        ]
        with engine._db() as db:
            condition = db.execute(
                """SELECT e.campaign_id,e.actor_id,e.target_id,e.region
                   FROM institution_mission_proposals p JOIN events e
                     ON e.id=p.source_event_id AND e.campaign_id=p.campaign_id
                   WHERE p.campaign_id=? AND p.id=?""",
                (campaign_id, offer["proposal_id"]),
            ).fetchone()
        assert dict(condition) == {
            "campaign_id": campaign_id,
            "actor_id": beneficiary_id,
            "target_id": beneficiary_id,
            "region": ready["location_id"],
        }

        bought, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "economy.interact",
            {
                "action": "buy",
                "market_id": market_id,
                "item_id": item_id,
                "qty": 1.0,
                "reason": "buy before deciding whether to accept local favor",
            },
            "buy-preaccept-favor-item",
        )
        assert bought["action"] == "buy"
        before_accept = _balance_dynamic(
            engine, campaign_id, "character", actor_id, currency_key
        )
        preaccept_gift, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "player.interact",
            {
                "action": "gift",
                "npc_id": beneficiary_id,
                "item_id": item_id,
                "qty": 1.0,
            },
            "give-item-before-acceptance",
        )
        assert preaccept_gift["action"] == "gift"
        with engine._db() as db:
            preaccept_event_id = int(
                db.execute(
                    """SELECT MAX(id) FROM events WHERE campaign_id=?
                       AND event_type='gift' AND actor_id=?""",
                    (campaign_id, actor_id),
                ).fetchone()[0]
            )

        accepted, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "institutions.interact",
            {"action": "accept_mission", "mission_id": offer["proposal_id"]},
            "accept-local-favor",
        )
        assert accepted["mission"]["status"] == "accepted"
        assert _balance_dynamic(
            engine, campaign_id, "character", actor_id, currency_key
        ) == pytest.approx(before_accept)
        with engine._db() as db:
            accepted_runtime = db.execute(
                """SELECT q.status,r.start_event_id
                   FROM quests q JOIN quest_runtime_instances r
                     ON r.campaign_id=q.campaign_id AND r.quest_id=q.id
                   WHERE q.campaign_id=? AND q.id=?""",
                (campaign_id, offer["quest_id"]),
            ).fetchone()
        assert accepted_runtime["status"] == "active"
        assert int(accepted_runtime["start_event_id"]) >= preaccept_event_id

        bought, _ = _http_turn(
            client,
            campaign_id,
            actor_id,
            "economy.interact",
            {
                "action": "buy",
                "market_id": market_id,
                "item_id": item_id,
                "qty": 1.0,
                "reason": "complete accepted local favor",
            },
            "buy-postaccept-favor-item",
        )
        assert bought["action"] == "buy"
        before_reward = _balance_dynamic(
            engine, campaign_id, "character", actor_id, currency_key
        )
        gift_request = {
            "mode": "execute",
            "campaign_id": campaign_id,
            "actor_kind": "character",
            "actor_id": actor_id,
            "idempotency_key": "give-favor-item-once",
            "intents": [
                {
                    "capability": "player.interact",
                    "parameters": {
                        "action": "gift",
                        "npc_id": beneficiary_id,
                        "item_id": item_id,
                        "qty": 1.0,
                    },
                }
            ],
        }
        gifted = client.post("/api/turn", json=gift_request)
        assert gifted.status_code == 200, gifted.text
        assert "_narrative_render_packet" in gifted.json()
        gifted_result = _authoritative_turn_result(gifted.json())
        assert gifted_result["status"] == "completed"
        assert _balance_dynamic(
            engine, campaign_id, "character", actor_id, currency_key
        ) == pytest.approx(before_reward + 10.0)

        reopened = WorldEngine(engine.db_path)
        monkeypatch.setattr(api, "engine", reopened)
        replay = client.post("/api/turn", json=gift_request)
        assert replay.status_code == 200, replay.text
        assert "_narrative_render_packet" in replay.json()
        replay_result = _authoritative_turn_result(replay.json())
        assert replay_result["status"] == "completed"
        assert replay_result["steps"][0]["result"] == gifted_result["steps"][0][
            "result"
        ]
        assert _balance_dynamic(
            reopened, campaign_id, "character", actor_id, currency_key
        ) == pytest.approx(before_reward + 10.0)
        with reopened._db() as db:
            assert db.execute(
                """SELECT COUNT(*) FROM institution_mission_settlement_receipts
                   WHERE campaign_id=? AND proposal_id=? AND kind='paid'""",
                (campaign_id, offer["proposal_id"]),
            ).fetchone()[0] == 1
            assert db.execute(
                """SELECT COUNT(*) FROM events WHERE campaign_id=?
                   AND event_type='institution_favor_requested'""",
                (campaign_id,),
            ).fetchone()[0] == 1


def _balance_dynamic(
    engine: WorldEngine,
    campaign_id: str,
    owner_kind: str,
    owner_id: str,
    currency_key: str,
) -> float:
    with engine._db() as db:
        row = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id=?
               AND owner_kind=? AND owner_id=? AND currency_key=?""",
            (campaign_id, owner_kind, owner_id, currency_key),
        ).fetchone()
    return float(row["amount"]) if row else 0.0
