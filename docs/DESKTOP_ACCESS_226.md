# Desktop access for contract 2.26

[Master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c1--connect-player-actions-to-existing-mechanics) · [Replay by operation](desktop_access_226.json) · [Standard test witnesses](C12_RUNTIME_ACTIONS.md) · [Search actions](ACTION_LOOKUP.html)

## What the numbers mean

**Current controller checks.** [The batched run](C12_RUNTIME_ACTIONS.md) recorded at least one execution of each of the 257 public IDs. It passed 166 tests with zero skips. The controller counts overlap across 81 desktop, six HTTP and 196 router IDs. Only the eight examples below repeated the separate desktop replay on this update.

**Targeted follow-up.** [Eight desktop examples](desktop_terms_followup_226.json) passed search, preview, execution, retry and stale revision checks. The two alternate presets also passed typed replay using the same test inputs. Six examples now show the wage, revenue share, project resources, contribution or tribute from the offer. Movement showed the absence of a quoted toll. The combat example remained unquoted. These eight checks update the named examples only.

The [recorded controller sample](C12_DESKTOP_SAMPLE_226.md) combined three passing reports covering 143 distinct tests. The 81 desktop, six HTTP and 196 direct router operation counts overlap. In the separate replay, 116 of 257 previews lacked a cost quote and none lacked a time field. Blank cost does not imply zero. The [triage script](../benchmarks/quote_gaps.py) classifies that historical sample. The character-read, environment and ambiguous market corrections came later. The recorded numbers cannot qualify those changes.

**Latest integrated run.** [Full desktop replay after the four follow-up fixes](desktop_replay_final_226.json) and [revision changes](desktop_revision_226.json) both covered all 257 IDs. The 257 recorded examples match the earlier table, including 234 exact menu parameters and 23 other presets. The same source snapshot passed [typed requests](desktop_variants_226.json) for the 23 IDs. The local preview and retry comparisons passed in each example. The two succession cases preserve isolation by rejecting access to the old receipt. No live-client result is implied.

The [generated site comparison](C3_SETTING_REQUIREMENTS.md#desktop-site-comparison-after-integration) checks the separate question of which opportunities arise in real generated starts. A fixture for a specific operation can supply opportunities that do not occur at the start of a particular campaign.

### Developer lookup

| Group | Operations | What to look up |
|---|---:|---|
| [Trade and work](C2_TRADE_ROUTE_NOTES.md) | 90 | Pay, contracts, production, farming, housing, construction, storage and freight |
| [People and interactions](C2_SOCIAL_ROUTE_NOTES.md) | 62 | Observation, speech, relationships, companions, objects and justice |
| [Travel and adventure](C2_ADVENTURE_ROUTE_NOTES.md) | 59 | Movement, tactical play, equipment, rules, wildlife, weather and visual cues |
| [Organizations](C2_CIVIC_ROUTE_NOTES.md) | 46 | Membership, office, government, resources, diplomacy and command |

[Look up an operation and its test](DESKTOP_OPERATION_TRACE_226.md) · [Review fields and state samples](desktop_operation_trace_226.json) · [Earlier runtime baseline](C12_PRE_DESKTOP_226.md) · [Earlier controller data](c12_pre_desktop_226.json)

The [instrumented replay](../tests/desktop_operation_trace.py) covered all 257 operations with the same inputs throughout replay. In all 257, the 13 monitored state categories matched across preview and across retry. Two successor handoffs correctly denied access to a prior proposal. The run selected an existing slot 28 times and attached a legacy campaign twice. The earlier pilot below selected an existing slot 27 times. The input hash covers replay code and indexes. The fixture captures were made separately. These checks precede the targeted follow-up changes below.

The 120-minute employment offer returned 60 minutes worked. A scheduled bell interrupted it. The [employment scenario](../tests/test_employment_222.py) checks that unfinished work reopens, occupies capacity and does not pay for a completed shift. This is one reason to report elapsed time from the receipt.

### Earlier development pilot

The earlier sample covered 257 operation IDs across 35 families. It had 205 IDs recorded only through the router, 13 more through HTTP without desktop evidence and 39 through the desktop. Those categories describe calls in the sample. They cannot identify missing mechanics.

The development replay observed a searchable choice and a completed public step for **257 of 257 IDs** across the 35 families. The two capture selections ran 92 and 13 tests, respectively. The combined records refer to 90 distinct test functions. Tests with parameters can produce several saves.

| Check | Result |
|---|---|
| Previously router-only | 205 of 205 had a published desktop choice, search result and completion |
| Parameters matched the original call | 234 of 257 |
| Same operation with a different offered quantity, target or preset | 23 of 257 |
| Existing slot selected on a disposable copy | 27 |
| Legacy campaign attached to a slot on a disposable copy | 2 |
| Private predecessor receipts denied after handoff | 2 |

These are development observations from several revisions. The replay records the operation and scenario, never the private save. A successful exact-label search establishes that a choice can be found. It does not establish that a free-form paraphrase will select the right choice. A completed turn can record a failed attempt in the game. The separate [workflow report](C12_RUNTIME_ACTIONS.md) accepts only passing runs with unchanged source fingerprints.

## How to reproduce

Use a source checkout with the project Python environment and desktop MCP dependencies. Regenerate the action index and the current operation report before selecting tests. From the project root run the following. Choose a fresh output path for each run.

```powershell
python -B tests/run_desktop_access.py --all
python -B tests/run_desktop_access.py --run --all --workers 4 --output desktop-replay.json
```

Omit `--all` to select the gaps in the current report. A nonzero exit means missing evidence, a failing scenario, a changed source or an inaccessible operation. The runner stores temporary copies only under disposable directories and removes them at exit.

1. [Capture](../tests/desktop_capture.py) a test-owned database immediately before an enforced public turn. Use only successful, authoritative steps from passing tests. Exclude retries.
2. [Resume](../tests/run_desktop_cases.py) the same campaign and character on a separate copy. Reject archived and conflicting identities. Record when a fixture needs normal slot selection or legacy attachment.
3. Compare a published offer with the canonical parameters. Search for its label through the bridge. Require every review field. If the menu lacks an offer, classify a successful request with explicit parameters separately.
4. Stage the choice. Check the campaign record before and after staging. Approve locally, check the recorded public step and read the receipt. Repeat approval to check the same receipt and campaign record. For retirement and succession, verify the switch and the new character's inability to read or repeat the predecessor's proposal.

## Changes discovered through replay

- [x] Require the selected actor for generic read choices. The previous character must have no observation choices after a switch.
- [x] Include current duties, ownership transfers, freight, harvesting methods, account reads and the public mission cancellation command. Distinguish social gifts from property title transfers.
- [x] Keep the same denial for hidden and missing environmental references. Reject hidden inventory stacks in property transfers. Check access again when a transfer commits.
- [x] Show the objective before accepting a generated favor and again in the receipt. Keep the requested recipient and goods visible.
- [x] Offer public portal crossings and a short path preview on maps with a walkable path and no connected portal. Map previews do not move the character.
- [x] Use the actual offer label for search, including numbers in names. Keep the negative-request guard. Describe disabled succession in a role preset without a phrase that reads like a refusal.
- [x] Bound the default MCP response to eight choices. On the scripted workshop exchange, twelve whole incoming frames fell from 358,000 to 116,871 bytes. The largest fell from 109,337 to 25,235 bytes. The exchange includes tool definitions, the scene, filtered offers and terms, an unsupported quantity, pages, schema, staging, pending and completed receipts, and the updated scene. These are byte counts for one scenario.

## Follow-up checks

- [x] [Revision changes](desktop_revision_226.json) covered all 257 operations. The [probe](../benchmarks/desktop_revision_probe.py) committed a new campaign revision after staging. The original request failed approval. Refresh issued a new session, marked the old proposal stale and blocked staging with the old binding. The 13 monitored categories stayed unchanged across refusal and refresh. Separate experiments are needed for simultaneous claims and writers that change a resource without updating the revision.

### Reading the records

#### Latest checklist

- [x] C1 desktop approval for 257 selectors, 257 stale revisions and 23 typed variants. The test-owned captures were taken before approval on passing fixtures.
- [x] C2 link each operation to its reviewed source row, input fields, executor, controller evidence, example review, actual time, event types, state changes and receipt test. Unknown fields remain explicit. The full replay and revision probe used the same source fingerprint as the typed comparison.
- [x] C3 record site availability, staffing and published choices in [eight passing desktop scenarios](desktop_sites_226.json). The normal start, opt-in, disabled, unsupported, prior-profile, poor-start, favor and remote comparisons use disposable profiles. The unsupported attempt supplies no generated world.
- [ ] C1 authority and simultaneous competition on remaining domain-specific branches. C2 meaningful quotes, paraphrase and target coverage beyond the tested parameters, unresolved source fields, live conversation and rendering. C3 reachability and prerequisites across the remaining enabled profiles and seeds.

The earlier pilot combined revisions. The final replay uses one revision throughout replay and covers the same fixture copies. The accepted controller reports use a separate source hash that includes the master checklist. Later progress is recorded here to keep that evidence reproducible.

The [combined developer lookup](desktop_evidence_226.json) links each sampled operation to its contract, source review, controller tests, desktop example and stale revision check. [The join](../benchmarks/desktop_evidence.py) rejects missing and duplicate rule rows. Its standalone command is read-only. Use the [workflow](CHECKLIST_FLOW.md) to produce new evidence in a fresh directory. Scheduled work during the turn can also change state. No player or model interface loads this developer file.

The application can show a valid action before its price is known. An unquoted value means the review did not contain that term. Check the relevant service or market quote. If the activity is interrupted, use the receipt's elapsed time. Never treat an estimate as payment or a pending request as consent.

- [x] Both [source-matched operation reports](C12_RUNTIME_ACTIONS.md) passed with 52 and 61 tests, respectively. Across 56 files there were 113 distinct cases with no skips. The selected scenarios witnessed 75 desktop, 6 HTTP and 195 direct router IDs, with overlap. They reached all 257 IDs. These are counts from a smaller selection, separate from the full desktop replay. Seven more tests passed for scenario selection and report integrity. The test client emitted a Starlette deprecation warning.
- [x] [Targeted replay](desktop_followup_226.json) passed 52 published choices after the fixes. It covered 29 association, 11 civic, seven mission, three property and two survival commands. All preserved the monitored state on preview and retry. The 42 exact parameter matches and ten alternative offers count separately.
- [x] [Typed variant checks](desktop_variants_226.json) completed all 23 operations that used another preset in the original menu replay. The [driver](../tests/run_desktop_variants.py) obtains a scoped schema, submits captured parameters from the matching test function through the real bridge, and approves locally. The normal path still validates the request. If a test made several calls, this establishes one successful request from that test. It cannot identify every possible value or demonstrate natural language selection.

The shared mission menu now projects active as well as proposed missions through `mission_choices`. A [character-switch regression](../tests/test_mission_lifecycle.py) caught the old local menu omitting status and abandonment when a second actor accepted a mission. The [desktop flow](../tests/test_desktop_trade_access_226.py) checks terms, refusal, deadlines and the current participant. The [survival controls](../tests/test_survival_boundary_226.py) compare inaccessible item stacks with missing stock and recheck a changed stack before writing. See [civic controls](../tests/test_civic_boundary_226.py) for private membership, donations and the member cap.

## Limits

- [ ] Check natural conversation and actual image delivery in a connected ChatGPT desktop client. PlayerSession and a separate stdio server cannot verify the client's prompt selection, rendering or approval experience.
- [ ] Reconcile the remaining incomplete per-operation knowledge, authority, time, cost, event and autonomous-consumer fields in the [source index](ACTION_CONTROLLER_INDEX.md). A test in one role cannot show what every actor may do.
- [ ] Broaden menu parameter selection. Market swaps use sampled offered goods. Organization creation, role, policy and transfer commands offer explicit presets. Typed parameters remain necessary for other values, multi-target activities, arbitrary coordinates and custom difficulty.
- [ ] Check races and changing conditions across every mutable resource before closing the whole C1 gate. Verify searches, recovery and story flow on those cases before closing C2.
