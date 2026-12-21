"""Opt-in binding of a mechanism execution to its persisted Agency plan step."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


def validate_execution_policy(metadata: Mapping[str, Any]) -> str | None:
    if "execution_policy" not in metadata:
        return None
    policy = metadata["execution_policy"]
    if (
        not isinstance(policy, Mapping)
        or set(policy) != {"scope", "goal_id"}
        or policy["scope"] != "agency"
        or not isinstance(policy["goal_id"], str)
        or not _ID.fullmatch(policy["goal_id"])
    ):
        raise ValueError("invalid mechanism execution policy")
    return policy["goal_id"]


def enforce_execution_policy(
    db: Any,
    campaign_id: str,
    operator: Mapping[str, Any],
    bound_entities: Mapping[str, Any],
    *,
    execution_scope: str,
    step_identity: str | None,
    idempotency_key: str | None,
) -> None:
    """Require the real pending step, not merely a caller's scope label.

    Replay is handled by the existing MOP receipt lookup before this guard.
    No state is changed here; completion stays in the Agency transaction.
    """
    goal_id = validate_execution_policy(operator.get("metadata") or {})
    if goal_id is None:
        return
    if execution_scope != "agency" or not isinstance(step_identity, str):
        raise PermissionError("mechanism requires its agency plan step")
    plan_id, separator, index_text = step_identity.rpartition(":")
    if (
        not separator
        or not _ID.fullmatch(plan_id)
        or not index_text.isascii()
        or not index_text.isdecimal()
        or len(index_text) > 3
        or str(int(index_text)) != index_text
        or idempotency_key != f"plan:{plan_id}:{index_text}"
    ):
        raise PermissionError("invalid mechanism agency step identity")
    row = db.execute(
        """SELECT p.goal_id,p.actor_kind,p.actor_id,p.status AS plan_status,
                  p.current_step,s.operator_id,s.status AS step_status,
                  g.status AS goal_status
           FROM agency_plans p
           JOIN agency_plan_steps s ON s.campaign_id=p.campaign_id AND s.plan_id=p.id
           JOIN agency_goals g ON g.campaign_id=p.campaign_id AND g.id=p.goal_id
           WHERE p.campaign_id=? AND p.id=? AND s.step_index=?""",
        (campaign_id, plan_id, int(index_text)),
    ).fetchone()
    actor = bound_entities.get("actor")
    if (
        row is None
        or row["goal_id"] != goal_id
        or row["operator_id"] != operator["id"]
        or row["plan_status"] != "active"
        or row["step_status"] != "pending"
        or row["goal_status"] != "active"
        or row["current_step"] != int(index_text)
        or not isinstance(actor, Mapping)
        or actor.get("kind") != row["actor_kind"]
        or actor.get("id") != row["actor_id"]
    ):
        raise PermissionError("mechanism agency step does not match its episode")
