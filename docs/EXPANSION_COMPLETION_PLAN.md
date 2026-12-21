# Expansion implementation — work resumed 2026-09-05

The user first prioritized features, then explicitly resumed gameplay, stress
and release qualification. Qualification 05 remains cancelled; its interrupted
results are not evidence for the expanded source.
Existing saves are preserved. Compilation and code inspection are not a claim
that gameplay has been tested.

## Feature pass integrated — qualification resumed

The bounded item-management slice is connected: recurring consumption,
NPC/faction supply, creature profiles, equipment/loadouts, quantity/carrying
constraints, service maintenance and opt-in NPC maintenance preferences.
Current new-game bootstrap, schema 29, shared Action templates, actor-safe
equipment context and the existing character panel are updated. Sol and Terra
implementation lanes are complete; current qualification is summarized in
RELEASE_QA_REPORT_V570.md and the original-report reconciliation ledgers.

See `ITEM_EXPANSION_HANDOFF_2026-09-05.md` for exact implemented scope,
compile/schema-generation evidence and remaining broader roadmap boundaries.

## Implementation ownership and executable seams

1. Terra: recurring item policies and explicit creature physiology in
   `item_policies.py`; reuse `item_management.py` consumption and Agency/MOP.
   Due policies evaluate after need drift and before Agency. They persist
   cooldown, hysteresis, episode identity and cancellation, with bounded work.
2. Sol: canonical equipment and physical use in `equipment.py`, with Rules-owned
   effects. The canonical quantity ledger is `inventories`; the authoring field
   `economy_inventories` is not another physical inventory. Compatibility and
   equipment slots must be explicit, not inferred from prose or species names.
3. Sol: `item_logistics.py` acquisition and group supply, using Economy prices,
   stock, balances and actual shipments. Group authority and reserve budgets
   are separate from personal money; an unavailable route is not teleportation.
4. Root: engine/schema/scheduler integration, discoverable player operations,
   current new-game activation and existing-save opt-in, setup documentation,
   and pending scene/contract expansion seams.

## Report requirements and remaining boundaries

Catalog negotiation, bounded persisted scene detail, action proposals and item
discovery are implemented and undergoing current behavioral qualification. The report ledgers retain
partial scope for arbitrary scene/intent synthesis, general epistemic typing
and parent-action time inheritance; the list below must not be read as a claim
that every broad recommendation has been completed.

- Canonical catalog freshness negotiation and structured refresh recovery.
- Bounded local scene detail from persisted spatial geometry and authored
  observations: streets/landmarks/services/crowd provenance, never invented NPCs.
- Exact actionable candidates from current scene/options; descriptive target
  suggestions must return candidates or ambiguity, never grant new authority.
- Item policy/equipment/procurement configuration and actor-safe discovery.
- Scope explicit observations separately from merely reading context.
- Compound actions must use provider-owned elapsed time; standalone checks must
  not silently become free or duplicate time already paid by a parent mechanic.
- Finish report dispositions with implementation evidence. Arbitrary-action
  synthesis, canonical setting reconstruction, and universal simulation detail
  cannot be declared implemented merely by adding descriptive fields.

## Integration invariants

One simulation clock and canonical stock ledger. No resources consumed during
planning. No item/money creation to satisfy a failed policy. No automatic control
of player characters. Existing saves receive schema migration, not unsolicited
policy activation. Persisted due work must neither disappear at a batch limit
nor retry forever at the same timestamp. Existing receipts and outer write
transactions remain authoritative. A release requires the frozen full source
and independently extracted ZIP to pass the existing gates.
