"""Civic targets stay public and eligible between discovery and write."""
import pytest

from standalone_organization_offers import organization_receipt
from test_player_organization_civics import _qty, _world as donation_world
from test_player_organization_objectives import _world as objective_world
from test_player_organization_resources_public_domain import _bind, _policy, _world as group_world
from world_engine.action_errors import ActionContractError
from world_engine.player_organization_civics import ORGANIZATION_CIVIC_PROVIDER, PlayerOrganizationCivicError
from world_engine.player_organizations import MAX_GROUP_MEMBERS, PlayerOrganizationError
from world_engine.public_action_providers import ORGANIZATIONS_PROVIDER
from world_engine.simulation import SimulationKernel


def _resolve(engine, params, actor="hero", provider=ORGANIZATIONS_PROVIDER):
    return provider.reference_resolver(engine, "c", "character", actor, params)


def _dispatch(kernel, params, key=None, actor="hero"):
    payload = dict(params)
    if key:
        payload["_server_execution_key"] = key
    return kernel.dispatch("c", actor_kind="character", actor_id=actor, payload=payload)


def test_join_rechecks_total_capacity_including_private_members(tmp_path):
    engine, kernel, fid = group_world(tmp_path / "full.db")
    _bind(engine, "outsider")
    join = dict(action="join", faction_id=fid)
    assert _resolve(engine, join, "outsider") == join
    # Fill the last places after the request was resolved.
    with engine._write_db() as db:
        db.executemany(
            """INSERT INTO organization_memberships
               (campaign_id,faction_id,actor_kind,actor_id,visibility,joined_world_time,updated_at)
               SELECT campaign_id,faction_id,'npc',?,'private',joined_world_time,updated_at
               FROM organization_memberships WHERE campaign_id='c' AND faction_id=?
                 AND actor_kind='character' AND actor_id='hero'""",
            [(f"member-{i}", fid) for i in range(MAX_GROUP_MEMBERS - 2)],
        )
    before = engine.get_campaign("c")
    with pytest.raises(PlayerOrganizationError, match="member limit"):
        _resolve(engine, join, "outsider")
    with pytest.raises(PlayerOrganizationError, match="member limit"):
        _dispatch(kernel, join, "last-place", "outsider")
    with engine._db() as db:
        assert kernel._member_count_db(db, "c", fid) == MAX_GROUP_MEMBERS
    assert engine.get_campaign("c") == before


def test_private_character_membership_cannot_be_named_or_receive_a_grant(tmp_path):
    engine, kernel, fid = group_world(tmp_path / "private.db")
    _policy(kernel, fid)
    engine.set_inventory_item("c", "faction", fid, "apple", 2)
    grant = dict(action="grant_item", faction_id=fid, member_id="friend", item_id="apple", qty=1)
    assert _resolve(engine, grant) == grant
    with engine._write_db() as db:
        db.execute("""UPDATE organization_memberships SET visibility='private'
                      WHERE campaign_id='c' AND faction_id=? AND actor_id='friend'""", (fid,))
    before = engine.get_campaign("c")
    roster = _dispatch(kernel, dict(action="members", faction_id=fid))
    assert [m["actor_id"] for m in roster["members"]] == ["hero"]
    detail = {}
    summary = organization_receipt("", detail, roster)
    assert detail == {"member_count": 2}
    assert "friend" not in str((roster, summary, detail)).lower()
    with pytest.raises(PermissionError, match="another member"):
        _dispatch(kernel, dict(grant, member_id="hero"), "self-grant")
    for member in ("friend", "outsider", "missing"):
        for params in (dict(grant, member_id=member),
                       dict(action="grant_money", faction_id=fid, member_id=member, currency_key="gp", amount=1)):
            with pytest.raises(PermissionError, match="not an active member"):
                _resolve(engine, params)
            with pytest.raises(PermissionError, match="not an active member"):
                _dispatch(kernel, params, "refused-grant")
    assert engine.get_campaign("c") == before


def test_private_npc_role_cannot_be_disclosed_reassigned_or_invited(tmp_path):
    engine, kernel, fid = objective_world(tmp_path / "roles.db")
    request = dict(action="objective_options", faction_id=fid, role_id="steward")
    assert _dispatch(kernel, request)["role"]["holder_id"] == "worker"
    with engine._write_db() as db:
        db.execute("""UPDATE organization_memberships SET visibility='private'
                      WHERE campaign_id='c' AND faction_id=? AND actor_kind='npc' AND actor_id='worker'""", (fid,))
    before = engine.get_campaign("c")
    assert "worker" not in str(_dispatch(kernel, dict(action="members", faction_id=fid))).lower()
    options = _dispatch(kernel, request)
    assert options["role"]["holder_id"] is None and options["options"] == []
    for action in ("invite", "step_down", "assign_role"):
        params = dict(action=action, faction_id=fid, npc_id="worker")
        if action == "assign_role":
            params["role_id"] = "steward"
        with pytest.raises((PlayerOrganizationError, PermissionError)):
            _resolve(engine, params)
        with pytest.raises((PlayerOrganizationError, PermissionError)):
            _dispatch(kernel, params, "refused-role")
    assert engine.get_campaign("c") == before


def test_private_stock_is_neither_offered_nor_transferable(tmp_path):
    engine, kernel, fid = group_world(tmp_path / "stock.db")
    _policy(kernel, fid)
    for item, definition, stock in (("hidden-def", {"hidden": True}, {}),
                                    ("hidden-stock", {}, {"visibility": "private"})):
        engine.save_item_def("c", item, item, metadata=definition)
        for kind, owner in (("faction", fid), ("character", "hero")):
            engine.set_inventory_item("c", kind, owner, item, 1, metadata=stock)
    engine.set_inventory_item("c", "faction", fid, "apple", 1)
    before = engine.get_campaign("c")
    status = _dispatch(kernel, dict(action="resource_status", faction_id=fid))
    assert status["resources"]["item_store"] == [{"item_id": "apple", "qty": 1}]
    for item in ("hidden-def", "hidden-stock", "missing"):
        for action in ("contribute_item", "grant_item"):
            params = dict(action=action, faction_id=fid, item_id=item, qty=1)
            if action == "grant_item":
                params["member_id"] = "friend"
            with pytest.raises(PlayerOrganizationError, match="item is unavailable"):
                _resolve(engine, params)
            with pytest.raises(PlayerOrganizationError, match="item is unavailable"):
                _dispatch(kernel, params, "hidden-stock")
    assert engine.get_campaign("c") == before


def test_donation_rejects_hidden_or_missing_stock_and_rolls_back_late_change(tmp_path, monkeypatch):
    engine, civic, fid = donation_world(tmp_path / "donate.db")
    for item, definition, stock in (("hidden-def", {"hidden": True}, {}),
                                    ("hidden-stock", {}, {"visibility": "private"})):
        engine.save_item_def("c", item, item, metadata=definition)
        engine.set_inventory_item("c", "faction", fid, item, 1, metadata=stock)
    before = engine.get_campaign("c")
    donation = dict(action="donate_item", faction_id=fid, item_id="timber", qty=1)
    for item in ("hidden-def", "hidden-stock", "missing"):
        params = dict(donation, item_id=item)
        with pytest.raises(ActionContractError) as error:
            _resolve(engine, params, provider=ORGANIZATION_CIVIC_PROVIDER)
        assert error.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
        with pytest.raises(PlayerOrganizationCivicError, match="item is unavailable"):
            _dispatch(civic, params, "donate")
    assert _resolve(engine, donation, provider=ORGANIZATION_CIVIC_PROVIDER) == donation
    advance = SimulationKernel.advance_db

    def hide_after_advance(self, db, campaign_id, minutes, **kwargs):
        result = advance(self, db, campaign_id, minutes, **kwargs)
        db.execute("""UPDATE inventories SET metadata_json='{"hidden":true}'
                      WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND item_id='timber'""",
                   (campaign_id, fid))
        return result

    with monkeypatch.context() as guard:
        guard.setattr(SimulationKernel, "advance_db", hide_after_advance)
        with pytest.raises(PlayerOrganizationCivicError, match="item is unavailable"):
            _dispatch(civic, donation, "donate")
    assert engine.get_campaign("c") == before
    assert (_qty(engine, "faction", fid), _qty(engine, "location", "town")) == (8, 0)
    with engine._db() as db:
        assert not db.execute("SELECT 1 FROM player_organization_civic_commands WHERE campaign_id='c'").fetchone()
    receipt = _dispatch(civic, donation, "donate")
    assert _dispatch(civic, donation, "donate") == receipt
    assert (_qty(engine, "faction", fid), _qty(engine, "location", "town")) == (7, 1)
