# Checklist automation

Use the repository's private Python environment. No AI API key, new server,
graph rebuild or live campaign is required. The runner reuses existing pytest
scenarios and their assertions; it does not invent a second gameplay tester.

From the World-Engine folder:

```powershell
# Fast planning only: what is mapped and what would run?
.\RUN_CHECKLIST_QA.bat

# Run only the storage group after a possession fix.
.\RUN_CHECKLIST_QA.bat --run --group storage

# Select groups from explicit changed repository-relative files.
.\RUN_CHECKLIST_QA.bat --run --changed world_engine/player_possessions.py

# Cross-group qualification once the implementation batch is frozen.
.\RUN_CHECKLIST_QA.bat --run --workers 2
```

Portable equivalent: `python scripts/checklist_runner.py` with the same flags.
An unrecognized changed file selects all groups conservatively. Changes to
shared contract/router files also select all groups. This is an explicit
maintained impact map, not an allegedly complete inferred call graph.

## Work cycle

1. Run the plan. Unmapped rows are visible, not silently accepted.
2. Implement a shared mechanism with bounded file ownership.
3. Run the affected groups once. Tests selected by several groups execute once.
4. Use the generated failure groups/repair briefs to assign the next repair.
   Shared failure membership is a diagnostic lead, not proof of one root cause.
5. Freeze the implementation, then run the broader mapped batch once.
6. Review whole-row behavior before changing the master checklist manually.

The manifest is `docs/checklist_automation.json`. Each group records checklist
rows, source files, existing tests and limitations. A row mapped to a group means
the tests exercise relevant infrastructure, **not** that they cover every verb
in that row. Add a scenario and its mapping when a missing mechanism is built.

## Evidence and safety boundaries

- Default is plan-only. `--run` is explicit execution authorization.
- Results go to a fresh report directory; the runner does not modify source,
  saves, checklist checkboxes, GPT settings or installed software.
- Tests receive isolated temporary World Engine data roots. The existing
  repository pytest guards remain active. This is not a sandbox against
  malicious test code or a guarantee against every possible network call.
- JUnit outcomes, process exit codes, logs and source fingerprints are retained.
  Empty results, collection errors, skipped tests and timeouts are not passes.
- A source change during a run makes the evidence stale rather than qualifying
  whichever mixture of versions happened to execute.
- Reports may contain test fixture details. Keep them local and inspect before
  sharing; they are not published automatically.
- This does not autonomously invent features, apply LLM patches, certify a
  release ZIP or run the live MyGPT browser. Sol/Terra still implement repairs;
  the script removes repetitive test selection, execution and bookkeeping.

Start with one group. Increase `--workers` only when memory/CPU allow it; more
processes are not automatically faster for database-heavy tests.

## Initial verification (2026-09-14)

- Runner regressions: 12 passed (selection, deduplication, unsafe paths,
  JUnit result classification, isolated environment, unchanged checkboxes and
  modified/added/deleted source detection).
- Actual CLI: storage group, two workers, 15 tests passed with no stale source.
- Actual one-second timeout: returned `TIMEOUT` and exit code 1, not a pass.
- Initial manifest: 17 groups, 45 distinct test files; 45 master rows explicitly
  unmapped. Existing checked-off rows all have mappings. A mapping is not a
  whole-row qualification claim.
- Subsequent complete mapped batch: 389 passed, 1 failed, 0 errors/skips across
  45 files; no source changes during execution. See
  [continuation handoff](CHECKLIST_AUTOMATION_HANDOFF_2026_09_14.md) for the
  failed discovery expectation and follow-up. Live MyGPT was not run.
- Latest targeted follow-up: 216 passed, no failures/errors/skips or stale
  source, across contracts, knowledge and survival-wildlife. The repaired
  discovery fixture and wildlife memory/visibility changes are included.
  That manifest included 47 files; whole-row status remains manually reviewed.

## Shared repair batch (2026-09-15)

The manifest now selects 54 distinct files in 17 groups. It adds a registry-derived
public read-entry sweep, shared visibility/access regressions and actual public
supply-control/delivery coverage. The runner still performs selection, execution,
deduplication and evidence bookkeeping, not automatic feature invention. See
[batch handoff](CHECKLIST_SHARED_REPAIR_BATCH_2026_09_15.md) for implementation,
verification and remaining boundaries.
