"""Read-only, actor-scoped proposals for a small public intent vocabulary.

This is deliberately not a general natural-language parser.  It recognizes a
closed set of lexical families, projects only the controlled character's
bounded public scene, and returns canonical public actions only after the
existing structural and reference validators accept them.  It never executes
an action, persists an observation, or creates an audit record.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .action_contracts import action_input_schema, validate_action
from .action_errors import ActionContractError
from .action_references import (
    _active_actor_combat_ids_db,
    resolve_action_references,
)
from .agency import AgencyKernel
from .choice_discovery import (
    is_movement_request, market_name_rank, movement_name_rank, named_target_request, public_name_rank, request_words,
)
from .economy import EconomyKernel
from .equipment import EquipmentKernel
from .public_action_providers import PUBLIC_ACTION_REGISTRY
from .public_action_registry import discovery_entry_actions
from .public_turn_contract import available_public_capabilities_db
from .public_visibility import PERSON_STATS_SQL, public_visibility_sql
from .rules import RulesKernel
from .travel_offers import travel_options

if TYPE_CHECKING:
    from .engine import WorldEngine


ACTION_PROPOSAL_VERSION = "WE-ACTION-PROPOSALS-1.3"
MAX_PLAYER_TEXT = 500
MAX_PROPOSALS = 16
MAX_LOCAL_CHOICES = 24
MAX_EQUIPMENT_CHOICES = 32

_GENERIC_DISCOVERY_STOP_WORDS = frozenset({
    "a", "an", "and", "as", "at", "be", "by", "can", "character", "current",
    "exact", "for", "from", "in", "interact", "local", "of", "on", "only",
    "or", "player", "public", "return", "safe", "server", "the", "their", "this",
    "to", "use", "with",
})

_FAMILY_WORDS = {
    "affordance": ("investigate", "search", "examine", "affordance"),
    "dialogue": ("talk", "speak", "ask", "tell", "chat", "dialogue"),
    "equipment": (
        "equipment",
        "inventory",
        "gear",
        "equip",
        "wear",
        "wield",
        "unequip",
        "remove",
        "take off",
    ),
    "environment": ("environment", "weather", "terrain", "surroundings"),
    "look": ("look", "look around", "survey", "what can i do", "options"),
    "market": ("market", "shop", "browse", "trade", "wares"),
    "player_interaction": (
        "interact", "interaction", "object", "lodging", "gift", "sneak",
        "pickpocket", "crime",
    ),
    "population": ("population", "community", "census", "people here"),
    "route": ("route", "path", "navigate", "navigation"),
    "rules": (
        "rules", "effects", "activities", "activity", "attack", "strike",
    ),
    "check": ("check", "roll", "test"),
    "wait": ("wait", "advance time", "pass time"),
    "combat": ("combat", "fight", "duel", "battle"),
    "visual": ("visual", "image", "picture", "illustration"),
}


def _clean_text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("player_text must be text")
    if len(value) > MAX_PLAYER_TEXT:
        raise ValueError(f"player_text exceeds {MAX_PLAYER_TEXT} characters")
    return " ".join(value.strip().split())


def _normalized(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _mentions(text: str, value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    needle = _normalized(value)
    haystack = _normalized(text)
    if not needle:
        return False
    return f" {needle} " in f" {haystack} "


def _local_page(rows, matches=None):
    """Keep one page plus a truncation witness. Never choose a first homonym."""
    first, found = [], []
    for row in rows:
        if len(first) <= MAX_LOCAL_CHOICES:
            first.append(row)
        if matches is None:
            if len(first) > MAX_LOCAL_CHOICES:
                break
        elif matches(row["id"], row["name"]):
            found.append(row)
            if len(found) > MAX_LOCAL_CHOICES:
                break
    return found or first, len(first) > MAX_LOCAL_CHOICES


def _family_requested(text: str, family: str) -> bool:
    normalized = _normalized(text)
    return any(
        re.search(rf"(?:^| ){re.escape(_normalized(word))}(?: |$)", normalized)
        is not None
        for word in _FAMILY_WORDS[family]
    )


def _choice(identifier: str, label: str) -> dict[str, str]:
    return {"id": identifier, "label": label[:200]}


def _schema_discriminator_choices(
    capability_id: str, property_name: str
) -> list[dict[str, Any]]:
    """Read bounded discriminator choices from the executable schema."""

    schema = action_input_schema(capability_id)
    found: dict[str, set[str]] = {}

    def visit(value: Any) -> None:
        if len(found) >= MAX_LOCAL_CHOICES:
            return
        if isinstance(value, Mapping):
            properties = value.get("properties")
            if isinstance(properties, Mapping):
                prop = properties.get(property_name)
                if isinstance(prop, Mapping):
                    values = [prop.get("const")]
                    if isinstance(prop.get("enum"), list):
                        values.extend(prop["enum"])
                    required = {
                        item
                        for item in value.get("required", [])
                        if isinstance(item, str) and item != property_name
                    }
                    for item in values:
                        if isinstance(item, str):
                            found.setdefault(item, set()).update(required)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    return [
        {
            "id": value,
            "label": value.replace("_", " ").title(),
            "required_fields": sorted(found[value]),
        }
        for value in sorted(found)[:MAX_LOCAL_CHOICES]
    ]


def _schema_check_choices() -> list[dict[str, Any]]:
    """Project Rules check variants without accepting the default DC as intent."""

    schema = action_input_schema("rules.check")
    definitions = schema.get("$defs", {})

    def resolve(value: Any) -> Mapping[str, Any] | None:
        if not isinstance(value, Mapping):
            return None
        reference = value.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            target = definitions.get(reference.removeprefix("#/$defs/"))
            return target if isinstance(target, Mapping) else None
        return value

    result: list[dict[str, Any]] = []
    branches = schema.get("anyOf", schema.get("oneOf", []))
    if not isinstance(branches, list):
        return result
    for branch in branches[:MAX_LOCAL_CHOICES]:
        variant = resolve(branch)
        if variant is None or not isinstance(variant.get("properties"), Mapping):
            continue
        properties = variant["properties"]
        required = [
            item
            for item in variant.get("required", [])
            if isinstance(item, str)
        ]
        primary = next(
            (item for item in required if item not in {"dc", "mode"}), None
        )
        if primary is None:
            continue
        # Normal checks have a schema default for DC, but discovery cannot
        # treat that default as the player's intended difficulty.
        if primary in {"skill", "ability"} and "dc" in properties:
            required.append("dc")
        result.append(
            {
                "id": primary,
                "label": primary.replace("_", " ").title(),
                "required_fields": sorted(set(required)),
            }
        )
    return result


def _matched_choices(
    text: str,
    values: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    return [
        value
        for value in values
        if _mentions(text, value.get("id")) or _mentions(text, value.get("label"))
    ]


def _topic(text: str) -> str:
    match = re.search(r"\babout\s+(.+)$", text, flags=re.IGNORECASE)
    if match is None:
        return "general"
    topic = " ".join(match.group(1).strip().split())
    return topic[:200] if topic else "general"


def _registered_entry_actions(provider: Any) -> tuple[str, ...]:
    """Return safe zero-input read entry points declared by a provider contract.

    This derives candidates from the same executable contract used by the turn
    validator.  It deliberately admits only named read conventions whose sole
    required field is their literal ``action`` discriminator.  Reference-bound
    and mutation actions are never synthesized here.
    """

    return discovery_entry_actions(provider)


def _provider_requested(text: str, provider: Any, actions: Sequence[str]) -> bool:
    if not text:
        return True
    haystack = set(_normalized(text).split())
    source = " ".join((
        str(provider.capability_id).replace(".", " "),
        str(provider.domain).replace("_", " "),
        str(provider.discovery.description),
    ))
    needles = {
        word for word in _normalized(source).split()
        if len(word) >= 3 and word not in _GENERIC_DISCOVERY_STOP_WORDS
    }
    return bool(haystack & needles)


def _active_combat_state_db(
    engine: WorldEngine,
    db: Any,
    campaign_id: str,
    actor_id: str,
    location_id: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Return only active combats which already contain the controlled actor."""

    actor_combat_ids = sorted(
        _active_actor_combat_ids_db(engine, db, campaign_id, actor_id)
    )
    truncated = len(actor_combat_ids) > 64
    states: list[dict[str, Any]] = []
    for combat_id in actor_combat_ids[:64]:
        row = db.execute(
            """SELECT id,location,participants_json
               FROM combats WHERE campaign_id=? AND id=? AND status='active'""",
            (campaign_id, combat_id),
        ).fetchone()
        if row is None or str(row["location"] or "") != location_id:
            continue
        raw_participants = engine._loads(row["participants_json"] or "[]")
        if not isinstance(raw_participants, list):
            continue
        participants = [
            {"kind": str(item["kind"]), "id": str(item["id"]),
             **({"public_side": item["public_side"]}
                if item.get("public_side") in {"player", "opposition"} else {})}
            for item in raw_participants[:50]
            if isinstance(item, Mapping)
            and item.get("kind") in {"character", "npc"}
            and isinstance(item.get("id"), str)
            and item.get("id")
        ]
        if not any(item["kind"] == "character" and item["id"] == actor_id for item in participants):
            continue
        states.append(
            {
                "combat_id": str(row["id"]),
                "participants": participants,
            }
        )
    return states, truncated


def rest_options(text: str = "") -> list[dict[str, Any]]:
    """Shared labels and intents. The caller checks actor eligibility and current activity."""
    words = request_words(text) if text else ("rest",)
    return [
        {"label": f"{kind.title()} rest", "capability": "rules.generic",
         "parameters": {"operation": "rest", "payload": {"rest_type": kind}}}
        for kind in ("short", "long") if words in (("rest",), (kind, "rest"))
    ]


def propose_actions(
    engine: WorldEngine,
    campaign_id: str,
    actor_id: str,
    player_text: str = "",
    *,
    capability_id: str | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Return bounded canonical candidates for one controlled character.

    Candidates are suggestions, not authorization or reservations.  The turn
    pipeline must still run its ordinary PBEM and provider commitment checks.
    """

    campaign_id = engine._clean_id(campaign_id)
    actor_id = engine._clean_id(actor_id)
    text = _clean_text(player_text)
    # A topic such as "weather" describes the dialogue, not a second command.
    dialogue_text = text
    before_topic = re.split(r"\babout\s+", text, maxsplit=1, flags=re.IGNORECASE)[0]
    dialogue_prefix = named_target_request(request_words(before_topic))
    if (dialogue_prefix and dialogue_prefix[0] == "npc.dialogue.context"
            or _family_requested(before_topic, "dialogue")):
        text = before_topic.strip()
    words = request_words(text)
    named = named_target_request(words)
    moving = is_movement_request(words)
    rejected = bool(text and not words)
    if capability_id is not None:
        capability_id = engine._clean_id(capability_id)
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if not 1 <= limit <= MAX_PROPOSALS:
        raise ValueError(f"limit must be in 1..{MAX_PROPOSALS}")

    def mention_matches(identifier, name):
        return _mentions(text, identifier) or _mentions(text, name)

    def target_matcher(capability, action):
        if named and named[:2] == (capability, action):
            matcher = market_name_rank if action == "browse" else public_name_rank
            return lambda _, name: matcher(named[2], name) > 0
        return mention_matches

    dialogue_matches = target_matcher("npc.dialogue.context", "talk")
    market_matches = target_matcher("economy.interact", "browse")
    equip_matches = target_matcher("equipment.interact", "equip")
    unequip_matches = target_matcher("equipment.interact", "unequip")
    wants_dialogue = dialogue_matches is not mention_matches or _family_requested(text, "dialogue")
    wants_market = market_matches is not mention_matches or _family_requested(text, "market")
    wants_equip = (named[:2] == ("equipment.interact", "equip") if named else
                   any(_mentions(text, verb) for verb in ("equip", "wear", "wield")))
    wants_unequip = (named[:2] == ("equipment.interact", "unequip") if named else
                     any(_mentions(text, verb) for verb in ("unequip", "remove", "take off")))

    def matching_rows(values, matcher):
        return [item for item in values if matcher(item["id"], item["label"])]

    with engine._db() as db:
        # Check control before looking up a requested character. A caller
        # cannot distinguish another resident from a missing or foreign ID.
        slot = db.execute(
            "SELECT status,active_character_id FROM save_slots WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if slot is not None and (slot["status"] != "active" or slot["active_character_id"] != actor_id):
            raise ActionContractError(
                "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
            )
        try:
            actor = engine._get_actor_db(db, campaign_id, "character", actor_id)
        except KeyError:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            ) from None
        available_capabilities = available_public_capabilities_db(db, campaign_id)
        if str(actor.get("status") or "alive") != "alive" or float(
            actor.get("hp") or 0
        ) <= 0:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            )
        location_id = actor.get("location")
        if not isinstance(location_id, str) or not location_id:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            )
        campaign = db.execute(
            "SELECT world_time,revision FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if campaign is None:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            )

        from .creature_access import current, offers
        creature = current(db, engine, campaign_id, actor_id)
        if creature is not None:
            from .choice_discovery import rank_choices
            choices = offers(creature, available_capabilities)
            if capability_id is not None:
                choices = [choice for choice in choices if choice["capability"] == capability_id]
            return {
                "version": ACTION_PROPOSAL_VERSION,
                "actor": {"kind": "character", "id": actor_id, "location": location_id},
                "world_time": str(campaign["world_time"]), "revision": int(campaign["revision"]),
                "candidates": rank_choices(text, choices, limit=limit) if text else choices[:limit],
                "discovery_actions": [], "missing_inputs": [], "ambiguous_targets": [],
                "recommendation": None,
                "limits": {"candidate_limit": limit, "discovery_action_count": 0,
                           "local_choice_limit": MAX_LOCAL_CHOICES},
            }

        # A selector is a narrowing hint, never an existence oracle. Unknown,
        # non-public, and explicitly disabled identifiers share the same empty
        # projection. In particular, do not enumerate other local choices while
        # answering an unavailable selector.
        if (
            capability_id is not None
            and capability_id not in available_capabilities
        ):
            return {
                "version": ACTION_PROPOSAL_VERSION,
                "actor": {
                    "kind": "character",
                    "id": actor_id,
                    "location": location_id,
                },
                "world_time": str(campaign["world_time"]),
                "revision": int(campaign["revision"]),
                "candidates": [],
                "discovery_actions": [],
                "missing_inputs": [],
                "ambiguous_targets": [],
                "recommendation": None,
                "limits": {
                    "candidate_limit": limit,
                    "discovery_action_count": 0,
                    "local_choice_limit": MAX_LOCAL_CHOICES,
                    "npc_choices_truncated": False,
                    "equipment_choices_truncated": False,
                    "combat_scan_truncated": False,
                    "activity_choices_truncated": False,
                },
            }

        agency = AgencyKernel(engine).public_snapshot_db(
            db, campaign_id, "character", actor_id
        )

        # Filter before the scene's page limit. A destination is a visible
        # name, never a token from an ID, a price, or a travel time.
        def matches_exit(identifier, name):
            return movement_name_rank(words, name) > 0 if moving else mention_matches(identifier, name)

        search_exits = moving or (text and (_family_requested(text, "route") or capability_id == "space.route"))
        scene = engine._player_scene_projection_db(
            db, campaign_id, location_id, [agency],
            exit_matches=matches_exit if search_exits else None,
        )
        equipment = EquipmentKernel(engine).snapshot_db(
            db,
            campaign_id,
            "character",
            actor_id,
            limit=MAX_EQUIPMENT_CHOICES,
            public_actor_kind="character",
            public_actor_id=actor_id,
            item_matches=equip_matches if wants_equip else None,
            unit_matches=unequip_matches if wants_unequip else None,
        )
        market_rows, _ = _local_page(
            EconomyKernel.public_market_rows_db(db, campaign_id, location_id=location_id),
            market_matches if text and wants_market else None,
        )
        npc_rows, npc_truncated = _local_page(db.execute(
            f"""SELECT id,name FROM npcs
               WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
               AND {public_visibility_sql('stats_json')} AND {PERSON_STATS_SQL}
               ORDER BY name,id""",
            (campaign_id, location_id),
        ), dialogue_matches if text and wants_dialogue else None)
        combat_states, combat_scan_truncated = _active_combat_state_db(
            engine, db, campaign_id, actor_id, location_id
        )
        rests = rest_options(text) if text or capability_id == "rules.generic" else []
        pending_activity = bool(rests) and db.execute(
            """SELECT 1 FROM player_activities WHERE campaign_id=? AND actor_kind='character'
               AND actor_id=? AND status IN ('active','interrupted') LIMIT 1""",
            (campaign_id, actor_id),
        ).fetchone() is not None

    actor_rules: Mapping[str, Any] = {}
    rules_requested = (
        capability_id == "rules.generic"
        or (
            capability_id is None
            and (not text or _family_requested(text, "rules"))
        )
    )
    if "rules.generic" in available_capabilities and rules_requested:
        try:
            actor_rules = RulesKernel(engine).get_actor_rules(
                campaign_id, "character", actor_id
            )
        except (KeyError, TypeError, ValueError):
            # Discovery is a fail-closed read. A malformed optional Rules
            # profile must not turn this surface into a partial state oracle.
            actor_rules = {}

    npcs = [
        {"id": str(row["id"]), "label": str(row["name"] or row["id"])}
        for row in npc_rows[:MAX_LOCAL_CHOICES]
    ]
    exits = [
        {
            "id": str(item["destination_id"]),
            "label": str(item.get("destination_name") or item["destination_id"]),
        }
        for item in scene.get("exits", [])[:MAX_LOCAL_CHOICES]
        if isinstance(item, Mapping) and isinstance(item.get("destination_id"), str)
    ]
    markets = [
        {"id": str(item["id"]), "label": str(item["name"] or item["id"])}
        for item in market_rows[:MAX_LOCAL_CHOICES]
    ]
    affordances = [
        {
            "id": str(item["id"]),
            # The actor's public directory promises a survey of local services.
            # Keep the exact identifier for matching and execution only.
            "label": ("local services" if item.get("discovery_policy") == "public_directory_only"
                      else "the area"),
            "capability": item.get("capability"),
            "parameters": item.get("parameters"),
        }
        for item in agency.get("available_affordances", [])[:MAX_LOCAL_CHOICES]
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    ]
    equip_options = [
        {
            "id": str(item["item_id"]),
            "label": str(item.get("name") or item["item_id"]),
            "unit_id": next(iter(item.get("equip_unit_ids") or []), None),
        }
        for item in equipment.get("options", [])[:MAX_EQUIPMENT_CHOICES]
        if isinstance(item, Mapping)
        and isinstance(item.get("item_id"), str)
        and item.get("can_equip") is True
    ]
    equipped_units = [
        {
            "id": str(item["unit_id"]),
            "item_id": str(item["item_id"]),
            "label": str(item.get("name") or item["item_id"]),
        }
        for item in equipment.get("units", [])[:MAX_EQUIPMENT_CHOICES]
        if isinstance(item, Mapping)
        and item.get("equipped") is True
        and isinstance(item.get("unit_id"), str)
        and isinstance(item.get("item_id"), str)
    ]

    candidates: list[dict[str, Any]] = []
    missing_inputs: list[dict[str, Any]] = []
    ambiguous_targets: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(label: str, capability: str, parameters: Mapping[str, Any]) -> None:
        if (
            capability not in available_capabilities
            or (capability_id is not None and capability != capability_id)
            or len(candidates) >= limit
        ):
            return
        try:
            canonical = validate_action(capability, parameters)
            resolved = resolve_action_references(
                engine,
                campaign_id,
                actor_kind="character",
                actor_id=actor_id,
                capability_id=capability,
                parameters=canonical,
            ).parameters
        except ActionContractError:
            return
        key = json.dumps(
            [capability, resolved], sort_keys=True, separators=(",", ":")
        )
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "label": str(label)[:200],
                "capability": capability,
                "parameters": resolved,
            }
        )

    def unresolved(family: str, field: str, values: Sequence[Mapping[str, Any]], matches=None) -> None:
        capability = {
            "move": "actor.move", "dialogue": "npc.dialogue.context",
            "affordance": "agency.affordance.execute", "market": "economy.interact",
            "equipment": "equipment.interact",
        }.get(family)
        if (
            capability not in available_capabilities
            or (capability_id is not None and capability != capability_id)
        ):
            return
        # Movement rows already passed the visible-name filter above.
        if matches is None:
            matches = values if family == "move" else _matched_choices(text, values)
        offered = matches if len(matches) > 1 else values
        choices = [_choice(str(item["id"]), str(item["label"])) for item in offered]
        record = {"family": family, "field": field, "choices": choices}
        if len(matches) > 1:
            ambiguous_targets.append(record)
        else:
            missing_inputs.append(record)

    def guidance(
        family: str,
        capability: str,
        required_fields: Sequence[str],
        *,
        choices: Sequence[Mapping[str, Any]] = (),
        required_one_of: Sequence[str] = (),
        known_fields: Mapping[str, Any] | None = None,
    ) -> None:
        """Describe canonical missing input without constructing an action."""

        if (
            capability not in available_capabilities
            or (capability_id is not None and capability != capability_id)
            or (
                capability_id is None
                and not _family_requested(text, family)
            )
        ):
            return
        record: dict[str, Any] = {
            "family": family,
            "capability": capability,
            "required_fields": list(required_fields),
            "choices": [dict(item) for item in choices[:MAX_LOCAL_CHOICES]],
        }
        if required_one_of:
            record["required_one_of"] = list(required_one_of)
        if known_fields:
            record["known_fields"] = dict(known_fields)
        missing_inputs.append(record)

    broad = not text
    look_requested = bool(text) and _family_requested(text, "look")
    blocked_by_combat = bool(combat_states) or combat_scan_truncated
    if not blocked_by_combat and not pending_activity:
        for rest in rests:
            add(rest["label"], rest["capability"], rest["parameters"])

    # Registry providers own their executable contracts and actor-safe context
    # projectors.  Surface each provider's contract-declared, zero-input read
    # entry point without maintaining another parallel capability list here.
    # These discovery actions are kept separately so a crowded local scene
    # cannot hide whole gameplay systems behind the ordinary candidate limit.
    discovery_actions: list[dict[str, Any]] = []
    registered_family_requested = False
    for provider in sorted(
        PUBLIC_ACTION_REGISTRY.providers(),
        key=lambda item: (-item.priority, item.capability_id),
    ):
        if (
            provider.capability_id not in available_capabilities
            or (
                capability_id is not None
                and provider.capability_id != capability_id
            )
        ):
            continue
        if blocked_by_combat and provider.combat_availability == "unavailable":
            continue
        actions = _registered_entry_actions(provider)
        if not actions:
            continue
        for action in actions:
            parameters = {"action": action}
            try:
                canonical = validate_action(provider.capability_id, parameters)
            except ActionContractError:
                continue
            proposal = {
                "label": provider.discovery.description[:200],
                "capability": provider.capability_id,
                "parameters": canonical,
            }
            discovery_actions.append(proposal)
            requested = bool(words) and not moving and _provider_requested(text, provider, actions)
            registered_family_requested = registered_family_requested or requested
            if requested and not rests and len(candidates) < limit:
                key = json.dumps(
                    [provider.capability_id, canonical],
                    sort_keys=True,
                    separators=(",", ":"),
                )
                if key not in seen:
                    seen.add(key)
                    candidates.append(dict(proposal))

    def response(recommendation=None):
        return {
            "version": ACTION_PROPOSAL_VERSION,
            "actor": {"kind": "character", "id": actor_id, "location": location_id},
            "world_time": str(campaign["world_time"]),
            "revision": int(campaign["revision"]),
            "candidates": candidates,
            "discovery_actions": discovery_actions,
            "missing_inputs": missing_inputs,
            "ambiguous_targets": ambiguous_targets,
            "recommendation": recommendation,
            "limits": {
                "candidate_limit": limit,
                "discovery_action_count": len(discovery_actions),
                "local_choice_limit": MAX_LOCAL_CHOICES,
                "npc_choices_truncated": npc_truncated,
                "equipment_choices_truncated": bool(equipment.get("truncated")),
                "combat_scan_truncated": combat_scan_truncated,
                "activity_choices_truncated": bool(
                    isinstance(actor_rules.get("activities"), list)
                    and len(actor_rules["activities"]) > 32
                ),
            },
        }

    # Keep the read-only catalog, but do not issue even a fallback action
    # (such as continuing combat) for a rejected request.
    if rejected:
        return response({"mode": "read", "reason": "Please state the action you want to take."})

    def add_moves():
        if moving:
            if len(exits) != 1:
                unresolved("move", "destination", exits)
                return
            offers = travel_options(engine, campaign_id, actor_id, location_id, scene["exits"], [])
            pace = words[0] if words[0] in {"walk", "run", "cautious"} else None
            free_walk = any(
                o["parameters"]["pace"] == "walk" and not o["parameters"].get("accepted_toll_gp")
                for o in offers
            )
            # Never substitute another pace or drop a toll. If travel is
            # closed, this returns without suggesting an unquoted move.
            if pace or not free_walk:
                for offer in offers:
                    if not pace or offer["parameters"]["pace"] == pace:
                        add(offer["label"], offer["capability"], offer["parameters"])
                return
        # Preserve the original broad menu and generic free-walk contract.
        for item in exits:
            add(
                f"Travel to {item['label']}",
                "actor.move",
                {"destination": item["id"], "reason": "player travel"},
            )

    if (broad or moving) and not blocked_by_combat and "actor.move" in available_capabilities and (
        capability_id is None or capability_id == "actor.move"
    ):
        add_moves()

    # Words in place names (e.g. Weather Market) are not additional commands.
    if moving and capability_id != "space.route":
        return response()

    # Search the same visible, executable offers that the desktop publishes.
    # Keep other families (e.g. place an order, open a business) reachable
    # when no concrete local interaction matches.
    if (words and words[0] in {"open", "close", "shut", "inspect", "examine", "push", "pull",
                               "carry", "place", "activate", "give", "gift", "hand", "sneak",
                               "slip", "pickpocket", "report", "investigate", "claim", "surrender", "rent"}
            and not blocked_by_combat and "player.interact" in available_capabilities
            and capability_id in (None, "player.interact")):
        from .choice_discovery import rank_choices
        from .interaction_offers import interaction_offers
        from .player_interactions import PlayerInteractionKernel
        kernel = PlayerInteractionKernel(engine)
        with engine._db() as db:
            local = kernel._options_db(db, campaign_id, actor, expanded=True)
        matches = rank_choices(text, interaction_offers(local), limit=MAX_LOCAL_CHOICES)
        if matches:
            for offer in matches:
                add(offer["label"], offer["capability"], offer["parameters"])
            if len(matches) > 1:
                return response({"mode": "clarify", "reason": "Several offers match. Ask which one to use."})
            return response()

    if broad or _family_requested(text, "route") or capability_id == "space.route":
        matches = _matched_choices(text, exits) if text else exits
        for item in matches:
            add(
                f"Preview travel to {item['label']}", "space.route",
                {"mode": "travel", "destination": item["id"]},
            )

    if (broad or wants_dialogue) and not blocked_by_combat:
        selected = matching_rows(npcs, dialogue_matches) if text else npcs
        if text and len(selected) != 1:
            unresolved("dialogue", "npc_id", npcs, selected)
        else:
            topic = _topic(dialogue_text)
            for item in selected:
                add(
                    f"Talk with {item['label']}",
                    "npc.dialogue.context",
                    {"npc_id": item["id"], "topic": topic},
                )

    if (broad or _family_requested(text, "affordance")) and not blocked_by_combat:
        matches = _matched_choices(text, affordances) if text else affordances
        if text and len(matches) != 1:
            unresolved("affordance", "affordance_id", affordances)
        else:
            for item in matches:
                if (
                    item.get("capability") == "agency.affordance.execute"
                    and isinstance(item.get("parameters"), Mapping)
                ):
                    add(
                        f"Investigate {item['label']}",
                        "agency.affordance.execute",
                        item["parameters"],
                    )

    if (broad or wants_market) and not blocked_by_combat:
        selected = matching_rows(markets, market_matches) if text else markets
        if text and len(selected) != 1:
            unresolved("market", "market_id", markets, selected)
        else:
            for item in selected:
                add(
                    f"Browse {item['label']}",
                    "economy.interact",
                    {"action": "browse", "market_id": item["id"]},
                )

    if broad or _family_requested(text, "equipment"):
        equipment_action = _normalized(text)
        if broad or any(word in equipment_action.split() for word in ("equipment", "inventory", "gear")):
            add("Review your equipment", "equipment.interact", {"action": "snapshot"})
        if not blocked_by_combat and wants_equip:
            selected = matching_rows(equip_options, equip_matches)
            if len(selected) != 1:
                unresolved("equipment", "item_id", equip_options, selected)
            else:
                item = selected[0]
                add(
                    f"Equip {item['label']}",
                    "equipment.interact",
                    {"action": "equip", "item_id": item["id"], **({"unit_id": item["unit_id"]} if item.get("unit_id") else {})},
                )
        if not blocked_by_combat and wants_unequip:
            selected = matching_rows(equipped_units, unequip_matches)
            if len(selected) != 1:
                unresolved("equipment", "unit_id", equipped_units, selected)
            else:
                item = selected[0]
                add(
                    f"Unequip {item['label']}",
                    "equipment.interact",
                    {"action": "unequip", "unit_id": item["id"]},
                )
        if broad and not blocked_by_combat:
            for item in equip_options:
                add(
                    f"Equip {item['label']}",
                    "equipment.interact",
                    {"action": "equip", "item_id": item["id"], **({"unit_id": item["unit_id"]} if item.get("unit_id") else {})},
                )
            for item in equipped_units:
                add(
                    f"Unequip {item['label']}",
                    "equipment.interact",
                    {"action": "unequip", "unit_id": item["id"]},
                )

    if (broad or _family_requested(text, "population")) and not blocked_by_combat:
        add(
            "Review the local community",
            "population.inspect",
            {"location_id": location_id, "limit": 50},
        )

    # These legacy capabilities predate registered discovery descriptors. Keep
    # their entry calls here, but still pass every candidate through the same
    # canonical contract and actor-scoped reference resolver used by execute.
    if (
        (
            broad
            or look_requested
            or _family_requested(text, "player_interaction")
        )
        and not blocked_by_combat
    ):
        add(
            "Review local interaction options",
            "player.interact",
            {"action": "options"},
        )

    if (
        (broad or _family_requested(text, "environment"))
        and not blocked_by_combat
    ):
        add(
            "Inspect the current environment",
            "environment.interact",
            {
                "action": "inspect",
                "target": {"type": "location", "id": location_id},
            },
        )

    if broad or _family_requested(text, "rules"):
        add(
            "Review your active rules",
            "rules.generic",
            {"operation": "get_actor_rules", "payload": {}},
        )
        add(
            "Review your active effects",
            "rules.generic",
            {"operation": "list_effects", "payload": {"active_only": True}},
        )

        raw_activities = actor_rules.get("activities", [])
        activities = (
            [item for item in raw_activities[:32] if isinstance(item, Mapping)]
            if isinstance(raw_activities, list)
            else []
        )
        for activity in activities:
            activity_id = activity.get("id")
            targeting = activity.get("targeting")
            if (
                not isinstance(activity_id, str)
                or not activity_id
                or not isinstance(targeting, Mapping)
            ):
                continue
            mode = str(targeting.get("mode") or "single")
            label = str(activity.get("name") or activity_id)
            states: Sequence[Mapping[str, Any] | None] = (
                combat_states if combat_states else [None]
            )
            if mode == "self":
                for state in states:
                    payload: dict[str, Any] = {
                        "activity_id": activity_id,
                        "targets": [],
                    }
                    if state is not None:
                        payload["combat_id"] = state["combat_id"]
                    add(
                        f"Use {label}",
                        "rules.generic",
                        {"operation": "resolve_activity", "payload": payload},
                    )
            elif mode == "single":
                for state in states:
                    allowed_npc_ids = None
                    if state is not None:
                        members = state.get("participants", [])
                        frozen_sides = any(item.get("public_side") for item in members)
                        target_side = None
                        if frozen_sides:
                            # Side-specific suggestions use only unambiguous
                            # server-authored mechanics. Mixed/effect activities
                            # remain discoverable without guessing their target.
                            if activity.get("damage") and not activity.get("healing") and not activity.get("effects") and activity.get("activity_type") in {"attack", "damage", "save"}:
                                target_side = "opposition"
                            elif activity.get("healing") and not activity.get("damage") and not activity.get("effects") and activity.get("activity_type") == "heal":
                                target_side = "player"
                        allowed_npc_ids = {
                            str(item["id"])
                            for item in members
                            if isinstance(item, Mapping)
                            and item.get("kind") == "npc"
                            and isinstance(item.get("id"), str)
                            and (not frozen_sides or (target_side is not None and item.get("public_side") == target_side))
                        }
                    for npc in npcs:
                        if (
                            allowed_npc_ids is not None
                            and npc["id"] not in allowed_npc_ids
                        ):
                            continue
                        payload = {
                            "activity_id": activity_id,
                            "targets": [{"kind": "npc", "id": npc["id"]}],
                        }
                        if state is not None:
                            payload["combat_id"] = state["combat_id"]
                        add(
                            f"Use {label} on {npc['label']}",
                            "rules.generic",
                            {"operation": "resolve_activity", "payload": payload},
                        )

    # Combat identifiers come only from the existing actor-participation
    # lookup. No ambient combat list or participant state is projected.
    for state in combat_states:
        add(
            "Continue your active combat",
            "combat.next",
            {"combat_id": state["combat_id"]},
        )

    actor_scene = next(
        (
            item
            for item in scene.get("actor_scenes", [])
            if isinstance(item, Mapping)
            and isinstance(item.get("actor"), Mapping)
            and item["actor"].get("id") == actor_id
        ),
        {},
    )
    route_maps = [
        {
            "id": str(item["map_id"]),
            "label": str(item["map_id"]),
            "bounds": dict(item["bounds"]),
        }
        for item in actor_scene.get("route_maps", [])[:MAX_LOCAL_CHOICES]
        if isinstance(item, Mapping)
        and isinstance(item.get("map_id"), str)
        and isinstance(item.get("bounds"), Mapping)
    ]
    guidance("route", "space.route", ("destination",), choices=exits,
             known_fields={"mode": "travel"})
    guidance("route", "space.route", ("start", "goal"), choices=route_maps,
             known_fields={"mode": "map"})
    check_choices = _schema_check_choices()
    guidance(
        "check",
        "rules.check",
        (),
        choices=check_choices,
        required_one_of=tuple(
            str(choice["id"]) for choice in check_choices
        ),
    )
    guidance("wait", "world.advance", ("minutes",))
    if not blocked_by_combat:
        guidance(
            "combat",
            "combat.start",
            ("combat_id", "participants"),
            choices=npcs,
            known_fields={
                "location": location_id,
                "controlled_participant": {
                    "kind": "character",
                    "id": actor_id,
                },
            },
        )
    guidance(
        "combat",
        "combat.end",
        ("combat_id", "disposition"),
        choices=[
            _choice(str(state["combat_id"]), "Your active combat")
            for state in combat_states
        ],
    )
    guidance(
        "visual",
        "visual.cue",
        ("trigger_type",),
        choices=_schema_discriminator_choices("visual.cue", "trigger_type"),
        known_fields={
            "location_id": location_id,
            "entity": {"kind": "character", "id": actor_id},
        },
    )

    supported_family = bool(rests) or registered_family_requested or any(
        _family_requested(text, family) for family in _FAMILY_WORDS
    ) if text else True
    recommendation: dict[str, str] | None = None
    if look_requested:
        recommendation = {
            "mode": "read",
            "reason": "Use the advertised read-only interaction options to review the current scene.",
        }
    elif text and not supported_family:
        recommendation = {
            "mode": "read",
            "reason": "No supported action family matched; look around before choosing a canonical action.",
        }

    return response(recommendation)


__all__ = ["ACTION_PROPOSAL_VERSION", "propose_actions"]
