# Adapter completion — current-source handoff

Action contract: `WE-ACTION-CONTRACT-2.6`. Product version remains 5.7.0;
database schema remains 32. This document does not qualify a release ZIP or a
live MyGPT deployment.

## Reused mechanisms and corrections

- **Public alias routing:** discovery/HTTP admission used
  `PUBLIC_TURN_ALIAS_TO_CAPABILITY`, but the router used an older internal map.
  Public execution now uses that same public map. Existing `storage` and
  `possessions` aliases work; `construction` is added and advertised. Trusted
  internal aliases remain separate. No capability or actor-safety bypass.
- **Business:** the existing registered adapter now exposes pause/resume as
  well as options/status/operate. Current canonical organization leaders can
  control existing local faction producers. Inventory/balance projections and
  production use the true asset owner's ledger. Membership alone grants no
  management power. Revalidate owner, location and recipe after simulation;
  changed identity rolls back rather than misreporting another ledger.
- **Farming:** the existing registered adapter exposes pause/resume for local
  character-owned, explicitly opted-in finite extractors. Discovery includes
  inactive assets and state-specific actions. Work remains a canonical
  60-minute simulation interval, not caller-authored yield.
- **Shared production control:** `EconomyKernel.set_production_active_db`
  preserves asset definition, resources, settled work credit and active time
  since the last hourly tick. Pause records a namespaced timestamp in existing
  asset state; resume shifts the processing clock by only the paused interval
  and removes that marker. Legacy inactive assets start from resume time.
  Resume cannot backfill paused time; repeated same-state control leaves the
  clock unchanged. Adapters own receipts, revisions and private events in the
  same write transaction. Controls cost zero world minutes.
- **Organization delegation:** the existing profile `agency_objectives` and
  agency planner receive a bounded `seek_paid_work` objective for an eligible
  NPC role-holder. Public options/delegate/status/withdraw accept no custom
  effects, operators, priority or arbitrary NPC target. The normal agency
  scheduler, not the adapter, finds/reserves an eligible job. This is a queued
  objective processed at the existing daily agency boundary, not a guaranteed
  job or wages for the player. Withdrawal does not
  undo completed consequences or cancel a separate employment reservation.
- **Organization schema installation:** fixed `set.issubset(SQL_string)`,
  which compared action names with individual characters and caused every
  startup to rebuild the command table. Membership checks now test each action
  string in the SQL. The existing widening migration preserves receipts.

## Evidence and limits

Review found and fixed a real partial-time defect in the initial controls:
public actions can advance five minutes without crossing an hourly economy
boundary, so resetting the processing clock on pause lost earned time. The
pause marker now preserves that remainder. The public farming regression
advances 5 active minutes, pauses for 180, resumes for 55, and asserts exactly
one harvested unit and one depleted unit, not 55/60 or four units. Root ran
that regression successfully (1 passed, 6.98 seconds).

Organization public-turn witness independently passes using 1,440 elapsed
minutes to cross the existing daily agency boundary. A one-minute advance
does not promise autonomous work. Sol independently repeated the isolated
public witness three times; the six-test objective file and existing receipt
migration/contract checks also passed. Withdrawal leaves completed employment
consequences intact. No direct `AgencyKernel.step_db` is used to make the
public witness succeed.

Root's public catalog/contract/error/instruction batch: **160 passed**, one
existing Starlette/httpx deprecation warning, 46.14 seconds. The first new alias
tests reached completed results but asserted the wrong response field name;
corrected `capability` to the actual `capability_id`, then reran successfully.
Root farming, construction-chain and rental checks passed in the preceding
24-pass/3-test-assertion-failure batch. Independent Terra reran final business
controls: **3 passed**, including identity-change rollback. Batches overlap;
do not sum them into a full-suite count. Final integration result recorded below.

Final root integration batch: **57 passed, 1 failed in 196.00 seconds**. The
one failure was the newly extended business test incorrectly expecting the
five-minute remainder to be already settled `work_credit` after the 04:00
hourly boundary, rather than still-unprocessed time from 04:00 to 04:05. Sol
corrected that assertion to verify both the actual zero settled credit and
the retained five-minute clock remainder; no further production-code change.
Root reran the frozen business file: **3 passed in 27.87 seconds**. Thus every
node in the bounded integration set has a passing current-source result, but
there was no subsequent single all-green rerun of the entire 58-node batch.
The combined batch includes the real public organization-to-agency witness,
existing organization/agency regressions, farming, business, alias catalog
and builder-instruction checks. It is not full repository qualification.

Frozen business source SHA-256:
`73956646800c0161786d37ef139d7f6c39ae8aa128bcc85faefbb529e4f124a6`;
test SHA-256:
`5fa5f36fd0c9676c44169a284aa78fbf21bf7a17cc6d059416ab7808d6ad6018`.
Independent Terra reran the final public fractional farm/business checks:
2 passed. The remaining model limitation is that deferred partial work uses
the canonical next-boundary labor factors, not historical intra-hour factors;
this update deliberately preserves existing boundary-based simulation rules.

Both exported schemas carry contract 2.6 and have matching SHA-256
`d2ba2ab534d9a92b9602618f7e46cfbdcc120c467df7799be44eb44e7c323181`.
The builder instructions are 7,942 UTF-8 bytes. Focused adapter/test lint is
clean; broader modules retain unrelated lint findings (including existing
organization conditional-style findings and economy-module warnings). No
repository-wide lint-clean or full-regression claim is made.

Librarian doctor/context used the authenticated catalog at commit
`542963cb10494e1694af03861b35594365df84a4`, catalog digest
`sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`,
snapshot `sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`.
Relevant entities: `librarian:system:world-engine/runtime-action-routing` and
`librarian:system:world-engine/living-simulation`. Eleven coarse entities and
no measured symbol bindings are navigation evidence, not proof of dirty-source
integration. Sol implementation and Terra review were bound to current source
and disposable-save executions.

Checklist corrected to **23 VERIFIED, 93 PARTIAL, 42 MISSING (158 total)**:
row 75 already had a complete four-facility public build/interior/reopen witness;
row 59 already had real rental but not its debt/tax/insolvency conjunction.
Descriptions of teaching and interrupted work were stale and corrected without
inflating those rows to complete.

This does not implement acquiring a business, customer service/staffing,
agronomic crop/livestock mechanics, universal NPC orders, party combat, debt,
taxes or every checklist behavior. PBEM optional policy stays off; canonical
actor/reference/resource checks stay on. No player saves or live credentials
were modified. Refresh the GPT's exported Action schema and instructions when
deploying this source; an old connected GPT does not gain these changes by itself.
