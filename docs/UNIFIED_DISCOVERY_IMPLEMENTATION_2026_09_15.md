# Unified discovery: research reconciliation and implementation

Status: implementation in progress, not release qualification.

## Evidence and decision

The supplied 2026-09-15 research report recommends a single safe discovery path,
canonical schemas, target bindings, fresh execution checks and automated audits.
Its package/version and effort estimates are research claims, not measurements of
this repository. No new dependency or policy engine is needed for the first seam.

Librarian doctor returned OK at commit
`542963cb10494e1694af03861b35594365df84a4`, catalog
`sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`,
snapshot `sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`.
Relevant catalog entities are runtime-action-routing, presentation and release-qa.
Its committed core index does not qualify dirty/untracked implementation; current
source and executable tests supply that evidence. The existing graph query found
action_proposals, action_contracts and action_references but is stale relative to
this work; graph edges are navigation, not proof of current runtime integration.

Existing compatibility map:

| Existing component | Supplies | Gap addressed |
| --- | --- | --- |
| public_action_registry/providers | Contract, reference, time, executor and projector hooks | Keep it; no parallel TargetBindingRegistry for identical hooks |
| action_proposals.propose_actions | Read-only safe canonical candidates, local targets and registered read entries | Previously attached only to plan, which enforce rejects |
| player.discovery.interact | Existing public provider and safe result projection | Add read-only `actions` branch through normal execute |
| public_projection | Closed safe entry index | Admit exact canonical defaults, never arbitrary context fields |
| action_references and domain executors | Fresh scoped resolution and authoritative mechanics | Do not grant authority from discovery or duplicate feasibility rules |
| checklist_runner and registry/entry tests | Isolated mapped tests and source fingerprints | Extend current checks; no automatic checkbox promotion |

## Accepted implementation scope

1. Existing `player.discovery.interact`, `action="actions"`; no new HTTP endpoint.
2. Optional query (500 characters), exact capability selector, candidate limit
   1..16. Filter before candidate truncation so other families cannot starve an
   explicitly selected market route. Existing finite registry bounds deeper read
   entries; this is not an all-target pagination implementation.
3. Reuse safe proposal generation without executing suggested actions. Return
   unknown authorization/feasibility rather than pretend references prove success.
4. Carry the existing revision/time snapshot informationally; execution retains
   current revision, reference, ownership, idempotency and domain checks.
5. Replace GPT instructions that require raw plan/context under enforce.
6. Add a deterministic connection audit which distinguishes registered hooks
   from legacy routes needing runtime witnesses. Do not infer mechanics from
   fields ending in `_id` or confuse caller operation IDs with world targets.

## Qualification boundaries

- This first action is out of combat, matching its existing provider policy.
  Combat discovery must retain a separately verified route; do not advertise
  this action as universally usable during combat.
- Provider discovery must not mutate game state, time, RNG, inventory or funds.
  Public execution can still persist ordinary turn/narrative audit receipts;
  those must be reported separately, not hidden in a claim of zero database writes.
- Runtime checks must cover direct market discovery with enforce on, returned
  calls validating against current contracts, selector isolation, hidden/foreign
  targets, resource/time preservation, and complete model-facing response size.
- The generated favor lifecycle has a passing all-enforce indirect dialogue
  discovery witness. It does not qualify the new direct discovery action.
- A registry audit cannot prove every target-bearing branch is wired or every
  checklist mechanic exists. Missing mechanics and public lifecycle witnesses
  remain separate work, followed by source suite, extracted ZIP and live MyGPT QA.

## External references actually consulted

Official Pydantic discriminated-union documentation was fetched through Context7
(`/pydantic/pydantic`, `docs/concepts/unions.md` and `docs/concepts/fields.md`).
The implementation uses the existing Pydantic dependency and the same tagged
union models that generate its validation schema. No package upgrades were made.
