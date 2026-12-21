"""Exercise starter promises after spatial replacement and resource transfers."""

import pytest
from fastapi.testclient import TestClient

import app as api
import standalone_player
from test_spatial_setup_recovery import _setup, profile
from world_engine import spatial
from world_engine.generated_opportunities import StartUnavailable, site_opportunities
from world_engine.procedural import ProceduralWorldGenerator as G
from world_engine.living_defaults import new_game_demographics, new_game_employment
from world_engine.civilization_defaults import new_game_civilization
from world_engine.item_defaults import new_game_items
from world_engine.survival_defaults import new_game_survival
from world_engine.business_setup import new_game_starter_business
from world_engine.institution_mission_setup import new_game_institution_favor
from world_engine.crop_lifecycle import new_game_starter_farm


def start(count=3, seed="c3-gate", **kw):
    args = dict(
        namespace="town",
        spatial_spec={"mode": "original"},
        demographic_profile=new_game_demographics(),
        employment_profile=new_game_employment(),
        civilization_profile=new_game_civilization(),
        item_management_profile=new_game_items(),
        survival_profile=new_game_survival(),
        starter_farm_profile=new_game_starter_farm(),
        starter_business_profile=new_game_starter_business(),
        institution_favor_profile=new_game_institution_favor(),
        wildlife_stock_profile="wild_game_v1",
    )
    args.update(kw)
    return G().generate(
        seed,
        dict(
            location_count=count,
            faction_count=4,
            npcs_per_faction=3,
            resource_count=10,
            quest_count=4,
        ),
        **args,
    )


@pytest.mark.parametrize("count", [3, 6, 20])
def test_starter_network_and_services(count):
    world = start(count)
    p = world["payload"]
    roads = {(r["from_id"], r["to_id"]): r["travel_hours"] for r in p["location_links"]}
    roads.update(
        {
            (r["to_id"], r["from_id"]): r["travel_hours"]
            for r in p["location_links"]
            if r["bidirectional"]
        }
    )
    for route in p["economy_routes"]:
        assert (
            route["travel_hours"]
            == roads[route["from_location_id"], route["to_location_id"]]
        )
    assert len(
        [
            s
            for s in p["economy_supply_links"]
            if s["item_id"].endswith("__item_provisions")
        ]
    ) == len(roads)
    sites = world["manifest"]["site_opportunities"]
    assert len(sites) == count
    for site in sites:
        assert (
            site["free_route"]
            and site["staffed_markets"] == 1
            and site["staffed_lodging"] == 1
        )
        assert site["posted_slots"] > 0
        assert site["stocked_listings"] == site["demanded_listings"] > 0


def test_final_road_direction_is_authoritative(monkeypatch):
    build = spatial.build_original_world

    def directed(*args, **kw):
        result = build(*args, **kw)
        last = result["location_links"][-1]
        last.update(bidirectional=False, travel_hours=35.75)
        return result

    monkeypatch.setattr(spatial, "build_original_world", directed)
    p = start()["payload"]
    last = p["location_links"][-1]
    assert [
        r["travel_hours"]
        for r in p["economy_routes"]
        if (r["from_location_id"], r["to_location_id"])
        == (last["from_id"], last["to_id"])
    ] == [35.75]
    assert not any(
        (r["from_location_id"], r["to_location_id"]) == (last["to_id"], last["from_id"])
        for r in p["economy_routes"]
    )


@pytest.fixture(scope="module")
def package():
    return start()["payload"]


@pytest.mark.parametrize(
    "failure,reason",
    [
        ("operator", "staffing"),
        ("inn", "staffing"),
        ("food", "supplies"),
        ("water", "supplies"),
        ("market", "supplies"),
        ("farm", "supplies"),
        ("reward", "supplies"),
        ("wildlife", "supplies"),
        ("work", "employment"),
        ("road", "routes"),
    ],
)
def test_final_prerequisites_reject_damage_without_repair(package, failure, reason):
    from copy import deepcopy

    p = deepcopy(package)
    jobs = p["_generation"]["runtime"]["employment_jobs"]
    if failure == "operator":
        p["economy_markets"][-1]["state"]["provider_npc_id"] = "PRIVATE"
    elif failure == "inn":
        p["town_services"][-1]["operator_id"] = "PRIVATE"
    elif failure in ("food", "water"):
        item = "town__item_water" if failure == "water" else "town__item_provisions"
        next(
            i
            for i in p["economy_inventories"]
            if i["item_id"] == item and i["owner_id"] == p["characters"][0]["location"]
        )["qty"] = 0.99
    elif failure == "market":
        p["economy_market_items"][0]["demand_per_day"] = 0
    elif failure == "farm":
        next(e for e in p["economy_extractors"] if e["owner_kind"] == "character")[
            "active"
        ] = False
    elif failure == "reward":
        for row in p["economy_balances"]:
            if row["owner_kind"] == "faction":
                row["amount"] = 0
    elif failure == "wildlife":
        p["resource_nodes"][-1]["qty"] = 0
    elif failure == "work":
        jobs.clear()
    else:
        p["location_links"].clear()
    before = deepcopy(p)
    with pytest.raises(StartUnavailable) as caught:
        site_opportunities(p, jobs, check_start=True)
    assert caught.value.reason == reason and before == p
    detail = api._bootstrap_exception_response(caught.value, stage="generation").detail
    assert detail["reason"] == reason and detail["retryable"]
    assert "PRIVATE" not in str(detail)


def test_public_blocked_roads_then_same_slot_and_seed(profile, monkeypatch):
    build = spatial.build_original_world

    def closed(*args, **kw):
        result = build(*args, **kw)
        for link in result["location_links"]:
            link["metadata"]["travel_closed"] = True
        return result

    monkeypatch.setattr(spatial, "build_original_world", closed)
    key = "local-road-test-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post(
            "/api/turn",
            json={
                "mode": "new_game",
                "save_name": "Road",
                "idempotency_key": "new-road",
            },
        )
        assert created.status_code == 200, created.text
        slot = created.json()
        req = dict(
            mode="bootstrap",
            campaign_id=slot["campaign_id"],
            save_slot_id=slot["save_slot_id"],
            campaign_setup=dict(_setup("forest"), player_name="森" * 41),
        )
        failed = client.post("/api/turn", json=req)
        assert failed.status_code == 422, failed.text
        detail = failed.json()["detail"]
        assert (
            detail["reason"] == "routes"
            and detail["recovery"]["preserve_existing_save"]
        )
        with pytest.raises(standalone_player.PlayerError, match="out of reach"):
            standalone_player.PlayerSession().new_game(
                "Road II", "", "Mira", setup=_setup("forest")
            )
        monkeypatch.setattr(spatial, "build_original_world", build)
        success = client.post("/api/turn", json=req)
        assert success.status_code == 200, success.text
        assert "森" * 41 in str(success.json())


def test_unicode_lengths_follow_public_limits():
    assert G.normalize_seed("森" * 256) == "森" * 256
    assert G.normalize_profile({"player_name": "森" * 120})["player_name"] == "森" * 120
    with pytest.raises(ValueError):
        G.normalize_seed("森" * 257)
    with pytest.raises(ValueError):
        G.normalize_profile({"player_name": "森" * 121})


def test_market_demand_consumes_only_its_owners_stock(profile):
    setup = dict(
        _setup("forest"), enable_starter_business_offer=False, enable_starter_farm=True,
        enable_survival=False,
    )
    player = standalone_player.PlayerSession()
    scene = player.new_game("River farm", "", "Mira", setup=setup)
    cid = scene["campaign_id"]

    def read():
        with profile._db() as db:
            return {
                r["owner_id"]: (r["qty"], r["demand_per_day"])
                for r in db.execute(
                    """SELECT m.owner_id, i.qty, mi.demand_per_day FROM economy_market_items mi
                   JOIN economy_markets m ON mi.campaign_id=m.campaign_id AND mi.market_id=m.id
                   JOIN inventories i ON m.campaign_id=i.campaign_id AND m.owner_kind=i.owner_kind
                        AND m.owner_id=i.owner_id AND mi.item_id=i.item_id
                   WHERE mi.campaign_id=? AND mi.item_id=?""",
                    (cid, "workshop__item_water"),
                )
            }

    before = read()
    assert len(before) == 3 and all(qty > rate > 0 for qty, rate in before.values())
    profile.advance_world(cid, 1440, "One day of local demand")
    after = read()
    for owner, (qty, rate) in before.items():
        assert after[owner][0] == pytest.approx(qty - rate)
    resumed = standalone_player.PlayerSession().resume(scene["save_slot_id"])
    assert resumed["inventory"] == scene["inventory"] and read() == after
