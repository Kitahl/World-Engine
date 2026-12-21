# World Engine 5.7.0 — Autonomous Civilization

Development candidate; qualification pending. The delivered 5.6.0 archive is unchanged.

## Player mechanisms patch — 2026-09-13 (source candidate)

- PBEM policy is retained but disabled by default, as requested. Canonical
  contracts, bound-character authorization and domain mechanics remain active.
  Companion Settings now provides an immediate persistent PBEM compatibility
  switch; normal play does not require an environment variable or restart.
- Every completed enclosed ConstructionKernel building now receives a deterministic
  canonical child interior and route. Open works must explicitly remain
  non-enterable. Generated/registered service buildings
  use the same primitive, and eligible old saves receive an idempotent sidecar
  migration without changing historical receipt hashes. Roads and other
  non-enterable route infrastructure remain outside the interior model.
- Add public housing, finite-resource foraging and voluntary informal-group
  workflows using the existing construction, inventory and organization systems.
- Add scoped pending-image-cue recovery and optional recorded-image association
  with accepted presentations. No pixel certification or automatic native
  ChatGPT text/image co-presentation is claimed.
- Refresh executable action contract to WE-ACTION-CONTRACT-1.4. Existing saves
  are not reset or automatically assigned new development rights.
- Add an optional typed original-world `spatial_brief` for starting terrain,
  compatible climate and nearby/regional scale. Generation selects a real map
  cell and preserves authoritative WESPACE roads, hydrology and distances.
  Omitted briefs retain legacy generation and digest behavior.
- Reject incompatible non-combat public actions before time planning while an
  active combat is unresolved, so denials apply zero time and no state change.
- Qualification of this source candidate is incomplete; this section does not
  supersede actual final packaged-artifact test receipts.

- Add a durable, transaction-bound civilization coordinator with deterministic due times, bounded candidate fallback, private decision receipts and authority checks.
- Provision settlements through real Economy inventory, municipal funds and public markets. Replace the configured abstract food-market sink before the first economy hour to prevent double consumption.
- Plan physical service, housing and water projects from measured needs through Construction, Politics escrow and Population labor. Completed and destroyed structures update the corresponding real capacity.
- Reserve eligible development sites only during opted-in original-world generation. Existing/canonical worlds are not cleared or replanned.
- Form explicitly eligible guilds from real local members and contributions. Reuse succession; dissolve only empty eligible organizations with no outstanding owned operations. Preserve assets and history.
- Respond to explicitly authorized matching diplomatic proposals. Research programs require authored prerequisites, resources, labor and elapsed work; adoption applies a bounded producer effect once.
- Blend public aggregate culture/faith affiliations only after actual delivered trade or positive migration. Freeze boundary inputs so scope order cannot change outcomes; never read private NPC beliefs for this operation.
- Enable a versioned profile through normal original-world bootstrap and the headless controller. Low-level omitted profiles and existing saves remain opt-out.
- Add a bounded setting-source research step to the ChatGPT instructions when browsing is available. Searching does not install a canonical pack or establish complete setting fidelity.
- Add additive schema stage 29, including item policies, equipment and maintenance. Keep all five public Action operation IDs and the existing save lifecycle.

## Item-management expansion

- Recurring NPC consumption uses existing Agency/MOP execution, persisted need thresholds, cooldown and hysteresis. No automatic player control.
- NPC restocking and faction supply use real wallets, stock, authorized members and existing Economy shipments.
- Explicit creature profiles define manipulators, body compatibility and equipment slots. Authored unit increments and optional carrying limits apply to canonical inventory writes.
- Persistent physical equipment supports equip/unequip, server-authored Rules activities, finite charges and durability, and opted-in NPC loadout priorities.
- Authored repair/recharge service jobs reserve real inputs and finish on the simulation clock. Job controls and owned equipment discovery use the existing public turn endpoint.
- Original-world bootstrap can enable the versioned humanoid item profile; existing saves remain opt-in.
- Actor-safe plan suggestions and optional catalog-hash negotiation support the refreshed WE-ACTION-CONTRACT-1.1 contract.
- New headless sessions reuse the app item-profile defaults without retrofitting existing sessions. Confined mission-offer reads retain bounded actor-safe offer IDs and explicit empty results, with truncation disclosed.

The user resumed qualification after the feature-first pause. Focused behavioral
checks and isolated gameplay now run against these additions. Final source and
extracted-package gates remain authoritative; older receipts cannot qualify a
changed source revision. See RELEASE_QA_REPORT_V570.md and the generated handoff.

## Canonical action/PBEM integration

- Versioned executable contracts generate public capability schemas and strict
  validation; refresh ChatGPT's imported schema and instructions together.
- Read-only actor-scoped references and structured recovery errors replace
  hidden field requirements and reference-existence disclosure.
- Public movement, combat and owned activities recheck authority/conditions at
  commit. Chained actions that become available are charged authoritative time.
- Bound-character image views, inventory-grounded gear, actionable scene
  context and successful-play save timestamps are regression-tested.
- Public short-rest hit-die spending is explicitly unavailable until a stored
  authoritative die definition exists. Trusted domain setup is not removed.

## Simulation scope

This is policy-driven autonomy over the existing RPG simulation, not full Civilization, Crusader Kings or Dwarf Fortress parity. Arbitrary nation founding, autonomous war adjudication, unrestricted invention, automatic infrastructure-network expansion, unlimited individual-population simulation, and a general adaptive level-of-detail scheduler are not implemented here. Public affiliations are not private beliefs. Old saves are not silently assigned new policy or rewritten geography. Source and clean-extracted release qualification must pass before a release ZIP is called ready.
