# Canonical action contract / PBEM redesign

Status: IMPLEMENTED CORE; RELEASE QUALIFICATION IN PROGRESS. This document is not a release qualification.

## Approved architecture

One executable public action contract defines syntax, defaults, ranges and
conditional requirements. Its generated schema is the discovery contract.
Read-only actor/campaign-scoped reference resolution precedes authorization;
missing, foreign and hidden references must not become an existence oracle.
PBEM owns agency, control, permitted targets, locality and anti-forgery.
Domain providers own feasibility, mechanics and transactional consequences.
Planning grants no authority to skip execution-time checks.

No legacy request-shape compatibility is required. Existing saves must remain
protected. Preserve the current public Actions unless a demonstrated need
requires an interface expansion. GPT schema and instructions ship together.

## Work ownership

- Sol: executable contracts, catalog and router integration, contract tests.
- Terra: read-only references, PBEM separation, privacy/authority tests.
- Sol: image equipment grounding and player-safe scene projection tests.
- Root: API diagnostics, client handoff, independent integration and release gates.

All workers preserve existing source changes and domain transaction guards.

## QA loop 3 disposition rules

The submitted report tested 5.6, not the current 5.7 working source. Reproduce
each claim before assigning current failure status. Existing weather,
location-history, public-catalog and route-reference repairs require regression
coverage, not replacement based on stale observations.

Keep the explicit wait ceiling distinct from aggregate turn time. Fractional
economy quantities remain valid where supported; stock and funds are dynamic
feasibility. A non-mutating inspection alone does not establish a defective
last-played timestamp. Preserve bounded quest draining and disclose backlog.
Image descriptions must not invent persistent mechanical equipment. Returned
IDs identify objects; they never independently grant permission to use them.

## Required release evidence

1. Per-capability valid fixtures and schema/reference/authorization mutations.
2. Non-mutation of gameplay state during planning, including RNG and resources.
3. Execution-time state changes, idempotency, dependencies and conservation.
4. New game, multiple saves, character selection, resume and reopen via public API.
5. Isolated week/month cascades and full model-facing response-size measurements.
6. Complete source test suite and independently extracted ZIP qualification.

Report exact commands, counts and artifact hashes after execution. Do not add
overlapping test counts or substitute historical green receipts for current
source. Windows UI and live external services remain separately qualified.

## Implemented contract and review findings

`world_engine/action_contracts.py` defines WE-ACTION-CONTRACT-1.1 for all 16
advertised public capabilities. Pydantic generates the same self-contained
input schemas used by strict validation. Public alias action defaults are
shared with the router; unknown fields and caller-owned mechanics are rejected.
`action_references.py` performs actor-scoped read-only resolution;
`action_errors.py` defines safe structured stage/recovery envelopes.

PBEM delegates syntax to that contract and checks player authority. Existing
providers retain stock, money, mechanics and transaction ownership. Public
movement, combat and activity commits recheck changing conditions; trusted
internal callers retain explicit setup capabilities. A newly available action
is recosted before execution instead of inheriting a zero-time preflight denial.
This closes a reproduced chained-movement case that previously charged only
90 minutes for a 225-minute journey.

Final responsibility cleanup moves actor/RulesKernel-derived check preparation
into `player_checks.py`; PBEM delegates and the existing provider still rolls.
Wait syntax and range validation use the canonical contract only. The internal
legacy numeric adapter path is not publicly reachable: schema 1.1 rejects
caller-selected modifiers before authorization or mechanics. No new endpoint,
opaque capability token, inventory ledger or simulation clock is added.

Public image cues use the bound save character and local references. Gear
comes from authoritative equipment/inventory rather than invented mechanical
items. Local player-scene context carries supported exits/services/affordances.
Successful non-replayed mutating play updates the matching save timestamp;
read-only requests and repeated selection do not impersonate successful play.

Public short rests currently cannot spend hit dice: the saved rules model has
no authoritative hit-die formula. The schema explicitly exposes this limitation
instead of accepting a caller-authored formula. This does not establish parity
with every tabletop rest rule or unrestricted 4X simulation.

No production save has been used as a test world or reset by this work.
