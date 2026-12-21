# World Engine 5.7 — item expansion handoff

Date: 2026-09-05. Status: feature integration complete for the bounded item-management slice. The user subsequently authorized behavioral and release qualification; current evidence is recorded in RELEASE_QA_REPORT_V570.md and the final generated package handoff. This feature checkpoint alone does not certify a ZIP.

## Implemented and connected

- Recurring NPC consumption: persisted thresholds, hysteresis, cooldown and episode identity; existing Agency/MOP performs the actual consumption. Policies reconcile after Agency so successful relief can re-arm the next episode.
- Local NPC restocking and faction supply: existing Economy stock, wallets, member/role authorization, reserve budgets and actual route shipments. A failed policy does not mint supplies or money.
- Explicit actor physiology: body tags, manipulators, slots and diet. Optional authored unit increments and carrying capacity are enforced by canonical inventory writers. Unknown weight is not treated as zero under an enabled capacity constraint.
- Persistent equipment: equip/unequip, existing-unit reuse, authored Rules activities, charges and durability. NPC loadout preferences only manage eligible owned gear and do not control the player.
- Repair/recharge: authored service jobs reserve finite materials/Rules resources, lock the physical unit, settle on the world clock and support interruption/cancel/resume. Service labor uses explicit concurrent `maintenance_capacity`; it does not consume the owner's personal activity time. Owner-ledger carrying burden remains conservative while the service holds the item.
- Automatic NPC maintenance: explicit ordered preferences can request service for existing damaged/depleted, unequipped gear. Active/interrupted jobs prevent duplicate orders. Combat/dead actors are excluded; unmet prerequisites block with a private receipt. Overflow work is deferred, not dropped. No automatic stripping of equipped gear or general condition interpreter is claimed.
- New-game activation: current original-world bootstrap can enable `WE-ITEM-HUMAN-1.0`. Existing saves get additive schema 29, not unsolicited policies or new inventory. Non-humanoid settings require their own explicit profile or disabling the humanoid default.
- Player interface: canonical `equipment.interact` commands, actor-scoped equipment/service discovery, and the existing Companion character panel. No new public endpoint or separate item-management sidebar.
- Contract/setup: `WE-ACTION-CONTRACT-1.1`, optional expected catalog hash with typed refresh recovery, and both shipped Action schema templates generated from the same source. GPT instructions use actor-scoped context reads for equipment discovery.
- Scene/action additions: bounded persisted streets/landmarks and provenance; read-only plan suggestions from existing schemas and resolved local choices. These do not create entities or authorize new mechanics.

## Build work performed

Changed Python integration modules compile. The Companion JavaScript passes syntax checking. The Action schema exporter completed using its disposable database and refreshed both shipped templates; it did not open the player's save or connect a tunnel.

No behavioral suites ran during the earlier user-requested feature-only phase.
Qualification subsequently resumed: focused item tests, real public equipment
transport, and week/month gameplay/stress fixtures have now executed. A maintenance
replay receipt flag was repaired. See the latest qualification report; historical
receipts alone remain insufficient to qualify the final source or archive.

## Configuration and scope

See [ITEM_MANAGEMENT_GUIDE.md](ITEM_MANAGEMENT_GUIDE.md) for trusted configuration and player requests, and [ITEM_MAINTENANCE_POLICIES.md](ITEM_MAINTENANCE_POLICIES.md) for opt-in recurring maintenance. Read-only proposal behavior is in [ACTION_PROPOSALS.md](ACTION_PROPOSALS.md).

“Item-management brain” here means bounded policy-driven decisions integrated with existing owners, not an unrestricted planner capable of inventing arbitrary item uses, crafting recipes, storage strategy or player delegation. The broader civilization roadmap still excludes unrestricted nation founding, war adjudication, road/tunnel-network expansion and arbitrary invention. The two QA reconciliation ledgers retain partial boundaries such as general scene interiors, universal epistemic typing and parent-action time inheritance; this feature pass does not mark every report recommendation closed.

Final qualification must use the frozen source and a freshly extracted package.
See [EXPANSION_QUALIFICATION_PENDING.md](EXPANSION_QUALIFICATION_PENDING.md).
Only the generated final package handoff can supersede that pending release gate.
