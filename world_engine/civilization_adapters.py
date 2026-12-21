"""Exclusive wrapper routing for additive civilization decision adapters."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any


class CivilizationRoutingAdapter:
    """Route one scope without changing its persisted domain or policy object."""

    _WRAPPERS = frozenset({"infrastructure", "expansion", "polity"})

    def __init__(self, engine: Any, domain: str):
        if domain not in {"settlement", "strategy"}:
            raise ValueError("civilization routing supports settlement or strategy")
        self.e = engine
        self.domain = domain

    def _target(self, scope: Mapping[str, Any]):
        if not isinstance(scope, Mapping):
            raise TypeError("civilization routed scope must be an object")
        policy = scope.get("policy")
        if not isinstance(policy, Mapping):
            raise TypeError("civilization routed policy must be an object")
        wrappers = set(policy) & self._WRAPPERS
        if not wrappers:
            if self.domain == "settlement":
                from .settlement_planning import SettlementPlanningKernel

                return SettlementPlanningKernel(self.e), dict(scope)
            from .civilization_society import CivilizationSocietyKernel

            return CivilizationSocietyKernel(self.e), dict(scope)
        if len(wrappers) != 1 or set(policy) != wrappers:
            raise ValueError(
                "civilization wrapper policy cannot mix adapters or legacy fields"
            )
        wrapper = next(iter(wrappers))
        expected = {"infrastructure", "expansion"} if self.domain == "settlement" else {"polity"}
        if wrapper not in expected:
            raise ValueError("civilization wrapper is incompatible with scope domain")
        inner = policy[wrapper]
        if not isinstance(inner, Mapping):
            raise TypeError("civilization wrapper value must be an object")
        routed = dict(scope)
        routed["policy"] = copy.deepcopy(dict(inner))
        if wrapper == "expansion":
            from .civilization_expansion import CivilizationExpansionKernel

            return CivilizationExpansionKernel(self.e), routed
        if wrapper == "infrastructure":
            from .civilization_infrastructure import CivilizationInfrastructureKernel

            return CivilizationInfrastructureKernel(self.e), routed
        from .civilization_polities import CivilizationPolityKernel

        return CivilizationPolityKernel(self.e), routed

    def propose_db(self, db, campaign_id: str, scope: Mapping[str, Any], when):
        target, routed = self._target(scope)
        return target.propose_db(db, campaign_id, routed, when)

    def execute_db(
        self,
        db,
        campaign_id: str,
        scope: Mapping[str, Any],
        candidate: Mapping[str, Any],
        *,
        revision: int,
        when,
        decision_key: str,
        emit=None,
    ):
        target, routed = self._target(scope)
        return target.execute_db(
            db,
            campaign_id,
            routed,
            candidate,
            revision=revision,
            when=when,
            decision_key=decision_key,
            emit=emit,
        )
