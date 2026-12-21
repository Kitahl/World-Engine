# Major systems implementation queue

Historical assignment list. See [current plan review](SYSTEM_PLAN_CROSSWALK.md) and [current evidence](DOT_CHECKLIST_INDEX.md) before assigning work.

User priority: finish the eight major systems top to bottom. Reuse existing
mechanics, connect the public player path, and defer small feature work.
Implementation precedes the next consolidated qualification run. Source changes
are not checked-off gameplay evidence and do not change the 29/91/38 ledger.

## Execution order and ownership

The host allows root plus three simultaneous workers. Eight system assignments
therefore run in successive batches, not eight concurrent browser/model workers.

1. **Living-world simulation** — Sol high, `major_01_living_world`: canonical
   scheduling, environment/population/resource consequences and bounded catch-up.
2. **Economy and production** — Sol high, `major_02_economy`: production inputs,
   outputs, labor, money, business and farming integration through existing owners.
3. **Civilization and politics** — Sol high, `office_consent_bridge`: lawful
   political authority from trusted content through existing NPC Agency into
   player consent and canonical office transfer. Existing warfare/settlement
   mechanics are reused; this appointment slice does not complete the category.
4. **NPC and social life** — Sol high, `office_consent_bridge`: persistent social consequences, independent
   NPC decisions, companions and consent; no invented consent or outcome.
5. **Combat, crime and consequences** — Sol high, `major_01_living_world`: server-owned activities,
   participants, victim state, evidence and justice aftermath.
6. **Exploration, geography, interiors and travel** — Sol high, `major_02_economy`: canonical physical
   access, routes, time, arrival and usable interiors; no graphics in this pass.
7. **Progression and setting mechanics** — Sol high, `office_consent_bridge`: optional typed Rules content
   import and authored advancement/teaching, without a mandatory canon-pack gate.
8. **Quests and persistent campaigns** — Sol high, `major_01_living_world`: objectives, deadlines, rewards,
   changed-world consequences and safe save/character lifecycle.

Root owns shared engine/app/authoring/registry/contract/export integration and
cross-worker invariants. Workers must send an exact seam before crossing ownership.
Each assignment produces a source-only implementation note naming what remains;
no worker may equate one successful hook with an entire major system finished.

## Shared invariants

- One canonical simulation clock and transaction boundary.
- Existing domain owners retain inventory, funds, mechanics and outcomes.
- Discovery/planning remain read-only; execution rechecks changing conditions.
- Finite resources, bounded work, durable receipts and no duplicate rewards.
- Hidden/foreign references stay unavailable, not distinguishable in public errors.
- Existing saves are preserved; new defaults do not retrofit player campaigns.
- No new cloud model/provider upload authority is inferred from this work order.

## Reuse and evidence

Librarian doctor and native MCP responded at commit
`542963cb10494e1694af03861b35594365df84a4`, snapshot
`sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`.
Root read the complete Librarian README, manual and MCP setup guide. Ownership,
impact, conflicts and declared lifecycle were queried, not just context search.
Core catalog has 11 entities; SCIP/dynamic-risk coverage is NOT_MEASURED. Dirty
source is invisible to the authenticated index, so source reads decide current
implementation. No index rebuild/commit or scanner suite is needed to pretend
today's work is indexed. Existing graph is navigation only, not proof of absence.

FOIL is used in solve-first mode: close real missing mechanisms, distinguish
source integration from observed gameplay, and avoid repetitive audit loops.
Governed Bastion/FOIL live execution remains unverified; native Sol/Terra are the
actual workers. The earlier broader-context-sharing question remains unanswered.

## Current source checkpoint

The office kernel and bounded trusted authoring import are connected. Root
registered its public descriptor, installed its additive schema, aligned active
contract headers to 2.14, and performed ordinary OpenAPI artifact generation.

Source changes completed in this wave also repair recursive economy quotes,
connect business/farm outputs to bounded public sale discovery, activate newly
created domains during long simulation advances, persist social-attempt memories,
and schedule explicit opt-in companion consent reviews even without paid jobs.
Companion reviews honestly use the existing daily cadence (multiples of 24 hours).

Combat-to-justice reporting is now connected at the damage-time owner and remains
explicit-policy/default-off; ordinary damage must not be assumed criminal.
Travel preview redaction/distance reporting and its separate actor-context graph
projection are integrated. Optional typed setting mechanics import is connected
to atomic authoring. Quest due-event consumption now handles future-ID gaps and
defers deadline settlement while due events remain in its bounded backlog.
Both shipped Action schemas were regenerated successfully from this source.
These are integration slices, not claims that eight complete feature families or
the entire checklist are finished.

## Qualification checkpoint (supersedes source-only status above)

The consolidated private-environment run passed 52 tests with zero failures,
errors or skips and no source drift. It includes fixes discovered during testing:
quest deadline ordering, teaching waiver validation, civic-levy namespace lookup,
truthful bootstrap error classification and route-result budgeting. See
`MAJOR_SYSTEMS_QUALIFICATION_2026_09_16.md` for exact evidence and limits.
Actual MyGPT remains blocked before page access by browser-controller Windows
sandbox ACL initialization. No release ZIP or complete checklist claim is made.
