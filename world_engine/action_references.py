"""Read-only, actor-scoped references for public player actions.

This module deliberately proves only that a canonical public action can refer
to an actor-visible record.  It does not reserve stock, money, time, or any
other mutable feasibility input; the owning provider rechecks those under its
write transaction at commit time.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .action_errors import ActionContractError
from .agency import AgencyKernel
from .economy import EconomyKernel
from .mechanisms import MechanismKernel
from .public_institutions import PublicInstitutionKernel
from .public_visibility import PERSON_STATS_SQL, is_publicly_visible, public_location, public_visibility_sql
from .world_systems import WorldSystemsKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


_NOT_AVAILABLE = "ACTION_REFERENCE_NOT_AVAILABLE"


@dataclass(frozen=True)
class ActionReferenceResolution:
    """Canonical parameters plus intentionally non-sensitive resolution facts."""

    parameters: dict[str, Any]
    audit: dict[str, Any]


def _not_available() -> ActionContractError:
    """One public outcome for absent, hidden, foreign, and remote references."""

    return ActionContractError(_NOT_AVAILABLE, stage="availability")


def _actor_location(engine: WorldEngine, campaign_id: str, actor_id: str) -> str:
    actor = engine.get_character(campaign_id, actor_id)
    location = actor.get("location")
    if not isinstance(location, str) or not location:
        raise _not_available()
    return location


def _resolve_route(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    # Only map identity/visibility belongs here.  Dijkstra expansion and a
    # route result remain the read provider's own work at execution time.
    kernel = WorldSystemsKernel(engine)
    with engine._db() as db:
        kernel.validate_public_route_endpoints_db(
            db, campaign_id, actor_id, parameters["start"], parameters["goal"]
        )
    return ActionReferenceResolution(parameters, {})


def _resolve_location(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    destination = parameters.get("destination")
    if not isinstance(destination, str) or not destination:
        raise _not_available()
    # A location record is not itself player knowledge.  Use the same
    # per-character discovery relation which scopes public spatial maps; do
    # not look up the requested location before this gate, since that would
    # make an undiscovered location distinguishable from a missing one.
    current = _actor_location(engine, campaign_id, actor_id)
    with engine._db() as db:
        row = db.execute(
            "SELECT state_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, destination),
        ).fetchone()
        if row is None or (
            destination != current and (
                not public_location(engine._loads(row["state_json"]))
                or not engine._actor_can_enter_location_db(db, campaign_id, "character", actor_id, destination)
            )
        ):
            raise _not_available()
        known = {current}
        known.update(
            str(row["location_id"])
            for row in db.execute(
                """SELECT location_id FROM spatial_discoveries
                   WHERE campaign_id=? AND viewer_id=?""",
                (campaign_id, actor_id),
            )
        )
        # A directly selectable exit is public knowledge at the actor's
        # current scene even before visiting its destination.  Reuse the
        # exact player-scene projection rather than treating every graph node
        # or arbitrary link as visible.
        agency_state = [
            AgencyKernel(engine).public_snapshot_db(
                db, campaign_id, "character", actor_id
            )
        ]
        scene = engine._player_scene_projection_db(
            db, campaign_id, current, agency_state,
            exit_matches=lambda identifier, name: identifier == destination,
        )
        visible_exits = {
            str(exit_["destination_id"])
            for exit_ in scene.get("exits", [])
            if isinstance(exit_, Mapping) and isinstance(exit_.get("destination_id"), str)
        }
    if destination not in known and destination not in visible_exits:
        raise _not_available()
    return ActionReferenceResolution(parameters, {})


def _resolve_npc(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    npc_id = parameters.get("npc_id")
    if not isinstance(npc_id, str) or not npc_id:
        raise _not_available()
    current = _actor_location(engine, campaign_id, actor_id)
    with engine._db() as db:
        row = db.execute(
            f"""SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?
               AND {public_visibility_sql("stats_json")} AND {PERSON_STATS_SQL}""",
            (campaign_id, npc_id),
        ).fetchone()
    if (
        row is None
        or str(row["location"] or "") != current
        or str(row["status"] or "alive") != "alive"
        or int(row["hp"]) <= 0
    ):
        raise _not_available()
    return ActionReferenceResolution(parameters, {})


def _resolve_economy(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    action = parameters["action"]
    from .personal_finance import FINANCE_ACTIONS, check_finance_db
    if action in FINANCE_ACTIONS:
        with engine._db() as db:
            check_finance_db(engine, db, campaign_id, actor_id, action, parameters.get("obligation_id"))
        return ActionReferenceResolution(parameters, {})
    market_id = parameters["market_id"]
    economy = EconomyKernel(engine)
    with engine._db() as db:
        economy._validate_owner_db(db, campaign_id, "character", actor_id)
        market = economy._market_db(db, campaign_id, market_id)
        if market["visibility"] != "public" or not is_publicly_visible(engine._loads(market["state_json"])):
            raise _not_available()
        if economy._owner_location_db(db, campaign_id, "character", actor_id) != str(
            market["location_id"]
        ):
            raise _not_available()
        if action in {"quote", "buy", "sell", "barter"}:
            economy.require_public_market_listing_db(db, campaign_id, market_id, parameters["item_id"])
        if action in {"buy", "sell", "barter"}:
            economy.require_visible_trade_stack_db(db, campaign_id, "character", actor_id, parameters["item_id"])
        if action == "barter":
            economy.require_public_market_listing_db(db, campaign_id, market_id, parameters["offer_item_id"])
            economy.require_visible_trade_stack_db(db, campaign_id, "character", actor_id, parameters["offer_item_id"])
    return ActionReferenceResolution(parameters, {})


def _resolve_institution(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    action = parameters["action"]
    public = PublicInstitutionKernel(engine)
    with engine._db() as db:
        public.validate_references_db(db, campaign_id, actor_id, action, parameters)
        if action in {"accept_mission", "refuse_mission", "negotiate_mission"}:
            try:
                public.missions.validate_offer_reference_db(
                    db, campaign_id, parameters["mission_id"], actor_id, term_id=parameters.get("term_id"),
                )
            except (KeyError, TypeError, ValueError):
                raise _not_available() from None
        elif action in {"mission_status", "cancel_mission", "abandon_mission"}:
            try:
                public.missions.project_mission_db(
                    db, campaign_id, parameters["mission_id"], character_id=actor_id
                )
            except (KeyError, TypeError, ValueError):
                raise _not_available() from None
        elif action in {"cancel_teaching", "get_teaching"}:
            public._owned_enrollment(
                db, campaign_id, actor_id, parameters["enrollment_id"]
            )
    return ActionReferenceResolution(parameters, {})


def _resolve_affordance(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    agency = AgencyKernel(engine)
    with engine._db() as db:
        actor = agency._actor_db(db, campaign_id, "character", actor_id)
        if not agency._actor_alive(actor):
            raise _not_available()
        row = db.execute(
            """SELECT * FROM agency_affordances
               WHERE campaign_id=? AND id=? AND enabled=1 AND provider='stored'""",
            (campaign_id, parameters["affordance_id"]),
        ).fetchone()
        if row is None:
            raise _not_available()
        candidate = agency._normalize_provider_candidate(
            "stored", agency._decode_affordance(row)
        )
        target_location = candidate.get("location_id") or agency._source_location_db(
            db,
            campaign_id,
            str(candidate.get("source_kind") or "global"),
            candidate.get("source_id"),
        )
        operator = MechanismKernel(engine)._get_operator_db(
            db, campaign_id, str(candidate.get("operator_id") or "")
        )
        if (
            candidate.get("visibility") != "public"
            or target_location is None
            or str(target_location) != str(actor["location"])
            or not bool(operator.get("enabled"))
            or not agency._public_affordance_profile_ok(candidate, operator)
        ):
            raise _not_available()
    return ActionReferenceResolution(parameters, {})


def _resolve_environment(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    from .environment import EnvironmentKernel

    with engine._db() as db:
        EnvironmentKernel(engine).validate_public_references_db(
            db, campaign_id, actor_id, parameters["action"], parameters["target"],
            parameters.get("source"), parameters.get("method"),
        )
    return ActionReferenceResolution(parameters, {})


def validate_environment_target_db(engine, db, campaign_id, actor_id, current, target):
    """Resolve the underlying target on the caller's read or write connection."""
    kind = target["type"]

    def visible(state):
        return is_publicly_visible(state) and state.get("private") is not True and state.get("active") is not False

    if kind == "location":
        if target["id"] != current:
            raise _not_available()
        if not db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, current),
        ).fetchone():
            raise _not_available()
    elif kind == "tile":
        kernel = WorldSystemsKernel(engine)
        maps = {
            row["id"]: row
            for row in db.execute(
                "SELECT * FROM spatial_maps WHERE campaign_id=?", (campaign_id,)
            )
        }
        visible_maps = kernel._viewer_route_maps_db(
            db, campaign_id, maps, "character", actor_id
        )
        map_row = visible_maps.get(target["map_id"])
        if (map_row is None or map_row["scope_type"] != "location" or map_row["scope_id"] != current
                or not visible(engine._loads(map_row["metadata_json"]))):
            raise _not_available()
        row = db.execute(
            """SELECT state_json FROM spatial_tiles
               WHERE campaign_id=? AND map_id=? AND x=? AND y=? AND z=?""",
            (campaign_id, target["map_id"], target["x"], target["y"], target["z"]),
        ).fetchone()
        if row is None or not visible(engine._loads(row["state_json"])):
            raise _not_available()
    elif kind == "scene_feature":
        row = db.execute(
            """SELECT sf.state_json AS feature_state, s.state_json AS scene_state FROM scene_features sf
               JOIN scenes s ON s.campaign_id=sf.campaign_id AND s.id=sf.scene_id
               WHERE sf.campaign_id=? AND sf.scene_id=? AND sf.id=?
                 AND s.location_id=? AND s.status='active'""",
            (campaign_id, target["scene_id"], target["id"], current),
        ).fetchone()
        if row is None or not visible(engine._loads(row["scene_state"])):
            raise _not_available()
        state = engine._loads(row["feature_state"])
        if not visible(state) or ("player_object" in state and not visible(state["player_object"])):
            raise _not_available()
    elif kind == "actor":
        _local_actor_db(
            engine,
            db,
            campaign_id,
            {"kind": target["actor_kind"], "id": target["actor_id"]},
            current,
        )
    else:
        raise _not_available()


def _resolve_population(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    current = _actor_location(engine, campaign_id, actor_id)
    requested = parameters.get("location_id")
    if requested is not None and requested != current:
        raise _not_available()
    with engine._db() as db:
        if db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, current)
        ).fetchone() is None:
            raise _not_available()
    effective = dict(parameters)
    effective["location_id"] = current
    return ActionReferenceResolution(effective, {})


def _resolve_wait(engine, campaign_id, actor_id, parameters):
    activity_id = parameters.get("activity_id")
    if activity_id is not None:
        with engine._db() as db:
            if db.execute(
                """SELECT 1 FROM player_activities WHERE campaign_id=? AND id=?
                   AND actor_kind='character' AND actor_id=? AND activity_type='wait'""",
                (campaign_id, activity_id, actor_id),
            ).fetchone() is None:
                raise _not_available()
    # The activity provider owns resumability and may need to replay a wait
    # after its state has advanced beyond the original request.
    return ActionReferenceResolution(parameters, {})


def _actor_ref_key(reference: Mapping[str, Any]) -> tuple[str, str]:
    kind = reference.get("kind")
    actor_id = reference.get("id")
    if kind not in {"character", "npc"} or not isinstance(actor_id, str) or not actor_id:
        raise _not_available()
    return str(kind), actor_id


def _local_actor_db(
    engine: WorldEngine,
    db: Any,
    campaign_id: str,
    reference: Mapping[str, Any],
    location_id: str,
) -> tuple[str, str]:
    kind, actor_id = _actor_ref_key(reference)
    try:
        actor = engine._get_actor_db(db, campaign_id, kind, actor_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise _not_available() from exc
    if kind == "npc" and not is_publicly_visible(actor.get("stats")):
        raise _not_available()
    if str(actor.get("location") or "") != location_id:
        raise _not_available()
    return kind, actor_id


def _actor_combat_db(
    engine: WorldEngine,
    db: Any,
    campaign_id: str,
    combat_id: Any,
    actor_id: str,
    location_id: str,
) -> set[tuple[str, str]]:
    if not isinstance(combat_id, str) or not combat_id:
        raise _not_available()
    row = db.execute(
        "SELECT status,location,participants_json FROM combats WHERE campaign_id=? AND id=?",
        (campaign_id, combat_id),
    ).fetchone()
    if row is None or str(row["status"]) != "active" or str(row["location"]) != location_id:
        raise _not_available()
    participants = {
        _actor_ref_key(item)
        for item in engine._loads(row["participants_json"])
        if isinstance(item, Mapping)
    }
    if ("character", actor_id) not in participants:
        raise _not_available()
    return participants


def _active_actor_combat_ids_db(
    engine: WorldEngine, db: Any, campaign_id: str, actor_id: str, *, kind: str = "character"
) -> set[str]:
    active: set[str] = set()
    for row in db.execute(
        "SELECT id,participants_json FROM combats WHERE campaign_id=? AND status='active'",
        (campaign_id,),
    ):
        participants = {
            _actor_ref_key(item)
            for item in engine._loads(row["participants_json"])
            if isinstance(item, Mapping)
        }
        if (kind, actor_id) in participants:
            active.add(str(row["id"]))
    return active


def interaction_block_db(engine, db, campaign_id, actor_id, capability):
    """Repeat public admission under the local interaction or Agency write lock."""
    from .justice import JusticeKernel
    from .public_turn_contract import available_public_capabilities_db

    slot = db.execute(
        "SELECT status,active_character_id FROM save_slots WHERE campaign_id=?", (campaign_id,)
    ).fetchone()
    if slot is not None and (slot["status"] != "active" or slot["active_character_id"] != actor_id):
        return "controlled character is not bound to the active save"
    if capability not in available_public_capabilities_db(db, campaign_id):
        return "interaction is not available"
    if _active_actor_combat_ids_db(engine, db, campaign_id, actor_id):
        return "interaction is not available during active combat"
    custody = JusticeKernel(engine).custody_authorization_db(
        db, campaign_id, actor_kind="character", actor_id=actor_id, capability=capability,
    )
    if not custody["allowed"]:
        return "interaction is not available"
    return None


def _resolve_rules(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    operation = parameters.get("operation")
    payload = parameters.get("payload")
    if not isinstance(payload, Mapping):
        raise _not_available()
    current = _actor_location(engine, campaign_id, actor_id)
    with engine._db() as db:
        if operation == "resolve_activity":
            activity_id = payload.get("activity_id")
            if not isinstance(activity_id, str) or not activity_id:
                raise _not_available()
            # Availability is the conjunction of enabled activity, bound rule
            # object, and a grant to this player principal. One joined lookup
            # keeps missing, disabled, unbound, foreign, and unowned activities
            # indistinguishable at the public boundary.
            owned = db.execute(
                """SELECT 1 FROM rule_activities a
                   JOIN rule_actor_objects ao
                     ON ao.campaign_id=a.campaign_id AND ao.object_id=a.object_id
                   WHERE a.campaign_id=? AND a.id=? AND a.enabled=1
                     AND ao.actor_kind='character' AND ao.actor_id=?""",
                (campaign_id, activity_id, actor_id),
            ).fetchone()
            if owned is None:
                raise _not_available()

            combat_participants: set[tuple[str, str]] | None = None
            combat_id = payload.get("combat_id")
            active_combats = _active_actor_combat_ids_db(
                engine, db, campaign_id, actor_id
            )
            if combat_id is None and active_combats:
                raise _not_available()
            if combat_id is not None:
                combat_participants = _actor_combat_db(
                    engine, db, campaign_id, combat_id, actor_id, current
                )
            center = payload.get("center")
            if (
                isinstance(center, Mapping)
                and "location_id" in center
                and center.get("location_id") != current
            ):
                raise _not_available()
            for target in payload.get("targets", []):
                if not isinstance(target, Mapping):
                    raise _not_available()
                key = _local_actor_db(engine, db, campaign_id, target, current)
                if combat_participants is not None and key not in combat_participants:
                    raise _not_available()
        elif operation == "move":
            _actor_combat_db(
                engine, db, campaign_id, payload.get("combat_id"), actor_id, current
            )
    return ActionReferenceResolution(parameters, {})


def _resolve_combat_start(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    current = _actor_location(engine, campaign_id, actor_id)
    if parameters.get("location") != current:
        raise _not_available()
    with engine._db() as db:
        if db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, current),
        ).fetchone() is None:
            raise _not_available()
        participants = parameters.get("participants")
        if not isinstance(participants, list):
            raise _not_available()
        resolved = {
            _local_actor_db(engine, db, campaign_id, item, current)
            for item in participants
            if isinstance(item, Mapping)
        }
        if len(resolved) != len(participants) or ("character", actor_id) not in resolved:
            raise _not_available()

        # A reused combat id is a reference too. Never let an actor discover
        # or overwrite another combat merely by guessing its identifier.
        existing = db.execute(
            "SELECT location,participants_json FROM combats WHERE campaign_id=? AND id=?",
            (campaign_id, parameters.get("combat_id")),
        ).fetchone()
        if existing is not None:
            existing_participants = {
                _actor_ref_key(item)
                for item in engine._loads(existing["participants_json"])
                if isinstance(item, Mapping)
            }
            if (
                str(existing["location"]) != current
                or ("character", actor_id) not in existing_participants
            ):
                raise _not_available()
    return ActionReferenceResolution(parameters, {})


def _resolve_combat_lifecycle(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    current = _actor_location(engine, campaign_id, actor_id)
    with engine._db() as db:
        _actor_combat_db(
            engine, db, campaign_id, parameters.get("combat_id"), actor_id, current
        )
    return ActionReferenceResolution(parameters, {})


def _resolve_visual(
    engine: WorldEngine, campaign_id: str, actor_id: str, parameters: dict[str, Any]
) -> ActionReferenceResolution:
    current = _actor_location(engine, campaign_id, actor_id)
    effective = dict(parameters)
    requested_location = effective.get("location_id")
    if requested_location is not None and requested_location != current:
        raise _not_available()

    with engine._db() as db:
        if db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, current),
        ).fetchone() is None:
            raise _not_available()
        trigger = effective.get("trigger_type")
        if trigger in {"character_reference", "npc_reference"}:
            expected_kind = "character" if trigger == "character_reference" else "npc"
            _local_actor_db(
                engine,
                db,
                campaign_id,
                {"kind": expected_kind, "id": effective.get("entity_id")},
                current,
            )
        elif trigger == "battle_start":
            _actor_combat_db(
                engine, db, campaign_id, effective.get("combat_id"), actor_id, current
            )
        elif trigger not in {"scene_start", "new_location", "event_choice"}:
            raise _not_available()

    # The renderer reads scene continuity and cached artwork by key. A public
    # label must never select a saved scene belonging to a different subject.
    # Decision text is descriptive only and grants no access to an action.
    identity = [
        actor_id, current, trigger, effective.get("entity_id"), effective.get("combat_id"),
        effective.get("decision_phase"), effective.get("choice_options"), effective.get("summary"),
    ]
    effective["scene_key"] = "public:" + hashlib.sha256(
        engine._dumps(identity).encode()
    ).hexdigest()[:32]
    effective["public_only"] = True

    # Optional visual locations are always projected from the controlled
    # character's authoritative scene. Trusted direct engine rendering does
    # not call this public resolver and remains unrestricted.
    effective["location_id"] = current
    return ActionReferenceResolution(effective, {})


def _resolve_equipment(engine, campaign_id, actor_id, parameters):
    current = _actor_location(engine, campaign_id, actor_id)
    action = parameters.get("action")
    with engine._db() as db:
        if action in {"cancel_maintenance", "resume_maintenance"}:
            job = db.execute(
                "SELECT location_id,service_id FROM equipment_maintenance_jobs "
                "WHERE campaign_id=? AND job_id=? AND actor_kind='character' AND actor_id=?",
                (campaign_id, parameters["job_id"], actor_id),
            ).fetchone()
            if job is None or (action == "resume_maintenance" and str(job["location_id"]) != current):
                raise _not_available()
            return ActionReferenceResolution(parameters, {})
        item_id = parameters.get("item_id")
        unit_id = parameters.get("unit_id")
        if unit_id is not None:
            unit = db.execute(
                "SELECT item_id FROM equipment_units WHERE campaign_id=? AND unit_id=? "
                "AND owner_kind='character' AND owner_id=?",
                (campaign_id, unit_id, actor_id),
            ).fetchone()
            if unit is None or (item_id is not None and unit["item_id"] != item_id):
                raise _not_available()
            item_id = str(unit["item_id"])
        if action != "snapshot":
            from .equipment import PUBLIC_EQUIPMENT_SQL

            profile = db.execute(
                "SELECT p.use_actions_json,p.maintenance_actions_json FROM equipment_item_profiles p "
                "JOIN inventories i ON i.campaign_id=p.campaign_id AND i.item_id=p.item_id "
                "JOIN item_defs d ON d.campaign_id=p.campaign_id AND d.id=p.item_id "
                "WHERE p.campaign_id=? AND p.item_id=? AND p.enabled=1 "
                f"AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0 AND {PUBLIC_EQUIPMENT_SQL}",
                (campaign_id, item_id, actor_id),
            ).fetchone()
            if profile is None:
                raise _not_available()
            if action == "use" and parameters.get("use_action") not in engine._loads(profile["use_actions_json"]):
                raise _not_available()
            if action in {"repair", "recharge"}:
                recipe = engine._loads(profile["maintenance_actions_json"]).get(action)
                service = db.execute(
                    "SELECT kind,state_json FROM town_services WHERE campaign_id=? AND id=? AND location_id=?",
                    (campaign_id, parameters["service_id"], current),
                ).fetchone()
                if not isinstance(recipe, Mapping) or service is None or service["kind"] != recipe.get("service_kind"):
                    raise _not_available()
                state = engine._loads(service["state_json"])
                if (
                    not is_publicly_visible(state)
                    or state.get("private") is True
                ):
                    raise _not_available()
        if action == "use":
            combat_id = parameters.get("combat_id")
            active = _active_actor_combat_ids_db(engine, db, campaign_id, actor_id)
            if active and combat_id is None:
                raise _not_available()
            participants = (_actor_combat_db(engine, db, campaign_id, combat_id, actor_id, current)
                            if combat_id is not None else None)
            center = parameters.get("center")
            if isinstance(center, Mapping) and center.get("location_id", current) != current:
                raise _not_available()
            for target in parameters.get("targets", []):
                key = _local_actor_db(engine, db, campaign_id, target, current)
                if participants is not None and key not in participants:
                    raise _not_available()
    return ActionReferenceResolution(parameters, {})


def resolve_action_references(
    engine: WorldEngine,
    campaign_id: str,
    *,
    actor_kind: str | None,
    actor_id: str | None,
    capability_id: str,
    parameters: Mapping[str, Any],
) -> ActionReferenceResolution:
    """Resolve only public, actor-visible references from canonical parameters.

    ``parameters`` must already have passed ``validate_action``.  Absence,
    access failure, and stale references intentionally collapse to one typed
    public error.  The original provider remains the sole authority for every
    mutable feasibility decision and repeats reference checks under commit.
    """

    if actor_kind != "character" or not actor_id:
        raise _not_available()
    canonical = dict(parameters)
    try:
        from .public_action_providers import PUBLIC_ACTION_REGISTRY

        registered = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if registered is not None:
            if registered.reference_resolver is None:
                raise RuntimeError("registered capability has no reference resolver")
            resolved = registered.reference_resolver(
                engine, campaign_id, actor_kind, actor_id, canonical
            )
            if not isinstance(resolved, Mapping):
                raise RuntimeError("registered reference resolver returned invalid data")
            return ActionReferenceResolution(dict(resolved), {})
        if capability_id == "player.interact":
            from .player_interactions import PlayerInteractionKernel
            with engine._db() as db:
                PlayerInteractionKernel(engine).validate_references_db(
                    db, campaign_id, actor_id, canonical
                )
            return ActionReferenceResolution(canonical, {})
        if capability_id == "equipment.interact":
            return _resolve_equipment(engine, campaign_id, actor_id, canonical)
        if capability_id == "space.route":
            if canonical.get("mode") == "travel":
                return _resolve_location(engine, campaign_id, actor_id, canonical)
            return _resolve_route(engine, campaign_id, actor_id, canonical)
        if capability_id == "actor.move":
            return _resolve_location(engine, campaign_id, actor_id, canonical)
        if capability_id == "npc.dialogue.context":
            return _resolve_npc(engine, campaign_id, actor_id, canonical)
        if capability_id == "economy.interact":
            return _resolve_economy(engine, campaign_id, actor_id, canonical)
        if capability_id == "agency.affordance.execute":
            return _resolve_affordance(engine, campaign_id, actor_id, canonical)
        if capability_id == "environment.interact":
            return _resolve_environment(engine, campaign_id, actor_id, canonical)
        if capability_id == "population.inspect":
            return _resolve_population(engine, campaign_id, actor_id, canonical)
        if capability_id == "world.advance":
            return _resolve_wait(engine, campaign_id, actor_id, canonical)
        if capability_id == "rules.generic":
            return _resolve_rules(engine, campaign_id, actor_id, canonical)
        if capability_id == "combat.start":
            return _resolve_combat_start(engine, campaign_id, actor_id, canonical)
        if capability_id in {"combat.next", "combat.end"}:
            return _resolve_combat_lifecycle(
                engine, campaign_id, actor_id, canonical
            )
        if capability_id == "visual.cue":
            return _resolve_visual(engine, campaign_id, actor_id, canonical)
    except ActionContractError:
        raise
    except (KeyError, PermissionError, TypeError, ValueError):
        raise _not_available() from None
    return ActionReferenceResolution(canonical, {})
