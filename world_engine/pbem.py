from __future__ import annotations

"""PBEM 2.2 public player-intent boundary for World Engine 4.7.

The module is deliberately narrow.  It does not replace rules resolution,
context authorization, simulation, narrative policy, or authoring.  It is a
pre-execution policy gate for the public player turn surface.  Exact mechanics
remain owned by the existing kernels.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .action_contracts import validate_action
from .action_errors import ActionContractError
from .action_references import resolve_action_references
from .action_time import active_combat_id
from .player_checks import (
    ABILITY_KEYS,
    FPC_DC,
    FPC_SEVERITY_ALIASES,
    SKILL_TO_ABILITY,
    prepare_player_check,
)

if TYPE_CHECKING:
    from .engine import WorldEngine


PBEM_VERSION = "2.2"
PBEM_INTEGRATION_VERSION = "WE4.7-PBEM-2.2"

__all__ = (
    "ABILITY_KEYS",
    "FPC_DC",
    "FPC_SEVERITY_ALIASES",
    "PBEM_INTEGRATION_VERSION",
    "PBEM_VERSION",
    "SKILL_TO_ABILITY",
    "PBEMDecision",
    "PBEMPolicy",
)

# Public player turns may ask the rules dispatcher to execute an already-authored
# activity or a tightly actor-scoped runtime operation.  Definition/grant/config
# operations remain trusted-authoring/admin work and must not be reachable by a
# player prompt through rules.generic.
PLAYER_SAFE_RULE_OPERATIONS = frozenset({
    "resolve_activity",
    "move",
    "rest",
    "death_save",
    "list_effects",
    "get_actor_rules",
})

# These capabilities write consequences/state directly rather than representing
# a player attempt.  They remain available to trusted internal/admin code, but a
# public player prompt may not use them as if the player authored the result.
DIRECT_CONSEQUENCE_CAPABILITIES = frozenset({
    "actor.condition",
    "actor.resources",
    "social.relationship.adjust",
    "quest.update",
    "progression.manage",
    "world.event.commit",
})

# Legacy rules.attack accepts caller-supplied attack bonus and damage expression.
# PBEM rejects it on the public turn surface so a player/model cannot invent its
# own mechanical authority.  Authored rule activities remain the supported path.
LEGACY_UNSAFE_PUBLIC_CAPABILITIES = frozenset({"rules.attack"})

def _norm_token(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


@dataclass(frozen=True)
class PBEMDecision:
    decision: str
    code: str
    challengeable: bool
    effective_parameters: dict[str, Any]
    audit: dict[str, Any]
    error: dict[str, Any] | None = None

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"

    def public(self) -> dict[str, Any]:
        result = {
            "version": PBEM_VERSION,
            "decision": self.decision,
            "code": self.code,
            "challengeable": self.challengeable,
            "audit": dict(self.audit),
        }
        if self.error is not None:
            result["error"] = dict(self.error)
        return result


class PBEMPolicy:
    """Fail-closed policy for public, player-controlled WETP turns.

    PBEM reads canonical actor/rules state and either:
      * allows the existing capability unchanged,
      * sanitizes a bounded check into canonical modifier/DC inputs, or
      * rejects the intent before its provider can mutate state.

    It never creates class features, spells, inventory, quest state, relationship
    deltas, or other mechanical authority.
    """

    def __init__(self, engine: WorldEngine):
        self.e = engine

    @staticmethod
    def _deny(
        code: str,
        params: dict[str, Any],
        *,
        challengeable: bool = False,
        error_detail: dict[str, Any] | None = None,
        **audit: Any,
    ) -> PBEMDecision:
        if error_detail is None:
            error_detail = ActionContractError(
                code, stage="authorization"
            ).public_detail()
        return PBEMDecision(
            "deny", code, challengeable, dict(params), audit, error_detail
        )

    @staticmethod
    def _allow(code: str, params: dict[str, Any], **audit: Any) -> PBEMDecision:
        return PBEMDecision("allow", code, False, dict(params), audit)

    def _character(self, campaign_id: str, actor_kind: str | None, actor_id: str | None) -> dict[str, Any] | None:
        if actor_kind != "character" or not actor_id:
            return None
        try:
            return self.e.get_character(campaign_id, actor_id)
        except KeyError:
            return None

    def _save_slot_controls_character(self, campaign_id: str, actor_id: str) -> bool | None:
        """Return whether an active campaign save binds this actor.

        ``None`` preserves pre-save-slot engine callers: without a slot there
        is no persisted player-principal binding to enforce.  Once an active
        slot exists, its bound character is the public player principal; an
        unbound active slot has no controlled character at all.
        """

        with self.e._db() as db:
            row = db.execute(
                """SELECT active_character_id FROM save_slots
                   WHERE campaign_id=? AND status='active'""",
                (campaign_id,),
            ).fetchone()
        if row is None:
            return None
        bound = row["active_character_id"]
        return bool(bound) and str(bound) == actor_id

    def preflight_provider_feasibility(
        self,
        campaign_id: str,
        *,
        actor_kind: str | None,
        actor_id: str | None,
        capability_id: str,
        parameters: dict[str, Any],
    ) -> PBEMDecision:
        """Run bounded domain feasibility after PBEM authorization.

        The router calls this only after :meth:`evaluate` allows a canonical
        action, and again immediately before dispatch.  It intentionally owns
        no general reference lookup or reservation: providers remain the
        transactional authority.  The first seam is location-route
        reachability for actor movement.
        """

        params = dict(parameters)
        capability_id = str(capability_id or "").strip().lower()
        if capability_id != "actor.move":
            return self._allow("PBEM_PROVIDER_FEASIBILITY_NOT_REQUIRED", params)
        character = self._character(campaign_id, actor_kind, actor_id)
        if character is None:
            return self._deny("PBEM_CONTROLLED_CHARACTER_REQUIRED", params)
        destination = str(params.get("destination") or "")
        current = str(character.get("location") or "")
        if not destination or (
            destination != current
            and not self.e.route_locations_for_actor(
                campaign_id,
                str(actor_kind),
                str(actor_id),
                current,
                destination,
            ).get("reachable")
        ):
            error = ActionContractError(
                "PBEM_MOVE_ROUTE_UNREACHABLE", stage="feasibility"
            ).public_detail()
            return self._deny(
                "PBEM_MOVE_ROUTE_UNREACHABLE",
                params,
                challengeable=True,
                error_detail=error,
            )
        return self._allow("PBEM_MOVE_ROUTE_REACHABLE", params)

    @staticmethod
    def _actor_ref_mismatch(
        params: dict[str, Any],
        *,
        actor_id: str,
        id_keys: tuple[str, ...],
        kind_keys: tuple[str, ...] = (),
    ) -> bool:
        for key in kind_keys:
            if key in params and params[key] not in (None, "", "character"):
                return True
        for key in id_keys:
            if key in params and params[key] not in (None, "", actor_id):
                return True
        return False

    @staticmethod
    def _extract_actor_payload(operation: str, params: dict[str, Any]) -> dict[str, Any]:
        if operation == "resolve_activity":
            return params
        return params

    def _rule_operation_decision(
        self,
        campaign_id: str,
        actor_id: str,
        params: dict[str, Any],
    ) -> PBEMDecision:
        operation = _norm_token(params.get("operation"))
        payload = params.get("payload")
        if payload is None:
            payload = {k: v for k, v in params.items() if k != "operation"}
        if not isinstance(payload, dict):
            return self._deny("PBEM_RULE_PAYLOAD_INVALID", params)
        if operation not in PLAYER_SAFE_RULE_OPERATIONS:
            return self._deny(
                "PBEM_RULE_OPERATION_NOT_PLAYER_SAFE",
                params,
                challengeable=False,
                operation=operation or None,
            )
        if operation == "rest" and active_combat_id(self.e, campaign_id, "character", actor_id):
            return self._deny(
                "PBEM_REST_NOT_ALLOWED_IN_COMBAT",
                params,
                challengeable=False,
            )

        actor_scoped = operation in {"resolve_activity", "move", "rest", "death_save", "get_actor_rules"}
        if actor_scoped and self._actor_ref_mismatch(
            payload,
            actor_id=actor_id,
            id_keys=("actor_id",),
            kind_keys=("actor_kind",),
        ):
            return self._deny(
                "PBEM_ACTOR_SCOPE_MISMATCH",
                params,
                challengeable=False,
                operation=operation,
            )

        if actor_scoped:
            payload = dict(payload)
            payload["actor_kind"] = "character"
            payload["actor_id"] = actor_id

        if operation == "list_effects":
            # Empty filters mean "all effects" in RulesKernel, which is too broad
            # for a player principal.  Bind the read to the controlled character.
            payload = dict(payload)
            payload["actor_kind"] = "character"
            payload["actor_id"] = actor_id

        effective = {"operation": operation, "payload": payload}
        return self._allow("PBEM_RULE_OPERATION_ALLOWED", effective, operation=operation)

    def _check_decision(self, campaign_id: str, actor_id: str, params: dict[str, Any]) -> PBEMDecision:
        prepared = prepare_player_check(self.e, campaign_id, actor_id, params)
        if prepared.allowed:
            return self._allow(
                prepared.code,
                prepared.effective_parameters,
                **prepared.audit,
            )
        return self._deny(
            prepared.code,
            prepared.effective_parameters,
            challengeable=prepared.challengeable,
            **prepared.audit,
        )

    def evaluate(
        self,
        campaign_id: str,
        *,
        actor_kind: str | None,
        actor_id: str | None,
        capability_id: str,
        parameters: dict[str, Any],
        successful_prerequisite: bool = False,
    ) -> PBEMDecision:
        params = dict(parameters or {})
        capability_id = str(capability_id or "").strip().lower()

        # Context compilation is the sole actorless public read. Visual cues
        # contain entity and scene references, so they pass through the same
        # controlled-character availability boundary as every other action.
        if capability_id == "context.compile":
            return self._allow("PBEM_NON_AUTHORITATIVE_CAPABILITY", params)

        # Canonical structural validation is shared with the HTTP/router
        # boundary.  Keep direct PBEM callers equally constrained while
        # leaving trusted non-PBEM flows untouched.
        try:
            params = validate_action(capability_id, params)
        except ActionContractError as exc:
            return self._deny(
                exc.code,
                params,
                challengeable=False,
                error_detail=exc.public_detail(),
            )

        character = self._character(campaign_id, actor_kind, actor_id)
        if character is None:
            return self._deny("PBEM_CONTROLLED_CHARACTER_REQUIRED", params, challengeable=False)
        assert actor_id is not None
        save_control = self._save_slot_controls_character(campaign_id, actor_id)
        if save_control is False:
            error = ActionContractError(
                "PBEM_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
            ).public_detail()
            return self._deny(
                "PBEM_ACTIVE_SAVE_CHARACTER_MISMATCH",
                params,
                challengeable=False,
                error_detail=error,
            )

        combat_id = active_combat_id(self.e, campaign_id, "character", actor_id)
        if combat_id and capability_id == "actor.move":
            error = ActionContractError(
                "PBEM_WORLD_MOVE_NOT_ALLOWED_IN_COMBAT", stage="authorization"
            ).public_detail()
            return self._deny(
                "PBEM_WORLD_MOVE_NOT_ALLOWED_IN_COMBAT",
                params,
                challengeable=False,
                error_detail=error,
            )
        if combat_id and capability_id in {
            "player.interact",
            "agency.affordance.execute",
            "npc.dialogue.context",
            "economy.interact",
            "environment.interact",
            "institutions.interact",
        }:
            return self._deny(
                "PBEM_CAPABILITY_NOT_ALLOWED_IN_COMBAT",
                params,
                challengeable=False,
                combat_id=combat_id,
                capability_id=capability_id,
            )
        # This is an actor-scoped read only authorization step, not a quote or
        # reservation.  Providers repeat every dynamic feasibility check in
        # their write transaction immediately before committing.
        try:
            references = resolve_action_references(
                self.e,
                campaign_id,
                actor_kind=actor_kind,
                actor_id=actor_id,
                capability_id=capability_id,
                parameters=params,
            )
        except ActionContractError as exc:
            return self._deny(
                exc.code,
                params,
                challengeable=False,
                error_detail=exc.public_detail(),
            )
        params = references.parameters
        reference_audit = references.audit

        if capability_id == "player.interact":
            return self._allow("PBEM_LOCAL_INTERACTION_ACTOR_BOUND", params, actor_bound=True)

        if capability_id == "equipment.interact":
            if combat_id and params.get("action") in {"equip", "unequip", "repair", "recharge", "resume_maintenance"}:
                return self._deny("PBEM_EQUIPMENT_CHANGE_NOT_ALLOWED_IN_COMBAT", params, challengeable=False)
            return self._allow("PBEM_EQUIPMENT_ACTOR_BOUND", params, actor_bound=True)

        if capability_id == "space.route":
            return self._allow(
                "PBEM_ROUTE_ACTOR_KNOWN",
                params,
                actor_scoped=True,
                **reference_audit,
            )

        if capability_id == "visual.cue":
            return self._allow(
                "PBEM_VISUAL_CUE_ACTOR_SCOPED",
                params,
                actor_scoped=True,
            )

        if capability_id == "agency.affordance.execute":
            return self._allow(
                "PBEM_AFFORDANCE_EXECUTION_ACTOR_BOUND",
                params,
                actor_bound=True,
                execution_profile="procedural_investigation_v1",
            )

        if capability_id == "institutions.interact":
            return self._allow(
                "PBEM_INSTITUTION_ACTION_ALLOWED",
                params,
                actor_bound=True,
            )

        if capability_id == "npc.dialogue.context":
            return self._allow("PBEM_DIALOGUE_TARGET_LOCAL", params)

        if capability_id in DIRECT_CONSEQUENCE_CAPABILITIES:
            return self._deny(
                "PBEM_DIRECT_CONSEQUENCE_WRITE_FORBIDDEN",
                params,
                challengeable=False,
                capability_id=capability_id,
            )
        if capability_id in LEGACY_UNSAFE_PUBLIC_CAPABILITIES:
            return self._deny(
                "PBEM_LEGACY_MECHANICS_INPUT_FORBIDDEN",
                params,
                challengeable=False,
                capability_id=capability_id,
                replacement="rules.generic:resolve_activity",
            )

        if capability_id == "actor.move":
            return self._allow("PBEM_ACTOR_BOUND_MOVE", params)

        if capability_id == "rules.check":
            return self._check_decision(campaign_id, actor_id, params)

        if capability_id == "rules.generic":
            return self._rule_operation_decision(campaign_id, actor_id, params)

        if capability_id == "environment.interact":
            return self._allow("PBEM_ENVIRONMENT_INTERACTION_ACTOR_BOUND", params)

        if capability_id == "economy.interact":
            return self._allow(
                "PBEM_ECONOMY_INTERACTION_ACTOR_BOUND",
                params,
            )

        if capability_id == "population.inspect":
            return self._allow(
                "PBEM_POPULATION_INSPECTION_ACTOR_LOCAL",
                params,
            )

        if capability_id == "world.advance":
            active_combat = active_combat_id(self.e, campaign_id, "character", actor_id)
            if active_combat:
                return self._deny(
                    "PBEM_TIME_ADVANCE_NOT_ALLOWED_IN_COMBAT",
                    params,
                    challengeable=False,
                )
            # Time passage is a legitimate player intent; weather/season and the
            # choice to bypass simulation are world-authority inputs, not player
            # inputs.  Keep those owned by SimulationKernel.
            effective = {
                "minutes": params["minutes"],
                "reason": params["reason"],
                "simulate": True,
            }
            # Canonical serialization excludes optional ``None`` values.
            activity_id = params.get("activity_id")
            if activity_id is not None:
                effective["activity_id"] = activity_id
            return self._allow(
                "PBEM_TIME_ADVANCE_ALLOWED", effective,
                stripped_world_overrides=any(k in params for k in ("weather", "season", "simulate")),
            )

        if capability_id == "combat.start":
            return self._allow("PBEM_COMBAT_START_ACTOR_BOUND", params)

        if capability_id in {"combat.next", "combat.end"}:
            return self._allow("PBEM_COMBAT_ACTOR_BOUND", params)

        # Anything that reaches this branch was explicitly admitted by the
        # public API but has no reviewed PBEM rule.  Fail closed rather than let
        # future capabilities silently bypass the boundary.
        return self._deny(
            "PBEM_CAPABILITY_NOT_REVIEWED_FOR_PLAYER_SURFACE",
            params,
            challengeable=False,
            capability_id=capability_id,
        )


def explicit_step_success(step: dict[str, Any]) -> bool | None:
    """Return an explicit success signal for requires_success_of.

    None means the referenced step completed but did not publish a boolean
    success signal, so a success-gated dependent action must fail closed.
    """

    if step.get("status") != "completed":
        return False
    result = step.get("result")
    if not isinstance(result, dict):
        return None
    if isinstance(result.get("success"), bool):
        return bool(result["success"])
    check = result.get("check")
    if isinstance(check, dict) and isinstance(check.get("success"), bool):
        return bool(check["success"])
    return None
