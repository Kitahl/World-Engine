# World Engine 5.6.0 — Emergent Life

Release preparation. A distributable is approved only by a successful
`WORLD_ENGINE_V560_HANDOFF.json` for that exact archive hash.

- Connected bounded NPC goal activation, opportunity/role goal synthesis,
  funded elapsed employment, commute validation and incapacity/death cleanup.
- Added faction-backed organization memberships, roles, objectives and NPC
  succession without replacing faction identity or financial ownership.
- Added explicit generated age-band/mortality profiles and conservative
  aggregate-to-named population materialization. Old unknown ages stay unknown.
- Connected funded Politics construction to persisted local map lots, physical
  tiles and services; destruction disables the bound service and retains ruins.
- Connected condition-generated, NPC-issued funded missions to existing Agency,
  MOP and Quest transition receipts, with explicit player acceptance.
- Added paid or explicitly waived elapsed teaching through existing Rules,
  Economy and Politics. Completion/refund and grants are receipt-backed.
- Added strict sender-belief information transfer and actor-bound, replay-safe
  wait interruption/resume/cancellation.
- Added `institutions.interact` within existing `resolveTurn`; all five public
  Action operation IDs and campaign/save lifecycle modes remain intact.
- Repaired advertised investigation routing with a narrow actor-bound affordance
  action. Constrained default-local institution mission completion to its region.
- Aligned public and headless new-game work/demographic defaults, and prepared
  compact updated ChatGPT instructions.
- Reduced repeated schema audits and event-cursor sorting in measured scheduler
  paths. Included a hash-pinned private Windows x64 SQLite 3.53.4 runtime and safe
  rollback-journal fallback for older already-loaded/platform runtimes.
- Added reviewed-source-manifest packaging with full source and clean-extracted
  gates. No databases, test worlds, private configuration or credentials belong
  in the release archive.
- Fixed startup readiness skipping missing map dependencies: all declared runtime
  imports and the Mapwright/NumPy pins are checked before and after repair.

Schema stage 27 is additive. No existing player campaign is regenerated, reset
or replaced by this update.

Scope: these are bounded, owned-domain emergent-life adapters, not a claim of
complete Civilization/RimWorld/Crusader Kings/Dwarf Fortress parity. Automatic
city planning, broad spontaneous polity/culture/technology evolution and
multiscale population LOD remain separate work. Travel remains atomic; only
explicit waits are interruptible here. See the build and QA reports for limits.
