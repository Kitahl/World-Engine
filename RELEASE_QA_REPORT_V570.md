# World Engine 5.7.0 qualification status

Date: 2026-09-05. **Not yet release-qualified.**

## Latest expansion qualification

Diagnostic release attempt 01 completed its full source suite: **1,702 passed,
9 failed, 2 skipped, 52 passing subtests in 1,702.27 seconds**. No ZIP was
released. Eight failures were stale schema/catalog identity assertions. The
archive fixture's ninth failure was a legitimate optional-item budget omission:
the 6,471-character archive did not fit the remaining 4,180 characters of its
30k budget, but appeared at 60k. The fixture now separately checks authorization
at 60k and explained budget eviction at 30k; compiler limits were not relaxed.

A six-action player-only Sol run consumed 140 game minutes, bought one provision
using existing funds, completed a quest contact and verified exact replay. It
found that the headless receipt discarded actor-safe mission-offer lists, and
headless new sessions omitted normal app item-profile defaults. These narrowly
scoped adapter repairs are included in the next freeze and have dedicated tests;
they do not invent NPC prose, investigation leads, equipment or funds. Old
sessions remain readable and are not retrofitted. Final packaged gate evidence
must supersede this diagnostic checkpoint before any release claim.

The same output-filter gap affected training offerings and enrollment IDs.
The repair covers all six existing public institution actions with explicit
DTO allowlists, one aggregate output allowance, and truthful truncation markers.
It does not expose private domain results. The context benchmark also now
imports World Engine before SQLite, matching the app-private Windows runtime;
the regenerated receipt passed all five canaries on SQLite 3.53.4.

The current candidate includes recurring item policies, body/creature profiles,
physical equipment and authored item use, NPC/faction procurement, and scheduled
repair/recharge with reservations. Schema is 29 and the action contract is 1.1.
Earlier sections below are historical evidence, not the current feature inventory.

The first post-expansion isolated gameplay/stress selection passed 9 tests in
288.61 seconds: public week/month play, multiple slots/characters and reopening,
civilization chunk/reopen consistency, and headless integration. This is scripted
engine/API gameplay, not a hosted-LLM story-quality evaluation. Focused item and
original-report reconciliation checks are ongoing. The full source and extracted
archive gates remain required; no release-qualified ZIP is claimed by this file.

The public equipment workflow subsequently passed: plan adds only a planned
audit receipt, execution spends the bounded action time once, exact replay is
inert, the same unit can be re-equipped, forged mechanics are rejected, and
reopening preserves the unit. Maintenance replay now correctly identifies its
already-committed receipt without reserving or consuming twice.

The reused headless controller required two migrations: public population now
asserts qualitative demographics without raw cohort counts; travel follows
freshly advertised exits one hop at a time instead of jumping to an undiscovered
two-hop destination. Both corrected runs passed 86 checks. Their base adventure
lasted 19 days 4 hours 45 minutes; independent copies then advanced exactly
7 days (7.39 seconds) and 30 days (25.89 seconds), with database integrity OK.
These copied advances are not seven-/thirty-day total story durations, nor an
LLM prose-quality measurement. Player saves were not involved.

Graphify located the older app/router/PBEM/time connections but its graph predates
the new contract; it is orientation, not proof of current behavior. Repository
Librarian doctor returned LIB-CATALOG-EMPTY at commit
46d44adfd4621c0cf701487ccbd99c3cd4e7e393. No authenticated Librarian integration
claim is made; no catalog ownership or commit was fabricated to clear that gate.

The final check-domain/PBEM/time focused gate passed 141 tests in 112.46 seconds.
Two transient wait regressions during the relocation (a removed constant still
referenced, then an absent optional activity ID indexed directly) were repaired
before freezing; ordinary wait is covered by the rerun. The graph was refreshed
as a separate eight-file AST snapshot; structural edges are not runtime proof.

Complete transport measurements from disposable small fixtures: capabilities
46,403 characters/UTF-8 bytes; actor context response 21,366 (context-packet
slice 17,399); equipment response 22,418. These include their respective full
JSON envelopes, not just the compiler's content budget. Discovery is a separate
response, not free context. These are not token counts or model writing scores.

The release-tool preflight also repaired stale independent expectations for
36 internal capabilities, schema 29, and the 7,995-byte active instructions;
all five public Action operation IDs remain unchanged. The new item/proposal/
check tests are explicitly included in the critical release inventory.

## Original-report closure wave

Candidate04 completed the full source suite: 1,667 passed, 3 failed, 2 skipped,
52 passing subtests in 1,409.31 seconds. It was not released. Two stale fixtures
were migrated without relaxing production checks: a bound character for image
requests, and explicit 4,000-character rejection plus deterministic 8,000 fit.
The third failure was an actual generator-compatibility regression: starter
resources are now scoped to the current new-game demographic profile, preserving
the original low-level WEGEN-2 golden unchanged. All three exact failed nodes
plus current/legacy starter controls pass together: 6 passed in 8.39 seconds
(`reviews/v570_full_suite_failures_fixed_12.xml`). Fresh full qualification is
still required for that corrected source.

Candidate 03 was also cancelled before ZIP creation: a new disposable public
fixture reproduced an active owned quest disappearing outside its quest region
(original report 2 item 13). The broad local-world projection was not sufficient
for the controlled character's quest journal. A separate actor-owned projection
repair and fresh qualification are required; candidate03 logs are not a pass.
The owned-quest repair now passes 3 dedicated public regression tests and 28
retained context/projection tests. It exposes only public active controlled-
actor quests across regions, plus local unowned quests, capped at 50 with safe
counts and budget omission metadata. The original campaign remains untouched.
The same complete-context check found the legacy resource-reserve price block
still player-visible alongside canonical Economy quotes. It is now GM-only;
the real public Economy projection and transactional market stock remain intact.

The two original reports now have separate numbered reconciliations in
`docs/QA_STRESS_REPORT_RECONCILIATION_V570.md` (28 sections) and
`docs/QA_LOOP_2_RECONCILIATION_V570.md` (44 sections). Fixed bugs, unsupported
extensions, and campaign-specific unverified cases are not interchangeable.

Candidate 02 was deliberately cancelled during source tests, before ZIP
creation. The repaired candidate removes caller ability from skill checks,
shares the actual rules operation allowlist, protects local scene context,
records bounded private arrival knowledge transactionally, and gives generated
classless starts real provisions through the existing inventory ledger.
Public population disclosure and visual-context deduplication are also repaired
in this closure wave. Existing player saves are not backfilled or reset.

Final combined repair selection: `v570_report_closure_10.xml` — 92 passed in
20.35 seconds, one JUnit record-property format warning. The fresh context
receipt passes all five qualification checks with private SQLite 3.53.4.
Worker's final changed public-population selection: 11 passed in 6.11 seconds.

Final prequalification selection `v570_report_final_11.xml`: 135 passed,
1 platform skip, 1 failed critical-test-inventory assertion, 2 warnings in
35.56 seconds. All gameplay repair tests passed. The four new test files were
then added to the existing critical verifier and the failed node passed in
0.14 seconds. The next full source/package run must qualify that correction.

Focused root evidence: `v570_arrival_scene_08.xml` — 9 passed in 8.35 seconds;
`v570_report_repairs_09.xml` — 11 passed in 13.47 seconds. They overlap and
must not be summed or represented as full release qualification.

At that earlier checkpoint, autonomous item management covered only the opt-in
NPC consumable episode. The current expansion adds recurring policies, equipment,
procurement/logistics, organization supply, creature profiles, and maintenance;
see the latest qualification section above and the item-management guide for
the explicit supported boundaries.

## Current canonical-contract qualification wave

The sections below this update retain historical development evidence; their
"current" hashes and counts do not qualify this new source revision.

- Full diagnostic collection: 1,566 passed, 27 failed, 2 skipped, 52 passing
  subtests in 1,499.85 seconds (`reviews/v570_full_canonical_01.xml`). The run
  overlapped final repairs and is diagnostic, not frozen qualification.
- Confirmed defects repaired include dependent travel receiving zero time after
  a preflight denial, movement during active combat, remote activity/combat
  targets, caller-selected activity advantage, public remote image references,
  and combat deletion/ID-collision races between preflight and provider commit.
- Integrated authority boundary gate: 25 passed in 27.94 seconds
  (`reviews/v570_authority_integrated_02.xml`); subsequent combat race tests
  extend that coverage and require a final combined rerun.
- Isolated public week/month scenarios: 2 passed in 42.75 seconds. Mira made
  14 public turns over 7 days; Oren made 37 over 30 days. These are scripted
  HTTP mechanics fixtures, not hosted-LLM storytelling or every 4X system.
- Release headless scenario: Elian Reed, level 1 dockhand, 78 checks passed,
  zero failed (`reviews/v570_headless_contract_01`). Its copied-database
  30-day horizon took 17.45 seconds. Trusted fixture setup is explicitly
  labelled in the scenario report and is not player authority.
- Contract/release-tool/transport preflight: 140 passed, 2 platform skips in
  51.21 seconds (`reviews/v570_contract_release_preflight_03.xml`). Counts
  overlap other runs and must not be summed.

Final integration selections: time/headless 61 passed; contract/reference and
legacy-mechanics selection 109 passed; all-capability forged-actor matrix 15
passed; final time/rule/image selection 42 passed; bounded quest freshness and
whole-transport selection 8 passed. These overlap and are not a combined total.
Dialogue target movement between preflight and commit now rejects without an
interaction event or time charge. Quest freshness has a closed three-field
public projection; future events do not falsely make current state stale.

Remaining release gates: freeze reviewed inputs, full source qualification,
then full independently extracted ZIP qualification. The generated handoff and
audit receipts beside the ZIP supersede this prequalification checkpoint only
if every gate passes. No qualified archive is implied by this source report.

Tests use isolated disposable databases; production saves are not test fixtures. Sol high and Terra high workers implement and independently review bounded slices. No OpenRouter agent or external LLM playthrough is represented by these engine tests.

## Recorded development evidence

- Integrated generation/coordinator/public new-game/long-horizon selection: 18 passed in 86.55 seconds before the final road-reserve correction. Includes deterministic 7/30-day whole advances versus irregular chunks and reopen.
- Three-settlement measured advance: 7 days 4.50 seconds; 30 days 13.97 seconds. The month wrote 540 decision receipts. These are machine/workload measurements, not universal speed guarantees, and must be rerun for the final candidate.
- Extreme represented population: about 10.2 million people in nine aggregate cohorts and four named NPCs, seven days in 4.42 seconds. This is not ten million individually simulated agents.
- Corrected public culture implementation: seven tests passed, including production scheduling, actual contact, all-dimension atomicity, scope-order invariance and duplicate-scope rejection; adjacent coordinator/economy selection: 16 passed.
- Organization lifecycle worker: 16 society tests, 19 organization regressions; independent review is separate from implementation self-report.

## Open qualification gates

- Passed development geometry review: 38 adjacent tests, 12 sites with zero street intersections on the reviewed seed; provenance attacks rejected.
- Passed integrated geometry/culture/generation/7-day/30-day/multi-batch selection: 30 tests in 180.35 seconds (`reviews/v570_civilization_integrated_01.xml`). The 20-settlement week drained all 840 decisions across 120 scopes in 28.81 seconds on this concurrent development run.
- Passed current ChatGPT instructions, New Game/bootstrap/Continue, save isolation and headless controller selection: 32 tests in 73.37 seconds (`reviews/v570_setup_headless_03.xml`). Headless SVG output overflow and its incorrect successful exit status were fixed; the final text observation retains known routes and scale.
- Passed the static five-Action audit, with zero missing/extra/duplicate operations. Runtime parity is separately exercised by setup tests/verifier.
- Context capacity was remeasured after the privacy/catalog/location integration: all five checks pass against the current measured source hashes. See the repair-wave receipt below. Compiler capacity only, not LLM writing quality.
- Additive schema 27 to 28 migration, private SQLite policy and package provenance.
- Complete source suite and release verifier.
- Hash-authorized archive, clean extraction, complete extracted suite and final archive hash/handoff.

## Current-source baseline and stale-identity correction

- The isolated pre-item full-source baseline started at 2026-09-05T10:14:10-07:00 and collected 1,503 tests: 1,490 passed, 11 failed and 2 skipped in 1,483.851 seconds. Its JUnit receipt is `reviews/v570_full_source_04.xml` (SHA-256 `ae1eda79800485089600333b8bc7199ad63a85f216801262d4337435a5784e4f`). The collection boundary contained 127 test files and 52 `world_engine` Python files with aggregate inventory SHA-256 `19d842517c26dc6e96fff87be31fdb54a5ad2b67abfb83ee29ea8380dc16064b`.
- All 11 failures were strict but stale 5.6.0 identity assertions in seven historical regression files; current runtime, startup, schema and Companion surfaces consistently reported the intended 5.7.0 release. The assertions remain strict and now pin 5.7.0, while the active-identity test calls the current 5.7 verifier. The exact 11 failed nodes plus the current identity audit passed 12/12 in 3.99 seconds; the current identity and release-contract pair then passed 2/2 in 0.21 seconds (the identity node was deliberately repeated).
- This does not make the complete source suite green: no full rerun has occurred after the assertion corrections; item-management and mechanism-policy changes made after baseline collection, together with the pending PBEM integration, are outside that receipt. A fresh isolated full-source run remains required before release qualification or packaging.

## Player QA and item-management repair wave

Implemented and checked in the working tree (not committed or packaged):

- Campaign-scoped PBEM reference validation for routes and markets; explicit invalid/remote population requests reject instead of silently becoming local reads. Omitted population location still defaults truthfully to the actor.
- Actor-known route graph filtering at planning and execution. Missing, unbound, inconsistent, undiscovered and wrong-actor map references fail without revealing which exists. Hidden intermediate maps/portals cannot provide shortcuts; trusted actorless lookup retains its internal view. Search bounds, finite costs, settled-goal correctness and budget exhaustion are checked. Private malformed portals are filtered before semantic validation.
- Shared HTTP admission constants and public capability discovery, excluding internal/permanently denied commands and disabled aliases. Semantic catalog hash, runtime identity and corrected dialogue/environment/economy/check hints. Safe discovery works under narrative enforce mode without exposing raw context or allowing caller downgrade. Five public Actions remain unchanged.
- Player NPC context and dialogue omit exact HP/max HP/AC and internal faction ID. Trusted NPC sheets and the controlled character's own mechanics remain intact.
- Image cues use the existing read-only local/world weather projection before campaign fallback; image history/deduplication remains intact.
- Typed actor location synchronization closes conflicting physical-location periods, preserves historical/revisit intervals and coarse authored relations, and does not churn unchanged current relationships.
- Opt-in NPC consumable episodes use existing Agency/MOP scheduling, real owned stock and existing needs. Actual persisted pending-step identity is enforced; replay cannot consume twice. Both effect and final execution events use validated actor-private scope, and retry registration rejects static-record tampering. This is not recurring universal equipment/logistics automation.

Verification boundaries:

- Integrated selection: **189 passed**, zero failed/errors/skipped, 261.19 seconds. JUnit `reviews/v570_player_qa_integration_01.xml`, SHA-256 `e397ee02afddd94d937afb9eb8a2fc84a1727fa255f673aad2a64a30cc697695`. Includes item/mechanism, public API/setup, PBEM, context and deterministic 7/30-day whole-versus-irregular-chunk/reopen civilization tests, aggregate-population control and 20-settlement week. This collection preceded the last portal-ordering/binding hardening; those deltas were independently tested and included in the final selection below.
- Final frozen-source release-tool/catalog/PBEM/epistemic/route selection: **56 passed, 1 skipped**, 36.52 seconds. The skip is the existing platform-dependent symlink-source case. Third-party Starlette/httpx deprecation warning remains. Counts overlap earlier runs and must not be added into a unique-test total.
- Independent final route review: four tests passed, including malformed private portal exclusion, forged viewer/unknown map denial, plan-to-execute recheck, trusted graph control and bounded shortest-path behavior.
- Fresh compiler receipt: `reviews/v570_context_capacity_05.json`, SHA-256 `b2260a8d6d7ae9f4032db9ad5099af298dc45cd29a2bfc8f889c8e96bc920426`. Fifteen samples: twelve compile; three reject undersized budgets explicitly. All five qualification flags pass. Watched engine/router/action-time files were stable throughout. The promoted `benchmarks/WORLD_ENGINE_V570_CONTEXT_CAPACITY.json` matches the generated receipt after line-ending normalization (promoted hash `87d577a23558efdabc679f15921be673f661247cbbba992964a55adef39870a6`); the previous content is retained in `reviews/v570_context_capacity_before_05.json`.
- Scoped new-file lint, fatal-code checks and patch whitespace checks pass. Whole-file legacy lint issues are not represented as repaired.

Remaining: full shared executable capability input schemas (corrected hints are not that implementation); actor-safe actionable scene/context and remaining QA ledger; explicit quest-projection staleness under a large bounded backlog; later item equipment/recurring procurement/organization/creature stages; fresh complete source suite and clean-extracted package qualification. Ordinary quest prerequisite/arrival controls pass. A backlog over four 256-event batches warns and recovers exactly once through subsequent bounded processing; no unbounded drain was added.

No new release ZIP or all-green claim is implied by this report. Live GPT Builder configuration, named-provider accounts, physical audio output, Windows services and graphical WebView behavior need their own machine/account evidence. Automated headless engine simulation does not measure LLM storytelling quality.

## 2026-09-13 final integration checkpoint

The last eight failures from the interrupted 948-pass diagnostic were
reconciled against current behavior. Obsolete tests now opt into PBEM only when
they are testing PBEM compatibility; default public and headless clients accept
canonical successful actions while the policy remains off. A real ordering bug
was repaired so active-combat denials occur before time planning.

Focused current-source evidence:

- spatial brief plus corrected remainder cases: 57 passed across the initial
  56-pass/1-fail collection and the exact corrected rerun;
- PBEM-off compatibility: 78 passed (`deliverables/player_mechanisms_pbem_off_compat_20260913.xml`);
- combat-denial ordering: 25 passed (`deliverables/player_mechanisms_combat_denial_gate_20260913.xml`);
- adjacent originally failing files: 32 passed (`deliverables/player_mechanisms_first_failures_final_20260913.xml`).

These collections overlap other evidence and are not summed into a unique total.
OpenAPI was regenerated from the application after adding the closed optional
`spatial_brief`; the public surface still has exactly five Action operations and
reports WE-ACTION-CONTRACT-1.4. Final source and clean-extracted package runs are
still required before the generated handoff may mark the archive qualified.

The first frozen-manifest package attempt compiled all 375 approved Python files
and passed import provenance, then completed the entire source suite with 2,085
passed, 2 skipped and 52 passing subtests. Its five failures were one obsolete
hard-coded catalog count repeated across the v5.6 compatibility fixture: it
expected 36 current capabilities after four reviewed v5.7 player providers had
made the exact catalog 40. Runtime catalog logic was unchanged. The fixture now
pins 40 while retaining missing, extra, duplicate, substitution and malformed
negative cases; the exact five nodes passed independently. Because source changed,
that attempt is diagnostic only and a new frozen-manifest build is required.
