# World Engine 5.7.0 build report

Date: 2026-09-05. Status: feature integration complete for the documented bounded
scope; gameplay, stress and final package qualification resumed at user request.

Original-report follow-up adds protected player-scene context, transactional
arrival memory/discovery, explicit classless generated starts with real starter
provisions, and population/image projection repairs. Both original reports have
numbered reconciliation documents under `docs/QA_*_RECONCILIATION_V570.md`.
Skill checks now derive their ability server-side; caller skill/ability pairs
are rejected by the same canonical schema used for discovery.

The item expansion now includes recurring consumption, NPC/faction procurement,
explicit creature profiles, equipment/loadout policies and same-ledger carrying
constraints. Timed service maintenance and opt-in autonomous NPC maintenance
policies are now integrated. This is bounded, policy-driven management, not arbitrary item
reasoning, crafting or unrestricted faction/creature behavior. Existing saves
remain opt-in. See `docs/ITEM_MANAGEMENT_GUIDE.md` and
`docs/EXPANSION_QUALIFICATION_PENDING.md`; older results below are historical.

## Canonical action-contract update

WE-ACTION-CONTRACT-1.4 supplies executable schemas, including equipment, for advertised
public capabilities. Public discovery, strict validation and headless aliases
share the same definitions. Read-only reference resolution precedes domain
execution. PBEM compatibility policy is retained but disabled by default;
canonical actor/save binding, reference safety and provider-owned mechanics
remain active. Providers retain their existing mechanics and transactions.

Review repaired movement/combat/dialogue interleavings, caller-authored activity
roll advantage, and a chained-movement zero-time defect. Public image cues use
the save-bound character; equipment descriptions use persisted inventory.
Structured errors identify schema, availability, authorization, feasibility,
revision and dependency stages without serializing private diagnostics.

Original time-plan digest/totals remain immutable; refreshed execution estimates
and applied totals are separate. Public explicit wait and aggregate time limits
remain distinct. Caller-selected generic-check advantage is not admitted;
trusted rule effects and authored activities retain their own mechanics.

See `docs/PBEM_TEN_LOOP_RECONCILIATION.md` and `RELEASE_QA_REPORT_V570.md` for
evidence and scope limits. Packaged qualification is authoritative only when the
generated `WORLD_ENGINE_V570_HANDOFF.json` reports all gates passed. Source
development reports alone are not a release claim.

## Baseline and architecture

The starting point is the reviewed 513-file 5.6.0 source manifest, not a guessed Git tag or an older research package. The delivered 5.6.0 ZIP and its verification evidence remain untouched. See `docs/AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md` for the reconciled plan.

Implementation reuses the existing Economy, Population, Politics, Construction, WESPACE, Organizations, Agency and Simulation owners. The new coordinator owns only policies, due work and private decision receipts. It does not create another currency, territory, population or campaign-clock authority. No new runtime dependency was adopted.

## Implemented paths

1. Indexed due scopes execute at logical world-time boundaries, with bounded candidates, deterministic ordering, savepoints and immutable retry identities. Failed proposals/execution cannot leak SQL mutations or queued world events. A blocked top candidate does not permanently starve feasible lower candidates.
2. Economy provisions actual settlement stocks using explicit budgets and market policies. Demand takeover restores correctly when disabled and rejects competing provisioning scopes.
3. Settlement planning spends actual currency/material/labor commitments, selects legal map sites, and starts existing physical construction. Housing/water/services contribute through Population and lose their contribution on destruction.
4. Organization formation uses real residents and contributions; succession remains owned by Organizations. Safe dissolution requires no living active members and no outstanding economic, territorial or work commitments. Faction identity, balances, assets and history survive.
5. Diplomacy uses exact authored proposal response rules. Research is a funded, timed Politics project with explicit foundational/prerequisite data and one-time bounded Economy adoption.
6. Public culture/faith shares blend from real contact, using immutable public boundary aggregates. Missing source data is not invented; private beliefs are not consumed.
7. Normal original-world new games and headless setup install the versioned profile atomically after authoring validation/promotion. Existing saves retain behavior unless deliberately configured. The current ChatGPT instructions retain schema-first lifecycle handling and add conditional, bounded source research.

## Review findings repaired during development

- SQL rollback alone did not retract queued emitted events: buffer and flush only successful candidate events.
- Missing general labor availability prevented the first valid municipal project: reconcile real unused labor through Population.
- First-day abstract market demand could consume food before provisioning takeover: install takeover before the first Economy hour.
- Multiple enabled economy scopes could overwrite restoration markers: require one per settlement.
- Procurement diagnostics could reveal account details publicly: keep faction-private audit evidence and test player projection.
- A permanently blocked first candidate could starve feasible work: bounded rollback-safe fallback.
- Read-only proposal generation could mutate data: enforce and test proposal purity.
- Generated policy installation duplicated territorial control: reuse the control already authored/promoted by Politics.
- Destroyed autonomous structures retained an occupied planning footprint: release only the exact owner-bound autonomous footprint, preserving manual construction compatibility.
- Proposal expiry and daily scheduling order disagreed: expired proposals are excluded before attempting a response.
- Culture used ETA, invented missing source affiliations and updated only one dimension: use actual delivered events, skip unknown source dimensions and apply all eligible dimensions atomically.

Independent review also found and closed road overlap, missing development-reserve provenance and oversized removed-lot IDs. A bounded, original-generation-only road/water-safe annex preserves existing geometry; no space yields a valid empty reserve. Organization dissolution now also blocks pending proposals and active military/legal responsibilities instead of silently abandoning them. Enabling graphical maps in the headless controller exposed output overflow with an incorrect successful exit code; the text projection now omits only SVG artwork and fails with a nonzero exit status on overflow. Qualification reports distinguish targeted evidence from a complete release pass.

## Final player-mechanism integration checkpoint — 2026-09-13

- PBEM-off is now a visible persisted Companion setting. It disables only the
  retained compatibility policy; the canonical public action boundary remains
  mandatory. Capability/result projections report both states independently.
- Enclosed construction, enterable autonomous settlement projects, player
  structures and housing converge on the existing canonical interior lifecycle.
  Open infrastructure remains non-enterable. Registered service
  buildings (including generated lodging) now receive the same child-location
  and route binding. Schema stage 31 backfills eligible older buildings while
  preserving their immutable historical construction receipt identity.
- Original-world bootstrap accepts an optional closed `spatial_brief` with
  starting terrain, a compatible Mapwright climate and either `nearby` or
  `regional` relationship scale. The generated starting location is a real
  matching cell; stored WESPACE roads, hydrology and distances stay authoritative.
  Omission preserves the legacy payload and digest exactly. No canonical-setting
  pack, keyword inference or caller-authored coordinates are required.
- Canonical public availability now rejects economy, dialogue, housing,
  wilderness, organization and other incompatible out-of-combat actions before
  action-time planning when combat is active. A denied long action applies zero
  time and no mutation.
- Historical PBEM-on regression fixtures explicitly opt in where they test the
  compatibility policy. Default public/headless gameplay accepts successful
  canonical actions while PBEM is off.
- The Repository Librarian catalog contains 11 owned subsystem entities and
  passed doctor, index rebuild and a bounded context query. It maps committed
  repository authority; it is not runtime or release evidence.
- Current focused evidence covers 57 spatial/remainder cases, 78 PBEM-off
  compatibility cases, 25 combat-denial cases and 32 adjacent repaired failures.
  Collections overlap other development receipts and are not a complete-suite
  total. The final packaged handoff remains the sole release claim.
- The first frozen-manifest package attempt reached 2,085 passed, 2 skipped and
  52 passing subtests before five copies of one stale v5.6 catalog-count
  assertion stopped packaging. The compatibility fixture now pins the reviewed
  40-capability catalog and its exact five repaired nodes pass. A new complete
  source and extracted-package run is still required.
