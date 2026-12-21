"""Desktop interaction guidance uses only current, actor-scoped terms."""

import json

import pytest

from standalone_player import PlayerError, PlayerSession, _binding
from standalone_presentation import choice_details, choice_text, public_choice, receipt_text
from test_commission_delivery import _desktop
from test_public_crime_reporting import _world as crime_world
from test_public_player_object_interactions import _world as object_world
from world_engine.economy import EconomyKernel
from world_engine.world_systems import WorldSystemsKernel


CAP = "player.interact"


def _option(label, action, **params):
    return dict(label=label, capability=CAP, parameters=dict(action=action, **params))


def _stage(bridge, scene, option):
    return bridge.stage_turn({**_binding(scene), "capability": CAP, "parameters": option["parameters"]})


def test_local_object_options_and_receipts_keep_the_actor_scope(tmp_path, monkeypatch):
    _, engine, _ = object_world(tmp_path, monkeypatch)
    local, state = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    pending = _stage(bridge, state, _option("Look around", "options"))
    assert receipt_text(bridge.get_receipt(pending["proposal_id"])).startswith("Proposal awaiting approval")

    seen = local.approve(pending["proposal_id"])
    assert bridge.get_receipt(pending["proposal_id"]) == seen
    assert seen["status"] == "completed" and seen["minutes"] == 0
    crate, = seen["result"]["objects"]
    assert crate["id"] == "crate" and "open" in crate["operations"] and not crate["is_open"]
    assert all(secret not in json.dumps(seen) for secret in ("private_author_note", "hidden_crate", "far_crate"))

    offer = _option("Open crate", "open", object_id=crate["id"])
    choice = public_choice(engine, "c", "hero", offer, offer["parameters"])
    details = choice_details(choice)
    assert details["target"] == "Open crate" and details["time"] == "1 min"
    assert details["cost"] == "No direct item or coin cost"
    assert "within reach" in details["prerequisites"] and "already" in details["risk"]
    assert "Inspect what changed" in choice_text(choice, pending=True)
    before = bridge.get_state()
    attempted = _stage(bridge, before, choice)
    opened = local.approve(attempted["proposal_id"])
    assert opened["status"] == "completed" and opened["minutes"] == 1 and opened["result"]["object"]["is_open"]
    with pytest.raises(PlayerError, match="Refresh the scene"):
        _stage(bridge, before, choice)

    summaries = []
    for target in ("hidden_crate", "far_crate", "missing_crate"):
        unavailable = _option("Open a crate", "open", object_id=target)
        public = public_choice(engine, "c", "hero", unavailable, unavailable["parameters"])
        summaries.append(choice_details(public))
        assert target not in choice_text(public)
    assert summaries[0] == summaries[1] == summaries[2]
    assert summaries[0]["time"] == "Not quoted" and "Refresh" in summaries[0]["next_step"]
    assert summaries[0]["cost"] == "Not quoted"


def test_bounty_review_tracks_public_funding_without_disclosing_the_treasury(tmp_path):
    from test_public_crime_reporting import _turn

    engine = crime_world(tmp_path)
    claim = _option("Claim bounty", "claim_bounty", crime_id="seen-theft")

    def terms():
        return choice_details(public_choice(engine, "c", "hero", claim, claim["parameters"]))

    assert terms()["cost"] == "Not quoted"
    for action in ("report_crime", "investigate_crime"):
        params = {"action": action, "crime_id": "seen-theft"}
        assert _turn(engine, params, action)["status"] == "completed"
    before = engine.get_campaign("c")
    assert terms()["cost"] == "Receive 10 gp if the claim succeeds"
    assert terms()["time"] == "5 min" and "20 gp" not in str(terms())
    assert engine.get_campaign("c") == before
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "location", "town", "gp", 1)
    assert terms()["cost"] == "Not quoted"
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "location", "town", "gp", 20)
    result = _turn(engine, claim["parameters"], "claim")
    assert result["steps"][0]["result"]["bounty"] == 10
    assert terms()["cost"] == "Not quoted"


def test_lodging_quote_witness_report_and_failed_interaction(tmp_path, monkeypatch):
    engine = crime_world(tmp_path)
    engine.save_item_def("c", "apple", "Apple")
    engine.set_inventory_item("c", "character", "hero", "apple", 2)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 2)
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": "unseen-case", "offender_kind": "npc", "offender_id": "thief",
        "jurisdiction": "town", "offense": "unseen-canary", "severity": 1, "evidence": 1,
        "witnesses": [],
    })
    WorldSystemsKernel(engine).save_service(
        "c", "inn", "town", "lodging", "The Inn", state={
            "visibility": "public", "active": True,
            "lodging": {"price": 2, "currency_key": "gp", "capacity": 1, "duration_minutes": 60,
                        "credit_owner": {"kind": "location", "id": "town"}, "reservations": []},
        },
    )
    local, state = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    (lodging,) = [choice for choice in state["options"] if choice["capability"] == CAP
                  and choice["parameters"]["action"] == "rent_lodging"]
    details = choice_details(lodging)
    assert details["target"] == "The Inn" and details["time"] == "60 min" and details["cost"] == "2 gp"

    read = local.approve(_stage(bridge, state, _option("Look around", "options"))["proposal_id"])
    incident, = read["result"]["reportable_crimes"]
    assert incident == {"id": "seen-theft", "offense": "theft", "status": "open"}
    assert read["result"]["transferable_items"] == [{"item_id": "apple", "name": "Apple", "available": 2}]
    assert "unseen-case" not in json.dumps(read) and "unseen-canary" not in json.dumps(read)
    report = _option("Report theft", "report_crime", crime_id=incident["id"])
    quoted = public_choice(engine, "c", "hero", report, report["parameters"])
    assert choice_details(quoted)["time"] == "5 min" and "witnessed" in choice_text(quoted)
    receipt = local.approve(_stage(bridge, bridge.get_state(), quoted)["proposal_id"])
    assert receipt["result"]["status"] == "reported" and receipt["minutes"] == 5
    read = local.approve(_stage(bridge, bridge.get_state(), _option("Look around", "options"))["proposal_id"])
    assert read["result"]["justice_actions"] == [
        {"crime_id": "seen-theft", "offense": "theft", "action": "investigate_crime"}
    ]

    unavailable = _option("Rent a bed", "rent_lodging", service_id="missing-bed")
    failed = local.approve(_stage(bridge, bridge.get_state(), unavailable)["proposal_id"])
    assert failed["status"] in {"failed", "rejected"} and "refresh" in receipt_text(failed).lower()
    assert not failed.get("result") and "Bed reserved" not in receipt_text(failed)

    gift = _option("Give Apple to Thief", "gift", item_id="apple", npc_id="thief", qty=1)
    quoted = public_choice(engine, "c", "hero", gift, gift["parameters"])
    terms = choice_details(quoted)
    assert terms["cost"] == "Give 1 from inventory" and terms["time"] == "1 min"
    transferred = local.approve(_stage(bridge, bridge.get_state(), quoted)["proposal_id"])
    assert transferred["result"]["qty"] == 1 and "appreciated your gift" in receipt_text(transferred)


def test_unknown_terms_are_not_inferred_from_input_fields():
    unquoted = _option("Rent a bed · The Inn · 199 gold", "rent_lodging", service_id="private-canary")
    assert choice_details(unquoted)["cost"] == "Not quoted" and choice_details(unquoted)["time"] == "Not quoted"
    gift = _option("Give Apples to Alex", "gift", item_id="private-canary", npc_id="npc", qty=999)
    assert choice_details(gift)["cost"] == "Not quoted"
    assert "private-canary" not in choice_text(gift) and "999" not in choice_text(gift)
