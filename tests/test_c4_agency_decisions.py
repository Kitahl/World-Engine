from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from world_engine import WorldEngine
from world_engine import agency_decisions
from world_engine.agency import AgencyKernel
from world_engine.environment import EnvironmentKernel
from world_engine.item_policies import ItemPolicyKernel
from world_engine.narrative import NarrativeKernel
from world_engine.simulation import SimulationKernel


START = datetime(2020, 1, 1, tzinfo=timezone.utc)
DAY_MINUTES = 24 * 60
PROFILE = {
    "body_tags": ["humanoid"],
    "slot_capacities": {"hands": 2},
    "manipulators": {"hand": 2, "mouth": 1},
    "diet": {"accepted_item_tags": ["consumable"]},
}


def _world(path):
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "C4 decision", START.isoformat())
    engine.set_simulation_seed("c", 547)
    engine.upsert_location("c", "home", "Home")
    engine.upsert_location("c", "road", "Road")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=5, max_hp=5)
    ItemPolicyKernel(engine).configure_actor_profile("c", "character", "hero", **PROFILE)
    supplies = (
        ("fruit", "nutrition", 50, 2),
        ("luxury_fruit", "nutrition", 50, 100),
        ("water", "hydration", 50, 2),
        ("water_tied", "hydration", 50, 2),
    )
    for item_id, effect, relief, price in supplies:
        engine.save_item_def(
            "c", item_id, item_id, base_price=price, tags=["consumable"],
            metadata={"survival": {effect: relief}},
        )
        engine.set_inventory_item("c", "character", "hero", item_id, 3)
    return engine


def _actor(engine, npc_id, *, hunger, thirst, supplies, hp=5):
    engine.upsert_npc("c", npc_id, npc_id, location="home", hp=hp, max_hp=5)
    ItemPolicyKernel(engine).configure_actor_profile("c", "npc", npc_id, **PROFILE)
    simulation = SimulationKernel(engine)
    for need, value in (("hunger", hunger), ("thirst", thirst)):
        simulation.save_need("c", npc_id, need, value, baseline=value, drift_per_day=0)
    for item_id in supplies:
        engine.set_inventory_item("c", "npc", npc_id, item_id, 3)


def _snapshot(engine, npc_id="ada"):
    return AgencyKernel(engine).private_snapshot("c", "npc", npc_id)


def _balances(engine, npc_id, actor_kind="npc"):
    with engine._db() as db:
        inventory = db.execute(
            """SELECT item_id,qty FROM inventories WHERE campaign_id='c'
               AND owner_kind=? AND owner_id=? ORDER BY item_id""",
            (actor_kind, npc_id),
        ).fetchall()
        needs = db.execute(
            """SELECT need,value FROM npc_needs WHERE campaign_id='c' AND npc_id=?
               ORDER BY need""",
            (npc_id,),
        ).fetchall() if actor_kind == "npc" else []
        return dict(map(tuple, inventory)), dict(map(tuple, needs))


def _clone(source, target):
    with sqlite3.connect(source) as original, sqlite3.connect(target) as copy:
        original.backup(copy)
    return WorldEngine(target)


def test_elapsed_time_chooses_from_real_pressure_and_keeps_player_in_control(tmp_path):
    source = tmp_path / "base.sqlite3"
    base = _world(source)
    items = ["fruit", "luxury_fruit", "water", "water_tied"]
    _actor(base, "ada", hunger=85, thirst=68, supplies=items)
    _actor(base, "bea", hunger=68, thirst=85, supplies=items)
    _actor(base, "blocked", hunger=85, thirst=20, supplies=["water"])
    _actor(base, "incapacitated", hunger=85, thirst=85, supplies=items, hp=0)
    assert all(_snapshot(base, npc)["goals"] == [] for npc in ("ada", "bea", "blocked"))
    no_pressure = _clone(source, tmp_path / "no-pressure.sqlite3")
    for need in ("hunger", "thirst"):
        SimulationKernel(no_pressure).save_need("c", "ada", need, 20, baseline=20, drift_per_day=0)
    narrator_a = _clone(source, tmp_path / "narrator-a.sqlite3")
    narrator_b = _clone(source, tmp_path / "narrator-b.sqlite3")

    elapsed = base.advance_world("c", DAY_MINUTES, "One quiet day")
    no_pressure.advance_world("c", DAY_MINUTES, "One quiet day")
    prose_outputs = set()
    for engine, prose in (
        (
            narrator_a,
            "Afternoon light crosses the road in a pale band. The stones near the verge "
            "hold the sun a little longer, and a breeze brushes the grass beside them. "
            "The far end of the road stays quiet as the light slips lower. Across the open "
            "ground, the last brightness gathers at the crest before it fades.",
        ),
        (
            narrator_b,
            "Cloud shadows slide over the stones. They thin at the bend and leave a patch "
            "of dusty ground in the light. A few stems stir along the verge, then stand "
            "still when the breeze falls away. The road curves out of sight beyond the "
            "low rise. For a moment the bright edge of the hill is all that moves.",
        ),
    ):
        narration = NarrativeKernel(engine)
        turn = engine.advance_world("c", DAY_MINUTES, "One quiet day")
        assert turn["world_time"] == elapsed["world_time"]
        packet = narration.build_packet(
            "c", turn_result=turn, actor_kind="character", actor_id="hero",
            location_id="home", mode_override="compare",
        )
        receipt = narration.record_output("c", packet["packet_id"], prose)
        quality = receipt["quality_receipt"]
        assert receipt["accepted"], (quality["hard_failures"], quality["soft_warnings"])
        prose_outputs.add(receipt["output_hash"])
        assert _snapshot(engine)["survival_decision"] == _snapshot(base)["survival_decision"]
        assert _balances(engine, "ada") == _balances(base, "ada")
    assert len(prose_outputs) == 2

    ada = _snapshot(WorldEngine(source))["survival_decision"]
    bea = _snapshot(base, "bea")["survival_decision"]
    assert (ada["option"]["need"], ada["option"]["item_id"]) == ("hunger", "fruit")
    assert (bea["option"]["need"], bea["option"]["item_id"]) == ("thirst", "water")
    assert ada["status"] == bea["status"] == "completed"
    assert ada["chooser"] == ada["asset_owner"] == "npc:ada"
    assert ada["authorization"] == "owned_compatible_supply"
    assert ada["activity_committed_until"] == (START + timedelta(days=1, minutes=1)).isoformat()
    assert ada["next_review_world_time"] == (START + timedelta(days=2)).isoformat()
    assert _balances(base, "ada") == (
        {"fruit": 2, "luxury_fruit": 3, "water": 3, "water_tied": 3},
        {"hunger": 35, "thirst": 68},
    )
    assert _balances(base, "bea")[1] == {"hunger": 68, "thirst": 35}
    assert _snapshot(no_pressure)["survival_decision"]["reason"] == "pressure_below_threshold"
    assert _balances(no_pressure, "ada")[0]["fruit"] == 3
    assert _snapshot(base, "blocked")["survival_decision"]["reason"] == "no_feasible_supply"
    assert _snapshot(base, "incapacitated")["survival_decision"]["reason"] == "actor_incapacitated"
    assert all(quantity == 3 for quantity in _balances(base, "hero", "character")[0].values())
    assert "survival_decision" not in AgencyKernel(base).public_snapshot("c", "character", "hero")
    with base._db() as db:
        assert db.execute("SELECT COUNT(*) FROM mechanism_execution_receipts").fetchone()[0] == 2


@pytest.mark.parametrize("interruption", ["stock", "incapacity", "arrival"])
def test_plan_rechecks_invalidation_before_cost_then_retries(tmp_path, interruption):
    path = tmp_path / "interruption.sqlite3"
    engine = _world(path)
    if interruption == "arrival":
        engine.save_item_def(
            "c", "fruit", "Fruit", tags=["consumable"],
            metadata={"survival": {"nutrition": 9}},
        )
        EnvironmentKernel(engine).apply_effect(
            "c", "smoke", {"type": "location", "id": "road"}, intensity=1.0
        )
    _actor(engine, "ada", hunger=85, thirst=20, supplies=["fruit"])
    agency = AgencyKernel(engine)
    interrupted = False
    with engine._write_db() as db:
        def emit(kind, *_args, **_options):
            nonlocal interrupted
            if kind != "agency_plan_created":
                return
            interrupted = True
            if interruption == "stock":
                db.execute("UPDATE inventories SET qty=0 WHERE owner_kind='npc' AND owner_id='ada'")
            elif interruption == "incapacity":
                db.execute("UPDATE npcs SET hp=0 WHERE id='ada'")
            else:
                # At the destination the smoke makes a small meal a poor choice.
                db.execute("UPDATE npcs SET location='road' WHERE id='ada'")

        agency.step_db(db, "c", engine._next_revision(db, "c"), START + timedelta(days=1), emit)
    assert interrupted
    reopened = WorldEngine(path)
    result = _snapshot(reopened)
    assert result["survival_decision"]["status"] == "abandoned"
    assert result["survival_decision"]["reason"] == {
        "stock": "no_owned_compatible_supply",
        "incapacity": "actor_incapacitated",
        "arrival": "utility_not_positive",
    }[interruption]
    assert result["survival_decision"]["next_review_world_time"] == (START + timedelta(days=2)).isoformat()
    assert result["goals"][0]["status"] == result["plans"][0]["status"] == "abandoned"
    assert result["plans"][0]["steps"][0]["status"] == "skipped"
    assert _balances(reopened, "ada")[1]["hunger"] == 85
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(*) FROM mechanism_execution_receipts").fetchone()[0] == 0
    reopened.set_inventory_item("c", "npc", "ada", "fruit", 3)
    if interruption == "incapacity":
        reopened.apply_hp_delta("c", "npc", "ada", 5, "Recovered")
    if interruption == "arrival":
        with reopened._write_db() as db:
            db.execute("UPDATE npcs SET location='home' WHERE id='ada'")
    reopened.advance_world("c", 2 * DAY_MINUTES, "Recheck after one review interval")
    assert _snapshot(reopened)["survival_decision"]["status"] == "completed"
    remaining_hunger = 76 if interruption == "arrival" else 35
    assert _balances(reopened, "ada") == (
        {"fruit": 2}, {"hunger": remaining_hunger, "thirst": 20}
    )


def test_bound_creature_is_outside_human_agency(tmp_path):
    engine = _world(tmp_path / "creature.sqlite3")
    _actor(engine, "ada", hunger=85, thirst=85, supplies=["fruit", "water"])
    agency = AgencyKernel(engine)
    agency.set_personality_value("c", "npc", "ada", "curiosity", 5)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO creature_state(
                   campaign_id,actor_kind,actor_id,profile_json,state_json,age_hours
               ) VALUES('c','npc','ada','{}','{}',0)"""
        )
        assert ("npc", "ada") not in agency._actor_rows_db(db, "c")
        result = agency.step_db(db, "c", engine._next_revision(db, "c"), START + timedelta(days=1), lambda *_a, **_k: None)
        assert result["goals_synthesized"] == 0
    assert _snapshot(engine)["survival_decision"] == {}
    assert _balances(engine, "ada")[0] == {"fruit": 3, "water": 3}


def test_historical_episodes_do_not_fill_the_live_affordance_window(tmp_path):
    engine = _world(tmp_path / "history.sqlite3")
    _actor(engine, "ada", hunger=85, thirst=20, supplies=["fruit"])
    engine.advance_world("c", DAY_MINUTES, "First meal")
    original = _snapshot(engine)["survival_decision"]
    assert original["status"] == "completed"
    with engine._write_db() as db:
        db.execute(
            """WITH RECURSIVE history(n) AS (
                   SELECT 1 UNION ALL SELECT n+1 FROM history WHERE n<256
               )
               INSERT INTO agency_affordances(
                   campaign_id,id,provider,operator_id,source_kind,source_id,location_id,
                   visibility,actor_kinds_json,bindings_json,permission_json,
                   belief_requirements_json,base_utility,value_modifiers_json,enabled,
                   metadata_json,updated_at
               )
               SELECT campaign_id,printf('archive:%03d',history.n),provider,operator_id,
                      source_kind,source_id,location_id,visibility,actor_kinds_json,
                      bindings_json,permission_json,belief_requirements_json,base_utility,
                      value_modifiers_json,enabled,metadata_json,updated_at
               FROM agency_affordances CROSS JOIN history WHERE campaign_id='c'"""
        )
    SimulationKernel(engine).save_need("c", "ada", "hunger", 85, baseline=85, drift_per_day=0)
    engine.advance_world("c", DAY_MINUTES, "Second meal")
    latest = _snapshot(engine)["survival_decision"]
    assert latest["status"] == "completed"
    assert latest["execution_id"] != original["execution_id"]
    assert _balances(engine, "ada") == ({"fruit": 1}, {"hunger": 35, "thirst": 20})


def test_unreviewed_actors_get_a_turn_when_the_budget_is_full(tmp_path, monkeypatch):
    monkeypatch.setattr(agency_decisions, "_MAX_ACTORS", 1)
    engine = _world(tmp_path / "bounded.sqlite3")
    _actor(engine, "ada", hunger=85, thirst=20, supplies=["fruit"])
    _actor(engine, "bea", hunger=85, thirst=20, supplies=["fruit"])

    engine.advance_world("c", DAY_MINUTES, "First boundary")
    assert _snapshot(engine, "ada")["survival_decision"]["status"] == "completed"
    assert _snapshot(engine, "bea")["survival_decision"] == {}
    engine.advance_world("c", DAY_MINUTES, "Second boundary")
    assert _snapshot(engine, "bea")["survival_decision"]["status"] == "completed"
