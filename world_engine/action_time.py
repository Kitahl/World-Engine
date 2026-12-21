"""Server-authored elapsed-time policy for confined player turns.

The policy only plans time.  TurnRouter owns authorization, ordering,
execution, persistence, and the final applied/skipped ledger.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

ACTION_TIME_POLICY_VERSION = "WE-ACTION-TIME-1.1"
STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES = 24 * 60
# Aggregate server-authored elapsed time may be larger than the public explicit
# wait. This supports canonical multi-day travel without a model-forgeable flag.
MAX_PLAYER_TIME_ADVANCE_MINUTES = 30 * 24 * 60
ROUTE_ESTIMATE_MIN_FACTOR = 0.5
ROUTE_ESTIMATE_MAX_FACTOR = 1.5


class ActionTimeError(ValueError):
    """A stable, player-safe action-duration validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DurationRule:
    mode: str
    default_minutes: int = 0
    minimum_minutes: int = 0
    maximum_minutes: int = 0
    basis: str = "standard_baseline"

    def public(self) -> dict[str, Any]:
        result: dict[str, Any] = {"mode": self.mode, "basis": self.basis}
        if self.mode == "bounded_estimate":
            result.update({
                "default_minutes": self.default_minutes,
                "minimum_minutes": self.minimum_minutes,
                "maximum_minutes": self.maximum_minutes,
            })
        elif self.mode == "no_time":
            result.update({"default_minutes": 0, "minimum_minutes": 0, "maximum_minutes": 0})
        elif self.mode == "explicit_wait":
            result.update({
                "default_minutes": 0,
                "default_source": "required parameters.minutes",
                "minimum_minutes": 0,
                "maximum_minutes": STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES,
            })
        elif self.mode == "canonical_route":
            result.update({
                "default_minutes": 0,
                "default_source": "canonical route travel_hours",
                "default_formula": "ceil(canonical_travel_hours * 60)",
                "minimum_minutes": 0,
                "maximum_minutes": MAX_PLAYER_TIME_ADVANCE_MINUTES,
            })
        elif self.mode == "kernel_owned":
            result.update({
                "default_minutes": 0,
                "default_source": "rules operation",
                "minimum_minutes": 0,
                "maximum_minutes": 480,
            })
        elif self.mode == "authored_exact":
            result.update({
                "default_minutes": 0,
                "default_source": "stored reviewed affordance operator cost_hours",
                "default_formula": "ceil(cost_hours * 60)",
                "minimum_minutes": 0,
                "maximum_minutes": MAX_PLAYER_TIME_ADVANCE_MINUTES,
            })
        elif self.mode == "registered_exact":
            result.update({
                "default_minutes": 0,
                "default_source": "registered provider authoritative quote",
                "minimum_minutes": 0,
                "maximum_minutes": MAX_PLAYER_TIME_ADVANCE_MINUTES,
            })
        return result


NO_TIME = DurationRule("no_time", basis="read_only_or_separate_clock")
ROUTE_TIME = DurationRule("canonical_route", basis="location_links.travel_hours")
EXPLICIT_TIME = DurationRule("explicit_wait", basis="parameters.minutes")
KERNEL_TIME = DurationRule("kernel_owned", basis="canonical_rules_kernel")
AUTHORED_AFFORDANCE_TIME = DurationRule(
    "authored_exact", basis="reviewed_affordance_operator.cost_hours"
)
REGISTERED_EXACT_TIME = DurationRule(
    "registered_exact", basis="registered_provider.quote"
)

CHECK_TIME = DurationRule("bounded_estimate", 5, 1, 60)
DIALOGUE_TIME = DurationRule("bounded_estimate", 5, 1, 30)
ENVIRONMENT_TIME = DurationRule("bounded_estimate", 10, 1, 60)
MARKET_TRANSACTION_TIME = DurationRule("bounded_estimate", 10, 2, 120)
ACTIVITY_TIME = DurationRule("bounded_estimate", 1, 1, 60)


def public_action_time_policy() -> dict[str, Any]:
    no_time = NO_TIME.public()
    dialogue = DIALOGUE_TIME.public()
    environment_change = ENVIRONMENT_TIME.public()
    market_transaction = MARKET_TRANSACTION_TIME.public()
    by_intent = {
        "advance_time": EXPLICIT_TIME.public(),
        "affordance": AUTHORED_AFFORDANCE_TIME.public(),
        "buy": market_transaction,
        "census": no_time,
        "check": CHECK_TIME.public(),
        "community": no_time,
        "demography": no_time,
        "dialogue": dialogue,
        "douse": environment_change,
        "economy": {
            **no_time,
            "variants": {"buy": market_transaction, "sell": market_transaction, "barter": market_transaction},
        },
        "equipment": {
            **no_time,
            "variants": {
                "equip": ACTIVITY_TIME.public(), "unequip": ACTIVITY_TIME.public(), "use": ACTIVITY_TIME.public(),
                "repair": {**no_time, "basis": "service_job; progresses_on_world_clock"},
                "recharge": {**no_time, "basis": "service_job; progresses_on_world_clock"},
                "cancel_maintenance": no_time, "resume_maintenance": no_time,
            },
        },
        "environment": {
            **no_time,
            "variants": {
                "ignite": environment_change,
                "extinguish": environment_change,
                "douse": environment_change,
            },
        },
        "extinguish": environment_change,
        "ignite": environment_change,
        "interact": dialogue,
        "institutions": {**no_time, "basis": "explicit_enrollment_only; lessons_progress_on_world_clock"},
        "market": no_time,
        "move": ROUTE_TIME.public(),
        "population": no_time,
        "quote": no_time,
        "route": no_time,
        "rules": {
            **no_time,
            "variants": {
                "resolve_activity": ACTIVITY_TIME.public(),
                "rest": {
                    **KERNEL_TIME.public(),
                    "default_minutes": 60,
                    "minimum_minutes": 60,
                    "maximum_minutes": 480,
                    "variants": {
                        "short": {"default_minutes": 60, "minimum_minutes": 60, "maximum_minutes": 60},
                        "long": {"default_minutes": 480, "minimum_minutes": 480, "maximum_minutes": 480},
                    },
                },
            },
        },
        "sell": market_transaction,
        "settlement": no_time,
        "shop": no_time,
        "talk": dialogue,
        "trade": no_time,
        "travel": ROUTE_TIME.public(),
    }
    # Registry-managed capabilities publish their timing contract from the
    # same immutable descriptor used by planning.  This prevents discovery
    # from describing a different owner/basis than the executable ledger.
    from .public_action_providers import PUBLIC_ACTION_REGISTRY

    registered_capabilities: dict[str, dict[str, Any]] = {}
    for provider in PUBLIC_ACTION_REGISTRY:
        rule = (
            REGISTERED_EXACT_TIME
            if provider.time_application == "router"
            else KERNEL_TIME
        )
        registered_capabilities[provider.capability_id] = {
            **rule.public(),
            "provider": provider.time_quote_name,
            "application": provider.time_application,
            "description": provider.discovery.time,
        }
    return {
        "version": ACTION_TIME_POLICY_VERSION,
        "estimate_field": "estimated_minutes",
        "estimate_field_location": "intent",
        "automatic_time_simulation": True,
        "explicit_wait_maximum_minutes": STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES,
        "aggregate_turn_maximum_minutes": MAX_PLAYER_TIME_ADVANCE_MINUTES,
        "route_estimate_factors": {
            "minimum": ROUTE_ESTIMATE_MIN_FACTOR,
            "maximum": ROUTE_ESTIMATE_MAX_FACTOR,
        },
        "baselines": by_intent,
        "registered_capabilities": registered_capabilities,
        "semantics": [
            "omit estimated_minutes to use the server baseline",
            "estimates outside the advertised action range are rejected before mutation",
            "travel defaults to the authoritative location-link route and allows a bounded estimate",
            "failed mechanical attempts consume their planned time; rejected, skipped, or raised actions do not",
            "rest and explicit waits report kernel-owned time and are never counted twice",
            "combat uses its own round clock and does not automatically advance world time",
            "read-only inspection consumes no canonical world time",
        ],
    }


def _strict_minutes(value: Any, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ActionTimeError("ACTION_TIME_ESTIMATE_INVALID", f"{field} must be an integer.")
    return value


def _bounded(estimate: Any, rule: DurationRule) -> int:
    chosen = rule.default_minutes if estimate is None else _strict_minutes(estimate, field="estimated_minutes")
    if not rule.minimum_minutes <= chosen <= rule.maximum_minutes:
        raise ActionTimeError(
            "ACTION_TIME_ESTIMATE_OUT_OF_RANGE",
            f"estimated_minutes must be {rule.minimum_minutes}..{rule.maximum_minutes} for this action.",
        )
    return chosen


def _action(parameters: Mapping[str, Any], fallback: str = "") -> str:
    return str(parameters.get("action") or fallback or "").strip().lower()


def _rule_for(capability_id: str, intent_type: str, parameters: Mapping[str, Any]) -> tuple[DurationRule, int | None]:
    if capability_id == "world.advance":
        minutes = _strict_minutes(parameters.get("minutes", 0), field="parameters.minutes")
        if not 0 <= minutes <= STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES:
            raise ActionTimeError("ACTION_TIME_WAIT_OUT_OF_RANGE", "parameters.minutes is outside the player time limit.")
        return EXPLICIT_TIME, minutes
    if capability_id == "actor.move":
        return ROUTE_TIME, None
    if capability_id == "rules.check":
        return CHECK_TIME, None
    if capability_id == "equipment.interact":
        return (ACTIVITY_TIME if parameters.get("action") in {"equip", "unequip", "use"} else NO_TIME), None
    if capability_id == "npc.dialogue.context":
        return DIALOGUE_TIME, None
    if capability_id == "economy.interact":
        action = _action(parameters, intent_type)
        return (MARKET_TRANSACTION_TIME if action in {"buy", "sell", "barter"} else NO_TIME), None
    if capability_id == "environment.interact":
        action = _action(parameters, intent_type)
        return (NO_TIME if action == "inspect" else ENVIRONMENT_TIME), None
    if capability_id == "rules.generic":
        operation = str(parameters.get("operation") or "").strip().lower()
        if operation == "resolve_activity":
            return ACTIVITY_TIME, None
        if operation == "rest":
            payload = parameters.get("payload") if isinstance(parameters.get("payload"), dict) else {}
            rest_type = str(payload.get("rest_type") or "short").strip().lower()
            return KERNEL_TIME, 480 if rest_type == "long" else 60
        return NO_TIME, 0
    return NO_TIME, 0


def active_combat_id(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> str | None:
    with engine._db() as db:
        rows = db.execute(
            "SELECT id,participants_json FROM combats WHERE campaign_id=? AND status='active' ORDER BY updated_at DESC,id",
            (campaign_id,),
        ).fetchall()
    for row in rows:
        participants = engine._loads(row["participants_json"])
        if any(
            isinstance(item, dict)
            and str(item.get("kind")) == actor_kind
            and str(item.get("id")) == actor_id
            for item in participants
        ):
            return str(row["id"])
    return None


def _route_decision(
    engine: Any,
    campaign_id: str,
    current_location: str,
    destination: str,
    estimate: Any,
    *,
    actor_kind: str | None = None,
    actor_id: str | None = None,
    pace: str | None = None,
) -> dict[str, Any]:
    if not destination:
        raise ActionTimeError("ACTION_TIME_ROUTE_REQUIRED", "Travel time requires a destination.")
    route = (
        engine.route_locations_for_actor(
            campaign_id, actor_kind, actor_id, current_location, destination
        )
        if actor_kind and actor_id
        else engine.route_locations(campaign_id, current_location, destination)
    )
    if not route.get("reachable"):
        raise ActionTimeError("ACTION_TIME_ROUTE_UNREACHABLE", "The destination has no canonical route.")
    hours = float(route.get("travel_hours", 0.0))
    if not math.isfinite(hours) or hours < 0:
        raise ActionTimeError("ACTION_TIME_ROUTE_INVALID", "The canonical route duration is invalid.")
    baseline = int(math.ceil(hours * 60))
    if actor_kind == "character" and actor_id:
        from .travel_terms import journey_db
        with engine._db() as db:
            quote = journey_db(engine, db, campaign_id, actor_id, route)
        requested = "walk" if pace is None else pace
        # Preflight plans time only. Keep the canonical estimate if no offer
        # exists so the provider can return a typed, uncharged denial.
        baseline = next((o["minutes"] for o in quote["pace_options"] if o["pace"] == requested), baseline)
    if baseline == 0:
        if estimate not in (None, 0):
            raise ActionTimeError("ACTION_TIME_ESTIMATE_OUT_OF_RANGE", "Travel to the current location takes zero minutes.")
        chosen = minimum = maximum = 0
    else:
        minimum = max(1, int(math.floor(baseline * ROUTE_ESTIMATE_MIN_FACTOR)))
        maximum = min(MAX_PLAYER_TIME_ADVANCE_MINUTES, max(minimum, int(math.ceil(baseline * ROUTE_ESTIMATE_MAX_FACTOR))))
        if pace:
            minimum, maximum = baseline, min(baseline, MAX_PLAYER_TIME_ADVANCE_MINUTES)
        chosen = baseline if estimate is None else _strict_minutes(estimate, field="estimated_minutes")
        if not minimum <= chosen <= maximum:
            raise ActionTimeError(
                "ACTION_TIME_ESTIMATE_OUT_OF_RANGE",
                f"estimated_minutes must be {minimum}..{maximum} for this canonical route.",
            )
    return {
        "planned_minutes": chosen,
        "default_minutes": baseline,
        "minimum_minutes": minimum,
        "maximum_minutes": maximum,
        "route": {
            "from": current_location,
            "to": destination,
            "travel_hours": hours,
            "hops": int(route.get("hops", 0)),
            **({"pace": pace} if pace else {}),
            "path": list(route.get("path") or []),
            "canonical": True,
        },
    }


def replan_route_from_actual(
    engine: Any,
    campaign_id: str,
    entry: Mapping[str, Any],
    actual_location: str,
    *,
    actor_kind: str,
    actor_id: str,
) -> dict[str, Any]:
    """Resolve a route ledger entry again after an earlier branch changed outcome."""

    route = entry.get("route") if isinstance(entry.get("route"), dict) else {}
    destination = str(route.get("to") or "")
    decision = _route_decision(
        engine,
        campaign_id,
        actual_location,
        destination,
        entry.get("requested_estimate_minutes"),
        pace=route.get("pace"),
        actor_kind=actor_kind,
        actor_id=actor_id,
    )
    return {
        **decision,
        "automatic": int(decision.get("planned_minutes", 0)) > 0,
        "replanned_from_actual_state": True,
        "original_planned_from": route.get("from"),
    }


def plan_action_times(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    intents: Sequence[Mapping[str, Any]],
    *,
    effective_parameters: Mapping[str, Mapping[str, Any]] | None = None,
    preflight_denied: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Create an immutable plan from authoritative state before any mutation."""

    actor = engine.get_actor(campaign_id, actor_kind, actor_id)
    virtual_location = str(actor.get("location") or "")
    combat_id = active_combat_id(engine, campaign_id, actor_kind, actor_id)
    entries: list[dict[str, Any]] = []
    aggregate = 0
    guaranteed_location = virtual_location
    move_destinations: dict[str, str] = {}
    effective_parameters = effective_parameters or {}
    preflight_denied = preflight_denied or {}

    for intent in intents:
        intent_id = str(intent["intent_id"])
        capability_id = str(intent["capability_id"])
        intent_type = str(intent.get("intent_type") or capability_id)
        parameters = dict(effective_parameters.get(intent_id) or intent.get("parameters") or {})
        estimate = intent.get("estimated_minutes")
        denied_code = preflight_denied.get(intent_id)
        # These denials can become allowed after an earlier intent in the same
        # ordered turn. All other preflight denials are stable and need no plan.
        if denied_code and denied_code not in {
            "PBEM_MOVE_REQUIRES_SUCCESSFUL_FPC",
            "PBEM_DIALOGUE_TARGET_NOT_LOCAL",
        }:
            entries.append({
                "intent_id": intent_id,
                "capability_id": capability_id,
                "intent_type": intent_type,
                "mode": "policy_denied",
                "basis": "pbem_preflight",
                "requested_estimate_minutes": estimate,
                "automatic": False,
                "planned_minutes": 0,
                "preflight_denial_code": denied_code,
            })
            continue
        affordance_quote: Mapping[str, Any] | None = None
        from .public_action_providers import PUBLIC_ACTION_REGISTRY

        registered = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if registered is not None:
            if registered.time_quote is None:
                raise ActionTimeError(
                    "ACTION_TIME_PROVIDER_MISSING",
                    "The registered action has no authoritative time provider.",
                )
            raw_minutes = registered.time_quote(
                engine, campaign_id, actor_kind, actor_id, parameters
            )
            if isinstance(raw_minutes, bool) or not isinstance(raw_minutes, int):
                raise ActionTimeError(
                    "ACTION_TIME_PROVIDER_INVALID",
                    "The registered action returned an invalid duration.",
                )
            rule, kernel_minutes = (
                REGISTERED_EXACT_TIME
                if registered.time_application == "router"
                else KERNEL_TIME,
                raw_minutes,
            )
        elif capability_id == "player.interact":
            from .player_interactions import PlayerInteractionKernel
            interaction_quote = PlayerInteractionKernel(engine).quote(campaign_id, actor_id, parameters)
            rule, kernel_minutes = AUTHORED_AFFORDANCE_TIME, int(interaction_quote["duration_minutes"])
        elif capability_id == "agency.affordance.execute":
            from .agency import AgencyKernel, PublicAffordanceError

            try:
                affordance_quote = AgencyKernel(engine).public_affordance_quote(
                    campaign_id,
                    actor_kind,
                    actor_id,
                    str(parameters.get("affordance_id") or ""),
                )
            except PublicAffordanceError as exc:
                raise ActionTimeError(
                    "ACTION_TIME_AFFORDANCE_NOT_AVAILABLE",
                    "The affordance is not currently available to this actor.",
                ) from exc
            rule, kernel_minutes = (
                AUTHORED_AFFORDANCE_TIME,
                int(affordance_quote["cost_minutes"]),
            )
        else:
            rule, kernel_minutes = _rule_for(capability_id, intent_type, parameters)

        if estimate is not None and rule.mode in {
            "no_time",
            "explicit_wait",
            "kernel_owned",
            "authored_exact",
            "registered_exact",
        }:
            if not (rule.mode == "no_time" and estimate == 0):
                raise ActionTimeError(
                    "ACTION_TIME_ESTIMATE_NOT_ALLOWED",
                    "estimated_minutes is not accepted for an explicit, kernel-owned, or no-time action.",
                )

        entry: dict[str, Any] = {
            "intent_id": intent_id,
            "capability_id": capability_id,
            "intent_type": intent_type,
            "mode": rule.mode,
            "nominal_mode": rule.mode,
            "basis": rule.basis,
            "requested_estimate_minutes": estimate,
            "automatic": False,
            "planned_minutes": 0,
        }

        if combat_id:
            if rule.mode in {"kernel_owned", "authored_exact", "registered_exact"} and (kernel_minutes or 0) > 0:
                raise ActionTimeError("ACTION_TIME_NOT_ALLOWED_IN_COMBAT", "Waiting or resting is not allowed during active combat.")
            entry.update({"mode": "combat_clock", "basis": "active_combat_round_clock", "combat_id": combat_id})
        elif rule.mode == "canonical_route":
            destination = str(parameters.get("destination") or parameters.get("location") or "").strip()
            dependency_locations = [
                move_destinations[dependency]
                for dependency in intent.get("depends_on", [])
                if dependency in move_destinations
            ]
            route_from = dependency_locations[-1] if dependency_locations else guaranteed_location
            route = _route_decision(
                engine,
                campaign_id,
                route_from,
                destination,
                estimate,
                pace=parameters.get("pace"),
                actor_kind=actor_kind,
                actor_id=actor_id,
            )
            entry.update(route)
            entry["automatic"] = route["planned_minutes"] > 0
            move_destinations[intent_id] = destination
            if not bool(intent.get("optional")) and denied_code != "PBEM_MOVE_REQUIRES_SUCCESSFUL_FPC":
                guaranteed_location = destination
        elif rule.mode == "bounded_estimate":
            minutes = _bounded(estimate, rule)
            entry.update({
                "planned_minutes": minutes,
                "default_minutes": rule.default_minutes,
                "minimum_minutes": rule.minimum_minutes,
                "maximum_minutes": rule.maximum_minutes,
                "automatic": minutes > 0,
            })
        elif rule.mode in {"explicit_wait", "kernel_owned"}:
            entry["planned_minutes"] = int(kernel_minutes or 0)
        elif rule.mode == "authored_exact":
            entry.update({
                "planned_minutes": int(kernel_minutes or 0),
                "default_minutes": int(kernel_minutes or 0),
                "minimum_minutes": int(kernel_minutes or 0),
                "maximum_minutes": int(kernel_minutes or 0),
                "automatic": int(kernel_minutes or 0) > 0,
                "profile": str((affordance_quote or {}).get("profile") or ""),
            })
        elif rule.mode == "registered_exact":
            entry.update({
                "planned_minutes": int(kernel_minutes or 0),
                "default_minutes": int(kernel_minutes or 0),
                "minimum_minutes": int(kernel_minutes or 0),
                "maximum_minutes": int(kernel_minutes or 0),
                "automatic": int(kernel_minutes or 0) > 0,
            })

        aggregate += int(entry["planned_minutes"])
        entries.append(entry)

    lifecycle_intents = {
        entry["intent_id"]
        for entry in entries
        if entry["capability_id"] in {"combat.start", "combat.end"}
    }
    if lifecycle_intents and len(entries) > 1:
        raise ActionTimeError(
            "ACTION_TIME_COMBAT_TRANSITION_MIXED_TURN",
            "Combat start/end must be submitted as a single-intent turn.",
        )

    if aggregate > MAX_PLAYER_TIME_ADVANCE_MINUTES:
        raise ActionTimeError(
            "ACTION_TIME_TURN_TOTAL_OUT_OF_RANGE",
            f"The turn requests {aggregate} minutes; the maximum is {MAX_PLAYER_TIME_ADVANCE_MINUTES}.",
        )

    canonical = {
        "version": ACTION_TIME_POLICY_VERSION,
        "active_combat_id": combat_id,
        "aggregate_planned_minutes": aggregate,
        "maximum_minutes": MAX_PLAYER_TIME_ADVANCE_MINUTES,
        "entries": entries,
    }
    digest = hashlib.sha256(
        json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {**canonical, "plan_digest": digest}
