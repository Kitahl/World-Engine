"""Registry descriptors for existing actor-bound life actions.

These descriptors deliberately remain outside ``public_action_providers`` until
the router migration opts them in.  Each callback is a thin delegation to the
already-authoritative kernel: no timing, idempotency, reference policy, or
gameplay outcome is reimplemented here.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .public_action_registry import (
    DiscoveryProjection,
    PublicActionProvider,
    PublicActionRegistry,
)

Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ContractModel(BaseModel):
    """The canonical strict public-action model policy."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_default=True,
        allow_inf_nan=False,
    )


# Keep these branch names and field annotations aligned with action_contracts.
# Their generated schema is deliberately compared against that authoritative
# surface in focused tests before this module is eligible for registration.
class _PlayerOptions(_ContractModel):
    action: Literal["options"]


class _WildernessObserve(_ContractModel):
    action: Literal["options", "observe", "observe_wildlife"]


class _WildernessForage(_ContractModel):
    action: Literal["forage"]
    discovery_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _WildernessHarvest(_ContractModel):
    action: Literal["harvest"]
    discovery_id: Identifier
    method: Literal["forage", "log", "mine", "quarry", "excavate", "hunt", "fish", "trap"]
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _WildernessMethodAction(_ContractModel):
    """Named player verbs with server-fixed harvest methods.

    The client chooses a previously observed finite resource target, never an
    NPC or caller-authored outcome.  The kernel rechecks that the node
    advertises this exact method after its provider-owned time advance.
    """

    action: Literal["hunt", "fish", "trap"]
    discovery_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _WildlifeApproach(_ContractModel):
    action: Literal["approach_wildlife"]
    npc_id: Identifier


class _HabitatWork(_ContractModel):
    action: Literal["protect_habitat", "damage_habitat"]
    resource_id: Identifier


class _AnimalCare(_ContractModel):
    action: Literal["tame_animal", "feed_animal", "train_animal", "collect_animal_product"]
    npc_id: Identifier


class _AnimalHouse(_ContractModel):
    action: Literal["house_animal"]
    npc_id: Identifier
    resource_id: Identifier


class _AnimalBreed(_ContractModel):
    action: Literal["breed_animals"]
    npc_id: Identifier
    mate_id: Identifier


class _MaintainPasture(_ContractModel):
    action: Literal["maintain_pasture"]
    resource_id: Identifier


class _CreatureAction(_ContractModel):
    action: Literal["creature"]
    behavior: Literal[
        "drink", "eat", "forage", "carry", "cache", "recover", "rest", "shelter",
        "flee", "defend", "mark", "follow_scent", "explore", "bond", "withdraw",
        "join_pack", "leave_pack", "mate", "nurse", "seek_care", "stop_travel",
    ]


WildernessInteractContract = Annotated[
    _WildernessObserve | _WildernessForage | _WildernessHarvest | _WildernessMethodAction
    | _WildlifeApproach | _HabitatWork | _AnimalCare | _AnimalHouse | _AnimalBreed | _MaintainPasture
    | _CreatureAction,
    Field(discriminator="action"),
]


class _HousingQuote(_ContractModel):
    action: Literal["quote"]
    right_id: Identifier
    blueprint_id: Identifier


class _HousingStart(_ContractModel):
    action: Literal["start"]
    right_id: Identifier
    blueprint_id: Identifier
    quote_id: Identifier


class _HousingProperty(_ContractModel):
    action: Literal["status", "work", "occupy", "vacate"]
    property_id: Identifier


HousingInteractContract = Annotated[
    _PlayerOptions | _HousingQuote | _HousingStart | _HousingProperty,
    Field(discriminator="action"),
]


class _PossessionsRead(_ContractModel):
    action: Literal["options", "status"]


class _PossessionsStore(_ContractModel):
    action: Literal["store", "retrieve"]
    storage_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _PossessionsRent(_ContractModel):
    action: Literal["rent"]
    storage_id: Identifier


class _PossessionsCounterparty(_ContractModel):
    action: Literal["gift", "lend", "reclaim", "restitute"]
    npc_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _PossessionsMark(_ContractModel):
    action: Literal["mark"]
    storage_id: Identifier
    item_id: Identifier
    state: Literal["shared", "lost", "abandoned"]


class _PossessionsDispatch(_ContractModel):
    action: Literal["dispatch"]
    service_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)]


class _PossessionsShipmentStatus(_ContractModel):
    action: Literal["shipment_status"]
    shipment_id: Identifier


PossessionsInteractContract = Annotated[
    _PossessionsRead | _PossessionsStore | _PossessionsRent
    | _PossessionsCounterparty | _PossessionsMark | _PossessionsDispatch
    | _PossessionsShipmentStatus,
    Field(discriminator="action"),
]


class _OrganizationForm(_ContractModel):
    action: Literal["form"]
    name: Annotated[str, StringConstraints(
        min_length=1, max_length=120,
        pattern=r"^[^\x00-\x1f]*[^\s\x00-\x1f][^\x00-\x1f]*$",
    )]
    purpose: Annotated[str, StringConstraints(
        min_length=1, max_length=500,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]*[^\s\x00-\x1f][^\x00-\x08\x0b\x0c\x0e-\x1f]*$",
    )]


class _OrganizationInvite(_ContractModel):
    action: Literal["invite"]
    faction_id: Identifier
    npc_id: Identifier


class _OrganizationJoin(_ContractModel):
    action: Literal["join"]
    faction_id: Identifier


class _OrganizationRole(_ContractModel):
    action: Literal["create_role"]
    faction_id: Identifier
    role_id: Identifier
    title: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    rank: Annotated[int, Field(ge=0, le=100)] = 0
    succession_enabled: bool = False


class _OrganizationAssignRole(_ContractModel):
    action: Literal["assign_role"]
    faction_id: Identifier
    role_id: Identifier
    npc_id: Identifier


class _OrganizationRules(_ContractModel):
    action: Literal["set_rules"]
    faction_id: Identifier
    rules: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=200)]], Field(max_length=20)]


class _OrganizationStepDown(_ContractModel):
    action: Literal["step_down"]
    faction_id: Identifier
    npc_id: Identifier


class _OrganizationObjectiveOptions(_ContractModel):
    action: Literal["objective_options"]
    faction_id: Identifier
    role_id: Identifier


class _OrganizationObjectiveStatus(_ContractModel):
    action: Literal["objective_status"]
    faction_id: Identifier


class _OrganizationDelegateObjective(_ContractModel):
    action: Literal["delegate_objective"]
    faction_id: Identifier
    role_id: Identifier
    objective_option_id: Annotated[
        str,
        StringConstraints(
            min_length=1,
            max_length=100,
            pattern=r"^(seek_paid_work|publish_institution_mission:[A-Za-z0-9_.:-]+)$",
        ),
    ]


class _OrganizationWithdrawObjective(_ContractModel):
    action: Literal["withdraw_objective"]
    faction_id: Identifier
    objective_id: Identifier


class _OrganizationMemberAction(_ContractModel):
    action: Literal["members", "leave", "disband", "hold_meeting", "hold_ceremony", "hold_performance", "hold_festival"]
    faction_id: Identifier


class _OrganizationResourceStatus(_ContractModel):
    action: Literal["resource_status"]
    faction_id: Identifier


class _OrganizationResourcePolicy(_ContractModel):
    action: Literal["set_resource_policy"]
    faction_id: Identifier
    currency_key: Identifier
    max_money_contribution: Annotated[float, Field(gt=0, le=1_000_000_000)]
    max_item_contribution_qty: Annotated[float, Field(gt=0, le=1_000_000)]
    max_labor_minutes: Annotated[float, Field(gt=0, le=1_440)]
    max_money_benefit: Annotated[float, Field(gt=0, le=1_000_000_000)]
    max_item_benefit_qty: Annotated[float, Field(gt=0, le=1_000_000)]


class _OrganizationContributeMoney(_ContractModel):
    action: Literal["contribute_money"]
    faction_id: Identifier
    currency_key: Identifier
    amount: Annotated[float, Field(gt=0, le=1_000_000_000)]


class _OrganizationContributeItem(_ContractModel):
    action: Literal["contribute_item"]
    faction_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)]


class _OrganizationContributeLabor(_ContractModel):
    action: Literal["contribute_labor"]
    faction_id: Identifier
    minutes: Annotated[int, Field(ge=1, le=1_440)]


class _OrganizationGrantMoney(_ContractModel):
    action: Literal["grant_money"]
    faction_id: Identifier
    member_id: Identifier
    currency_key: Identifier
    amount: Annotated[float, Field(gt=0, le=1_000_000_000)]


class _OrganizationGrantItem(_ContractModel):
    action: Literal["grant_item"]
    faction_id: Identifier
    member_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)]


class _OrganizationSupplyStatus(_ContractModel):
    action: Literal["supply_status"]
    faction_id: Identifier


class _OrganizationSupplyControl(_ContractModel):
    action: Literal["supply_pause", "supply_resume"]
    faction_id: Identifier
    target_id: Identifier


OrganizationInteractContract = Annotated[
    _PlayerOptions | _OrganizationForm | _OrganizationInvite | _OrganizationJoin
    | _OrganizationRole | _OrganizationAssignRole | _OrganizationRules
    | _OrganizationStepDown | _OrganizationObjectiveOptions
    | _OrganizationObjectiveStatus | _OrganizationDelegateObjective
    | _OrganizationWithdrawObjective | _OrganizationMemberAction
    | _OrganizationResourceStatus | _OrganizationResourcePolicy
    | _OrganizationContributeMoney | _OrganizationContributeItem
    | _OrganizationContributeLabor | _OrganizationGrantMoney | _OrganizationGrantItem
    | _OrganizationSupplyStatus | _OrganizationSupplyControl,
    Field(discriminator="action"),
]


class _MissionOffers(_ContractModel):
    action: Literal["mission_offers"]


class _AcceptMission(_ContractModel):
    action: Literal["accept_mission", "refuse_mission"]
    mission_id: Identifier


class _NegotiateMission(_ContractModel):
    action: Literal["negotiate_mission"]
    mission_id: Identifier
    term_id: Identifier


class _ExistingMission(_ContractModel):
    action: Literal["mission_status", "cancel_mission", "abandon_mission"]
    mission_id: Identifier


class _TrainingOfferings(_ContractModel):
    action: Literal["training_offerings"]


class _StartTeaching(_ContractModel):
    action: Literal["start_teaching"]
    offering_id: Identifier
    payment_mode: Literal["paid", "waived"] = "paid"


class _TeachingEnrollment(_ContractModel):
    action: Literal["cancel_teaching", "get_teaching"]
    enrollment_id: Identifier


class _WorkOffers(_ContractModel):
    action: Literal["work_offers"]


class _WorkShift(_ContractModel):
    action: Literal["work_shift"]
    job_id: Identifier


class _AcceptWorkTerms(_ContractModel):
    action: Literal["accept_work_terms"]
    job_id: Identifier
    term_id: Identifier


class _ExistingWorkShift(_ContractModel):
    action: Literal["resume_work_shift", "get_work_shift", "cancel_work_shift"]
    shift_id: Identifier


InstitutionsInteractContract = Annotated[
    _MissionOffers | _AcceptMission | _NegotiateMission | _ExistingMission | _TrainingOfferings | _StartTeaching
    | _TeachingEnrollment | _WorkOffers | _WorkShift | _AcceptWorkTerms | _ExistingWorkShift,
    Field(discriminator="action"),
]


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("life actions require a controlled character")


def _resolve_organizations(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_organizations import PlayerOrganizationKernel

    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerOrganizationKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical)
    return canonical


def _quote_organizations(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    from .player_organizations import PlayerOrganizationKernel

    return PlayerOrganizationKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_organizations(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_organizations import PlayerOrganizationKernel

    return PlayerOrganizationKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_organizations(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return _execute_organizations(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


def _resolve_housing(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_housing import PlayerHousingKernel

    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerHousingKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical["action"], canonical)
    return canonical


def _quote_housing(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    from .player_housing import PlayerHousingKernel

    return PlayerHousingKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_housing(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_housing import PlayerHousingKernel

    values = dict(parameters)
    action = str(values.pop("action"))
    return PlayerHousingKernel(engine).interact(campaign_id, action, actor_kind, actor_id, values)


def _project_housing(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return _execute_housing(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


def _resolve_possessions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_possessions import PlayerPossessionKernel

    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerPossessionKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical)
    return canonical


def _quote_possessions(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    from .player_possessions import PlayerPossessionKernel

    return PlayerPossessionKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute_possessions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_possessions import PlayerPossessionKernel

    values = dict(parameters)
    action = str(values.pop("action"))
    return PlayerPossessionKernel(engine).interact(campaign_id, action, actor_kind, actor_id, values)


def _project_possessions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return _execute_possessions(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


def _resolve_wilderness(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_wilderness import PlayerWildernessKernel

    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerWildernessKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical)
    return canonical


def _quote_wilderness(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    from .player_wilderness import PlayerWildernessKernel

    quote = PlayerWildernessKernel(engine).quote_duration(campaign_id, actor_id, parameters)
    return int(quote["duration_minutes"])


def _execute_wilderness(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    from .player_wilderness import PlayerWildernessKernel

    return PlayerWildernessKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project_wilderness(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    return _execute_wilderness(engine, campaign_id, actor_kind, actor_id, {"action": "options"})


def _resolve_institutions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Delegate to the legacy public-reference authority without reimplementing it."""
    from .action_references import _resolve_institution

    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    return dict(_resolve_institution(engine, campaign_id, actor_id, canonical).parameters)


def _quote_institutions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    from .public_institutions import PublicInstitutionKernel

    return int(PublicInstitutionKernel(engine).quote_duration(campaign_id, actor_kind, actor_id, parameters))


def _execute_institutions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    values = dict(parameters)
    action = str(values.pop("action"))
    return engine.institution_interact(campaign_id, action, actor_kind, actor_id, values)


def _project_institutions(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    """Combine only existing actor-scoped read commands; never create a discovery."""
    _require_character(actor_kind, actor_id)
    missions = _execute_institutions(engine, campaign_id, actor_kind, actor_id, {"action": "mission_offers"})
    return {
        "missions": missions.get("missions", []),
        "active_missions": missions.get("active_missions", []),
        "teaching_offerings": _execute_institutions(engine, campaign_id, actor_kind, actor_id, {"action": "training_offerings"}).get("offerings", []),
        "work_offers": _execute_institutions(engine, campaign_id, actor_kind, actor_id, {"action": "work_offers"}).get("offers", []),
    }


ORGANIZATIONS_PROVIDER = PublicActionProvider(
    capability_id="player.organizations.interact", version="5.10.0", domain="organizations", mode="SIMULATED",
    contract_type=OrganizationInteractContract, reference_resolver_name="player.organizations.resolve", time_quote_name="player.organizations.quote", executor_name="player.organizations.execute", context_projection_name="player.organizations.project",
    reference_resolver=_resolve_organizations, time_quote=_quote_organizations, executor=_execute_organizations, context_projector=_project_organizations,
    discovery=DiscoveryProjection(description="Form and manage an informal association, its bounded shared resources, eligible NPC work, and existing faction supply targets. Formation grants no money, territory, or sovereign powers.", discovery="options identifies led associations, eligible local gatherings and supply commands. supply_status returns only existing faction-owned target IDs; supply_pause and supply_resume accept those IDs and cannot author target settings. objective_options lists executable server-owned goal kinds. Callers cannot supply goal state, operators, effects, bindings, supply configuration, or NPC targets.", projection="Return only organizations visible to the controlled character. Supply status is leader-only and limited to target ID, enabled state, location, item, schedule, and a bounded blocker code; routes, markets, finances, operators, shipments, and private NPC state remain hidden.", time="Meetings, ceremonies, performances and festivals take 15, 30, 60 and 120 minutes respectively. Eligible invitation attempts take 5 minutes; contribute_labor advances exactly its provider-owned minutes; supply status, pause, and resume are zero time; all other organization resource mutations are zero time; administrative and objective reads, delegation, and withdrawal are zero time."),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM"), priority=894,
    write_domains=("npcs", "factions", "organization_profiles", "organization_memberships", "organization_roles", "organization_resource_policies", "organization_resource_labor", "item_logistics_targets", "player_organization_commands", "owner_balances", "inventories", "events", "world_time"),
)

HOUSING_PROVIDER = PublicActionProvider(
    capability_id="player.housing.interact", version="5.7.0", domain="construction", mode="SIMULATED",
    contract_type=HousingInteractContract, reference_resolver_name="player.housing.resolve", time_quote_name="player.housing.quote", executor_name="player.housing.execute", context_projection_name="player.housing.project",
    reference_resolver=_resolve_housing, time_quote=_quote_housing, executor=_execute_housing, context_projector=_project_housing,
    discovery=DiscoveryProjection(description="Build and occupy an owned home from a granted development right, using canonical land, material and payment records.", discovery="options lists your local rights/properties. quote returns exact costs and quote_id; start consumes that quote. work advances construction; status, occupy and vacate use the returned property_id.", projection="Return only local rights and character-owned properties.", time="work uses exact server-owned remaining session time and can be interrupted; other housing commands cost zero minutes"),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM"), priority=894,
    write_domains=("ownership", "politics_projects", "politics_commitments", "town_services", "world_time"),
)

POSSESSIONS_PROVIDER = PublicActionProvider(
    capability_id="player.possessions.interact", version="5.7.2", domain="rules_inventory", mode="SIMULATED",
    contract_type=PossessionsInteractContract, reference_resolver_name="player.possessions.resolve", time_quote_name="player.possessions.quote", executor_name="player.possessions.execute", context_projection_name="player.possessions.project",
    reference_resolver=_resolve_possessions, time_quote=_quote_possessions, executor=_execute_possessions, context_projector=_project_possessions,
    discovery=DiscoveryProjection(description="Use reachable storage through the canonical inventory ledger and dispatch owned goods through authored public freight offers. Server-owned terms govern rentals, routes, price, capacity, risk and delivery time.", discovery="options returns only accessible local storage, retrievable contents, your claims, and valid freight offers for your controlled remote storage. Dispatch accepts only an exact returned service_id, item_id and quantity; shipment_status reads an exact returned shipment_id.", projection="Return only accessible storage, controlled-character claims, safe freight terms and actor-owned shipment status; never expose carrier or foreign-storage metadata.", time="options/status/shipment_status are read-only; every accepted transfer, storage mutation, rental or dispatch takes one server-owned minute."),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM"), priority=894,
    write_domains=("inventories", "ownership", "balances", "economy_shipments", "player_property_holds", "player_property_expiry", "events", "world_time"),
)

WILDERNESS_PROVIDER = PublicActionProvider(
    capability_id="player.wilderness.interact", version="5.7.1", domain="local_resources", mode="SIMULATED",
    contract_type=WildernessInteractContract, reference_resolver_name="player.wilderness.resolve", time_quote_name="player.wilderness.quote", executor_name="player.wilderness.execute", context_projection_name="player.wilderness.project",
    reference_resolver=_resolve_wilderness, time_quote=_quote_wilderness, executor=_execute_wilderness, context_projector=_project_wilderness,
    discovery=DiscoveryProjection(
        description="Observe local resources and wildlife, care for owned domestic animals, and maintain owned pastures.",
        discovery="Use wildlife_actions for wildlife and animal care. Harvest uses the observed discovery_id. A bound creature uses only current choices from options with action=creature and the offered behavior.",
        projection="Options shows visible wildlife, eligible resources, and the controlled character's local domestic animals. observe_wildlife records personal sightings.",
        time="Harvest or one creature decision takes 60 minutes. Approach, habitat work, and animal care take 10 minutes. Options and observation take zero minutes.",
    ),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM"), priority=894,
    write_domains=("npcs", "animal_husbandry_animals", "ownership", "player_wilderness_executions", "player_wilderness_discoveries", "resource_nodes", "inventories", "we4_facts", "we4_beliefs", "knowledge_claims", "events", "world_time", "creature_state", "creature_cache", "creature_signs", "creature_decisions", "relationships", "characters"),
)

INSTITUTIONS_PROVIDER = PublicActionProvider(
    capability_id="institutions.interact", version="1.2.0", domain="institutions_missions_training", mode="SIMULATED",
    contract_type=InstitutionsInteractContract, reference_resolver_name="institutions.resolve", time_quote_name="institutions.quote", executor_name="institutions.execute", context_projection_name="institutions.project",
    reference_resolver=_resolve_institutions, time_quote=_quote_institutions, executor=_execute_institutions, context_projector=_project_institutions,
    discovery=DiscoveryProjection(description="Accept or refuse mission offers, select patron-authored deadline terms, inspect objectives, or abandon an active mission. Also discover teaching and local work.", discovery="Use mission and term IDs returned for the controlled character. Active missions expose current objectives and deadlines.", projection="Return actor-visible offered and active missions, teaching, and work state.", time="mission/teaching commands and work discovery, inspection, or cancellation are zero time; work_shift uses server-owned authored duration and resume_work_shift uses server-owned remaining duration"),
    combat_availability="unavailable", time_application="provider", context_tiers=("HOT", "WARM", "COLD"), priority=891,
    write_domains=("institution_mission_proposals?", "institution_mission_choices?", "institution_mission_settlement_receipts?", "institution_mission_progression_snapshots?", "institution_mission_progression_receipts?", "character_progression?", "politics_commitments?", "quests?", "quest_nodes?", "training_enrollments?", "player_job_shifts?", "npc_jobs?", "activities?", "economy_transactions?", "world_time?", "events?"),
    metadata={
        "discovery_entry_actions": [
            "mission_offers", "training_offerings", "work_offers"
        ],
        "actions": [
            "mission_offers", "accept_mission", "refuse_mission", "negotiate_mission", "mission_status",
            "cancel_mission", "abandon_mission", "training_offerings",
            "start_teaching", "cancel_teaching", "get_teaching", "work_offers",
            "work_shift", "accept_work_terms", "resume_work_shift", "get_work_shift",
            "cancel_work_shift",
        ],
        "parameters": {
            "mission_offers": {"required": [], "returns": "missions with valid mission_id values"},
            "accept_mission": {"required": ["mission_id"], "mission_id": "use an ID returned by mission_offers"},
            "refuse_mission": {"required": ["mission_id"], "mission_id": "refuse only for the controlled character"},
            "negotiate_mission": {"required": ["mission_id", "term_id"], "term_id": "use one of the offer's negotiation_terms"},
            "mission_status": {"required": ["mission_id"], "mission_id": "use an accepted mission ID"},
            "cancel_mission": {"required": ["mission_id"], "mission_id": "use an active accepted mission ID"},
            "abandon_mission": {"required": ["mission_id"], "mission_id": "use an active accepted mission ID"},
            "training_offerings": {"required": [], "returns": "offerings with valid offering_id values"},
            "start_teaching": {"required": ["offering_id"], "optional": {"payment_mode": ["paid", "waived"]}, "offering_id": "use an ID returned by training_offerings"},
            "cancel_teaching": {"required": ["enrollment_id"], "enrollment_id": "use the ID returned by start_teaching"},
            "get_teaching": {"required": ["enrollment_id"], "enrollment_id": "use the ID returned by start_teaching"},
            "work_offers": {"required": [], "returns": "current local public funded job offers with valid job_id values"},
            "work_shift": {"required": ["job_id"], "job_id": "use an ID returned by work_offers"},
            "accept_work_terms": {"required": ["job_id", "term_id"], "term_id": "accept the exact contract returned by work_offers and work its shift"},
            "resume_work_shift": {"required": ["shift_id"], "shift_id": "use the ID returned by work_shift"},
            "get_work_shift": {"required": ["shift_id"], "shift_id": "use the ID returned by work_shift"},
            "cancel_work_shift": {"required": ["shift_id"], "shift_id": "use the ID returned by work_shift"},
        },
        "timing_details": {
            "commands": "mission/teaching commands and work discovery, inspection, or cancellation are zero time",
            "lesson_progress": "use advance_time; passive waits settle exact teaching-session boundaries",
            "work_shift": "server-owned authored shift duration",
            "accept_work_terms": "server-owned authored shift duration",
            "resume_work_shift": "server-owned remaining shift duration",
        },
    },
)


LEGACY_LIFE_ACTION_REGISTRY = PublicActionRegistry((
    INSTITUTIONS_PROVIDER,
    ORGANIZATIONS_PROVIDER,
    HOUSING_PROVIDER,
    POSSESSIONS_PROVIDER,
    WILDERNESS_PROVIDER,
))


__all__ = [
    "HOUSING_PROVIDER",
    "INSTITUTIONS_PROVIDER",
    "LEGACY_LIFE_ACTION_REGISTRY",
    "ORGANIZATIONS_PROVIDER",
    "POSSESSIONS_PROVIDER",
    "WILDERNESS_PROVIDER",
    "HousingInteractContract",
    "InstitutionsInteractContract",
    "OrganizationInteractContract",
    "PossessionsInteractContract",
    "WildernessInteractContract",
]
