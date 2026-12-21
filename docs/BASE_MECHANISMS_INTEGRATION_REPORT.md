# Base mechanisms integration — 2026-09-06

Development report. This is not packaged-release qualification.

Settlement economics and land viability were subsequently tightened. See
`SETTLEMENT_VIABILITY_CORRECTION.md`; the rapid-growth results below are historical,
not the current generated-world balance target.

## Corrected scope

Technology, NPC decision-making, and scene-level detail switching were already
implemented. This pass extends their connections rather than rebuilding them.
See `BASE_MECHANISMS_PLAN_AND_REUSE.md` for the source-owner map and fetched
Unciv/Freeciv design references. No new external runtime or donor source was
imported. Existing World Engine owners remain authoritative.

## Implemented and independently exercised

- **Adaptive authorized supply:** opted-in supply links choose a faster feasible
  same-endpoint route after construction completes. Existing pinned links and
  in-flight shipments keep their previous behavior. Selection checks price,
  capacity, carrier and risk; a road does not itself grant trade authority.
- **Failed-shipment rollback:** a reproduced failure used to transfer goods
  payment before freight failed, then silently retain the payment. Each automatic
  dispatch now rolls back its partial changes together.
- **Generic creature items:** Terra exercised a quadruped/mouth/diet profile using
  the existing NPC policy and agency scheduler. The creature consumed owned meat,
  did not consume a higher-utility incompatible sword, and could not equip an
  item requiring humanoid hands. This is shared profile behavior, not a new wolf
  subsystem or proof of every possible creature activity.
- **Create-only location owner:** founding can create a location in its existing
  transaction. Exact replay is accepted, conflicting overwrite is rejected,
  invalid/non-finite state is rejected, and rollback removes the tentative row.

## Evidence recorded so far

Paths below are relative to the workspace, not the repository. Counts overlap;
do not add them into a single cumulative pass count.

| Run | Result | Evidence directory |
| --- | --- | --- |
| Adaptive routes before repair | 3 failed, 5 passed | `deliverables/base_mechanisms_01/adaptive_routes_red` |
| Adaptive routes plus existing item logistics | 13 passed | `deliverables/base_mechanisms_01/adaptive_routes_green` |
| Owner hooks, routing and existing economy | 30 passed, 10 subtests | `deliverables/base_mechanisms_01/base_owner_hooks` |
| Public bootstrap/current and legacy profiles | 6 passed, 1 dependency deprecation warning | `deliverables/base_mechanisms_01/profile_compatibility` |
| Terra's generated-world road/economy chain | 1 passed, 41.60 seconds | `deliverables/base_mechanisms_01/terra_connections/adaptive_road_independent_final2` |
| Terra's generic creature profile | 1 passed, 1.85 seconds | `deliverables/base_mechanisms_01/terra_connections/generic_creature_profile_final` |
| Integrated founding, warfare, food, equipment profile, routing and prior owner regressions | 57 passed, 92.76 seconds | `deliverables/base_mechanisms_01/base_integrated_final` |
| Generated-world road/founding/logistics, current/legacy profiles and public bootstrap | 7 passed, 1 dependency deprecation warning, 219.48 seconds | `deliverables/base_mechanisms_01/generated_connections_final` |
| Final-coordinate source: founding, rollback and inherited food (root rerun) | 6 passed, 17.02 seconds | `deliverables/base_mechanisms_01/coordinate_owner_final` |

The generated-world test advances seven days, then twenty-three days, then one
day. An authorized carrier-backed old detour actually ships before the exact
construction project completes; afterward normal scheduling delivers freight
on that project's new road. It checks currency conservation and foreign keys.
It is an automated engine scenario, not an LLM-written playthrough.

## New settlements

The settlement adapter selects from persisted dry-land terrain, rejects occupied
or locked sites, and checks spacing, source population, control and funding.
It ranks cheaply and tries at most three spatial candidates, emitting one viable
proposal. A project reserves actual currency, provisions, labor and colonists;
travel adds to required elapsed work. Completion creates a genuinely new location,
WESPACE place/local map, tactical surface, movement and Economy routes, territorial
control and population profile, then moves the exact cohort quantity and seed
resources. Partial migration rolls the transaction back.

Controlled unaligned civilian cohorts are eligible; an explicitly rival-affiliated
cohort is not. Current generated profile 1.1 installs weekly policies, without
preselecting target sites or modifying old saves/profile 1.0. Founded settlements
inherit an unambiguous source food policy, not an assumed human diet. Market
takeover references are cleared. No market, producer, NPC, recursive expansion
scope or player discovery is invented at completion.

Terra independently completed a normal-scheduler 30-day fixture: one settlement
became two, 200 people became 180 at origin plus 20 at destination, and actual
colony provisions were consumed according to the inherited policy. Its test
checks maps/routes/control, unchanged total currency, food accounting and FKs.
Evidence: `deliverables/base_mechanisms_01/terra_connections/founding_connection_first`
(1 passed, 4.00 seconds). This is not proof of unlimited self-sustaining colonies.

## Autonomous aggregate warfare

The existing strategic policy can now execute mobilization, declaration, raid
planning, deployment, resolution and occupation through Politics. Tests exercise
the entire sequence from a single authored policy with whole/chunk time parity.
No default invents a war, grievance or enemy; conflict requires eligible authored
policies and real authoritative state.

`WE-AGGREGATE-BATTLE-1.0` is deliberately small: force power is manpower times
readiness times morale, with bounded simultaneous attrition distributed according
to opposing power. It does not pretend to model terrain, weapons, ninja abilities
or tactical maneuvers. Callers cannot submit success or casualties as authority.

The reviewed stale-deployment bug was fixed: only the latest deployment may prove
arrival, using its immutable travel snapshot and matching action receipt. A newer
unelapsed or different-route deployment cannot fall back to an old arrived trip.
Deployed defenders are checked too. Force location rows still move immediately in
the existing deployment owner; the new combat gate respects elapsed arrival but
is not a general in-transit force representation.

Sol's focused final warfare run: 17 passed in 21.00 seconds, at
`deliverables/base_mechanisms_01/warfare/polity-warfare-final`. Earlier green tests
did not cover redeployment; the final regression does. Peace/treaty-to-war closure
remains a separate existing-owner integration gap.

## Stock-only food correction

The existing food adapter incorrectly required permission to buy from markets
before allowing consumption of food a settlement already owned. Consumption now
works independently; actual procurement still requires both budget and market
permissions, including revalidation before any mutation. The existing economy
tests, forged purchase cases and founded-food test passed together: 13 passed in
8.03 seconds at `deliverables/base_mechanisms_01/economy/stock-only-food-final2`.

## Fresh graph

`deliverables/base_mechanisms_01/graph_final2/snapshot.json` records hashes of 15
selected source files: 949 nodes, 3,715 edges, zero semantic LLM calls. Extracted
call edges confirm engine completion to inherited food policy, scheduled supply
to adaptive route selection, and raid candidates to deployment evidence. These
are structural connections; the runtime receipts above establish behavior.

The generated-world diagnostic grew three locations to seven by completing four
founding projects in 30 days. The original road completed on day 19; a second
legitimate road then started to serve newly available geography. An old unordered
test query returned that active second road and incorrectly reported failure.
The corrected regression tracks the original project's exact identity and its
exact spatial route, while also requiring a completed founding project and an
increased location count. No production rule was changed to force a deadline.
Diagnostic evidence: `deliverables/base_mechanisms_01/settlement/generated-default-diagnostic-02`.

Final spatial review also found and fixed a split coordinate representation:
new locations had correct WESPACE coordinates but null legacy `locations.x/y`
used by desktop and public references. The spatial savepoint now synchronizes
the exact newly founded location and replay rejects inconsistent coordinates.
The subsequent expansion/reserve regression passed 7 tests at
`deliverables/base_mechanisms_01/settlement/expansion-coordinate-final`.

The 57-test and generated-world runs preceded that final coordinate-only edit;
the final graph includes it. Keep those test scopes and chronology explicit,
rather than claiming a full final-source or packaged regression run.

## Boundaries

- The frozen Repository Librarian catalog identifies the delivered baseline;
  dirty working-source changes require direct inspection and a fresh bounded
  graph snapshot. Graph edges are navigation evidence, not runtime proof.
- This pass does not claim general adaptive multi-level simulation, arbitrary
  setting-specific combat, automatic peace closure, or universal item behavior.
- No production save was used, cleared or populated with a test character.
- Full source-suite, clean ZIP extraction, Windows double-click startup, live
  tunneling and graphical companion qualification have not been performed here.
- The separately requested change to the exact instruction-byte release gate
  remains pending approval. This report does not change that gate.
