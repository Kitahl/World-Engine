# World Engine continuation handoff — 2026-09-17

## Purpose

This branch transfers the World Engine implementation context to another account or engineering session. It is not a release claim.

Original local workspace:
C:\Users\tombl\Documents\Codex\2026-08-30\we-a\work\World-Engine

Do not replace that working tree with a fresh clone until its uncommitted work has been backed up and committed. Do not commit player saves, runtime databases, API keys, tunnel configuration, logs, .venv, caches, or machine-local settings.

## Critical current status

- The user explicitly paused tests, simulations, compilation checks, release verification, and browser/MyGPT QA while implementation continues.
- A previous frozen-source 52-test batch predates the work below; it does not qualify the current source tree.
- No fresh release ZIP, full-source suite, clean-package suite, deployment, service restart, live-save mutation, or refreshed GPT Action schema is claimed here.
- PBEM is disabled, not deleted. Canonical contracts, actor/save binding, reference safety, domain feasibility, revision handling, and authoritative execution stay enabled.
- The original session encountered Windows sandbox ACL failures before browser access. Treat that as an environment boundary until reproduced elsewhere.

## Source work completed locally but needing Git recovery

### 1. Party combat — WE-ACTION-CONTRACT-2.15

Public combat accepts exactly one controlled character plus one to eight local NPC opponents. The server can add up to four eligible, consenting companions. It owns side, initiative participation, actions, targets, movement, rolls, damage, and resource use.

- Stored public sides are frozen; a companion cannot turn hostile because later contract state changes.
- next_turn performs a bounded server-owned NPC sequence until the player is current or combat ends.
- Only missing/incapable/nonlocal/inactive-role NPCs may skip. Missing action/position/target or Rules feasibility is an explicit rollback, never a free pass.
- Companion readiness reads actual NPC-owned Rules attacks. No attack, item, or damage is invented.
- Public Rules suggestions use frozen sides and do not suggest attacking player-side companions.

Main files:
world_engine/action_contracts.py
world_engine/turn_router.py
world_engine/engine.py
world_engine/action_proposals.py
world_engine/player_companions.py
world_engine/npc_combat.py
GPT_INSTRUCTIONS.md
CUSTOM_GPT_INSTRUCTIONS_V570.txt
scripts/release_verify_v570.py
docs/COMPANION_COMBAT_IMPLEMENTATION.md

### 2. Government succession

One canonical owner now keeps an active polity's government office and factions.leader_id synchronized.

- One eligible NPC successor fills; several candidates become contested; none becomes unfilled.
- Characters are never auto-appointed. A vacancy offer requires trusted office policy v1.1 with vacancy_succession_enabled=true, followed by private consent and revalidation.
- Succession grants only exact office/membership/leader identity — never funds, assets, land, forces, followers, orders, or general sovereignty.
- NPC and character death paths share this owner.
- Reconciliation is bounded to 32 government roles per immediate transaction; overflow persists and drains through Politics daily processing.

Main files:
world_engine/political_succession.py
world_engine/politics.py
world_engine/world_layers.py
world_engine/rules.py
world_engine/organizations.py
world_engine/organization_offices.py
world_engine/organization_office_authoring.py
docs/POLITICAL_SUCCESSION_IMPLEMENTATION.md

### 3. Business operating lifecycle

The existing player.business.interact provider adds opt-in actions enable_lifecycle, disable_lifecycle, and recover for already-authored producers.

- No retroactive charges to existing saves.
- Overhead transfers only canonical balances to validated real counterparties.
- NPC life remains the sole payroll writer; the business code only observes explicitly linked jobs for solvency.
- Due receipts, bounded catch-up, pause/recovery, and exact paused-clock handling prevent duplicate charges.
- Production stops while complete due periods remain unpaid.
- Disable/re-enable cannot erase outstanding obligations.
- This is not a full lease, debt, tax, credit, demand, or commercial-law model.

Main files:
world_engine/economy.py
world_engine/business_operating_costs.py
world_engine/player_business.py
world_engine/business_setup.py
docs/BUSINESS_LIFECYCLE_IMPLEMENTATION.md

## Earlier work that must be preserved

Read these before adding substitutes:
docs/CONTINUATION_RELEASE_WORK_2026_09_15.md
docs/PLAYER_LIFE_MASTER_CHECKLIST.md
docs/MAJOR_SYSTEMS_IMPLEMENTATION_QUEUE_2026_09_16.md
docs/MAJOR_SYSTEMS_QUALIFICATION_2026_09_16.md
docs/REMAINING_IMPLEMENTATION_2026_09_13.md
docs/AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md
docs/EMERGENT_LIFE_IMPLEMENTATION_STATUS.md
docs/EMERGENT_LIFE_GAP_LEDGER.md

The recorded checklist evidence stays 29 verified / 91 partial / 38 missing. Source integration alone must not change that.

## Transfer procedure

1. On the original machine, back up the workspace first.
2. Capture git status --short, git diff --binary, git diff --cached --binary, and git ls-files --others --exclude-standard. Preserve a binary patch outside the repository.
3. Review each untracked file. Stage only source, docs, intentional tests, schemas, and package metadata. Exclude databases, saves, keys, .venv, __pycache__, tunnels, logs, and local user data.
4. Commit recovered work onto a branch such as handoff/implementation-2026-09-17. Do not reset, clean, force-push, or overwrite the original tree.
5. Once source is stable, regenerate both OpenAPI artifacts with scripts/export_openapi.py; ensure they, GPT instructions, and WE-ACTION-CONTRACT-2.15 agree.
6. Only after the user reauthorizes verification: run focused tests, full source suite, then qualification from a freshly extracted package. Report failures, skips, performance, and Windows/live-service boundaries separately.

## Non-negotiable invariants

- One executable public action contract; never reintroduce PBEM as a second hidden schema.
- Read-only actor-scoped reference resolution with safe indistinguishable unavailable outcomes.
- Discovery/planning never consumes resources, time, dice, stock, or reservations.
- Domain owners remain authoritative for money, inventory, Rules, employment, politics, time, and receipts.
- Bounded work plus durable deferred state, never unbounded cascades.
- Missing mechanics must fail explicitly; never narrate a failure as success.
- Custom/fan-fiction settings must not be blocked by canonical geography packs.

## Known remaining scope

This is not yet a universal, release-qualified simulator. Open or unqualified areas include general wildlife ecology, romance/family lifecycle, party supply sharing and broad tactics, elections/dispute resolution, generalized quest authoring, complete business/debt/tax law, large-scale LOD/performance qualification, release packaging, and real MyGPT verification.

## Important limitation

This remote branch publishes the handoff document. It does not prove that every local uncommitted source file has been uploaded; recover and commit the original working tree before treating the remote state as complete.