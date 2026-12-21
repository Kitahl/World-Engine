# Item management guide

This guide is for trusted server or authoring code. It is not a player-facing
API and does not grant a player character autonomous control. IDs in examples
must already exist in the target campaign.

## What is active now

- NPC consumption policies use the existing Agency and Mechanism execution
  transaction. Planning does not move stock; execution rechecks the actor,
  need and canonical `inventories` row.
- NPC and faction supply targets buy from a real public market using the
  buyer's own wallet. A remote purchase becomes a shipment; it is not credited
  at the destination before delivery.
- Equipment and autonomous loadouts require both an authored item profile and
  an explicit compatible actor profile. A candidate is not a grant of stock.
- Unit steps and carrying capacity are validated over `inventories`, the only
  quantity ledger. Item mass or increments are never inferred from names.

Maintenance/repair/recharge is implemented through `EquipmentMaintenanceKernel`
and the actor-bound public `equipment.interact` capability, but remains
unqualified for release or broad behavioral promises. Automatic NPC maintenance
policy is separate work in progress; it is not implied by an NPC loadout.

## New games and existing saves

The current public new-game request has `enable_autonomous_items=True` by
default. It passes this exact profile to current bootstrap generation:

```python
from world_engine.item_defaults import new_game_items
from world_engine.living_defaults import new_game_demographics

profile = new_game_items()
# {"contract": "WE-ITEM-HUMAN-1.0"}
generation = engine.generate_world(
    "seed-42",
    namespace="my_world",
    mode="bootstrap",
    demographic_profile=new_game_demographics(),
    item_management_profile=profile,
)
```

The profile is allowed only for current-contract bootstrap generation. It is
prepared before the content digest, gives explicit humanoid profiles to the
generated character/NPC records, configures the generated citizen hunger
trajectory, and moves at most one already-authored provision from the NPC's
location stock. It never creates provisions or money. A compatible active
public local market may receive a one-unit NPC restock target; absent market or
stock remains absent.

Set the public flag false, or omit `item_management_profile` in trusted
generation, to leave the feature off. Existing saves, low-level legacy
generation and expansion generation are not retrofitted. Enabling a feature on
an existing save is an administrator decision: explicitly author profiles,
items, inventory, markets and policies below.

## Author an item and actor profile

Only explicit metadata has constraint meaning. `unit_increment` must be a
positive finite number when present; `mass_kg` must be finite and non-negative
when present.

```python
from world_engine.item_policies import ItemPolicyKernel

engine.save_item_def(
    "campaign-1", "ration", "Ration",
    tags=["consumable"],
    metadata={"unit_increment": 1.0, "mass_kg": 0.4},
)

policies = ItemPolicyKernel(engine)
policies.configure_actor_profile(
    "campaign-1", "npc", "shopkeeper",
    body_tags=["humanoid"],
    slot_capacities={"head": 1, "torso": 1, "hands": 2, "feet": 2},
    manipulators={"hand": 2, "mouth": 1},
    diet={"accepted_item_tags": ["consumable"]},
    carrying_capacity_kg=20.0,
)
```

The supported actor kinds are `character` and `npc`. A creature uses the
existing NPC representation and requires its own explicit profile; the system
does not infer a humanoid body, diet, manipulators or capacity from a species
name. Leave `carrying_capacity_kg=None` (the default) to preserve a legacy
actor's unrestricted capacity behavior.

## Configure recurring NPC consumption

The NPC needs an existing matching `npc_needs` record, explicit profile, item
definition and owned inventory. The policy uses `trigger_at` / `reset_below`
for hysteresis; its options are normalized by `ItemManagementKernel` and must
all address the named need.

```python
policies.configure(
    "campaign-1", "shopkeeper_hunger", "shopkeeper",
    need="hunger",
    options=[{
        "item_id": "ration", "need": "hunger", "min_need": 70.0,
        "quantity": 1.0, "relief": 60.0, "utility": 5.0,
    }],
    cadence_days=1,
    trigger_at=70.0,
    reset_below=40.0,
    cooldown_minutes=0,
)
```

At a due world boundary the scheduler evaluates policies after need drift and
before Agency. The resulting Agency episode has a deterministic request ID and
does not duplicate if stock/profile/incapacity remains blocked. After Agency,
the scheduler calls `after_agency_db` in the same timestamp to observe the
committed need value and re-arm only if it actually fell below the reset
threshold. Both bounded phases return `remaining_due`; the host must drain the
same timestamp under its transaction cap rather than silently dropping work.

Dead actors disable their policy. Incapacitated actors and unavailable
stock/profile keep the same episode identity for later retry. A separate active
item-management consumption goal suppresses a competing policy request.

## Configure NPC or faction restock

Use `ItemLogisticsKernel.save_supply_target` for trusted configuration. It
validates live ownership, public market availability, local/route constraints,
and organization authority at write time; it rechecks relevant facts at
commitment time.

```python
from world_engine.item_logistics import ItemLogisticsKernel

logistics = ItemLogisticsKernel(engine)
logistics.save_supply_target(
    "campaign-1", "shopkeeper_rations",
    owner_kind="npc", owner_id="shopkeeper",
    location_id="market_square", item_id="ration",
    target_qty=6.0, reorder_point=2.0, order_qty=4.0,
    source_market_id="market_square_food",
    route_id=None,              # NPC restock is local only
    reserve_balance=5.0,        # never spend below this buyer balance
    max_unit_price=3.0,
    cadence_hours=24,
)
```

NPC restock can authorize only the NPC owner and must use a same-location
public market. A failed quote, missing stock, unaffordable total or unavailable
operator blocks the order; none creates a substitute item or wallet balance.

A faction target may name an active organization, destination location, route,
and real members/roles. Its wallet is the faction's wallet—not its member's:

```python
logistics.save_supply_target(
    "campaign-1", "guild_depot_rations",
    owner_kind="faction", owner_id="traders_guild",
    location_id="guild_depot", item_id="ration",
    target_qty=30.0, reorder_point=10.0, order_qty=20.0,
    source_market_id="harbor_food_market", route_id="harbor_to_depot",
    reserve_balance=100.0, max_unit_price=3.0,
    authorized_member_ids=["guild_buyer"],
    authorized_role_ids=["quartermaster"],
    cadence_hours=24,
)
```

The selected operator must be a living, currently authorized NPC at the source
market. The target's reserve and price ceiling are procurement constraints, not
budgets that mint money. Remote goods use the canonical shipment lifecycle and
can fail or remain in transit.

## Equipment and autonomous loadouts

Define an item profile before equipping or use. Compatibility is authored, not
derived from an NPC's name. Rules-backed use actions must reference a compatible
existing Rules object/activity.

```python
from world_engine.equipment import EquipmentKernel

equipment = EquipmentKernel(engine)
equipment.define_item_profile(
    "campaign-1", "lantern",
    required_body_tags=["humanoid"],
    slot_requirements={"hands": 1},
    manipulator_requirements={"hand": 1},
    durability_max=20,
)
equipment.configure_loadout_policy(
    "campaign-1", "shopkeeper_loadout", "shopkeeper",
    candidates=[{"item_id": "lantern", "priority": 10}],
    cadence_days=1,
)
```

The loadout policy is NPC-only and evaluates actual positive inventory,
compatibility, slot availability and current actor state. It does not buy,
transfer, reserve or materialize a lantern. Missing profile, incompatible body,
insufficient manipulators or unavailable stock stays unavailable.

## Repair and recharge through a town service

Maintenance actions are explicit authored fields on the equipment item profile.
Every action needs the exact five fields shown below; all material item IDs and
any Rules resource keys must already exist. This example enables repair only.

```python
equipment.define_item_profile(
    "campaign-1", "lantern",
    required_body_tags=["humanoid"],
    slot_requirements={"hands": 1},
    manipulator_requirements={"hand": 1},
    durability_max=20,
    maintenance_actions={
        "repair": {
            "duration_minutes": 30,
            "restore_amount": 5,
            "material_costs": {"repair_kit": 1.0},
            "rule_resource_costs": {},
            "service_kind": "smith",
        },
    },
)
```

The actor must be at an active service's location. Its `town_services.state`
must explicitly contain a positive integral `maintenance_capacity`, `active:
true`, and public/visible state; the service must name a living, capable NPC
operator at that same location. The matching service kind, item maintenance
recipe, actor control, item unit and current damaged/uncharged state are all
rechecked when a job starts or resumes.

Public callers use the actor-bound `resolveTurn` capability
`equipment.interact`; the server binds the controlled character, so callers do
not send an actor override. Its canonical parameter shapes are:

```json
{"action":"repair", "unit_id":"lantern_unit_01", "service_id":"town_smith"}
{"action":"recharge", "unit_id":"wand_unit_01", "service_id":"town_mage"}
{"action":"cancel_maintenance", "job_id":"equipment.maintenance.example"}
{"action":"resume_maintenance", "job_id":"equipment.maintenance.example"}
```

Starting a job creates private, actor-bound material and Rules-resource
reservations with a scheduled due world time. Service work is passive: the
owner is not marked busy, while the unit remains locked and canonical inventory
burden stays conservative. Reserved materials reduce transferable stock, but
materials and Rules resources are consumed only at successful settlement after
the service, unit, recipe and balances are rechecked. If prerequisites change,
the job becomes interrupted and keeps its reservations; cancel releases them.
Resume requires the same actor, local service and original recipe. There is no
maintenance price field, and this flow never invents currency, materials or
Rules resources.

## Validate units, capacity and committed stock in a writer

Writers must call the evaluator inside the same transaction immediately before
their canonical inventory write. It returns a normalized `quantity` (so
ULP-scale `0.1 + 0.2` becomes authored step `0.3`) and reports committed versus
unreserved stock. Do not write a second ledger.

```python
from world_engine.item_constraints import validate_inventory_quantity_db

with engine._write_db() as db:  # trusted domain integration, not player code
    check = validate_inventory_quantity_db(
        engine, db, "campaign-1", "npc", "shopkeeper", "ration", 6.0,
    )
    quantity = check["quantity"]
    # The owning economy/simulation writer now persists `quantity` to inventories.
```

When explicit capacity is configured, any burden-increasing quantity needs an
explicit `mass_kg` for every positive item row owned by that actor. Unknown
weight produces a feasibility error rather than silently counting as zero.
Non-increasing changes may shed stock even if the actor is already overloaded
or has unknown-weight stock. Bound equipment units and pending maintenance
material reservations reduce unreserved quantity.

## Operational limits

Recurring NPC service requests are now available through explicit maintenance
policies; see [ITEM_MAINTENANCE_POLICIES.md](ITEM_MAINTENANCE_POLICIES.md). These
only select existing unequipped units and actual local services, never strip
equipped gear or acquire missing inputs on credit.

- These APIs are trusted configuration/domain seams. Do not expose raw policy,
  actor-profile, reservation or owner overrides as a player request.
- Receipts and idempotency keys protect canonical item-management/economy
  operations, but a changed configuration under the same identity is rejected
  rather than silently rewritten.
- A visible item ID is not permission to acquire, equip or use it. Location,
  ownership, body compatibility, active authorization, wallet, market stock,
  route and execution-time checks remain authoritative.
- The guide documents implemented mechanisms, not a completed simulation
  qualification. Long advance/reopen determinism, broad player-facing
  behavioral QA and clean-package qualification remain separate work.
