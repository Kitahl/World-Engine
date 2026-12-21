# C1 public turn evidence

## Target binding and commit checks on 2.26

This section supersedes the earlier notes about pending C1 review below. The [master](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics) records the acceptance decision. The 158 gameplay requirements have a separate ledger.

### Source and observations

- [x] The [257-operation run](c1_boundary_full_226.jsonl) checked the 35 public families. It observed 259 refreshes inside transactions without a write during validation. All 257 unbound actors failed authorization. The 283 altered references across 209 operations returned the same unavailable code. The other 48 fixture inputs contained no applicable string reference. There were 255 original result replays and two privacy-preserving succession acknowledgments.
- [x] The first combined regression run found an error in the losing harvest request. It received a missing-reference error because the method lookup excluded exhausted nodes. The resolver now checks the method on an already known, visible patch even at zero stock. Only discovery requires positive stock. The provider returns `WILDERNESS_STOCK_UNAVAILABLE`. A [separate final run](c1_boundary_wilderness_226.jsonl) covered all 18 wilderness operations. The 14 focused checks passed, including both resource races, the HTTP refresh, method and replacement controls, and travel selection with an updated in-memory inventory schema. The client reported a Starlette deprecation warning. The earlier failed aggregate does not qualify the changed sources.

- [x] The [router](../world_engine/turn_router.py) checks the selected character of the requested campaign and the revision again inside [the provider write reservation](../world_engine/engine.py). It repeats the contract's public target resolution and the configured PBEM policy. A changed effective action, route or duration cannot be substituted at that point. The read path rechecks access before accepting a result. The provider still computes prices, rolls, available quantities and consequences. This does not turn a sequence of independently committed provider stages into one database transaction.
- [x] [Nine dispatch races](../tests/test_c1_commit_refresh.py) exercise withdrawal of authority, changed roll modifiers, recipe terms, a newly hidden speaker and a read for the wrong character. The tests include changes made without advancing the revision. [Other races](../tests/test_c1_integrated_guards.py) cover an archive, a character switch, a competing revision and two uses of the last grain. [Resource contention](../tests/test_c1_engine_safety.py) also checks a stable failure on retry after reopening.
- [x] [Registered providers](../tests/test_c1_registered_visibility.py) recheck current construction quotes, occupancy and work location. Farm and wilderness actions bind a visible resource and supported method. Changing a crop, yield source or recruitment fee during elapsed time must roll the attempt back. [Earlier providers](../tests/test_c1_legacy_visibility.py) check educators, organization roles, map endpoints, previously discovered destinations, waits and the seller's or buyer's inventory.
- [x] [Travel](../tests/test_c1_route_authority.py) uses the same public edges for character routes, estimates and current exits. A shorter hidden road cannot alter the public journey. Trusted routing keeps the full graph. A concealed permit cannot open a border. A hidden stack cannot receive or supply party goods. Concealed cargo still counts towards carried weight.

### How to repeat the operation check

Use only disposable captures from the [desktop recorder](../tests/desktop_capture.py). The [driver](../benchmarks/c1_boundaries.py) checks one usable pre-turn state per operation. It opens each copy in an isolated profile. It tries an unbound actor and changes each sampled string reference separately, excluding identifiers for new entities. An operation without a reference still gets the actor check. It observes the real transaction refresh without changing its return value. It compares the clock, revision, campaign randomness, inventory, balances, transactions, resources, reservations, activities, shifts, events, characters and NPCs across preview and retry. The turn ledger and caches may change. A completed succession returns a restricted acknowledgment.

```powershell
python -B benchmarks/c1_boundaries.py fresh-output.jsonl capture-folder-a capture-folder-b --workers 4 --full
```

The desktop uses a 60,000-character context limit. During development the crowded knowledge example required 16,564 characters for mandatory context with the 14,000-character router default. The smaller budget failed explicitly. The desktop limit allowed the same request. This remains a C2 context and recovery case for smaller clients. The driver exercises the public router with optional PBEM off. Separate focused cases cover both policy settings. It does not exhaust all parameters, arbitrary concurrent writers, client rendering or every possible setting.

## Late binding and environment follow-up

The [read race](../tests/test_c1_read_claim.py) switched the save's character after preparing a plan or context, without changing the revision. Both requests previously passed that point. The [router](../world_engine/turn_router.py) now checks the binding and revision under the write reservation before retaining either result. The failed read leaves the request key available. An older campaign without any slot still follows the existing compatibility path. The actor must exist in that campaign, but no active slot identifies the owner.

The [environment checks](../tests/test_c1_environment_sources.py) compare hidden inventory with unavailable items, stale actors with previously valid sources, and typed local events with arbitrary prose. Both the resolver and provider consult the same source checks. Opaque zone sources and untyped historical event descriptions no longer establish ignition. The desktop uses the same item validation. Active hidden effects and their provenance stay out of the public inspection result. These checks cover specific paths. C1 still requires review of changing targets and competition in other providers.

The four engineering gates are in [the master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics).
This record covers the common engine boundary, public execution samples and specific cross-system transactions.
It uses local changes on `claude/v5.1.0-pywebview-ui-adaptation`, HEAD
`542963cb10494e1694af03861b35594365df84a4`. Librarian doctor found 11 entities and zero
findings. The World Engine search matched snapshot
`sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`.
It returned no catalog entity for `turn_router`. The working files and test results
below extend beyond the committed catalog.

## Public action and desktop evidence for contract 2.26

Use the [operation table](C12_RUNTIME_ACTIONS.md) or its [JSON equivalent](c12_runtime_actions.json) for the current sample. The static controller index links scenarios curated from source. It has a different scope. The runtime table records which controller completed a public step in a passing test. One operation can appear in several columns. A completed attempt can include an in-world failure.

### Desktop follow-up

See the [desktop evidence](DESKTOP_ACCESS_226.md) for the operation-by-operation replay, review fields, clock and event observations. The workflow groups below recheck operation IDs using real tests. The controller mix depends on the selected tests. Keep the replay separate from this measurement. Run them in a current source checkout with the matching Python environment and bridge dependencies. Use new output directories on each run.

```powershell
python -B scripts/checklist_runner.py --run --witness-actions --workers 4 --timeout 2100 --group operation-recheck-226-1 --output reports/checklist_runs/operations_a
python -B scripts/checklist_runner.py --run --witness-actions --workers 4 --timeout 2100 --group operation-recheck-226-2 --group boundary-recheck-226 --output reports/checklist_runs/operations_b
python -B scripts/action_coverage.py reports/checklist_runs/operations_a/report.json reports/checklist_runs/operations_b/report.json --output reports/operation_review.md --json-output reports/operation_review.json
```

Check the number of accepted reports and covered IDs before replacing either reference file. An earlier broad run had 420 passes out of 421 case executions with 391 distinct cases across the three selections. The failing scenario found a missing mission-status and abandonment menu after a character change. Its failed aggregate was excluded. A separate set of 26 follow-up checks passed, covering the mission switch, desktop agreements and civic actions, survival visibility and freight timing. The test client reported a Starlette deprecation warning.

### [Baseline before the desktop follow-up](C12_PRE_DESKTOP_226.md)

The counts below belong to the earlier selection. [Original machine-readable baseline](c12_pre_desktop_226.json).

- [x] **Completed execution.** All 257 operation IDs across 35 families had an accepted public step in the three source-matched reports. The runs passed 104, 79 and 194 cases respectively, with 352 distinct cases in 102 files after removing overlap. Zero errors, failures or skips. The runs emitted Starlette test-client deprecation warnings and pytest warnings about recording properties with xunit2. The operation recorder uses separate action files.
- [x] **Controller attribution.** 39 operations reached the desktop approval path, 18 the HTTP handler and 231 the router directly. These sets overlap. For 205 operations the only observed controller in this sample was the router. That leaves their client access unproven by this measurement. The report includes each of the 16 older families alongside the 19 registered ones.
- [ ] **Remaining C1 and C2 work.** Exercise changing and inaccessible targets per branch and verify controller-specific discovery, terms, risk and outcomes. Complete the operation-specific authority, knowledge, cost and event traces. The static index still has 194 entries without a knowledge trace and 146 without a cost owner trace. A missing trace alone cannot establish a missing rule. Ordinary language through a connected graphical ChatGPT client and rendered illustrations remain open.

To repeat the sample, use a fresh output directory per command. Keep the source unchanged until all three reports have been joined.

```powershell
python -B scripts/checklist_runner.py --run --witness-actions --group interaction-control-226 --group domain-controls-226 --group site-handoff-226 --group controller-index --workers 4 --output reports/checklist_runs/offers
python -B scripts/checklist_runner.py --run --witness-actions --group operation-sample-226 --workers 4 --output reports/checklist_runs/operations
python -B scripts/checklist_runner.py --run --witness-actions --group c1-turn-safety --group c12-boundaries --group c12-choices --group c2-language --group c2-discovery --group commission-controller --group travel-language-226 --group c3-opportunities --workers 3 --output reports/checklist_runs/access
python -B scripts/action_coverage.py reports/checklist_runs/offers/report.json reports/checklist_runs/operations/report.json reports/checklist_runs/access/report.json --output docs/C12_RUNTIME_ACTIONS.md --json-output docs/c12_runtime_actions.json
```

### Plan and retry controls

- [x] **Keyed plan and replay.** [Operation-to-test links](c1_plan_replay_226.json) cover all 257 operation IDs across 108 passing cases in 93 test functions. The run used seven disposable batches, including the additional [forest](../tests/test_c3_land_and_wildlife.py) and [favor](../tests/test_c3_favor_delivery.py) controls. It overlaps the execution sample. The recorded links come from the probe's actual XML properties. The repeat helper can select a different set as new controller evidence arrives. Scenario file hashes in this export describe the files at export time.
- [x] **Competition and timing.** The separate access run includes [one patch with two claimants](../tests/test_c1_engine_safety.py), [workshop competition](../tests/test_commission_blockers.py), a changed actor, disabled capability and recovery of interrupted time. These are concrete races and authority changes. Other domains still require individual review of their final checks.

The [optional probe](../tests/c1_turn_probe.py) applies only to keyed public executions on disposable files in the active test directory. It plans an identical intent list with a fresh preview key before execution. For a completed first execution it compares the admitted capability plans and submits the identical execution key again. A retry must return the original turn and steps. A succession acknowledgment instead requires an empty context and no steps, so the previous character cannot see the heir's data.

Both preview and replay must preserve time, revision, the authoritative seed and random counter, inventories, balances, economic transactions, resource nodes, equipment reservations, activities, job shifts, events, characters and NPCs. Plan records and projection caches are outside this comparison. The probe does not prove access checks for all alternative targets or simulate concurrent writers. The [selection helper](../tests/run_turn_controls.py) uses the operation report to choose existing test functions and records observed operations separately from the selection. Check its output against the [manual](PLAYER_MANUAL.md#maintainer-reference).

### Desktop bridge session

An isolated caller used the desktop stdio server and a disposable local profile. The scene illustration request returned a brief at zero minutes. The first attempt to slip past Mira was declined locally. Time stayed at midnight. Approving a new attempt resulted in detection at 00:01. The attempt to pickpocket Oren also resulted in detection at 00:02. The negative request “do not pickpocket Oren” returned no choices.

The server returned 111,782 bytes in 23 response frames, including initialization, tool definitions, state, selected contracts, staged proposals and receipts. The largest response was 23,114 bytes. These figures measure the wire responses for this session. They exclude any extra client prompt, conversation history and image data. There was no connected graphical ChatGPT session or image render. This run preceded the inn wording correction. The correction restored “Bed reserved” and kept the end time on the receipt.

## Who handles the request

[Canonical design](CANONICAL_ACTION_REDESIGN.md) assigns syntax to the contract,
visibility to references, authorization to the boundary and consequences to owners.
[Shared action integration](SHARED_ACTION_INTEGRATION_2026_09_14.md) records the
earlier 16-provider run and the recovery contract for router-owned time.
The current [registry](../world_engine/public_action_providers.py) has 19 providers.
It supplies the contract, resolver, time quote, executor and projection for each.
The following source locations identify where those hooks are registered.

| Families | Registration and execution owner | Time |
|---|---|---|
| Crafting, justice, social, survival | [Shared adapters](../world_engine/public_action_providers.py#L202) call PlayerCraftingKernel, PlayerJusticeKernel, PlayerSocialKernel and PlayerSurvivalKernel | Router verifies a provider receipt before recovering time |
| Construction, discovery | [Shared adapters](../world_engine/public_action_providers.py#L486) dispatch to PlayerConstructionKernel and PlayerDiscoveryKernel | Provider |
| Organizations, housing, possessions, wilderness, institutions | [Life adapters](../world_engine/legacy_life_action_providers.py#L419) call PlayerOrganizationKernel.dispatch, PlayerHousingKernel.interact, PlayerPossessionKernel.interact, PlayerWildernessKernel.dispatch and WorldEngine.institution_interact | Provider |
| Advancement, business, companions, farming, knowledge | [PlayerAdvancementKernel](../world_engine/player_advancement.py#L703), [PlayerBusinessKernel](../world_engine/player_business.py#L2016), [PlayerCompanionKernel](../world_engine/player_companions.py#L1953), [PlayerFarmingKernel](../world_engine/player_farming.py#L595), [PlayerKnowledgeKernel](../world_engine/player_knowledge.py#L555) | Provider |
| Civic, office and warfare actions | [PlayerOrganizationCivicKernel](../world_engine/player_organization_civics.py#L587), [OrganizationOfficeKernel](../world_engine/organization_offices.py#L1061), [PlayerOrganizationWarfareKernel](../world_engine/player_organization_warfare.py#L817) | Provider |

The [contract fixtures](../tests/test_canonical_action_contracts.py#L30) also
cover the original capabilities. [Reference dispatch](../world_engine/action_references.py#L606)
handles equipment, ordinary interactions, movement, space, dialogue, economy,
affordances, environment, population, rules, combat and visual references.
[Turn execution](../world_engine/turn_router.py#L3204) keeps their individual
adapters, including checks and explicit waits. The registry sweep below
measures the 19 registered providers. It does not count legacy adapters as
registered providers.

### Where the other 16 families resolve

Start at [reference dispatch](../world_engine/action_references.py#L611). Check the [time plan](../world_engine/action_time.py#L387) and then the [executor](../world_engine/turn_router.py#L3204). The [older-route fixtures](../tests/test_c1_legacy_paths.py) exercise at least one branch in each family. This table describes time outside combat. During combat, consult the current combat admission and round clock. A zero estimate for the router alone does not establish that a domain task is immediate.

| Family | Reference and effect | Time source |
|---|---|---|
| `actor.move`, `space.route` | Resolve destination or route. Movement commits through the engine. A route preview leaves the character in place. | [Route calculation](../world_engine/action_time.py#L293) and pace for movement. No journey charged for preview. |
| `agency.affordance.execute`, `player.interact` | Resolve a public affordance or current local interaction. Agency and the interaction kernel own effects. | [Quoted duration](../world_engine/action_time.py#L458) for the selected response. |
| `combat.start`, `combat.next`, `combat.end` | Check the encounter or participant before the [lifecycle call](../world_engine/turn_router.py#L3597). | Combat state and round clock. |
| `economy.interact` | Resolve the listing or account. [Personal finance and economy](../world_engine/turn_router.py#L3504) own payments and assets. | Buy, sell and barter use a 10-minute baseline with 2–120 minutes allowed. Other branches have no automatic market charge. |
| `equipment.interact` | Resolve the controlled inventory or unit. The [equipment dispatcher](../world_engine/turn_router.py#L3527) receives the public actor scope and a server execution key for writes. | Equip, unequip and use have a 1-minute baseline with 1–60 allowed. Check maintenance separately. |
| `environment.interact`, `population.inspect` | Resolve the environmental target or local population. The relevant domain provides the response. | Environmental changes default to 10 minutes with 1–60 allowed. Inspection has no automatic charge. |
| `npc.dialogue.context` | Resolve the nearby speaker, then [check visibility again](../world_engine/turn_router.py#L3395). | 5-minute baseline, 1–30 allowed. |
| `rules.check`, `rules.generic` | The controlled actor attempts a check or uses a rules operation. The rules kernel resolves recovery, activities and rolls. | Checks default to 5 minutes, 1–60 allowed. Activities default to 1 minute, 1–60 allowed. The kernel owns short and long rest at 60 and 480 minutes. |
| `visual.cue` | Resolve the visible subject before [requesting a cue](../world_engine/turn_router.py#L3626). | No automatic time charge. Image delivery is a separate operation. |
| `world.advance` | Resolve a bounded wait on the selected slot. The simulation advances the clock. | [Explicit minutes](../world_engine/action_time.py#L241), subject to the wait and aggregate limits. |

The [generated index](ACTION_CONTROLLER_INDEX.md) lists the exact selectors and input fields. [Timing policy](../world_engine/action_time.py#L101) and [per-operation rules](../world_engine/action_time.py#L240) control the figures above.

## Disposable scenarios

Use [the focused regressions](../tests/test_c1_engine_safety.py) with
`.venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_c1_engine_safety.py`.
The fixtures create temporary databases. Optional PBEM policy stays off.

1. **Find food.** “What can I forage in the wilderness?” enters the public plan
   with no intents. [Proposals](../world_engine/action_proposals.py#L616) supply
   wilderness options. [Validation](../world_engine/action_contracts.py#L860)
   and [references](../world_engine/action_references.py#L606) pass the controlled
   character to [the wilderness adapter](../world_engine/legacy_life_action_providers.py#L501).
   Options identify a patch. Observe supplies the actor's discovery ID.
   Planning the returned quantity and withholding approval leaves gameplay unchanged.
   This tests cancellation before submission. There is no pending harvest to cancel.
2. **Compete for the same patch.** Two engines submit separate keys for the
   same three berries. [Harvest](../world_engine/player_wilderness.py#L600)
   rechecks owner, location, eligibility, tools and stock inside the write
   transaction. The observed results were one transfer from patch 3 to 0 and bag
   0 to 3, one hour charged to the winner, and zero minutes charged to the
   loser. The failure code is `WILDERNESS_STOCK_UNAVAILABLE`. Reopen and replay
   both receipts. Refresh options and verify the exhausted patch disappears.
3. **Interrupt bread making.** [Crafting](../world_engine/player_crafting.py#L582)
   commits two grain for one bread. The fixture stops after the provider
   checkpoint and before the router charges 120 minutes. Before repair a plan
   moved the clock from 08:00 to 10:00. Now plan and context leave the
   checkpoint pending. Executing the same key recovers the charge once.
4. **Change authority.** Switch the save character after each of plan, context
   and execution. A previously cached receipt must remain inaccessible. A fresh
   denied execute response must contain no actor context. Restore the character
   to recover the original receipt. Archiving the save must deny proposals
   and execution. Older campaigns without a slot retain their existing behavior.
5. **Interleave identical keys.** After a lookup misses, a second connection
   finishes a three-minute wait before the first claims the ledger. The old
   path overwrote the winner. The [claim check](../world_engine/turn_router.py#L4549)
   now looks again under the SQLite write reservation. The first reader gets
   the original steps. Changing three minutes to five with the same key conflicts.
6. **Check all registered entry requests.** Select the save explicitly because
   [organization authority](../world_engine/player_organizations.py#L350) requires it.
   A batch of eight entries required 14,343 characters against a 14,000-character
   budget. Four per batch fit that budget. All 19 families passed admission.
   Compare campaign revision and clock, inventories, balances, characters,
   resource nodes, utility RNG and the authoritative simulation seed and counter.
   Context and turn bookkeeping may be written. A zero-cost entry does not
   establish every possible mutation in that family.
7. **Compete across processes.** A spawned Windows interpreter opens the same
   database before the parent takes the [turn lock](../world_engine/turn_router.py#L69).
   The child submits a three-minute wait. Another thread completes a turn on
   a different database. The parent executes the same wait on the guarded
   database. After release the child receives that turn ID and a replay.
   The campaign clock advances exactly three minutes.

## Concurrency limits

Without whole-turn serialization the losing connection could count the winner's
hour and report a partial failure. Locking only the context compiler also failed
with `CONTEXT_SNAPSHOT_CHANGED`. Both context and turn resolution now share
[the engine's per-database lock](../world_engine/engine.py#L80), including the
existing advisory file lock and its 30-second interprocess wait limit. A
thread-local set of process and resolved path pairs lets nested context calls
reuse the reservation. The guard releases on exception. SQLite still owns
transaction isolation. Different campaigns in one file serialize just as they
do within one engine. The lock does not coordinate independent database
writers that bypass the router.

The test ran on Windows. No separate Unix run, live client, release packaging
or long-running interruption and resume is claimed. This grants no player-row credit.

## Earlier focused runs

Both commands ran from the checkout with an isolated temporary pytest data
directory. The first passed 10 tests in 151.55 seconds. The second passed
19 tests in 129.59 seconds with one Starlette test client deprecation warning.
Neither run skipped a test.

```powershell
.venv/Scripts/python.exe -m pytest -q --tb=short -p no:cacheprovider tests/test_c1_engine_safety.py tests/test_commission_blockers.py::test_two_public_requests_compete_for_one_preparation -x -vv
.venv/Scripts/python.exe -m pytest -q --tb=short -p no:cacheprovider tests/test_registered_time_recovery.py tests/test_pbem_disabled_policy.py tests/test_public_action_discovery.py::test_replay_refreshes_only_discovery_when_capability_is_disabled tests/test_player_wilderness.py::test_public_forage_simulation_failure_rolls_back_all_wilderness_writes tests/test_v520_action_time.py::test_time_commit_failure_reports_partial_action_without_false_charge
```

SHA-256 of the router was `052cbab900736ecf777604bb4c153592ac9f2955eeab34c6bdc4f03b82bcb520`.
SHA-256 of the new test file was `ed642e5f3a422ea2a2106bac5da47b222f73b366094d540003b676ffb209f51c`.

## Contract 2.26 follow-up

The [succession cases](../tests/test_households_223.py) exposed a conflict between private receipts and replay. Before the correction, the two household transfers completed and a retry after reopening raised `ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH`. The [replay guard](../world_engine/turn_router.py#L3652) checks the exact original keyed request, completed single step, recorded heir, cause, revision and active selected save. A matching retry receives confirmation and a resume instruction. The desktop still refuses to display the predecessor's private receipt. The public endpoint skips narration for the former actor. A different request, unrelated receipt or ordinary manual character switch does not qualify for this exception.

- [Public boundary](../tests/test_c1_public_boundary.py) exercises a previously completed request after capability withdrawal, actorless attempts against pending time, an unrelated character in the current save, and caller mutation after admission. The receipt path and new requests have different eligibility checks.
- [Character inventory](../tests/test_c1_ledger_visibility.py) checks visible holdings on the controlled actor, nearby character summaries, the desktop and discovery. Trusted reads can still inspect the full ledger.
- [Crowded conversation](../tests/test_c2_late_choices.py) found the correct recipient and belief but initially exceeded the 14,000-character context default. The desktop requests the existing internal maximum of 60,000 for commit. The model receives a separately projected scene and receipt. An exact state larger than the limit can still block the action. The compiler retains its refusal rule.
- [Rest](../tests/test_c2_rest_choices.py) traces a rules operation that already worked over HTTP but lacked desktop choices. The same character can now select short or long rest through local play and search. Pending activities and combat suppress the offer. Recovery depends on the actual rules result.
- [Terms](../tests/test_c2_action_guidance.py) checks projected storage, equipment and business terms including a real rental charge. The time on the resulting permission is verified separately from elapsed action time.

The [controller index](ACTION_CONTROLLER_INDEX.md) has one entry per operation. An unknown or partially traced field needs more evidence. Treat missing scenario coverage and missing implementation as separate questions. Only passing, unchanged runs can feed [the receipt reporter](../scripts/action_coverage.py).

## Employment and pay recovery

**Rows 51, 52 and 54.** [Employment terms](../world_engine/legacy_life_action_providers.py#L387) and [public routing](../world_engine/public_institutions.py#L283) feed the [job kernel](../world_engine/player_jobs.py#L488). The [desktop](../standalone_options.py#L246) distinguishes Resume shift and Collect pay. Both use the character's own shift ID. The active save, character and execution key still control mutation. An employer's funds can disappear during a shift. Only actual payment changes balances and emits the private payment event.

- [x] **Before the correction.** Two [disposable cases](../tests/test_c1_earned_pay.py) exhausted the town's balance at the end of the shift. After the employer regained 10 gp, Collect pay cancelled an ordinary shift if the character had left or the posting had closed. Both attempts found the correct offer. The failure occurred in settlement, where only a separately signed contract retained its earned wage.
- [x] **Recovery.** Keep initial completion checks. Use the recorded employer, currency and amount once work is complete. An unsuccessful collection leaves the debt and original completion time intact. A later payment uses its own event time. Search for “collect pay” locally and in a scripted bridge session after reopening. Collect locally, then read the original completion time through the public shift query. The town went from 10 to 8 gp, the worker from 0 to 2 gp. Collection used zero minutes. A second request yielded no additional transfer. The closed job stayed closed.
- [x] **Independent controls.** [Prior job tests](../tests/test_player_jobs.py) distinguish moving, entering combat or losing health before work completes. [Activity tests](../tests/test_public_job_adversarial.py) cover an interrupted shift, one payment, foreign requests and competition for a position. A [generated start](C3_SETTING_REQUIREMENTS.md#nearby-employment-control) separately covers actually reaching work. The new test induces a funding loss. Its result cannot establish the frequency of natural employer defaults, NPC initiative, news propagation or load limits.

**Evidence by revision.** The [broad run](C12_BEFORE_WAGE_FIX.md) predates this correction. It exercised 189 of 257 operation IDs including 30 via the desktop controller, 30 through the in-process HTTP app and 176 through the router directly. Some IDs occur in several columns. The [wage run](C12_OPERATION_RECEIPTS.md) predates the later travel language work. Do not add the counts together. The controller index at that time had explicit scenario references for 28 operations. Source references, recorded calls and whole gameplay experiences answer different questions.

The post-fix run `WE226_wages_final` passed 50 distinct cases in 11 test files with no skips or failures. Its fingerprint remained stable. It observed all six employment operations plus movement. It included one Starlette test client deprecation warning. To repeat it, run the checklist runner with `--run --witness-actions --group earned-wages-226 --group employment-222 --group controller-index` and a fresh output directory. For the wider comparison use the six historical group selections with the current manifest. The nearby-work case now belongs to `earned-wages-226`.

There is no database migration. The fix acts on outstanding debt. No previously cancelled shift is automatically repaid. Existing save data may not establish a reason for a past cancellation. A rollback must preserve the original work ledger and receipts.

## Travel requests and visible destinations

The isolated workflow run `WE226_language_travel` passed 115 distinct cases across 18 files, with zero failures or skips. Two files reported the Starlette test client deprecation warning. The checked input fingerprint stayed at `13b8bae4fe25ae76576a2af59d1799013b7943d85eba129886064dbc0e013fd9`. The recorder observed 13 operations in nine families, including movement through the desktop, in-process HTTP and public router. Run `scripts/checklist_runner.py --run --witness-actions --group travel-language-226 --group earned-wages-226 --group controller-index --group travel-220` to repeat. The 29 entries with direct scenario references in the index cover other groups too. No player requirement changed status.

**Rows 14, 15, 21 and 155.** A valid walking choice could reappear beside unrequested faster and slower options when the desktop supplemented its menu with proposals. An unrelated exit ID could also satisfy part of a destination name. The public proposal path could drop a toll or offer movement in response to a refusal.

- [x] Match the verb phrase before looking at the displayed place. Keep word order and preserve numbers. A synonym for “merchant” cannot turn Merchant Road into Vendor Road. A request to run the mill cannot select a running trip to the mill. [Phrase controls](../tests/test_c2_travel_language.py) exercise each registered phrase, refusals and target collisions.
- [x] Share the [travel quotes](../world_engine/travel_offers.py) between the desktop and targeted proposals. The desktop retains published quotes and can look up a later exit. The bridge searches its published scene. A later unseen exit requires named discovery. A generic free walking proposal retains the public default. Explicit paces and paid-only routes use the actual offers. Closed routes give no targeted travel proposal. See [local search](../tests/test_c2_desktop_phrasing.py) and [public proposals](../tests/test_c2_proposal_phrasing.py).
- [x] On a disposable save with 5 gp, decline “Could I jog to North Gate?” then stage it again and approve. The desktop paid 2 gp, the destination received 2 gp, the character arrived in 45 minutes and retained 3 gp. Approval replay did not pay twice. The old exit disappeared. Reopening retained the time.
- [x] A separate scripted stdio session asked “Make my way to North Gate” and received Walk 60, Cautious 75 and Run 45 minutes. “Go on foot” returned only walking. Declining “Jog” left the clock unchanged. Approving “Walk cautiously” led to North Gate at 01:15 from 00:00. A repeat destination search returned zero choices. The 17 incoming response frames totaled 64,663 bytes including tool definitions, selected schemas and receipts. The largest was 7,484 bytes. This measures the bridge wire format, including duplicate representations. ChatGPT Desktop rendering and conversation remain unverified.

The [Inform parser design](https://www.inform-fiction.org/manual/html/s30.html) illustrates how the object changes the meaning of a verb. [Open English WordNet](https://github.com/globalwordnet/english-wordnet) groups vocabulary by meaning. The current change uses a small local phrase list and the existing ranked offer search. No external dictionary, game code, online request or new runtime dependency was added. The final UX review in the master checklist keeps the broader vocabulary and interface choices open.
