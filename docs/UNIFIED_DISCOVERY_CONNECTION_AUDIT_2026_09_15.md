# Unified discovery connection audit — 2026-09-15

**Status:** bounded source inventory and recommendation only.  No checklist row
is promoted here; no runtime test was run for this note.

## Scope and authority

This compares the player-safe, generic target-discovery proposal in the supplied
research note with the current working sources.  The note is design input, not
authority for a missing-feature claim.  The source files and contract tests named
below are the authority for the observations.

Repository Librarian was used as a navigation/currentness aid: `doctor` reported
the World-Engine catalog healthy at committed identity
`542963cb10494e1694af03861b35594365df84a4` (catalog
`sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`).
It does not certify dirty working-tree source, semantic target coverage, or
gameplay completion.  All conclusions below were checked against the current
files named in each row.

## What is already connected

`PublicActionProvider` is a real one-descriptor connection point, not an
unwired graph node.  It requires an executable Pydantic object contract and
callable reference resolver, time quote, executor, and context projector;
router-owned time also requires a durable-receipt verifier
([public_action_registry.py](../world_engine/public_action_registry.py#L166)).
The production `PUBLIC_ACTION_REGISTRY` instantiates the registered player
providers ([public_action_providers.py](../world_engine/public_action_providers.py#L767)
and [legacy_life_action_providers.py](../world_engine/legacy_life_action_providers.py#L515)).
`action_contracts.py` imports that registry into its executable contract map,
while `resolve_action_references()` calls each registered provider's resolver
before falling back to legacy/direct capability resolvers
([action_contracts.py](../world_engine/action_contracts.py#L20),
[action_references.py](../world_engine/action_references.py#L617)).

The legacy public discovery object remains intentionally narrower.  It is a
state-free index of each enabled **registered** provider's declared or inferred
zero-input entry action; it publishes only the validated `{action: ...}` input
and explicitly says that execution revalidates actor, state, and resources
([public_turn_contract.py](../world_engine/public_turn_contract.py#L117),
[public_action_registry.py](../world_engine/public_action_registry.py#L137)).
That index itself has no selected target, authorization result, or feasibility
result.

| Surface | Actual connection | Boundary that remains |
| --- | --- | --- |
| Registered providers | Descriptor → generated schema → registered resolver/time/executor/projector. | A provider's entry action can lead to domain-specific options, but the generic index does not identify which later fields are safe target selectors or who supplies them. |
| Direct/hard-coded capabilities | The public allow-list and `_CONTRACT_TYPES` admit direct contracts such as movement, dialogue, economy, population, world time, and combat; `resolve_action_references()` has dedicated resolvers for them. | They are not iterated by `public_action_discovery_db()`, which iterates only `PUBLIC_ACTION_REGISTRY`.  They therefore have no generic entry or target route in that index. |
| Existing `player.discovery.interact` | Actor-bound observation/journal actions remain available; its frozen `actions` branch now calls `action_proposals.propose_actions()` and returns bounded canonical cross-capability candidates ([player_discovery.py](../world_engine/player_discovery.py#L778), [action_proposals.py](../world_engine/action_proposals.py#L170)). | It is a suggestion surface, not an authority grant: execution still owns current reference, resource, and feasibility checks. |
| Reference protection | Direct and registered paths collapse absent, inaccessible, and stale references to the public unavailable error; commit owners repeat mutable feasibility checks. | This validates a supplied reference.  It does not enumerate an actor-safe next reference or prove it is currently affordable/feasible. |

### Frozen shared-discovery seam

The frozen provider contract declares `player.discovery.interact` entry action
`actions` ([public_action_providers.py](../world_engine/public_action_providers.py#L155),
[public_action_providers.py](../world_engine/public_action_providers.py#L747)).
`PlayerDiscoveryKernel` now validates that action as read-only and dispatches it
to the bounded proposal generator; its result labels authorization and
feasibility as `unknown` rather than claiming a suggested action is executable
([player_discovery.py](../world_engine/player_discovery.py#L378),
[player_discovery.py](../world_engine/player_discovery.py#L778)).  This closes
the previously observed provider/kernel seam.  It does not promote any gameplay
checklist row or replace the domain's commit-time checks.

## Concrete target-discovery gaps (not claims that the backends are absent)

The following are routes the shared direct-discovery work should bind or
explicitly exempt.  “Unknown” is deliberate: capability availability is not
actor authorization or feasibility ([public_turn_contract.py](../world_engine/public_turn_contract.py#L90)).

| Contract / relevant selected fields | Existing source authority | Direct discovery status and required interpretation |
| --- | --- | --- |
| `actor.move`: `destination`; `space.route`: map/coordinates | `_resolve_location()` admits only actor-known or locally visible exits; `_resolve_route()` is a separate map path resolver ([action_references.py](../world_engine/action_references.py#L76)). | A local exit / known-location source exists, but the generic registered entry index does not name it.  Bind the safe projected exit/known-location route; do not expose arbitrary locations or map coordinates. |
| `npc.dialogue.context`: `npc_id` | `_resolve_npc()` requires a living, public, local NPC ([action_references.py](../world_engine/action_references.py#L119)). | Domain context can supply local NPCs, but no generic target binding declares that provider.  Bind only the visible-local projection; availability alone is not dialogue authorization or topic feasibility. |
| `economy.interact`: `market_id`, then `item_id`/`offer_item_id` for quote/trade/barter | Schema requires those exact IDs ([action_contracts.py](../world_engine/action_contracts.py#L292)); `_resolve_economy()` requires a public market at the character's location and validates listed items ([action_references.py](../world_engine/action_references.py#L142)). | This is the highest-value existing backend route: market/item browse can provide canonical IDs, but it is not in registry-only `action_discovery`.  Discovery must stage market first, then market-listed items; quantity is a bounded player value, not a discoverable entity.  Funds, stock, and final price remain **unknown until quote/commit**. |
| `combat.start`: `location`, duel `participants`, caller-chosen `combat_id`; `combat.next/end`: `combat_id` | `_resolve_combat_start()` requires the controlled character and local actors at the current location, and prevents cross-combat ID reuse ([action_references.py](../world_engine/action_references.py#L457)); lifecycle resolver requires a current participating combat ([action_references.py](../world_engine/action_references.py#L500)). | There is no generic combat target catalogue.  A binding can enumerate only currently visible local NPC candidates / owned active combat summaries, and must not fabricate a combat.  The `combat_id` is an operation identifier, not a discovery target.  This does **not** establish the checklist's full start/join/avoid/escape gameplay row. |
| `environment.interact`: discriminated location/tile/scene-feature/actor target; some actions also require a source | Explicit target/source unions are contract fields ([action_contracts.py](../world_engine/action_contracts.py#L209)). | Some safe local projections already exist, but a generic bridge needs per-variant bindings.  Do not treat a `target_key`, item source, event source, reason, or method as independently enumerable entity targets. |
| `agency.affordance.execute`: returned affordance ID | Existing route accepts an already-returned actor-scoped ID (see current contract/audit coverage). | Mark as **already target-bearing from its own local projection**, then test freshness/replay; do not replace it with global discovery. |

### Actorless or non-entity inputs that must not be forced into a target registry

Some allowed contracts are action parameters rather than a selected world entity:
`world.advance` needs bounded `minutes` (and optional `activity_id`), and
`rules.check` selects a closed ability/skill plus difficulty.  `population.inspect`
can use an optional location, while `visual.cue` has presentation trigger payloads.
Those need schema documentation or a domain route where applicable, not a false
“target discovery” requirement.  Likewise quantity, free text reason, combat
operation ID, coordinates, and action literals should be explicitly exempted
from a target-binding coverage rule.

## Largest remaining base-mechanism gaps

1. **Coverage beyond the implemented first actor-safe routes.**  The frozen
   shared proposal generator connects bounded local movement, dialogue, market,
   affordance, equipment and registered-entry routes.  Other target-bearing
   branches still need an explicit source-backed binding or non-entity
   exemption; this is an integration-coverage question, not evidence that their
   backend resolvers do not exist.
2. **Discoverable vs authorized vs feasible state.**  The present index reports
   contract admission only.  A shared response should keep at least those three
   states distinct, allow an honest `unknown` when quote/transaction-time facts
   decide, and require execution to revalidate.  Never translate a list entry
   into a promise of ownership, funds, stock, combat eligibility, or success.
3. **Checklist mechanisms still genuinely broader than this bridge.**  The
   master checklist itself leaves automated investigation/secrets (9/10/12),
   supported free-form mechanics (14), full start/join/avoid/escape combat (102),
   and state-grounded actionable prose/options (155) incomplete
   ([PLAYER_LIFE_MASTER_CHECKLIST.md](PLAYER_LIFE_MASTER_CHECKLIST.md#L78),
   [PLAYER_LIFE_MASTER_CHECKLIST.md](PLAYER_LIFE_MASTER_CHECKLIST.md#L249),
   [PLAYER_LIFE_MASTER_CHECKLIST.md](PLAYER_LIFE_MASTER_CHECKLIST.md#L322)).
   Separately, its base-mechanism summary names operational production, broader
   business, wildlife provenance/ecology, and recruitment/command/multi-actor
   orchestration as remaining work ([PLAYER_LIFE_MASTER_CHECKLIST.md](PLAYER_LIFE_MASTER_CHECKLIST.md#L347)).
   A target catalogue may make existing slices reachable; it cannot check these
   rows by itself.

## Smallest reuse-oriented recommendation

The frozen implementation follows the smallest reuse path: it extends existing
`player.discovery.interact` with a read-only cross-capability **action/target**
projection rather than adding a parallel endpoint.  Its bounded proposals use
the existing safe local source projections and preserve separate
discoverable/authorization/feasibility semantics.  Future bindings should keep
the same rule: associate only true selector fields with actor-safe projection/
resolver functions, omit hidden targets, retain `unknown` where quote/commit
decides, and leave authoritative resolvers as the final check.

## Machine-audit reuse plan

No new benchmark subsystem is needed for a first gate.

1. Extend `tests/test_canonical_action_contracts.py` so every admitted contract
   selector is classified as a binding or an explicit non-entity exemption.
   Derive the input shapes from `action_input_schema()`/the existing adapters;
   do not keep a second handwritten capability list.
2. Extend `tests/test_public_entry_sweep.py`'s existing all-provider,
   router-and-enforce read-only sweep to invoke the new discovery action and
   assert a stable, player-safe projection.  It currently proves only that each
   registered zero-input entry executes read-only
   ([test_public_entry_sweep.py](../tests/test_public_entry_sweep.py#L111)).
3. Reuse `tests/test_action_references.py` for each selected binding: a returned
   ID succeeds through the same resolver, while forged, hidden, remote, and
   stale IDs collapse to the existing unavailable response
   ([test_action_references.py](../tests/test_action_references.py#L96)).
4. Extend `tests/test_public_action_discovery.py` for read-only behavior,
   enforce-mode projection, deterministic scope/pagination, and the absence of
   hidden-canary/raw-context data.  Its current helper already asserts closed,
   validated, read-only entry metadata and enforce projection
   ([test_public_action_discovery.py](../tests/test_public_action_discovery.py#L160),
   [test_public_action_discovery.py](../tests/test_public_action_discovery.py#L215)).
5. Add these focused selectors to the existing `scripts/checklist_runner.py`
   manifest/evidence flow only after the tests exist.  Its header explicitly
   defines it as an evidence collector that neither edits source nor checks a
   checklist box ([checklist_runner.py](../scripts/checklist_runner.py#L1)).

The existing checklist report already characterizes its contracts group as
“Shared action syntax, reference and discovery checks; not proof that every
gameplay intention is implemented”
([report.json](../reports/checklist_runs/20260915T014737Z_734416cf/report.json#L26)).
That remains the appropriate interpretation until public, actor-specific target
and completion witnesses exist.
