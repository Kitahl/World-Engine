# Shared checklist repair batch

This continuation reuses the existing checklist runner and provider registry.
It does not turn mapped test passes into whole-checklist completion.

## Parallel ownership

- Sol: replace duplicate visibility checks at crafting, maintenance,
  infrastructure and scene call sites with the existing public visibility
  predicate, preserving their separate availability/access rules.
- Sol: parameterize a public execution sweep over actual discovered read entry
  requests. Validate execution, canonical-state nonmutation and confidentiality;
  request ownership before repairing any runtime failure it finds.
- Terra: source trace and independent review. Business, farming and companion
  providers already exist; do not duplicate them.
- Root: contracts, runner mappings, exports, integrated verification and handoff.

## Implemented and reviewed connections

Sol implemented leader-authorized status/pause/resume of existing faction supply
targets through the organization provider. Reuse ItemLogisticsKernel and the
existing organization command receipt. No caller-created routes, markets,
stock, NPC authorization or target parameters. Do not wrap full target-save
blindly: it also resets scheduling and deletes order correlation. Preserve
in-transit protection, immutable target configuration, replay and ownership.
Contract version for this batch is 2.9, organization provider 5.10.0 and result
version 1.2. The focused public scenario uses actual downtime and shipment
delivery, then advances again after delivery. It verifies one procurement
transaction, conserved money/items and no repeated debit. Five new focused
tests passed; seven existing public organization contract tests passed.

This scenario exposed a shared scheduler defect: economy shipments finish as
`delivered`, but logistics orders only permit `completed`. Copying the shipment
status verbatim violated the order CHECK and rolled back a world update. The
reconciliation now maps delivered to completed without changing the shipment
ledger or duplicating procurement. Terra independently accepted the source
authority/transaction/projection checks. Existing-target controls do not imply
route authoring, supply agreements or a complete logistics player workflow.

Shared visibility repairs reuse the existing predicate across crafting, scene,
infrastructure, engine and maintenance. Local-service/feature limits apply after
filtering; maintenance truncation counts valid options. Malformed service JSON
is omitted. Actorless projections omit private-owner infrastructure; actor-aware
maintenance preserves owner access while denying foreign actors. Public equipment
snapshots carry viewer identity through the existing projection. Ten focused
tests passed and Terra independently accepted this scope. These changes do not
claim a wholesale malformed-data audit of every map/market parser.

The new registry-derived entry sweep covers all 16 registered providers and 19
advertised read requests through public turn execution. It checks completion,
canonical-state nonmutation and full-response confidentiality. This is entry
coverage, not every gameplay verb. Root expanded its state oracle to include
logistics targets/orders and facts; the combined batch verifies that final file.

Both public schema templates were regenerated from a disposable database and
have SHA-256 `966B53C47C720899C31495E9F0C1880C793C19B481D02D3F6CBF072298444FBF`.
No live GPT Action configuration or player credentials were changed.

## Combined batch

The existing runner completed all 17 mapped groups with two isolated workers:
**491 passed in 54 distinct files**, zero failures, errors, skips or timeouts.
Every execution unit returned PASS/exit 0. Source fingerprint was unchanged
across 232 inputs. First test started 2026-09-15 00:47:27 UTC; last finished
01:01:47 UTC (about 14 minutes 20 seconds including parallel execution).
Individual worker counts overlap this batch and must not be summed as independent
coverage. Counts above are recomputed from `test_units.counts`, not overlapping
group totals.

- [Machine evidence](../reports/checklist_runs/20260915T004725Z_84f3c8f6/report.json)
- [Readable evidence](../reports/checklist_runs/20260915T004725Z_84f3c8f6/report.md)

## Process assurance and limits

- Fired: derive, boundary, out-of-band review.
- Claim: the frozen mapped source batch passed, not whole-game completeness.
- Evidence: final runner process exit 0, unique unit counts, JUnit-backed results,
  unchanged before/after fingerprint and matching exported schema hashes.
- Counterevidence/boundaries: 45 master rows remain unmapped by this runner;
  mapped rows have partial scenario coverage. Live MyGPT, UI rendering, Windows
  startup/services, external tunnels, clean-ZIP qualification and arbitrary
  setting/long-horizon behavior were not exercised in this batch.
- Result: CLEARED for this source batch; release completeness remains UNKNOWN.
- Consequence: use these shared repairs as the next implementation baseline;
  do not promote whole checklist rows or announce a qualified release ZIP.

Master status remains **25 VERIFIED / 91 PARTIAL / 42 MISSING**. No rows were
promoted by menu coverage. Existing-target status/pause/resume is narrower than
row 60's transport and supply-agreement/route-establishment goal. Future work
must continue to distinguish existing mechanics needing an adapter from missing
domain behavior. No new router, generic effect executor, table or endpoint was
introduced in this batch. Player saves, credentials and installed apps remain
untouched.

## Gates

Use existing tests and fixture builders; add only uncovered regression cases.
Run the impacted groups after files are frozen. A common engine change selects
the broader mapped batch. Keep failures, skips, source changes and release/live
boundaries separate. Preserve player saves and credentials. Remaining checklist
counts are unchanged until a complete public gameplay witness justifies a change.
