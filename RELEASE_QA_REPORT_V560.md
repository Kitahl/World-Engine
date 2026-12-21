# World Engine 5.6.0 QA report

Status: **release qualification in progress**. No complete new-version suite or
clean-extracted archive pass is asserted by this source document. The final
`WORLD_ENGINE_V560_HANDOFF.json`, its source manifest and ZIP SHA-256 are the
authoritative packaging results when present and successful.

## Recorded integration evidence

Focused runs overlap and must not be added together:

- 34 strict-knowledge and router tests passed.
- 28 public new-game/default and action-time tests passed.
- 25 mission-adversarial/public-interface tests passed after the earned-reward
  incapacity defect was reproduced and fixed.
- 19 narrative tests passed after updating the internal capability-catalogue
  regression from 33 to 34, preserving uniqueness and the appended capability.
- The broad baseline stopped on that old count assertion after 613 passing
  tests and 8 passing subtests. This was not a full-suite pass.
- Independent review reproduced distant-event flooding that could freeze a
  local wait; the repair has focused review tests and awaits final full-suite
  qualification.
- A later remainder run passed 352 tests and 31 subtests before the historical
  v5.2 context-capacity audit correctly rejected changed source hashes. Its old
  receipt is retained; a fresh v5.6 receipt and current verifier gate are required.
- Setup/metadata preflight passed 60 tests with one platform-dependent skip.
- Root reran 37 construction/disaster/interruption/private-SQLite boundary tests
  successfully, including shared revision and actual earthquake boundary time.
- The reused authenticated headless harness passed 78 checks, with an actual
  30-day simulation phase measured at 4.9074 s. This is not LLM narrative quality.
- A Terra-high player confined to public CLI observations made 12 successful
  choices over 2,215 game minutes; one advertised investigation routed to dialogue
  and failed without mutation. That exact defect now has a dedicated repair gate.
- A 256-NPC/30-day employment diagnostic paid every worker, recorded 5,504 paid
  settlements, conserved 8,960 gp and ended with integrity OK and zero FK errors.
  Its 16.8284 s advance ran under host contention; no general capacity claim follows.
- Final root action rerun passed 22 tests, including authenticated HTTP execution,
  private/stale/cross-actor denial, exact 120-minute cost and replay boundaries.
  The original player-session investigation was also retried through the actual
  CLI: success, then an identical retry with no extra time or revision.
- Root locality rerun passed 15 tests; package-manifest regressions passed 29
  with one Windows symlink-privilege skip. These are overlapping focused checks.
- An isolated actual 5.5.2 save slot migrated from schema 26 to 27, retaining
  exactly the rows of 196 common non-feature tables, with integrity OK and zero
  FK errors. Slot-based public resume and a zero-time legal action succeeded.
  New empty tables and schema-feature receipt/timestamp changes are disclosed in
  the external migration report; no new-game defaults were retrofitted.
- The regenerated current-source context receipt passed determinism, exact
  accounting and confidentiality canaries across three profiles/five budgets.
  All selected authorized candidates fit at 60,000 characters; this does not
  measure whole-world completeness, model recall or writing quality.
- First complete release attempt: 1,312 tests and 52 subtests passed, one test
  failed and one was skipped (1,287.73 s). The failing test deterministically
  imported the historical 5.5 verifier while asserting 5.6 identity; the import
  was corrected without removing assertions. Its target failed 3/3 before and
  passed 3/3 after; the affected startup file passed 22 tests/two subtests.
- That attempt's separate narrative audit failed only its stale 33-capability
  count. It now checks an independent exact 35-ID catalogue, including missing,
  extra, duplicate, malformed and same-count-substitution regressions. All other
  narrative checks, the actual 5.6 verifier and authenticated month harness
  passed in the failed attempt. Complete qualification must still be rerun.
- Second complete source attempt: 1,320 tests and 52 subtests passed, one skip,
  no failures (1,147.99 s); every separate source audit also passed. A subsequent
  real disposable-venv probe nevertheless reproduced missing Mapwright being
  skipped by startup's narrow readiness check. Extraction was stopped and the
  candidate retained as UNQUALIFIED; no release handoff was issued.
- Startup now checks every declared runtime import plus Pydantic and the exact
  Mapwright/NumPy pins before and after its existing repair command. Root reran
  90 related tests/two subtests successfully with one skip; independent review
  accepted the fix. The real disposable-venv retest then removed Mapwright,
  triggered the updated helper's actual pip install (exit 0), restored exact
  0.27.1 and resumed the existing isolated save. Root independently verified
  restored package versions and locations. The final source/clean-extracted
  qualification must still be refreshed against the repaired startup hash.

Additional integration repairs: default-local institution missions no longer
match unrelated remote completion events; explicitly authored remote targets
remain possible. The release lifecycle verifier now imports the app only after
selecting disposable stores in an isolated child, with an untouched-sentinel test.

Machine-readable JUnit receipts for root-run checks live in the task workspace's
`reviews/emergent_life_v1` directory. The packaged combined-world report, when
included, describes only its exact fixture and actual elapsed horizon.

## Required final gates

1. Stable source inventory: reviewed SHA-256 manifest includes all tracked
   baseline files and explicitly reviewed new files; no credentials, saves,
   databases, caches, path aliases, symlinks or escaped paths.
2. Full current source pytest suite, compilation and import provenance.
3. Exact five public Actions, schema references, valid save/bootstrap/resume and
   active instruction/version coherence.
4. Disposable new-game, existing-save/reopen, actor/campaign isolation, replay,
   transaction rollback, confidentiality and resource conservation scenarios.
5. Real scheduler week/month cascades and independently reviewed financial,
   knowledge, interruption and capacity boundaries.
6. Hash-stable archive construction followed by clean-extracted full regression,
   strict release verifier and confined headless-month gates.

A timeout, interrupted process, unrun gate or implementer statement alone is not
success. If source changes during qualification, the manifest/gates must be
refreshed and the affected results rerun.

## Test scope

Configured deterministic scenarios exercise actual domain kernels and scheduler
boundaries. They are not free-form LLM roleplay, and a stored NPC row does not
count as an acting agent. Economy conservation includes escrow and explicitly
consumed construction resources. A day counter alone is not evidence of a
causal simulation. Required effects are asserted against durable owner state and
receipts; initial fixture inputs are distinguished from generated outcomes.

Tests use disposable stores, not the player's active save. No campaign was reset,
seeded in the deployed engine, or externally published during source QA.

## Known unverified boundaries

Live ChatGPT Builder/schema update, live ngrok/Cloudflare/Tailscale connectivity,
Windows double-click/service execution, physical sound and complete pywebview
interaction remain unverified for this update. The profiling is bounded and
does not establish universal performance, complete 4X parity or unlimited
LLM-readable world detail. Bastion Hermes failed to load due to plugin/checkout
API drift; no Hermes clearance is claimed.
