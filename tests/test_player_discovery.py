from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

import pytest

from world_engine import WorldEngine
from world_engine.player_discovery import PlayerDiscoveryError, PlayerDiscoveryKernel
from world_engine.rules import RulesKernel
from world_engine.turn_router import TurnRouter
from world_engine.world_layers import WorldLayerKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "discovery.sqlite3")
    engine.ensure_campaign("c")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="square")
    engine.upsert_character("c", "other", "Other", hp=10, max_hp=10, location="square")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    return engine


def _target(engine: WorldEngine, target_id: str, *, location: str = "square", availability: str = "public", actions: list[str] | None = None, policy: dict | None = None, fact_id: str | None = None) -> None:
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO player_discovery_targets(campaign_id,id,location_id,target_kind,availability,actions_json,public_title,public_summary,readable_text,check_policy_json,linked_fact_id,belief_status,belief_confidence,claim_kind,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("c", target_id, location, "document", availability, engine._dumps(actions or ["inspect", "read"]), "Notice", "A safe summary.", "Readable safe text.", engine._dumps(policy or {}), fact_id, "believes", 0.8, "discovery", engine._now(), engine._now()),
        )


def _fact(engine: WorldEngine, fact_id: str = "fact.notice") -> None:
    with engine._write_db() as db:
        router = TurnRouter(engine)
        router._upsert_entity_db(db, "c", "location", "square", "Square", source_table="locations")
        now = engine._now()
        db.execute(
            """INSERT INTO we4_facts(campaign_id,fact_id,subject_key,predicate,object_type,object_value_json,confidence,status,provenance_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            ("c", fact_id, "location:square", "has_notice", "literal", engine._dumps({"value": "true"}), 1.0, "active", "{}", now, now),
        )


def _dispatch(engine: WorldEngine, actor: str, action: str, key: str, **params):
    return PlayerDiscoveryKernel(engine).dispatch("c", actor_kind="character", actor_id=actor, payload={"action": action, "_server_execution_key": key, **params})


def test_public_read_is_actor_scoped_and_creates_only_a_linked_belief(tmp_path):
    engine = _engine(tmp_path)
    _fact(engine)
    _target(engine, "notice", fact_id="fact.notice")
    result = _dispatch(engine, "hero", "read", "read-once", target_id="notice")
    assert result["new_findings"] == [{"target_id": "notice", "kind": "document", "title": "Notice", "summary": "A safe summary.", "discovered": True, "readable_text": "Readable safe text."}]
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM we4_facts WHERE campaign_id='c'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM we4_beliefs WHERE campaign_id='c' AND believer_key='character:hero' AND fact_id='fact.notice'").fetchone()[0] == 1
    with engine._write_db() as db:
        db.execute("UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c' AND status='active'")
    assert _dispatch(engine, "other", "journal", "journal-other")["records"] == []


def test_hidden_remote_and_foreign_explicit_targets_share_one_unavailable_error(tmp_path):
    engine = _engine(tmp_path)
    _target(engine, "remote", location="remote")
    _target(engine, "search-only", availability="search_only", actions=["search"])
    _target(engine, "private", availability="private")
    kernel = PlayerDiscoveryKernel(engine)
    messages = []
    with engine._db() as db:
        for target_id in ("remote", "search-only", "private", "missing"):
            with pytest.raises(PlayerDiscoveryError) as exc:
                kernel.validate_references_db(db, "c", "hero", {"action": "inspect", "target_id": target_id})
            messages.append(str(exc.value))
    assert messages == ["discovery target is unavailable"] * 4


def test_search_and_listen_miss_are_safe_and_time_is_idempotent_after_reopen(tmp_path):
    engine = _engine(tmp_path)
    _target(engine, "impossible", availability="search_only", actions=["search"], policy={"skill": "perception", "dc": 30})
    before = engine.get_campaign("c")["world_time"]
    missed = _dispatch(engine, "hero", "search", "search-miss")
    assert missed["new_findings"] == []
    assert set(missed) == {"action", "completed", "new_findings", "location_id", "duration_minutes", "world_time", "revision", "idempotent_replay", "search_truncated"}
    assert datetime.fromisoformat(missed["world_time"]) == datetime.fromisoformat(before) + timedelta(minutes=10)
    reopened = WorldEngine(engine.db_path)
    replay = _dispatch(reopened, "hero", "search", "search-miss")
    assert replay["idempotent_replay"] is True
    assert replay["world_time"] == missed["world_time"]
    listened = _dispatch(reopened, "hero", "listen", "listen-empty")
    assert listened["new_findings"] == []
    assert set(listened) == set(missed)


def test_successful_search_is_visible_only_in_the_discovering_actors_journal(tmp_path):
    engine = _engine(tmp_path)
    _target(engine, "cache", availability="search_only", actions=["search"])
    found = _dispatch(engine, "hero", "search", "search-found")
    assert [finding["target_id"] for finding in found["new_findings"]] == ["cache"]
    assert [record["target_id"] for record in _dispatch(engine, "hero", "journal", "journal-hero")["records"]] == ["cache"]
    with engine._write_db() as db:
        db.execute("UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c' AND status='active'")
    assert _dispatch(engine, "other", "journal", "journal-other")["records"] == []


def test_discovery_check_uses_authoritative_ability_modifier_without_free_proficiency(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location="square",
        abilities={"wis": 10}, proficiency_bonus=5,
    )
    seen_modifiers = []

    def resolve_check(db, campaign_id, modifier, dc, mode, *, namespace):
        seen_modifiers.append(modifier)
        return {"success": True}

    monkeypatch.setattr(engine, "_resolve_check_db", resolve_check)
    _target(
        engine,
        "tracks",
        availability="search_only",
        actions=["search"],
        policy={"skill": "perception", "dc": 11},
    )
    found = _dispatch(engine, "hero", "search", "modifier-proof")
    assert [item["target_id"] for item in found["new_findings"]] == ["tracks"]
    assert seen_modifiers == [10]

    RulesKernel(engine).set_actor_profile(
        "c", "character", "hero", skill_proficiencies=["perception"]
    )
    _target(
        engine,
        "prints",
        availability="search_only",
        actions=["search"],
        policy={"skill": "perception", "dc": 11},
    )
    found = _dispatch(engine, "hero", "search", "modifier-with-proficiency")
    assert [item["target_id"] for item in found["new_findings"]] == ["prints"]
    assert seen_modifiers == [10, 15]


def test_repeat_read_remains_readable_and_journal_retains_authorized_text(tmp_path):
    engine = _engine(tmp_path)
    _target(engine, "notice")
    first = _dispatch(engine, "hero", "read", "read-first", target_id="notice")
    repeated = _dispatch(engine, "hero", "read", "read-again", target_id="notice")
    assert first["new_findings"][0]["readable_text"] == "Readable safe text."
    assert repeated["new_findings"] == []
    assert repeated["selected_target"]["readable_text"] == "Readable safe text."
    journal = _dispatch(engine, "hero", "journal", "journal-after-read")
    assert journal["records"][0]["readable_text"] == "Readable safe text."


def test_search_is_bounded_and_continues_with_only_undiscovered_targets(tmp_path):
    engine = _engine(tmp_path)
    for number in range(12):
        _target(
            engine,
            f"clue-{number:02d}",
            availability="search_only",
            actions=["search"],
        )
    first = _dispatch(engine, "hero", "search", "bounded-search-1")
    second = _dispatch(engine, "hero", "search", "bounded-search-2")
    assert len(first["new_findings"]) == 8
    assert first["search_truncated"] is True
    assert len(second["new_findings"]) == 4
    assert second["search_truncated"] is False


def test_authoring_discovery_target_validates_dry_runs_and_promotes(tmp_path):
    engine = _engine(tmp_path)
    payload = {"player_discovery_targets": [{"id": "authored", "location_id": "square", "target_kind": "clue", "availability": "public", "actions": ["inspect"], "public_title": "Marker", "public_summary": "A marker."}]}
    engine.author_stage("c", "discovery-authoring", payload)
    assert engine.author_validate("c", "discovery-authoring")["valid"] is True
    assert engine.author_dry_run("c", "discovery-authoring", days=1)["passed"] is True
    engine.author_promote("c", "discovery-authoring")
    with engine._db() as db:
        assert db.execute("SELECT authoring_batch_id FROM player_discovery_targets WHERE campaign_id='c' AND id='authored'").fetchone()[0] == "discovery-authoring"
    assert _dispatch(engine, "hero", "inspect", "author-inspect", target_id="authored")["new_findings"][0]["target_id"] == "authored"


def test_canonical_local_observations_are_actor_scoped_and_inspect_is_read_only(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "merchant", "Merchant", location="square")
    engine.upsert_npc(
        "c", "hidden_npc", "Hidden NPC", location="square", stats={"hidden": True}
    )
    engine.upsert_location(
        "c",
        "hero_home",
        "Hero home",
        state={
            "constructed_interior": {
                "status": "active",
                "parent_location_id": "square",
                "owner_kind": "character",
                "owner_id": "hero",
            }
        },
    )
    engine.save_location_link("c", "square", "hero_home", travel_hours=0)
    engine.save_item_def("c", "lantern", "Lantern")
    engine.set_inventory_item("c", "character", "hero", "lantern", 1)
    WorldLayerKernel(engine).start_scene(
        "c",
        "square_scene",
        "square",
        entities=[{"kind": "character", "id": "hero", "x": 0, "y": 0}],
        features=[
            {
                "id": "crate",
                "kind": "crate",
                "x": 1,
                "y": 0,
                "state": {
                    "player_object": {
                        "visibility": "public",
                        "operations": ["inspect"],
                        "is_open": False,
                        "activated": False,
                    }
                },
            },
            {
                "id": "hidden_crate",
                "kind": "crate",
                "x": 1,
                "y": 1,
                "state": {
                    "player_object": {
                        "visibility": "public",
                        "hidden": True,
                        "operations": ["inspect"],
                        "is_open": False,
                        "activated": False,
                    }
                },
            },
        ],
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,operator_id,
                   inventory_json,schedule_json,state_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                "c", "hero_home_service", "square", "home", "Hero home", None,
                "[]", "{}",
                engine._dumps(
                    {
                        "visibility": "public",
                        "access": "private_owner",
                        "owner_kind": "character",
                        "owner_id": "hero",
                    }
                ),
                engine._now(),
            ),
        )

    kernel = PlayerDiscoveryKernel(engine)
    hero_options = kernel.options("c", actor_id="hero")
    hero_ids = {item["target_id"] for item in hero_options["targets"]}
    assert {
        "canonical:terrain:square",
        "canonical:npc:merchant",
        "canonical:interior:hero_home",
        "canonical:service:hero_home_service",
        "canonical:scene_object:crate",
        "canonical:owned_item:lantern",
    } <= hero_ids
    assert not any("hidden_npc" in target_id or "hidden_crate" in target_id for target_id in hero_ids)

    before = engine.get_campaign("c")
    # Every canonical observation class remains a read-only inspection; this
    # covers terrain, people, both building projections, and both item forms.
    inspected = {}
    for index, (target_id, kind) in enumerate({
        "canonical:terrain:square": "terrain",
        "canonical:npc:merchant": "person",
        "canonical:interior:hero_home": "building",
        "canonical:service:hero_home_service": "building",
        "canonical:scene_object:crate": "object",
        "canonical:owned_item:lantern": "object",
    }.items()):
        packet = engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero",
            enforce_pbem=True, pbem_policy_enabled=False,
            idempotency_key=f"canonical-inspect-{index}",
            intents=[{"capability": "player.discovery.interact", "parameters": {
                "action": "inspect", "target_id": target_id,
            }}],
        )
        assert packet["status"] == "completed", packet
        result = packet["steps"][0]["result"]
        assert result["new_findings"] == []
        assert result["selected_target"]["target_id"] == target_id
        assert result["selected_target"]["kind"] == kind
        assert result["selected_target"]["discovered"] is False
        inspected[target_id] = result["selected_target"]
    assert inspected["canonical:npc:merchant"] == {
        "target_id": "canonical:npc:merchant",
        "kind": "person",
        "title": "Merchant",
        "summary": "Visible local person.",
        "discovered": False,
    }
    assert engine.get_campaign("c") == before
    assert kernel.journal("c", actor_id="hero")["records"] == []

    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c' AND status='active'"
        )
    foreign_ids = {
        item["target_id"]
        for item in PlayerDiscoveryKernel(engine).options("c", actor_id="other")["targets"]
    }
    assert "canonical:interior:hero_home" not in foreign_ids
    assert "canonical:service:hero_home_service" not in foreign_ids
    with engine._db() as db:
        messages = []
        for target_id in (
            "canonical:npc:hidden_npc",
            "canonical:interior:hero_home",
            "canonical:service:hero_home_service",
            "canonical:npc:missing",
        ):
            with pytest.raises(PlayerDiscoveryError) as raised:
                PlayerDiscoveryKernel(engine).validate_references_db(
                    db, "c", "other", {"action": "inspect", "target_id": target_id}
                )
            messages.append(str(raised.value))
    assert messages == ["discovery target is unavailable"] * 4


def test_canonical_observation_ids_are_type_qualified_and_collision_safe(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "merchant", "Merchant", location="square")
    base = "canonical:npc:merchant"
    first_suffix = hashlib.sha256(f"{base}:0".encode()).hexdigest()[:12]
    _target(engine, base)
    _target(engine, f"{base}:{first_suffix}")

    ids = [
        item["target_id"]
        for item in PlayerDiscoveryKernel(engine).options("c", actor_id="hero")["targets"]
    ]
    assert ids.count(base) == 1
    canonical_id = next(
        target_id
        for target_id in ids
        if target_id.startswith(f"{base}:") and target_id != f"{base}:{first_suffix}"
    )
    assert canonical_id.rsplit(":", 1)[-1].isalnum()
    assert len(canonical_id.rsplit(":", 1)[-1]) == 12


def test_max_length_canonical_ids_are_publicly_inspectable_and_collision_safe(tmp_path):
    engine = _engine(tmp_path)
    source_id = "n" * 100
    engine.upsert_npc("c", source_id, "Long NPC", location="square")
    base = PlayerDiscoveryKernel._canonical_id("npc", source_id, set())
    assert len(base) <= 87  # Reserve ``:<12-hex suffix>`` for a collision.

    target_id = next(
        target["target_id"]
        for target in PlayerDiscoveryKernel(engine).options("c", actor_id="hero")["targets"]
        if target["title"] == "Long NPC"
    )
    assert target_id == base
    assert len(target_id) <= 100

    before = engine.get_campaign("c")["revision"]
    turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=before,
        idempotency_key="inspect-long-canonical-npc",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "player.discovery.interact",
            "parameters": {"action": "inspect", "target_id": target_id},
        }],
    )
    assert turn["status"] == "completed"
    assert turn["steps"][0]["result"]["selected_target"]["target_id"] == target_id
    assert engine.get_campaign("c")["revision"] == before

    collision_source = "c" * 100
    engine.upsert_npc("c", collision_source, "Collision NPC", location="square")
    collision_base = PlayerDiscoveryKernel._canonical_id("npc", collision_source, set())
    first_suffix = hashlib.sha256(f"{collision_base}:0".encode()).hexdigest()[:12]
    _target(engine, collision_base)
    _target(engine, f"{collision_base}:{first_suffix}")
    collision_id = next(
        target["target_id"]
        for target in PlayerDiscoveryKernel(engine).options("c", actor_id="hero")["targets"]
        if target["title"] == "Collision NPC"
    )
    assert collision_id not in {collision_base, f"{collision_base}:{first_suffix}"}
    assert len(collision_id) <= 100
    assert len(collision_id.rsplit(":", 1)[-1]) == 12


def test_hidden_npc_prefix_never_starves_visible_npcs_and_truncation_is_public(tmp_path):
    engine = _engine(tmp_path)
    for number in range(55):
        engine.upsert_npc(
            "c",
            f"a-hidden-{number:03}",
            "Hidden",
            location="square",
            stats={"hidden": True},
        )
    engine.upsert_npc("c", "z-visible", "Visible", location="square")

    options = PlayerDiscoveryKernel(engine).options("c", actor_id="hero")
    assert "canonical:npc:z-visible" in {
        target["target_id"] for target in options["targets"]
    }
    assert options["canonical_targets_truncated"] is False

    for number in range(51):
        engine.upsert_npc(
            "c", f"b-visible-{number:03}", "Visible", location="square"
        )
    engine.save_item_def("c", "lantern", "Lantern")
    engine.set_inventory_item("c", "character", "hero", "lantern", 1)
    options = PlayerDiscoveryKernel(engine).options("c", actor_id="hero")
    ids = {target["target_id"] for target in options["targets"]}
    assert options["canonical_targets_truncated"] is True
    assert len([target_id for target_id in ids if target_id.startswith("canonical:npc:")]) == 50
    assert "canonical:owned_item:lantern" in ids


def test_public_turn_and_reopened_journal_keep_canonical_observation_non_persistent(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "merchant", "Merchant", location="square")
    _target(engine, "authored-cache", availability="search_only", actions=["search"])
    before = engine.get_campaign("c")["revision"]
    turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=before,
        idempotency_key="public-canonical-inspect",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[
            {
                "intent_id": "inspect-merchant",
                "capability": "player.discovery.interact",
                "parameters": {"action": "inspect", "target_id": "canonical:npc:merchant"},
            }
        ],
    )
    assert turn["status"] == "completed"
    assert turn["pbem"]["enforced"] is False
    assert turn["steps"][0]["result"]["new_findings"] == []
    assert engine.get_campaign("c")["revision"] == before

    _dispatch(engine, "hero", "search", "authored-search", target_id=None)
    reopened = WorldEngine(engine.db_path)
    records = PlayerDiscoveryKernel(reopened).journal("c", actor_id="hero")["records"]
    assert [record["target_id"] for record in records] == ["authored-cache"]
    assert all(not record["target_id"].startswith("canonical:") for record in records)
