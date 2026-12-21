# Checklist automation for source checkouts

## Most recent public operation check

The [source-matched controller report](C12_RUNTIME_ACTIONS.md) for contract 2.26 covers 257 of 257 operations. The two operation recheck groups passed 104 tests across 53 files in 568.67 seconds. No failures, errors or skips. The Starlette client emitted a deprecation warning. The groups recorded 75 operations through desktop approval, five through HTTP and 195 through the router directly. These sets overlap. The run used 10 test processes with at most four running at a time.

The broader 175-case run reached passing results in all units but the bounty and property review files changed during collection. Its aggregate is stale and excluded. Use the 104-test result for public execution and the separate scoped checks below for review details and recovery.

## C1 admission and commit checks

Add `--group c1-admission-226` to the four-group command below for the current target and transaction regressions. After changes to the manifest, regenerate the row index with `python -B scripts/plan_index.py --write`. [Repeat the operation sweep](C1_ENGINE_EVIDENCE.md#how-to-repeat-the-operation-check) against disposable captures and keep its per-operation results separate from the controller report. Do not edit the master or source inputs during collection.

## C2 review fields

Use `--group c2-terms-recovery-226` to exercise desktop terms and context recovery. Both targeted and full desktop runs now write `review.json`. A completed action and a complete preview are independent checks. The report flags absent or empty fields, “Not quoted” and “Not specified” for the target, prerequisites, cost, time, risk and next step. Human review still needs to compare the terms with the authorized transaction.

- [x] The [29-operation interaction and property run](desktop_interaction_property_226.json) completed each action, rejected all 29 stale approvals and exercised five additional typed requests. Two previews lacked terms. The direct bounty quote was available but the public menu used a separate projection. Marking stored goods had a generic transit warning.
- [x] The [two-operation follow-up](desktop_claims_followup_226.json) used the same capture hashes. Both previews have all six fields. The public menu uses the provider's funding check. Changing the claim affects the stack in place. The three claim states have separate warnings for sharing, loss and giving up ownership. The 16 focused tests passed. The 11 automation tests passed separately. Neither run included a live ChatGPT client.

Keep this follow-up separate from the older complete desktop sample. Its 116 missing costs describe that historical sample only. A targeted run cannot establish the remaining count for the whole current build.

## Earlier contract 2.26 measured run

- [x] The [four-group run](C12_RUNTIME_ACTIONS.md) exercised 62 files in 14 test processes with four workers and `--batch-size 6`. All 166 tests passed in 658.09 seconds from first process start to last exit, with zero skips. The client emitted a Starlette deprecation warning. This saved 48 process launches. There is no controlled elapsed-time comparison with one process per file.
- [x] All 257 public IDs had a completed execution sample. Of those, 81 had a desktop witness, six had an HTTP witness and 196 had a direct router witness. Those sets overlap. [Targeted desktop replay](desktop_terms_followup_226.json) checked eight actions on copies, eight stale revisions and two typed alternatives. The [older full desktop replay](desktop_replay_final_226.json) has a separate [controller sample](c12_desktop_sample_226.json).
- [x] The ledger and work queue agree on 110 verified, 40 partial and eight missing player requirements. All 48 open requirements have work packages. The 79 automation groups cover 151 of 158 rows. The remaining seven unmapped rows are 79, 95, 96, 146, 148, 153 and 154. A group mapping does not establish a complete gameplay experience.

The run used the local tree based on `542963cb10494e1694af03861b35594365df84a4`. Consult the actual recorded source fingerprint in the linked report. The Librarian catalog covers the base revision. The working tree contains additional edits.

Use the project interpreter with the test and desktop MCP dependencies. Run commands from the repository root. [The master](PLAYER_LIFE_MASTER_CHECKLIST.md) owns the requirements. [The existing manifest](checklist_automation.json) maps source files and player rows to tests. [The runner](../benchmarks/checklist_flow.py) uses the same mapping for every area.

## Select work

Run [the work queue](../benchmarks/work_queue.py) before choosing a group. It reads the master and reconciles the three player ledgers. It reports all open C0–C7 bullets and connects open player rows to packages A–G. The C0 source links identify where to start reading. Inspect the current owner and caller before deciding to extend a mechanic.

```powershell
python -B benchmarks/work_queue.py
python -B benchmarks/work_queue.py --phase C2
python -B benchmarks/work_queue.py --other
python -B benchmarks/work_queue.py --package D
python -B benchmarks/work_queue.py --row 79
```

The `--json` option exports the queue for other scripts. A missing group or work package stays visible. A test name or an older source note alone does not count as proof.

```powershell
python -B benchmarks/checklist_flow.py --changed world_engine/generated_opportunities.py
python -B benchmarks/checklist_flow.py --row 71
python -B benchmarks/checklist_flow.py --group integrated-handoffs-226 --run --workers 3
```

The default command only prints the plan. Use several selectors to combine areas. A shared source or unknown changed path selects all mapped groups. An unmapped row produces an error. With no selector, the plan covers the entire manifest. The runner merges tests in the same file and honors broader file coverage. It never writes a gameplay save in the installed profile.

Use `--batch-size 6` to share a disposable process across at most six test files with identical group memberships. The default runs each file in its own process. Timed bridge files always run separately. A failed batch implicates the whole batch until isolated. Repeat that group with the default before drawing a conclusion about one file. The four operation groups below use 14 processes for 62 files at size six. Avoided process launches are not a measure of runtime savings.

## Collect evidence

Each run creates a new folder in `reports/checklist_runs`. The audit checks the index, Codex, manifest and version markers before execution. If source edits require an index refresh, review the edits and use `python -B scripts/development_workflow.py --refresh-index --audit` before a new run. Finish running checks before changing source or the master.

- Read `progress.jsonl` for each finished unit. Tests with real stdio watchdogs run exclusively inside this worker pool. Avoid concurrent independent runs when measuring latency.
- Inspect `checks/report.md` and the private logs for failures. Fix the cause. Select just the affected groups with `--retry-failed reports/checklist_runs/RUN/checks/report.json --run`. A retry repeats those groups using current selectors. No earlier pass transfers to a new report. A changed snapshot requires a fresh plan.
- `--collect` accepts passing witness reports from the existing checklist runner. Each report must be fresh for the recorded source files. One stale, duplicated, skipped or failed report blocks the combined receipt. A fresh collection reads the records again without replaying the game.
- `summary.json` lists file counts, test counts, slowest units, operation counts by controller, unobserved IDs, mapped rows and unmapped rows. Each run measures the first test process start through the last exit, excluding the initial source audit. Count a shared unit once. Runs can overlap. `--require-all` blocks an incomplete operation set. No pass changes a master checkbox automatically.

```powershell
python -B benchmarks/checklist_flow.py --group operation-recheck-226-1 --group operation-recheck-226-2 --group boundary-recheck-226 --group integrated-handoffs-226 --run --require-all
python -B benchmarks/checklist_flow.py --collect reports/checklist_runs/A/report.json reports/checklist_runs/B/report.json --require-all
```

## Desktop and generation

For a focused desktop change, select the exact operations. This replays the menu choice, tries a stale revision and repeats alternate presets with typed parameters. The script checks that each pass started with the same test database and input. It produces a scoped `samples.json`. It cannot issue a full coverage report in this mode.

```powershell
python -B benchmarks/desktop_flow.py --operation actor.move --operation combat.start --run CAPTURES
```

Append `--desktop CAPTURES` to either command above to run desktop replay after full operation coverage. Use **only trusted disposable test captures** made by [desktop_capture.py](../tests/desktop_capture.py). Pass one or more folders containing `batch-*/samples.jsonl` and compressed test snapshots. Never pass a player profile. The command uses a fresh temporary copy for each attempt. Missing captures or stale reports require fresh evidence. The revision and typed probes use the same fresh selection. Each must match the captured input and database digest for the operation. Older traces without that digest remain historical.

To collect finished, matching runs without repeating them, use the following form.

```powershell
python -B benchmarks/desktop_flow.py --runtime reports/checklist_runs/RUN/runtime.json --collect trace.jsonl revision.jsonl variants.json
```

Use `python -B benchmarks/quote_gaps.py --category visible_term --details` to locate existing terms in the recorded review. The helper checks the linked replay before grouping its gaps. Unclassified amounts stay unknown. Inspect `review.json` for sampled terms that still say “Not quoted”. Check model use and unknown authorities in `desktop_evidence_226.json`. A zero-minute start can still commit money, items or future labor. Do not turn a missing quote into a free action. The [site observer](../benchmarks/desktop_sites.py) records eligible settlements separately. The [end-to-end order check](../benchmarks/test_c3_desktop_fulfillment.py) starts two generated games, reopens during delivery and after collection, and compares inventory, payment and replay. Keep receipt logs and test databases local.

## Human review

The [December 21 archive](c2_226_dec21/review.json) preserves a complete, source-matched 2.26 collection separately from the older baseline. Run `python -B benchmarks/quote_gaps.py --docs docs/c2_226_dec21` to inspect its cost fields. The [joined file](c2_226_dec21/desktop_evidence_226.json) pins the four inputs. The SHA of the runtime used during replay is separate from the runtime exported after collection. Updating the master or evidence files afterwards requires fresh collection for a new source claim.

Keep real client behavior, image delivery, actual language understanding, consent, mechanical depth and fairness open until directly observed. The scripts do not install a plugin, restart a client, change services or approve any action in a live campaign.
