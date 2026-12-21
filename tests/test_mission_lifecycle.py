"""Public mission decisions, deadlines, and authored alternative routes."""

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.institutions import InstitutionKernel
from world_engine.save_slots import SaveSlotKernel


START = datetime(1492, 1, 1, 8, tzinfo=timezone.utc)
DEADLINE = (START + timedelta(minutes=30)).isoformat()
EXTENDED = (START + timedelta(minutes=150)).isoformat()
TERM = {"term_id": "later", "label": "Allow two extra hours", "extend_minutes": 120}
MISSION = "bring-the-report"


def _movement(origin, destination):
    return {"event": {"event_type": "movement", "actor_id": "$agent.id", "sensitivity": "PUBLIC",
                      "scope_type": "WORLD", "payload": {"kind": "character", "from": origin, "to": destination}}}


def _world(path):
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Report mission", START.isoformat())
    for location in ("town", "ford", "ridge"):
        engine.upsert_location("c", location, location.title())
    for route in ("ford", "ridge"):
        engine.save_location_link("c", "town", route, 1)
    engine.upsert_npc("c", "patron", "Patron", location="town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_character("c", "other", "Other", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    template = {
        "template_id": "report", "visibility": "public", "negotiation_terms": [TERM],
        "metadata": {"completion_progression_reward": {"xp": 10}},
        "bindings": {"patron": {"kind": "npc"}, "agent": {
            "kind": "character", "required": False, "institution_acceptance_actor": True,
        }},
        "quest": {"id": "report", "title": "Bring the report", "status": "inactive",
                  "owner_id": "$patron.id", "region": "town", "objectives": ["Check the ford or the ridge and return."]},
        "nodes": [
            {"id": "choose_route", "status": "active", "deadline_world_time": DEADLINE,
             "success": {"any": [_movement("town", route) for route in ("ford", "ridge")]},
             "state": {"branch_mode": "first"}},
            *[{"id": f"return_{route}", "status": "inactive", "deadline_world_time": DEADLINE,
               "success": _movement(route, "town"), "state": {"terminal": True}} for route in ("ford", "ridge")],
        ],
        "edges": [{"from_node": "choose_route", "to_node": f"return_{route}",
                   "condition": _movement("town", route)} for route in ("ford", "ridge")],
    }
    kernel = InstitutionKernel(engine)
    with engine._write_db() as db:
        kernel.economy._set_balance_db(db, "c", "npc", "patron", "gp", 100)
        kernel.register_mission_template_db(db, "c", "report", template, condition_event_type="request_report")
        revision = engine._next_revision(db, "c")
        event = engine._insert_event(db, "c", revision, "request_report", "A report is needed", region="town")
        kernel.propose_mission_db(db, "c", MISSION, template_id="report", source_event_id=event,
                                  patron_kind="npc", patron_id="patron", currency_key="gp", amount=25,
                                  bindings={"patron": "npc:patron"}, revision=revision, when=START)
    return engine


def _turn(engine, key, capability, parameters, *, actor="hero"):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id=actor, mode="execute", idempotency_key=key,
        enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _mission(engine, action, key, *, actor="hero", **parameters):
    params = {"action": action, **parameters}
    if action != "mission_offers":
        params["mission_id"] = MISSION
    return _turn(engine, key, "institutions.interact", params, actor=actor)


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _ledger(engine, actor="hero"):
    economy = InstitutionKernel(engine).economy
    with engine._db() as db:
        balances = (economy._balance_db(db, "c", "npc", "patron", "gp"),
                    economy._balance_db(db, "c", "character", actor, "gp"))
        receipts = [tuple(row) for row in db.execute(
            """SELECT kind,amount,terminal_transition_receipt_id FROM institution_mission_settlement_receipts
                WHERE campaign_id='c' AND proposal_id=?""", (MISSION,),
        )]
        xp = db.execute("SELECT xp_award FROM institution_mission_progression_receipts WHERE campaign_id='c'").fetchall()
    return balances, receipts, [row["xp_award"] for row in xp]


def test_refusal_is_private_and_other_actor_can_accept_then_abandon(tmp_path):
    from standalone_options import local_options
    def choices():
        options = local_options(engine, engine.get_active_save_slot(), ["institutions.interact"], [], [])[0]
        return {o["parameters"]["action"] for o in options if o["capability"] == "institutions.interact"}
    path = tmp_path / "refuse.sqlite3"
    engine = _world(path)
    assert {"negotiate_mission", "accept_mission", "refuse_mission"} <= choices()
    assert _ledger(engine)[0] == (75, 0)
    refused = _result(_mission(engine, "refuse_mission", "refuse"))
    assert refused["status"] == "refused"
    assert _result(_mission(engine, "mission_offers", "hero-offers"))["missions"] == []
    rejected = _mission(engine, "accept_mission", "refused-accept")
    assert rejected["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    SaveSlotKernel(engine).bind_character(engine.get_active_save_slot()["slot_id"], "other")
    other = _result(_mission(engine, "mission_offers", "other-offers", actor="other"))["missions"]
    assert other[0]["proposal_id"] == MISSION and other[0]["negotiation_terms"] == [TERM]
    accepted = _result(_mission(engine, "accept_mission", "accept-other", actor="other"))["mission"]
    assert {"mission_status", "abandon_mission"} <= choices()
    assert {node["deadline_world_time"] for node in accepted["objective_progress"]} == {DEADLINE}
    abandoned = _result(_mission(engine, "abandon_mission", "abandon-other", actor="other"))["mission"]
    assert (abandoned["status"], abandoned["quest_status"]) == ("cancelled", "abandoned")
    assert _ledger(engine, "other") == ((100, 0), [("refunded", 25, None)], [])
    engine = WorldEngine(path)
    assert _mission(engine, "abandon_mission", "abandon-other", actor="other")["idempotent_replay"]
    assert _ledger(engine, "other") == ((100, 0), [("refunded", 25, None)], [])


def test_missed_deadline_releases_escrow_and_preserves_failure_receipt(tmp_path):
    engine = _world(tmp_path / "deadline.sqlite3")
    _result(_mission(engine, "accept_mission", "accept"))
    _result(_turn(engine, "miss", "world.advance", {"minutes": 60}))
    status = _result(_mission(engine, "mission_status", "status"))["mission"]
    assert (status["status"], status["quest_status"]) == ("cancelled", "failed")
    assert next(n for n in status["objective_progress"] if n["id"] == "choose_route")["status"] == "failed"
    balances, receipts, xp = _ledger(engine)
    assert balances == (100, 0) and xp == []
    assert len(receipts) == 1 and receipts[0][:2] == ("refunded", 25) and receipts[0][2]
    with engine._db() as db:
        kinds = {row[0] for row in db.execute("SELECT transition_kind FROM quest_transition_receipts WHERE campaign_id='c'")}
    assert {"deadline", "quest_failed"}.issubset(kinds)
    _result(_turn(engine, "wait-later", "world.advance", {"minutes": 60}))
    assert _ledger(engine) == (balances, receipts, xp)


@pytest.mark.parametrize("route", ["ford", "ridge"])
def test_negotiated_deadline_allows_both_authored_routes_and_one_payment(tmp_path, route):
    path = tmp_path / f"{route}.sqlite3"
    engine = _world(path)
    forged = _mission(engine, "negotiate_mission", "forged", term_id="not-offered")
    assert forged["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    selected = _result(_mission(engine, "negotiate_mission", "select", term_id="later"))
    assert selected["mission"]["selected_term_id"] == "later"
    assert _ledger(engine) == ((75, 0), [], [])
    engine = WorldEngine(path)
    accepted = _result(_mission(engine, "accept_mission", "accept"))["mission"]
    assert {node["deadline_world_time"] for node in accepted["objective_progress"]} == {EXTENDED}
    assert _result(_mission(engine, "mission_offers", "active"))["active_missions"] == [accepted]
    _result(_turn(engine, "out", "actor.move", {"destination": route}))
    _result(_turn(engine, "branch-boundary", "world.advance", {"minutes": 1}))
    intermediate = _result(_mission(engine, "mission_status", "outbound"))["mission"]
    nodes = {node["id"]: node["status"] for node in intermediate["objective_progress"]}
    assert nodes == {"choose_route": "completed", "return_ford": "active" if route == "ford" else "skipped",
                     "return_ridge": "active" if route == "ridge" else "skipped"}
    _result(_turn(engine, "back", "actor.move", {"destination": "town"}))
    _result(_turn(engine, "completion-boundary", "world.advance", {"minutes": 1}))
    end = _result(_mission(engine, "mission_status", "completed"))["mission"]
    assert (end["status"], end["quest_status"]) == ("paid", "completed")
    balance, receipts, xp = _ledger(engine)
    assert balance == (75, 25) and xp == [10]
    assert len(receipts) == 1 and receipts[0][:2] == ("paid", 25) and receipts[0][2]
    engine = WorldEngine(path)
    assert _turn(engine, "completion-boundary", "world.advance", {"minutes": 1})["idempotent_replay"]
    assert _ledger(engine) == (balance, receipts, xp)
