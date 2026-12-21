# Constructed interiors and home storage

Development status: implemented and focused-tested; not a whole-release claim.

Completed player housing now materializes a persistent child `locations` row,
two zero-time parent/interior `location_links`, and a private storage record whose
ID is that same child location. Generic player construction gets the same behavior
only when trusted authoring opts into an `interior` contract. Roads, wells and
other structures do not receive invented rooms.

The construction receipt, property/structure ownership metadata, town service,
interior location and storage record carry matching deterministic bindings. The
player cannot select owner, access policy, storage identity or another asset's
location ID. Item quantities remain in the canonical inventory ledger.

Public scene projection, reference resolution, action-time planning, optional
PBEM feasibility, move preflight and commit-time routing all apply the same
actor-scoped rule. A character-owned active interior is visible and enterable by
its owner only, and cannot be used as a shortcut by another actor. Trusted world
simulation retains unfiltered graph access.

The public context compiler is anchored to the controlled actor's authoritative
location, including after movement. It builds scene details, exits, services and
nearby graph data for that actor only; private destinations are also removed from
the actor-facing LOD list, and raw route metadata is not projected. The entrance
event for a private character-owned interior is entity-private rather than a
public world event. Trusted/internal context keeps the complete topology.

Destroying the bound physical tile atomically:

- marks the service and ownership record destroyed/uninhabitable;
- marks the interior destroyed and removes both entrance links;
- deactivates the storage without deleting its contents;
- evacuates character and NPC occupants to the parent location; and
- retains the child location, receipt, item ledger and history for audit/recovery.

Focused verification covers completion, deterministic identity, owner/foreign
access, route-transit privacy, action-time consistency, storage transfer,
database reopen, destruction, evacuation and retained inventory. See
`tests/test_player_housing.py`, `tests/test_public_player_construction.py`,
`tests/test_player_possessions_public.py`, and
`tests/test_constructed_interior_access.py`.

Latest integration gate: 180 passed with one third-party Starlette deprecation
warning. This is a focused mechanism/contract gate, not whole-release
qualification.
