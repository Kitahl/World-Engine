"""Named residents keep their authored roles when the town needs a provider."""

import json

import pytest

from standalone_player import PlayerSession
from test_generated_local_services import CONFIG, SETTING
from test_living_expansion_bootstrap import source_payload
from test_spatial_setup_recovery import profile
from world_engine.procedural import _location_supports_lodging, _npc_provider_roles


@pytest.mark.parametrize(("description", "roles"), [
    ("The market guard. Not a merchant.", set()),
    ("A caravan guard who escorts a trader to the tavern.", set()),
    ("The innkeeper's daughter.", set()),
    ("A retired merchant and former innkeeper.", set()),
    ("The marketer teaches trading history.", set()),
    ("A merchant marine veteran.", set()),
    ("A guard, not a trader or innkeeper.", set()),
    ("A caravan trader who handles market goods.", {"market"}),
    ("The village innkeeper.", {"lodging"}),
    ("A roadhouse keeper and shopkeeper.", {"market", "lodging"}),
    ("An innkeeper, not a merchant.", {"lodging"}),
])
def test_roles_describe_the_resident(description, roles):
    assert _npc_provider_roles({"description": description}) == roles


def test_declared_provider_roles_survive_incidental_text():
    npc = {"description": "A guard at the market.", "stats": {"provider_roles": ["lodging"]}}
    assert _npc_provider_roles(npc) == {"lodging"}


@pytest.mark.parametrize(("name", "description", "expected"), [
    ("Pinnacle Cave", "A deserted cave.", False),
    ("Old Ford", "A village without an inn.", False),
    ("Willow", "A quiet settlement.", True),
    ("Lantern Inn", "A roadside stop.", True),
])
def test_lodging_requires_a_site_or_settlement(name, description, expected):
    assert _location_supports_lodging({"name": name, "description": description}) is expected


@pytest.mark.parametrize(("description", "operator"), [
    ("The market guard. Not a merchant.", "roles__npc_provider_01"),
    ("A caravan trader who handles market goods.", "roles__npc_01"),
])
def test_custom_market_and_favor_use_the_same_eligible_operator(profile, description, operator):
    residents = [{"name": "Edda Rook", "description": description},
                 {"name": "Harl Kest", "description": "An innkeeper."}]
    setup = dict(seed="service-seed", namespace="roles", config=CONFIG,
                 setting=dict(SETTING, npcs=residents), enable_institution_favor=True)
    scene = PlayerSession().new_game("Thornwake", "", "Rin", setup=setup)
    cid = scene["campaign_id"]
    payload = json.loads(source_payload(profile, cid))
    assert payload["world_bible"]["setting_spec"]["npcs"] == residents
    assert profile.get_npc(cid, "roles__npc_01")["name"] == "Edda Rook"
    favor, = payload["institution_favor_setups"]
    assert favor["operator_npc_id"] == favor["beneficiary_npc_id"] == operator
    with profile._db() as db:
        market = db.execute("SELECT state_json FROM economy_markets WHERE campaign_id=? AND id=?",
                            (cid, favor["market_id"])).fetchone()
        assert json.loads(market[0])["provider_npc_id"] == operator
        role = db.execute("SELECT holder_id FROM organization_roles WHERE campaign_id=? AND id=?",
                          (cid, favor["role_id"])).fetchone()
        assert role["holder_id"] == operator
        request, = db.execute("SELECT actor_id,target_id FROM events WHERE campaign_id=? "
                              "AND event_type='institution_favor_requested'", (cid,))
        assert tuple(request) == (operator, operator)
        lodging = db.execute("SELECT operator_id FROM town_services WHERE campaign_id=? AND id=?",
                             (cid, "roles__lodging_02")).fetchone()
        assert lodging["operator_id"] == "roles__npc_02"
