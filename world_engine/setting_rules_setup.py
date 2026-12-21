"""Optional trusted setup importer for campaign-local Rules content.

This module installs explicitly authored mechanics into existing domain owners.
It is not a public gameplay API, does not ship a default rules pack, and never
awards XP, creates a pending level, or advances an actor.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .rules import RulesKernel
from .training import TrainingKernel
from .world_systems import WorldSystemsKernel


SETTING_RULES_SETUP_VERSION = "WE-SETTING-RULES-SETUP-1.0"
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_TOP_KEYS = frozenset({
    "contract", "setup_id", "rules_version", "objects", "activities",
    "tracks", "advancements", "progression_bindings", "educator_grants",
    "teaching_offerings",
})
_CAPS = {
    "objects": 128, "activities": 256, "tracks": 16, "advancements": 320,
    "progression_bindings": 8, "educator_grants": 64,
    "teaching_offerings": 64,
}


class SettingRulesSetupError(ValueError):
    """Fail-closed optional setting-Rules setup error."""


def _id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise SettingRulesSetupError(f"invalid {field}")
    return value


def _text(value: Any, field: str, maximum: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise SettingRulesSetupError(f"invalid {field}")
    return value.strip()


def _integer(value: Any, field: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise SettingRulesSetupError(f"{field} must be an integer from {minimum} to {maximum}")
    return value


def _number(value: Any, field: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingRulesSetupError(f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise SettingRulesSetupError(f"{field} is outside its supported range")
    return result


def _object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise SettingRulesSetupError(f"{field} must be an object")
    return dict(value)


def _array(value: Any, field: str, cap: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > cap:
        raise SettingRulesSetupError(f"{field} must be an array with at most {cap} entries")
    return list(value)


def _ids(value: Any, field: str, cap: int = 128) -> list[str]:
    items = [_id(item, field) for item in _array(value, field, cap)]
    if len(items) != len(set(items)):
        raise SettingRulesSetupError(f"{field} contains duplicate identifiers")
    return items


def _namespaced(value: Any, field: str, prefix: str) -> str:
    result = _id(value, field)
    if not result.startswith(prefix):
        raise SettingRulesSetupError(f"{field} must use namespace prefix {prefix}")
    return result


def _exact(value: Any, field: str, keys: set[str]) -> dict[str, Any]:
    result = _object(value, field)
    if set(result) != keys:
        raise SettingRulesSetupError(f"{field} has an invalid shape")
    return result


def _world_time(value: str | datetime) -> str:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise SettingRulesSetupError("world_time must be an ISO datetime") from exc
    if parsed.tzinfo is None:
        raise SettingRulesSetupError("world_time must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def normalize_setting_rules_setup(raw: Any) -> dict[str, Any]:
    """Purely normalize and validate one closed optional content graph."""
    if not isinstance(raw, Mapping) or set(raw) != _TOP_KEYS:
        raise SettingRulesSetupError("setting rules setup has an invalid shape")
    if raw.get("contract") != SETTING_RULES_SETUP_VERSION:
        raise SettingRulesSetupError("unsupported setting rules setup contract")
    setup_id = _id(raw.get("setup_id"), "setup_id")
    prefix = setup_id + "."
    rules_version = raw.get("rules_version")
    if rules_version not in {"2014", "2024"}:
        raise SettingRulesSetupError("rules_version must be 2014 or 2024")

    objects: list[dict[str, Any]] = []
    object_ids: set[str] = set()
    for index, item in enumerate(_array(raw["objects"], "objects", _CAPS["objects"])):
        path = f"objects[{index}]"
        row = _exact(item, path, {"id", "name", "object_kind", "level", "tags", "metadata"})
        object_id = _namespaced(row["id"], path + ".id", prefix)
        if object_id in object_ids:
            raise SettingRulesSetupError("duplicate Rules object id")
        object_ids.add(object_id)
        if row["object_kind"] not in RulesKernel.OBJECT_KINDS:
            raise SettingRulesSetupError(path + ".object_kind is invalid")
        level = row["level"]
        if level is not None:
            # Rule objects include level-zero spells (cantrips); this is not
            # the character progression level, which still starts at one.
            level = _integer(level, path + ".level", 0, 20)
        tags = [_text(tag, path + ".tags", 80) for tag in _array(row["tags"], path + ".tags", 32)]
        if len(tags) != len(set(tags)):
            raise SettingRulesSetupError(path + ".tags contains duplicates")
        metadata = _object(row["metadata"], path + ".metadata")
        if "_setting_rules_setup" in metadata:
            raise SettingRulesSetupError(path + ".metadata uses a reserved key")
        objects.append({
            "id": object_id, "name": _text(row["name"], path + ".name"),
            "object_kind": str(row["object_kind"]), "level": level,
            "tags": tags, "metadata": metadata,
        })
    if not objects:
        raise SettingRulesSetupError("setting rules setup requires at least one object")
    object_level = {str(item["id"]): item["level"] for item in objects}

    activities: list[dict[str, Any]] = []
    activity_ids: set[str] = set()
    activity_keys = {
        "id", "name", "activity_type", "object_id", "activation", "attack", "save",
        "damage", "healing", "targeting", "consumption", "effects", "scaling",
        "special", "tags", "world_event_type", "enabled",
    }
    for index, item in enumerate(_array(raw["activities"], "activities", _CAPS["activities"])):
        path = f"activities[{index}]"
        row = _exact(item, path, activity_keys)
        activity_id = _namespaced(row["id"], path + ".id", prefix)
        if activity_id in activity_ids:
            raise SettingRulesSetupError("duplicate Rules activity id")
        activity_ids.add(activity_id)
        object_id = _id(row["object_id"], path + ".object_id")
        if object_id not in object_ids:
            raise SettingRulesSetupError(path + ".object_id is not declared by this setup")
        if row["activity_type"] not in RulesKernel.ACTIVITY_TYPES:
            raise SettingRulesSetupError(path + ".activity_type is invalid")
        if row["activation"] not in RulesKernel.ACTIVATIONS:
            raise SettingRulesSetupError(path + ".activation is invalid")
        if type(row["enabled"]) is not bool:
            raise SettingRulesSetupError(path + ".enabled must be boolean")
        special = _object(row["special"], path + ".special")
        if "_setting_rules_setup" in special:
            raise SettingRulesSetupError(path + ".special uses a reserved key")
        activity_tags = [_text(tag, path + ".tags", 80) for tag in _array(row["tags"], path + ".tags", 32)]
        if len(activity_tags) != len(set(activity_tags)):
            raise SettingRulesSetupError(path + ".tags contains duplicates")
        activities.append({
            "id": activity_id, "name": _text(row["name"], path + ".name"),
            "activity_type": str(row["activity_type"]), "object_id": object_id,
            "activation": str(row["activation"]),
            "attack": _object(row["attack"], path + ".attack"),
            "save": _object(row["save"], path + ".save"),
            "damage": _array(row["damage"], path + ".damage", 50),
            "healing": _array(row["healing"], path + ".healing", 50),
            "targeting": _object(row["targeting"], path + ".targeting"),
            "consumption": _array(row["consumption"], path + ".consumption", 50),
            "effects": _array(row["effects"], path + ".effects", RulesKernel.MAX_EFFECTS_PER_ACTIVITY),
            "scaling": _object(row["scaling"], path + ".scaling"),
            "special": special, "tags": activity_tags,
            "world_event_type": None if row["world_event_type"] is None else _id(row["world_event_type"], path + ".world_event_type"),
            "enabled": row["enabled"],
        })

    tracks: list[dict[str, Any]] = []
    track_ids: set[str] = set()
    for index, item in enumerate(_array(raw["tracks"], "tracks", _CAPS["tracks"])):
        path = f"tracks[{index}]"
        row = _exact(item, path, {"class_id", "supported_through_level", "starter_object_ids"})
        class_id = _namespaced(row["class_id"], path + ".class_id", prefix)
        if class_id in track_ids:
            raise SettingRulesSetupError("duplicate class track id")
        track_ids.add(class_id)
        starters = _ids(row["starter_object_ids"], path + ".starter_object_ids")
        if not set(starters).issubset(object_ids):
            raise SettingRulesSetupError(path + ".starter_object_ids references undeclared content")
        if any(object_level[object_id] not in {None, 0, 1} for object_id in starters):
            raise SettingRulesSetupError(path + ".starter_object_ids contains an above-level-1 object")
        tracks.append({
            "class_id": class_id,
            "supported_through_level": _integer(row["supported_through_level"], path + ".supported_through_level", 2, 20),
            "starter_object_ids": starters,
        })
    if not tracks:
        raise SettingRulesSetupError("setting rules setup requires at least one track")

    advancements: list[dict[str, Any]] = []
    advancement_ids: set[str] = set()
    levels_by_track: dict[str, set[int]] = {track_id: set() for track_id in track_ids}
    for index, item in enumerate(_array(raw["advancements"], "advancements", _CAPS["advancements"])):
        path = f"advancements[{index}]"
        row = _exact(item, path, {"id", "class_id", "level", "grant_object_ids", "resources", "metadata"})
        advancement_id = _namespaced(row["id"], path + ".id", prefix)
        if advancement_id in advancement_ids:
            raise SettingRulesSetupError("duplicate advancement id")
        advancement_ids.add(advancement_id)
        class_id = _id(row["class_id"], path + ".class_id")
        if class_id not in track_ids:
            raise SettingRulesSetupError(path + ".class_id is not declared")
        level = _integer(row["level"], path + ".level", 2, 20)
        if level in levels_by_track[class_id]:
            raise SettingRulesSetupError(path + " duplicates a class level")
        levels_by_track[class_id].add(level)
        grants = _ids(row["grant_object_ids"], path + ".grant_object_ids")
        if not set(grants).issubset(object_ids):
            raise SettingRulesSetupError(path + ".grant_object_ids references undeclared content")
        if any(
            object_level[object_id] is not None
            and int(object_level[object_id]) > level
            for object_id in grants
        ):
            raise SettingRulesSetupError(path + ".grant_object_ids contains an object above this level")
        metadata = _object(row["metadata"], path + ".metadata")
        if "_setting_rules_setup" in metadata:
            raise SettingRulesSetupError(path + ".metadata uses a reserved key")
        advancements.append({
            "id": advancement_id, "class_id": class_id, "level": level,
            "grant_object_ids": grants,
            "resources": _object(row["resources"], path + ".resources"),
            "metadata": metadata,
        })
    for track in tracks:
        expected = set(range(2, int(track["supported_through_level"]) + 1))
        if levels_by_track[track["class_id"]] != expected:
            raise SettingRulesSetupError(
                f"track {track['class_id']} must define every advancement level 2..{track['supported_through_level']}"
            )

    bindings: list[dict[str, str]] = []
    bound_characters: set[str] = set()
    for index, item in enumerate(_array(raw["progression_bindings"], "progression_bindings", _CAPS["progression_bindings"])):
        path = f"progression_bindings[{index}]"
        row = _exact(item, path, {"character_id", "class_id"})
        character_id = _id(row["character_id"], path + ".character_id")
        class_id = _id(row["class_id"], path + ".class_id")
        if character_id in bound_characters or class_id not in track_ids:
            raise SettingRulesSetupError(path + " is duplicate or references an unknown track")
        bound_characters.add(character_id)
        bindings.append({"character_id": character_id, "class_id": class_id})

    educator_grants: list[dict[str, str]] = []
    educator_pairs: set[tuple[str, str]] = set()
    for index, item in enumerate(_array(raw["educator_grants"], "educator_grants", _CAPS["educator_grants"])):
        path = f"educator_grants[{index}]"
        row = _exact(item, path, {"educator_id", "object_id"})
        pair = (_id(row["educator_id"], path + ".educator_id"), _id(row["object_id"], path + ".object_id"))
        if pair in educator_pairs or pair[1] not in object_ids:
            raise SettingRulesSetupError(path + " is duplicate or references an undeclared object")
        educator_pairs.add(pair)
        educator_grants.append({"educator_id": pair[0], "object_id": pair[1]})

    offerings: list[dict[str, Any]] = []
    offering_ids: set[str] = set()
    offering_keys = {
        "id", "educator_id", "location_id", "rule_object_id", "required_minutes",
        "session_minutes", "currency_key", "price", "provider_faction_id",
        "knowledge_fact_id", "waiver_policy_id", "waiver_source_id", "waiver_reason",
        "active", "metadata",
    }
    for index, item in enumerate(_array(raw["teaching_offerings"], "teaching_offerings", _CAPS["teaching_offerings"])):
        path = f"teaching_offerings[{index}]"
        row = _exact(item, path, offering_keys)
        offering_id = _namespaced(row["id"], path + ".id", prefix)
        if offering_id in offering_ids:
            raise SettingRulesSetupError("duplicate teaching offering id")
        offering_ids.add(offering_id)
        educator_id = _id(row["educator_id"], path + ".educator_id")
        object_id = _id(row["rule_object_id"], path + ".rule_object_id")
        if (educator_id, object_id) not in educator_pairs:
            raise SettingRulesSetupError(path + " requires its explicit educator grant")
        required = _integer(row["required_minutes"], path + ".required_minutes", 1, 525_600)
        session = _integer(row["session_minutes"], path + ".session_minutes", 1, 525_600)
        if session > required:
            raise SettingRulesSetupError(path + ".session_minutes exceeds required_minutes")
        if type(row["active"]) is not bool:
            raise SettingRulesSetupError(path + ".active must be boolean")
        optional_ids = {}
        for key in ("provider_faction_id", "knowledge_fact_id", "waiver_policy_id", "waiver_source_id"):
            optional_ids[key] = None if row[key] is None else _id(row[key], path + "." + key)
        waiver_reason = row["waiver_reason"]
        if waiver_reason is not None:
            waiver_reason = _text(waiver_reason, path + ".waiver_reason", 500)
        price = _number(row["price"], path + ".price", 0, 1_000_000_000)
        if price == 0 and not (
            optional_ids["waiver_policy_id"] is not None
            and optional_ids["waiver_source_id"] is not None
            and waiver_reason is not None
        ):
            raise SettingRulesSetupError(
                path + " requires an explicit authored waiver when price is zero"
            )
        metadata = _object(row["metadata"], path + ".metadata")
        if "_setting_rules_setup" in metadata:
            raise SettingRulesSetupError(path + ".metadata uses a reserved key")
        offerings.append({
            "id": offering_id, "educator_id": educator_id,
            "location_id": _id(row["location_id"], path + ".location_id"),
            "rule_object_id": object_id, "required_minutes": required,
            "session_minutes": session, "currency_key": _id(row["currency_key"], path + ".currency_key"),
            "price": price,
            **optional_ids, "waiver_reason": waiver_reason, "active": row["active"],
            "metadata": metadata,
        })

    all_ids = list(object_ids | activity_ids | advancement_ids | offering_ids | track_ids)
    if len(all_ids) != len(object_ids) + len(activity_ids) + len(advancement_ids) + len(offering_ids) + len(track_ids):
        raise SettingRulesSetupError("setting rules content identifiers must be globally unique")

    normalized = {
        "contract": SETTING_RULES_SETUP_VERSION, "setup_id": setup_id,
        "rules_version": rules_version, "objects": objects, "activities": activities,
        "tracks": tracks, "advancements": advancements,
        "progression_bindings": bindings, "educator_grants": educator_grants,
        "teaching_offerings": offerings,
    }
    return normalized


def _provenance(setup: Mapping[str, Any], content_digest: str) -> dict[str, str]:
    return {
        "contract": SETTING_RULES_SETUP_VERSION,
        "setup_id": str(setup["setup_id"]),
        "content_digest": content_digest,
    }


def _stored_provenance(engine: Any, raw: Any) -> dict[str, Any] | None:
    try:
        decoded = engine._loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(decoded, Mapping):
        return None
    value = decoded.get("_setting_rules_setup")
    return dict(value) if isinstance(value, Mapping) else None


def _guard_collision(
    engine: Any, row: sqlite3.Row | None, raw_metadata: Any,
    expected: Mapping[str, str], label: str,
) -> bool:
    """Return True for an exact setup replay; reject every other collision."""
    if row is None:
        return False
    if _stored_provenance(engine, raw_metadata) != dict(expected):
        raise SettingRulesSetupError(f"{label} collides with pre-existing content")
    return True


def register_setting_rules_setup_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
    raw: Any,
    *,
    revision: int,
    world_time: str | datetime,
) -> dict[str, Any]:
    """Validate and install one optional Rules setup in the caller transaction."""
    if not db.in_transaction:
        raise RuntimeError("setting rules setup requires an outer transaction")
    campaign_id = _id(campaign_id, "campaign_id")
    if type(revision) is not int or revision < 0:
        raise SettingRulesSetupError("revision must be a non-negative integer")
    when = _world_time(world_time)
    setup = normalize_setting_rules_setup(raw)
    content_digest = _digest(setup)
    provenance = _provenance(setup, content_digest)
    if db.execute("SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)).fetchone() is None:
        raise SettingRulesSetupError("unknown campaign")

    # Preflight every collision and live reference before the first mutation.
    existing_objects: set[str] = set()
    for item in setup["objects"]:
        row = db.execute(
            "SELECT metadata_json FROM rule_objects WHERE campaign_id=? AND id=?",
            (campaign_id, item["id"]),
        ).fetchone()
        if _guard_collision(engine, row, row["metadata_json"] if row else None, provenance, f"object {item['id']}"):
            existing_objects.add(str(item["id"]))
    existing_activities: set[str] = set()
    for item in setup["activities"]:
        row = db.execute(
            "SELECT special_json FROM rule_activities WHERE campaign_id=? AND id=?",
            (campaign_id, item["id"]),
        ).fetchone()
        if _guard_collision(engine, row, row["special_json"] if row else None, provenance, f"activity {item['id']}"):
            existing_activities.add(str(item["id"]))
    existing_advancements: set[str] = set()
    for item in setup["advancements"]:
        row = db.execute(
            "SELECT metadata_json FROM rule_advancements WHERE campaign_id=? AND id=?",
            (campaign_id, item["id"]),
        ).fetchone()
        if _guard_collision(engine, row, row["metadata_json"] if row else None, provenance, f"advancement {item['id']}"):
            existing_advancements.add(str(item["id"]))
    existing_offerings: set[str] = set()
    for item in setup["teaching_offerings"]:
        row = db.execute(
            "SELECT metadata_json FROM institution_teaching_offerings WHERE campaign_id=? AND id=?",
            (campaign_id, item["id"]),
        ).fetchone()
        if _guard_collision(engine, row, row["metadata_json"] if row else None, provenance, f"offering {item['id']}"):
            existing_offerings.add(str(item["id"]))

    rules = RulesKernel(engine)
    track_by_id = {str(item["class_id"]): item for item in setup["tracks"]}
    binding_rows: dict[str, sqlite3.Row | None] = {}
    for binding in setup["progression_bindings"]:
        character_id = str(binding["character_id"])
        actor = db.execute(
            "SELECT level,status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        progression = db.execute(
            "SELECT mode,xp,pending_level,class_id FROM character_progression WHERE campaign_id=? AND character_id=?",
            (campaign_id, character_id),
        ).fetchone()
        if (
            actor is None
            or int(actor["level"]) != 1 or str(actor["status"]) != "alive" or int(actor["hp"] or 0) <= 0
        ):
            raise SettingRulesSetupError(
                "progression binding requires a living capable level-1 character"
            )
        if progression is not None and (
            progression["pending_level"] is not None
            or (
                progression["class_id"] is not None
                and str(progression["class_id"]) != binding["class_id"]
            )
        ):
            raise SettingRulesSetupError(
                "progression binding conflicts with existing progression authority"
            )
        # Missing actor profiles inherit RulesKernel's campaign config (whose
        # read-only fallback is 2024); do not assume absence always means 2024.
        profile = rules._profile_db(db, campaign_id, "character", character_id)
        if str(profile["rules_version"]) != setup["rules_version"]:
            raise SettingRulesSetupError("progression binding rules version is incompatible")
        binding_rows[character_id] = progression

    educators = {str(item["educator_id"]) for item in setup["educator_grants"]}
    educator_rows: dict[str, sqlite3.Row] = {}
    for educator_id in educators:
        row = db.execute(
            "SELECT status,hp,location,faction_id FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, educator_id),
        ).fetchone()
        if row is None or str(row["status"]) != "alive" or int(row["hp"] or 0) <= 0:
            raise SettingRulesSetupError("educator grant requires a living capable NPC")
        educator_rows[educator_id] = row
    training = TrainingKernel(engine)
    for offering in setup["teaching_offerings"]:
        educator = educator_rows[str(offering["educator_id"])]
        location = db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, offering["location_id"]),
        ).fetchone()
        if location is None or str(educator["location"]) != offering["location_id"]:
            raise SettingRulesSetupError("teaching offering requires its exact live educator location")
        faction_id = offering["provider_faction_id"]
        if faction_id is not None:
            faction = db.execute(
                "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                (campaign_id, faction_id),
            ).fetchone()
            if faction is None or str(educator["faction_id"] or "") != faction_id:
                raise SettingRulesSetupError("teaching provider faction does not back the educator")
        if offering["knowledge_fact_id"] is not None:
            training._validate_knowledge_fact_db(
                db, campaign_id, str(offering["educator_id"]), str(offering["knowledge_fact_id"])
            )
        training._policy(
            offering["waiver_policy_id"], offering["waiver_source_id"], offering["waiver_reason"]
        )

    # Fresh authoring inserts characters directly. Only after every other
    # collision/reference preflight succeeds may the existing progression
    # owner initialize a missing row at the level-1 XP floor.
    world_systems = WorldSystemsKernel(engine)
    for binding in setup["progression_bindings"]:
        character_id = str(binding["character_id"])
        if binding_rows[character_id] is not None:
            continue
        actor, progression = world_systems._progression_db(
            db, campaign_id, character_id
        )
        if (
            int(actor["level"]) != 1
            or progression["pending_level"] is not None
            or progression["class_id"] is not None
        ):
            raise SettingRulesSetupError(
                "progression owner did not initialize a neutral level-1 state"
            )
        binding_rows[character_id] = progression

    created = {"objects": 0, "activities": 0, "advancements": 0, "offerings": 0}
    for item in setup["objects"]:
        if item["id"] in existing_objects:
            continue
        metadata = dict(item["metadata"])
        metadata["_setting_rules_setup"] = provenance
        rules.define_object_db(
            db, campaign_id, item["id"], item["name"], item["object_kind"],
            rules_version=setup["rules_version"], level=item["level"],
            source="setting_rules_setup", source_ref=setup["setup_id"],
            tags=item["tags"], metadata=metadata,
        )
        created["objects"] += 1
    for item in setup["activities"]:
        if item["id"] in existing_activities:
            continue
        special = dict(item["special"])
        special["_setting_rules_setup"] = provenance
        rules.define_activity_db(
            db, campaign_id, item["id"], item["name"], item["activity_type"],
            object_id=item["object_id"], activation=item["activation"],
            rules_version=setup["rules_version"], attack=item["attack"], save=item["save"],
            damage=item["damage"], healing=item["healing"], targeting=item["targeting"],
            consumption=item["consumption"], effects=item["effects"], scaling=item["scaling"],
            special=special, tags=item["tags"], world_event_type=item["world_event_type"],
            enabled=item["enabled"],
        )
        created["activities"] += 1
    for item in setup["advancements"]:
        if item["id"] in existing_advancements:
            continue
        metadata = dict(item["metadata"])
        metadata["_setting_rules_setup"] = provenance
        metadata["supported_through_level"] = int(track_by_id[item["class_id"]]["supported_through_level"])
        rules.define_advancement_db(
            db, campaign_id, item["id"], item["class_id"], item["level"],
            rules_version=setup["rules_version"], grant_objects=item["grant_object_ids"],
            resources=item["resources"], metadata=metadata,
        )
        created["advancements"] += 1

    source = f"setting_rules_setup:{setup['setup_id']}:{content_digest}"
    bound = 0
    starter_grants = 0
    for binding in setup["progression_bindings"]:
        character_id = str(binding["character_id"])
        if binding_rows[character_id]["class_id"] is None:
            db.execute(
                "UPDATE character_progression SET class_id=?,updated_at=? WHERE campaign_id=? AND character_id=? AND class_id IS NULL",
                (binding["class_id"], engine._now(), campaign_id, character_id),
            )
            bound += 1
        for object_id in track_by_id[binding["class_id"]]["starter_object_ids"]:
            owned = db.execute(
                "SELECT 1 FROM rule_actor_objects WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND object_id=?",
                (campaign_id, character_id, object_id),
            ).fetchone()
            if owned is not None:
                continue
            rules.grant_object_db(
                db, campaign_id, "character", character_id, object_id,
                source=source, metadata={"_setting_rules_setup": provenance, "purpose": "level_1_starter"},
                revision=revision, when=when, preserve_existing=True,
            )
            starter_grants += 1
    educator_grants = 0
    for grant in setup["educator_grants"]:
        owned = db.execute(
            "SELECT 1 FROM rule_actor_objects WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND object_id=?",
            (campaign_id, grant["educator_id"], grant["object_id"]),
        ).fetchone()
        if owned is not None:
            continue
        rules.grant_object_db(
            db, campaign_id, "npc", grant["educator_id"], grant["object_id"],
            source=source, metadata={"_setting_rules_setup": provenance, "purpose": "educator_authority"},
            revision=revision, when=when, preserve_existing=True,
        )
        educator_grants += 1
    for offering in setup["teaching_offerings"]:
        if offering["id"] in existing_offerings:
            continue
        metadata = dict(offering["metadata"])
        metadata["_setting_rules_setup"] = provenance
        training._save_offering_db(
            db, campaign_id, offering["id"], educator_id=offering["educator_id"],
            location_id=offering["location_id"], rule_object_id=offering["rule_object_id"],
            required_minutes=offering["required_minutes"], session_minutes=offering["session_minutes"],
            currency_key=offering["currency_key"], price=offering["price"],
            provider_faction_id=offering["provider_faction_id"],
            knowledge_fact_id=offering["knowledge_fact_id"],
            waiver_policy_id=offering["waiver_policy_id"], waiver_source_id=offering["waiver_source_id"],
            waiver_reason=offering["waiver_reason"], active=offering["active"],
            metadata=metadata, when=when,
        )
        created["offerings"] += 1
    changed = sum(created.values()) + bound + starter_grants + educator_grants
    return {
        "contract": SETTING_RULES_SETUP_VERSION,
        "setup_id": setup["setup_id"], "content_digest": content_digest,
        "rules_version": setup["rules_version"], "created": created,
        "progression_bindings_created": bound,
        "starter_grants_created": starter_grants,
        "educator_grants_created": educator_grants,
        "idempotent_replay": changed == 0,
    }


__all__ = [
    "SETTING_RULES_SETUP_VERSION",
    "SettingRulesSetupError",
    "normalize_setting_rules_setup",
    "register_setting_rules_setup_db",
]
