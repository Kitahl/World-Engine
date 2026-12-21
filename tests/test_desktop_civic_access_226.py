"""Exercise offers actually returned to the controlled desktop character."""
from datetime import timedelta

from standalone_civilization import CIVIC, OFFICE, WARFARE, civilization_options
from standalone_organization_offers import GROUP
from test_civic_projects import _ledger, _world as town_world
from test_desktop_civic_and_hiring import approve, session
from test_gatherings_223 import EVENTS, _circle, _guest
from test_justice_kernel import POLICY
from test_player_organization_civics import _qty as timber, _world as civic_world
from test_player_organization_objectives import _world as objectives_world
from test_player_organization_resources_public_domain import _balance, _bind, _qty, _world as resources_world
from test_player_organization_supply_controls import _target, _turn, _world as supply_world
from test_player_organizations import _world as group_world
from test_state_formation import _polity_scope, _time
from test_warfare_logistics import _campaign
from world_engine.justice import JusticeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


def _actions(player, cap=GROUP):
    return [row["parameters"] for row in player.get_state()["options"] if row["capability"] == cap]


def _switch(engine, player, actor):
    _bind(engine, actor)
    player.resume(engine.get_active_save_slot()["slot_id"])


def test_new_circle_and_public_membership(tmp_path, monkeypatch):
    engine, _ = group_world(tmp_path / "group.db")
    engine.upsert_npc("c", "secret", "Secret", hp=8, max_hp=8, location="town", stats={"hidden": True})
    player = session(engine, tmp_path, monkeypatch)
    before = engine.get_campaign("c")
    approve(player, GROUP, action="options")
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    approve(player, GROUP, action="form")
    offers = _actions(player)
    assert {p["npc_id"] for p in offers if p["action"] == "invite"} == {"willing", "unwilling", "generated"}
    assert not any(p["action"] in {"join", "leave", "assign_role", "step_down"} for p in offers)
    assert not civilization_options(engine, "c", "friend", "town", {GROUP})
    assert not civilization_options(engine, "c", "hero", "far", {GROUP})
    approve(player, GROUP, action="set_rules")
    assert not any(p["action"] == "set_rules" for p in _actions(player))
    _switch(engine, player, "friend")
    approve(player, GROUP, action="join")
    approve(player, GROUP, action="members")
    assert not any(p["action"] in {"invite", "disband", "set_resource_policy"} for p in _actions(player))
    approve(player, GROUP, action="leave")
    _switch(engine, player, "hero")
    approve(player, GROUP, action="disband")
    assert not any("faction_id" in p for p in _actions(player))


def test_refusal_cooldown_and_leadership_handoff(tmp_path, monkeypatch):
    engine, _ = group_world(tmp_path / "handoff.db")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, GROUP, action="form")
    approve(player, GROUP, action="invite", npc_id="unwilling")
    assert not any(p.get("npc_id") == "unwilling" for p in _actions(player))
    approve(player, GROUP, action="invite", npc_id="willing")
    approve(player, GROUP, action="create_role")
    approve(player, GROUP, action="assign_role", npc_id="willing")
    approve(player, GROUP, action="step_down", npc_id="willing")
    assert {p["action"] for p in _actions(player)}.isdisjoint({"assign_role", "invite", "step_down", "disband"})


def test_member_contributions_and_leader_grants(tmp_path, monkeypatch):
    engine, _, fid = resources_world(tmp_path / "resources.db")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, GROUP, action="set_resource_policy")
    _switch(engine, player, "friend")
    approve(player, GROUP, action="resource_status")
    approve(player, GROUP, action="contribute_money")
    approve(player, GROUP, action="contribute_item")
    approve(player, GROUP, action="contribute_labor")
    assert (_balance(engine, "faction", fid), _qty(engine, "faction", fid)) == (1, 1)
    _switch(engine, player, "hero")
    assert not any(p["action"] == "disband" for p in _actions(player))
    approve(player, GROUP, action="grant_money", member_id="friend")
    approve(player, GROUP, action="grant_item", member_id="friend")
    assert (_balance(engine, "character", "friend"), _qty(engine, "character", "friend")) == (100, 8)
    assert not any(p["action"].startswith("grant_") for p in _actions(player))


def test_existing_supply_target_only(tmp_path, monkeypatch):
    engine, fid = supply_world(tmp_path / "supply.db")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, GROUP, action="supply_status", faction_id=fid)
    approve(player, GROUP, action="supply_pause", target_id="guild-rations")
    assert not _target(engine)["enabled"]
    approve(player, GROUP, action="supply_resume", target_id="guild-rations")
    assert _target(engine)["enabled"]


def test_delegate_and_withdraw_only_provider_objective(tmp_path, monkeypatch):
    engine, _, fid = objectives_world(tmp_path / "work.db")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, GROUP, action="objective_options", role_id="steward")
    approve(player, GROUP, action="delegate_objective", faction_id=fid)
    approve(player, GROUP, action="objective_status")
    approve(player, GROUP, action="withdraw_objective", faction_id=fid)
    assert not any(p["action"] == "withdraw_objective" for p in _actions(player))


def test_consent_and_host_funds(tmp_path, monkeypatch):
    engine, kernel, fid = _circle(tmp_path)
    player = session(engine, tmp_path, monkeypatch)
    assert not any(p["action"].startswith("hold_") for p in _actions(player))
    _guest(engine, kernel, fid)
    player.refresh()
    for kind in EVENTS:
        approve(player, GROUP, action="hold_" + kind, faction_id=fid)
    assert _balance(engine, "character", "hero") == 0


def test_donations_to_current_settlement(tmp_path, monkeypatch):
    engine, _, fid = civic_world(tmp_path / "donations.db")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, CIVIC, action="options")
    approve(player, CIVIC, action="donate_money")
    approve(player, CIVIC, action="donate_item")
    assert (_balance(engine, "faction", fid), timber(engine, "faction", fid)) == (29, 7)
    assert (_balance(engine, "location", "town"), timber(engine, "location", "town")) == (1, 1)


def test_military_command_and_order(tmp_path, monkeypatch):
    engine = _campaign(tmp_path)
    player = session(engine, tmp_path, monkeypatch)
    approve(player, WARFARE, action="options")
    approve(player, WARFARE, action="release_command")
    assert not any(p["action"] == "issue_order" for p in _actions(player, WARFARE))
    approve(player, WARFARE, action="take_command")
    approve(player, WARFARE, action="issue_order")
    assert any("First Crew" in line for line in player.get_state()["production"])


def test_office_project_and_public_campaign(tmp_path, monkeypatch):
    engine = town_world(tmp_path)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_jurisdiction_db(
            db, "c", "town", authority_faction_id="owner", law_profile={},
            enforcement_capacity=1, revision=revision)
        JusticeKernel(engine)._configure_policy_db(db, "c", {"location_id": "town", "policy": POLICY}, revision)
    org = OrganizationKernel(engine)
    profile = org.get_profile("c", "owner")
    org.save_profile("c", "owner", kind=profile["kind"], visibility=profile["visibility"],
                     objectives=profile["objectives"], state={**profile["state"], "civic_legislation": [
                         {"id": "petition-limit", "location_id": "town", "max_restitution": 25,
                          "requires_petition": True, "endorsements": 1},
                     ]})
    player = session(engine, tmp_path, monkeypatch)
    approve(player, OFFICE, action="options")
    assert not any(p["action"] == "approve_project" for p in _actions(player, CIVIC))
    approve(player, OFFICE, action="respond", response="accept")
    approve(player, CIVIC, action="approve_project")
    assert _ledger(engine) == (95, 18, 1, 3)
    _switch(engine, player, "other-player")
    approve(player, CIVIC, action="petition")
    assert not any(p["action"] in {"campaign", "enact_law"} for p in _actions(player, CIVIC))
    engine.upsert_npc("c", "supporter", "Supporter", location="town", attitude=8)
    player.refresh()
    approve(player, CIVIC, action="campaign")
    _switch(engine, player, "hero")
    approve(player, CIVIC, action="enact_law")
    with engine._db() as db:
        assert JusticeKernel(engine)._policy_db(db, "c", "town")["max_restitution"] == 25


def test_state_diplomacy_and_rivalry(tmp_path, monkeypatch):
    engine = town_world(tmp_path)
    _polity_scope(engine, "frontier", sponsor="owner")
    _polity_scope(engine, "patron")
    player = session(engine, tmp_path, monkeypatch)
    approve(player, OFFICE, action="respond", response="accept")
    approve(player, CIVIC, action="establish_state")
    assert _balance(engine, "faction", "owner") == 96
    politics = PoliticsKernel(engine)
    when = _time(engine)
    ending = (when + timedelta(days=5)).isoformat()
    with engine._write_db() as db:
        stamp = {"revision": engine._next_revision(db, "c"), "when": when}
        politics.create_proposal_db(
            db, "c", "dependency-offer", proposer_faction_id="patron", recipient_faction_id="owner",
            proposal_type="dependency", visibility="public", terms={
                "end_world_time": ending,
                "clauses": [{"type": "protected_dependency", "terms": {
                    "dependent_faction_id": "owner", "patron_faction_id": "patron"}}],
                "obligations": [{"obligation_type": "tribute", "debtor_faction_id": "owner",
                                 "beneficiary_faction_id": "patron", "resource_kind": "currency",
                                 "resource_key": "gp", "amount": 7, "due_world_time": ending}],
            }, **stamp)
        politics.add_grievance_db(
            db, "c", "frontier-rivalry", aggrieved_faction_id="owner", against_faction_id="frontier",
            grievance_type="regional_competition", severity=0.7, source_kind="regional",
            source_id="frontier-seat", visibility="public", **stamp)
        politics.create_proposal_db(
            db, "c", "trade-offer", proposer_faction_id="other", recipient_faction_id="owner",
            proposal_type="trade", visibility="private", terms={
                "name": "private-proposal-canary", "obligations": [{
                    "obligation_type": "payment", "debtor_faction_id": "other",
                    "beneficiary_faction_id": "owner", "resource_kind": "currency",
                    "resource_key": "gp", "amount": 5, "due_world_time": ending,
                }]}, **stamp)
    player.refresh()
    approve(player, CIVIC, action="accept_dependency")
    approve(player, CIVIC, action="recognize_rivalry")
    assert _balance(engine, "faction", "owner") == 89
    choices = player.get_state()["options"]
    assert "private-proposal-canary" not in str(choices)
    trade = next(o for o in choices if o["capability"] == CIVIC and o["label"].startswith("Accept")
                 and "5 gp" in o["label"])
    approve(player, CIVIC, **trade["parameters"])


def test_read_projection_and_hidden_targets(tmp_path):
    from standalone_player import _public_outcome
    from standalone_receipts import present
    from test_player_organization_resources_public_domain import _policy

    engine, kernel, fid = resources_world(tmp_path / "privacy.db")
    _policy(kernel, fid)
    for item, definition, stock in (("hidden-item", {"hidden": True}, {}),
                                    ("hidden-stack", {}, {"visibility": "private"})):
        engine.save_item_def("c", item, item, metadata=definition)
        engine.set_inventory_item("c", "character", "hero", item, 1, metadata=stock)
        engine.set_inventory_item("c", "faction", fid, item, 1, metadata=stock)
    engine.set_inventory_item("c", "faction", fid, "apple", 1)
    with engine._write_db() as db:
        db.execute("""UPDATE organization_memberships SET visibility='private'
                      WHERE campaign_id='c' AND faction_id=? AND actor_id='friend'""", (fid,))
    before = engine.get_campaign("c")
    choices = civilization_options(engine, "c", "hero", "town", {GROUP})
    assert not any(c["parameters"]["action"].startswith("grant_") for c in choices)
    assert "hidden-item" not in str(choices) and "hidden-stack" not in str(choices)
    for action in ("members", "resource_status"):
        params = {"action": action, "faction_id": fid}
        raw = kernel.dispatch("c", actor_kind="character", actor_id="hero", payload=params)
        summary, _, detail = present(
            {"capability": GROUP, "parameters": params}, {"result": raw}, {"status": "completed"}, _public_outcome)
        assert "hidden" not in str((summary, detail)) and "Friend" not in str((summary, detail))
        if action == "members":
            assert detail["member_count"] == 2
        else:
            assert detail["available_labor_minutes"] == 0
    assert before == engine.get_campaign("c")


def test_no_supply_pause_in_transit(tmp_path):
    engine, _ = supply_world(tmp_path / "transit.db")
    assert _turn(engine, {"minutes": 60}, "ship", capability="world.advance")["status"] == "completed"
    options = civilization_options(engine, "c", "hero", "source", {GROUP})
    actions = {o["parameters"]["action"] for o in options}
    assert "supply_status" in actions and "supply_pause" not in actions
