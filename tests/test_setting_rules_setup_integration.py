"""Disposable-db qualification for optional generated setting Rules content."""
from __future__ import annotations

import pytest

from world_engine import WorldEngine
from world_engine.procedural import _digest
from world_engine.setting_rules_setup import (
    SETTING_RULES_SETUP_VERSION,
    SettingRulesSetupError,
    normalize_setting_rules_setup,
)


CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}


def _redigest(payload: dict, engine: WorldEngine) -> None:
    generation = payload["_generation"]
    generation["base_revision"] = engine.get_campaign("c")["revision"]
    generation["content_digest"] = _digest({
        "contract_version": generation["contract_version"],
        "seed": generation["seed"],
        "namespace": generation["namespace"],
        "mode": generation["mode"],
        "anchor_location_id": generation["anchor_location_id"],
        "config": generation["config"],
        "payload": {
            key: value for key, value in payload.items() if key != "_generation"
        },
        "runtime": generation["runtime"],
    })


def _setup(character_id: str, educator_id: str, location_id: str) -> dict:
    root = "rules__setting"
    starter = root + ".starter"
    taught = root + ".taught"
    second = root + ".level2"
    track = root + ".adept"
    return {
        "contract": SETTING_RULES_SETUP_VERSION,
        "setup_id": root,
        "rules_version": "2024",
        "objects": [
            {
                "id": starter,
                "name": "Setting spark",
                "object_kind": "class_feature",
                "level": 1,
                "tags": ["starter"],
                "metadata": {},
            },
            {
                "id": taught,
                "name": "Local technique",
                "object_kind": "other",
                "level": 1,
                "tags": ["training"],
                "metadata": {},
            },
            {
                "id": second,
                "name": "Adept step",
                "object_kind": "class_feature",
                "level": 2,
                "tags": ["advancement"],
                "metadata": {},
            },
        ],
        "activities": [{
            "id": root + ".focus",
            "name": "Focus the setting spark",
            "activity_type": "utility",
            "object_id": starter,
            "activation": "action",
            "attack": {},
            "save": {},
            "damage": [],
            "healing": [],
            "targeting": {"mode": "self"},
            "consumption": [],
            "effects": [],
            "scaling": {},
            "special": {},
            "tags": ["focus"],
            "world_event_type": None,
            "enabled": True,
        }],
        "tracks": [{
            "class_id": track,
            "supported_through_level": 2,
            "starter_object_ids": [starter],
        }],
        "advancements": [{
            "id": root + ".adept_level_2",
            "class_id": track,
            "level": 2,
            "grant_object_ids": [second],
            "resources": {},
            "metadata": {},
        }],
        "progression_bindings": [{
            "character_id": character_id,
            "class_id": track,
        }],
        "educator_grants": [{
            "educator_id": educator_id,
            "object_id": taught,
        }],
        "teaching_offerings": [{
            "id": root + ".lesson",
            "educator_id": educator_id,
            "location_id": location_id,
            "rule_object_id": taught,
            "required_minutes": 60,
            "session_minutes": 60,
            "currency_key": "gold",
            "price": 0,
            "provider_faction_id": None,
            "knowledge_fact_id": None,
            "waiver_policy_id": root + ".lesson_waiver",
            "waiver_source_id": root + ".lesson_source",
            "waiver_reason": "Explicitly authored setting instruction grant.",
            "active": True,
            "metadata": {},
        }],
    }


def test_zero_price_requires_an_explicit_authored_waiver() -> None:
    setup = _setup("hero", "teacher", "town")
    offering = setup["teaching_offerings"][0]
    offering["waiver_policy_id"] = None
    offering["waiver_source_id"] = None
    offering["waiver_reason"] = None

    with pytest.raises(SettingRulesSetupError, match="explicit authored waiver"):
        normalize_setting_rules_setup(setup)


def test_generated_level_one_rules_teaching_and_earned_advancement(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "setting-rules.sqlite3")
    engine.ensure_campaign("c", "Setting rules", "1492-01-01T12:00:00+00:00")
    generated = engine.generate_world(
        "setting-rules-seed", CONFIG, namespace="rules"
    )
    payload = generated["payload"]
    character = payload["characters"][0]
    educator = payload["npcs"][0]
    payload["setting_rules_setups"] = [
        _setup(character["id"], educator["id"], educator["location"])
    ]
    _redigest(payload, engine)

    engine.author_stage("c", "setting-rules", payload, mode="bootstrap")
    validation = engine.author_validate("c", "setting-rules")
    assert validation["valid"], validation
    assert validation["counts"]["setting_rules_setups"] == 1
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM character_progression WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    dry_run = engine.author_dry_run("c", "setting-rules", days=1)
    assert dry_run["passed"], dry_run
    promoted = engine.author_promote("c", "setting-rules")
    assert promoted["status"] == "promoted"

    character_id = character["id"]
    setup = payload["setting_rules_setups"][0]
    track_id = setup["tracks"][0]["class_id"]
    starter_id = setup["tracks"][0]["starter_object_ids"][0]
    taught_id = setup["educator_grants"][0]["object_id"]
    level_two_id = setup["advancements"][0]["grant_object_ids"][0]
    activity_id = setup["activities"][0]["id"]
    offering_id = setup["teaching_offerings"][0]["id"]
    with engine._db() as db:
        progression = db.execute(
            """SELECT mode,xp,pending_level,class_id FROM character_progression
                 WHERE campaign_id='c' AND character_id=?""",
            (character_id,),
        ).fetchone()
        assert tuple(progression) == ("xp", 0, None, track_id)
        assert db.execute(
            """SELECT COUNT(*) FROM rule_actor_objects
                WHERE campaign_id='c' AND actor_kind='character'
                  AND actor_id=? AND object_id=?""",
            (character_id, starter_id),
        ).fetchone()[0] == 1
        assert db.execute(
            """SELECT COUNT(*) FROM rule_actor_objects
                WHERE campaign_id='c' AND actor_kind='npc'
                  AND actor_id=? AND object_id=?""",
            (educator["id"], taught_id),
        ).fetchone()[0] == 1

    engine.ensure_save_slot_for_campaign(
        "c", active_character_id=character_id, activate=True
    )
    used = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="use-authored-activity",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "rules.generic",
            "parameters": {
                "operation": "resolve_activity",
                "payload": {"activity_id": activity_id, "targets": []},
            },
        }],
    )
    assert used["status"] == "completed", used

    lesson_turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="setting-lesson",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "institutions.interact",
            "parameters": {
                "action": "start_teaching",
                "offering_id": offering_id,
                "payment_mode": "waived",
            },
        }],
    )
    assert lesson_turn["status"] == "completed", lesson_turn
    lesson = lesson_turn["steps"][0]["result"]
    enrollment_id = lesson["enrollment"]["id"]
    elapsed = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="complete-setting-lesson",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "world.advance",
            "parameters": {"minutes": 60},
        }],
    )
    assert elapsed["status"] == "completed", elapsed
    completed_turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="read-setting-lesson",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "institutions.interact",
            "parameters": {
                "action": "get_teaching",
                "enrollment_id": enrollment_id,
            },
        }],
    )
    assert completed_turn["status"] == "completed", completed_turn
    completed = completed_turn["steps"][0]["result"]
    assert completed["enrollment"]["status"] == "completed"
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM rule_actor_objects
                WHERE campaign_id='c' AND actor_kind='character'
                  AND actor_id=? AND object_id=?""",
            (character_id, taught_id),
        ).fetchone()[0] == 1

    earned = engine.world_systems_dispatch(
        "award_xp",
        "c",
        {"character_id": character_id, "amount": 300, "reason": "earned quest XP"},
    )
    assert earned["pending_level"] == 2
    from standalone_options import local_options
    cap = "player.advancement.interact"
    def offered():
        return local_options(engine, engine.get_active_save_slot(), {cap}, [], [])[0]
    before_actions = offered()
    assert sorted(o["parameters"]["action"] for o in before_actions) == ["advance", "options", "status"]
    choice, = [o for o in before_actions if o["parameters"]["action"] == "advance"]
    assert choice["parameters"] == {"action": "advance"} and "level 2" in choice["label"]
    advanced = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=character_id,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="apply-earned-level",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "player.advancement.interact",
            "parameters": {"action": "advance"},
        }],
    )
    assert advanced["status"] == "completed", advanced
    result = advanced["steps"][0]["result"]
    assert result["advancement"]["class_id"] == track_id
    assert result["advancement"]["level"] == 2
    assert sorted(o["parameters"]["action"] for o in offered()) == ["options", "status"]
    with engine._db() as db:
        row = db.execute(
            """SELECT level FROM characters
                 WHERE campaign_id='c' AND id=?""",
            (character_id,),
        ).fetchone()
        assert row["level"] == 2
        assert db.execute(
            """SELECT COUNT(*) FROM rule_actor_objects
                WHERE campaign_id='c' AND actor_kind='character'
                  AND actor_id=? AND object_id=?""",
            (character_id, level_two_id),
        ).fetchone()[0] == 1
