"""Generated bootstrap with optional authored instruction and a paid origin job."""

import pytest

from standalone_options import local_options
from standalone_presentation import choice_details
from test_commission_delivery import _desktop
from test_setting_rules_setup_integration import CONFIG, _redigest, _setup
from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel
from world_engine.economy import EconomyKernel
from world_engine.origins import OriginProfile


def _start(path, enabled, *, waiver=False):
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Windward School", "1492-01-01T12:00:00+00:00")
    payload = engine.generate_world(
        "setting-rules-seed", CONFIG, namespace="rules",
        profile={"player_name": "Linn Vale", "player_concept": "Student of the Lantern Song"},
        spatial_spec={"mode": "original"},
        setting_spec={"locations": [{"name": "Saltwind Quay"}], "factions": [{"name": "Beacon House"}],
                      "npcs": [{"name": "Orla Reed"}]},
    )["payload"]
    actor, = payload["characters"]
    teacher = payload["npcs"][0]
    assert teacher["location"] == actor["location"]
    rules = _setup(actor["id"], teacher["id"], teacher["location"])
    course, = rules["teaching_offerings"]
    course.update(active=enabled, currency_key="gp", price=12)
    if not waiver:
        course.update(waiver_policy_id=None, waiver_source_id=None, waiver_reason=None)
    taught = next(obj for obj in rules["objects"] if obj["id"] == course["rule_object_id"])
    taught["name"] = "Lantern Song"
    song = dict(rules["activities"][0], id="rules__setting.sing", name="Sing the Beacon",
                object_id=taught["id"])
    rules["activities"].append(song)
    payload["setting_rules_setups"] = [rules]
    _redigest(payload, engine)
    engine.author_stage("c", "school", payload, mode="bootstrap")
    validation = engine.author_validate("c", "school")
    assert validation["valid"], validation
    rehearsal = engine.author_dry_run("c", "school", days=1)
    assert rehearsal["passed"], rehearsal
    origin = OriginProfile(circumstance="employed", background="scholar")
    assert AuthoringKernel(engine).promote("c", "school", origin=origin)["status"] == "promoted"
    engine.ensure_save_slot_for_campaign("c", active_character_id=actor["id"], activate=True)
    return engine, actor["id"], teacher["id"], song["id"], course["id"]


def _act(engine, actor, offer, key):
    return engine.resolve_turn(
        "c", mode="execute", actor_kind="character", actor_id=actor, enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"capability": offer["capability"], "parameters": offer["parameters"]}],
    )


def _balances(engine, actor, teacher):
    economy = EconomyKernel(engine)
    with engine._db() as db:
        return tuple(economy._balance_db(db, "c", kind, owner, "gp")
                     for kind, owner in (("character", actor), ("npc", teacher)))


def _named(scene, text):
    return [choice for choice in scene["options"] if text in choice["label"]]


def _courses(options):
    return [choice for choice in options if choice["parameters"].get("action") == "start_teaching"]


def _fees(engine, actor):
    with engine._db() as db:
        return [tuple(row) for row in db.execute(
            """SELECT amount, released, consumed FROM politics_commitments
               WHERE campaign_id='c' AND actor_kind='character' AND actor_id=?
                 AND purpose_kind='institution_teaching' AND resource_key='gp'""", (actor,))]


@pytest.mark.parametrize("enabled", [False, True], ids=["inactive-course", "earned-course"])
def test_generated_paid_lesson_unlocks_only_the_earned_power(tmp_path, monkeypatch, enabled):
    path = tmp_path / "school.sqlite3"
    engine, actor, teacher, song, course = _start(path, enabled)
    player, scene = _desktop(engine, tmp_path, monkeypatch)
    assert scene["player_name"] == "Linn Vale" and scene["balances"]["gp"] == 10
    assert scene["location"] == "Saltwind Quay"
    assert engine.get_npc("c", teacher)["name"] == "Orla Reed"
    assert _named(scene, "Focus the setting spark") and not _named(scene, "Sing the Beacon")
    assert not _courses(scene["options"])
    local, *_ = local_options(engine, engine.get_active_save_slot(), {"institutions.interact"}, [], [])
    assert not _courses(local)
    if enabled:
        catalog, = _named(scene, "Browse local training")
        view = _act(engine, actor, catalog, "list-lessons")
        offering, = view["steps"][0]["result"]["offerings"]
        assert offering["id"] == course and offering["price"] == 12 and offering["currency_key"] == "gp"
    initial = _balances(engine, actor, teacher)
    locked = {"capability": "rules.generic", "parameters": {
        "operation": "resolve_activity", "payload": {"activity_id": song, "targets": []}}}
    assert _act(engine, actor, locked, "unearned")["status"] != "completed"
    # A published price is not proof the student can afford enrollment.
    request = {"capability": "institutions.interact", "parameters": {
        "action": "start_teaching", "payment_mode": "paid", "offering_id": course}}
    assert _act(engine, actor, request, "short-of-fee")["status"] != "completed"
    assert _balances(engine, actor, teacher) == initial and not _fees(engine, actor)
    shift, = _named(scene, "Town clerk")
    assert "2 gp" in shift["label"]
    earned = _act(engine, actor, shift, "earn-fee")
    assert earned["status"] == "completed", earned
    assert _balances(engine, actor, teacher) == (12, initial[1])
    # Public turns above went through the engine outside this menu session.
    funded = player.refresh()
    assert funded["balances"]["gp"] == 12
    assert not _named(funded, "Sing the Beacon")
    lessons = _named(funded, "Study Lantern Song")
    if not enabled:
        assert not lessons
        assert not _named(scene, "Study Lantern Song")
        assert _act(engine, actor, request, "inactive")["status"] != "completed"
        assert not _fees(engine, actor) and _balances(engine, actor, teacher) == (12, initial[1])
        return

    lesson, = lessons
    assert _courses(funded["options"]) == [lesson]
    assert lesson["parameters"] == request["parameters"]
    terms = choice_details(lesson)
    assert terms["cost"] == "12 gp reserved on enrollment" and "60 min of study" in terms["time"]
    enrollment = _act(engine, actor, lesson, "enroll")
    assert enrollment["status"] == "completed", enrollment
    studying = player.refresh()
    assert not _courses(studying["options"])
    assert not _named(studying, "Sing the Beacon")
    assert _balances(engine, actor, teacher) == (0, initial[1])
    assert _fees(engine, actor) == [(12, 0, 0)]
    wait, = _named(studying, "Wait an hour")
    elapsed = _act(engine, actor, wait, "study")
    assert elapsed["status"] == "completed", elapsed
    assert _balances(engine, actor, teacher) == (0, initial[1] + 12)
    after = engine.get_campaign("c")

    reopened = WorldEngine(path)
    replay = _act(reopened, actor, wait, "study")
    assert replay["idempotent_replay"] and replay["steps"] == elapsed["steps"]
    assert reopened.get_campaign("c") == after
    assert _balances(reopened, actor, teacher) == (0, initial[1] + 12)
    assert _fees(reopened, actor) == [(12, 12, 0)]
    _, learned = _desktop(reopened, tmp_path, monkeypatch)
    assert learned["player_name"] == "Linn Vale" and learned["actor_id"] == actor
    assert learned["location"] == "Saltwind Quay" and reopened.get_npc("c", teacher)["name"] == "Orla Reed"
    assert reopened.get_character("c", actor)["notes"]["origin"]["background"] == "scholar"
    assert reopened.get_world_bible("c")["bible"]["setting_spec"]["factions"][0]["name"] == "Beacon House"
    assert not _named(learned, "Study Lantern Song")
    power, = _named(learned, "Sing the Beacon")
    assert power["parameters"] == locked["parameters"]
    result = _act(reopened, actor, power, "sing")
    assert result["status"] == "completed", result


def test_unfunded_lesson_keeps_its_authored_waiver(tmp_path, monkeypatch):
    engine, actor, teacher, _, course = _start(tmp_path / "waiver.sqlite3", True, waiver=True)
    _, scene = _desktop(engine, tmp_path, monkeypatch)
    waiver, = _courses(scene["options"])
    assert waiver["parameters"] == {"action": "start_teaching", "offering_id": course, "payment_mode": "waived"}
    assert "request fee waiver" in waiver["label"]
    before = _balances(engine, actor, teacher)
    assert before[0] == 10
    result = _act(engine, actor, waiver, "waiver")
    assert result["status"] == "completed", result
    assert _balances(engine, actor, teacher) == before and not _fees(engine, actor)
