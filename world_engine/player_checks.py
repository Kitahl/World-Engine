from __future__ import annotations

"""Server-owned preparation for public, actor-derived checks.

This module deliberately prepares the canonical inputs consumed by the existing
``rules.check`` provider.  It neither rolls dice nor creates a rules ledger.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .rules import RulesKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


SKILL_TO_ABILITY = {
    "acrobatics": "dex",
    "animal_handling": "wis",
    "arcana": "int",
    "athletics": "str",
    "deception": "cha",
    "history": "int",
    "insight": "wis",
    "intimidation": "cha",
    "investigation": "int",
    "medicine": "wis",
    "nature": "int",
    "perception": "wis",
    "performance": "cha",
    "persuasion": "cha",
    "religion": "int",
    "sleight_of_hand": "dex",
    "stealth": "dex",
    "survival": "wis",
}
ABILITY_KEYS = frozenset({"str", "dex", "con", "int", "wis", "cha"})

# FPC bands are server policy constants, never caller-selected DCs.
FPC_DC = {"mild": 15, "severe": 22, "world_break": 30}
FPC_SEVERITY_ALIASES = {
    "minor": "mild",
    "major": "severe",
    "world": "world_break",
    "world_narrative_break": "world_break",
}


def _norm_token(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


@dataclass(frozen=True)
class PlayerCheckPreparation:
    """Allow/deny data for a canonical check before provider execution."""

    decision: str
    code: str
    challengeable: bool
    effective_parameters: dict[str, Any]
    audit: dict[str, Any]

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


def _allow(
    code: str,
    effective_parameters: dict[str, Any],
    **audit: Any,
) -> PlayerCheckPreparation:
    return PlayerCheckPreparation(
        "allow", code, False, dict(effective_parameters), dict(audit)
    )


def _deny(
    code: str,
    parameters: dict[str, Any],
    *,
    challengeable: bool = False,
    **audit: Any,
) -> PlayerCheckPreparation:
    return PlayerCheckPreparation(
        "deny", code, challengeable, dict(parameters), dict(audit)
    )


def _rules_profile(
    engine: WorldEngine, campaign_id: str, actor_id: str
) -> dict[str, Any]:
    try:
        return RulesKernel(engine).get_actor_rules(campaign_id, "character", actor_id)
    except (KeyError, ValueError):
        return {"profile": {}, "objects": [], "resources": [], "effects": []}


def _check_modifier(
    engine: WorldEngine,
    campaign_id: str,
    actor_id: str,
    *,
    ability: str,
    skill: str | None = None,
) -> tuple[int, dict[str, Any]]:
    actor = engine.get_character(campaign_id, actor_id)
    ability = _norm_token(ability)
    if ability not in ABILITY_KEYS:
        raise ValueError("invalid ability")
    abilities = actor.get("abilities") if isinstance(actor.get("abilities"), dict) else {}
    ability_mod = int(abilities.get(ability, 0) or 0)
    prof = int(actor.get("proficiency_bonus", 2) or 0)
    rules = _rules_profile(engine, campaign_id, actor_id)
    profile = rules.get("profile") if isinstance(rules.get("profile"), dict) else {}
    proficiencies = {_norm_token(x) for x in (profile.get("skill_proficiencies") or [])}
    metadata = profile.get("metadata") if isinstance(profile.get("metadata"), dict) else {}
    expertise = {
        _norm_token(x)
        for key in ("expertise", "skill_expertise", "expertise_skills")
        for x in (metadata.get(key) or [])
        if isinstance(metadata.get(key) or [], (list, tuple, set))
    }
    skill_token = _norm_token(skill) if skill else None
    proficient = bool(skill_token and skill_token in proficiencies)
    expert = bool(skill_token and skill_token in expertise)
    multiplier = 2 if expert else (1 if proficient else 0)
    modifier = ability_mod + prof * multiplier
    return modifier, {
        "basis": "authoritative_actor_state",
        "ability": ability,
        "skill": skill_token,
        "ability_modifier": ability_mod,
        "proficiency_bonus": prof,
        "proficient": proficient,
        "expertise": expert,
        "computed_modifier": modifier,
    }


def prepare_player_check(
    engine: WorldEngine,
    campaign_id: str,
    actor_id: str,
    parameters: dict[str, Any],
) -> PlayerCheckPreparation:
    """Derive a check from actor and RulesKernel state without executing it.

    Callers must pass canonical ``rules.check`` parameters.  The public action
    schema rejects caller-selected modifiers before this domain adapter runs.
    """

    p = dict(parameters)
    fpc = p.get("pbem_fpc")
    if fpc:
        spec = dict(fpc) if isinstance(fpc, dict) else {}
        severity = _norm_token(spec.get("severity") or p.get("severity") or "severe")
        severity = FPC_SEVERITY_ALIASES.get(severity, severity)
        if severity not in FPC_DC:
            return _deny("PBEM_FPC_SEVERITY_INVALID", p)
        skill = _norm_token(spec.get("skill") or p.get("skill")) or None
        ability = _norm_token(spec.get("ability") or p.get("ability")) or None
        if skill:
            mapped = SKILL_TO_ABILITY.get(skill)
            if mapped is None:
                return _deny("PBEM_FPC_SKILL_INVALID", p)
            if ability and ability != mapped:
                return _deny("PBEM_FPC_ABILITY_SKILL_MISMATCH", p)
            ability = mapped
        if not ability or ability not in ABILITY_KEYS:
            return _deny("PBEM_FPC_CHECK_BASIS_REQUIRED", p, challengeable=True)
        try:
            modifier, basis = _check_modifier(
                engine, campaign_id, actor_id, ability=ability, skill=skill
            )
        except (TypeError, ValueError):
            return _deny("PBEM_FPC_ACTOR_CHECK_STATE_INVALID", p)
        return _allow(
            "PBEM_FPC_CHECK_AUTHORIZED",
            {"modifier": modifier, "dc": FPC_DC[severity], "mode": "normal"},
            fpc=True,
            severity=severity,
            dc=FPC_DC[severity],
            outcome_scope="constrained_only",
            **basis,
        )

    skill = _norm_token(p.get("skill")) or None
    ability = _norm_token(p.get("ability")) or None
    if skill or ability:
        if skill:
            mapped = SKILL_TO_ABILITY.get(skill)
            if mapped is None:
                return _deny("PBEM_CHECK_SKILL_INVALID", p)
            if ability and ability != mapped:
                return _deny("PBEM_CHECK_ABILITY_SKILL_MISMATCH", p)
            ability = mapped
        if not ability or ability not in ABILITY_KEYS:
            return _deny("PBEM_CHECK_BASIS_REQUIRED", p)
        try:
            modifier, basis = _check_modifier(
                engine, campaign_id, actor_id, ability=ability, skill=skill
            )
            dc = int(p.get("dc", 10))
        except (TypeError, ValueError):
            return _deny("PBEM_CHECK_NUMERIC_INPUT_INVALID", p)
        if not 1 <= dc <= 30:
            return _deny("PBEM_CHECK_DC_OUT_OF_PUBLIC_RANGE", p)
        return _allow(
            "PBEM_ACTOR_CHECK_AUTHORIZED",
            {"modifier": modifier, "dc": dc, "mode": p.get("mode", "normal")},
            **basis,
            dc=dc,
        )

    # Compatibility for direct pre-schema callers remains behaviorally identical
    # to PBEM 2.2.  Canonical public ``rules.check`` validation rejects this
    # caller-selected modifier branch before the adapter runs.
    if "modifier" not in p or "dc" not in p:
        return _deny("PBEM_CHECK_BASIS_REQUIRED", p, challengeable=True)
    try:
        supplied_modifier = int(p["modifier"])
        dc = int(p["dc"])
    except (TypeError, ValueError):
        return _deny("PBEM_CHECK_NUMERIC_INPUT_INVALID", p)
    if not 1 <= dc <= 30:
        return _deny("PBEM_CHECK_DC_OUT_OF_PUBLIC_RANGE", p)
    actor = engine.get_character(campaign_id, actor_id)
    abilities = actor.get("abilities") if isinstance(actor.get("abilities"), dict) else {}
    max_ability = max(
        [int(value) for value in abilities.values() if isinstance(value, (int, float))]
        or [0]
    )
    prof = int(actor.get("proficiency_bonus", 2) or 0)
    rules = _rules_profile(engine, campaign_id, actor_id)
    profile = rules.get("profile") if isinstance(rules.get("profile"), dict) else {}
    metadata = profile.get("metadata") if isinstance(profile.get("metadata"), dict) else {}
    explicit_bonus = int(metadata.get("pbem_check_bonus_cap", 0) or 0)
    upper = max_ability + (2 * max(0, prof)) + max(0, explicit_bonus)
    if supplied_modifier > upper:
        return _deny(
            "PBEM_CHECK_MODIFIER_EXCEEDS_ACTOR_ENVELOPE",
            p,
            supplied_modifier=supplied_modifier,
            actor_modifier_upper_bound=upper,
        )
    return _allow(
        "PBEM_LEGACY_NUMERIC_CHECK_ALLOWED",
        {"modifier": supplied_modifier, "dc": dc, "mode": p.get("mode", "normal")},
        legacy_numeric_check=True,
        actor_modifier_upper_bound=upper,
    )
