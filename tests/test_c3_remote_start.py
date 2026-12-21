"""Compare generated remote towns with and without a local resource node."""

import json

import pytest
import test_spatial_setup_recovery

from standalone_player import PlayerSession, _binding

profile = test_spatial_setup_recovery.profile


HOME, WAYPOINT, REMOTE = "Juniper Gate", "Larch Crossing", "Stonehaven"
TRADE = "economy.interact"
WILDERNESS = "player.wilderness.interact"
WORK = "institutions.interact"


def _pick(scene, capability, **terms):
    available = [option for option in scene["options"] if option["capability"] == capability]
    options = [option for option in available
               if all(option["parameters"].get(key) == value for key, value in terms.items())]
    assert len(options) == 1, (scene["location"], capability, terms, available)
    return options[0]["parameters"]


def _play(player, scene, capability, parameters):
    receipt = player.play_local(dict(_binding(scene), capability=capability, parameters=parameters))
    assert receipt["status"] == "completed", receipt
    return receipt, player.get_state()


def _resources(engine, scene):
    with engine._db() as db:
        return [tuple(row) for row in db.execute(
            """SELECT d.name, r.qty FROM resource_nodes r JOIN item_defs d
               ON d.campaign_id = r.campaign_id AND d.id = r.item_id
               WHERE r.campaign_id = ? AND r.location_id = ? ORDER BY d.name""",
            (scene["campaign_id"], scene["location_id"]),
        )]


def _quantity(scene, item_id):
    return sum(item["qty"] for item in scene["inventory"] if item["item_id"] == item_id)


def _work(player, engine, scene):
    scope = (scene["campaign_id"], scene["location_id"])
    with engine._db() as db:
        job, = db.execute(
            """SELECT id, capacity, status, metadata_json FROM npc_jobs
               WHERE campaign_id = ? AND location_id = ?
                 AND json_type(metadata_json, '$.employment_terms') = 'object'""", scope
        ).fetchall()
        terms = json.loads(job["metadata_json"])["employment_terms"]
        payer = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id = ? AND owner_kind = 'location' AND owner_id = ? AND currency_key = ?""",
            (*scope, terms["currency_key"]),
        ).fetchone()
        occupied = db.execute(
            """SELECT COUNT(*) FROM npc_job_reservations WHERE campaign_id = ? AND job_id = ?
               AND status = 'active' AND (expires_world_time IS NULL OR expires_world_time > ?)""",
            (scope[0], job["id"], scene["world_time"]),
        ).fetchone()[0]
    wage = terms["wage_amount"]
    assert terms["employer_kind"] == "location" and terms["employer_id"] == scope[1]
    assert job["status"] in {"open", "active"} and payer["amount"] >= wage > 0
    listed, scene = _play(player, scene, WORK, _pick(scene, WORK, action="work_offers"))
    offers = listed["result"]["offers"]
    if not offers:
        assert occupied == job["capacity"], (job["id"], occupied)
        assert not any(option["capability"] == WORK and option["parameters"].get("action") == "work_shift"
                       for option in scene["options"])
        return {"status": "occupied by NPC", "capacity": job["capacity"], "wage_gp": wage}, scene
    offered, = offers
    assert offered["job_id"] == job["id"] and offered["payment"]["amount"] == wage
    before_gp = scene["balances"]["gp"]
    worked, scene = _play(player, scene, WORK, _pick(scene, WORK, action="work_shift", job_id=job["id"]))
    shift = worked["result"]["shift"]
    assert shift["location_id"] == scene["location_id"]
    assert shift["status"] == "completed" and shift["payment"]["paid"] is True
    assert worked["minutes"] == shift["shift_minutes"] == terms["shift_minutes"] > 0
    assert scene["balances"]["gp"] == pytest.approx(before_gp + wage)
    return {"status": "completed", "shift_minutes": worked["minutes"], "wage_gp": wage}, scene


def _visit(engine, seed, count, record_property):
    player = PlayerSession()
    scene = player.new_game(f"Remote town with {count} nodes", "", "Rin", setup={
        "seed": seed, "namespace": "remotetown",
        "config": {"location_count": 3, "faction_count": 2, "npcs_per_faction": 2,
                   "resource_count": count, "quest_count": 1},
        "setting": {"locations": [{"name": name} for name in (HOME, WAYPOINT, REMOTE)]},
    })
    assert scene["location"] == HOME and scene["balances"]["gp"] == 75
    start_resources = _resources(engine, scene)
    expected_start = ["Field Grain", "Seasoned Timber"] if count > 1 else ["Field Grain"]
    assert [name for name, qty in start_resources if qty > 0] == expected_start
    _pick(scene, WORK, action="work_shift")
    provisions, = [row for row in scene["inventory"] if row["name"] == "Travel Provisions"]
    start_id = scene["location_id"]
    route, recoveries = [], []
    for name in (WAYPOINT, REMOTE):
        exit_, = [exit_ for exit_ in scene["exits"] if exit_["destination_name"] == name]
        parameters = _pick(scene, "actor.move", destination=exit_["destination_id"], pace="walk")
        moved, scene = _play(player, scene, "actor.move", parameters)
        assert scene["location"] == name and scene["location_id"] == exit_["destination_id"]
        assert moved["minutes"] > 0
        route.append(moved["minutes"])
        if moved["result"].get("journey", {}).get("navigation") == "lost":
            scouted, scene = _play(player, scene, WILDERNESS, _pick(scene, WILDERNESS, action="observe"))
            assert scouted["result"]["navigation"] == "oriented"
            recoveries.append(name)
    assert scene["location_id"] != start_id
    resources = _resources(engine, scene)

    work, scene = _work(player, engine, scene)

    item_id = provisions["item_id"]
    order = _pick(scene, TRADE, action="buy", item_id=item_id)
    quoted, scene = _play(player, scene, TRADE, {
        "action": "quote", "market_id": order["market_id"], "item_id": item_id,
    })
    quote = quoted["result"]
    assert quote["location_id"] == scene["location_id"]
    assert quote["stock"] >= order["qty"] > 0 and quote["buy_price"] > 0
    before_gp, before_qty = scene["balances"]["gp"], _quantity(scene, item_id)
    bought, scene = _play(player, scene, TRADE, order)
    assert bought["result"]["total"] == pytest.approx(quote["buy_price"] * order["qty"])
    assert scene["balances"]["gp"] == pytest.approx(before_gp - bought["result"]["total"])
    assert _quantity(scene, item_id) == pytest.approx(before_qty + order["qty"])

    observed, scene = _play(player, scene, WILDERNESS, _pick(scene, WILDERNESS, action="observe"))
    discoveries = observed["result"]["discoveries"]
    has_herbs = count > 1
    if has_herbs:
        assert any(name == "Medicinal Herbs" and qty > 0 for name, qty in resources)
        herbs, = [target for target in discoveries if target["name"] == "Medicinal Herbs"]
        harvest = _pick(scene, WILDERNESS, action="harvest", discovery_id=herbs["discovery_id"], method="forage")
        before_qty = _quantity(scene, herbs["item_id"])
        gathered, scene = _play(player, scene, WILDERNESS, harvest)
        assert gathered["minutes"] > 0
        assert _quantity(scene, herbs["item_id"]) == pytest.approx(before_qty + harvest["qty"])
    else:
        assert resources == []
        assert discoveries == []
        assert not any(option["capability"] == WILDERNESS and option["parameters"].get("action") == "harvest"
                       for option in scene["options"])
    assert PlayerSession().resume(scene["save_slot_id"])["location_id"] == scene["location_id"]
    record_property(f"site_{count}", json.dumps({
        "seed": seed, "location": scene["location"], "travel_minutes": route, "scouted": recoveries,
        "start_resources": start_resources, "resources": resources,
        "work": work, "market_stock": quote["stock"],
        "gathering": "harvested" if has_herbs else "no generated local node",
    }))
    return route, recoveries, work


@pytest.mark.parametrize("seed", ["starter-workshop-receipt", "c3-beacon-larch"])
def test_remote_town_remains_playable_at_both_resource_budgets(profile, seed, record_property):
    standard = _visit(profile, seed, 6, record_property)
    scarce = _visit(profile, seed, 1, record_property)
    assert scarce == standard
