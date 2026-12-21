"""Shared HTTP admission surface, constrained by canonical actor-safe contracts."""

from .public_action_providers import PUBLIC_ACTION_REGISTRY

PUBLIC_TURN_ALLOWED_CAPABILITIES = frozenset({
    "player.interact",
    "equipment.interact",
    "agency.affordance.execute",
    "actor.move",
    "space.route",
    "rules.check",
    "rules.attack",
    "rules.generic",
    "actor.condition",
    "actor.resources",
    "social.relationship.adjust",
    "npc.dialogue.context",
    "quest.update",
    "environment.interact",
    "economy.interact",
    "population.inspect",
    "world.advance",
    "combat.start",
    "combat.next",
    "combat.end",
    "progression.manage",
    "visual.cue",
}) | frozenset(provider.capability_id for provider in PUBLIC_ACTION_REGISTRY)

PUBLIC_TURN_ALIAS_TO_ACTION = {
    "ignite": "ignite",
    "extinguish": "extinguish",
    "douse": "douse",
    "market": "market",
    "shop": "market",
    "trade": "market",
    "buy": "buy",
    "sell": "sell",
    "quote": "quote",
    "barter": "barter",
}


PUBLIC_TURN_ALIAS_TO_CAPABILITY = {
    "equipment": "equipment.interact",
    "possessions": "player.possessions.interact",
    "storage": "player.possessions.interact",
    "construction": "player.construction.interact",
    "affordance": "agency.affordance.execute",
    "interact": "npc.dialogue.context",
    "talk": "npc.dialogue.context",
    "dialogue": "npc.dialogue.context",
    "move": "actor.move",
    "travel": "actor.move",
    "route": "space.route",
    "check": "rules.check",
    "attack": "rules.attack",
    "rules": "rules.generic",
    "condition": "actor.condition",
    "resources": "actor.resources",
    "relationship": "social.relationship.adjust",
    "quest": "quest.update",
    "environment": "environment.interact",
    "ignite": "environment.interact",
    "extinguish": "environment.interact",
    "douse": "environment.interact",
    "economy": "economy.interact",
    "institutions": "institutions.interact",
    "market": "economy.interact",
    "shop": "economy.interact",
    "trade": "economy.interact",
    "buy": "economy.interact",
    "sell": "economy.interact",
    "quote": "economy.interact",
    "barter": "economy.interact",
    "population": "population.inspect",
    "settlement": "population.inspect",
    "census": "population.inspect",
    "demography": "population.inspect",
    "community": "population.inspect",
    "advance_time": "world.advance",
    "combat_start": "combat.start",
    "combat_next": "combat.next",
    "combat_end": "combat.end",
    "progression": "progression.manage",
    "image": "visual.cue",
}


def available_public_capabilities_db(db, campaign_id: str) -> frozenset[str]:
    """Read the admitted capability surface without seeding or changing state.

    Newly registered defaults are enabled when absent from the persisted
    manifest (matching ``seed_defaults_db``). Existing disabled overrides win.
    This is contract availability only, never actor authorization or feasibility.
    Deferred imports avoid making the declaration modules depend on the router.
    """
    from .action_contracts import PUBLIC_ACTION_CAPABILITIES
    from .pbem import DIRECT_CONSEQUENCE_CAPABILITIES, LEGACY_UNSAFE_PUBLIC_CAPABILITIES

    admitted = (
        PUBLIC_TURN_ALLOWED_CAPABILITIES
        & PUBLIC_ACTION_CAPABILITIES
        - DIRECT_CONSEQUENCE_CAPABILITIES
        - LEGACY_UNSAFE_PUBLIC_CAPABILITIES
    )
    disabled = {
        row["capability_id"]
        for row in db.execute(
            "SELECT capability_id FROM we4_capability_manifests "
            "WHERE campaign_id=? AND enabled=0", (campaign_id,),
        )
    }
    return frozenset(admitted - disabled)


def public_action_discovery_db(db, campaign_id: str) -> dict:
    """Small, state-free entry index, independent of optional context panels."""
    from .action_contracts import validate_action
    from .public_action_registry import discovery_entry_actions

    available = available_public_capabilities_db(db, campaign_id)
    return {
        "version": "WE-ACTION-DISCOVERY-1.0",
        "entries": [
            {"capability": provider.capability_id,
             "parameters": validate_action(provider.capability_id, {"action": action})}
            for provider in PUBLIC_ACTION_REGISTRY
            if provider.capability_id in available
            for action in discovery_entry_actions(provider)
        ],
        "eligibility": "Contract entry points only; execution revalidates actor, state and resources.",
    }
