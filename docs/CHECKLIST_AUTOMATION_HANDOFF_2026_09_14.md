# Checklist automation continuation — 2026-09-14

Superseded for current source by
[shared repair batch](CHECKLIST_SHARED_REPAIR_BATCH_2026_09_15.md), contract 2.9.
The results below remain historical evidence for their exact runs.

## Current state

Product 5.7.0. The working wildlife bridge uses WE-ACTION-CONTRACT-2.8; both
public schema templates were exported using a disposable database. No new qualified release
ZIP was produced. The master checklist remains 25 VERIFIED, 91 PARTIAL and
42 MISSING; test mappings are not whole-feature completion.

The automation entry point is `RUN_CHECKLIST_QA.bat`. It reuses existing tests,
deduplicates overlapping groups, isolates test data, records JUnit and source
fingerprints, and creates repair briefs. It does not implement features or
change checklist checkboxes.

## Completed mapped run

`RUN_CHECKLIST_QA.bat --run --workers 2` completed: 45 test files, 390 tests,
389 passed, 1 failed, 0 errors, 0 skipped. Source did not change during the run.
See [machine report](../reports/checklist_runs/20260914T081747Z_0bee2140/report.json)
and [readable report](../reports/checklist_runs/20260914T081747Z_0bee2140/report.md).
This is the mapped batch, not the complete repository suite or live MyGPT QA.

The failure was
`test_default_context_keeps_entry_points_for_budget_omitted_providers` in
`tests/test_public_action_discovery.py`. Its hard-coded expectation that
institutions is omitted specifically for BUDGET failed. This assertion alone
does not establish missing institutions discovery. Sol's actual compiler probe
confirmed institutions is included at the default 14,000-character budget.
The repaired fixture requests 10,000 characters, asserts that budget is honored,
and retains all three omission and compact discovery assertions. The isolated
file passed all six tests. No gameplay implementation was changed for this
test-fixture defect. Root reran the actual batch launcher for the contracts
group: **155 passed, 0 failed/errors/skips**, four files, source unchanged.
See [follow-up report](../reports/checklist_runs/20260914T235449Z_ced922c9/report.json).
This follow-up supersedes the discovery failure only; it is not a fresh full run.

## Reuse the existing base, do not build another router

Current source already has `PublicActionProvider` hooks for contract, reference
resolution, time quotation, execution and safe context projection.
`public_action_discovery_db` derives compact entry points from that registry,
independently of optional context panels. `action_contracts.py` registers the
same provider contracts; `TurnRouter` consumes their manifests and execution
hooks. Read these sources before proposing another generic integration layer.

Classify each remaining row before implementation:

1. Existing mechanics, absent player connection: adapt the existing kernel into
   the provider path; preserve ownership, locality and canonical resource rules.
2. Shared defect: repair the common reference, discovery, time or transaction
   path once and exercise the affected providers.
3. Missing domain behavior: extend its existing kernel and then expose it through
   the same provider path. Registration cannot supply absent consequences.
4. Existing behavior lacking evidence: add a public-interface scenario, not a
   duplicate implementation.

Use `PARTIAL_93_COMPLETION_PLAN.md` for the remaining shared work groups.
Recent completed work includes storage ownership/time, canonical recipe
learning, bounded organization mission delegation and owned mission cancellation.
Loans, spoilage, consented obligations and arbitrary follower work orders must
not be claimed from those narrower mechanisms.

## Completed follow-up: wildlife memory

Terra traced the missing connection from `PlayerWildernessKernel.observe_wildlife`
to the existing `observations.py` fact/belief writer pattern and
`PlayerKnowledgeKernel._journal_db`. Sol implemented only that bridge.
Read-only options/plan/context must remain nonmutating; executed sightings are
historical, actor-private, repeat-safe and zero time. Creatures, resource stock,
inventory and ecology are unchanged. No new tables or endpoints were added.
The runner now also maps `tests/test_arrival_observations.py` to knowledge,
and `tests/test_action_error_envelope.py` to contracts, bringing the manifest
to 47 distinct files. No checklist row is promoted here.

Terra identified duplicated visibility logic accepting JSON `hidden: 1` in
wilderness. Both creature and resource filtering now reuse
`public_visibility.is_publicly_visible`. The focused regression selector passed
seven cases before the broader run.

Root ran `RUN_CHECKLIST_QA.bat --run --group contracts --group knowledge
--group survival-wildlife --workers 2`: **216 passed**, 0 failures/errors/skips,
12 files, source unchanged during the run. See
[final targeted report](../reports/checklist_runs/20260915T001025Z_d1385813/report.json).
Sol's isolated wilderness file passed 23 tests. Terra independently reran four
focused tests and a disposable public-turn probe: hidden and remote canaries
were absent from the whole response, with unchanged world time. These overlap;
do not sum them as unique test coverage.

Both exported Action templates have SHA-256
`F8D96E072BD2591C3C6C226743DE73C1630FF9616C082B09DA741776832D3455`.
Contract 2.8, matching instructions and schema templates are updated in source.

Lint of touched files reported two existing SIM102 nested-condition style
findings in the unrelated wilderness harvest permission checks; these were
not changed during the frozen QA run. Other checked files were clean.

## Next execution

The discovery repair, wildlife bridge, independent review, schema export and
targeted qualification are complete. Continue with the remaining shared groups
in `PARTIAL_93_COMPLETION_PLAN.md`. Classify each proposed change as an adapter,
shared defect, absent domain behavior or missing evidence before building it.
Do not repeat the completed wildlife work or treat it as an ecology expansion.
Preserve player saves, credentials and the dirty worktree. Do not claim Windows
startup, services, tunnel connectivity, live MyGPT or clean-ZIP qualification
from these source tests. Deployment and client schema refresh remain separate.

Librarian doctor was healthy at commit
`542963cb10494e1694af03861b35594365df84a4`, catalog digest
`sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`.
Its coarse catalog and the older graph are navigation aids, not proof of the
current dirty source's integration or correctness.
