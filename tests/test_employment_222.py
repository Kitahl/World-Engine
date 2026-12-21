"""One player, one reservation and one settlement per accepted work contract."""
import pytest

from standalone_options import local_options
from test_public_player_jobs_loop import act, fixture_world
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.rules import RulesKernel

BATCH = dict(mode="piecework", input_item_id="wood", output_item_id="pegs", pieces=4, piece_rate=.5)


def _posting(e, contract, minutes=60):
    with e._write_db() as db:
        row = db.execute("SELECT metadata_json FROM npc_jobs WHERE campaign_id='c' AND id='job'").fetchone()
        meta = e._loads(row[0])
        meta["player_work_contract"] = contract
        meta["employment_terms"]["shift_minutes"] = minutes
        db.execute("UPDATE npc_jobs SET metadata_json=? WHERE campaign_id='c' AND id='job'", (e._dumps(meta),))


def _batch(tmp_path, minutes=60):
    e = fixture_world(tmp_path)
    for item in ("wood", "pegs"):
        e.save_item_def("c", item, item.title())
    e.set_inventory_item("c", "location", "town", "wood", 8)
    _posting(e, BATCH, minutes)
    return e


def _result(e, params, key):
    turn = act(e, params, key)
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _choice(e, key="jobs"):
    offer, = _result(e, {"action": "work_offers"}, key)["offers"]
    return dict(action="accept_work_terms", job_id="job", term_id=offer["term_id"])


def _ledger(e):
    k = EconomyKernel(e)
    with e._db() as db:
        assert db.execute("SELECT count(*) FROM npc_job_reservations WHERE campaign_id='c'").fetchone()[0] == 0
        return (k._balance_db(db, "c", "location", "town", "gp"),
                k._balance_db(db, "c", "character", "hero", "gp"),
                k._inventory_qty_db(db, "c", "location", "town", "wood"),
                k._inventory_qty_db(db, "c", "location", "town", "pegs"))


def test_piecework_terms_stale_denial_real_output_and_once_only_pay(tmp_path):
    e = _batch(tmp_path)
    stale = _choice(e)
    _posting(e, BATCH, 45)
    terms = _choice(e, "new")
    assert terms != stale
    slot = {"campaign_id": "c", "active_character": {"id": "hero", "location": "town"}}
    menu = local_options(e, slot, ["institutions.interact"], [], [])[0]
    assert any(o["parameters"] == terms and "4 pegs" in o["label"] for o in menu)
    before = e.get_campaign("c")
    for i, params in enumerate((stale, dict(action="work_shift", job_id="job"), dict(terms, term_id="fake"))):
        assert act(e, params, f"reject-{i}")["status"] != "completed"
    assert act(e, terms, "plan", mode="plan")["status"] == "planned"
    assert e.get_campaign("c") == before and _ledger(e) == (20, 0, 8, 0)
    result = _result(e, terms, "produce")
    assert result["applied_minutes"] == 45
    assert result["shift"]["contract"]["produced"] == 4
    assert result["shift"]["payment"]["paid"]
    e = WorldEngine(e.db_path)
    assert act(e, terms, "produce")["idempotent_replay"]
    assert _ledger(e) == (18, 2, 4, 4)


def test_apprentice_practice_and_qualification(tmp_path):
    e = fixture_world(tmp_path)
    e.upsert_npc("c", "tutor", "Kai", location="town", hp=10, max_hp=10)
    rules = RulesKernel(e)
    rules.define_object("c", "joiner", "Joiner", "other")
    _posting(e, dict(mode="apprenticeship", mentor_id="tutor", rule_object_id="joiner", required_shifts=2))
    assert _result(e, dict(action="work_offers"), "unqualified")["offers"] == []
    rules.grant_object("c", "npc", "tutor", "joiner", source="trade")
    terms = _choice(e)
    for i in (1, 2):
        shift = _result(e, terms, f"practice-{i}")["shift"]
        assert shift["contract"]["practice_shifts"] == i
        assert shift["contract"]["qualified"] == (i == 2)
        e = WorldEngine(e.db_path)
        assert act(e, terms, f"practice-{i}")["idempotent_replay"]
        with e._db() as db:
            assert db.execute("""SELECT count(*) FROM rule_actor_objects WHERE campaign_id='c'
                AND actor_kind='character' AND actor_id='hero' AND object_id='joiner'
                AND source='player_apprenticeship'""").fetchone()[0] == i - 1


@pytest.mark.parametrize("outcome", ["cancelled", "dismissed", "failed", "completed"])
def test_unfinished_contract_reopens_and_releases_capacity(tmp_path, outcome):
    e = _batch(tmp_path, 120)
    e.save_simulation_rule("c", "bell", "chance", cadence="hour", params={
        "p": 1.0, "event_type": "work_bell", "summary": "Bell", "location_id": "town",
        "payload": {"interrupts_activity": True, "visibility": "public"},
    })
    first = _result(e, _choice(e), "begin")
    assert first["shift"]["status"] == "interrupted" and first["applied_minutes"] == 60
    assert _result(e, dict(action="work_offers"), "reserved")["offers"] == []
    assert _ledger(e) == (20, 0, 8, 0)
    e = WorldEngine(e.db_path)
    if outcome == "dismissed":
        with e._write_db() as db:
            db.execute("UPDATE npc_jobs SET status='cancelled' WHERE campaign_id='c' AND id='job'")
    if outcome == "failed":
        e.set_inventory_item("c", "location", "town", "wood", 0)
    params = dict(action="cancel_work_shift" if outcome == "cancelled" else "resume_work_shift",
                  shift_id=first["shift"]["shift_id"])
    result = _result(e, params, "finish")
    assert result["shift"]["status"] == outcome
    e = WorldEngine(e.db_path)
    assert act(e, params, "finish")["idempotent_replay"]
    assert _result(e, dict(params, action="get_work_shift"), "read")["shift"]["status"] == outcome
    assert _ledger(e) == ((18, 2, 4, 4) if outcome == "completed" else (20, 0, 0 if outcome == "failed" else 8, 0))
    with e._db() as db:
        assert not db.execute("SELECT 1 FROM player_job_shifts WHERE status IN ('active','interrupted')").fetchone()
