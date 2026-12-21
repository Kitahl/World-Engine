# Autonomous civilization update — implementation plan

Date: 2026-09-05. Target: the next World Engine update, provisionally 5.7.0.
Status: core source implementation integrated; independent review and release qualification in progress. No new release qualified.

## Verified starting point

The delivered 5.6.0 source manifest identifies the baseline, including its
reviewed working-tree changes over commit
`46d44adfd4621c0cf701487ccbd99c3cd4e7e393`. Root compared every manifest payload
against the current source and found no differences before beginning this work.
The qualified ZIP SHA-256 is
`3f76ba969e7d6f3205bb16033ccce64033bd79dda788772e540a582e3032f70b`.
Schema 27 already includes employment, organizations, institutional obligations,
and physical construction integration. Its recorded source and extracted runs
each passed 1,325 tests and 52 subtests with one Windows symlink-privilege skip.
Those results describe the baseline; changed code requires new verification.

The earlier 5.6-to-6.0 research roadmap assumed schema 26. Its proposed versions,
tables and scheduler order must be reconciled with the existing implementations.
Its embedded instruction to build only one housing example is historical input,
not a limit on the user's current autonomous-civilization request.

## Product outcome

An RPG character can live in a society whose eligible residents and institutions
respond to observed needs: select plans, reserve actual resources, carry out
projects over world time, and respond to the consequences. The player's actions
remain selected by the player. Setting-specific policy data controls priorities,
allowed institutions, building types and development rules.

The required cycle is: local evidence -> authorized decision -> funded execution
through the owning domain -> physical/economic/social consequence -> reevaluation.
A receipt must explain a completed decision or why a due decision could not act.

## Implementation stages and completion evidence

| Stage | Work | Completion evidence |
| --- | --- | --- |
| 1. Resource accounting | Reconcile construction materials, funds, delivered stock, labor and competing reservations with existing Economy/Politics/Population owners. | Two projects cannot spend the same stock or workforce; cancellation/retry/reopen conserve actual resources. |
| 2. Settlement decisions | Derive housing/service/production/repair pressure, select eligible site/project, initiate through existing construction, and observe capacity changes. Add physical growth/infrastructure only through explicit existing map and route bindings. | A shortage creates a project without the test authoring that project; it completes, alters the map and reduces the measured shortage. Ineligible/unfunded/locked sites stay unchanged. |
| 3. Economic decisions | Use existing consumption, producers, markets and transport to respond to shortages, fund supported procurement and manage available productive capacity. | Actual inventories, shipments, prices, money and work change through their owners; absent stock and insolvency prevent impossible actions. |
| 4. Social/political development | Add causal organization formation and lifecycle over faction identity/membership; compose polities from actual controlled locations and legitimate government/leader relationships. Reuse existing strategic, treaty and military execution. | Founding requires real eligible members/resources/control; succession and dissolution preserve assets/history; territorial or treaty truth is never duplicated. |
| 5. Culture and knowledge development | Introduce setting-defined public culture/faith affiliations and prerequisite-gated research. Implemented contact comes from actual delivered trade or positive migration, not adjacency alone; effects use explicit owner bindings. | No contact produces no external diffusion; shares/counts reconcile; prerequisites and costs gate adoption; private knowledge stays private. |
| 6. Scale and history | Persist due scope work, deterministic ordering, bounded candidate budgets and retry/continuation. Keep aggregate populations aggregate and meaningful named people persistent. Summaries derive from existing events. | Equivalent supported chunkings and reopen produce equivalent canonical results; increasing represented headcount alone does not create one-row-per-person work; no silent overdue-work loss. |
| 7. Setup and public integration | Integrate policies with existing new-game/bootstrap/authoring and player-safe observation. Reconcile the requested setting-research step with source provenance and the available ChatGPT workflow. | A normal new game enables the supported autonomy without test-only calls; existing saves resume; current instructions and executable schema agree; five public operation IDs remain. |
| 8. Qualification and delivery | Isolated week/month positive and extreme scenarios, performance measurements, migration tests, source suite, reviewed archive and clean-extracted checks. | Publish actual results, source manifest, ZIP hash and any remaining feature limits; do not infer complete 4X parity from a passing fixture. |

Stages can execute in parallel only where file ownership and contracts are
independent. Every row remains open until its positive end-to-end evidence exists.
The full plan includes all stages; a foundational module alone does not close it.

## Integration contract

- Economy owns currency, inventory, production, consumption and shipments.
- Population owns cohorts, migration and aggregate labor. Existing NPC Life owns
  named jobs, employment occupancy and work reservations.
- Politics owns commitments, projects, territory, treaties and military state.
- Construction and WESPACE own building/map mutations and their service bindings.
- Organizations owns membership/roles over existing faction identity; Agency/MOP
  owns eligible named actors' executable goals and validated actions.
- Civilization coordination owns policy, due decisions and their receipts. It
  uses the caller's transaction, revision and logical boundary time; it does not
  independently commit or advance the campaign clock.
- Each decision is scoped to a real location and legitimate institution/actor.
  Operational observations must come from public local conditions or information
  the decision maker is authorized to use. Player context receives a closed,
  perception-filtered result.
- Canon locks protect authored geography/identity. Simulation changes such as
  legitimate damage or development need explicit eligible mutation contracts.
- New work created during a long advance must be scheduled within that same
  advance. A one-month request must not skip projects that daily requests would run.
- Policy-disabled saves retain their existing behavior. New settings use
  explicit versioned defaults; migration alone does not seed or reset a world.

## Reuse assessment

Primary reuse is the current World Engine kernels and their proven transactions.
The existing research package provides domain and acceptance references.
Unciv's construction automation and Freeciv's city AI provide inspectable
candidate-selection references; they are not adopted runtime code. Paradox's
performance account supports measuring population-object count separately from
represented people. External code is an adoption candidate only after an actual
compatibility, license and execution check; no new dependency is needed merely
to implement a local policy coordinator.

References inspected:

- https://github.com/yairm210/Unciv/blob/master/core/src/com/unciv/logic/automation/city/ConstructionAutomation.kt
- https://github.com/freeciv/freeciv/blob/main/ai/default/daicity.c
- https://www.paradoxinteractive.com/games/victoria-3/news/dev-diary-76-performance

## Ownership and verification

Root owns the plan, common coordinator contract, scheduler/engine/bootstrap
integration, public projection, integration fixtures and release decisions.
Sol physical lane owns construction/planning changes. Terra economic lane owns
economic adapter changes. Sol social lane owns organization/polity/development
changes. Exact file ownership is assigned before edits; shared owner APIs are
coordinated explicitly. Workers preserve each other's and the user's changes.

Changes to persisted state, balances, timelines and decision logic require an
independent review with concrete boundary cases. Root verifies claims from raw
receipts. Tests use isolated disposable data; no production save is a fixture.
Priorities are conservation, chronology/replay, isolation, player control,
measurable causal changes, and bounded execution. Feature implementation tests
must exercise the production scheduler, not only helper functions.

## Current implementation decisions and evidence

- Schema stage 28 adds policy scopes/receipts, research adoption, public-affiliation boundary data and additive organization status. Existing saves do not automatically gain policies or have geography regenerated.
- New original-world defaults enable economy, settlement, society, strategy, research and culture decisions. Exact setting/era reconstruction remains dependent on authorized source data and a validated canonical pack; browsing alone cannot create that guarantee.
- Three-settlement week/month whole advances match irregular chunking and reopen for compared gameplay state. A 20-settlement week drained all 840 due decisions across 120 scopes, including batches beyond the 64-scope per-call limit. The final integrated selection passed 30 tests in 180.35 seconds; full release qualification remains separate.
- Represented headcount and active object count are separate performance axes. The extreme-headcount case uses aggregate cohorts, not one NPC row per person. No universal real-time or unlimited-scale guarantee is made.
- Construction reserves use an explicitly opted-in development annex on valid land, with road/water clearance and unchanged existing wards, streets and lots. A genuinely full map has a valid empty reserve; lack of buildable space does not break setup. Independent geometry review passed 38 adjacent tests and repeated the former street/provenance/ID-boundary failures successfully.
- A funded normal generated settlement starts a project at the first daily boundary. Other settlements can correctly lack labor; those blocked receipts are resource scarcity, not success or a reason to grant free labor.
- Headless setup needs text-safe map metadata, not full Companion SVG artwork. An actual output-size regression is being fixed and separately tested before qualification.

## Explicit remaining feature scope

The implemented release slice does not establish arbitrary nation founding,
autonomous war adjudication, automatic road/tunnel network expansion, an open-ended
invention system or a general adaptive simulation level-of-detail scheduler.
Existing Politics control/treaty/military owners remain authoritative; this update
does not invent another polity store. Those broader roadmap capabilities require
their own authority, resources, execution contracts and positive end-to-end tests.
The entire roadmap is therefore not marked complete by this implementation.
