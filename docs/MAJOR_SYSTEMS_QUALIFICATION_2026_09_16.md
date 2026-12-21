# Major-system integration qualification

## Outcome

The eight bounded integration slices are implemented in the working source.
Final consolidated run: **52 passed, 0 failures, 0 errors, 0 skipped**, across
12 test files. Source did not change during the run. This is not completion of
eight entire feature families, the 158-row checklist, or release qualification.

Machine evidence: `reports/major_integration_qualification_2026_09_16_fixed/report.json`.
Readable evidence: `reports/major_integration_qualification_2026_09_16_fixed/report.md`.
The first failed run is retained in `reports/major_integration_qualification_2026_09_16/`.

## Connections exercised

| System | Bounded evidence |
|---|---|
| Living world | Mid-advance environment activation; first quest created by an owner receives its next daily tick once; equivalent daily chunks reach the same quest state. |
| Economy/production | Read-only quotes; business/farm output sale discovery; fractional stock and money conservation; insufficient-funds rollback; replay after reopen. |
| Civilization | Agency creates a private incumbent offer; public acceptance transfers lawful office. A lawful sovereign takes command and mobilizes through canonical manpower, money and supply owners; an unauthorized character is rejected. |
| Social/companions | Public recruitment snapshots explicit consent terms; persistent social memories feed the existing daily autonomy review; withdrawal works even without paid jobs. |
| Combat/crime | Server-owned damage remains legally neutral by default; explicit reporting policy creates an allegation and existing Justice case; exclusions prevail. |
| Travel | Canonical time/distance survives unknown-intermediate redaction; actor graph does not restore hidden IDs; long-route narrative budgeting preserves totals and uncertainty. |
| Setting rules/progression | Optional trusted authored mechanics validate, dry-run and promote; public activity, waived lesson, elapsed completion and earned level-2 advancement use existing owners. |
| Quests/saves | Future event IDs cannot hide due events; bounded backlogs defer deadlines. Custom Naruto HTTP new-game/bootstrap/scene/replay/reopen and save-slot isolation regressions pass. |

## Defects found and repaired during qualification

1. Quest deadlines could fail a quest on an unrelated event before a later
   same-time success. Deadline settlement is now boundary-only after due work.
2. Setting import accepted zero-price teaching without a waiver, which the
   Training owner correctly rejected during play. Setup now enforces its waiver
   invariant before mutation.
3. Civic levy generation required namespace metadata on locations, although
   generated factions held it. It now uses the authoritative faction namespace
   when location metadata is absent, rejecting conflicts and mismatched IDs.
   This repaired both fresh custom-setting and save-slot bootstrap failures.
4. Bootstrap wrapped unrelated generation errors as an occupied/changed save.
   Generation/promotion failures now have safe stage-specific errors and recovery
   that preserves saves; actual emptiness/revision guards retain their rejection.
5. Long route summaries could lose important canonical totals/uncertainty during
   generic truncation. The travel-specific budget preserves these before detail,
   never invents a direct edge, and accurately records omitted detail.

Earlier source changes in these slices also repaired recursive economy quotes,
dormant-domain activation and the actor-context graph projection. The per-system
implementation notes describe those changes and their remaining scope.

## Reproduction

From the repository, using its private environment:

```powershell
.\.venv\Scripts\python.exe scripts/checklist_runner.py --run --group major-integration --workers 3 --timeout 240 --output reports/<new-run-directory>
```

The runner refuses an existing output directory and preserves original checklist
markers. Mapping a test to a row does not check off the whole row.

Also passed: `python -m compileall -q app.py world_engine` and ordinary
`scripts/export_openapi.py` artifact generation. Both generated Action schemas
remain SHA256 `F1DC4B8F0FF3782C44826C6ABAFFCA38C8873B7678BF89737901F5803C57C94C`.
The existing Starlette/httpx deprecation warning remains; it was not suppressed.
Worker runs are supporting evidence, not additional unique tests added to 52.

## Browser and release boundary

**Actual MyGPT testing did not run.** The browser controller failed before any
page could be read with `windows sandbox failed: helper_unknown_error: apply
deny-read ACLs`. Reset/retry and a normal workspace permission grant did not
restore it. No message was sent to MyGPT in this turn and no live endpoint
health, image delivery or narrative rendering result is inferred from local QA.
The controller must be restored before continuing the requested browser session.

No live save, account credential, service, tunnel, installed user package or GPT
configuration was changed. No release ZIP or full-suite pass is claimed. Local
OpenAPI generation does not refresh the connected custom GPT automatically.

## Still outside this completion claim

- General wildlife ecology and every possible dormant-domain combination.
- Full business overhead/payroll/competition and livestock/pests/spoilage.
- Elections, contested succession and the entire raid/occupation/war lifecycle.
- General romance/households/family lifecycle and universal party tactics.
- A universal lawfulness classifier or every combat aftermath path.
- Complete geography/transport coverage or default mechanics for arbitrary
  fictional settings. The setting importer needs explicit authored content.
- Full source suite, packaged re-extraction, Windows/live-service qualification,
  and actual week/month MyGPT playthroughs.

The existing broad ledger remains **29 VERIFIED / 91 PARTIAL / 38 MISSING**;
this wave does not inflate that count from narrow integration witnesses.
