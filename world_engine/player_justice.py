"""Controlled-character projection and admission for the justice domain.

This is intentionally an adapter, not a second legal system.  It can neither
open nor decide a case.  It reduces the existing authoritative case state to
the acting character's visible options, then delegates the allowed mutation to
``JusticeKernel`` with an actor-bound server execution key.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .justice import JusticeKernel


class PlayerJusticeError(ValueError):
    """Stable player-domain rejection that does not disclose foreign cases."""


class PlayerJusticeKernel:
    """Safe public workflow for one already-authorized controlled character."""

    ACTIONS = frozenset({"status", "options", "surrender", "comply", "negotiate", "attempt_escape", "attempt_conceal"})
    MUTATING_ACTIONS = frozenset({"surrender", "comply", "negotiate", "attempt_escape", "attempt_conceal"})
    DURATIONS = {
        "status": 0,
        "options": 0,
        "surrender": 5,
        "comply": 5,
        "negotiate": 10,
        "attempt_escape": 5,
        "attempt_conceal": 5,
    }

    def __init__(self, engine: Any):
        self.e = engine

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise PlayerJusticeError(f"{field} must be an identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerJusticeError(f"{field} must be an identifier") from exc

    @staticmethod
    def _unavailable() -> dict[str, Any]:
        """One response for unknown, foreign, closed, or unsupported cases."""
        return {"available": False, "reason_code": "justice_case_unavailable"}

    def _character_db(self, db: Any, campaign_id: str, actor_id: str) -> dict[str, Any]:
        actor = self.e._get_character_db(db, campaign_id, actor_id)
        if str(actor.get("status") or "alive") != "alive" or int(actor.get("hp") or 0) <= 0:
            raise PlayerJusticeError("controlled character is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is not None and str(slot["active_character_id"] or "") not in {"", actor_id}:
            raise PlayerJusticeError("controlled character is not bound to the active save")
        return actor

    def _case_operations(self, case: Mapping[str, Any], restriction: Mapping[str, Any]) -> list[str]:
        status = str(case["status"])
        in_custody = bool(restriction["in_custody"]) and str(restriction.get("case_id") or "") == str(case["id"])
        operations: list[str] = []
        if status in {"open", "fugitive"}:
            operations.append("surrender")
        if status in {"open", "surrendered", "arrested"}:
            operations.append("negotiate")
        if status in {"open", "fugitive"} and not in_custody:
            operations.append("attempt_conceal")
        if in_custody:
            operations.append("attempt_escape")
        if status == "adjudicated" and not bool(case.get("disposition", {}).get("applied")):
            operations.append("comply")
        return operations

    def options_db(self, db: Any, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        """Read actor-owned cases only; foreign/hidden records never appear."""
        actor_id = self._id(actor_id, "actor_id")
        self._character_db(db, campaign_id, actor_id)
        justice = JusticeKernel(self.e)
        projection = justice.actor_projection_db(db, campaign_id, actor_kind="character", actor_id=actor_id)
        restriction = justice.actor_restrictions_db(db, campaign_id, actor_kind="character", actor_id=actor_id)
        cases = []
        for raw in projection["cases"]:
            case = dict(raw)
            operations = self._case_operations(case, restriction)
            # Closed records remain a personal history item but never become
            # an actionable public target.
            cases.append({**case, "operations": operations})
        return {
            "action": "options",
            "actor_id": actor_id,
            "custody": {"in_custody": bool(restriction["in_custody"]), "ends_world_time": restriction["ends_world_time"]},
            "cases": cases,
            "cases_truncated": bool(projection.get("cases_truncated")),
            "duration_minutes": 0,
        }

    def options(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        with self.e._db() as db:
            return self.options_db(db, campaign_id, actor_id=actor_id)

    def status(self, campaign_id: str, *, actor_id: str) -> dict[str, Any]:
        result = self.options(campaign_id, actor_id=actor_id)
        result["action"] = "status"
        return result

    def _canonical_payload(self, payload: Mapping[str, Any], *, require_execution_key: bool = True) -> tuple[str, str | None, str | None]:
        if not isinstance(payload, Mapping):
            raise PlayerJusticeError("justice parameters must be an object")
        data = dict(payload)
        action = str(data.pop("action", "")).strip().lower()
        if action not in self.ACTIONS:
            raise PlayerJusticeError("justice action is unavailable")
        server_key = data.pop("_server_execution_key", None)
        case_id = data.pop("case_id", None)
        if data:
            # In particular reject actor ids, amounts, check results, durations,
            # disposition, arrest, and adjudication fields instead of ignoring.
            raise PlayerJusticeError("justice parameters are not available")
        if action in self.MUTATING_ACTIONS:
            if require_execution_key and not isinstance(server_key, str):
                raise PlayerJusticeError("server execution key is required")
            if server_key is not None:
                server_key = self._id(server_key, "server execution key")
            case_id = self._id(case_id, "case_id")
        elif case_id is not None:
            raise PlayerJusticeError("case_id is not available for this action")
        return action, case_id, server_key if isinstance(server_key, str) else None

    def quote_duration(self, campaign_id: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Server-owned duration quote for action-time integration."""
        campaign_id = self._id(campaign_id, "campaign_id")
        action, case_id, _key = self._canonical_payload(payload, require_execution_key=False)
        with self.e._db() as db:
            options = self.options_db(db, campaign_id, actor_id=actor_id)
            if action in self.MUTATING_ACTIONS and not self._case_available(options, str(case_id), action):
                return {"action": action, **self._unavailable(), "duration_minutes": 0}
        return {"action": action, "available": True, "duration_minutes": self.DURATIONS[action]}

    @staticmethod
    def _case_available(options: Mapping[str, Any], case_id: str, action: str) -> bool:
        return any(str(case["id"]) == case_id and action in set(case.get("operations") or []) for case in options.get("cases") or [])

    @staticmethod
    def _case_owned(options: Mapping[str, Any], case_id: str) -> bool:
        return any(str(case["id"]) == case_id for case in options.get("cases") or [])

    def _justice_receipt_exists_db(self, db: Any, campaign_id: str, actor_id: str, *, operation: str, case_id: str, server_key: str) -> bool:
        digest = JusticeKernel._digest({"campaign_id": campaign_id, "operation": operation, "actor_kind": "character", "actor_id": actor_id, "payload": {"case_id": case_id}})
        return db.execute(
            "SELECT 1 FROM justice_action_receipts WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND request_key=? AND request_digest=?",
            (campaign_id, actor_id, server_key, digest),
        ).fetchone() is not None

    def validate_references_db(self, db: Any, campaign_id: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Router seam: validate only actor-owned, currently actionable cases."""
        action, case_id, _key = self._canonical_payload(payload, require_execution_key=False)
        options = self.options_db(db, campaign_id, actor_id=actor_id)
        if action in self.MUTATING_ACTIONS and not self._case_available(options, str(case_id), action):
            return {"action": action, "case": self._unavailable()}
        return {"action": action, "case_id": case_id, "available": True}

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Public-router entry point; ``actor_id`` is the controlled principal."""
        if actor_kind != "character":
            raise PlayerJusticeError("controlled character required")
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, case_id, server_key = self._canonical_payload(payload)
        if action == "options":
            return self.options(campaign_id, actor_id=actor_id)
        if action == "status":
            return self.status(campaign_id, actor_id=actor_id)
        operation = "negotiate_public" if action == "negotiate" else action
        with self.e._db() as db:
            options = self.options_db(db, campaign_id, actor_id=actor_id)
            if not self._case_owned(options, str(case_id)):
                return {"action": action, "case": self._unavailable(), "duration_minutes": 0}
            replay = self._justice_receipt_exists_db(db, campaign_id, actor_id, operation=operation, case_id=str(case_id), server_key=str(server_key))
            if not replay and not self._case_available(options, str(case_id), action):
                return {"action": action, "case": self._unavailable(), "duration_minutes": 0}
        result = JusticeKernel(self.e).dispatch(operation, campaign_id, {
            "principal_kind": "character", "principal_id": actor_id,
            "request_key": server_key, "case_id": case_id,
        })
        return {
            "action": action,
            "case_id": case_id,
            "result": self._safe_result(result),
            "duration_minutes": self.DURATIONS[action],
            "idempotent_replay": bool(result.get("idempotent_replay")),
        }

    @staticmethod
    def _safe_result(result: Mapping[str, Any]) -> dict[str, Any]:
        """Do not reflect server roll/evidence/policy details into this adapter."""
        case = result.get("case")
        if not isinstance(case, Mapping) and {"id", "status"} <= set(result):
            case = result
        public_case: dict[str, Any] | None = None
        if isinstance(case, Mapping):
            disposition = case.get("disposition") if isinstance(case.get("disposition"), Mapping) else {}
            public_case = {
                "id": case.get("id"), "location_id": case.get("location_id"), "offense": case.get("offense"),
                "status": case.get("status"),
                "disposition": {key: disposition[key] for key in ("kind", "amount", "currency_key", "hours", "days", "destination_location_id", "applied") if key in disposition},
            }
        public = {"case": public_case, "completed": True}
        for key in ("escaped", "concealed"):
            if isinstance(result.get(key), bool):
                public["success"] = result[key]
                break
        return public
