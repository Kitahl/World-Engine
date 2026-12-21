"""The generated opportunity must survive the handoff to an actual player."""
from copy import deepcopy

import pytest

from standalone_player import PlayerSession, _binding
from test_c3_site_report import generate
from test_c3_workshop_generation import _base
from test_commission_blockers import _blocked, _offer, _site
from test_spatial_setup_recovery import _setup, profile
from test_starter_workshop_loop import BUSINESS, CONFIG, NAMESPACE, SEED, _producer, generated_workshop
from world_engine.commission_setup import add_commission
from world_engine.generated_opportunities import validate_shift_funds
from world_engine.procedural import ProceduralWorldGenerator


def test_manifests_cover_worlds_without_injected_jobs_and_bad_job_links():
    plain = ProceduralWorldGenerator().generate(SEED, CONFIG, namespace=NAMESPACE)
    sites = plain["manifest"]["site_opportunities"]
    assert sites and all(not s["posted_slots"] and "no_posted_shift" in s["blockers"] for s in sites)
    assert any(s["visible_residents"] for s in sites)
    assert "employment_jobs" not in plain["payload"]["_generation"]["runtime"]
    payload = generate(SEED)["payload"]
    jobs = payload["_generation"]["runtime"]["employment_jobs"]
    validate_shift_funds(payload, jobs)
    with pytest.raises(ValueError, match="local employer"):
        validate_shift_funds(payload, jobs + jobs[:1])
    with pytest.raises(ValueError, match="local employer"):
        validate_shift_funds(payload, [dict(jobs[0], location_id=jobs[-1]["location_id"])])


def test_hidden_workshop_stock_never_creates_an_offer():
    payload = _base()
    source = _producer(payload)["location_id"]
    row = next(r for r in payload["economy_inventories"]
               if r["owner_id"] == source and r["item_id"] == f"{NAMESPACE}__item_ore")
    row.setdefault("metadata", {})["hidden"] = True
    before = deepcopy(payload)
    assert add_commission(payload, NAMESPACE, restock=True)["reason"] == "insufficient_materials"
    assert before == payload


def test_workshop_stock_hidden_after_approval_blocks_preparation(generated_workshop):
    engine, payload, turn = generated_workshop
    market, _, _ = _site(payload)
    turn("order", BUSINESS, **_offer(turn, "start", "place_commission"))
    choice = _offer(turn, "ordered", "prepare_commission")
    with engine._write_db() as db:
        changed = db.execute("""UPDATE inventories SET metadata_json='{"hidden":true}'
            WHERE campaign_id='shop' AND owner_kind='location' AND owner_id=? AND item_id=?""",
            (market["location_id"], f"{NAMESPACE}__item_ore"))
        assert changed.rowcount == 1
    _blocked(engine, payload, "hidden-material", choice)
    assert _offer(turn, "still-cancellable", "cancel_commission")


def test_generated_resident_is_selectable_and_transfer_survives_resume(profile):
    player = PlayerSession()
    state = player.new_game("River", "", "Rin", setup=_setup("forest"))
    bridge = PlayerSession(bridge=True)
    gift = next(o for o in state["options"] if o["parameters"].get("action") == "gift"
                and o["capability"] == "player.interact")
    assert gift in bridge.get_state(query=gift["label"])["options"]
    p = gift["parameters"]
    def qty(kind, owner):
        return sum(r["qty"] for r in profile.get_inventory_items(state["campaign_id"], kind, owner)
                   if r["item_id"] == p["item_id"])
    owner = ("character", state["actor_id"])
    recipient = ("npc", p["npc_id"])
    initial = qty(*owner), qty(*recipient)
    proposal = bridge.stage_turn(dict(_binding(state), capability=gift["capability"], parameters=p))
    assert player.approve(proposal["proposal_id"])["status"] == "completed"
    resumed = PlayerSession().resume(state["save_slot_id"])
    assert resumed["actor_id"] == state["actor_id"]
    assert (qty(*owner), qty(*recipient)) == (initial[0] - p["qty"], initial[1] + p["qty"])
