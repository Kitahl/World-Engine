# NPC item-maintenance policies

`ItemMaintenancePolicyKernel` is a trusted, opt-in scheduler for recurring NPC
repair and recharge decisions. A policy does not grant an NPC an item, service,
operator, material, resource, route, or wallet balance. It selects from existing
canonical state and asks `EquipmentMaintenanceKernel.start_db` to perform the
real admission and reservation transaction.

## Authoring contract

Configure a policy through `WorldEngine.item_maintenance_policy_dispatch` or
`ItemMaintenancePolicyKernel.configure`:

```python
engine.item_maintenance_policy_dispatch("configure", "campaign", {
    "policy_id": "smith-tools",
    "npc_id": "smith",
    "candidates": [
        {"item_id": "hammer", "action": "repair", "trigger_below": 4},
        {"item_id": "focus", "action": "recharge", "trigger_below": 2},
    ],
    "cadence_hours": 24,
    "enabled": True,
})
```

Candidate order is authoritative. Each candidate has exactly `item_id`,
`action`, and `trigger_below`; actions are limited to `repair` and `recharge`.
The trigger is an absolute remaining-durability or remaining-charge value, not
a percentage. The item must already have an enabled equipment profile with the
matching authored maintenance recipe. Policies contain 1–32 unique candidates,
and cadence is 1–168 hours.

Configuration stores the next due world time, attempt count, last decision, and
a private receipt in `item_maintenance_policies`. Replaying an identical
configuration does not alter its due time. Reconfiguration deliberately resets
the schedule; it is rejected while the policy's prior NPC has active or
interrupted maintenance.

## Decision and commitment

At a due boundary the kernel checks, in order:

1. The configured NPC still exists, is alive, has positive HP and a location,
   and is not participating in active combat.
2. The NPC has no active or interrupted maintenance job.
3. An ordered candidate matches an existing owned, unequipped, unlocked,
   damaged or depleted equipment unit below its trigger.
4. A matching authored service exists at the NPC's current location.
5. `EquipmentMaintenanceKernel.start_db` revalidates unit ownership,
   compatibility, actor and operator health/location, service state/capacity,
   and unreserved material and Rules-resource availability in the same outer
   transaction.

Successful admission creates the canonical maintenance job and reservations.
Materials and Rules resources are consumed only when the maintenance kernel
settles the job. A failed admission is rolled back to the per-policy savepoint;
the policy stores a bounded private blocker and advances to its next cadence.
Unexpected database or stored-data errors are not converted into blockers and
abort the caller transaction.

The policy never auto-equips or auto-unequips equipment. In particular, damaged
equipped gear remains the actor's choice and is not stripped for service. It
does not move an NPC or a service, resume interrupted jobs, create an operator,
or synthesize missing costs. NPC status/HP and active combat are the current
shared incapacity model; there is no separate general condition interpreter for
autonomous maintenance.

## Scheduler integration and bounds

The simulation installs the policy schema and schedules it at priority `-39`,
after autonomous loadout and Agency decisions. The transaction-facing API is:

```text
install_schema_db(db)
configure_db(db, campaign_id, policy_id, npc_id, *, candidates,
             cadence_hours, enabled=True)
has_activity_db(db, campaign_id)
next_boundary_db(db, campaign_id, start, end=None)
step_db(db, campaign_id, revision, when, *, limit=64)
```

`next_boundary_db` always returns a time strictly after `start`. A boundary
processes at most 64 policies in deterministic due-time/policy-ID order. Any
additional due rows are moved to the next whole hour. Unprocessed rows sort
before newly recurring rows at that hour, preventing starvation without an
unbounded drain or a same-timestamp retry loop. Local service discovery examines
at most 64 deterministic service IDs.

Policy snapshots and dispatch are trusted administrative surfaces. Decisions,
job IDs, item IDs, service IDs, stock sufficiency, and blocker causes are not a
public WORLD-context feed. Maintenance events remain private, actor-scoped
events owned by the maintenance domain.

