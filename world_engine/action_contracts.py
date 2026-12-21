"""Canonical executable parameter contracts for the public action surface.

These contracts validate syntax and shape only.  References, player authority,
and current-world feasibility are deliberately checked by later pipeline stages.
Trusted/internal router calls do not use this module.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from .action_errors import ActionContractError
from .action_time import STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES
from .public_action_providers import PUBLIC_ACTION_REGISTRY

ACTION_CONTRACT_VERSION = "WE-ACTION-CONTRACT-2.27"

Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]
BoundedText = Annotated[str, StringConstraints(min_length=1, max_length=500)]
TopicText = Annotated[str, StringConstraints(min_length=1, max_length=200)]
ActorKind = Literal["character", "npc"]


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_default=True,
        allow_inf_nan=False,
    )


class _ActorMove(_ContractModel):
    destination: Identifier
    reason: BoundedText = "moved"
    pace: Literal[
        "walk", "run", "cautious", "sneak", "crawl", "climb", "jump", "swim", "dive",
        "mount", "vehicle", "ship", "transit", "shortcut", "retreat",
    ] | None = None
    accepted_toll_gp: Annotated[int, Field(ge=0, le=1_000_000)] | None = None


class _MapPoint(_ContractModel):
    map_id: Identifier
    x: int
    y: int
    z: int = 0


class _MapRoute(_ContractModel):
    mode: Literal["map"] = "map"
    start: _MapPoint
    goal: _MapPoint
    max_expanded: Annotated[int, Field(ge=1, le=50_000)] = 50_000
    allow_diagonal: bool = False


class _LocationTravelRoute(_ContractModel):
    mode: Literal["travel"]
    destination: Identifier = Field(
        description="An actor-known location or visible exit. Preview the current character's canonical route and time without moving or advancing the clock.",
    )


_SpaceRoute = _MapRoute | _LocationTravelRoute


class _DerivedAbilityCheck(_ContractModel):
    ability: Literal["str", "dex", "con", "int", "wis", "cha"]
    dc: Annotated[int, Field(ge=1, le=30)] = 10
    mode: Literal["normal"] = "normal"


class _DerivedSkillCheck(_ContractModel):
    skill: Literal[
        "acrobatics", "animal_handling", "arcana", "athletics", "deception",
        "history", "insight", "intimidation", "investigation", "medicine",
        "nature", "perception", "performance", "persuasion", "religion",
        "sleight_of_hand", "stealth", "survival",
    ]
    dc: Annotated[int, Field(ge=1, le=30)] = 10
    mode: Literal["normal"] = "normal"


class _FPCAbilitySpec(_ContractModel):
    severity: Literal["mild", "severe", "world_break"] = "severe"
    ability: Literal["str", "dex", "con", "int", "wis", "cha"]


class _FPCSkillSpec(_ContractModel):
    severity: Literal["mild", "severe", "world_break"] = "severe"
    skill: Literal[
        "acrobatics", "animal_handling", "arcana", "athletics", "deception",
        "history", "insight", "intimidation", "investigation", "medicine",
        "nature", "perception", "performance", "persuasion", "religion",
        "sleight_of_hand", "stealth", "survival",
    ]


class _FPCCheck(_ContractModel):
    pbem_fpc: _FPCSkillSpec | _FPCAbilitySpec


_RulesCheck = _DerivedSkillCheck | _DerivedAbilityCheck | _FPCCheck

class _ActorReference(_ContractModel):
    kind: ActorKind
    id: Identifier


class _GridCell(_ContractModel):
    x: int
    y: int


class _CoordinateCenter(_ContractModel):
    x: int | float
    y: int | float


class _LocationCenter(_ContractModel):
    location_id: Identifier


_ActivityCenter = _CoordinateCenter | _LocationCenter

class _ResolveActivityPayload(_ContractModel):
    activity_id: Identifier
    targets: Annotated[list[_ActorReference], Field(max_length=50)] = Field(default_factory=list)
    combat_id: Identifier | None = None
    slot_level: Annotated[int, Field(ge=1, le=9)] | None = None
    center: _ActivityCenter | None = None


class _ResolveActivity(_ContractModel):
    operation: Literal["resolve_activity"]
    payload: _ResolveActivityPayload


class _CombatMovePayload(_ContractModel):
    combat_id: Identifier
    path: Annotated[list[_GridCell], Field(min_length=1, max_length=100)]


class _CombatMove(_ContractModel):
    operation: Literal["move"]
    payload: _CombatMovePayload


class _ShortRestPayload(_ContractModel):
    rest_type: Literal["short"]
    hit_dice_count: Annotated[
        Literal[0],
        Field(
            description=(
                "Public short rests do not currently support spending hit dice because "
                "no authoritative character hit-die formula is persisted."
            )
        ),
    ] = 0


class _ShortRest(_ContractModel):
    operation: Literal["rest"]
    payload: _ShortRestPayload

class _LongRestPayload(_ContractModel):
    rest_type: Literal["long"]


class _LongRest(_ContractModel):
    operation: Literal["rest"]
    payload: _LongRestPayload


class _EmptyPayload(_ContractModel):
    pass


class _DeathSave(_ContractModel):
    operation: Literal["death_save"]
    payload: _EmptyPayload = Field(default_factory=_EmptyPayload)


class _ListEffectsPayload(_ContractModel):
    active_only: bool = True


class _ListEffects(_ContractModel):
    operation: Literal["list_effects"]
    payload: _ListEffectsPayload = Field(default_factory=_ListEffectsPayload)


class _GetActorRules(_ContractModel):
    operation: Literal["get_actor_rules"]
    payload: _EmptyPayload = Field(default_factory=_EmptyPayload)


_RulesGeneric = (
    _ResolveActivity
    | _CombatMove
    | _ShortRest
    | _LongRest
    | _DeathSave
    | _ListEffects
    | _GetActorRules
)


class _Dialogue(_ContractModel):
    npc_id: Identifier = Field(description="Exact ID of an available living local NPC; unavailable targets do not consume dialogue time.")
    topic: TopicText = "general"


class _LocationTarget(_ContractModel):
    type: Literal["location"]
    id: Identifier


class _TileTarget(_ContractModel):
    type: Literal["tile"]
    map_id: Identifier
    x: int
    y: int
    z: int = 0


class _SceneFeatureTarget(_ContractModel):
    type: Literal["scene_feature"]
    scene_id: Identifier
    id: Identifier


class _ActorTarget(_ContractModel):
    type: Literal["actor"]
    actor_kind: ActorKind
    actor_id: Identifier


_EnvironmentTarget = Annotated[
    _LocationTarget | _TileTarget | _SceneFeatureTarget | _ActorTarget,
    Field(discriminator="type"),
]


class _ItemSource(_ContractModel):
    type: Literal["item"]
    item_id: Identifier


class _EnvironmentSource(_ContractModel):
    type: Literal["environment"]
    target_key: BoundedText


class _EventSource(_ContractModel):
    type: Literal["event"]
    event_id: Annotated[int, Field(ge=1)]


_IgnitionSource = Annotated[
    _ItemSource | _EnvironmentSource | _EventSource,
    Field(discriminator="type"),
]
_ExtinguishingSource = Annotated[
    _ItemSource | _EnvironmentSource,
    Field(discriminator="type"),
]


class _EnvironmentInspect(_ContractModel):
    action: Literal["inspect"]
    target: _EnvironmentTarget


class _EnvironmentIgnite(_ContractModel):
    action: Literal["ignite"]
    target: _EnvironmentTarget
    source: _IgnitionSource
    reason: BoundedText = "player environmental interaction"


class _EnvironmentExtinguish(_ContractModel):
    action: Literal["extinguish"]
    target: _EnvironmentTarget
    source: _ExtinguishingSource
    method: Literal["water", "smother"] | None = None
    reason: BoundedText = "player environmental interaction"


class _EnvironmentDouse(_ContractModel):
    action: Literal["douse"]
    target: _EnvironmentTarget
    source: _ExtinguishingSource
    reason: BoundedText = "player environmental interaction"


_EnvironmentInteract = Annotated[
    _EnvironmentInspect | _EnvironmentIgnite | _EnvironmentExtinguish | _EnvironmentDouse,
    Field(discriminator="action"),
]


class _FinanceRead(_ContractModel):
    action: Literal["finances"]


class _FinanceAction(_ContractModel):
    action: Literal["borrow", "lend", "repay", "collect", "pay_tax"]
    obligation_id: Identifier


class _MarketRead(_ContractModel):
    action: Literal["inspect", "browse", "market"]
    market_id: Identifier


class _MarketQuote(_ContractModel):
    action: Literal["quote"]
    market_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000_000_000)] = 1.0


class _MarketTrade(_ContractModel):
    action: Literal["buy", "sell"]
    market_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000_000_000)] = 1.0
    reason: BoundedText = "player market interaction"


class _MarketBarter(_ContractModel):
    """Exchange actual player stock for actual market stock.

    The offer is deliberately another market-listed item.  That gives both
    sides a server-derived quote and avoids treating free-form prose as a
    player-authoritative price or as a hidden merchant inventory query.
    """

    action: Literal["barter"]
    market_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000_000_000)] = 1.0
    offer_item_id: Identifier
    offer_qty: Annotated[float, Field(gt=0, le=1_000_000_000_000)] = 1.0
    reason: BoundedText = "player market interaction"


_EconomyInteract = Annotated[
    _MarketRead | _MarketQuote | _MarketTrade | _MarketBarter | _FinanceRead | _FinanceAction,
    Field(discriminator="action"),
]


class _PopulationInspect(_ContractModel):
    location_id: Identifier | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class _WorldAdvance(_ContractModel):
    minutes: Annotated[int, Field(
        ge=0, le=STANDARD_PLAYER_TIME_ADVANCE_MAX_MINUTES,
        description="Explicit world-time wait. Positive waits are unavailable while this actor participates in active combat; use combat turn actions. Zero minutes may cancel a pending wait without advancing time.",
    )]
    activity_id: Identifier | None = None
    reason: BoundedText = "elapsed time"


class _CombatParticipant(_ContractModel):
    kind: ActorKind
    id: Identifier


_PUBLIC_COMBAT_MAX_OPPONENTS = 8


class _CombatStart(_ContractModel):
    combat_id: Identifier
    location: Identifier
    participants: Annotated[list[_CombatParticipant], Field(
        min_length=2, max_length=1 + _PUBLIC_COMBAT_MAX_OPPONENTS,
        description="The controlled character and 1..8 local NPC opponents. The server adds eligible consenting combat companions; do not supply their sides or mechanics.",
        json_schema_extra={"allOf": [
            {"contains": {"type": "object", "properties": {"kind": {"const": kind}}, "required": ["kind"]},
             "minContains": 1, "maxContains": limit}
            for kind, limit in (("character", 1), ("npc", _PUBLIC_COMBAT_MAX_OPPONENTS))
        ]},
    )]

    @model_validator(mode="after")
    def require_player_and_opponents(self):
        if sum(item.kind == "character" for item in self.participants) != 1 or any(
            item.kind not in {"character", "npc"} for item in self.participants
        ):
            raise ValueError("public combat requires one character and 1..8 NPC opponents")
        if len({(item.kind, item.id) for item in self.participants}) != len(self.participants):
            raise ValueError("combat participants must be unique")
        return self


class _CombatId(_ContractModel):
    combat_id: Identifier


class _CombatEnd(_ContractModel):
    combat_id: Identifier
    reason: BoundedText = "combat ended"
    disposition: Literal["resolved", "withdraw"] = Field(
        default="resolved",
        description="resolved requires terminal combat. withdraw requires the controlled actor's turn, a grid-edge position and no adjacent capable opponent; reason never grants authority.",
    )


class _VisualCommon(_ContractModel):
    scene_key: Identifier | None = None
    summary: BoundedText | None = None
    aspect_ratio: Annotated[str, StringConstraints(min_length=1, max_length=30)] | None = None
    force: bool = False
    decision_phase: Literal["before", "after"] = "before"


class _VisualLocation(_VisualCommon):
    trigger_type: Literal["scene_start", "new_location"]
    location_id: Identifier


class _VisualBattle(_VisualCommon):
    trigger_type: Literal["battle_start"]
    combat_id: Identifier
    location_id: Identifier | None = None


class _VisualChoice(_VisualCommon):
    trigger_type: Literal["event_choice"]
    choice_options: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=200)]], Field(min_length=1, max_length=20)]
    location_id: Identifier | None = None


class _VisualCharacterReference(_VisualCommon):
    trigger_type: Literal["character_reference"]
    entity_kind: Literal["character"] = "character"
    entity_id: Identifier
    location_id: Identifier | None = None


class _VisualNPCReference(_VisualCommon):
    trigger_type: Literal["npc_reference"]
    entity_kind: Literal["npc"] = "npc"
    entity_id: Identifier
    location_id: Identifier | None = None


_VisualCue = Annotated[
    _VisualLocation | _VisualBattle | _VisualChoice | _VisualCharacterReference | _VisualNPCReference,
    Field(discriminator="trigger_type"),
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


_InstitutionsInteract = Annotated[
    _MissionOffers | _AcceptMission | _NegotiateMission | _ExistingMission | _TrainingOfferings | _StartTeaching | _TeachingEnrollment
    | _WorkOffers | _WorkShift | _AcceptWorkTerms | _ExistingWorkShift,
    Field(discriminator="action"),
]


class _AffordanceExecute(_ContractModel):
    affordance_id: Identifier


class _EquipmentSnapshot(_ContractModel):
    action: Literal["snapshot"]


class _EquipItem(_ContractModel):
    action: Literal["equip"]
    item_id: Identifier
    unit_id: Identifier | None = None


class _UnequipItem(_ContractModel):
    action: Literal["unequip"]
    unit_id: Identifier


class _UseItem(_ContractModel):
    action: Literal["use"]
    item_id: Identifier
    unit_id: Identifier | None = None
    use_action: Identifier
    targets: Annotated[list[_ActorReference], Field(max_length=50)] = Field(default_factory=list)
    combat_id: Identifier | None = None
    center: _ActivityCenter | None = None


class _MaintainItem(_ContractModel):
    action: Literal["repair", "recharge"]
    unit_id: Identifier
    service_id: Identifier


class _MaintenanceJob(_ContractModel):
    action: Literal["cancel_maintenance", "resume_maintenance"]
    job_id: Identifier


_EquipmentInteract = Annotated[
    _EquipmentSnapshot | _EquipItem | _UnequipItem | _UseItem | _MaintainItem | _MaintenanceJob,
    Field(discriminator="action"),
]


class _PlayerOptions(_ContractModel):
    action: Literal["options"]


class _PlayerGift(_ContractModel):
    action: Literal["gift"]
    npc_id: Identifier
    item_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _PlayerCovert(_ContractModel):
    action: Literal["sneak", "pickpocket"]
    npc_id: Identifier


class _PlayerCrimeReport(_ContractModel):
    action: Literal["report_crime"]
    crime_id: Identifier


class _PlayerCrimeInvestigation(_ContractModel):
    action: Literal["investigate_crime", "claim_bounty", "surrender_crime"]
    crime_id: Identifier


class _PlayerLodging(_ContractModel):
    action: Literal["rent_lodging"]
    service_id: Identifier


class _PlayerObject(_ContractModel):
    action: Literal["inspect", "open", "close", "carry", "activate"]
    object_id: Identifier


class _PlayerObjectMove(_ContractModel):
    action: Literal["push", "pull"]
    object_id: Identifier
    direction: Literal["north", "south", "east", "west"]


class _PlayerObjectPlace(_ContractModel):
    action: Literal["place"]
    object_id: Identifier
    item_id: Identifier


_PlayerInteract = Annotated[
    _PlayerOptions | _PlayerGift | _PlayerCovert | _PlayerCrimeReport | _PlayerCrimeInvestigation | _PlayerLodging | _PlayerObject | _PlayerObjectMove | _PlayerObjectPlace,
    Field(discriminator="action"),
]


class _WildernessObserve(_ContractModel):
    action: Literal["options", "observe"]


class _WildernessForage(_ContractModel):
    action: Literal["forage"]
    discovery_id: Identifier
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


class _WildernessHarvest(_ContractModel):
    action: Literal["harvest"]
    discovery_id: Identifier
    method: Literal["forage", "log", "mine", "quarry", "excavate"]
    qty: Annotated[float, Field(gt=0, le=1_000_000)] = 1.0


_WildernessInteract = Annotated[
    _WildernessObserve | _WildernessForage | _WildernessHarvest, Field(discriminator="action"),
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


_HousingInteract = Annotated[
    _PlayerOptions | _HousingQuote | _HousingStart | _HousingProperty,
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


class _OrganizationMemberAction(_ContractModel):
    action: Literal["members", "leave", "disband"]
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


_OrganizationInteract = Annotated[
    _PlayerOptions | _OrganizationForm | _OrganizationInvite | _OrganizationJoin | _OrganizationRole | _OrganizationAssignRole | _OrganizationRules | _OrganizationStepDown | _OrganizationMemberAction | _OrganizationResourceStatus | _OrganizationResourcePolicy | _OrganizationContributeMoney | _OrganizationContributeItem | _OrganizationContributeLabor | _OrganizationGrantMoney | _OrganizationGrantItem,
    Field(discriminator="action"),
]


_CONTRACT_TYPES: dict[str, Any] = {
    "player.interact": _PlayerInteract,
    "equipment.interact": _EquipmentInteract,
    "actor.move": _ActorMove,
    "space.route": _SpaceRoute,
    "rules.check": _RulesCheck,
    "rules.generic": _RulesGeneric,
    "npc.dialogue.context": _Dialogue,
    "environment.interact": _EnvironmentInteract,
    "economy.interact": _EconomyInteract,
    "population.inspect": _PopulationInspect,
    "world.advance": _WorldAdvance,
    "combat.start": _CombatStart,
    "combat.next": _CombatId,
    "combat.end": _CombatEnd,
    "visual.cue": _VisualCue,
    "agency.affordance.execute": _AffordanceExecute,
}

for _registered_provider in PUBLIC_ACTION_REGISTRY:
    if _registered_provider.capability_id in _CONTRACT_TYPES:
        raise RuntimeError(
            f"duplicate hard-coded and registered public capability: "
            f"{_registered_provider.capability_id}"
        )
    _CONTRACT_TYPES[_registered_provider.capability_id] = (
        _registered_provider.contract_type
    )

_ADAPTERS = {capability_id: TypeAdapter(spec) for capability_id, spec in _CONTRACT_TYPES.items()}
PUBLIC_ACTION_CAPABILITIES = frozenset(_ADAPTERS)


def _field_from_validation_error(exc: ValidationError) -> str | None:
    errors = exc.errors(include_url=False, include_context=False, include_input=False)
    if not errors:
        return None

    def public_parts(error: dict[str, Any]) -> list[str]:
        return [
            str(part)
            for part in error.get("loc", ())
            if part != "__root__" and not str(part).startswith("_")
        ]

    # Report the closest matching union variant, rather than the first error
    # from a less relevant branch. Nested variants win ties; stable validation
    # order then selects the skill branch for mutually exclusive skill/ability.
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for error in errors:
        branch = tuple(
            str(part) for part in error.get("loc", ()) if str(part).startswith("_")
        )
        grouped.setdefault(branch, []).append(error)
    _branch, closest = min(
        grouped.items(),
        key=lambda item: (len(item[1]), -len(item[0])),
    )
    selected = closest[0]
    # Union branch class names are implementation details, not public fields.
    parts = public_parts(selected)
    return ".".join(parts) or None


def validate_action(capability_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Return canonical parameters or raise a player-safe contract error.

    The function does not normalize capability IDs, action discriminators, or
    field aliases.  Its output is a fresh dict with declared defaults applied.
    """

    adapter = _ADAPTERS.get(capability_id)
    if adapter is None:
        raise ActionContractError("ACTION_CAPABILITY_NOT_CONTRACTED", field="capability")
    if not isinstance(parameters, Mapping):
        raise ActionContractError("ACTION_PARAMETERS_NOT_OBJECT", field="parameters")
    try:
        validated = adapter.validate_python(dict(parameters), strict=True)
    except ValidationError as exc:
        raise ActionContractError(
            "ACTION_SCHEMA_INVALID",
            field=_field_from_validation_error(exc),
        ) from None
    if isinstance(validated, BaseModel):
        return validated.model_dump(mode="python", exclude_none=True)
    raise AssertionError(f"contract adapter returned unsupported value for {capability_id}")


def _omit_schema_titles(schema: dict[str, Any]) -> dict[str, Any]:
    """Remove generated UI labels, never validation keywords or instance data.

    Walk schema positions only: a property named ``title`` and a default/const
    object containing ``title`` are game data, not disposable annotations.
    """
    result = copy.deepcopy(schema)
    result.pop("title", None)
    for keyword in ("$defs", "definitions", "properties", "patternProperties", "dependentSchemas"):
        if isinstance(result.get(keyword), dict):
            result[keyword] = {name: _omit_schema_titles(value) if isinstance(value, dict) else value
                               for name, value in result[keyword].items()}
    for keyword in ("items", "contains", "additionalProperties", "unevaluatedProperties",
                    "propertyNames", "not", "if", "then", "else"):
        if isinstance(result.get(keyword), dict):
            result[keyword] = _omit_schema_titles(result[keyword])
    for keyword in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if isinstance(result.get(keyword), list):
            result[keyword] = [_omit_schema_titles(value) if isinstance(value, dict) else value
                               for value in result[keyword]]
    return result


def action_input_schema(capability_id: str) -> dict[str, Any]:
    """Return a self-contained JSON Schema generated by the executable model."""

    adapter = _ADAPTERS.get(capability_id)
    if adapter is None:
        raise ActionContractError("ACTION_CAPABILITY_NOT_CONTRACTED", field="capability")
    return _omit_schema_titles(adapter.json_schema(union_format="any_of"))


def action_contract_schemas() -> dict[str, dict[str, Any]]:
    """Return all public schemas keyed by canonical capability ID."""

    return {capability_id: action_input_schema(capability_id) for capability_id in sorted(_ADAPTERS)}


__all__ = [
    "ACTION_CONTRACT_VERSION",
    "PUBLIC_ACTION_CAPABILITIES",
    "ActionContractError",
    "action_contract_schemas",
    "action_input_schema",
    "validate_action",
]
