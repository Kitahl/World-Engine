# Completion plan for the 93 partial checklist rows

Baseline: 23 VERIFIED, 93 PARTIAL, 42 MISSING out of 158. This is a planning
inventory, not a new completion claim. Existing dirty source is authoritative;
the healthy repository catalog and older graph are navigation aids only.

Each row remains partial until its entire behavior has a public-interface
witness. A repaired shared mechanism can improve many rows without completing
all of them. Existing simulation engines, quantities and ownership ledgers must
be reused. No player saves are used for qualification.

## Shared work groups

| Group | Partial row IDs | Next reusable connection |
| --- | --- | --- |
| Mission lifecycle | 138,139,140,141,142,143,144,145,147,149,150 | Actor-owned mission status/cancel, existing escrow release and quest projection; broader story outcomes need distinct witnesses. |
| Possessions/property | 44,45,46,47,49,50,59,66,70,72,73,77,78,146 | Separate storage access from goods ownership; atomic provider time and receipt. Loans, mixed-owner stacks, spoilage and carriers are not aliases. |
| Livelihood/crafting | 51,52,53,54,57,58,61,63,67 | Existing jobs, production and training; canonical recipe knowledge shared by teaching and readable sources. |
| Crime/combat/companions | 93,94,97,100,101,102,104,105,107,108,109,110,111,112 | Existing combat/theft outcomes into justice; companion duties and shares require actual agreements. |
| Organizations/civic | 114,115,116,118,119,120,121,123 | Existing agency goals and institution policies; no caller-authored effects or free funds. |
| Civilization/war observation | 124,125,126,127,128,129,130,131,132 | Actor-safe local change projection over existing expansion/development/polity outcomes. |
| Knowledge/social | 9,10,11,12,14,31,32,33,35,36,37,41,42 | Existing knowledge/discovery/training; consented obligations remain a separate missing mechanism. |
| Travel/interiors/survival | 15,17,18,22,26,29 | Canonical distance, terrain and time; persistent camping/injury/aging are not merely UI options. |
| Wildlife | 84 | Observation provenance over actual entities; do not claim full ecology from observation alone. |
| Bootstrap | 1,2 | Qualify current setup; bounded character choices require authoritative grants. |
| Presentation/return news | 155,156,157 | End-to-end player-safe narrative, images and return-event projection. |

## Active implementation wave

- Root: possession ownership/access, lost versus abandoned title, inventory/time
  transaction and replay. Found a genuine defect: transfers committed without
  the provider-owned minute, producing `ACTION_TIME_LEDGER_MISMATCH`.
- Sol: recipe-knowledge objects shared by reading, teaching and crafting;
  existing ungated recipes retain behavior.
- Sol: server-preauthorized institution mission publication through existing
  organization objectives and agency execution, with real escrow.
- Terra: read-only reconciliation/review of base mechanisms and changed paths.
- Sol: owned mission status/cancellation through the existing institution
  provider and settlement logic, with safe receipt-schema widening.

Possession findings repaired in the active wave: unpaid provider-owned time,
visible-container access incorrectly implying ownership of its contents,
mixed-owner stack claim replacement, lost title incorrectly erased, private
possession details emitted as world-public events, hidden gift targets accepted,
and rental time consumed by the rental action itself. Focused runs are recorded
separately; these repairs do not make lending, bulk carriers or spoilage exist.

## Qualification rules

Require completed turn status, not just HTTP 200 or changed inventory. Check
time, conservation, rollback, replay, actor/foreign-reference boundaries and
save reopen. Freeze changed files before combined qualification. Record narrow
test results separately from complete-suite, packaged-ZIP and live-MyGPT gates.
No release readiness or checklist promotion follows merely from this plan.

## Focused evidence, 2026-09-14

Final possession batch: `tests/test_player_storage_ownership.py` plus
`tests/test_player_possessions_public.py`: **15 passed**, one existing Starlette
httpx deprecation warning, 114.63 seconds. Includes four storage kinds,
ownership isolation, lost/abandoned recovery, exact time, rollback, replay,
reopen, hidden gift denial, private event scope and minimum rental duration.
No live MyGPT or packaged-artifact claim follows from this source batch.
Row 44 is now complete for all four named storage kinds. Current totals:
**24 VERIFIED, 92 PARTIAL, 42 MISSING**. The original 93-row work inventory
above stays intact for traceability.

Row 67 subsequently qualified: root strengthened the book/read/reopen/craft
scenario with an actual station and functional tool unit; all four recipe
learning tests passed in 37.57 seconds. Current totals are now **25 VERIFIED,
91 PARTIAL, 42 MISSING**. Broader practice/experience advancement remains partial.

Source inspection also confirms local exits already project authoritative
`travel_hours`, `road_quality` and optional finite `distance_miles` in
`WorldEngine`'s scene projection. This is existing functionality, not a missing
adapter to rebuild; broader travel-row behavior remains to qualify.

Organization implementation is frozen: three new collective-goal tests passed;
the worker separately reported 174 provider/contract regressions and 23 nearest
organization/institution regressions passed. These sets overlap and must not be
summed as unique coverage. The public scenario delegates a preauthorized mission
publication, advances a day, observes the actual goal/plan/operator receipt and
10 gp escrow, and discovers the offered mission. Canonical NPC allegiance is
required in addition to role membership. It does not grant arbitrary follower
control, create mission templates or manufacture faction funds.

Independent review then found an allegiance-change window. The agency mission
effect now rechecks canonical faction at preflight/apply, not just option
discovery. Worker reruns: four collective tests and eleven nearest mission/agency
tests passed. Delegation followed by defection produces no mission or debit.

Mission lifecycle bridge qualified: four new tests cover accepted mission
status/cancel, escrow release, no payout, zero time, replay/reopen, old receipt
migration, foreign/hidden/missing reference parity, terminal-state rejection
and rollback. This improves row 138 but does not add negotiation or arbitrary
personal goals.

Root final cross-provider batch (mission lifecycle, collective goals,
institution discovery metadata, canonical contracts, action error envelope):
**160 passed**, one existing Starlette/httpx deprecation warning, 68.93 seconds.
The older metadata test expected a dictionary under `time`; the shared manifest
uses a summary string there and per-action values under `timing_details`. The
test now checks that actual documented structure instead of changing runtime.

Both OpenAPI Action exports and GPT_INSTRUCTIONS.md now match
`WE-ACTION-CONTRACT-2.7`. Product version remains 5.7.0; this is not a newly
qualified release ZIP. Existing connected GPT clients still need deployment
and schema refresh. No player saves, live credentials or tunnels were changed.

Subsequent continuation: contract 2.8 connects executed wildlife observations
to the existing actor knowledge journal, with private historical facts, replay
and reopen stability, and zero time. Both resource and creature visibility now
reuse the canonical visibility helper, fixing numeric `hidden: 1` exposure.
Root targeted runner: 216 passed, no failures/errors/skips, unchanged source.
See `CHECKLIST_AUTOMATION_HANDOFF_2026_09_14.md` for exact reports and limits.
Checklist counts remain 25 VERIFIED, 91 PARTIAL, 42 MISSING; this is not a claim
that ecology, migration or every aspect of observation is complete.
