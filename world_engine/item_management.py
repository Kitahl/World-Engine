"""Bounded opt-in NPC item-consumption episodes.

This first slice deliberately compiles explicit consumable choices into the
existing Mechanism and Agency owners.  It is not a recurring policy engine and
does not expose equipment, trade, transfers, money, hit points, or arbitrary
effects.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import nullcontext
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .agency import AgencyKernel
from .mechanisms import MechanismKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


MAX_CONSUMPTION_OPTIONS = 16
CONSUMPTION_MINUTES = 1

_OWNER = "item_management.consume.v1"
_OPTION_FIELDS = {
    "item_id",
    "need",
    "min_need",
    "quantity",
    "relief",
    "utility",
}


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _number(
    value: Any,
    label: str,
    *,
    minimum: float,
    maximum: float,
    minimum_inclusive: bool = True,
) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{label} must be finite numeric data")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be finite numeric data") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite numeric data")
    below = result < minimum if minimum_inclusive else result <= minimum
    if below or result > maximum:
        relation = ">=" if minimum_inclusive else ">"
        raise ValueError(f"{label} must be {relation} {minimum} and <= {maximum}")
    return result


class ItemManagementKernel:
    """Compile one explicit, finite NPC consumption request into Agency/MOP."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine
        self.agency = AgencyKernel(engine)
        self.mechanisms = MechanismKernel(engine)

    @staticmethod
    def _request_token(request_id: Any) -> str:
        if not isinstance(request_id, str):
            raise TypeError("request_id must be a string")
        if not request_id or request_id.strip() != request_id or len(request_id) > 256:
            raise ValueError(
                "request_id must be 1-256 characters without surrounding whitespace"
            )
        return hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:24]

    def _normalize_options(
        self, options: Any
    ) -> list[dict[str, str | float]]:
        if not isinstance(options, list):
            raise TypeError("options must be a list")
        if not 1 <= len(options) <= MAX_CONSUMPTION_OPTIONS:
            raise ValueError(
                f"options must contain 1-{MAX_CONSUMPTION_OPTIONS} entries"
            )
        normalized: list[dict[str, str | float]] = []
        for index, raw in enumerate(options):
            if not isinstance(raw, Mapping):
                raise TypeError(f"options[{index}] must be an object")
            if set(raw) != _OPTION_FIELDS:
                missing = sorted(_OPTION_FIELDS - set(raw))
                extra = sorted(set(raw) - _OPTION_FIELDS)
                raise ValueError(
                    f"options[{index}] must have exactly the supported fields; "
                    f"missing={missing}, extra={extra}"
                )
            item_id = self.mechanisms._validate_id(
                raw["item_id"], f"options[{index}].item_id"
            )
            need = self.mechanisms._validate_id(
                raw["need"], f"options[{index}].need"
            )
            normalized.append(
                {
                    "item_id": item_id,
                    "need": need,
                    "min_need": _number(
                        raw["min_need"],
                        f"options[{index}].min_need",
                        minimum=0,
                        maximum=100,
                    ),
                    "quantity": _number(
                        raw["quantity"],
                        f"options[{index}].quantity",
                        minimum=0,
                        maximum=1_000_000,
                        minimum_inclusive=False,
                    ),
                    "relief": _number(
                        raw["relief"],
                        f"options[{index}].relief",
                        minimum=0,
                        maximum=100,
                        minimum_inclusive=False,
                    ),
                    "utility": _number(
                        raw["utility"],
                        f"options[{index}].utility",
                        minimum=-1_000,
                        maximum=1_000,
                    ),
                }
            )
        encoded = [_canonical(option) for option in normalized]
        if len(set(encoded)) != len(encoded):
            raise ValueError("options must not contain duplicate entries")
        normalized.sort(
            key=lambda option: (
                -float(option["utility"]),
                str(option["item_id"]),
                str(option["need"]),
                float(option["min_need"]),
                float(option["quantity"]),
                float(option["relief"]),
            )
        )
        return normalized

    @staticmethod
    def _metadata(
        request_fingerprint: str,
        *,
        option_rank: int | None = None,
        event_policy: bool = False,
        execution_policy_goal_id: str | None = None,
    ) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "owner": _OWNER,
            "request_fingerprint": request_fingerprint,
        }
        if option_rank is not None:
            metadata["option_rank"] = option_rank
        if event_policy:
            metadata["event_policy"] = {
                "sensitivity": "PRIVATE",
                "scope_type": "ENTITY",
                "principal_binding": "actor",
            }
        if execution_policy_goal_id is not None:
            metadata["execution_policy"] = {
                "scope": "agency",
                "goal_id": execution_policy_goal_id,
            }
        return metadata

    @staticmethod
    def _owned_row(
        row: sqlite3.Row | None, request_fingerprint: str, loads: Any
    ) -> bool:
        if row is None:
            return False
        metadata = loads(row["metadata_json"])
        return (
            isinstance(metadata, dict)
            and metadata.get("owner") == _OWNER
            and metadata.get("request_fingerprint") == request_fingerprint
        )

    def _existing_retry_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal_id: str,
        operator_ids: list[str],
        affordance_ids: list[str],
        request_fingerprint: str,
        *,
        npc_id: str,
        token: str,
        completion_key: str,
        documents: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        goal = db.execute(
            "SELECT * FROM agency_goals WHERE campaign_id=? AND id=?",
            (campaign_id, goal_id),
        ).fetchone()
        operators = [
            db.execute(
                "SELECT * FROM mechanism_operators WHERE campaign_id=? AND id=?",
                (campaign_id, operator_id),
            ).fetchone()
            for operator_id in operator_ids
        ]
        affordances = [
            db.execute(
                "SELECT * FROM agency_affordances WHERE campaign_id=? AND id=?",
                (campaign_id, affordance_id),
            ).fetchone()
            for affordance_id in affordance_ids
        ]
        related = [goal, *operators, *affordances]
        if goal is None:
            if any(row is not None for row in related):
                raise ValueError("item-management namespace collision")
            return None
        if not all(
            self._owned_row(row, request_fingerprint, self.e._loads)
            for row in related
        ):
            raise ValueError("item-management request conflicts with stored records")
        goal_metadata = self.e._loads(goal["metadata_json"])
        if not isinstance(goal_metadata, dict):
            raise TypeError("item-management request conflicts with stored records")
        # Scheduler activation is lifecycle metadata, not registration material.
        # It changes as a live goal is evaluated, while the request-owned
        # metadata must remain byte-for-byte canonical.
        static_goal_metadata = dict(goal_metadata)
        scheduler_activation = static_goal_metadata.pop("scheduler_activation", None)
        if scheduler_activation is not None and not isinstance(
            scheduler_activation, dict
        ):
            raise ValueError("item-management request conflicts with stored records")
        if (
            goal["actor_kind"] != "npc"
            or goal["actor_id"] != npc_id
            or goal["description"] != "Consume one explicitly configured owned item."
            or goal["source_kind"] != "item_management"
            or goal["source_id"] != token
            or goal["visibility"] != "private"
            or self.e._loads(goal["desired_state_json"]) != {completion_key: True}
            or self.e._loads(goal["initial_state_json"]) != {}
            or float(goal["priority"]) != 0.0
            or _canonical(static_goal_metadata)
            != _canonical(self._metadata(request_fingerprint))
        ):
            raise ValueError("item-management request conflicts with stored records")
        for rank, row in enumerate(operators):
            try:
                decoded = self.mechanisms._decode_operator(row)
                stored_document = {
                    key: decoded[key]
                    for key in documents[rank]
                    if key != "operator_digest"
                }
                regenerated = self.mechanisms.validate_operator_document(
                    stored_document
                )
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    "item-management request conflicts with stored records"
                ) from None
            # Revalidate parsed stored content; a stored digest is evidence, not
            # authority, because it can be changed together with a row.
            if _canonical(regenerated) != _canonical(documents[rank]):
                raise ValueError("item-management request conflicts with stored records")
        for rank, row in enumerate(affordances):
            try:
                decoded = self.agency._decode_affordance(row)
            except (TypeError, ValueError):
                raise ValueError(
                    "item-management request conflicts with stored records"
                ) from None
            expected = {
                "id": affordance_ids[rank],
                "provider": "stored",
                "operator_id": operator_ids[rank],
                "source_kind": "global",
                "source_id": None,
                "location_id": None,
                "visibility": "private",
                "actor_kinds": ["npc"],
                "bindings": {"actor": {"kind": "npc", "id": npc_id}},
                "permission": {
                    "actor_keys": [f"npc:{npc_id}"],
                    "requires_owned_by_actor": False,
                },
                "belief_requirements": [],
                "base_utility": 0.0,
                "value_modifiers": {},
                "enabled": True,
                "metadata": self._metadata(
                    request_fingerprint, option_rank=rank
                ),
            }
            actual = {key: decoded[key] for key in expected}
            if _canonical(actual) != _canonical(expected):
                raise ValueError("item-management request conflicts with stored records")
        return self.agency._decode_goal(goal)

    def request_consumption(
        self,
        campaign_id: str,
        request_id: str,
        npc_id: str,
        *,
        options: list[Mapping[str, Any]],
        _db: sqlite3.Connection | None = None,
    ) -> dict[str, Any]:
        """Persist one bounded consumption episode without planning or executing it.

        Equivalent retries return the stored goal exactly as it currently exists;
        in particular, a completed/blocked/abandoned goal is never reactivated.
        """

        campaign_id = self.mechanisms._validate_id(campaign_id, "campaign_id")
        npc_id = self.mechanisms._validate_id(npc_id, "npc_id")
        token = self._request_token(request_id)
        normalized_options = self._normalize_options(options)
        request = {
            "contract": _OWNER,
            "campaign_id": campaign_id,
            "npc_id": npc_id,
            "options": normalized_options,
        }
        request_fingerprint = _fingerprint(request)
        prefix = f"item.consume.{token}"
        goal_id = f"{prefix}.goal"
        completion_key = f"{prefix}.completed"
        operator_ids = [
            f"{prefix}.operator.{rank:02d}"
            for rank in range(len(normalized_options))
        ]
        affordance_ids = [
            f"{prefix}.affordance.{rank:02d}"
            for rank in range(len(normalized_options))
        ]

        with (nullcontext(_db) if _db is not None else self.e._write_db()) as db:
            campaign = db.execute(
                "SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if campaign is None:
                raise KeyError(f"unknown campaign: {campaign_id}")
            npc = db.execute(
                "SELECT status FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone()
            if npc is None:
                raise KeyError(f"unknown npc: {npc_id}")
            if str(npc["status"]) != "alive":
                raise ValueError("consumption requires a living NPC record")

            for option in normalized_options:
                if db.execute(
                    "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                    (campaign_id, option["item_id"]),
                ).fetchone() is None:
                    raise KeyError(f"unknown item: {option['item_id']}")
                if db.execute(
                    """SELECT 1 FROM npc_needs
                       WHERE campaign_id=? AND npc_id=? AND need=?""",
                    (campaign_id, npc_id, option["need"]),
                ).fetchone() is None:
                    raise KeyError(f"unknown npc need: {npc_id}/{option['need']}")

            documents: list[dict[str, Any]] = []
            for rank, option in enumerate(normalized_options):
                reason = "Configured NPC item consumption"
                document = {
                    "id": operator_ids[rank],
                    "name": "Consume configured owned item",
                    "bindings": {
                        "actor": {
                            "required": True,
                            "kinds": ["npc"],
                            "default": {"kind": "npc", "id": npc_id},
                        }
                    },
                    "preconditions": {
                        "all": [
                            {
                                "read": {
                                    "source": "entity",
                                    "binding": "actor",
                                    "field": "id",
                                },
                                "op": "eq",
                                "value": npc_id,
                            },
                            {
                                "read": {
                                    "source": "need",
                                    "binding": "actor",
                                    "key": option["need"],
                                },
                                "op": "gte",
                                "value": option["min_need"],
                            },
                            {
                                "read": {
                                    "source": "inventory",
                                    "binding": "actor",
                                    "item_id": option["item_id"],
                                },
                                "op": "gte",
                                "value": option["quantity"],
                            },
                        ]
                    },
                    "costs": [
                        {
                            "op": "inventory.adjust",
                            "binding": "actor",
                            "item_id": option["item_id"],
                            "delta": -float(option["quantity"]),
                            "reason": reason,
                        }
                    ],
                    "effects": [
                        {
                            "op": "need.adjust",
                            "binding": "actor",
                            "need": option["need"],
                            "delta": -float(option["relief"]),
                            "reason": reason,
                        }
                    ],
                    "planning_effects": {completion_key: True},
                    "base_utility": option["utility"],
                    "cost_hours": CONSUMPTION_MINUTES / 60,
                    "tags": ["item_management", "consumption", "npc"],
                    "metadata": self._metadata(
                        request_fingerprint,
                        option_rank=rank,
                        event_policy=True,
                        execution_policy_goal_id=goal_id,
                    ),
                }
                documents.append(
                    self.mechanisms.validate_operator_document(document)
                )

            existing = self._existing_retry_db(
                db,
                campaign_id,
                goal_id,
                operator_ids,
                affordance_ids,
                request_fingerprint,
                npc_id=npc_id,
                token=token,
                completion_key=completion_key,
                documents=documents,
            )
            if existing is not None:
                return existing

            for document in documents:
                self.mechanisms._save_operator_db(db, campaign_id, document)
            for rank, operator_id in enumerate(operator_ids):
                self.agency._save_affordance_db(
                    db,
                    campaign_id,
                    affordance_ids[rank],
                    operator_id,
                    source_kind="global",
                    visibility="private",
                    actor_kinds=["npc"],
                    bindings={"actor": {"kind": "npc", "id": npc_id}},
                    permission={"actor_keys": [f"npc:{npc_id}"]},
                    metadata=self._metadata(
                        request_fingerprint, option_rank=rank
                    ),
                )
            return self.agency._save_goal_db(
                db,
                campaign_id,
                goal_id,
                "npc",
                npc_id,
                {completion_key: True},
                description="Consume one explicitly configured owned item.",
                source_kind="item_management",
                source_id=token,
                visibility="private",
                metadata=self._metadata(request_fingerprint),
            )

    def request_consumption_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        request_id: str,
        npc_id: str,
        *,
        options: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Register an episode inside an already-owned world transaction.

        The recurring-policy scheduler calls this variant so policy state and
        the Agency/MOP records either commit together or roll back together.
        It intentionally reuses every validation and idempotency check from the
        public internal request method rather than maintaining a second writer.
        """

        return self.request_consumption(
            campaign_id,
            request_id,
            npc_id,
            options=options,
            _db=db,
        )
