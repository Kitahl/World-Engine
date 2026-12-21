"""Campaigning for a petition-backed local bill."""

from test_civic_policy import _payload
from test_civic_projects import _accept_office, _civic, _options, _result, _world
from test_justice_kernel import POLICY
from test_major_warfare_connection import _select_character

from standalone_civilization import CIVIC, civilization_options
from world_engine import WorldEngine
from world_engine.justice import JusticeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


def test_campaign_requires_a_willing_local_signer(tmp_path):
    engine = _world(tmp_path)
    politics, org = PoliticsKernel(engine), OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.set_jurisdiction_db(db, "c", "town", authority_faction_id="owner", law_profile={},
                                    enforcement_capacity=1, revision=revision)
        JusticeKernel(engine)._configure_policy_db(db, "c", {"location_id": "town", "policy": POLICY}, revision)
    profile = org.get_profile("c", "owner")
    org.save_profile("c", "owner", kind=profile["kind"], visibility=profile["visibility"],
        objectives=profile["objectives"], state={**profile["state"], "civic_legislation": [
            {"id": "petition-limit", "location_id": "town", "max_restitution": 25, "requires_petition": True, "endorsements": 1},
        ]})

    _accept_office(engine)
    assert not _options(engine, "no-support-yet").get("policies")
    _select_character(engine, "other-player")
    choice, = civilization_options(engine, "c", "other-player", "town", {CIVIC})
    assert choice["parameters"]["action"] == "petition"
    filed = _result(_civic(engine, choice["parameters"], "file-petition", "other-player"))
    assert filed["status"] == "filed"
    engine = WorldEngine(tmp_path / "world.sqlite3")
    assert _civic(engine, choice["parameters"], "file-petition", "other-player")["idempotent_replay"]
    assert _civic(engine, choice["parameters"], "duplicate-petition", "other-player")["status"] != "completed"
    with engine._db() as db:
        assert JusticeKernel(engine)._policy_db(db, "c", "town")["max_restitution"] == 100
        assert db.execute("SELECT COUNT(*) FROM player_civic_petitions WHERE campaign_id='c'").fetchone()[0] == 1
    _select_character(engine, "hero")
    assert not _options(engine, "still-locked").get("policies")
    _select_character(engine, "other-player")
    engine.upsert_npc("c", "supporter", "Supporter", location="town", attitude=8)
    offer, = _options(engine, "campaign-choice", "other-player")["policies"]
    assert offer["action"] == "campaign"
    packet = _civic(engine, _payload(offer), "canvass", "other-player")
    assert _result(packet)["endorsements"] == 1
    assert _result(packet)["duration_minutes"] == 30
    assert _civic(engine, _payload(offer), "canvass", "other-player")["idempotent_replay"]
    _select_character(engine, "hero")
    bill, = _options(engine, "petition-enabled-law")["policies"]
    assert bill["action"] == "enact_law"
    _select_character(engine, "other-player")
    assert _civic(engine, _payload(bill), "unselected-office", "other-player")["status"] != "completed"
    _select_character(engine, "hero")
    assert _result(_civic(engine, _payload(bill), "vote-on-petition"))["max_restitution"] == 25
