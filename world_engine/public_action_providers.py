"""Registered player-action providers consumed by the canonical turn pipeline.

This is the single opt-in declaration point for new public domain adapters.
Callbacks import their kernels lazily so the registry can be read by contracts,
reference resolution, time planning, and the router without import cycles.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .legacy_life_action_providers import (
    HOUSING_PROVIDER,
    INSTITUTIONS_PROVIDER,
    ORGANIZATIONS_PROVIDER,
    POSSESSIONS_PROVIDER,
    WILDERNESS_PROVIDER,
)
from .player_advancement import ADVANCEMENT_PROVIDER
from .player_business import BUSINESS_PROVIDER
from .player_companions import COMPANION_PROVIDER
from .player_farming import FARMING_PROVIDER
from .player_knowledge import KNOWLEDGE_PROVIDER
from .player_organization_civics import ORGANIZATION_CIVIC_PROVIDER
from .player_organization_warfare import ORGANIZATION_WARFARE_PROVIDER
from .organization_offices import ORGANIZATION_OFFICE_PROVIDER
from .public_action_registry import (
    DiscoveryProjection,
    PublicActionProvider,
    PublicActionRegistry,
)

Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ProviderContract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_default=True,
        allow_inf_nan=False,
    )


class _SurvivalStatus(_ProviderContract):
    action: Literal["status"]


class _SurvivalConsume(_ProviderContract):
    action: Literal["consume"]
    item_id: Identifier
    quantity: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


SurvivalContract = Annotated[
    _SurvivalStatus | _SurvivalConsume,
    Field(discriminator="action"),
]


class _JusticeRead(_ProviderContract):
    action: Literal["status", "options"]


class _JusticeCaseAction(_ProviderContract):
    action: Literal[
        "surrender",
        "comply",
        "negotiate",
        "attempt_escape",
        "attempt_conceal",
    ]
    case_id: Identifier


JusticeContract = Annotated[
    _JusticeRead | _JusticeCaseAction,
    Field(discriminator="action"),
]


class _CraftingOptions(_ProviderContract):
    action: Literal["options"]


class _CraftingCraft(_ProviderContract):
    action: Literal["craft"]
    recipe_id: Identifier


CraftingContract = Annotated[
    _CraftingOptions | _CraftingCraft,
    Field(discriminator="action"),
]


class _SocialOptions(_ProviderContract):
    action: Literal["options"]


class _SocialFamily(_ProviderContract):
    action: Literal["court", "marry", "separate", "form_household", "accept_dependent", "support_dependent"]
    npc_id: Identifier


class _SocialSuccession(_ProviderContract):
    action: Literal["retire", "continue_successor"]
    successor_id: Identifier


class _SocialAttempt(_ProviderContract):
    action: Literal["attempt"]
    npc_id: Identifier
    approach: Literal[
        "introduce",
        "persuade",
        "deceive",
        "intimidate",
        "reassure",
        "apologize",
        "insult",
        "ask_directions",
        "request_help",
        "negotiate",
        "joke",
        "reconcile",
    ]
    offer_id: Identifier | None = None
    topic: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ] | None = None


SocialContract = Annotated[
    _SocialOptions | _SocialAttempt | _SocialFamily | _SocialSuccession,
    Field(discriminator="action"),
]


class _ConstructionOptions(_ProviderContract):
    action: Literal["options"]


class _ConstructionQuote(_ProviderContract):
    action: Literal["quote"]
    right_id: Identifier
    blueprint_id: Identifier


class _ConstructionStart(_ProviderContract):
    action: Literal["start"]
    right_id: Identifier
    blueprint_id: Identifier
    quote_id: Identifier


class _ConstructionStatusOrWork(_ProviderContract):
    action: Literal["status", "work", "pause", "resume"]
    structure_id: Identifier


class _ConstructionMaintenance(_ProviderContract):
    action: Literal["repair", "renovate", "expand"]
    structure_id: Identifier
    quote_id: Identifier


ConstructionContract = Annotated[
    _ConstructionOptions | _ConstructionQuote | _ConstructionStart | _ConstructionStatusOrWork | _ConstructionMaintenance,
    Field(discriminator="action"),
]


class _DiscoveryRead(_ProviderContract):
    action: Literal["options", "journal", "search", "listen"]


class _DiscoveryActions(_ProviderContract):
    action: Literal["actions"]
    query: Annotated[str, StringConstraints(max_length=500)] = ""
    capability_id: Identifier | None = None
    limit: Annotated[int, Field(ge=1, le=16)] = 8


class _DiscoveryTarget(_ProviderContract):
    action: Literal["inspect", "read"]
    target_id: Identifier


DiscoveryContract = Annotated[
    _DiscoveryRead | _DiscoveryActions | _DiscoveryTarget,
    Field(discriminator="action"),
]


def _resolve_survival(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    if actor_kind != "character" or not actor_id:
        raise ValueError("survival action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        engine._get_character_db(db, campaign_id, actor_id)
        if canonical["action"] == "consume":
            from .player_survival import PlayerSurvivalKernel
            from .player_health import health_db

            kernel = PlayerSurvivalKernel(engine)
            item_id = canonical["item_id"]
            if kernel._visible_consumption_stock_db(db, campaign_id, actor_id, item_id) is None:
                raise ValueError("survival item is unavailable")
            effect = kernel._item_survival_metadata_db(db, campaign_id, item_id)
            if "treatment" in effect and (
                canonical["quantity"] != 1 or
                effect["treatment"] not in health_db(engine, db, campaign_id, actor_id).get("ailments", ())
            ):
                raise ValueError("survival item is unavailable")
    return canonical


def _quote_survival(
    _engine: Any,
    _campaign_id: str,
    _actor_kind: str,
    _actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    return 1 if parameters.get("action") == "consume" else 0


def _execute_survival(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_survival import PlayerSurvivalKernel

    values = dict(parameters)
    action = values.pop("action")
    execution_key = values.pop("_server_execution_key", None)
    kernel = PlayerSurvivalKernel(engine)
    if action == "status":
        return {
            "version": "WE-PLAYER-SURVIVAL-1.0",
            "action": "status",
            "survival": kernel.status_for_actor(
                campaign_id, actor_kind=actor_kind, actor_id=actor_id
            ),
        }
    if not isinstance(execution_key, str) or not execution_key:
        raise ValueError("survival mutation requires a server execution key")
    return {
        "version": "WE-PLAYER-SURVIVAL-1.0",
        "action": "consume",
        **kernel.consume_for_actor(
            campaign_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            item_id=values["item_id"],
            quantity=values["quantity"],
            operation_id=execution_key,
        ),
    }


def _project_survival(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
) -> dict[str, Any]:
    from .player_survival import PlayerSurvivalKernel

    return PlayerSurvivalKernel(engine).status_for_actor(
        campaign_id, actor_kind=actor_kind, actor_id=actor_id
    )


def _resolve_justice(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_justice import PlayerJusticeKernel

    if actor_kind != "character" or not actor_id:
        raise ValueError("justice action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        resolution = PlayerJusticeKernel(engine).validate_references_db(
            db, campaign_id, actor_id, canonical
        )
    if resolution.get("available") is not True:
        raise ValueError("justice case is unavailable")
    return canonical


def _quote_justice(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    from .player_justice import PlayerJusticeKernel

    quote = PlayerJusticeKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )
    return int(quote["duration_minutes"])


def _execute_justice(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_justice import PlayerJusticeKernel

    return PlayerJusticeKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_justice(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
) -> dict[str, Any]:
    from .player_justice import PlayerJusticeKernel

    if actor_kind != "character":
        raise ValueError("justice projection requires a character")
    return PlayerJusticeKernel(engine).status(campaign_id, actor_id=actor_id)


def _resolve_crafting(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_crafting import PlayerCraftingKernel

    if actor_kind != "character" or not actor_id:
        raise ValueError("crafting action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerCraftingKernel(engine).validate_references_db(
            db, campaign_id, actor_id, canonical
        )
    return canonical


def _quote_crafting(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    from .player_crafting import PlayerCraftingKernel

    return PlayerCraftingKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )


def _execute_crafting(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_crafting import PlayerCraftingKernel

    return PlayerCraftingKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_crafting(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
) -> dict[str, Any]:
    from .player_crafting import PlayerCraftingKernel

    if actor_kind != "character":
        raise ValueError("crafting projection requires a character")
    return PlayerCraftingKernel(engine).options_for_actor(campaign_id, actor_id)


def _resolve_social(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_social import PlayerSocialKernel

    if actor_kind != "character" or not actor_id:
        raise ValueError("social action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerSocialKernel(engine).validate_references_db(
            db, campaign_id, actor_id, canonical
        )
    return canonical


def _quote_social(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    from .player_social import PlayerSocialKernel

    return PlayerSocialKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_social(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_social import PlayerSocialKernel

    return PlayerSocialKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_social(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
) -> dict[str, Any]:
    from .player_social import PlayerSocialKernel

    if actor_kind != "character":
        raise ValueError("social projection requires a character")
    return PlayerSocialKernel(engine).options_for_actor(campaign_id, actor_id)


def _resolve_construction(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_construction import PlayerConstructionKernel

    if actor_kind != "character" or not actor_id:
        raise ValueError("construction action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerConstructionKernel(engine).validate_references_db(
            db, campaign_id, actor_id, canonical
        )
    return canonical


def _quote_construction(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    from .player_construction import PlayerConstructionKernel

    return PlayerConstructionKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_construction(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_construction import PlayerConstructionKernel

    return PlayerConstructionKernel(engine).dispatch(
        campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters
    )


def _project_construction(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str
) -> dict[str, Any]:
    from .player_construction import PlayerConstructionKernel

    if actor_kind != "character":
        raise ValueError("construction projection requires a character")
    return PlayerConstructionKernel(engine).options_for_actor(campaign_id, actor_id)


def _resolve_discovery(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_discovery import PlayerDiscoveryKernel

    if actor_kind != "character" or not actor_id:
        raise ValueError("discovery target is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerDiscoveryKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical)
    return canonical


def _quote_discovery(
    engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any],
) -> int:
    from .player_discovery import PlayerDiscoveryKernel

    return int(PlayerDiscoveryKernel(engine).quote_duration(campaign_id, actor_id, parameters)["duration_minutes"])


def _execute_discovery(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any],
) -> dict[str, Any]:
    from .player_discovery import PlayerDiscoveryKernel

    return PlayerDiscoveryKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_discovery(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    from .action_references import _active_actor_combat_ids_db

    if actor_kind == "character":
        with engine._db() as db:
            active_combat = _active_actor_combat_ids_db(engine, db, campaign_id, actor_id)
        if active_combat:
            return _execute_discovery(engine, campaign_id, actor_kind, actor_id, {
                "action": "actions", "capability_id": "combat.next", "limit": 8,
            })
    return _execute_discovery(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


def _survival_time_recovery_receipt_exists(
    db: Any, campaign_id: str, actor_id: str, execution_key: str, action_result: Mapping[str, Any],
) -> bool:
    if action_result.get("action") != "consume":
        return False
    return db.execute(
        """SELECT 1 FROM player_survival_operations
           WHERE campaign_id=? AND character_id=? AND operation_id=? AND operation_type='consume'""",
        (campaign_id, actor_id, execution_key),
    ).fetchone() is not None


def _justice_time_recovery_receipt_exists(
    db: Any, campaign_id: str, actor_id: str, execution_key: str, action_result: Mapping[str, Any],
) -> bool:
    action = str(action_result.get("action") or "")
    operation = "negotiate_public" if action == "negotiate" else action
    if operation not in {
        "surrender", "comply", "attempt_escape", "attempt_conceal", "negotiate_public",
    }:
        return False
    return db.execute(
        """SELECT 1 FROM justice_action_receipts
           WHERE campaign_id=? AND actor_kind='character' AND actor_id=?
             AND request_key=? AND operation=?""",
        (campaign_id, actor_id, execution_key, operation),
    ).fetchone() is not None


def _crafting_time_recovery_receipt_exists(
    db: Any, campaign_id: str, actor_id: str, execution_key: str, action_result: Mapping[str, Any],
) -> bool:
    if action_result.get("action") != "craft":
        return False
    return db.execute(
        """SELECT 1 FROM economy_transactions
           WHERE campaign_id=? AND actor_kind='character' AND actor_id=?
             AND tx_key=? AND kind='player_crafting'""",
        (campaign_id, actor_id, execution_key),
    ).fetchone() is not None


def _social_time_recovery_receipt_exists(
    db: Any, campaign_id: str, actor_id: str, execution_key: str, action_result: Mapping[str, Any],
) -> bool:
    from .households import FAMILY_ACTIONS
    if action_result.get("action") not in FAMILY_ACTIONS | {"attempt"}:
        return False
    return db.execute(
        """SELECT 1 FROM player_social_operations
           WHERE campaign_id=? AND character_id=? AND operation_id=?""",
        (campaign_id, actor_id, execution_key),
    ).fetchone() is not None


SURVIVAL_PROVIDER = PublicActionProvider(
    capability_id="player.survival.interact",
    version="5.7.0",
    domain="survival_environment",
    mode="SIMULATED",
    contract_type=SurvivalContract,
    reference_resolver_name="player.survival.resolve",
    time_quote_name="player.survival.quote",
    executor_name="player.survival.execute",
    context_projection_name="player.survival.project",
    reference_resolver=_resolve_survival,
    time_quote=_quote_survival,
    time_recovery_receipt_exists=_survival_time_recovery_receipt_exists,
    executor=_execute_survival,
    context_projector=_project_survival,
    discovery=DiscoveryProjection(
        description="Inspect survival and health or consume owned food, drink or a treatment supply.",
        discovery="Use status first. Consume one matching treatment unit for a current ailment. Use only owned item IDs.",
        projection="Return only the controlled character's need levels and the consumed item result.",
        time="status takes zero minutes; consume advances exactly one router-owned minute",
    ),
    combat_availability="unavailable",
    time_application="router",
    context_tiers=("HOT", "WARM"),
    priority=894,
    write_domains=("characters", "events", "inventories", "player_survival", "world_time"),
)


JUSTICE_PROVIDER = PublicActionProvider(
    capability_id="player.justice.interact",
    version="5.7.0",
    domain="crime_justice",
    mode="SIMULATED",
    contract_type=JusticeContract,
    reference_resolver_name="player.justice.resolve",
    time_quote_name="player.justice.quote",
    executor_name="player.justice.execute",
    context_projection_name="player.justice.project",
    reference_resolver=_resolve_justice,
    time_quote=_quote_justice,
    time_recovery_receipt_exists=_justice_time_recovery_receipt_exists,
    executor=_execute_justice,
    context_projector=_project_justice,
    discovery=DiscoveryProjection(
        description="Inspect and respond to the controlled character's authoritative justice cases.",
        discovery="Use options first and submit only an exact actor-owned actionable case ID.",
        projection="Return only the controlled character's cases, custody state, and server-authored disposition.",
        time="status and options take zero minutes; surrender, comply, escape and conceal take 5 minutes; negotiation takes 10",
    ),
    combat_availability="unavailable",
    time_application="router",
    context_tiers=("HOT", "WARM"),
    priority=894,
    write_domains=(
        "characters",
        "events",
        "justice_cases",
        "justice_custody",
        "owner_balances",
        "world_time",
    ),
)


CRAFTING_PROVIDER = PublicActionProvider(
    capability_id="player.crafting.interact",
    version="5.7.0",
    domain="economy_crafting",
    mode="SIMULATED",
    contract_type=CraftingContract,
    reference_resolver_name="player.crafting.resolve",
    time_quote_name="player.crafting.quote",
    executor_name="player.crafting.execute",
    context_projection_name="player.crafting.project",
    reference_resolver=_resolve_crafting,
    time_quote=_quote_crafting,
    time_recovery_receipt_exists=_crafting_time_recovery_receipt_exists,
    executor=_execute_crafting,
    context_projector=_project_crafting,
    discovery=DiscoveryProjection(
        description="Inspect player-craftable recipes or craft exactly one authored batch.",
        discovery="Use options first and submit only an exact available recipe ID; recipe inputs, output, and duration are server-authored.",
        projection="Return only explicitly player-craftable recipes, their public item names, exact inputs/output, duration, and current availability.",
        time="options takes zero minutes; craft advances the recipe's exact router-owned duration, from one to 1,440 minutes",
    ),
    combat_availability="unavailable",
    time_application="router",
    context_tiers=("HOT", "WARM"),
    priority=893,
    write_domains=("characters", "economy_transactions", "events", "inventories", "world_time"),
)


SOCIAL_PROVIDER = PublicActionProvider(
    capability_id="player.social.interact",
    version="5.7.0",
    domain="social_relationships",
    mode="SIMULATED",
    contract_type=SocialContract,
    reference_resolver_name="player.social.resolve",
    time_quote_name="player.social.quote",
    executor_name="player.social.execute",
    context_projection_name="player.social.project",
    reference_resolver=_resolve_social,
    time_quote=_quote_social,
    time_recovery_receipt_exists=_social_time_recovery_receipt_exists,
    executor=_execute_social,
    context_projector=_project_social,
    discovery=DiscoveryProjection(
        description="Speak with local NPCs, build relationships and consenting households, or continue as an agreed successor.",
        discovery="Use options for local NPC choices and exact offer IDs. The server determines terms, difficulty, and outcome.",
        projection="Return local relationship and reputation bands, exact social options, and outcomes authorized for the controlled character.",
        time="Options and succession take zero minutes. Each social or family interaction takes five minutes.",
    ),
    combat_availability="unavailable",
    time_application="router",
    context_tiers=("HOT", "WARM"),
    priority=895,
    write_domains=("characters", "events", "relationships", "relationship_events", "player_social_reputation", "inventories",
                   "owner_balances", "personal_accounts", "player_household_members", "player_successions", "save_slots",
                   "player_possession_claims", "player_possession_provenance", "player_social_operations", "world_time"),
)


CONSTRUCTION_PROVIDER = PublicActionProvider(
    capability_id="player.construction.interact",
    version="5.7.0",
    domain="construction",
    mode="SIMULATED",
    contract_type=ConstructionContract,
    reference_resolver_name="player.construction.resolve",
    time_quote_name="player.construction.quote",
    executor_name="player.construction.execute",
    context_projection_name="player.construction.project",
    reference_resolver=_resolve_construction,
    time_quote=_quote_construction,
    executor=_execute_construction,
    context_projector=_project_construction,
    discovery=DiscoveryProjection(
        description="Build and maintain a character-owned physical structure using server-quoted costs.",
        discovery="Start with a returned right, blueprint and quote. For an existing structure, use its returned pause, resume or maintenance controls and their quote IDs where required.",
        projection="Return owned local rights, structures and available management controls with their costs and durations.",
        time="Starting, pausing and resuming take zero minutes. Work uses one bounded interruptible session. Maintenance uses its quoted duration.",
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=892,
    write_domains=("activities", "characters", "events", "inventories", "ownership", "owner_balances", "politics_commitments",
                   "politics_projects", "player_construction_management_commands", "spatial", "town_services", "world_time"),
)


DISCOVERY_PROVIDER = PublicActionProvider(
    capability_id="player.discovery.interact",
    version="1.1.0",
    domain="actor_scoped_discovery",
    mode="SIMULATED",
    contract_type=DiscoveryContract,
    reference_resolver_name="player.discovery.resolve",
    time_quote_name="player.discovery.quote",
    executor_name="player.discovery.execute",
    context_projection_name="player.discovery.project",
    reference_resolver=_resolve_discovery,
    time_quote=_quote_discovery,
    executor=_execute_discovery,
    context_projector=_project_discovery,
    discovery=DiscoveryProjection(
        description="Discover player-safe actions and local details.",
        discovery="Actions returns bounded suggestions and domain entry calls; optionally select capability_id. Options lists visible targets; search/listen acquire findings.",
        projection="Return actor-scoped public options and journal records; private targets and raw scene data are never projected.",
        time="actions, options, journal, inspect, and read take zero minutes; search takes 10 provider-owned minutes and listen takes 5.",
    ),
    # The kernel admits only the read-only actions branch during combat;
    # other discovery verbs retain their actor/combat reference checks.
    combat_availability="available",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=894,
    write_domains=("player_discovery_records", "player_discovery_executions", "we4_beliefs", "knowledge_claims", "events", "world_time"),
    metadata={"discovery_entry_actions": ("actions",)},
)


PUBLIC_ACTION_REGISTRY = PublicActionRegistry((
    ADVANCEMENT_PROVIDER,
    BUSINESS_PROVIDER,
    COMPANION_PROVIDER,
    FARMING_PROVIDER,
    KNOWLEDGE_PROVIDER,
    CONSTRUCTION_PROVIDER,
    CRAFTING_PROVIDER,
    DISCOVERY_PROVIDER,
    HOUSING_PROVIDER,
    INSTITUTIONS_PROVIDER,
    JUSTICE_PROVIDER,
    ORGANIZATION_CIVIC_PROVIDER,
    ORGANIZATION_OFFICE_PROVIDER,
    ORGANIZATION_WARFARE_PROVIDER,
    ORGANIZATIONS_PROVIDER,
    POSSESSIONS_PROVIDER,
    SOCIAL_PROVIDER,
    SURVIVAL_PROVIDER,
    WILDERNESS_PROVIDER,
))


__all__ = [
    "ADVANCEMENT_PROVIDER",
    "CONSTRUCTION_PROVIDER",
    "CRAFTING_PROVIDER",
    "DISCOVERY_PROVIDER",
    "HOUSING_PROVIDER",
    "INSTITUTIONS_PROVIDER",
    "JUSTICE_PROVIDER",
    "KNOWLEDGE_PROVIDER",
    "ORGANIZATIONS_PROVIDER",
    "ORGANIZATION_CIVIC_PROVIDER",
    "ORGANIZATION_OFFICE_PROVIDER",
    "ORGANIZATION_WARFARE_PROVIDER",
    "POSSESSIONS_PROVIDER",
    "PUBLIC_ACTION_REGISTRY",
    "SOCIAL_PROVIDER",
    "SURVIVAL_PROVIDER",
    "WILDERNESS_PROVIDER",
    "ConstructionContract",
    "CraftingContract",
    "DiscoveryContract",
    "JusticeContract",
    "SocialContract",
    "SurvivalContract",
]
