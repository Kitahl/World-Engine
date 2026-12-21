from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_society import CivilizationSocietyKernel
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 12, tzinfo=UTC)


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "civilization-society.sqlite3")
    engine.ensure_campaign("c", "Society", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="valley")
    engine.upsert_location("c", "remote", "Remote", region="valley")
    engine.upsert_faction("c", "council", "Council", region="valley")
    engine.upsert_faction("c", "rival", "Rival", region="valley")
    for npc_id, location, hp in (
        ("alice", "town", 5),
        ("bob", "town", 5),
        ("poor", "town", 5),
        ("remote-founder", "remote", 5),
        ("dead-founder", "town", 0),
    ):
        engine.upsert_npc(
            "c",
            npc_id,
            npc_id.title(),
            hp=hp,
            max_hp=5,
            location=location,
            faction_id="council",
        )
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO settlement_service_needs(
                   campaign_id,location_id,service_kind,required_capacity,
                   available_capacity,gap,last_event_world_time,state_json,
                   updated_world_time,updated_at)
               VALUES('c','town','healing',10,2,8,NULL,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 100)
        economy._set_balance_db(db, "c", "npc", "alice", "gp", 20)
        economy._set_balance_db(db, "c", "npc", "bob", "gp", 20)
        economy._set_balance_db(db, "c", "npc", "poor", "gp", 1)
        politics = PoliticsKernel(engine)
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "council",
            reason="fixture authority",
            revision=revision,
            when=START,
        )
    return engine


def _strategy_scope(*, requirements=None, diplomacy=None) -> dict:
    allowed = []
    policy: dict = {"allowed_kinds": allowed}
    if requirements is not None:
        allowed.append("strategy.service_project")
        policy["service_projects"] = [
            {
                "id": "healer-response",
                "service_kind": "healing",
                "minimum_gap": 3,
                "project_kind": "service_response",
                "name": "Fund a healer response",
                "work_required": 8,
                "requirements": requirements,
                "base_score": 1,
                "gap_weight": 2,
            }
        ]
    if diplomacy is not None:
        allowed.extend(diplomacy.get("allowed", ["strategy.diplomatic_proposal"]))
        policy["diplomatic_proposals"] = [diplomacy["policy"]]
    return {
        "id": "council-strategy",
        "domain": "strategy",
        "faction_id": "council",
        "location_id": "town",
        "policy": policy,
    }


def _society_scope() -> dict:
    return {
        "id": "town-society",
        "domain": "society",
        "faction_id": "council",
        "location_id": "town",
        "policy": {
            "allowed_kinds": ["society.form_organization"],
            "formations": [
                {
                    "id": "healers-guild",
                    "faction_id": "guild.healers",
                    "name": "Healers Guild",
                    "kind": "guild",
                    "service_kind": "healing",
                    "minimum_gap": 4,
                    "eligible_npc_ids": [
                        "remote-founder",
                        "poor",
                        "bob",
                        "dead-founder",
                        "alice",
                    ],
                    "minimum_members": 2,
                    "maximum_members": 3,
                    "currency_key": "gp",
                    "contribution_each": 10,
                    "roles": [
                        {
                            "id": "steward",
                            "title": "Steward",
                            "rank": 10,
                            "succession_enabled": True,
                            "state": {},
                        }
                    ],
                    "leader_role_id": "steward",
                    "objectives": ["Organize local healers"],
                    "agency_objectives": [
                        {
                            "id": "open-clinic",
                            "role_id": "steward",
                            "desired_state": {"clinic_open": True},
                            "priority": 20,
                        }
                    ],
                    "visibility": "public",
                    "base_score": 2,
                    "gap_weight": 1,
                }
            ],
        },
    }


def _response_scope(
    terms: dict,
    *,
    proposer_ids=("rival",),
    visibility="public",
    response="accept",
) -> dict:
    return {
        "id": "council-responses",
        "domain": "strategy",
        "faction_id": "council",
        "location_id": "town",
        "policy": {
            "allowed_kinds": ["strategy.respond_proposal"],
            "proposal_responses": [
                {
                    "id": "nonbinding-parley",
                    "proposal_type": "parley",
                    "proposer_faction_ids": list(proposer_ids),
                    "proposal_visibility": visibility,
                    "terms": terms,
                    "response": response,
                    "base_score": 5,
                }
            ],
        },
    }


def _dissolution_scope() -> dict:
    return {
        "id": "town-dissolution",
        "domain": "society",
        "faction_id": "council",
        "location_id": "town",
        "policy": {
            "allowed_kinds": ["society.dissolve_organization"],
            "dissolutions": [
                {
                    "id": "empty-healers-guild",
                    "organization_faction_id": "guild.healers",
                    "base_score": 5,
                }
            ],
        },
    }


def _form_and_end_founders(engine: WorldEngine) -> None:
    _execute(engine, _society_scope(), key="formation-for-dissolution")
    for npc_id in ("alice", "bob"):
        with engine._write_db() as db:
            revision = engine._next_revision(db, "c")
            engine._mark_npc_dead_db(
                db,
                "c",
                npc_id,
                revision=revision,
                world_time=START.isoformat(),
                cause="dissolution fixture",
            )


def _save_proposal(
    engine: WorldEngine,
    proposal_id: str,
    *,
    proposer="rival",
    recipient="council",
    proposal_type="parley",
    terms=None,
    visibility="public",
    expires_world_time=None,
) -> None:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).dispatch_db(
            db,
            "create_proposal",
            "c",
            {
                "principal_kind": "faction",
                "principal_id": proposer,
                "request_key": f"fixture:{proposal_id}",
                "proposal_id": proposal_id,
                "proposer_faction_id": proposer,
                "recipient_faction_id": recipient,
                "proposal_type": proposal_type,
                "terms": terms or {},
                "visibility": visibility,
                "expires_world_time": expires_world_time,
            },
            revision=revision,
            world_time=START,
        )


def _execute(engine: WorldEngine, scope: dict, *, key: str = "decision") -> dict:
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidates = adapter.propose_db(db, "c", scope, START)
        assert candidates
        return adapter.execute_db(
            db,
            "c",
            scope,
            candidates[0],
            revision=revision,
            when=START,
            decision_key=key,
        )


def test_service_gap_starts_real_funded_politics_project_without_claiming_effect(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    scope = _strategy_scope(
        requirements=[{"resource_kind": "currency", "resource_key": "gp", "amount": 25}]
    )
    result = _execute(engine, scope)

    assert result["status"] == "started"
    assert result["project"]["status"] == "active"
    assert result["project"]["metadata"]["civilization"]["service_kind"] == "healing"
    with engine._db() as db:
        assert EconomyKernel(engine)._balance_db(
            db, "c", "faction", "council", "gp"
        ) == pytest.approx(75)
        commitment = db.execute(
            "SELECT status,amount FROM politics_commitments WHERE campaign_id='c'"
        ).fetchone()
        need = db.execute(
            "SELECT gap,available_capacity FROM settlement_service_needs "
            "WHERE campaign_id='c' AND location_id='town' AND service_kind='healing'"
        ).fetchone()
        receipts = db.execute(
            "SELECT operation,actor_kind,actor_id FROM politics_action_receipts "
            "WHERE campaign_id='c' ORDER BY operation"
        ).fetchall()
    assert (commitment["status"], float(commitment["amount"])) == ("reserved", 25)
    assert (float(need["gap"]), float(need["available_capacity"])) == (8, 2)
    assert [(row["actor_kind"], row["actor_id"]) for row in receipts] == [
        ("faction", "council"),
        ("faction", "council"),
    ]


def test_coordinator_rolls_back_unfunded_project_and_buffers_events(tmp_path) -> None:
    engine = _engine(tmp_path)
    scope = _strategy_scope(
        requirements=[{"resource_kind": "currency", "resource_key": "gp", "amount": 101}]
    )
    civilization = CivilizationKernel(engine)
    emitted: list[tuple] = []
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        configured = civilization.configure_scope_db(
            db,
            "c",
            {**scope, "cadence_minutes": 1440, "enabled": True},
            revision=revision,
            when=START,
        )
        due = datetime.fromisoformat(configured["next_due_world_time"])
        tally = civilization.step_db(
            db,
            "c",
            revision,
            due,
            emit=lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
    assert tally["blocked"] == 1
    assert emitted == []
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM politics_projects").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM politics_commitments").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM politics_action_receipts").fetchone()[0] == 0
        decision = db.execute(
            "SELECT status,result_json FROM civilization_decisions WHERE campaign_id='c'"
        ).fetchone()
    assert decision["status"] == "blocked"
    assert "insufficient" in decision["result_json"]


def test_private_owned_claim_can_propose_but_other_claims_and_legacy_relations_cannot(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    policy = {
        "id": "claims-to-parley",
        "trigger_kind": "claim",
        "proposal_type": "parley",
        "terms": {"topic": "claim"},
        "visibility": "private",
    }
    council_scope = _strategy_scope(diplomacy={"policy": policy})
    rival_scope = {
        **council_scope,
        "id": "rival-strategy",
        "faction_id": "rival",
    }
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.add_claim_db(
            db,
            "c",
            "council-claim",
            claimant_faction_id="council",
            target_kind="faction",
            target_id="rival",
            claim_type="debt",
            strength=0.7,
            visibility="private",
            revision=revision,
            when=START,
        )
        db.execute(
            """INSERT INTO faction_relations(
                   campaign_id,faction_a,faction_b,stance,tension,trust,state_json,updated_at)
               VALUES('c','rival','council','hostile',100,-100,'{}',?)""",
            (engine._now(),),
        )
        adapter = CivilizationSocietyKernel(engine)
        council = adapter.propose_db(db, "c", council_scope, START)
        rival = adapter.propose_db(db, "c", rival_scope, START)
        assert [item["evidence"] for item in council] == [
            [{"kind": "politics.claim", "id": "council-claim"}]
        ]
        assert rival == []
        result = adapter.execute_db(
            db,
            "c",
            council_scope,
            council[0],
            revision=revision,
            when=START,
            decision_key="claim-parley",
        )
    assert result["status"] == "proposed"
    assert result["proposal"]["status"] == "pending"
    assert result["proposal"]["proposer_faction_id"] == "council"
    assert result["proposal"]["recipient_faction_id"] == "rival"


def test_tampered_or_stale_candidate_has_zero_mutation(tmp_path) -> None:
    engine = _engine(tmp_path)
    scope = _strategy_scope(
        requirements=[{"resource_kind": "currency", "resource_key": "gp", "amount": 25}]
    )
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        forged = {**candidate, "arguments": {**candidate["arguments"], "work_required": 1}}
        with pytest.raises(ValueError, match="changed after proposal"):
            adapter.execute_db(
                db,
                "c",
                scope,
                forged,
                revision=revision,
                when=START,
                decision_key="forged",
            )
        db.execute(
            "UPDATE settlement_service_needs SET gap=0 WHERE campaign_id='c' "
            "AND location_id='town' AND service_kind='healing'"
        )
        with pytest.raises(ValueError, match="no longer eligible"):
            adapter.execute_db(
                db,
                "c",
                scope,
                candidate,
                revision=revision,
                when=START,
                decision_key="stale",
            )
        assert db.execute("SELECT COUNT(*) FROM politics_projects").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM politics_action_receipts").fetchone()[0] == 0


def test_causal_guild_formation_conserves_money_without_territory_or_primary_rewrite(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    scope = _society_scope()
    emitted: list[tuple] = []
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        assert candidate["arguments"]["member_ids"] == ["alice", "bob"]
        result = adapter.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="form-guild",
            emit=lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
    assert result["status"] == "formed"
    assert result["organization"]["contribution_total"] == pytest.approx(20)
    assert len(emitted) == 1
    event_payload = emitted[0][0][2]
    assert event_payload["founder_count"] == 2
    assert "member_ids" not in event_payload
    with engine._db() as db:
        faction = db.execute(
            "SELECT leader_id,state_json FROM factions WHERE campaign_id='c' AND id='guild.healers'"
        ).fetchone()
        members = db.execute(
            "SELECT actor_id FROM organization_memberships WHERE campaign_id='c' "
            "AND faction_id='guild.healers' ORDER BY actor_id"
        ).fetchall()
        control = db.execute(
            "SELECT 1 FROM politics_territorial_control WHERE campaign_id='c' "
            "AND controller_faction_id='guild.healers'"
        ).fetchone()
        primaries = db.execute(
            "SELECT id,faction_id FROM npcs WHERE campaign_id='c' AND id IN ('alice','bob') ORDER BY id"
        ).fetchall()
        economy = EconomyKernel(engine)
        balances = {
            owner_id: economy._balance_db(db, "c", owner_kind, owner_id, "gp")
            for owner_kind, owner_id in (
                ("npc", "alice"),
                ("npc", "bob"),
                ("faction", "guild.healers"),
            )
        }
        profile = OrganizationKernel(engine)._profile_db(db, "c", "guild.healers")
    assert faction["leader_id"] == "alice"
    assert [row["actor_id"] for row in members] == ["alice", "bob"]
    assert control is None
    assert [(row["id"], row["faction_id"]) for row in primaries] == [
        ("alice", "council"),
        ("bob", "council"),
    ]
    assert balances == {"alice": 10, "bob": 10, "guild.healers": 20}
    profile_state = engine._loads(profile["state_json"])
    assert profile_state["agency_objectives"][0]["role_id"] == "steward"


def test_formation_requires_threshold_local_living_funded_explicit_members(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationSocietyKernel(engine)
    scope = _society_scope()
    with engine._write_db() as db:
        db.execute(
            "UPDATE owner_balances SET amount=1 WHERE campaign_id='c' "
            "AND owner_kind='npc' AND owner_id='bob' AND currency_key='gp'"
        )
        assert adapter.propose_db(db, "c", scope, START) == []
        db.execute(
            "UPDATE owner_balances SET amount=20 WHERE campaign_id='c' "
            "AND owner_kind='npc' AND owner_id='bob' AND currency_key='gp'"
        )
        db.execute(
            "UPDATE settlement_service_needs SET gap=3 WHERE campaign_id='c' "
            "AND location_id='town' AND service_kind='healing'"
        )
        assert adapter.propose_db(db, "c", scope, START) == []


def test_formation_is_atomic_under_outer_rollback(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationSocietyKernel(engine)
    scope = _society_scope()
    with (
        pytest.raises(RuntimeError, match="rollback probe"),
        engine._write_db() as db,
    ):
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        adapter.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="rolled-back",
        )
        raise RuntimeError("rollback probe")
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM factions WHERE campaign_id='c' AND id='guild.healers'"
        ).fetchone() is None
        assert db.execute(
            "SELECT COUNT(*) FROM organization_memberships WHERE campaign_id='c' "
            "AND faction_id='guild.healers'"
        ).fetchone()[0] == 0
        assert EconomyKernel(engine)._balance_db(
            db, "c", "npc", "alice", "gp"
        ) == pytest.approx(20)


def test_candidate_batch_is_stable_and_bounded_to_sixteen(tmp_path) -> None:
    engine = _engine(tmp_path)
    projects = []
    for index in range(16):
        projects.append(
            {
                "id": f"response-{index:02d}",
                "service_kind": "healing",
                "minimum_gap": 1,
                "project_kind": f"response_{index:02d}",
                "name": f"Response {index}",
                "work_required": 1,
                "requirements": [],
                "base_score": index,
            }
        )
    scope = {
        "id": "bounded",
        "domain": "strategy",
        "faction_id": "council",
        "location_id": "town",
        "policy": {
            "allowed_kinds": ["strategy.service_project"],
            "service_projects": projects,
        },
    }
    adapter = CivilizationSocietyKernel(engine)
    with engine._db() as db:
        first = adapter.propose_db(db, "c", scope, START)
        second = adapter.propose_db(db, "c", scope, START)
    assert first == second
    assert len(first) == 16
    assert [item["score"] for item in first] == sorted(
        (item["score"] for item in first), reverse=True
    )


def test_explicit_exact_proposal_response_uses_recipient_faction_and_leaves_war_active(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    terms = {
        "name": "Nonbinding Parley",
        "clauses": [],
        "obligations": [],
    }
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.add_claim_db(
            db,
            "c",
            "rival-claim",
            claimant_faction_id="rival",
            target_kind="faction",
            target_id="council",
            claim_type="grievance",
            strength=0.5,
            revision=revision,
            when=START,
        )
        politics.declare_war_db(
            db,
            "c",
            "existing-war",
            attacker_faction_id="rival",
            defender_faction_id="council",
            casus_belli_kind="claim",
            casus_belli_id="rival-claim",
            goals=["seek redress"],
            revision=revision,
            when=START,
        )
    _save_proposal(engine, "parley-offer", terms=terms)
    scope = _response_scope(terms)
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidates = adapter.propose_db(db, "c", scope, START)
        assert candidates[0]["evidence"] == [
            {"kind": "politics.pending_proposal", "id": "parley-offer"}
        ]
        assert "terms" not in candidates[0]["evidence"][0]
        result = adapter.execute_db(
            db,
            "c",
            scope,
            candidates[0],
            revision=revision,
            when=START,
            decision_key="accept-parley",
        )
        assert adapter.propose_db(db, "c", scope, START) == []
    assert result["status"] == "settled"
    assert result["response"]["proposal"]["status"] == "accepted"
    assert result["response"]["result"]["status"] == "active"
    with engine._db() as db:
        war_status = db.execute(
            "SELECT status FROM politics_wars WHERE campaign_id='c' AND id='existing-war'"
        ).fetchone()[0]
        response_receipt = db.execute(
            """SELECT actor_kind,actor_id FROM politics_action_receipts
               WHERE campaign_id='c' AND operation='respond_proposal'"""
        ).fetchone()
        parties = db.execute(
            "SELECT faction_id FROM politics_treaty_parties WHERE campaign_id='c' "
            "ORDER BY faction_id"
        ).fetchall()
    assert war_status == "active"
    assert tuple(response_receipt) == ("faction", "council")
    assert [row["faction_id"] for row in parties] == ["council", "rival"]


def test_response_policy_rejects_wrong_terms_type_visibility_and_proposer(tmp_path) -> None:
    engine = _engine(tmp_path)
    engine.upsert_faction("c", "outsider", "Outsider")
    exact = {"name": "Known Parley", "clauses": [], "obligations": []}
    _save_proposal(engine, "wrong-terms", terms={"name": "Other"})
    _save_proposal(engine, "wrong-type", proposal_type="tribute", terms=exact)
    _save_proposal(engine, "wrong-visibility", visibility="private", terms=exact)
    _save_proposal(engine, "wrong-proposer", proposer="outsider", terms=exact)
    _save_proposal(
        engine,
        "expired",
        terms=exact,
        expires_world_time=(START.replace(day=2)).isoformat(),
    )
    _save_proposal(engine, "exact", terms=exact)
    adapter = CivilizationSocietyKernel(engine)
    with engine._db() as db:
        candidates = adapter.propose_db(
            db, "c", _response_scope(exact), START.replace(day=2)
        )
    assert [item["arguments"]["proposal_id"] for item in candidates] == ["exact"]


def test_forged_response_is_rejected_before_proposal_or_treaty_mutation(tmp_path) -> None:
    engine = _engine(tmp_path)
    terms = {"name": "Known Parley", "clauses": [], "obligations": []}
    _save_proposal(engine, "exact", terms=terms)
    scope = _response_scope(terms)
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        forged = {
            **candidate,
            "arguments": {**candidate["arguments"], "response": "reject"},
        }
        with pytest.raises(ValueError, match="changed after proposal"):
            adapter.execute_db(
                db,
                "c",
                scope,
                forged,
                revision=revision,
                when=START,
                decision_key="forged-response",
            )
        proposal = db.execute(
            "SELECT status FROM politics_proposals WHERE campaign_id='c' AND id='exact'"
        ).fetchone()[0]
        treaties = db.execute(
            "SELECT COUNT(*) FROM politics_treaties WHERE campaign_id='c'"
        ).fetchone()[0]
        response_receipts = db.execute(
            "SELECT COUNT(*) FROM politics_action_receipts "
            "WHERE campaign_id='c' AND operation='respond_proposal'"
        ).fetchone()[0]
    assert proposal == "pending"
    assert treaties == 0
    assert response_receipts == 0


def test_dissolution_requires_zero_living_members_not_capability_or_role_eligibility(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _execute(engine, _society_scope(), key="formation-for-life-boundary")
    adapter = CivilizationSocietyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        engine._mark_npc_dead_db(
            db,
            "c",
            "bob",
            revision=revision,
            world_time=START.isoformat(),
            cause="life boundary fixture",
        )
        db.execute(
            "UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='alice'"
        )
        db.execute(
            "UPDATE organization_memberships SET eligible_role_ids_json='[]' "
            "WHERE campaign_id='c' AND faction_id='guild.healers' AND actor_id='alice'"
        )
        assert adapter.propose_db(db, "c", _dissolution_scope(), START) == []
        blockers = OrganizationKernel(
            engine
        ).organization_dissolution_blockers_db(
            db,
            "c",
            "guild.healers",
            sponsor_faction_id="council",
            location_id="town",
        )
        assert "living_active_member" in blockers
        revision = engine._next_revision(db, "c")
        engine._mark_npc_dead_db(
            db,
            "c",
            "alice",
            revision=revision,
            world_time=START.isoformat(),
            cause="life boundary fixture",
        )
        assert len(adapter.propose_db(db, "c", _dissolution_scope(), START)) == 1


def test_coordinator_dissolves_only_provenance_matched_empty_guild_and_preserves_assets(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _form_and_end_founders(engine)
    engine.save_item_def("c", "healing-kit", "Healing kit", base_price=2)
    engine.set_inventory_item("c", "faction", "guild.healers", "healing-kit", 7)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(
            db, "c", "faction", "guild.healers", "gp", 20
        )
        revision = engine._next_revision(db, "c")
        configured = CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {**_dissolution_scope(), "cadence_minutes": 1440, "enabled": True},
            revision=revision,
            when=START,
        )
        due = datetime.fromisoformat(configured["next_due_world_time"])
        tally = CivilizationKernel(engine).step_db(
            db, "c", revision, due
        )
    assert tally["executed"] == 1
    organizations = OrganizationKernel(engine)
    assert organizations.get_profile("c", "guild.healers")["status"] == "inactive"
    assert organizations.public_profile_snapshot("c", "guild.healers") is None
    with pytest.raises(ValueError, match="inactive organization"):
        organizations.set_membership(
            "c",
            "guild.healers",
            "npc",
            "poor",
            eligible_role_ids=["steward"],
        )
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM factions WHERE campaign_id='c' AND id='guild.healers'"
        ).fetchone() is not None
        assert EconomyKernel(engine)._balance_db(
            db, "c", "faction", "guild.healers", "gp"
        ) == pytest.approx(20)
        inventory = db.execute(
            "SELECT qty FROM inventories WHERE campaign_id='c' "
            "AND owner_kind='faction' AND owner_id='guild.healers' "
            "AND item_id='healing-kit'"
        ).fetchone()[0]
        control = db.execute(
            "SELECT 1 FROM politics_territorial_control WHERE campaign_id='c' "
            "AND controller_faction_id='guild.healers'"
        ).fetchone()
        audit = db.execute(
            "SELECT sensitivity,scope_type,principal_kind,principal_id FROM events "
            "WHERE campaign_id='c' AND event_type='organization_dissolved'"
        ).fetchone()
        decision = db.execute(
            "SELECT status FROM civilization_decisions WHERE campaign_id='c' "
            "AND scope_id='town-dissolution'"
        ).fetchone()[0]
    assert float(inventory) == pytest.approx(7)
    assert control is None
    assert tuple(audit) == ("PRIVATE", "ENTITY", "faction", "guild.healers")
    assert decision == "executed"


def test_dissolution_blocks_owned_jobs_projects_escrow_obligations_and_operations(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    _form_and_end_founders(engine)
    life = NpcLifeKernel(engine)
    life.create_job(
        "c",
        "guild-shift",
        "labor",
        "Guild shift",
        location_id="town",
    )
    life.save_employment_terms(
        "c",
        "guild-shift",
        employer_kind="faction",
        employer_id="guild.healers",
        wage_amount=1,
        shift_minutes=60,
        max_commute_hours=1,
        wage_mode="completed_shift",
    )
    EconomyKernel(engine).save_market(
        "c",
        "guild-market",
        "town",
        "Guild market",
        owner_kind="faction",
        owner_id="guild.healers",
    )
    with engine._write_db() as db:
        politics = PoliticsKernel(engine)
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "guild.healers", "gp", 20)
        revision = engine._next_revision(db, "c")
        politics.create_project_db(
            db,
            "c",
            "guild-project",
            owner_faction_id="guild.healers",
            location_id="town",
            project_kind="service_response",
            name="Guild project",
            work_required=1,
            requirements=[],
            revision=revision,
            when=START,
        )
        politics.reserve_db(
            db,
            "c",
            "guild-escrow",
            actor_kind="faction",
            actor_id="guild.healers",
            resource_kind="currency",
            resource_key="gp",
            amount=5,
            purpose_kind="audit",
            purpose_id="dissolution",
            revision=revision,
            when=START,
        )
        politics.create_treaty_db(
            db,
            "c",
            "guild-obligation-treaty",
            treaty_type="service",
            name="Outstanding guild obligation",
            parties=["guild.healers", "rival"],
            clauses=[],
            obligations=[
                {
                    "id": "guild-obligation",
                    "type": "payment",
                    "debtor_faction_id": "guild.healers",
                    "beneficiary_faction_id": "rival",
                    "amount": 1,
                    "resource_kind": "currency",
                    "resource_key": "gp",
                }
            ],
            revision=revision,
            when=START,
        )
        blockers = OrganizationKernel(
            engine
        ).organization_dissolution_blockers_db(
            db,
            "c",
            "guild.healers",
            sponsor_faction_id="council",
            location_id="town",
        )
        candidate = CivilizationSocietyKernel(engine).propose_db(
            db, "c", _dissolution_scope(), START
        )
    assert candidate == []
    assert {
        "active_job",
        "active_project",
        "reserved_commitment",
        "pending_obligation",
        "active_market",
    } <= set(blockers)


def test_unrelated_or_wrong_scope_organization_cannot_be_dissolved(tmp_path) -> None:
    engine = _engine(tmp_path)
    organizations = OrganizationKernel(engine)
    organizations.save_profile("c", "rival", kind="nation", state={})
    scope = _dissolution_scope()
    scope["policy"]["dissolutions"][0]["organization_faction_id"] = "rival"
    with engine._db() as db, pytest.raises(
        PermissionError, match="not formed by this civilization scope"
    ):
        CivilizationSocietyKernel(engine).propose_db(db, "c", scope, START)


def test_organization_status_migration_preserves_legacy_profiles(tmp_path) -> None:
    engine = _engine(tmp_path)
    legacy_path = tmp_path / "legacy-organizations.sqlite3"
    with sqlite3.connect(legacy_path) as db:
        db.row_factory = sqlite3.Row
        db.execute(
            """CREATE TABLE organization_profiles (
                   campaign_id TEXT NOT NULL,
                   faction_id TEXT NOT NULL,
                   kind TEXT NOT NULL,
                   objectives_json TEXT NOT NULL DEFAULT '[]',
                   visibility TEXT NOT NULL DEFAULT 'private',
                   state_json TEXT NOT NULL DEFAULT '{}',
                   updated_at TEXT NOT NULL,
                   PRIMARY KEY(campaign_id,faction_id))"""
        )
        db.execute(
            "INSERT INTO organization_profiles VALUES(?,?,?,?,?,?,?)",
            ("legacy", "guild", "guild", "[]", "private", "{}", "before"),
        )
        OrganizationKernel(engine).install_schema_db(db)
        columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(organization_profiles)")
        }
        row = db.execute(
            "SELECT kind,status,updated_at FROM organization_profiles"
        ).fetchone()
        assert columns >= {"status"}
        assert tuple(row) == ("guild", "active", "before")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE organization_profiles SET status='unknown' "
                "WHERE campaign_id='legacy' AND faction_id='guild'"
            )
