"""Closed, player-safe diagnostics for the canonical action pipeline.

Never put provider exception text, resolved private entities, or submitted values
in this envelope. Precise private causes belong in internal diagnostics only.
"""

from __future__ import annotations


class ActionContractError(ValueError):
    """A typed boundary rejection, safe to serialize without its exception text."""

    def __init__(
        self, code: str, *, stage: str = "schema", field: str | None = None,
        intent_id: str | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.stage = stage
        self.field = field
        self.intent_id = intent_id

    def public_detail(self) -> dict:
        result = {
            "code": self.code,
            "stage": self.stage,
            "retryable": self.stage in {"revision", "availability", "feasibility"},
        }
        if self.field is not None:
            result["field"] = self.field
        if self.intent_id is not None:
            result["intent_id"] = self.intent_id
        result["recovery"] = {
            "action": "refresh_authorized_state_and_replan"
            if result["retryable"] else "correct_request_from_current_contract"
        }
        if self.code.startswith("ACTION_TRAVEL_"):
            result["recovery"] = {"action": "preview_space_route_travel_and_review_access_time_and_toll"}
        elif self.code == "ACTION_CONTRACT_STALE":
            result["retryable"] = True
            result["recovery"] = {
                "action": "refresh_capabilities_and_rebuild_request",
                "mode": "capabilities",
                "field": "expected_catalog_hash",
            }
        elif self.code == "IMAGE_OBSERVED_SUBJECT_MISMATCH":
            result["retryable"] = True
            result["recovery"] = {
                "action": "discard_unrelated_image_and_continue_with_text_or_regenerate_once"
            }
        elif self.code == "PUBLIC_NPC_RESPONSE_UNSUPPORTED":
            result["retryable"] = False
            result["recovery"] = {
                "action": "resume_when_npc_combat_support_available",
                "state": "unchanged",
            }
        return result


class ContextBudgetError(ActionContractError):
    """A public request cannot fit mandatory context in its explicit budget."""

    def __init__(self, limit: int) -> None:
        super().__init__("CONTEXT_BUDGET_UNSAT", stage="feasibility", field="max_context_chars")
        self.at_limit = limit >= 60_000

    def public_detail(self) -> dict:
        result = super().public_detail()
        result["recovery"] = {
            "action": ("request_fewer_intents_or_a_narrower_context" if self.at_limit
                       else "request_less_context_or_explicitly_raise_max_context_chars"),
            "maximum": "60000",
        }
        return result
