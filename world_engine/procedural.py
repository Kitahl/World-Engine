from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

GENERATION_CONTRACT_VERSION = "WEGEN-2.0"
SUPPORTED_GENERATION_CONTRACTS = frozenset(
    {"WEGEN-1.0", "WEGEN-1.1", "WEGEN-1.2", GENERATION_CONTRACT_VERSION}
)

_CONFIG_DEFAULTS = {
    "location_count": 6,
    "faction_count": 3,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 2,
}
_CONFIG_BOUNDS = {
    "location_count": (3, 20),
    "faction_count": (2, 8),
    "npcs_per_faction": (1, 5),
    "resource_count": (1, 40),
    "quest_count": (1, 8),
}
_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_PROFILE_LIMITS = {
    "title": 120,
    "premise": 2_000,
    "tone": 120,
    "magic": 120,
    "player_name": 120,
    "player_concept": 500,
    "player_ancestry": 120,
}
_SETTING_SECTIONS = ("locations", "factions", "npcs")
_SETTING_TEXT_LIMITS = {"name": 120, "description": 1_000}

_PLACE_PREFIXES = ("Amber", "Ash", "Briar", "Cinder", "Dawn", "Elder", "Frost", "Gloam", "High", "Iron", "Juniper", "Kings", "Lark", "Moon", "North", "Oak")
_PLACE_SUFFIXES = ("Cross", "Deep", "Fen", "Ford", "Gate", "Harbor", "Hollow", "Keep", "March", "Reach", "Spire", "Vale", "Watch", "Wood")
_REGIONS = ("Borderlands", "Green March", "High Country", "Low Vale", "North Reach", "Old Coast")
_FACTION_ADJECTIVES = ("Azure", "Brass", "Ember", "Grey", "Ivory", "Jade", "Sable", "Silver", "Verdant")
_FACTION_NOUNS = ("Accord", "Circle", "Company", "Concord", "Keepers", "League", "Order", "Wardens")
_PERSON_FIRST = ("Ader", "Bran", "Cerys", "Dara", "Elian", "Fara", "Galen", "Hesta", "Ilya", "Joren", "Kara", "Lio", "Mara", "Neris", "Orin", "Pella")
_PERSON_LAST = ("Ashdown", "Blackmere", "Cairn", "Dunlow", "Everly", "Fenwick", "Grey", "Harrow", "Kestrel", "Lorne", "Morrow", "North", "Quill", "Rook")
_RAW_ITEMS = (("grain", "Field Grain"), ("ore", "Iron Ore"), ("herbs", "Medicinal Herbs"), ("timber", "Seasoned Timber"))
_PRODUCT_ITEMS = (("provisions", "Travel Provisions"),)
_LODGING_CUES = ("inn", "roadhouse", "lodge", "lodging", "hostel", "hotel", "tavern")
_LODGING_SITE = rf"\b(?:{'|'.join(_LODGING_CUES)})s?\b"
_NO_LODGING = re.compile(
    rf"\b(?:no|not|without|former|abandoned|closed|ruined)\s+(?:an?\s+)?{_LODGING_SITE}"
    rf"|{_LODGING_SITE}\s+(?:is\s+)?(?:closed|abandoned|ruined)\b"
)
# A job title at the start of a statement can identify its subject. References
# to people, places and goods elsewhere in the text are not assignments.
_PROVIDER_TITLE = re.compile(
    r"(?:(?:works|serves) as |(?:she|he) is |they are )?"
    r"(?:(?:a|an|the) )?(?:(?:local|village|town|roadside|travelling|traveling|caravan|market) )?"
    r"(?:(?P<market>merchant|trader|vendor|shop[ -]?keeper|peddler)"
    r"|(?P<lodging>(?:inn|tavern|roadhouse|lodge|hotel|hostel)[ -]?keeper|hosteller|hotelier|lodging provider))"
    r"(?=$|,| (?:and|who|at|of|from|in|with|for)\b)"
)
_GENERATED_INTERACTION_VERSION = 1
_STANCES = ("allied", "neutral", "rival")
_BIOMES = ("forest", "plains", "coast", "highlands", "wetlands", "desert", "tundra")
_BIOME_CLIMATE = {
    "forest": "temperate",
    "plains": "temperate",
    "coast": "coastal",
    "highlands": "alpine",
    "wetlands": "coastal",
    "desert": "arid",
    "tundra": "arctic",
}
_BIOME_REGION = {
    "forest": "Green March",
    "plains": "Borderlands",
    "coast": "Old Coast",
    "highlands": "High Country",
    "wetlands": "Low Vale",
    "desert": "Borderlands",
    "tundra": "North Reach",
}
_BIOME_NEIGHBORS = {
    "forest": ("forest", "plains", "wetlands", "highlands", "tundra"),
    "plains": ("forest", "plains", "coast", "highlands", "wetlands", "desert"),
    "coast": ("plains", "coast", "wetlands", "desert"),
    "highlands": ("forest", "plains", "highlands", "tundra"),
    "wetlands": ("forest", "plains", "coast", "wetlands"),
    "desert": ("plains", "coast", "desert"),
    "tundra": ("forest", "highlands", "tundra"),
}
_SPATIAL_BIOME_TO_WORLD = {
    "ocean": "coast",
    "coast": "coast",
    "beach": "coast",
    "desert": "desert",
    "plains": "plains",
    "forest": "forest",
    "swamp": "wetlands",
    "hills": "highlands",
    "mountain": "highlands",
    "tundra": "tundra",
    "snow": "tundra",
    "river": "wetlands",
    "lake": "wetlands",
}
_SPATIAL_TERRAIN_CLIMATES = {
    "forest": "temperate",
    "plains": "temperate",
    "coast": "coastal",
    "highlands": "alpine",
    "wetlands": "coastal",
    "desert": "arid",
    "tundra": "arctic",
}
_SPATIAL_CLIMATE_CONFIG = {
    "temperate": {"temperature": 0.0, "moisture": 0.55, "polar_cold": 0.0},
    "coastal": {
        "temperature": 0.2,
        "moisture": 0.65,
        "polar_cold": 0.1,
        "river_density": 0.7,
        "lake_density": 0.6,
    },
    "alpine": {
        "temperature": -0.05,
        "moisture": 0.2,
        "polar_cold": 0.1,
        "mountain_density": 0.9,
    },
    "arid": {"temperature": 0.65, "moisture": -0.8, "polar_cold": 0.0},
    "arctic": {"temperature": -0.65, "moisture": 0.0, "polar_cold": 1.0},
}
_SPATIAL_RELATIONSHIP_SCALE = {
    "nearby": {"width": 32, "height": 24, "miles_per_unit": 0.25},
    "regional": {"width": 96, "height": 64, "miles_per_unit": 5.0},
}
_DEFAULT_FREIGHT_RENT_MINUTES = 30 * 24 * 60


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    return text or "generated"


def _location_supports_lodging(location: Mapping[str, Any]) -> bool:
    """Recognize explicit lodging or settlement context without recasting wild sites."""

    text = " ".join(
        str(location.get(key) or "") for key in ("name", "description")
    ).casefold()
    if _NO_LODGING.search(text):
        return False
    if re.search(_LODGING_SITE, text):
        return True
    return bool(re.search(r"\b(?:settlement|village|town|city|hamlet|borough)\b", text)
                and not re.search(r"\b(?:mine|cave|ruins?|wilderness|wilds|shrine)\b", text))


def _explicit_provider_roles(value: Any) -> set[str]:
    """Infer only roles the authored description actually states."""

    roles: set[str] = set()
    for statement in re.split(r"[.!?;\n]", str(value or "").casefold()):
        text = " ".join(statement.split())
        while match := _PROVIDER_TITLE.match(text):
            roles.add(match.lastgroup)
            tail = text[match.end():]
            if not tail.startswith(" and "):
                break
            text = tail[5:]
    return roles


def _npc_provider_roles(npc: Mapping[str, Any]) -> set[str]:
    stats = npc.get("stats")
    explicit = stats.get("provider_roles", []) if isinstance(stats, Mapping) else []
    roles = {
        str(role).strip().casefold()
        for role in explicit
        if str(role).strip().casefold() in {"market", "lodging"}
    }
    roles.update(_explicit_provider_roles(npc.get("description")))
    return roles


def _generated_lodging_row(
    generator: ProceduralWorldGenerator,
    *,
    seed: str,
    namespace: str,
    location: Mapping[str, Any],
    location_index: int,
    provider_npc_id: str,
) -> dict[str, Any]:
    population = float((location.get("state") or {}).get("population", 80))
    capacity = max(1, min(12, math.ceil(max(1.0, population) / 100.0)))
    price = round(
        0.75
        + (
            generator._number(seed, namespace, "lodging-price", location_index)
            % 226
        )
        / 100.0,
        2,
    )
    location_name = str(location["name"])
    explicit_lodging_name = any(cue in location_name.casefold() for cue in _LODGING_CUES)
    service_name = location_name if explicit_lodging_name else f"{location_name} Lodging"
    return {
        "id": f"{namespace}__lodging_{location_index + 1:02d}",
        "location_id": str(location["id"]),
        "kind": "lodging",
        "name": service_name,
        "operator_id": provider_npc_id,
        "inventory": [],
        "schedule": {},
        "state": {
            "generated_namespace": namespace,
            "interaction_seed_version": _GENERATED_INTERACTION_VERSION,
            "active": True,
            "visibility": "public",
            "provider_npc_id": provider_npc_id,
            "lodging": {
                "price": price,
                "currency_key": "gp",
                "capacity": capacity,
                "reservations": [],
                "duration_minutes": 480,
                "credit_owner": {"kind": "npc", "id": provider_npc_id},
            },
            "building": {
                "kind": "lodging",
                "access": "public",
                "description": f"Public access to the registered {service_name} service.",
            },
        },
    }


def repair_generated_interactions_db(
    engine: Any,
    db: sqlite3.Connection,
    campaign_id: str,
) -> dict[str, Any]:
    """Explicit, idempotent repair for pre-interaction generated campaigns.

    The caller must own a write transaction. Only deterministic IDs belonging to
    the campaign's recorded generation namespace are considered; authored rows
    and existing provider bindings are never replaced.
    """

    campaign_id = engine._clean_id(campaign_id)
    bible_row = db.execute(
        "SELECT bible_json FROM world_bible WHERE campaign_id=?", (campaign_id,)
    ).fetchone()
    bible = engine._loads(bible_row["bible_json"] or "{}") if bible_row else {}
    if not isinstance(bible, dict):
        bible = {}
    seed = bible.get("generation_seed")
    namespace = bible.get("generation_namespace")
    config = bible.get("generation_config")
    if (
        not isinstance(seed, (str, int))
        or not isinstance(namespace, str)
        or not _NAMESPACE_RE.fullmatch(namespace)
        or not isinstance(config, dict)
    ):
        return {
            "campaign_id": campaign_id,
            "eligible": False,
            "changed": False,
            "providers_created": 0,
            "providers_profiled": 0,
            "markets_linked": 0,
            "lodging_created": 0,
            "conflicts": [],
            "revision": None,
        }
    try:
        location_count = int(config["location_count"])
    except (KeyError, TypeError, ValueError):
        location_count = 0
    if not 1 <= location_count <= _CONFIG_BOUNDS["location_count"][1]:
        return {
            "campaign_id": campaign_id,
            "eligible": False,
            "changed": False,
            "providers_created": 0,
            "providers_profiled": 0,
            "markets_linked": 0,
            "lodging_created": 0,
            "conflicts": [],
            "revision": None,
        }

    generator = ProceduralWorldGenerator()
    normalized_seed = generator.normalize_seed(seed)
    expected_location_ids = [
        f"{namespace}__location_{index + 1:02d}" for index in range(location_count)
    ]
    location_index_by_id = {
        location_id: index for index, location_id in enumerate(expected_location_ids)
    }
    placeholders = ",".join("?" for _ in expected_location_ids)
    location_rows = db.execute(
        f"SELECT id,name,description,state_json FROM locations "
        f"WHERE campaign_id=? AND id IN ({placeholders}) ORDER BY id",
        (campaign_id, *expected_location_ids),
    ).fetchall()
    locations = []
    for row in location_rows:
        locations.append(
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "description": str(row["description"] or ""),
                "state": engine._loads(row["state_json"] or "{}"),
            }
        )

    faction_rows = db.execute(
        "SELECT id FROM factions WHERE campaign_id=? AND id LIKE ? ORDER BY id",
        (campaign_id, f"{namespace}__faction_%"),
    ).fetchall()
    faction_ids = [str(row["id"]) for row in faction_rows]
    setting_spec = bible.get("setting_spec")
    authored_descriptions: dict[str, str] = {}
    if isinstance(setting_spec, Mapping) and isinstance(setting_spec.get("npcs"), list):
        for index, npc in enumerate(setting_spec["npcs"]):
            if isinstance(npc, Mapping):
                authored_descriptions[f"{namespace}__npc_{index + 1:02d}"] = str(
                    npc.get("description") or ""
                )
    now = engine._now()
    campaign_row = db.execute(
        "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone()
    repair_revision = int(campaign_row["revision"]) + 1
    repair_world_time = datetime.fromisoformat(str(campaign_row["world_time"]))
    providers_created = 0
    providers_profiled = 0
    markets_linked = 0
    lodging_created = 0
    conflicts: list[dict[str, str]] = []

    # A repaired provider may be marked humanoid only when this campaign
    # already carries the explicit generated-human actor profile. The service
    # role or an NPC-shaped identifier is not body-plan evidence.
    generated_citizen_archetype = f"{namespace}__archetype_citizen"
    profile_rows = db.execute(
        """SELECT p.body_tags_json,p.slot_capacities_json,p.manipulators_json,
                  p.diet_json,p.carrying_capacity_kg
           FROM item_actor_profiles AS p
           JOIN npcs AS n
             ON n.campaign_id=p.campaign_id AND n.id=p.actor_id
           WHERE p.campaign_id=? AND p.actor_kind='npc' AND p.enabled=1
             AND n.archetype_id=? AND n.id LIKE ?
           ORDER BY n.id""",
        (campaign_id, generated_citizen_archetype, f"{namespace}__npc_%"),
    ).fetchall()
    generated_humanoid_profile: dict[str, Any] | None = None
    decoded_profiles: dict[str, dict[str, Any]] = {}
    for row in profile_rows:
        profile = {
            "body_tags": engine._loads(row["body_tags_json"] or "[]"),
            "slot_capacities": engine._loads(row["slot_capacities_json"] or "{}"),
            "manipulators": engine._loads(row["manipulators_json"] or "{}"),
            "diet": engine._loads(row["diet_json"] or "{}"),
            "carrying_capacity_kg": row["carrying_capacity_kg"],
        }
        if "humanoid" in {str(tag) for tag in profile["body_tags"]}:
            decoded_profiles[engine._dumps(profile)] = profile
    if len(decoded_profiles) == 1:
        generated_humanoid_profile = next(iter(decoded_profiles.values()))

    for location in locations:
        location_id = str(location["id"])
        location_index = location_index_by_id[location_id]
        market_id = f"{namespace}__market_{location_index + 1:02d}"
        market = db.execute(
            "SELECT location_id,state_json FROM economy_markets WHERE campaign_id=? AND id=?",
            (campaign_id, market_id),
        ).fetchone()
        market_state = (
            engine._loads(market["state_json"] or "{}") if market else {}
        )
        market_state = market_state if isinstance(market_state, dict) else {}
        needs_market_provider = bool(
            market
            and str(market["location_id"]) == location_id
            and market_state.get("generated_namespace") == namespace
            and not market_state.get("provider_npc_id")
        )
        existing_lodging = db.execute(
            """SELECT id FROM town_services
               WHERE campaign_id=? AND location_id=? AND lower(kind) IN ('lodging','inn','tavern')
               ORDER BY id LIMIT 1""",
            (campaign_id, location_id),
        ).fetchone()
        needs_lodging_provider = bool(
            _location_supports_lodging(location) and not existing_lodging
        )

        role_candidates: dict[str, list[str]] = {"market": [], "lodging": []}
        for candidate in db.execute(
            """SELECT id,stats_json FROM npcs
               WHERE campaign_id=? AND location=? AND id LIKE ?
                 AND status='alive' AND hp>0 ORDER BY id""",
            (campaign_id, location_id, f"{namespace}__npc_%"),
        ).fetchall():
            candidate_id = str(candidate["id"])
            candidate_stats = engine._loads(candidate["stats_json"] or "{}")
            roles = _npc_provider_roles(
                {
                    "stats": candidate_stats,
                    "description": authored_descriptions.get(candidate_id, ""),
                }
            )
            for role in roles:
                role_candidates[role].append(candidate_id)

        required_roles = set()
        if needs_market_provider and not role_candidates["market"]:
            required_roles.add("market")
        if needs_lodging_provider and not role_candidates["lodging"]:
            required_roles.add("lodging")
        generic_provider_id = f"{namespace}__npc_provider_{location_index + 1:02d}"
        existing_provider = db.execute(
            """SELECT location,archetype_id,stats_json FROM npcs
               WHERE campaign_id=? AND id=?""",
            (campaign_id, generic_provider_id),
        ).fetchone()
        if existing_provider is not None and generated_humanoid_profile is not None:
            provider_stats = engine._loads(existing_provider["stats_json"] or "{}")
            provider_roles = provider_stats.get("provider_roles", []) if isinstance(provider_stats, dict) else []
            generated_provider = (
                isinstance(provider_stats, dict)
                and str(existing_provider["location"]) == location_id
                and provider_stats.get("generated_namespace") == namespace
                and provider_stats.get("interaction_seed_version")
                == _GENERATED_INTERACTION_VERSION
                and isinstance(provider_roles, list)
                and bool(provider_roles)
                and set(provider_roles) <= {"market", "lodging"}
                and existing_provider["archetype_id"] in (
                    None, generated_citizen_archetype
                )
            )
            if generated_provider and provider_stats.get("body_plan") is None:
                from .item_policies import ItemPolicyKernel

                provider_stats["body_plan"] = "humanoid"
                db.execute(
                    """UPDATE npcs SET archetype_id=?,stats_json=?,updated_at=?
                       WHERE campaign_id=? AND id=?""",
                    (
                        generated_citizen_archetype,
                        engine._dumps(provider_stats),
                        now,
                        campaign_id,
                        generic_provider_id,
                    ),
                )
                ItemPolicyKernel(engine).configure_actor_profile_db(
                    db,
                    campaign_id,
                    "npc",
                    generic_provider_id,
                    **generated_humanoid_profile,
                )
                providers_profiled += 1
        if required_roles:
            collision = db.execute(
                    "SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, generic_provider_id),
            ).fetchone()
            if collision:
                conflicts.append(
                    {"location_id": location_id, "npc_id": generic_provider_id}
                )
            else:
                first = generator._pick(
                    _PERSON_FIRST,
                    normalized_seed,
                    namespace,
                    "interaction-provider-first",
                    location_index,
                )
                last = generator._pick(
                    _PERSON_LAST,
                    normalized_seed,
                    namespace,
                    "interaction-provider-last",
                    location_index,
                )
                hp = 8 + generator._number(
                    normalized_seed,
                    namespace,
                    "interaction-provider-hp",
                    location_index,
                ) % 9
                faction_id = (
                    faction_ids[location_index % len(faction_ids)]
                    if faction_ids
                    else None
                )
                db.execute(
                    """INSERT INTO npcs(
                           campaign_id,id,name,hp,max_hp,ac,location,faction_id,attitude,
                           stats_json,conditions_json,beliefs_json,goals_json,routine_json,
                           memory_json,importance,archetype_id,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        campaign_id,
                        generic_provider_id,
                        f"{first} {last}",
                        hp,
                        16,
                        10,
                        location_id,
                        faction_id,
                        0,
                        engine._dumps(
                            {
                                "generated_namespace": namespace,
                                "interaction_seed_version": _GENERATED_INTERACTION_VERSION,
                                "provider_roles": sorted(required_roles),
                                **(
                                    {"body_plan": "humanoid"}
                                    if generated_humanoid_profile is not None
                                    else {}
                                ),
                            }
                        ),
                        "[]",
                        "[]",
                        engine._dumps(["provide a registered local service"]),
                        "{}",
                        "[]",
                        "supporting",
                        (
                            generated_citizen_archetype
                            if generated_humanoid_profile is not None
                            else None
                        ),
                        now,
                    ),
                )
                if generated_humanoid_profile is not None:
                    from .item_policies import ItemPolicyKernel

                    ItemPolicyKernel(engine).configure_actor_profile_db(
                        db,
                        campaign_id,
                        "npc",
                        generic_provider_id,
                        **generated_humanoid_profile,
                    )
                for role in required_roles:
                    role_candidates[role].append(generic_provider_id)
                providers_created += 1

        if needs_market_provider and role_candidates["market"]:
            provider_id = min(role_candidates["market"])
            market_state["provider_npc_id"] = provider_id
            market_state["interaction_seed_version"] = _GENERATED_INTERACTION_VERSION
            db.execute(
                "UPDATE economy_markets SET state_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                (engine._dumps(market_state), now, campaign_id, market_id),
            )
            markets_linked += 1

        if not needs_lodging_provider or not role_candidates["lodging"]:
            continue
        provider_id = min(role_candidates["lodging"])
        service = _generated_lodging_row(
            generator,
            seed=normalized_seed,
            namespace=namespace,
            location=location,
            location_index=location_index,
            provider_npc_id=provider_id,
        )
        collision = db.execute(
            "SELECT 1 FROM town_services WHERE campaign_id=? AND id=?",
            (campaign_id, service["id"]),
        ).fetchone()
        if collision:
            conflicts.append({"location_id": location_id, "service_id": service["id"]})
            continue
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,operator_id,inventory_json,
                   schedule_json,state_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                service["id"],
                service["location_id"],
                service["kind"],
                service["name"],
                service["operator_id"],
                engine._dumps(service["inventory"]),
                engine._dumps(service["schedule"]),
                engine._dumps(service["state"]),
                now,
            ),
        )
        from .construction import ConstructionKernel

        ConstructionKernel(engine).ensure_registered_service_interior_db(
            db,
            campaign_id,
            str(service["id"]),
            revision=repair_revision,
            when=repair_world_time,
        )
        lodging_created += 1

    changed = bool(
        providers_created or providers_profiled or markets_linked or lodging_created
    )
    revision = None
    if changed:
        revision = engine._next_revision(db, campaign_id)
        engine._insert_event(
            db,
            campaign_id,
            revision,
            "generated_interactions_repaired",
            "Missing generated service providers and lodging were installed",
            payload={
                "providers_created": providers_created,
                "providers_profiled": providers_profiled,
                "markets_linked": markets_linked,
                "lodging_created": lodging_created,
            },
        )
    return {
        "campaign_id": campaign_id,
        "eligible": True,
        "changed": changed,
        "providers_created": providers_created,
        "providers_profiled": providers_profiled,
        "markets_linked": markets_linked,
        "lodging_created": lodging_created,
        "conflicts": conflicts,
        "revision": revision,
    }


class ProceduralWorldGenerator:
    """Stateless deterministic authoring-payload generator.

    Entropy is derived independently for every labeled choice. Adding a new
    choice therefore cannot consume or shift a global RNG stream.
    """

    contract_version = GENERATION_CONTRACT_VERSION

    @classmethod
    def normalize_config(cls, config: Mapping[str, Any] | None = None) -> dict[str, int]:
        supplied = dict(config or {})
        unknown = sorted(set(supplied) - set(_CONFIG_DEFAULTS))
        if unknown:
            raise ValueError(f"unknown procedural config keys: {', '.join(unknown)}")
        normalized: dict[str, int] = {}
        for key, default in _CONFIG_DEFAULTS.items():
            value = supplied.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{key} must be an integer")
            low, high = _CONFIG_BOUNDS[key]
            if not low <= value <= high:
                raise ValueError(f"{key} must be {low}..{high}")
            normalized[key] = value
        return normalized

    @staticmethod
    def normalize_namespace(namespace: str) -> str:
        value = str(namespace).strip().lower()
        if not _NAMESPACE_RE.fullmatch(value):
            raise ValueError("namespace must match [a-z][a-z0-9_]{0,39}")
        return value

    @staticmethod
    def normalize_seed(seed: str | int) -> str:
        if isinstance(seed, bool) or not isinstance(seed, (str, int)):
            raise TypeError("seed must be a string or integer")
        value = str(seed)
        if not value or len(value) > 256:
            raise ValueError("seed must contain 1..256 characters")
        return value

    @staticmethod
    def normalize_profile(profile: Mapping[str, Any] | None = None) -> dict[str, str]:
        supplied = dict(profile or {})
        unknown = sorted(set(supplied) - set(_PROFILE_LIMITS))
        if unknown:
            raise ValueError(f"unknown world profile keys: {', '.join(unknown)}")
        normalized: dict[str, str] = {}
        for key, limit in _PROFILE_LIMITS.items():
            if key not in supplied:
                continue
            value = supplied[key]
            if not isinstance(value, str):
                raise TypeError(f"{key} must be a string")
            value = value.strip()
            if not value or len(value) > limit:
                raise ValueError(f"{key} must contain 1..{limit} characters")
            normalized[key] = value
        return normalized

    @staticmethod
    def normalize_setting_spec(
        setting_spec: Mapping[str, Any],
        config: Mapping[str, int],
    ) -> dict[str, list[dict[str, str]]]:
        if not isinstance(setting_spec, Mapping):
            raise TypeError("setting_spec must be an object")
        supplied = dict(setting_spec)
        unknown = sorted(set(supplied) - set(_SETTING_SECTIONS))
        if unknown:
            raise ValueError(f"unknown setting spec keys: {', '.join(unknown)}")
        capacities = {
            "locations": int(config["location_count"]),
            "factions": int(config["faction_count"]),
            "npcs": int(config["faction_count"]) * int(config["npcs_per_faction"]),
        }
        normalized: dict[str, list[dict[str, str]]] = {}
        for section in _SETTING_SECTIONS:
            rows = supplied.get(section, [])
            if not isinstance(rows, list):
                raise TypeError(f"setting_spec.{section} must be a list")
            if len(rows) > capacities[section]:
                raise ValueError(
                    f"setting_spec.{section} cannot exceed generated count "
                    f"{capacities[section]}"
                )
            normalized_rows: list[dict[str, str]] = []
            for index, row in enumerate(rows):
                if not isinstance(row, Mapping):
                    raise TypeError(f"setting_spec.{section}[{index}] must be an object")
                item = dict(row)
                row_unknown = sorted(set(item) - set(_SETTING_TEXT_LIMITS))
                if row_unknown:
                    raise ValueError(
                        f"unknown setting_spec.{section}[{index}] keys: "
                        + ", ".join(row_unknown)
                    )
                if "name" not in item:
                    raise ValueError(f"setting_spec.{section}[{index}].name is required")
                normalized_item: dict[str, str] = {}
                for key, limit in _SETTING_TEXT_LIMITS.items():
                    if key not in item:
                        continue
                    value = item[key]
                    if not isinstance(value, str):
                        raise TypeError(
                            f"setting_spec.{section}[{index}].{key} must be a string"
                        )
                    value = value.strip()
                    if not value or len(value) > limit:
                        raise ValueError(
                            f"setting_spec.{section}[{index}].{key} must contain "
                            f"1..{limit} characters"
                        )
                    normalized_item[key] = value
                normalized_rows.append(normalized_item)
            normalized[section] = normalized_rows
        return normalized

    @staticmethod
    def normalize_employment_profile(profile: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(profile, Mapping):
            raise TypeError("employment_profile must be an object")
        supplied = dict(profile)
        allowed = {
            "wage_mode", "wage_amount", "currency_key", "shift_minutes",
            "max_commute_hours", "job_capacity", "wealth_need",
        }
        unknown = sorted(set(supplied) - allowed)
        if unknown:
            raise ValueError(f"unknown employment profile keys: {', '.join(unknown)}")
        mode = str(supplied.get("wage_mode") or "")
        if mode not in {"completed_shift", "pro_rata"}:
            raise ValueError("employment_profile.wage_mode must be completed_shift or pro_rata")
        def finite(key: str, default: Any = None, *, low: float = 0, high: float | None = None) -> float:
            value = supplied.get(key, default)
            if isinstance(value, bool):
                raise TypeError(f"employment_profile.{key} must be a finite number")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise TypeError(f"employment_profile.{key} must be a finite number") from exc
            if not math.isfinite(number) or number < low or (high is not None and number > high):
                raise ValueError(f"employment_profile.{key} is out of range")
            return number
        def integer(key: str, default: int, *, low: int, high: int) -> int:
            value = supplied.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"employment_profile.{key} must be an integer")
            if not low <= value <= high:
                raise ValueError(f"employment_profile.{key} must be {low}..{high}")
            return value
        currency = str(supplied.get("currency_key", "gp")).strip()
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", currency):
            raise ValueError("employment_profile.currency_key must be a canonical identifier")
        return {
            "wage_mode": mode,
            "wage_amount": finite("wage_amount"),
            "currency_key": currency,
            "shift_minutes": integer("shift_minutes", 480, low=1, high=720),
            "max_commute_hours": finite("max_commute_hours", 0, high=720),
            "job_capacity": integer("job_capacity", 1, low=1, high=40),
            "wealth_need": finite("wealth_need", 60, low=60, high=100),
        }

    def _number(self, seed: str, namespace: str, label: str, index: int = 0) -> int:
        material = b"\0".join(
            (
                self.contract_version.encode("ascii"),
                seed.encode("utf-8"),
                namespace.encode("ascii"),
                label.encode("utf-8"),
                str(index).encode("ascii"),
            )
        )
        return int.from_bytes(hashlib.sha256(material).digest()[:8], "big")

    def _pick(self, values: tuple[Any, ...], seed: str, namespace: str, label: str, index: int = 0) -> Any:
        return values[self._number(seed, namespace, label, index) % len(values)]

    @staticmethod
    def _id(namespace: str, kind: str, index: int) -> str:
        return f"{namespace}__{kind}_{index + 1:02d}"

    def generate(
        self,
        seed: str | int,
        config: Mapping[str, Any] | None = None,
        *,
        namespace: str = "bootstrap",
        mode: str = "bootstrap",
        anchor_location_id: str | None = None,
        profile: Mapping[str, Any] | None = None,
        setting_spec: Mapping[str, Any] | None = None,
        spatial_spec: Mapping[str, Any] | None = None,
        demographic_profile: Mapping[str, Any] | None = None,
        employment_profile: Mapping[str, Any] | None = None,
        civilization_profile: Mapping[str, Any] | None = None,
        item_management_profile: Mapping[str, Any] | None = None,
        survival_profile: Mapping[str, Any] | None = None,
        creature_start: Mapping[str, Any] | None = None,
        starter_farm_profile: Mapping[str, Any] | None = None,
        wildlife_stock_profile: str | None = None,
        starter_business_profile: Mapping[str, Any] | None = None,
        institution_favor_profile: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if mode not in {"bootstrap", "expansion"}:
            raise ValueError("mode must be bootstrap or expansion")
        normalized_seed = self.normalize_seed(seed)
        normalized_namespace = self.normalize_namespace(namespace)
        normalized_config = self.normalize_config(config)
        normalized_profile = self.normalize_profile(profile)
        normalized_setting = (
            self.normalize_setting_spec(setting_spec, normalized_config)
            if setting_spec is not None
            else None
        )
        # Keep the default low-level WEGEN-2 payload byte-for-byte stable.
        # The public new-game flow deliberately supplies the current demographic
        # profile, which is the existing opt-in seam for its starter package.
        include_current_starter_baseline = (
            self.contract_version == GENERATION_CONTRACT_VERSION
            and demographic_profile is not None
        )
        include_current_interactions = include_current_starter_baseline
        if creature_start is not None:
            from .creature_setup import normalize_start
            creature_start = normalize_start(creature_start)
            if mode != "bootstrap" or not include_current_interactions:
                raise ValueError("Creature starts need a current generated bootstrap.")
            if creature_start["kind"] == "character" and any(
                    x is not None for x in (starter_farm_profile, starter_business_profile,
                                             institution_favor_profile, survival_profile)):
                raise ValueError("Conflicting humanoid starting profiles.")
        normalized_employment = None
        normalized_civilization = None
        normalized_items = None
        normalized_survival = None
        normalized_starter_farm = None
        normalized_starter_business = None
        normalized_institution_favor = None
        if item_management_profile is not None:
            from .item_defaults import normalize_item_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("item_management_profile requires current-contract bootstrap generation")
            normalized_items = normalize_item_profile(item_management_profile)
        if survival_profile is not None:
            from .survival_defaults import normalize_survival_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("survival_profile requires current-contract bootstrap generation")
            normalized_survival = normalize_survival_profile(survival_profile)
        if starter_farm_profile is not None:
            from .crop_lifecycle import normalize_starter_farm_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("starter_farm_profile requires current-contract bootstrap generation")
            normalized_starter_farm = normalize_starter_farm_profile(starter_farm_profile)
        if starter_business_profile is not None:
            from .business_setup import normalize_starter_business_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("starter_business_profile requires current-contract bootstrap generation")
            normalized_starter_business = normalize_starter_business_profile(
                starter_business_profile
            )
        if institution_favor_profile is not None:
            from .institution_mission_setup import normalize_institution_favor_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("institution_favor_profile requires current-contract bootstrap generation")
            normalized_institution_favor = normalize_institution_favor_profile(
                institution_favor_profile
            )
            if not include_current_interactions:
                raise ValueError(
                    "institution_favor_profile requires the current generated starter baseline"
                )
        if civilization_profile is not None:
            from .civilization_defaults import normalize_civilization_profile
            if self.contract_version != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                raise ValueError("civilization_profile requires current-contract bootstrap generation")
            normalized_civilization = normalize_civilization_profile(civilization_profile)
        if employment_profile is not None:
            if self.contract_version != GENERATION_CONTRACT_VERSION:
                raise ValueError("employment_profile requires the current generation contract")
            normalized_employment = self.normalize_employment_profile(employment_profile)
        normalized_anchor = None
        if anchor_location_id is not None:
            normalized_anchor = str(anchor_location_id).strip()
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", normalized_anchor):
                raise ValueError("anchor_location_id must be a canonical identifier")
        if mode == "bootstrap" and normalized_anchor is not None:
            raise ValueError("bootstrap generation cannot use an existing-world anchor")
        if mode == "expansion" and normalized_anchor is None:
            raise ValueError("expansion generation requires an existing-world anchor")
        if mode != "bootstrap" and spatial_spec is not None:
            # WESPACE-1.0 promotion replaces one complete atlas atomically. An
            # expansion-only atlas would otherwise discard the established map,
            # so partial spatial expansion remains closed until an explicit
            # atlas-merge contract exists.
            raise ValueError("spatial generation currently requires bootstrap mode")
        prefix = normalized_namespace + "__"

        locations: list[dict[str, Any]] = []
        used_names: set[str] = set()
        previous_biome: str | None = None
        for index in range(normalized_config["location_count"]):
            base = f"{self._pick(_PLACE_PREFIXES, normalized_seed, normalized_namespace, 'location-prefix', index)} {self._pick(_PLACE_SUFFIXES, normalized_seed, normalized_namespace, 'location-suffix', index)}"
            authored = (
                normalized_setting["locations"][index]
                if normalized_setting is not None
                and index < len(normalized_setting["locations"])
                else None
            )
            name = authored["name"] if authored else (
                base if base not in used_names else f"{base} {index + 1}"
            )
            used_names.add(name)
            biome_pool = _BIOMES if previous_biome is None else _BIOME_NEIGHBORS[previous_biome]
            biome = self._pick(biome_pool, normalized_seed, normalized_namespace, "location-biome", index)
            previous_biome = biome
            locations.append(
                {
                    "id": self._id(normalized_namespace, "location", index),
                    "name": name,
                    "region": _BIOME_REGION[biome],
                    "description": (
                        authored["description"]
                        if authored and "description" in authored
                        else f"{name} is a generated {biome} settlement and travel anchor."
                    ),
                    "x": index * 12,
                    "y": int(self._number(normalized_seed, normalized_namespace, "location-y", index) % 17) - 8,
                    "tags": ["procedural", "public_map", biome, prefix.rstrip("_")],
                    "state": {
                        "population": 80 + self._number(normalized_seed, normalized_namespace, "population", index) % 721,
                        "visibility": "public_map",
                        "biome": biome,
                        "sheltered": True,
                    },
                }
            )

        climates = [
            {
                "scope_type": "location",
                "scope_id": location["id"],
                "climate": _BIOME_CLIMATE[str(location["state"]["biome"])],
                "season": "summer",
                "weather_weights": {},
                "state": {
                    "auto_weather": True,
                    "auto_season": True,
                    "actor_exposure": False,
                    "generated_namespace": normalized_namespace,
                    "biome": location["state"]["biome"],
                },
            }
            for location in locations
        ]

        location_links: list[dict[str, Any]] = []
        for index in range(len(locations) - 1):
            location_links.append(
                {
                    "from_id": locations[index]["id"],
                    "to_id": locations[index + 1]["id"],
                    "travel_hours": 2 + self._number(normalized_seed, normalized_namespace, "travel-hours", index) % 11,
                    "road_quality": self._pick(("trail", "road", "old road"), normalized_seed, normalized_namespace, "road-quality", index),
                    "bidirectional": True,
                    "metadata": {"generated_namespace": normalized_namespace},
                }
            )
        if len(locations) >= 4 and str(locations[-1]["state"]["biome"]) in _BIOME_NEIGHBORS[str(locations[0]["state"]["biome"])]:
            location_links.append(
                {
                    "from_id": locations[0]["id"],
                    "to_id": locations[-1]["id"],
                    "travel_hours": 8 + self._number(normalized_seed, normalized_namespace, "cross-route") % 9,
                    "road_quality": "trail",
                    "bidirectional": True,
                    "metadata": {"generated_namespace": normalized_namespace},
                }
            )
        if normalized_anchor is not None:
            location_links.append(
                {
                    "from_id": normalized_anchor,
                    "to_id": locations[0]["id"],
                    "travel_hours": 4 + self._number(normalized_seed, normalized_namespace, "anchor-route") % 9,
                    "road_quality": "road",
                    "bidirectional": True,
                    "metadata": {
                        "generated_namespace": normalized_namespace,
                        "expansion_anchor": True,
                    },
                }
            )

        archetype_id = f"{normalized_namespace}__archetype_citizen"
        archetypes = [
            {
                "id": archetype_id,
                "name": "Generated Citizen",
                "needs": {
                    "hunger": {"value": 35, "baseline": 35, "drift_per_day": 0.08, "curve": "threshold"},
                    "security": {"value": 55, "baseline": 55, "drift_per_day": 0.03, "curve": "quadratic"},
                },
                "actions": [{"id": "work", "base_utility": 0.2, "cost_hours": 8}, {"id": "rest", "base_utility": 0.1, "cost_hours": 8}],
                "tags": ["procedural", normalized_namespace],
            }
        ]
        if normalized_employment is not None:
            archetypes[0]["needs"]["wealth"] = {
                "value": normalized_employment["wealth_need"],
                "baseline": normalized_employment["wealth_need"],
                "drift_per_day": 0.03,
                "curve": "quadratic",
            }

        factions: list[dict[str, Any]] = []
        npcs: list[dict[str, Any]] = []
        for faction_index in range(normalized_config["faction_count"]):
            faction_id = self._id(normalized_namespace, "faction", faction_index)
            leader_id = self._id(normalized_namespace, "npc", faction_index * normalized_config["npcs_per_faction"])
            authored_faction = (
                normalized_setting["factions"][faction_index]
                if normalized_setting is not None
                and faction_index < len(normalized_setting["factions"])
                else None
            )
            faction_name = authored_faction["name"] if authored_faction else f"{self._pick(_FACTION_ADJECTIVES, normalized_seed, normalized_namespace, 'faction-adjective', faction_index)} {self._pick(_FACTION_NOUNS, normalized_seed, normalized_namespace, 'faction-noun', faction_index)}"
            factions.append(
                {
                    "id": faction_id,
                    "name": faction_name,
                    **(
                        {"description": authored_faction["description"]}
                        if authored_faction and "description" in authored_faction
                        else {}
                    ),
                    "region": locations[faction_index % len(locations)]["region"],
                    "reputation": 0,
                    "reserve_score": 10 + self._number(normalized_seed, normalized_namespace, "faction-reserve", faction_index) % 41,
                    "goals": ["protect local interests", "secure reliable trade"],
                    "state": {
                        "generated_namespace": normalized_namespace,
                        "visibility": "public",
                        **(
                            {"description": authored_faction["description"]}
                            if authored_faction and "description" in authored_faction
                            else {}
                        ),
                    },
                    "leader_id": leader_id,
                }
            )
            for member_index in range(normalized_config["npcs_per_faction"]):
                npc_index = faction_index * normalized_config["npcs_per_faction"] + member_index
                first = self._pick(_PERSON_FIRST, normalized_seed, normalized_namespace, "npc-first", npc_index)
                last = self._pick(_PERSON_LAST, normalized_seed, normalized_namespace, "npc-last", npc_index)
                authored_npc = (
                    normalized_setting["npcs"][npc_index]
                    if normalized_setting is not None
                    and npc_index < len(normalized_setting["npcs"])
                    else None
                )
                npcs.append(
                    {
                        "id": self._id(normalized_namespace, "npc", npc_index),
                        "name": authored_npc["name"] if authored_npc else f"{first} {last}",
                        **(
                            {"description": authored_npc["description"]}
                            if authored_npc and "description" in authored_npc
                            else {}
                        ),
                        "archetype_id": archetype_id,
                        # Cover settlements before adding secondary residents so
                        # every generated market can name a local conversation
                        # provider without moving an authored NPC later.
                        "location": locations[
                            npc_index
                            if include_current_interactions and npc_index < len(locations)
                            else (npc_index + faction_index) % len(locations)
                        ]["id"],
                        "faction_id": faction_id,
                        "hp": 8 + self._number(normalized_seed, normalized_namespace, "npc-hp", npc_index) % 9,
                        "max_hp": 16,
                        "ac": 10 + self._number(normalized_seed, normalized_namespace, "npc-ac", npc_index) % 5,
                        "attitude": int(self._number(normalized_seed, normalized_namespace, "npc-attitude", npc_index) % 7) - 3,
                        "importance": "major" if member_index == 0 else "supporting",
                        "goals": ["serve the faction", "protect the settlement"],
                    }
                )

        if include_current_interactions:
            used_npc_names = {str(npc["name"]) for npc in npcs}
            for location_index, location in enumerate(locations):
                location_id = str(location["id"])
                required_roles = {"market"}
                if _location_supports_lodging(location):
                    required_roles.add("lodging")
                role_providers = {
                    role: min(
                        (
                            str(npc["id"])
                            for npc in npcs
                            if str(npc["location"]) == location_id
                            and role in _npc_provider_roles(npc)
                        ),
                        default="",
                    )
                    for role in required_roles
                }
                missing_roles = {
                    role for role, provider_id in role_providers.items() if not provider_id
                }
                if not missing_roles:
                    continue
                first = self._pick(
                    _PERSON_FIRST,
                    normalized_seed,
                    normalized_namespace,
                    "interaction-provider-first",
                    location_index,
                )
                last = self._pick(
                    _PERSON_LAST,
                    normalized_seed,
                    normalized_namespace,
                    "interaction-provider-last",
                    location_index,
                )
                name = f"{first} {last}"
                if name in used_npc_names:
                    name = f"{name} {location_index + 1}"
                provider_id = (
                    f"{normalized_namespace}__npc_provider_{location_index + 1:02d}"
                )
                faction_id = factions[location_index % len(factions)]["id"]
                npcs.append(
                    {
                        "id": provider_id,
                        "name": name,
                        "archetype_id": archetype_id,
                        "location": location_id,
                        "faction_id": faction_id,
                        "hp": 8
                        + self._number(
                            normalized_seed,
                            normalized_namespace,
                            "interaction-provider-hp",
                            location_index,
                        )
                        % 9,
                        "max_hp": 16,
                        "ac": 10,
                        "attitude": 0,
                        "importance": "supporting",
                        "goals": ["provide a registered local service"],
                        "stats": {
                            "generated_namespace": normalized_namespace,
                            "interaction_seed_version": _GENERATED_INTERACTION_VERSION,
                            "provider_roles": sorted(missing_roles),
                            "body_plan": "humanoid",
                        },
                    }
                )
                used_npc_names.add(name)

        market_provider_by_location = {
            str(location["id"]): min(
                str(npc["id"])
                for npc in npcs
                if str(npc["location"]) == str(location["id"])
                and "market" in _npc_provider_roles(npc)
            )
            for location in locations
            if any(
                str(npc["location"]) == str(location["id"])
                and "market" in _npc_provider_roles(npc)
                for npc in npcs
            )
        }
        lodging_provider_by_location = {
            str(location["id"]): min(
                str(npc["id"])
                for npc in npcs
                if str(npc["location"]) == str(location["id"])
                and "lodging" in _npc_provider_roles(npc)
            )
            for location in locations
            if any(
                str(npc["location"]) == str(location["id"])
                and "lodging" in _npc_provider_roles(npc)
                for npc in npcs
            )
        }

        character_id = f"{normalized_namespace}__character_start"
        characters = [
            {
                "id": character_id,
                "name": normalized_profile.get("player_name") or f"{self._pick(_PERSON_FIRST, normalized_seed, normalized_namespace, 'hero-first')} {self._pick(_PERSON_LAST, normalized_seed, normalized_namespace, 'hero-last')}",
                "level": 1,
                "hp": 12,
                "max_hp": 12,
                "ac": 13,
                "location": locations[0]["id"],
                "abilities": {"str": 1, "dex": 1, "con": 1, "int": 0, "wis": 0, "cha": 0},
                "proficiency_bonus": 2,
                "notes": {
                    "generated_namespace": normalized_namespace,
                    "role": "starting_character",
                    # Generated worlds grant no class from prose.  Rules installs
                    # the separate neutral basic-strike activity during promotion.
                    **(
                        {"mechanical_baseline": "classless"}
                        if include_current_starter_baseline
                        else {}
                    ),
                    **({"concept": normalized_profile["player_concept"]} if "player_concept" in normalized_profile else {}),
                    **({"ancestry": normalized_profile["player_ancestry"]} if "player_ancestry" in normalized_profile else {}),
                },
            }
        ]

        items = [
            {"id": f"{normalized_namespace}__item_{key}", "name": name, "base_price": index + 1, "tags": ["resource", normalized_namespace]}
            for index, (key, name) in enumerate(_RAW_ITEMS)
        ] + [
            {"id": f"{normalized_namespace}__item_{key}", "name": name, "base_price": 5 + index, "tags": ["crafted", "consumable", normalized_namespace]}
            for index, (key, name) in enumerate(_PRODUCT_ITEMS)
        ]
        raw_items = items[:len(_RAW_ITEMS)]
        water_id = f"{normalized_namespace}__item_water"
        if normalized_starter_farm is not None:
            items.append({
                "id": water_id,
                "name": "Fresh Water",
                "base_price": 1,
                "tags": ["resource", "consumable", normalized_namespace],
            })
        resource_nodes: list[dict[str, Any]] = []
        for index in range(normalized_config["resource_count"]):
            item = raw_items[index % len(raw_items)]
            qty_max = 20 + self._number(normalized_seed, normalized_namespace, "resource-capacity", index) % 81
            resource_nodes.append(
                {
                    "id": self._id(normalized_namespace, "resource", index),
                    "location_id": locations[index % len(locations)]["id"],
                    "item_id": item["id"],
                    "qty": qty_max // 2,
                    "qty_max": qty_max,
                    "regen_per_day": round(0.25 + (self._number(normalized_seed, normalized_namespace, "resource-regen", index) % 176) / 100, 2),
                    "season_mult": {"winter": 0.7, "summer": 1.2},
                    "metadata": {"generated_namespace": normalized_namespace},
                }
            )
        starter_plot_id = f"{normalized_namespace}__resource_starter_farm"
        if normalized_starter_farm is not None:
            if len(resource_nodes) >= 40:
                raise ValueError("starter farm requires room for one generated resource node")
            from .crop_lifecycle import CROP_PROFILE_KEY, starter_crop_profile
            resource_nodes.append({
                "id": starter_plot_id,
                "location_id": locations[0]["id"],
                "item_id": f"{normalized_namespace}__item_grain",
                "qty": 0.0,
                "qty_max": 20.0,
                "regen_per_day": 0.0,
                "season_mult": ({"winter": 0.7, "summer": 1.2}
                                if normalized_starter_farm["contract"] == "WE-STARTER-FARM-1.1" else {}),
                "metadata": {
                    "generated_namespace": normalized_namespace,
                    "farm_public_action_enabled": True,
                    CROP_PROFILE_KEY: starter_crop_profile(
                        seed_item_id=f"{normalized_namespace}__item_grain",
                        water_item_id=water_id,
                    ),
                },
            })

        # WEGEN-1.2 extends the same staged, deterministic payload with a usable
        # finite economy and aggregate population. Generation itself is still
        # side-effect free; these rows must pass validation and dry-run before
        # one atomic authoring promotion may install them.
        grain_id = f"{normalized_namespace}__item_grain"
        provisions_id = f"{normalized_namespace}__item_provisions"
        provisions_recipe_id = f"{normalized_namespace}__recipe_provisions"
        recipes = [
            {
                "id": provisions_recipe_id,
                "kind": "cook",
                "inputs": {grain_id: 2.0},
                "output_item_id": provisions_id,
                "output_qty": 1.0,
                "dc": 10,
                "hours": 4.0,
                "metadata": {
                    "generated_namespace": normalized_namespace,
                    "economy_recipe": True,
                    # Public crafting still performs actor/reference, inventory,
                    # duration, and replay checks. This flag only makes this
                    # deliberately simple stationless recipe discoverable.
                    **({"player_craftable": True} if include_current_starter_baseline else {}),
                },
            }
        ]

        economy_markets: list[dict[str, Any]] = []
        economy_market_items: list[dict[str, Any]] = []
        economy_inventories: list[dict[str, Any]] = []
        economy_balances: list[dict[str, Any]] = []
        economy_producers: list[dict[str, Any]] = []
        settlement_profiles: list[dict[str, Any]] = []
        population_cohorts: list[dict[str, Any]] = []
        for index, location in enumerate(locations):
            location_id = str(location["id"])
            market_id = f"{normalized_namespace}__market_{index + 1:02d}"
            population = float(location["state"]["population"])
            economy_markets.append(
                {
                    "id": market_id,
                    "location_id": location_id,
                    "name": f"{location['name']} Market",
                    "owner_kind": "location",
                    "owner_id": location_id,
                    "currency_key": "gp",
                    "buy_markup": 1.1,
                    "sell_discount": 0.65,
                    "visibility": "public",
                    "state": {
                        "generated_namespace": normalized_namespace,
                        **(
                            {
                                "provider_npc_id": market_provider_by_location[location_id],
                                "interaction_seed_version": _GENERATED_INTERACTION_VERSION,
                            }
                            if include_current_interactions
                            and location_id in market_provider_by_location
                            else {}
                        ),
                    },
                }
            )
            for item_index, item in enumerate(items):
                is_provisions = str(item["id"]) == provisions_id
                target_stock = 12.0 + float(
                    self._number(
                        normalized_seed,
                        normalized_namespace,
                        "market-target",
                        index * len(items) + item_index,
                    )
                    % 25
                )
                economy_market_items.append(
                    {
                        "market_id": market_id,
                        "item_id": item["id"],
                        "target_stock": target_stock,
                        "reorder_point": round(target_stock * 0.3, 3),
                        "demand_per_day": round(
                            (population / 500.0) * (1.0 if is_provisions else 0.15), 3
                        ),
                        "demand_pressure": 0.0,
                        "floor_mult": 0.25,
                        "ceiling_mult": 4.0,
                        "enabled": True,
                        "state": {"generated_namespace": normalized_namespace},
                    }
                )
                economy_inventories.append(
                    {
                        "owner_kind": "location",
                        "owner_id": location_id,
                        "item_id": item["id"],
                        "qty": round(
                            target_stock
                            * (
                                0.55
                                + (
                                    self._number(
                                        normalized_seed,
                                        normalized_namespace,
                                        "market-stock",
                                        index * len(items) + item_index,
                                    )
                                    % 31
                                )
                                / 100.0
                            ),
                            3,
                        ),
                        "metadata": {
                            "generated_namespace": normalized_namespace,
                            "market_id": market_id,
                        },
                    }
                )
            economy_balances.append(
                {
                    "owner_kind": "location",
                    "owner_id": location_id,
                    "currency_key": "gp",
                    "amount": 250.0
                    + float(
                        self._number(
                            normalized_seed, normalized_namespace, "market-purse", index
                        )
                        % 501
                    ),
                }
            )
            economy_producers.append(
                {
                    "id": f"{normalized_namespace}__producer_{index + 1:02d}",
                    "location_id": location_id,
                    "owner_kind": "location",
                    "owner_id": location_id,
                    "recipe_id": provisions_recipe_id,
                    "batches_per_day": round(0.5 + population / 800.0, 3),
                    "max_batches_per_step": 24,
                    "active": True,
                    "state": {
                        "generated_namespace": normalized_namespace,
                        "workers_required": max(1.0, round(population / 250.0, 3)),
                        "occupation": "general",
                    },
                }
            )
            settlement_profiles.append(
                {
                    "location_id": location_id,
                    "settlement_type": "settlement",
                    "housing_capacity": round(population * 1.25, 3),
                    "water_capacity": round(population * 1.35, 3),
                    "sanitation": round(
                        0.45
                        + (
                            self._number(
                                normalized_seed, normalized_namespace, "sanitation", index
                            )
                            % 31
                        )
                        / 100.0,
                        3,
                    ),
                    "healthcare": round(
                        0.4
                        + (
                            self._number(
                                normalized_seed, normalized_namespace, "healthcare", index
                            )
                            % 31
                        )
                        / 100.0,
                        3,
                    ),
                    "prosperity": round(
                        0.4
                        + (
                            self._number(
                                normalized_seed, normalized_namespace, "prosperity", index
                            )
                            % 31
                        )
                        / 100.0,
                        3,
                    ),
                    "stability": round(
                        0.45
                        + (
                            self._number(
                                normalized_seed, normalized_namespace, "stability", index
                            )
                            % 31
                        )
                        / 100.0,
                        3,
                    ),
                    "attractiveness": round(
                        0.4
                        + (
                            self._number(
                                normalized_seed,
                                normalized_namespace,
                                "attractiveness",
                                index,
                            )
                            % 31
                        )
                        / 100.0,
                        3,
                    ),
                    "auto_rank": True,
                    "state": {
                        "generated_namespace": normalized_namespace,
                        "service_model": "derived",
                    },
                }
            )
            population_cohorts.append(
                {
                    "id": f"{normalized_namespace}__cohort_{index + 1:02d}",
                    "location_id": location_id,
                    "species": "human",
                    "culture": normalized_namespace,
                    "age_band": "mixed",
                    "livelihood": "general",
                    "count": population,
                    "birth_rate_annual": 0.02,
                    "death_rate_annual": 0.015,
                    "labor_participation": 0.55,
                    "migration_affinity": 1.0,
                    "health": 0.7,
                    "wealth": 0.5,
                    "state": {"generated_namespace": normalized_namespace},
                }
            )

        if normalized_starter_business is not None:
            from .business_operating_costs import BUSINESS_OPERATING_COST_KEY
            from .business_setup import (
                STARTER_BUSINESS_PROFILE_VERSION,
                OVERHEAD_BUSINESS_PROFILE_VERSION,
                COMMISSION_BUSINESS_PROFILE_VERSION,
                starter_business_operating_costs,
                starter_business_sale_offer,
            )
            from .player_business import BUSINESS_SALE_OFFER_KEY

            start_location_id = str(locations[0]["id"])
            has_real_gp_market = any(
                str(row["location_id"]) == start_location_id
                and str(row["currency_key"]) == "gp"
                for row in economy_markets
            )
            has_real_seller_purse = any(
                str(row["owner_kind"]) == "location"
                and str(row["owner_id"]) == start_location_id
                and str(row["currency_key"]) == "gp"
                for row in economy_balances
            )
            if not has_real_gp_market or not has_real_seller_purse:
                raise ValueError(
                    "starter business profile requires the generated local gp economy"
                )
            operating_costs = {}
            if normalized_starter_business["contract"] in (OVERHEAD_BUSINESS_PROFILE_VERSION, COMMISSION_BUSINESS_PROFILE_VERSION, STARTER_BUSINESS_PROFILE_VERSION):
                operating_costs[BUSINESS_OPERATING_COST_KEY] = starter_business_operating_costs(
                    payee_location_id=start_location_id,
                )
            economy_producers.append(
                {
                    "id": f"{normalized_namespace}__producer_starter_business",
                    "location_id": start_location_id,
                    "owner_kind": "location",
                    "owner_id": start_location_id,
                    "recipe_id": provisions_recipe_id,
                    "batches_per_day": 1.0,
                    "max_batches_per_step": 24,
                    "active": False,
                    "state": {
                        "generated_namespace": normalized_namespace,
                        "display_name": "Small Production Workshop",
                        "workers_required": 1.0,
                        "occupation": "general",
                        **operating_costs,
                        BUSINESS_SALE_OFFER_KEY: starter_business_sale_offer(
                            offer_id=f"{normalized_namespace}__offer_starter_business_01",
                            seller_location_id=start_location_id,
                        ),
                    },
                }
            )

        if demographic_profile is not None:
            # Pure profile expansion: no campaign reads or implicit setting
            # assumptions. Stage links and rates remain owned by Population.
            from .population import PopulationKernel

            demographics = PopulationKernel._validate_generated_demographic_profile(dict(demographic_profile))
            stage_cohorts = []
            for original in population_cohorts:
                stages = demographics["stages"]
                cohort_ids = {
                    stage["id"]: f"{original['id']}_{stage['age_band']}" for stage in stages
                }
                exact_counts = [float(original["count"]) * stage["initial_share"] for stage in stages]
                counts = [math.floor(value) for value in exact_counts]
                remainder = int(original["count"]) - sum(counts)
                for index in sorted(range(len(stages)), key=lambda i: (-(exact_counts[i] - counts[i]), i))[:remainder]:
                    counts[index] += 1
                for stage, count in zip(stages, counts):
                    values = PopulationKernel.generated_cohort_stage_values(demographics, stage["id"], cohort_ids)
                    stage_cohorts.append({
                        **original, **values, "id": cohort_ids[stage["id"]], "count": float(count),
                        "state": {**original["state"], **values["state"]},
                    })
            population_cohorts = stage_cohorts

        economy_extractors = [
            {
                "id": f"{normalized_namespace}__extractor_{index + 1:02d}",
                "location_id": node["location_id"],
                "owner_kind": "location",
                "owner_id": node["location_id"],
                "resource_node_id": node["id"],
                "units_per_day": max(
                    0.25, round(float(node["regen_per_day"]) * 0.8, 3)
                ),
                "max_units_per_step": 10.0,
                "active": True,
                "state": {
                    "generated_namespace": normalized_namespace,
                    "workers_required": 1.0,
                    "occupation": "general",
                },
            }
            for index, node in enumerate(resource_nodes)
            if node["id"] != starter_plot_id
        ]
        if normalized_starter_farm is not None:
            economy_extractors.append({
                "id": f"{normalized_namespace}__extractor_starter_farm",
                "location_id": locations[0]["id"],
                "owner_kind": "character",
                "owner_id": character_id,
                "resource_node_id": starter_plot_id,
                "units_per_day": 120.0,
                "max_units_per_step": 5.0,
                "active": True,
                "state": {
                    "generated_namespace": normalized_namespace,
                    "activity": "starter_crop_plot",
                },
            })

        economy_routes: list[dict[str, Any]] = []
        economy_supply_links: list[dict[str, Any]] = []

        economy_balances.append(
            {
                "owner_kind": "character",
                "owner_id": character_id,
                "currency_key": "gp",
                "amount": 75.0,
            }
        )
        if include_current_starter_baseline:
            # This is a real generated item and the canonical inventory ledger,
            # not a concept-derived weapon, class, or legacy character.inventory
            # entry. It is intentionally limited to the current profiled
            # new-game path so direct WEGEN-2 callers retain their golden output.
            economy_inventories.append(
                {
                    "owner_kind": "character",
                    "owner_id": character_id,
                    "item_id": provisions_id,
                    "qty": 3.0,
                    "metadata": {
                        "generated_namespace": normalized_namespace,
                        "starter_resource": True,
                    },
                }
            )

        rules = [
            {
                "id": f"{normalized_namespace}__rule_resource_regeneration",
                "archetype": "stock",
                "cadence": "day",
                "target": "resource_nodes.qty",
                "priority": 100,
                "params": {},
                "enabled": True,
            }
        ]

        quests: list[dict[str, Any]] = []
        for index in range(normalized_config["quest_count"]):
            target_location = locations[(index + 1) % len(locations)]
            contact = npcs[index % len(npcs)]
            quests.append(
                {
                    "id": self._id(normalized_namespace, "quest", index),
                    "title": f"Road to {target_location['name']}",
                    "status": "active",
                    "owner_id": character_id,
                    "region": target_location["region"],
                    "objectives": [
                        {"text": f"Speak with {contact['name']}", "target_kind": "npc", "target_id": contact["id"]},
                        {"text": f"Reach {target_location['name']}", "target_kind": "location", "target_id": target_location["id"]},
                    ],
                    "state": {"generated_namespace": normalized_namespace, "starter": True},
                }
            )

        faction_relations = []
        for index in range(len(factions) - 1):
            faction_relations.append(
                {
                    "faction_a": factions[index]["id"],
                    "faction_b": factions[index + 1]["id"],
                    "stance": self._pick(_STANCES, normalized_seed, normalized_namespace, "faction-stance", index),
                    "tension": int(self._number(normalized_seed, normalized_namespace, "faction-tension", index) % 81) - 40,
                    "trust": int(self._number(normalized_seed, normalized_namespace, "faction-trust", index) % 81) - 40,
                    "state": {"generated_namespace": normalized_namespace},
                }
            )

        # WEGEN-2.0 adds executable runtime seeds. These documents reuse the
        # mechanism, quest, agency, politics and incident kernels; generation
        # does not introduce another predicate/effect language.
        investigate_key = f"{normalized_namespace}_investigated"
        investigate_operator_id = f"{normalized_namespace}__operator_investigate"
        pressure_operator_id = f"{normalized_namespace}__operator_pressure_response"
        operators = [
            {
                "id": investigate_operator_id,
                "name": "Investigate local concerns",
                "bindings": {"actor": {"kinds": ["character", "npc"]}},
                "effects": [
                    {
                        "op": "world_state.set",
                        "key": investigate_key,
                        "value": True,
                        "reason": "procedural agency investigation",
                    }
                ],
                "planning_effects": {investigate_key: True},
                "base_utility": 0.25,
                "cost_hours": 2.0,
                "tags": ["procedural", normalized_namespace, "agency"],
                "metadata": {"generated_namespace": normalized_namespace},
            },
            {
                "id": pressure_operator_id,
                "name": "Respond to regional pressure",
                "effects": [
                    {
                        "op": "world_state.set",
                        "key": f"{normalized_namespace}_pressure_response",
                        "value": True,
                        "reason": "procedural incident response",
                    }
                ],
                "planning_effects": {
                    f"{normalized_namespace}_pressure_response": True
                },
                "tags": ["procedural", normalized_namespace, "incident"],
                "metadata": {"generated_namespace": normalized_namespace},
            },
        ]

        quest_templates: list[dict[str, Any]] = []
        for index, quest in enumerate(quests):
            contact = npcs[index % len(npcs)]
            target_location = locations[(index + 1) % len(locations)]
            quest_templates.append(
                {
                    "template_id": f"{quest['id']}__template",
                    "visibility": "public",
                    "bindings": {
                        "owner": {
                            "kind": "character",
                            "default": f"character:{character_id}",
                        },
                        "contact": {
                            "kind": "npc",
                            "default": f"npc:{contact['id']}",
                        },
                        "place": {
                            "kind": "location",
                            "default": f"location:{target_location['id']}",
                        },
                    },
                    "quest": {
                        "id": quest["id"],
                        "title": quest["title"],
                        "status": "active",
                        "owner_id": "$owner.id",
                        "region": target_location["region"],
                        "objectives": quest["objectives"],
                        "state": {
                            "generated_namespace": normalized_namespace,
                            "runtime_graph": True,
                        },
                    },
                    "nodes": [
                        {
                            "id": "contact",
                            "node_type": "objective",
                            "status": "active",
                            "success": {
                                "event": {
                                    "event_type": "npc_interaction",
                                    "target_id": "$contact.id",
                                }
                            },
                            "state": {"branch_mode": "first"},
                        },
                        {
                            "id": "arrival",
                            "node_type": "objective",
                            "status": "inactive",
                            "success": {
                                "event": {
                                    "event_type": "movement",
                                    "actor_id": "$owner.id",
                                    "payload": {
                                        "kind": "character",
                                        "to": "$place.id",
                                    },
                                }
                            },
                            "state": {"terminal": True},
                        },
                    ],
                    "edges": [
                        {
                            "from_node": "contact",
                            "to_node": "arrival",
                            "condition": {},
                            "priority": 100,
                        }
                    ],
                }
            )

        agency_affordances = [
            {
                "id": f"{normalized_namespace}__affordance_investigate_{index + 1:02d}",
                "operator_id": investigate_operator_id,
                "source_kind": "location",
                "source_id": location["id"],
                "location_id": location["id"],
                "visibility": "public",
                "actor_kinds": ["character", "npc"],
                "bindings": {},
                "permission": {"max_travel_hours": 24.0},
                "belief_requirements": [],
                "base_utility": round(
                    0.1
                    + (
                        self._number(
                            normalized_seed,
                            normalized_namespace,
                            "affordance-utility",
                            index,
                        )
                        % 31
                    )
                    / 100.0,
                    3,
                ),
                "value_modifiers": {"curiosity": 0.2, "duty": 0.1},
                "metadata": {"generated_namespace": normalized_namespace},
            }
            for index, location in enumerate(locations)
        ]
        agency_goals = [
            {
                "id": f"{normalized_namespace}__goal_investigate_{index + 1:02d}",
                "actor_kind": "npc",
                "actor_id": faction["leader_id"],
                "description": "Investigate the concerns affecting the faction's region.",
                "desired_state": {investigate_key: True},
                "priority": round(0.5 + index / 10.0, 3),
                "status": "active",
                "source_kind": "faction",
                "source_id": faction["id"],
                "visibility": "private",
                "metadata": {"generated_namespace": normalized_namespace},
            }
            for index, faction in enumerate(factions)
        ]
        agency_personality_values = [
            {
                "actor_kind": "npc",
                "actor_id": faction["leader_id"],
                "value_key": value_key,
                "weight": round(weight + index / 20.0, 3),
                "metadata": {"generated_namespace": normalized_namespace},
            }
            for index, faction in enumerate(factions)
            for value_key, weight in (("curiosity", 0.7), ("duty", 0.9))
        ]

        politics_controls = [
            {
                "location_id": location["id"],
                "controller_faction_id": factions[index % len(factions)]["id"],
                "control": round(0.55 + (index % 4) * 0.1, 3),
                "occupation_state": "controlled",
                "reason": "procedural regional stewardship",
                "metadata": {"generated_namespace": normalized_namespace},
            }
            for index, location in enumerate(locations)
        ]
        politics_claims = [
            {
                "id": f"{normalized_namespace}__claim_resource_{index + 1:02d}",
                "claimant_faction_id": factions[index % len(factions)]["id"],
                "target_kind": "resource",
                "target_id": node["id"],
                "claim_type": "stewardship",
                "strength": round(0.35 + (index % 5) * 0.1, 3),
                "visibility": "public",
                "metadata": {"generated_namespace": normalized_namespace},
            }
            for index, node in enumerate(resource_nodes)
        ]
        politics_grievances = [
            {
                "id": f"{normalized_namespace}__grievance_{index + 1:02d}",
                "aggrieved_faction_id": relation["faction_a"],
                "against_faction_id": relation["faction_b"],
                "grievance_type": "regional_competition",
                "severity": round(
                    min(1.0, 0.15 + abs(float(relation["tension"])) / 100.0), 3
                ),
                "source_kind": "faction_relation",
                "source_id": f"{normalized_namespace}__relation_{index + 1:02d}",
                "visibility": "public",
                "metadata": {
                    "generated_namespace": normalized_namespace,
                    "stance": relation["stance"],
                },
            }
            for index, relation in enumerate(faction_relations)
        ]

        pressure_specs = (
            ("market_shortage", "economic", "market_shortage"),
            ("instability", "political", "instability"),
            ("environment_hazard", "environment", "environment_hazard"),
        )
        incident_definitions = [
            {
                "id": f"{normalized_namespace}__incident_{name}",
                "category": category,
                "scope_mode": "location",
                "eligibility": {
                    "pressure": {"key": pressure_key, "op": "exists"}
                },
                "weights": [{"pressure": pressure_key, "coefficient": 2.0}],
                "bindings": {
                    "local_actor": {
                        "kind": "npc",
                        "local": True,
                        "required": False,
                    }
                },
                "operator_id": pressure_operator_id,
                "event_type": f"generated_{name}",
                "summary_template": f"{name.replace('_', ' ').title()} affects {{scope_id}}.",
                "cooldown_minutes": 10080,
                "suppression_minutes": 1440,
                "sensitivity": "PUBLIC",
                "enabled": True,
            }
            for name, category, pressure_key in pressure_specs
        ]
        employment_jobs: list[dict[str, Any]] = []
        if normalized_employment is not None:
            for index, location in enumerate(locations):
                location_id = str(location["id"])
                employment_jobs.append({
                    "id": f"{normalized_namespace}__employment_job_{index + 1:02d}",
                    "kind": "local_labor",
                    "title": f"Work at {location['name']}",
                    "location_id": location_id,
                    "priority": 1.0,
                    "capacity": normalized_employment["job_capacity"],
                    "requirements": {},
                    "effects": [],
                    "metadata": {
                        "generated_namespace": normalized_namespace,
                        "advertisement": {"visibility": "public"},
                    },
                    "terms": {
                        "employer_kind": "location",
                        "employer_id": location_id,
                        "currency_key": normalized_employment["currency_key"],
                        "wage_amount": normalized_employment["wage_amount"],
                        "shift_minutes": normalized_employment["shift_minutes"],
                        "max_commute_hours": normalized_employment["max_commute_hours"],
                        "wage_mode": normalized_employment["wage_mode"],
                    },
                })
        runtime_payload = {
            "quest_templates": quest_templates,
            "agency_affordances": agency_affordances,
            "agency_goals": agency_goals,
            "agency_personality_values": agency_personality_values,
            "politics_controls": politics_controls,
            "politics_claims": politics_claims,
            "politics_grievances": politics_grievances,
            "incident_definitions": incident_definitions,
        } if self.contract_version == GENERATION_CONTRACT_VERSION else {}
        if employment_jobs:
            runtime_payload["employment_jobs"] = employment_jobs

        if wildlife_stock_profile is not None:
            if (wildlife_stock_profile != "wild_game_v1" or mode != "bootstrap"
                    or self.contract_version != GENERATION_CONTRACT_VERSION):
                raise ValueError("unsupported wildlife stock profile")
            if len(resource_nodes) >= 40:
                raise ValueError("wildlife stock requires space for one more resource")
            # Append after markets, extractors and claims so no operator starts
            # with stock, ownership or automatic harvesting rights.
            game_id = f"{normalized_namespace}__item_wild_game"
            items.append({"id": game_id, "name": "Wild game", "base_price": 3,
                          "tags": ["resource", normalized_namespace]})
            recipes.append({
                "id": f"{normalized_namespace}__recipe_cook_game", "kind": "cook",
                "inputs": {game_id: 1.0}, "output_item_id": provisions_id, "output_qty": 1.0,
                "dc": 10, "hours": 1.0,
                "metadata": {"generated_namespace": normalized_namespace, "player_craftable": True},
            })
            resource_nodes.append({
                "id": f"{normalized_namespace}__resource_wild_game",
                "location_id": locations[0]["id"], "item_id": game_id,
                "qty": 6, "qty_max": 12, "regen_per_day": 1,
                "season_mult": {"winter": 0.5, "summer": 1.25},
                "metadata": {"generated_namespace": normalized_namespace,
                             "wilderness_observable": True,
                             "wilderness_aggregate_wildlife": True,
                             "wilderness_habitat_regen_per_day": 1,
                             "wilderness_methods": ["hunt", "trap"]},
            })
            # Only seed a wild predator after human jobs, quests and services
            # have their assignees. A named animal is separate from prey stock.
            if len(npcs) < 60 and normalized_setting is None:
                home = locations[0]["id"]
                ecology = {"prey_resource_id": resource_nodes[-1]["id"],
                           "nest_location": home, "nest_season": "spring"}
                if len(locations) > 1:
                    ecology["migration"] = {"summer": locations[1]["id"], "autumn": home, "winter": home}
                npcs.append({"id": f"{normalized_namespace}__wild_raptor", "name": "Hunting bird",
                             "location": home, "hp": 4, "max_hp": 4,
                             "stats": {"wilderness_creature": True, "wildlife_ecology": ecology}})
        payload: dict[str, Any] = {
            "items": items,
            "locations": locations,
            "climates": climates,
            "location_links": location_links,
            "factions": factions,
            "archetypes": archetypes,
            "npcs": npcs,
            "characters": characters,
            "resource_nodes": resource_nodes,
            "recipes": recipes,
            "rules": rules,
            "economy_markets": economy_markets,
            "economy_market_items": economy_market_items,
            "economy_extractors": economy_extractors,
            "economy_producers": economy_producers,
            "economy_routes": economy_routes,
            "economy_supply_links": economy_supply_links,
            "economy_inventories": economy_inventories,
            "economy_balances": economy_balances,
            "settlement_profiles": settlement_profiles,
            "population_cohorts": population_cohorts,
            "quests": quests,
            "faction_relations": faction_relations,
            "operators": operators,
        }
        if mode == "bootstrap":
            payload["world_bible"] = {
                "generation_contract": self.contract_version,
                "generation_seed": normalized_seed,
                "generation_namespace": normalized_namespace,
                "generation_config": normalized_config,
                **({"title": normalized_profile["title"]} if "title" in normalized_profile else {}),
                **({"premise": normalized_profile["premise"]} if "premise" in normalized_profile else {}),
                "tone": normalized_profile.get("tone") or self._pick(("bright frontier", "grounded wonder", "heroic folklore", "somber mystery"), normalized_seed, normalized_namespace, "tone"),
                "magic": normalized_profile.get("magic") or self._pick(("low", "rare but real", "widely known"), normalized_seed, normalized_namespace, "magic"),
                **({"player_concept": normalized_profile["player_concept"]} if "player_concept" in normalized_profile else {}),
                **({"player_ancestry": normalized_profile["player_ancestry"]} if "player_ancestry" in normalized_profile else {}),
                **({"setting_spec": normalized_setting} if normalized_setting is not None else {}),
            }

        # WESPACE is deliberately opt-in at this low-level seam. Existing code
        # which calls ``generate`` without a spatial spec therefore receives the
        # byte-for-byte WEGEN-2.0 payload it received before v5.5. Public New
        # Game opts in explicitly in app.py.
        if spatial_spec is not None:
            if not isinstance(spatial_spec, Mapping):
                raise TypeError("spatial_spec must be an object")
            spec = dict(spatial_spec)
            spatial_mode = str(spec.get("mode", "original")).strip().lower()
            if normalized_setting is not None and spatial_mode == "canonical":
                raise ValueError("setting_spec requires original spatial generation")
            from .spatial import (
                build_original_world,
                import_canonical_pack,
                semantic_digest,
            )

            if spatial_mode == "original":
                unknown = sorted(
                    set(spec)
                    - {
                        "mode", "width", "height", "miles_per_unit", "config",
                        "starting_terrain", "starting_climate", "relationship_scale",
                    }
                )
                if unknown:
                    raise ValueError(
                        "unknown original spatial spec keys: " + ", ".join(unknown)
                    )
                brief_keys = {
                    "starting_terrain", "starting_climate", "relationship_scale"
                }
                supplied_brief_keys = brief_keys.intersection(spec)
                if supplied_brief_keys and supplied_brief_keys != brief_keys:
                    missing = sorted(brief_keys - supplied_brief_keys)
                    raise ValueError(
                        "typed original spatial brief requires: " + ", ".join(missing)
                    )
                starting_terrain = None
                starting_climate = None
                relationship_scale = None
                spatial_config = spec.get("config")
                if supplied_brief_keys:
                    starting_terrain = spec["starting_terrain"]
                    starting_climate = spec["starting_climate"]
                    relationship_scale = spec["relationship_scale"]
                    for field, value in (
                        ("starting_terrain", starting_terrain),
                        ("starting_climate", starting_climate),
                        ("relationship_scale", relationship_scale),
                    ):
                        if not isinstance(value, str):
                            raise TypeError(f"spatial_spec.{field} must be a string")
                    if starting_terrain not in _SPATIAL_TERRAIN_CLIMATES:
                        raise ValueError("unsupported starting terrain")
                    expected_climate = _SPATIAL_TERRAIN_CLIMATES[starting_terrain]
                    if starting_climate != expected_climate:
                        raise ValueError(
                            f"starting_climate must be {expected_climate} for "
                            f"starting_terrain={starting_terrain}"
                        )
                    if relationship_scale not in _SPATIAL_RELATIONSHIP_SCALE:
                        raise ValueError("relationship_scale must be nearby or regional")
                    conflicting_scale = sorted(
                        {"width", "height", "miles_per_unit"}.intersection(spec)
                    )
                    if conflicting_scale:
                        raise ValueError(
                            "relationship_scale cannot be combined with: "
                            + ", ".join(conflicting_scale)
                        )
                    if spatial_config is not None and not isinstance(spatial_config, Mapping):
                        raise TypeError("spatial_spec.config must be an object")
                    spatial_config = {
                        **_SPATIAL_CLIMATE_CONFIG[starting_climate],
                        **dict(spatial_config or {}),
                    }
                scale = (
                    _SPATIAL_RELATIONSHIP_SCALE[relationship_scale]
                    if relationship_scale is not None
                    else {}
                )
                built = build_original_world(
                    payload["locations"],
                    seed=normalized_seed,
                    namespace=normalized_namespace,
                    width=int(spec.get("width", scale.get("width", 96))),
                    height=int(spec.get("height", scale.get("height", 64))),
                    miles_per_unit=float(
                        spec.get("miles_per_unit", scale.get("miles_per_unit", 5.0))
                    ),
                    config=spatial_config,
                    starting_terrain=starting_terrain,
                    reserve_development=normalized_civilization is not None,
                )
                payload["locations"] = built["locations"]
                payload["location_links"] = built["location_links"]
                spatial_package = built["spatial"]
            elif spatial_mode == "canonical":
                unknown = sorted(set(spec) - {"mode", "pack", "trusted_sha256"})
                if unknown:
                    raise ValueError(
                        "unknown canonical spatial spec keys: " + ", ".join(unknown)
                    )
                pack = spec.get("pack")
                trusted_sha256 = spec.get("trusted_sha256")
                if not isinstance(pack, Mapping) or not isinstance(trusted_sha256, str) or not trusted_sha256.strip():
                    raise ValueError(
                        "canonical spatial generation requires a trusted pack and trusted_sha256"
                    )
                spatial_package = import_canonical_pack(
                    pack, trusted_sha256=trusted_sha256.strip().lower()
                )
                generated_ids = {str(row["id"]) for row in payload["locations"]}
                spatial_ids = {
                    str(place["location_id"])
                    for place in spatial_package["places"]
                }
                if spatial_ids != generated_ids:
                    raise ValueError(
                        "canonical spatial pack must cover exactly the generated location IDs"
                    )
                place_by_id = {
                    str(place["location_id"]): place
                    for place in spatial_package["places"]
                }
                for location in payload["locations"]:
                    place = place_by_id[str(location["id"])]
                    location["name"] = place["name"]
                    location["description"] = place["description"]
                    location["region"] = place["region"]
                    location["x"] = place["x_miles"]
                    location["y"] = place["y_miles"]
                payload["location_links"] = [
                    {
                        "from_id": route["from_id"],
                        "to_id": route["to_id"],
                        "travel_hours": route["travel_hours"],
                        "road_quality": route["road_quality"],
                        "bidirectional": route["bidirectional"],
                        "metadata": {
                            "spatial_contract": spatial_package["contract"],
                            "spatial_route_id": route["id"],
                            "distance_miles": route["distance_miles"],
                            "crossings": route["crossings"],
                            "transport_mode": (
                                "mixed" if route["crossings"] else "road"
                            ),
                        },
                    }
                    for route in spatial_package["routes"]
                ]
            else:
                raise ValueError("spatial_spec.mode must be original or canonical")

            map_biomes = {
                str(place["location_id"]): str(place["biome"]).lower()
                for place in spatial_package["places"]
            }
            spatial_places_by_id = {
                str(place["location_id"]): place
                for place in spatial_package["places"]
            }
            for location_index, location in enumerate(payload["locations"]):
                location_id = str(location["id"])
                terrain_biome = map_biomes[location_id]
                if terrain_biome not in _SPATIAL_BIOME_TO_WORLD:
                    raise ValueError(
                        f"unsupported spatial terrain biome: {terrain_biome}"
                    )
                world_biome = _SPATIAL_BIOME_TO_WORLD[terrain_biome]
                state = dict(location.get("state") or {})
                state["biome"] = world_biome
                state["terrain_biome"] = terrain_biome
                location["state"] = state
                if spatial_mode == "original":
                    location["region"] = _BIOME_REGION[world_biome]
                    authored_location = (
                        normalized_setting["locations"][location_index]
                        if normalized_setting is not None
                        and location_index < len(normalized_setting["locations"])
                        else None
                    )
                    if authored_location:
                        location["name"] = authored_location["name"]
                    location["description"] = (
                        authored_location["description"]
                        if authored_location and "description" in authored_location
                        else f"{location['name']} is a generated {world_biome} "
                        "settlement and travel anchor."
                    )
                    spatial_place = spatial_places_by_id[location_id]
                    spatial_place["region"] = location["region"]
                    if authored_location:
                        spatial_place["name"] = location["name"]
                        spatial_place["description"] = location["description"]
                tags = [
                    str(tag)
                    for tag in location.get("tags") or []
                    if str(tag) not in _BIOMES
                    and str(tag) not in _SPATIAL_BIOME_TO_WORLD
                ]
                tags.extend((world_biome, f"terrain:{terrain_biome}"))
                location["tags"] = list(dict.fromkeys(tags))
            if spatial_mode == "original":
                spatial_package["digest"] = semantic_digest(
                    {
                        key: value
                        for key, value in spatial_package.items()
                        if key != "digest"
                    }
                )
            for climate in payload["climates"]:
                terrain_biome = map_biomes[str(climate["scope_id"])]
                world_biome = _SPATIAL_BIOME_TO_WORLD[terrain_biome]
                climate["climate"] = _BIOME_CLIMATE[world_biome]
                climate_state = dict(climate.get("state") or {})
                climate_state["biome"] = world_biome
                climate_state["terrain_biome"] = terrain_biome
                climate["state"] = climate_state
            payload["spatial"] = spatial_package
            if mode == "bootstrap":
                payload["world_bible"]["spatial_contract"] = str(
                    spatial_package.get("contract", "")
                )
                payload["world_bible"]["spatial_mode"] = spatial_mode
                if spatial_mode == "original" and supplied_brief_keys:
                    payload["world_bible"]["spatial_brief"] = {
                        key: spec[key] for key in sorted(brief_keys)
                    }

        # Derive shipments from the same final roads as freight and walking.
        # Legacy replay keeps the original generation order and travel costs.
        final_routes = include_current_interactions and mode == "bootstrap"
        if final_routes:
            from .commission_setup import _open_road
        for index, link in enumerate(payload["location_links"] if final_routes else location_links):
            if final_routes and not _open_road(link):
                continue
            directions = [(str(link["from_id"]), str(link["to_id"]))]
            if bool(link.get("bidirectional", True)):
                directions.append((str(link["to_id"]), str(link["from_id"])))
            for direction_index, (from_id, to_id) in enumerate(directions):
                economy_routes.append(
                    {
                        "id": f"{normalized_namespace}__route_{index + 1:02d}_{direction_index + 1}",
                        "from_location_id": from_id,
                        "to_location_id": to_id,
                        "travel_hours": float(link["travel_hours"]),
                        "capacity_qty_per_day": 50.0,
                        "risk": 0.05,
                        "cost_per_qty": 0.1,
                        "active": True,
                        "state": {"generated_namespace": normalized_namespace},
                    }
                )

        market_by_location = {row["location_id"]: row["id"] for row in economy_markets}
        for route in economy_routes:
            source_market_id = market_by_location.get(route["from_location_id"])
            dest_market_id = market_by_location.get(route["to_location_id"])
            if source_market_id and dest_market_id:
                economy_supply_links.append(
                    {
                        "id": f"{route['id']}__provisions",
                        "source_market_id": source_market_id,
                        "dest_market_id": dest_market_id,
                        "item_id": provisions_id,
                        "reorder_point": 4.0,
                        "reorder_qty": 8.0,
                        "source_reserve": 6.0,
                        "route_id": route["id"],
                        "settle": True,
                        "enabled": True,
                        "state": {"generated_namespace": normalized_namespace},
                    }
                )

        if include_current_interactions:
            locations_by_id = {
                str(location["id"]): location for location in payload["locations"]
            }
            payload["town_services"] = [
                _generated_lodging_row(
                    self,
                    seed=normalized_seed,
                    namespace=normalized_namespace,
                    location=locations_by_id[location_id],
                    location_index=index,
                    provider_npc_id=lodging_provider_by_location[location_id],
                )
                for index, location_id in enumerate(
                    str(location["id"]) for location in payload["locations"]
                )
                if location_id in lodging_provider_by_location
                and _location_supports_lodging(locations_by_id[location_id])
            ]

            # Current public New Game receives one ordinary paid-freight path.
            # Authoring materializes the depot through the registered-service
            # child-interior path, keeping it outside settlement markets,
            # population, civilization and atlas loops.
            source_location = str(payload["locations"][0]["id"])
            from .generated_opportunities import freight_destination
            destination_parent_id, parent_travel_hours, lease_minutes = freight_destination(
                payload, source_location, market_provider_by_location
            )
            destination_parent = locations_by_id[destination_parent_id]
            depot_name = f"{destination_parent['name']} Freight Depot"
            provider_id = market_provider_by_location[source_location]
            depot_provider_id = market_provider_by_location[destination_parent_id]
            payload["player_freight_setups"] = [{
                "id": f"{normalized_namespace}__freight_setup_01",
                "source_location_id": source_location,
                "destination_location_id": destination_parent_id,
                "operator_id": provider_id,
                "depot_operator_id": depot_provider_id,
                "depot_service_id": f"{normalized_namespace}__freight_depot_service_01",
                "depot_name": depot_name,
                "storage_label": depot_name,
                "shipping_service_id": f"{normalized_namespace}__freight_service_01",
                "shipping_service_name": f"{payload['locations'][0]['name']} Freight Office",
                "route_id": f"{normalized_namespace}__route_freight_01",
                "item_ids": [provisions_id],
                "max_qty": 50.0,
                "currency_key": "gp",
                "rent_amount": 4.0,
                "rent_minutes": max(_DEFAULT_FREIGHT_RENT_MINUTES, lease_minutes),
                "travel_hours": parent_travel_hours,
                "capacity_qty_per_day": 50.0,
                "risk": 0.0,
                "cost_per_qty": 0.5,
            }]

        if normalized_civilization is not None:
            from .civilization_defaults import prepare_generated_civilization
            prepare_generated_civilization(
                payload, normalized_civilization, authored_controls=politics_controls
            )

        if normalized_institution_favor is not None:
            from .institution_mission_setup import INSTITUTION_FAVOR_SETUP_VERSION
            from .generated_opportunities import StartUnavailable

            favor_location_id = str(payload["locations"][0]["id"])
            favor_operator_id = market_provider_by_location[favor_location_id]
            favor_operator = next(
                npc for npc in npcs if str(npc["id"]) == favor_operator_id
            )
            favor_faction_id = str(favor_operator["faction_id"])
            favor_reward = 10.0
            favor_balance_key = ("faction", favor_faction_id, "gp")
            favor_balances = [
                row
                for row in economy_balances
                if (
                    str(row["owner_kind"]),
                    str(row["owner_id"]),
                    str(row["currency_key"]),
                )
                == favor_balance_key
            ]
            if len(favor_balances) > 1:
                raise ValueError("generated faction purse is duplicated")
            if not favor_balances:
                source_purse = next(
                    row
                    for row in economy_balances
                    if str(row["owner_kind"]) == "location"
                    and str(row["owner_id"]) == favor_location_id
                    and str(row["currency_key"]) == "gp"
                )
                if float(source_purse["amount"]) + 1e-9 < favor_reward:
                    raise StartUnavailable("supplies", "generated locality cannot fund its institution favor")
                source_purse["amount"] = float(source_purse["amount"]) - favor_reward
                favor_balances.append(
                    {
                        "owner_kind": "faction",
                        "owner_id": favor_faction_id,
                        "currency_key": "gp",
                        "amount": favor_reward,
                    }
                )
                economy_balances.append(favor_balances[0])
            if float(favor_balances[0]["amount"]) + 1e-9 < favor_reward:
                raise StartUnavailable("supplies", "generated faction purse cannot fund its institution favor")
            payload["institution_favor_setups"] = [
                {
                    "contract": INSTITUTION_FAVOR_SETUP_VERSION,
                    "template_id": f"{normalized_namespace}__favor_template_01",
                    "policy_id": f"{normalized_namespace}__favor_policy_01",
                    "faction_id": favor_faction_id,
                    "role_id": f"{normalized_namespace}__favor_steward_01",
                    "objective_id": f"{normalized_namespace}__offer_favor_01",
                    "operator_npc_id": favor_operator_id,
                    "source_region": favor_location_id,
                    "beneficiary_npc_id": favor_operator_id,
                    "market_id": f"{normalized_namespace}__market_01",
                    "item_id": grain_id,
                    "currency_key": "gp",
                    "reward_amount": favor_reward,
                    "max_attempts": 2,
                    "base_utility": 100.0,
                }
            ]

        generation_core = {
            # Prepared defaults are part of the authoritative payload digest.
            "contract_version": self.contract_version,
            "seed": normalized_seed,
            "namespace": normalized_namespace,
            "mode": mode,
            "anchor_location_id": normalized_anchor,
            "config": normalized_config,
            "payload": payload,
        }
        if runtime_payload:
            generation_core["runtime"] = runtime_payload
        if normalized_employment is not None:
            generation_core["employment_profile"] = normalized_employment
        if normalized_civilization is not None:
            generation_core["civilization_profile"] = normalized_civilization
        station_outcomes = {}
        if normalized_items is not None:
            from .item_defaults import prepare_generated_items
            station_outcomes = prepare_generated_items(payload, normalized_items)
            generation_core["item_management_profile"] = normalized_items
        if normalized_survival is not None:
            from .survival_defaults import prepare_generated_survival
            prepare_generated_survival(payload, normalized_survival)
            generation_core["survival_profile"] = normalized_survival
        if normalized_starter_farm is not None:
            generation_core["starter_farm_profile"] = normalized_starter_farm
        if wildlife_stock_profile:
            generation_core["wildlife_stock_profile"] = wildlife_stock_profile
        commission_setup = None
        if normalized_starter_business is not None:
            generation_core["starter_business_profile"] = normalized_starter_business
            if normalized_starter_business["contract"] in (COMMISSION_BUSINESS_PROFILE_VERSION, STARTER_BUSINESS_PROFILE_VERSION):
                from .commission_setup import add_commission
                commission_setup = add_commission(payload, normalized_namespace, restock=(
                    normalized_starter_business["contract"] == STARTER_BUSINESS_PROFILE_VERSION
                ))
        if normalized_institution_favor is not None:
            generation_core["institution_favor_profile"] = (
                normalized_institution_favor
            )
        if employment_jobs:
            # Validate the money that remains after founding and faction transfers.
            from .generated_opportunities import validate_shift_funds
            validate_shift_funds(payload, employment_jobs)
        if creature_start is not None:
            from .creature_setup import prepare
            prepare(payload, runtime_payload, normalized_namespace, creature_start)
            generation_core["creature_start"] = creature_start
        content_digest = _digest(generation_core)
        manifest = {
            "contract_version": self.contract_version,
            "seed": normalized_seed,
            "namespace": normalized_namespace,
            "mode": mode,
            "anchor_location_id": normalized_anchor,
            "config": normalized_config,
            "counts": {key: len(value) for key, value in payload.items() if isinstance(value, list)},
            "ids": {key: sorted(str(row["id"]) for row in value if "id" in row) for key, value in payload.items() if isinstance(value, list)},
            "payload_digest": _digest(payload),
            "content_digest": content_digest,
        }
        if spatial_spec is not None:
            manifest["spatial"] = {
                "contract": str(payload["spatial"].get("contract", "")),
                "mode": str(payload["spatial"].get("mode", "")),
                "digest": str(payload["spatial"].get("digest", "")),
            }
        payload["_generation"] = {
            "contract_version": self.contract_version,
            "seed": normalized_seed,
            "namespace": normalized_namespace,
            "mode": mode,
            "anchor_location_id": normalized_anchor,
            "config": normalized_config,
            "content_digest": content_digest,
        }
        if creature_start is not None:
            payload["_generation"]["creature_start"] = creature_start
        if normalized_employment is not None:
            payload["_generation"]["employment_profile"] = normalized_employment
            manifest["employment_profile"] = normalized_employment
        if normalized_civilization is not None:
            payload["_generation"]["civilization_profile"] = normalized_civilization
            manifest["civilization_profile"] = normalized_civilization
        if runtime_payload:
            payload["_generation"]["runtime"] = runtime_payload
        if normalized_items is not None:
            payload["_generation"]["item_management_profile"] = normalized_items
            manifest["item_management_profile"] = normalized_items
        if normalized_survival is not None:
            payload["_generation"]["survival_profile"] = normalized_survival
            manifest["survival_profile"] = normalized_survival
        if normalized_starter_farm is not None:
            payload["_generation"]["starter_farm_profile"] = normalized_starter_farm
            manifest["starter_farm_profile"] = normalized_starter_farm
        if wildlife_stock_profile:
            payload["_generation"]["wildlife_stock_profile"] = wildlife_stock_profile
            manifest["wildlife_stock_profile"] = wildlife_stock_profile
        if normalized_starter_business is not None:
            payload["_generation"]["starter_business_profile"] = (
                normalized_starter_business
            )
            manifest["starter_business_profile"] = normalized_starter_business
            if commission_setup is not None:
                manifest["workshop_commission"] = commission_setup
        if normalized_institution_favor is not None:
            payload["_generation"]["institution_favor_profile"] = (
                normalized_institution_favor
            )
            manifest["institution_favor_profile"] = normalized_institution_favor
        if mode == "bootstrap" and self.contract_version == GENERATION_CONTRACT_VERSION:
            from .generated_opportunities import site_opportunities
            manifest["site_opportunities"] = site_opportunities(
                payload, employment_jobs, check_start=include_current_interactions
            )
            for site in manifest["site_opportunities"]:
                if site["location_id"] in station_outcomes:
                    site["npc_provisions_station"] = station_outcomes[site["location_id"]]
        if runtime_payload:
            manifest["runtime_counts"] = {
                key: len(value) for key, value in runtime_payload.items()
            }
        return {
            "contract_version": self.contract_version,
            "seed": normalized_seed,
            "namespace": normalized_namespace,
            "mode": mode,
            "config": normalized_config,
            "manifest": manifest,
            "content_digest": content_digest,
            "payload": payload,
        }


__all__ = ["GENERATION_CONTRACT_VERSION", "SUPPORTED_GENERATION_CONTRACTS", "ProceduralWorldGenerator"]
