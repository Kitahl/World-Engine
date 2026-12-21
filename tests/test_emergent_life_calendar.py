import math

import pytest

from world_engine import WorldEngine
from world_engine.life_calendar import age_at, mortality_probability
from world_engine.npc_life import NpcLifeKernel
from world_engine.organizations import OrganizationKernel


@pytest.fixture
def world(tmp_path):
    engine = WorldEngine(tmp_path / "calendar.sqlite3")
    engine.ensure_campaign("c", "Calendar", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_faction("c", "guild", "Guild")
    engine.upsert_npc("c", "worker", "Worker", location="home", faction_id="guild")
    engine.upsert_npc("c", "next", "Successor", location="home", faction_id="guild")
    return engine


def test_exact_birthday_and_legacy_approximation(world):
    before = world.save_npc_lifecycle("c", "worker", birth_year=1474, birth_date="1474-01-02")
    assert (before["age"], before["age_basis"]) == (17, "explicit_birth_date")
    world.advance_world("c", 1440, simulate=False)
    after = world.get_npc_lifecycle("c", "worker")
    assert after["age"] == 18
    # Ordinary updates cannot silently erase an already known date.
    assert world.save_npc_lifecycle("c", "worker", birth_year=1474)["birth_date"] == "1474-01-02"
    old = world.save_npc_lifecycle("c", "next", birth_year=1474)
    assert old["birth_date"] is None
    assert old["age_basis"] == "birth_year_approximation"
    reopened = WorldEngine(world.db_path)
    assert reopened.get_npc_lifecycle("c", "worker")["age"] == 18


@pytest.mark.parametrize("value", ["1473-01-01", "1493-01-01", "1474-02-30", True])
def test_invalid_date_does_not_create_lifecycle(world, value):
    with pytest.raises(ValueError):
        world.save_npc_lifecycle("c", "worker", birth_year=1474, birth_date=value)
    with pytest.raises(KeyError):
        world.get_npc_lifecycle("c", "worker")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, True])
def test_invalid_mortality_fails_before_mutation(world, value):
    with pytest.raises(ValueError):
        world.save_npc_lifecycle("c", "worker", birth_year=1474,
                                 mortality={"enabled": True, "gompertz_c": value})


def test_numerical_extremes_and_leap_birthday():
    assert mortality_probability({"gompertz_b": 1, "gompertz_c": 1e300}, 100) == 1
    assert mortality_probability({"gompertz_b": 0, "gompertz_c": 1e300}, 100) == 0
    assert mortality_probability({"makeham": 1e-20}, 100) > 0
    assert math.isclose(mortality_probability({"makeham": 1}, 1), 1 - math.exp(-1 / 365.2425))
    assert age_at(1488, "1488-02-29", "1491-02-28T00:00:00+00:00")[0] == 2
    assert age_at(1488, "1488-02-29", "1491-03-01T00:00:00+00:00")[0] == 3


def test_natural_death_releases_work_and_succeeds_private_role(world):
    life = NpcLifeKernel(world)
    life.create_job("c", "work", "labor", "Work", location_id="home")
    life.save_employment_terms("c", "work", employer_kind="faction", employer_id="guild",
                               wage_amount=0, wage_mode="completed_shift")
    life.reserve_job("c", "work", "worker")
    org = OrganizationKernel(world)
    org.save_profile("c", "guild", kind="guild")
    org.save_role("c", "guild", "master", title="PRIVATE_MASTER_CANARY", succession_enabled=True)
    for npc in ("worker", "next"):
        org.set_membership("c", "guild", "npc", npc, eligible_role_ids=["master"])
    org.assign_role("c", "guild", "master", holder_kind="npc", holder_id="worker")
    world.save_npc_lifecycle("c", "worker", birth_year=1400,
                            mortality={"enabled": True, "gompertz_b": 1, "gompertz_c": 1e300})
    result = world.advance_world("c", 1440)
    assert result["simulation"]["lifecycle"] == 1
    assert world.get_npc("c", "worker")["status"] == "dead"
    with world._db() as db:
        assert db.execute("SELECT status FROM npc_job_reservations WHERE campaign_id='c'").fetchone()[0] == "released"
        assert db.execute("SELECT holder_id FROM organization_roles WHERE campaign_id='c'").fetchone()[0] == "next"
        assert not db.execute("SELECT 1 FROM events WHERE sensitivity='PUBLIC' AND payload_json LIKE '%PRIVATE_MASTER_CANARY%'").fetchone()
